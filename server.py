"""Loopback-only management and isolated content servers."""
import json
import os
import re
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from storage import BASE, Conflict, Damaged, kind, visible

MIME = dict(zip(
    "jpg jpeg png gif webp avif bmp mp4 webm mov m4v ogv mp3 wav ogg m4a flac aac opus html htm svg xhtml css js mjs json woff woff2".split(),
    ("image/jpeg image/jpeg image/png image/gif image/webp image/avif image/bmp "
     "video/mp4 video/webm video/quicktime video/mp4 video/ogg audio/mpeg audio/wav audio/ogg audio/mp4 "
     "audio/flac audio/aac audio/ogg text/html text/html image/svg+xml application/xhtml+xml text/css "
     "text/javascript text/javascript application/json font/woff font/woff2").split()))


def public(item, detail=False):
    hidden = {"fingerprint", "key", "settled", "retracted"}
    if not detail:
        hidden.update(("notes", "drafts", "labels", "survey"))
    return dict({k: v for k, v in item.items() if k not in hidden},
                writing=bool(item["drafts"]), commented=bool(item["notes"]))


def resolve_asset(store, item, parts, isolated):
    if not parts or any(not p or p.startswith(".") or re.search(r"[\\:\x00]", p)
                        or p.endswith((" ", ".")) for p in parts):
        raise ValueError("Invalid path")
    cat = item["kind"]
    if cat == "url" or (isolated and cat not in ("folder", "web")):
        raise ValueError("Invalid origin")
    source = store.path(item)
    if not visible(source):
        raise ValueError("Hidden source")
    root = source if cat == "folder" else source.parent
    if cat not in ("folder", "web", "survey") and parts != [source.name]:
        raise ValueError("Invalid file")
    if not isolated and (cat == "web" or (len(parts) != 1 and cat != "survey") or kind(parts[-1]) not in ("image", "video", "audio", "text")):
        raise ValueError("Invalid media")
    if cat == "survey" and "/".join(parts) not in [q.get("audio") for q in item["survey"]["questions"]]:
        raise ValueError("Not part of the survey")
    target = root
    for part in parts:
        target = target / part
        if not visible(target) or (os.name == "nt" and target.resolve().name.startswith(".")):
            raise ValueError("Hidden file")
    if not target.resolve().is_relative_to(root.resolve()) or not target.is_file():
        raise ValueError("Outside folder")
    return target


def undeclared_utf8(data):
    """True for HTML that is UTF-8 but does not say so, which browsers would misread."""
    if re.search(rb"<meta[^>]*charset", re.sub(rb"<!--.*?-->", b"", data, flags=re.S), re.I):
        return False
    try:
        data.decode("utf8")
    except UnicodeDecodeError:
        return False
    return True


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        if not self.server.isolated:
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                             "frame-src http: https:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        super().end_headers()

    def reply(self, value, code=200, mime="application/json; charset=utf-8"):
        body = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def drain(self, limit=1 << 20):
        """Read a refused body, or Windows resets the connection before the 403 arrives."""
        try:
            left = min(int(self.headers.get("Content-Length", "0")), limit)
        except ValueError:
            return
        self.connection.settimeout(2)
        while left > 0:
            block = self.rfile.read1(min(left, 65536))
            if not block:
                break
            left -= len(block)

    def dispatch(self):
        try:
            host = f"127.0.0.1:{self.server.server_port}"
            if self.headers.get_all("Host") != [host]:
                self.drain()
                return self.reply({"error": "Host"}, 403)
            if self.command == "POST":
                return self.post("http://" + host)
            return self.get()
        except (ConnectionError, TimeoutError):
            return
        except Conflict as err:
            self.reply({"current": public(err.current, True)}, 409)
        except Damaged as err:
            # Not a rejection: pages keep unsent work and retry after a repair.
            self.reply({"error": str(err), "log": err.log, "line": err.line}, 503)
        except (ValueError, TypeError, KeyError, OverflowError, RecursionError) as err:
            self.reply({"error": str(err)}, 400)
        except FileNotFoundError:
            self.reply({"error": "Missing"}, 404)
        except OSError as err:
            if getattr(err, "winerror", None) not in (10053, 10054):
                self.reply({"error": str(err)}, 500)

    do_POST = do_HEAD = do_GET = dispatch

    def post(self, origin):
        if (self.server.isolated or self.path != "/api/write" or
                self.headers.get_all("Origin") != [origin] or
                self.headers.get_all("X-Review-Token") != [self.server.token]):
            self.drain()
            return self.reply({"error": "Forbidden"}, 403)
        size = int(self.headers.get("Content-Length", "-1"))
        if size < 0:
            raise ValueError("Missing content length")
        data = json.loads(self.rfile.read(size))
        if not isinstance(data, dict) or data.get("op") not in ("save", "approve", "return", "pending", "draft", "answer"):
            raise ValueError("Invalid action")
        event = self.server.store.write(data["op"], data["id"], uid=data["uid"],
                                        revision=data["revision"], changes=data["changes"], key=data.get("key"),
                                        **({"base": data["base"]} if "base" in data else {}))
        result = {"number": event["number"]}
        if data["op"] == "answer":
            # The answers are safe in the log by now, so a failure here must not look like a refusal.
            try:
                result["files"] = self.server.store.export(data["id"])["files"]
            except (OSError, ValueError) as err:
                result["unwritten"] = str(err)
        self.reply(result)

    def get(self):
        store = self.server.store
        route = unquote(urlsplit(self.path).path, errors="strict")
        if not self.server.isolated:
            if route in ("/", "/app.js", "/strings.js", "/style.css"):
                file = BASE / "web" / (route[1:] or "index.html")
                return self.reply(file.read_bytes(), mime=MIME[file.suffix[1:]] + "; charset=utf-8")
            if route == "/api/session":
                return self.reply(dict(app="review-desk", token=self.server.token, config=store.cfg,
                                       desk=self.server.desk))
            if route == "/api/items":
                items, events = store.snapshot()
                rows = [dict(public(i), missing=not i["withdrawn"] and i["kind"] != "url" and store.find(i) is None)
                        for i in reversed(list(items.values()))]
                return self.reply(dict(number=len(events), items=rows))
            if route.startswith("/api/item/"):
                items, events = store.snapshot()
                rid = route[len("/api/item/"):]
                if rid not in items:
                    return self.reply({"error": f"Unknown review: {rid}"}, 404)
                obj = items[rid]
                result = dict(public(obj, True), **store.inspect(obj), key=obj["key"], history=[])
                while obj["prev"]:
                    obj = items[obj["prev"]]
                    result["history"].append(dict(id=obj["id"], decision=obj["decision"],
                                                  notes=obj["notes"], labels=obj["labels"],
                                                  survey=obj.get("survey")))
                return self.reply(result)
        if route.startswith("/asset/"):
            parts = route.split("/")
            items, _ = store.snapshot()
            obj = next((i for i in items.values() if i["key"] == parts[2]), None)
            if obj:
                try:
                    file = resolve_asset(store, obj, parts[3:], self.server.isolated)
                except (ValueError, OSError, RuntimeError):
                    return self.reply({"error": "Missing"}, 404)
                return self.stream(file)
        self.reply({"error": "Missing"}, 404)

    def stream(self, file):
        with file.open("rb") as source:
            size = os.fstat(source.fileno()).st_size
            start, end = 0, size - 1
            header = self.headers.get("Range")
            if header:
                match = re.fullmatch(r"bytes=(\d*)-(\d*)", header)
                if match and any(match.groups()):
                    a, b = match.groups()
                    start = int(a) if a else max(0, size - int(b))
                    if a and b:
                        end = min(int(b), end)
                else:
                    start = size
                if start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.end_headers()
                    return
            self.send_response(206 if header else 200)
            if header:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end-start+1))
            mime = MIME.get(file.suffix[1:].lower(), "application/octet-stream")
            if not self.server.isolated and kind(file) == "text":
                mime = "text/plain; charset=utf-8"
            elif mime == "text/html" and undeclared_utf8(file.read_bytes()):
                mime += "; charset=utf-8"
            self.send_header("Content-Type", mime)
            self.end_headers()
            if self.command != "HEAD":
                source.seek(start)
                left = end-start+1
                while left:
                    block = source.read(min(left, 262144))
                    if not block:
                        break
                    self.wfile.write(block)
                    left -= len(block)


class Server(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"

    def __init__(self, store, isolated=False, port=None):
        self.store, self.isolated = store, isolated
        self.token = secrets.token_hex(32)
        self.desk = str(store.home.resolve())
        if port is None:
            port = store.cfg["content_port" if isolated else "port"]
        try:
            super().__init__(("127.0.0.1", port), Handler)
        except OSError as err:
            raise OSError(f"Cannot bind port {port}: {err}") from err


def serve(store, report, free=False):
    """Serve until interrupted. With free=True, use any idle ports."""
    import http.client
    port = store.cfg["port"]
    try:
        main = Server(store, port=0 if free else None)
    except OSError as err:
        failure = err
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
        try:
            conn.request("GET", "/api/session")
            other = json.loads(conn.getresponse().read(65536))
            if other.get("app") == "review-desk":
                if other.get("desk") == str(store.home.resolve()):
                    return report(dict(already_running=f"http://127.0.0.1:{port}/"))
                failure = OSError(f"Port {port} is serving another review-desk with data in {other.get('desk')}. "
                              "Set different ports in config.json")
        except (OSError, ValueError, AttributeError, http.client.HTTPException):
            pass
        finally:
            conn.close()
        raise failure
    with main, Server(store, True, 0 if free else None) as content:
        store.cfg.update(port=main.server_port, content_port=content.server_port)
        thread = threading.Thread(target=content.serve_forever, daemon=True)
        thread.start()
        try:
            report(dict(address=f"http://127.0.0.1:{main.server_port}/"))
            main.serve_forever()
        finally:
            content.shutdown()
            thread.join()