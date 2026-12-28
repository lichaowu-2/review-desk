"""Surveys: one question per card. Reads the survey file and writes the answers next to it."""
import json
import os
import re
import secrets
from pathlib import Path

FORMAT = "review-desk-survey-v1"
ANSWERS = "review-desk-answers-v1"
MARK = "<!-- review-desk answers -->"  # First line of the readable copy. Other files are never overwritten.
LIMIT = 1 << 20
QUESTION_TYPES = ("single", "multi", "text")
AUDIO = (".mp3", ".wav", ".ogg", ".m4a", ".flac", ".aac", ".opus")
FIELDS = {"survey": {"format", "intro", "questions"},
          "question": {"id", "text", "detail", "type", "options", "recommend", "reason", "audio"},
          "option": {"key", "text", "detail"}}
WORDS = {
    "en": {"recommended": "recommended", "none": "Not answered", "own": "In their words", "comment": "Anything else"},
    "zh": {"recommended": "推荐", "none": "没答", "own": "你说", "comment": "还有想说的"},
}


def need(ok, message):
    if not ok:
        raise ValueError("Survey: " + message)


def text(obj, key, where, required=False):
    val = obj.get(key, "")
    need(isinstance(val, str) and (val.strip() or not required), f"{where}.{key} must be text")
    return val


def safe_audio(name):
    parts = name.split("/")
    return (name.lower().endswith(AUDIO) and not re.search(r"[\\:\x00]", name)
            and all(p and not p.startswith(".") and not p.endswith((" ", ".")) for p in parts))


def check(data):
    """Refuse a survey that the page could not show or whose answers would be ambiguous."""
    need(isinstance(data, dict) and data.get("format") == FORMAT, f"format must be {FORMAT}")
    text(data, "intro", "survey")
    questions = data.get("questions")
    need(isinstance(questions, list) and questions, "questions must be a list with at least one question")
    seen = set()
    for number, q in enumerate(questions, 1):
        where = f"question {number}"
        need(isinstance(q, dict), f"{where} must be an object")
        need(isinstance(q.get("id"), str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", q["id"]),
             f"{where}.id needs 1 to 64 letters, digits, - or _")
        need(q["id"] not in seen, f"{where}.id is used twice: {q['id']}")
        seen.add(q["id"])
        text(q, "text", where, True)
        for key in ("detail", "reason", "audio"):
            text(q, key, where)
        need(not q.get("audio") or safe_audio(q["audio"]),
             f"{where}.audio must be a sound file in the survey folder, written with /")
        need(q.get("type") in QUESTION_TYPES, f"{where}.type must be one of {', '.join(QUESTION_TYPES)}")
        options, recommend = q.get("options", []), q.get("recommend", [])
        need(isinstance(options, list) and isinstance(recommend, list), f"{where}.options and recommend must be lists")
        need(bool(options) == (q["type"] != "text"), f"{where}: single and multi need options, text has none")
        keys = []
        for option in options:
            need(isinstance(option, dict), f"{where}.options must hold objects")
            keys.append(text(option, "key", where + ".options", True))
            text(option, "text", where + ".options", True)
            text(option, "detail", where + ".options")
        need(len(set(keys)) == len(keys), f"{where}.options has the same key twice")
        need(all(isinstance(k, str) and k in keys for k in recommend) and len(set(recommend)) == len(recommend),
             f"{where}.recommend must name options, each once")
        need(q["type"] != "single" or len(recommend) < 2, f"{where}: single takes one recommendation")
    return data


def load(path):
    """The survey in a JSON file, or None if the file is something else."""
    if path.suffix.lower() != ".json" or path.stat().st_size > LIMIT:
        return None
    raw = path.read_bytes()
    if b"review-desk-survey-" not in raw:
        return None
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"Survey: {path.name} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict) or not str(data.get("format")).startswith("review-desk-survey-"):
        return None
    return check(data)


def notices(data, folder):
    """Slips that do not stop the survey, for whoever registers it."""
    out = []

    def extra(obj, level, where):
        out.extend(f"Unknown field ignored: {where}{key}" for key in obj if key not in FIELDS[level])

    extra(data, "survey", "")
    for q in data["questions"]:
        extra(q, "question", q["id"] + ".")
        for option in q.get("options", []):
            extra(option, "option", f"{q['id']}.{option['key']}.")
        if q.get("audio") and not (folder / q["audio"]).is_file():
            out.append(f"Missing audio: {q['audio']}")
    return out


def validate(key, note, data):
    """An answer is a note of its question: free text plus the keys of the chosen options."""
    if note.keys() - {"text", "choice"}:
        raise ValueError("Unknown answer field")
    choice = note.get("choice", [])
    if key == "whole":
        q = {}
    else:
        q = next((q for q in data["questions"] if "q-" + q["id"] == key), None)
        if q is None:
            raise ValueError("Unknown question")
    keys = [option["key"] for option in q.get("options", [])]
    if (not isinstance(choice, list) or any(not isinstance(k, str) or k not in keys for k in choice)
            or len(set(choice)) != len(choice) or (q.get("type") == "single" and len(choice) > 1)):
        raise ValueError("Invalid choice")


def answers(item):
    """Finalized answers in the order of the questions. Unanswered questions stay in the list."""
    rows = []
    for q in item["survey"]["questions"]:
        note = item["notes"].get("q-" + q["id"], {})
        picked = note.get("choice", [])
        rows.append(dict(id=q["id"], question=q["text"], type=q["type"], answered=bool(note),
                         choice=[o["key"] for o in q.get("options", []) if o["key"] in picked],
                         chosen=[o["text"] for o in q.get("options", []) if o["key"] in picked],
                         text=note.get("text", ""), recommend=q.get("recommend", [])))
    return rows


def readable(item, rows, language):
    words = WORDS["zh" if language == "zh" else "en"]

    def quote(value):
        return ["> " + line for line in value.strip().splitlines()]

    out = [MARK, "# " + " ".join(item["title"].split()), "", f"{item['id']} · {item['answered']}"]
    for number, (q, row) in enumerate(zip(item["survey"]["questions"], rows), 1):
        if out[-1]:
            out.append("")
        out += [f"## {number}. " + " ".join(q["text"].split()), ""]
        for option in q.get("options", []):
            mark = "x" if option["key"] in row["choice"] else " "
            hint = f" ({words['recommended']})" if option["key"] in row["recommend"] else ""
            out.append(f"- [{mark}] {option['key']}. " + " ".join(option["text"].split()) + hint)
        if q.get("options"):
            out.append("")
        if row["text"].strip():
            out += [words["own"] + ":", "", *quote(row["text"])]
        elif not row["answered"]:
            out.append(f"_{words['none']}_")
    comment = item["notes"].get("whole", {}).get("text", "")
    if comment.strip():
        if out[-1]:
            out.append("")
        out += ["## " + words["comment"], "", *quote(comment)]
    return "\n".join(out).rstrip() + "\n"


def replace(path, content):
    """Readers see the old file or the new one, never half of one."""
    temporary = path.with_name(f".{path.stem}-{secrets.token_hex(4)}.tmp")
    try:
        temporary.write_bytes(content.encode("utf8"))
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def ours(path):
    """Whether a file may be overwritten: it is absent or an earlier answer file."""
    if not os.path.lexists(path):
        return True
    try:
        raw = path.read_text("utf8")
        return raw.startswith(MARK) if path.suffix == ".md" else json.loads(raw).get("format") == ANSWERS
    except (OSError, ValueError, AttributeError):
        return False


def export(item, source, language):
    """Write NAME_answers.json and NAME_answers.md next to the survey and return the answers."""
    rows = answers(item)
    result = dict(format=ANSWERS, review=item["id"], title=item["title"], survey=source.name,
                  revision=item["settled"], answered_at=item["answered"], answers=rows,
                  comment=item["notes"].get("whole", {}).get("text", ""))
    files = [Path(source).with_name(source.stem + "_answers" + ext) for ext in (".json", ".md")]
    for file in files:
        if not ours(file):
            raise ValueError(f"Not overwritten, because it is not an answer file: {file}")
    replace(files[0], json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    replace(files[1], readable(item, rows, language))
    return dict(result, files=[str(f) for f in files])
