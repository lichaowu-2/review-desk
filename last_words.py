"""The last things an assistant said, copied word for word from a Claude Code transcript before the session is cleared."""
import hashlib
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

ORIGIN = "last-words"
LIMIT = 100
BLOCK = 1 << 20
TEXT = {
    "zh": {"title": "最后的话 · {folder} · {time}", "ask": "清空前说的最后几句，看看有没有漏掉的",
           "session": "会话 {id}，原文照抄", "unknown": "时间不明",
           "partial": "你最后一次发话以后，AI 写了不止 {n} 条，这里只有最后 {n} 条。要多抄几条，把数目调大",
           "skipped": "记录里有 {n} 行读不出来，可能少了内容",
           "nothing": "这个会话里没有写给人看的话，没有登记"},
    "en": {"title": "Last words · {folder} · {time}", "ask": "The last messages before the clear. Did you miss anything?",
           "session": "Session {id}, copied word for word", "unknown": "time unknown",
           "partial": "The assistant wrote more than {n} messages after your last prompt. Only the last {n} are here. "
                      "Raise the count to copy more",
           "skipped": "Unreadable lines in the transcript: {n}. Something may be missing",
           "nothing": "This session has no messages written for a person. Nothing was registered"},
}


def valid_count(n):
    return type(n) is int and 1 <= n <= LIMIT


def transcript(args):
    """The transcript that was named. Never the newest one, which may belong to another session."""
    if args.hook:
        try:
            path = json.loads(sys.stdin.buffer.read())["transcript_path"]
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError("--hook expects the JSON of a Claude Code hook with transcript_path on standard input") from exc
        return Path(path)
    if args.transcript:
        return Path(args.transcript).expanduser()
    session = args.session or os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not session:
        raise ValueError("Which session? Use --session ID, --transcript FILE or --hook")
    if not re.fullmatch(r"[\w-]+", session):
        raise ValueError("Invalid session ID")
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
    found = list(base.glob(f"*/{session}.jsonl"))
    if not found:
        raise FileNotFoundError(f"No transcript of session {session} in {base}")
    return max(found, key=lambda p: p.stat().st_mtime)


def backwards(path):
    """Lines from the end, so that a long transcript is not read in full."""
    with path.open("rb") as stream:
        position, rest = stream.seek(0, os.SEEK_END), b""
        while position:
            size = min(BLOCK, position)
            position -= size
            stream.seek(position)
            rest, *lines = (stream.read(size) + rest).split(b"\n")
            yield from reversed(lines)
        yield rest


def texts(message):
    """Text blocks only. None for tool results, which are stored as user messages too."""
    content = message.get("content")
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    blocks = [b for b in content or [] if isinstance(b, dict)]
    if any(b.get("type") == "tool_result" for b in blocks):
        return None
    return [b["text"] for b in blocks if b.get("type") == "text" and isinstance(b.get("text"), str) and b["text"].strip()]


def collect(path, count):
    """The last `count` messages with text, oldest first. The format of transcripts is private to Claude Code and may change."""
    found, seen = {}, set()
    known = prompted = partial = False
    skipped, folder = 0, ""
    for line in backwards(path):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            message = row.get("message") or {}
            said = texts(message) if row.get("type") in ("user", "assistant") else None
        except (ValueError, AttributeError, TypeError):
            skipped += 1
            continue
        known = known or row.get("type") in ("user", "assistant")
        if said is None or row.get("isSidechain") or row.get("isMeta"):
            continue
        if row["type"] == "user":
            # Notices and commands are stored as user messages as well. They start with a tag.
            origin = row.get("origin")
            typed = not isinstance(origin, dict) or origin.get("kind") in (None, "human")
            prompted = prompted or typed and not (said and said[0].lstrip().startswith("<"))
            continue
        if not said or row.get("isApiErrorMessage") or message.get("model") == "<synthetic>":
            continue
        uid = row.get("uuid") or len(seen)
        if uid in seen:
            continue
        seen.add(uid)
        # One message is stored as several lines, one per block.
        key = message.get("id") or uid
        if key not in found:
            if len(found) == count:
                partial = not prompted
                break
            found[key] = dict(time=row.get("timestamp"), texts=[])
        found[key]["texts"][:0] = said
        folder = folder or re.split(r"[/\\]", str(row.get("cwd") or "").rstrip("/\\"))[-1]
    if not known:
        raise ValueError(f"No Claude Code messages recognized in {path}. Nothing was registered")
    return list(found.values())[::-1], dict(partial=partial, skipped=skipped, folder=folder)


def local(stamp):
    """Transcripts use UTC. People read local time, with its offset."""
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone()
    except (ValueError, AttributeError, OSError, OverflowError):
        return None


def register(store, args):
    """Copy the last messages into the data directory and put them on the desk. Safe to repeat."""
    count = store.cfg["last_words"] if args.count is None else args.count
    if not valid_count(count):
        raise ValueError(f"--count must be between 1 and {LIMIT}")
    words = TEXT["zh" if store.cfg["language"] == "zh" else "en"]
    source = transcript(args)
    messages, info = collect(source, count)
    notes = [words["partial"].format(n=count)] if info["partial"] else []
    if info["skipped"]:
        notes.append(words["skipped"].format(n=info["skipped"]))
    if not messages:
        return dict(id=None, messages=0, warnings=[words["nothing"], *notes])
    times = [local(m["time"]) for m in messages]
    body = [words["session"].format(id=source.stem), *notes]
    for message, time in zip(messages, times):
        body += [f"--- {time.isoformat(' ', 'minutes') if time else words['unknown']} ---", *message["texts"]]
    content = ("\n\n".join(body) + "\n").encode("utf-8", "replace")
    # The name follows from the content, so the same words are not registered twice.
    name = f"{source.stem[:8]}_{hashlib.sha256(content).hexdigest()[:12]}.md"
    file = store.home.resolve() / ORIGIN / name
    file.parent.mkdir(parents=True, exist_ok=True)
    fresh = file.with_suffix(f".{os.getpid()}.tmp")
    fresh.write_bytes(content)
    os.replace(fresh, file)
    result = dict(file=str(file), messages=len(messages))
    if notes:
        result["warnings"] = notes
    try:
        for item in store.snapshot()[0].values():
            if item.get("origin") == ORIGIN and Path(item["path"]).name == name and not item["withdrawn"]:
                return dict(id=item["id"], existing=True, **result)
        title = args.title or words["title"].format(
            folder=info["folder"] or source.stem[:8], time=times[-1].strftime("%m-%d %H:%M") if times[-1] else words["unknown"])
        e = store.write("add", source=str(file), title=title, ask=words["ask"], project=args.project, by=args.by, origin=ORIGIN)
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"Not registered: {exc}. The words were saved in {file}") from exc
    return dict(id=e["id"], number=e["number"], **result)
