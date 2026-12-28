"""review-desk 1.2.0 — command line entry point."""
import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

import last_words
import survey
from server import public, serve
from storage import BASE, Store, children, config, kind, lookup, subfolders

VERSION = "1.2.0"
MESSAGES = {
    "zh": {"writing": "还在写", "changed": "登记以后文件变过，批注可能对不上",
           "left": "已收掉。还有没定稿的草稿，定稿后这一件会重新出现在 list 里",
           "other": "页面显示不了这种文件，只会写出文件名和位置",
           "others": "有 {n} 个文件页面显示不了，只会写出文件名和位置",
           "subfolders": "有 {n} 个子文件夹没有列出，页面上看不到里面的文件，要看请另外登记"},
    "en": {"writing": "Draft in progress",
           "changed": "File changed since registration. Comments may no longer match.",
           "left": "Closed. An unfinished draft remains. Once it is finalized, this item returns to list",
           "other": "The page cannot display this file type. It only shows the name and location",
           "others": "Files the page cannot display: {n}. It only shows their names and location",
           "subfolders": "Subfolders not listed: {n}. The page does not show the files inside. "
                         "Register them separately if they need review"},
}


def timestamp(seconds):
    minutes, rest = divmod(round(seconds * 1000), 60000)
    return f"{minutes}:{rest//1000:02d}.{rest%1000:03d}"


def formatted(notes, labels):
    return {key: dict({"no": labels[key]} if key in labels else {},
                      **{k: timestamp(v) if k in ("start", "end") else v for k, v in note.items()})
            for key, note in notes.items()}


def describe(item, text):
    row = dict(public(item), notes=formatted(item["notes"], item["labels"]))
    if item["kind"] == "survey":
        # Answers read better beside their questions than as notes.
        row["notes"].clear()
        if item["decision"] == "answer":
            row.update(answers=survey.answers(item), comment=item["notes"].get("whole", {}).get("text", ""))
    if row["writing"]:
        row["draft_status"] = text["writing"]
    return row


def notices(store, item, text):
    """What a reviewer will not be able to see on the page."""
    out = list(item.get("warnings", []))
    if item["kind"] == "other":
        out.append(text["other"])
    if item["kind"] == "folder":
        try:
            folder = store.path(item)
            others = sum(p.is_file() and kind(p) == "other" for p in children(folder))
            nested = len(subfolders(folder))
        except OSError:
            return out  # Already registered. The page reports a folder that vanished.
        if others:
            out.append(text["others"].format(n=others))
        if nested:
            out.append(text["subfolders"].format(n=nested))
    return out


def execute(store, args):
    cmd = args.command
    text = MESSAGES["zh" if store.cfg["language"] == "zh" else "en"]
    if cmd in ("add", "withdraw", "done"):
        fields = {k: v for k, v in vars(args).items() if k not in ("command", "json", "id")}
        e = store.write(cmd, getattr(args, "id", None), **fields)
        result = dict(id=e["id"], number=e["number"])
        if cmd == "add":
            found = notices(store, e["item"], text)
            if found:
                result["warnings"] = found
        if cmd == "done" and store.snapshot()[0][e["id"]]["drafts"]:
            result["draft_status"] = text["left"]
        return result
    if cmd == "last-words":
        return last_words.register(store, args)
    if cmd == "answers":
        return store.export(args.id)
    items, events = store.snapshot()
    if cmd == "list":
        rows = []
        for item in reversed(list(items.values())):
            if item["withdrawn"]:
                continue
            if args.all or (args.pending and item["decision"] == "pending") or (
                    not args.pending and not item["done"] and
                    (item["decision"] != "pending" or item["retracted"] or item["drafts"] or item["notes"])):
                rows.append(describe(item, text))
        return rows
    item = lookup(items, args.id)
    if cmd == "events":
        output = []
        for e in events:
            if e.get("id") != args.id or e["number"] <= args.after:
                continue
            row = {k: v for k, v in e.items() if k not in ("uid", "changes", "item", "published")}
            if "item" in e:
                row["item"] = {k: v for k, v in e["item"].items() if k not in ("fingerprint", "key", "survey")}
            if "published" in e:
                row["published"] = formatted(e["published"], item["labels"])
            if "changes" in e:
                row["edited"] = list(e["changes"])
            output.append(row)
        return output
    result = dict(describe(item, text), **store.inspect(item), versions=[])
    if result["status"] == "changed":
        result["warning"] = text["changed"]
    while item["prev"]:
        item = items[item["prev"]]
    while item:
        result["versions"].append(describe(item, text))
        item = items.get(item["next"])
    return result


def parser():
    p = argparse.ArgumentParser(prog="review_desk.py")
    p.add_argument("--version", action="version", version=VERSION)
    p.add_argument("--json", action="store_true")
    commands = p.add_subparsers(dest="command", required=True)
    for name in ("serve", "demo", "list", "add", "show", "events", "answers", "withdraw", "done",
                 "last-words"):
        sub = commands.add_parser(name)
        sub.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
        if name == "add":
            sub.add_argument("source")
            sub.add_argument("--title", required=True)
            for option in ("ask", "by", "project", "prev"):
                sub.add_argument("--" + option)
        if name == "list":
            group = sub.add_mutually_exclusive_group()
            group.add_argument("--all", action="store_true")
            group.add_argument("--pending", action="store_true")
        if name in ("show", "events", "answers", "withdraw", "done"):
            sub.add_argument("id")
        if name == "withdraw":
            sub.add_argument("--reason", required=True)
        if name == "done":
            sub.add_argument("--revision", type=int, help="the revision printed by list or show when you read it")
        if name == "last-words":
            group = sub.add_mutually_exclusive_group()
            group.add_argument("--session", help="default: CLAUDE_CODE_SESSION_ID, which Claude Code sets for its commands")
            group.add_argument("--transcript", help="path of the session's .jsonl file")
            group.add_argument("--hook", action="store_true", help="read the JSON of a Claude Code hook from standard input")
            sub.add_argument("--count", type=int, help="how many messages, default: last_words in config.json")
            for option in ("title", "by", "project"):
                sub.add_argument("--" + option)
        if name == "events":
            sub.add_argument("--after", type=int, default=0)
    return p


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = parser().parse_args()

    def report(obj):
        print(json.dumps(obj, ensure_ascii=False, indent=None if args.json else 2), flush=True)

    try:
        home = Path(os.environ.get("REVIEW_DESK_HOME") or Path.home() / ".review-desk")
        if args.command == "demo":
            with tempfile.TemporaryDirectory() as tmp:
                demo = Store(tmp)
                try:
                    demo.cfg["language"] = config(home)["language"]
                except (OSError, ValueError):
                    pass  # The demo also runs beside a broken configuration.
                for index, title in enumerate(("Opening", "Credits", "Poster")):
                    path = Path(tmp) / f"{title}.txt"
                    path.write_text(f"Sample {index+1}\n{title}", encoding="utf8")
                    demo.write("add", source=str(path), title=title, ask="Check wording",
                               project="项目 A" if index else "项目 B", by="成员 1")
                sample = Path(tmp) / "survey.json"
                sample.write_bytes((BASE / "examples" / "survey.json").read_bytes())
                demo.write("add", source=str(sample), title="Picnic survey", ask="Answer what you can",
                           project="项目 A", by="成员 2")
                serve(demo, report, free=True)
            return
        store = Store(home)
        if args.command == "serve":
            serve(store, report)
        else:
            report(execute(store, args))
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, RuntimeError) as exc:
        report(dict(error=str(exc)))
        if getattr(args, "hook", False):
            print(f"review-desk last-words: {exc}", file=sys.stderr)  # Claude Code shows only this stream.
        return 1


if __name__ == "__main__":
    sys.exit(main())
