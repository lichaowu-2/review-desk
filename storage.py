"""Configuration, asset inspection and the append-only review log."""
import hashlib
import json
import logging
import math
import os
import re
import secrets
from contextlib import contextmanager
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

import last_words
import survey

BASE = Path(__file__).resolve().parent
TYPES = {
    "image": "jpg jpeg png gif webp avif bmp",
    "video": "mp4 webm mov m4v ogv",
    "audio": "mp3 wav ogg m4a flac aac opus",
    "web": "html htm svg xhtml",
    "text": "txt md csv json log py js css xml yaml yml rst srt vtt",
}


def kind(path):
    ext = Path(path).suffix.lower()[1:]
    return next((k for k, v in TYPES.items() if ext in v.split()), "other")


def config(home):
    file = home / "config.json"
    defaults = json.loads((BASE / "config.example.json").read_text("utf8"))
    try:
        data = json.loads(file.read_text("utf-8-sig"))
    except FileNotFoundError:
        data = {}
    except (ValueError, UnicodeError) as exc:
        raise ValueError(f"config.json: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("config.json must be an object")
    for key in data.keys() - defaults.keys():
        raise ValueError(f"Unknown config key: {key}")
    cfg = {**defaults, **data}
    for key in ("port", "content_port"):
        if type(cfg[key]) is not int or not 1 <= cfg[key] <= 65535:
            raise ValueError(f"Invalid {key}")
    if cfg["port"] == cfg["content_port"]:
        raise ValueError("content_port must differ from port")
    if cfg["language"] not in ("auto", "en", "zh"):
        raise ValueError("Invalid language")
    if not last_words.valid_count(cfg["last_words"]):
        raise ValueError("Invalid last_words")
    for key in ("projects", "members"):
        if not isinstance(cfg[key], dict):
            raise ValueError(f"Invalid {key}")
        for name, obj in cfg[key].items():
            prefix = f"{key}.{name}"
            if not name.strip() or not isinstance(obj, dict):
                raise ValueError(f"Invalid {prefix}")
            for prop, val in obj.items():
                if prop == "color" and re.fullmatch("#[0-9a-fA-F]{6}", str(val)):
                    continue
                if prop == "root" and key == "projects" and isinstance(val, str) and Path(val).expanduser().is_absolute():
                    continue
                raise ValueError(f"Invalid {prefix}.{prop}")
    return cfg


def visible(path):
    return not path.name.startswith(".") and not path.is_symlink() and not (
        getattr(path.lstat(), "st_file_attributes", 0) & 1024)


def children(folder):
    return [p for p in folder.iterdir() if visible(p)]


def subfolders(folder):
    """Folders inside a reviewed folder. Only the first level of files is listed."""
    return sorted(p.name for p in children(folder) if p.is_dir())


def listing(path, category):
    if category in ("folder", "web"):
        root = path if category == "folder" else path.parent
        result = {}

        def visit(folder):
            for p in children(folder):
                if p.is_dir():
                    visit(p)
                elif p.is_file():
                    s = p.stat()
                    result[p.relative_to(root).as_posix()] = [s.st_size, s.st_mtime_ns]
        visit(root)
        return result
    s = path.stat()
    if s.st_size > 50 * 1024 * 1024:
        return [s.st_size, s.st_mtime_ns]
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(262144), b""):
            digest.update(block)
    return digest.hexdigest()


def fingerprint(path, category):
    """Folders and pages are stored as one digest, because the log should not collect the names of the files around them."""
    found = listing(path, category)
    if isinstance(found, dict):
        return hashlib.sha256(json.dumps(sorted(found.items())).encode()).hexdigest()
    return found


def unchanged(path, item):
    # Versions before 1.0.3 stored the whole listing.
    check = listing if isinstance(item["fingerprint"], dict) else fingerprint
    return check(path, item["kind"]) == item["fingerprint"]


class References(HTMLParser):
    def __init__(self):
        super().__init__()
        self.refs = []

    def handle_starttag(self, tag, attrs):
        for key, val in attrs:
            if val and key in ("src", "href", "poster", "data", "xlink:href"):
                self.refs.append(val)
            if key == "srcset" and val:
                # An address ends at a space. Commas inside it belong to it.
                self.refs.extend(re.findall(r"([^\s,]\S*?)(?:,+(?=\s|$)|(?=\s|$)[^,]*)", val))


def plain(ref):
    """A reference without login data, query and fragment, which may carry secrets that do not belong in the log."""
    ref = re.split(r"[?#]", ref, maxsplit=1)[0]
    ref = re.sub(r"^(\s*(?:[a-z][a-z0-9+.-]*:)?[/\\]{2,})[^/\\]*@", r"\1", ref, flags=re.I)
    # The same with encoded slashes, which then also end the host.
    return re.sub(r"^(\s*(?:[a-z][a-z0-9+.-]*:)?(?:[/\\]|%2f|%5c){2})(?:(?!%2f|%5c)[^/\\])*@", r"\1", ref, flags=re.I)


def warnings(path):
    out = ["This page can read its entire folder. Move it out of Downloads before registering."]
    html = path.read_text("utf8", errors="replace")
    parser = References()
    parser.feed(html)
    for ref in parser.refs + re.findall(r"""url\(\s*['"]?([^'")]+)""", html, re.I):
        try:
            url = urlsplit(ref)
            address = unquote(ref).strip().replace("\\", "/")
            if address.startswith("//"):
                # Never touch it. On Windows this may be a network share, and opening one can send login data.
                out.append("External reference, not checked: " + plain(ref))
            elif url.scheme == "file" or re.match(r"^[a-zA-Z]:", address):
                out.append("Local absolute reference: " + plain(ref))
            elif not url.scheme and not url.netloc and url.path:
                target = (path.parent / unquote(url.path)).resolve()
                if not target.is_relative_to(path.parent):
                    out.append("Outside folder: " + plain(ref))
                elif not target.is_file():
                    out.append("Missing: " + plain(ref))
        except (OSError, ValueError, RuntimeError):
            out.append("Invalid reference: " + plain(ref))
    return out


@contextmanager
def locked(home):
    home.mkdir(parents=True, exist_ok=True)
    with (home / "write.lock").open("a+b") as stream:
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX)
        yield


REPAIRED = 1_000_000  # More changes than one item collects, so no revision noted before a repair comes round again.
ABANDONED = b"\t\n"  # Ends an interrupted line. JSON written here never has a raw tab, so it is no complete record.


class Conflict(Exception):
    def __init__(self, current):
        self.current = current


class Damaged(ValueError):
    """The log cannot be replayed safely. Nothing is guessed or rewritten."""

    def __init__(self, log, line):
        self.log, self.line = str(log), line
        super().__init__(f"Damaged record on line {line} of {log}. Nothing was changed. "
                         "See 'Repairing the log' in README.md")


def validate(key, note, item):
    if not isinstance(note, dict) or not isinstance(note.get("text"), str):
        raise ValueError("Invalid note")
    if len(note["text"]) > 100000:
        raise ValueError("Maximum 100000 characters")
    if item["kind"] == "survey":
        return survey.validate(key, note, item["survey"])
    if note.keys() - {"text", "file", "start", "end", "mark"}:
        raise ValueError("Unknown note field")
    category = item["kind"]
    if "file" in note:
        name = note["file"]
        if category != "folder" or not isinstance(name, str) or not name or re.search(r"[/\\:]", name) or name.startswith("."):
            raise ValueError("Invalid file")
        category = kind(name)
    for key in ("start", "end"):
        if key in note:
            t = note[key]
            if category != "video" or type(t) not in (float, int) or not math.isfinite(t) or t < 0 or round(t, 3) != t:
                raise ValueError("Invalid time")
    if "end" in note and ("start" not in note or note["start"] > note["end"]):
        raise ValueError("Invalid interval")
    if "mark" in note:
        m = note["mark"]
        if category not in ("image", "video") or not isinstance(m, dict):
            raise ValueError("Invalid mark")
        if any(type(m.get(k)) is not int or m[k] <= 0 for k in ("width", "height")):
            raise ValueError("Invalid dimensions")
        if set(m) not in ({"x", "y", "width", "height"}, {"x", "y", "x2", "y2", "width", "height"}):
            raise ValueError("Invalid coordinates")
        for k in m.keys() - {"width", "height"}:
            if type(m[k]) not in (float, int) or not 0 <= m[k] <= 1:
                raise ValueError("Invalid coordinates")


def torn(line, number):
    """True for the beginning of record `number`, as an interrupted write leaves it."""
    start = b'{"number":%d,' % number
    if not start.startswith(line.replace(b" ", b"")[:len(start)]):
        return False
    rest = re.sub(rb'"(?:[^"\\]|\\.)*"', b"", line)
    return b'"' in rest or rest.count(b"{") > rest.count(b"}")


def check_event(items, e):
    """Refuse a record that parses but is not one this program writes."""
    op, texts = e["op"], []
    if op == "lost":
        return
    if op == "add":
        obj = e["item"]
        texts = [e["id"], e["at"], *(obj[k] for k in ("title", "project", "by", "ask", "key", "path"))]
        if e["id"] in items or obj["kind"] not in (*TYPES, "folder", "url", "other", "survey"):
            raise ValueError("Invalid registration")
        if obj["kind"] != "url" and (type(obj["relative"]) is not bool or "fingerprint" not in obj):
            raise ValueError("Invalid registration")
        texts.extend(obj.get("warnings", []))
        texts.append(obj.get("origin", ""))
        if obj["kind"] == "survey":
            survey.check(obj["survey"])
    elif op == "withdraw":
        texts = [e["reason"]]
    elif op in ("draft", "save", "approve", "return", "pending", "answer"):
        notes = [n for n in e["changes"].values() if n is not None]
        if op != "draft":
            notes.extend(e["published"].values())
        texts = [e["uid"], *(n["text"] for n in notes)]
    elif op != "done":
        raise ValueError("Unknown action")
    if not all(isinstance(x, str) for x in texts):
        raise ValueError("Invalid field")


def apply_event(items, e):
    check_event(items, e)
    rid, op = e.get("id"), e["op"]
    if op == "lost":
        # Placeholder written by hand while repairing a damaged log. It does not say which item lost a change, so
        # every item moves on. Otherwise a revision read before the repair could later stand for unread feedback.
        for item in items.values():
            item["revision"] += REPAIRED
            item["settled"] = item["revision"]
        return
    if op == "add":
        if "warnings" in e["item"]:
            # Earlier versions stored references in full.
            e["item"]["warnings"] = [a + sep + plain(b) for a, sep, b in
                                     (w.partition(": ") for w in e["item"]["warnings"])]
        items[rid] = dict(e["item"], id=rid, created=e["at"], next=None, revision=0, settled=0, base=None,
                          notes={}, drafts={}, labels={}, decision="pending", retracted=False, done=False, withdrawn=False)
        if e["item"]["prev"]:
            items[e["item"]["prev"]]["next"] = rid
        return
    item = items[rid]
    if op in ("withdraw", "done"):
        item["withdrawn" if op == "withdraw" else "done"] = True
        if op == "withdraw":
            item["reason"] = e["reason"]
        return
    item["revision"] += 1
    item["base"] = e["uid"]
    item["drafts"].update(e["changes"])
    # Short numbers follow first appearance in the log, so a removed one is never reused.
    for key, note in e["changes"].items():
        if key != "whole" and note is not None and item["kind"] != "survey":
            item["labels"].setdefault(key, len(item["labels"]) + 1)
    if op != "draft":
        item["settled"] = item["revision"]  # Last revision that a reader of finalized feedback must have seen.
        item["notes"] = e["published"]
        item["drafts"] = {}
        item["done"] = False
        if op != "save":
            # Taking a decision back is news for whoever read it.
            item["retracted"] = op == "pending" and (item["retracted"] or item["decision"] != "pending")
            item["decision"] = op
        if op == "answer":
            item["answered"] = e["at"]


def merged(item, changes):
    return {k: v for k, v in {**item["notes"], **item["drafts"], **changes}.items()
            if v and (v["text"].strip() or v.get("choice"))}


def lookup(items, rid):
    if rid not in items:
        raise ValueError(f"Unknown review: {rid}")
    return items[rid]


class Store:
    def __init__(self, home):
        self.home = Path(home)
        self.cfg = config(self.home)
        self.log = self.home / "events.jsonl"

    def read(self):
        try:
            raw = self.log.read_bytes()
        except FileNotFoundError:
            if self.log.is_symlink() or os.path.lexists(self.log):
                raise
            raw = b""
        items, events, skipped = {}, [], []
        lines = raw.split(b"\n")
        for index, line in enumerate(lines, 1):
            if not line.strip():
                continue
            try:
                e = json.loads(line)
            except ValueError:
                # A torn tail remains in place after later appends. A missing
                # committed record still causes the sequence check to fail.
                logging.warning("Skipping incomplete event line %d", index)
                skipped.append(index)
                if not torn(line.rstrip(), len(events) + 1):
                    raise Damaged(self.log, skipped[0])
                continue
            if not isinstance(e, dict) or e.get("number") != len(events) + 1:
                raise Damaged(self.log, skipped[0] if skipped else index)
            try:
                apply_event(items, e)
            except (KeyError, TypeError, AttributeError, ValueError) as exc:
                raise Damaged(self.log, index) from exc
            events.append(e)
            skipped = []
        # The line break is written last, so a record that has one was complete
        # and may already have been read. The next write marks a torn line.
        if skipped and skipped[-1] != len(lines) and not lines[skipped[-1] - 1].endswith(ABANDONED[:1]):
            raise Damaged(self.log, skipped[0])
        return items, events, raw

    def snapshot(self):
        with locked(self.home):
            return self.read()[:2]

    def write(self, op, rid=None, **args):
        with locked(self.home):
            items, events, raw = self.read()
            e = dict(number=len(events)+1, op=op, at=datetime.now(timezone.utc).isoformat())
            if op == "add":
                if not args["title"].strip():
                    raise ValueError("Title required")
                rid = f"R-{len(items)+1}"
                prev = args.get("prev")
                old = lookup(items, prev) if prev else {}
                if old.get("next"):
                    while old["next"]:
                        old = items[old["next"]]
                    raise ValueError("Latest version: " + old["id"])
                obj = dict(title=args["title"], prev=prev, key=secrets.token_hex(24))
                for k in ("project", "by", "ask"):
                    obj[k] = args.get(k) if args.get(k) is not None else old.get(k, "")
                if args.get("origin"):
                    obj["origin"] = args["origin"]
                src = args["source"]
                if re.match(r"^https?://", src, re.I):
                    url = urlsplit(src)
                    if not url.hostname or any(c.isspace() for c in src):
                        raise ValueError("Invalid URL")
                    _ = url.port
                    obj.update(kind="url", path=src)
                else:
                    if "://" in src or not src or src.startswith(("\\\\", "//")):
                        raise ValueError("Only HTTP(S) URLs are supported")
                    p = Path(src).expanduser().resolve(strict=True)
                    if not visible(p) or not (p.is_file() or p.is_dir()):
                        raise ValueError("Unsupported path")
                    cat = "folder" if p.is_dir() else kind(p)
                    questions = survey.load(p) if cat == "text" else None
                    if questions:
                        # Kept in the log, so answers always belong to the wording that was shown.
                        cat, obj["survey"] = "survey", questions
                    root = self.root(obj)
                    rel = root is not None and p.is_relative_to(root)
                    obj.update(path=str(p.relative_to(root) if rel else p), relative=rel,
                               kind=cat, fingerprint=fingerprint(p, cat))
                    if cat == "web":
                        obj["warnings"] = warnings(p)
                    if questions:
                        obj["warnings"] = survey.notices(questions, p.parent)
                e["item"] = obj
            else:
                item = lookup(items, rid)
                # A page may still hold work for an item of an earlier log that had the same ID.
                if "key" in args and args["key"] != item["key"]:
                    raise ValueError("Different item")
                if op == "withdraw":
                    if not args["reason"].strip():
                        raise ValueError("Reason required")
                    e["reason"] = args["reason"]
                elif op == "done":
                    seen = args.get("revision")
                    if seen is None:
                        raise ValueError(f"done needs --revision N, the revision that list or show {rid} "
                                         "printed together with the comments you read")
                    if seen > item["revision"] or seen < 0:
                        raise ValueError(f"{rid} has no revision {seen}. Not closed. Read it again with show {rid}")
                    # Drafts do not block: finalizing them later reopens the item.
                    if seen < item["settled"]:
                        raise ValueError(f"New comments or a new decision were saved on {rid} after revision {seen}. "
                                         f"Not closed. Read it again with show {rid}, handle what is new, "
                                         "then use done with the revision shown there")
                    e["revision"] = seen
                else:
                    if op not in (("draft", "answer") if item["kind"] == "survey" else
                                  ("draft", "save", "approve", "return", "pending")):
                        raise ValueError("Invalid action")
                    uid = args.get("uid")
                    if not isinstance(uid, str) or not re.fullmatch(r"[\w-]{1,100}", uid):
                        raise ValueError("Invalid request ID")
                    for prior in events:
                        if prior.get("uid") == uid and prior.get("id") == rid:
                            return prior
                    if (type(args.get("revision")) is not int or args["revision"] != item["revision"]
                            or args.get("base", item["base"]) != item["base"]):
                        raise Conflict(item)
                    changes = args.get("changes")
                    if not isinstance(changes, dict):
                        raise ValueError("Invalid changes")
                    for key, note in changes.items():
                        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", key) or key in ("constructor", "__proto__"):
                            raise ValueError("Invalid note ID")
                        if note is not None:
                            validate(key, note, item)
                    e.update(uid=uid, changes=changes)
                    if op != "draft":
                        e["published"] = merged(item, changes)
                        if op == "return" and not e["published"]:
                            raise ValueError("A comment is required")
                        if op == "answer" and not e["published"]:
                            raise ValueError("An answer is required")
            e["id"] = rid
            prefix = ABANDONED if raw and not raw.endswith(b"\n") else b""
            with self.log.open("ab") as out:
                out.write(prefix + json.dumps(e, ensure_ascii=False, allow_nan=False).encode() + b"\n")
                out.flush()
                os.fsync(out.fileno())
            return e

    def export(self, rid):
        """Write the answer files of a survey from the log. Safe to repeat."""
        with locked(self.home):
            item = lookup(self.read()[0], rid)
            if item["kind"] != "survey" or item["decision"] != "answer":
                raise ValueError(f"{rid} has no survey answers that were handed in")
            return survey.export(item, self.path(item), self.cfg["language"])

    def root(self, item):
        root = self.cfg["projects"].get(item["project"], {}).get("root")
        return Path(root).expanduser().resolve() if root else None

    def path(self, item):
        p = Path(item["path"])
        if item.get("relative"):
            root = self.root(item)
            if not root or not (root / p).resolve().is_relative_to(root):
                raise ValueError("Missing or invalid project root")
            p = root / p
        return p

    def find(self, item):
        """Path of a local asset that is still there, otherwise None."""
        try:
            p = self.path(item)
            if visible(p) and (p.is_dir() if item["kind"] == "folder" else p.is_file()):
                return p
        except (OSError, ValueError, RuntimeError):
            pass
        return None

    def inspect(self, item):
        if item["kind"] == "url":
            return {"status": "url"}
        p = self.find(item)
        if p is None:
            return {"status": "missing"}
        try:
            result = dict(status="ok" if unchanged(p, item) else "changed",
                          name=p.name, location=str(p))
            if item["kind"] == "folder":
                def order(f):
                    num = re.match(r"\d+", f.name)
                    return (kind(f) != "text", int(num[0]) if num else float("inf"), f.name)
                result["files"] = [dict(name=f.name, kind=kind(f))
                                   for f in sorted(children(p), key=order) if f.is_file()]
                result["subfolders"] = subfolders(p)
            return result
        except (OSError, ValueError, RuntimeError, OverflowError):
            return {"status": "missing"}