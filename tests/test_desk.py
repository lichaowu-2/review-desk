import http.client
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

import last_words
from review_desk import execute, main, parser
from server import Server, serve
from storage import BASE, Damaged, Store, listing, warnings
from survey import MARK, check


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.root = self.dir / "作品 space"
        self.root.mkdir()
        self.home = self.dir / "data"
        self.store = Store(self.home)
        self.servers = {}

    def start(self, isolated=False):
        server = Server(self.store, isolated, 0)
        worker = threading.Thread(target=server.serve_forever, args=(0.02,))
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)
        self.servers[isolated] = server
        return server

    def request(self, path, data=None, isolated=False, **headers):
        srv = self.servers.get(isolated) or self.start(isolated)
        conn = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
        try:
            if data is not None:
                headers.setdefault("Origin", f"http://127.0.0.1:{srv.server_port}")
                headers.setdefault("X-Review-Token", srv.token)
            conn.request("POST" if data is not None else "GET", path,
                         None if data is None else json.dumps(data).encode(), headers)
            resp = conn.getresponse()
            self.assertEqual(resp.getheader("Cache-Control"), "no-store")
            if isolated:
                self.assertEqual(resp.getheader("Referrer-Policy"), "no-referrer")
            return resp.status, resp.read(), resp.headers
        finally:
            conn.close()

    def api(self, path, data=None, expect=200, **headers):
        code, body, _ = self.request(path, data, **headers)
        self.assertEqual(code, expect, body)
        return json.loads(body)

    def cli(self, *args):
        return execute(self.store, parser().parse_args([*args,"--json"]))

    def add(self, name="图 片.jpg", content=b"sample", *args):
        p = self.root / name
        p.write_bytes(content)
        return self.cli("add", str(p), "--title", "测试 甲", *args)["id"]

    def detail(self, rid="R-1"):
        return self.api("/api/item/"+rid)

    def write(self, op, rev, changes=None, expect=200, rid="R-1", uid=None, **headers):
        self.keys = getattr(self, "keys", {})
        if rid not in self.keys:
            self.keys[rid] = self.store.snapshot()[0][rid]["key"]
        payload = dict(id=rid, op=op, uid=uid or f"u{rev}-{op}", revision=rev, changes=changes or {}, key=self.keys[rid])
        return self.api("/api/write", payload, expect, **headers)


class DeskTest(Fixture):
    def test_types_and_unicode(self):
        for ext, kind in zip(("jpg","mp4","wav","html","svg","txt"),("image","video","audio","web","web","text")):
            name = "文件 名."+ext
            obj = self.detail(self.add(name))
            self.assertEqual(obj["kind"],kind)
            self.assertEqual(obj["title"],"测试 甲")
            path = "/asset/"+obj["key"]+"/"+quote(name)
            self.assertEqual(self.request(path,isolated=kind=="web")[:2],(200,b"sample"))
            if kind == "web":
                self.assertEqual(self.request(path)[0],404)
        self.add("10.jpg")
        self.add("2.jpg")
        folder = self.detail(self.cli("add",str(self.root),"--title","目录")["id"])
        self.assertEqual([f["name"] for f in folder["files"][:3]],["文件 名.txt","2.jpg","10.jpg"])
        url = self.detail(self.cli("add","https://example.invalid","--title","URL")["id"])
        self.assertEqual(url["status"],"url")
        self.assertEqual(len(self.cli("list","--all")),10)
        self.assertEqual(len(self.api("/api/items")["items"]),10)
        with self.assertRaises(FileNotFoundError):
            self.cli("add",str(self.root/"absent"),"--title","x")
        with self.assertRaises(ValueError):
            self.cli("add","ftp://example.invalid","--title","x")
        for path in ("/","/app.js","/style.css","/strings.js"):
            code, _, headers = self.request(path)
            self.assertEqual(code,200)
            self.assertEqual(headers["X-Frame-Options"],"DENY")

    def test_draft_save_done_withdraw(self):
        rid = self.add()
        self.assertFalse(self.cli("list"))
        self.assertTrue(self.cli("list","--pending"))
        changes = {"whole":{"text":"草稿"}}
        self.write("draft",0,changes)
        self.assertTrue(self.cli("list")[0]["writing"])
        for args in (("list",),("show",rid),("events",rid)):
            self.assertNotIn("草稿",str(self.cli(*args)))
        self.write("save",1)
        self.assertIn("草稿",str(self.cli("list")))
        self.cli("done",rid,"--revision","2")
        self.assertFalse(self.cli("list"))
        # A draft alone does not reopen a closed item. Finalizing it does.
        self.write("draft",2,{"whole":{"text":"编辑中"}})
        self.assertFalse(self.cli("list"))
        row = self.cli("show",rid)
        self.assertEqual(row["notes"],changes)
        self.assertTrue(row["writing"])
        self.write("return",3)
        self.assertTrue(self.cli("list"))
        self.assertEqual(self.detail()["notes"]["whole"]["text"],"编辑中")
        self.write("approve",4,{"whole":None})
        self.assertFalse(self.detail()["notes"])
        self.cli("withdraw",rid,"--reason","重复")
        self.assertFalse(self.cli("list","--all"))
        self.assertTrue((self.root/"图 片.jpg").exists())
        self.assertEqual(self.cli("events",rid,"--after","7")[0]["reason"],"重复")

    def test_done_names_what_was_read(self):
        rid = self.add()
        self.write("return",0,{"whole":{"text":"first"}})
        seen = str(self.cli("list")[0]["revision"])
        self.write("save",1,{"n2":{"text":"second"}})
        size = self.store.log.stat().st_size
        with self.assertRaisesRegex(ValueError,"after revision 1.*show R-1"):
            self.cli("done",rid,"--revision",seen)
        for extra, message in (((),"needs --revision"),(("--revision","9"),"no revision 9"),
                               (("--revision","-1"),"no revision -1")):
            with self.assertRaisesRegex(ValueError,message):
                self.cli("done",rid,*extra)
        self.assertEqual(self.store.log.stat().st_size,size)
        row = self.cli("list")[0]
        self.assertIn("second",str(row["notes"]))
        self.assertEqual(self.cli("show",rid)["revision"],row["revision"])
        # A bare decision counts as well.
        self.write("approve",2)
        with self.assertRaisesRegex(ValueError,"after revision 2"):
            self.cli("done",rid,"--revision",str(row["revision"]))
        self.assertNotIn("draft_status",self.cli("done",rid,"--revision","3"))
        self.assertFalse(self.cli("list"))

    def test_done_with_draft(self):
        rid = self.add()
        self.write("return",0,{"whole":{"text":"first"}})
        # Typing after the read must not keep the item open for ever.
        self.write("draft",1,{"n2":{"text":"secret"}})
        result = self.cli("done",rid,"--revision","1")
        self.assertIn("draft remains",result["draft_status"])
        self.assertNotIn("secret",str(result))
        self.assertFalse(self.cli("list"))
        self.write("save",2)
        self.assertIn("secret",str(self.cli("list")[0]["notes"]))
        # A draft seen as unfinished and finalized since is new feedback.
        self.write("draft",3,{"n3":{"text":"third"}})
        seen = self.cli("list")[0]["revision"]
        self.write("save",4)
        with self.assertRaisesRegex(ValueError,"after revision 4"):
            self.cli("done",rid,"--revision",str(seen))

    def test_add_says_what_is_not_shown(self):
        self.assertNotIn("warnings",self.cli("add",str(self.root),"--title","empty"))
        (self.root/"inner"/"deep").mkdir(parents=True)
        (self.root/"inner"/"hidden.jpg").write_bytes(b"x")
        (self.root/".git").mkdir()
        (self.root/"a.pdf").write_bytes(b"x")
        found = self.cli("add",str(self.root/"a.pdf"),"--title","pdf")
        self.assertIn("cannot display this file type",str(found.get("warnings")))
        found = self.cli("add",str(self.root),"--title","folder")
        self.assertIn("cannot display: 1",found["warnings"][0])
        self.assertIn("Subfolders not listed: 1",found["warnings"][1])
        self.assertEqual(self.detail(found["id"])["subfolders"],["inner"])
        self.store.cfg["language"] = "zh"
        self.assertIn("1 个子文件夹",str(self.cli("add",str(self.root),"--title","folder")["warnings"]))

    def test_network_references_are_not_touched(self):
        page = self.root/"page.html"
        refs = [r"\\share.invalid\s\a.png", r"/\share.invalid\s\b.png", "%5C%5Cshare.invalid%5Cs%5Cc.png", "//share.invalid/d.png"]
        page.write_text("".join(f'<img src="{x}">' for x in refs) + '<img src="gone.png">',"utf8")
        touched = []
        resolve, is_file = Path.resolve, Path.is_file
        def watch(real):
            def call(path,*args,**kwargs):
                touched.append(str(path))
                return path if "share.invalid" in str(path) else real(path,*args,**kwargs)
            return call
        with mock.patch.object(Path,"resolve",watch(resolve)), mock.patch.object(Path,"is_file",watch(is_file)):
            found = warnings(page)
        self.assertFalse([x for x in touched if "share.invalid" in x])
        self.assertEqual([x for x in found if x.startswith("External")],["External reference, not checked: "+x for x in refs])
        self.assertIn("Missing: gone.png",found)

    def test_log_has_no_names_of_other_files(self):
        page, other = self.root/"page.html", self.root/"private name.txt"
        page.write_text("<p>x</p>","utf8")
        other.write_text("x","utf8")
        rid = self.cli("add",str(page),"--title","page")["id"]
        self.assertNotIn("private name",self.store.log.read_text("utf8"))
        self.assertEqual(self.detail(rid)["status"],"ok")
        # Records written by earlier versions hold the listing and still compare.
        item = dict(self.store.snapshot()[0][rid],fingerprint=json.loads(json.dumps(listing(page,"web"))))
        self.assertEqual(self.store.inspect(item)["status"],"ok")
        other.write_text("changed","utf8")
        self.assertEqual(self.store.inspect(item)["status"],"changed")
        self.assertEqual(self.detail(rid)["status"],"changed")

    def test_language_default(self):
        self.assertEqual(self.store.cfg["language"],"auto")
        self.add()
        self.write("draft",0,{"whole":{"text":"x"}})
        self.assertEqual(self.cli("list")[0]["draft_status"],"Draft in progress")

    def test_demo_language(self):
        self.home.mkdir()
        for content, expected in ((None,"auto"),('{"language":"en"}',"en"),('{"language":"zh"}',"zh"),("{","auto")):
            if content:
                (self.home/"config.json").write_text(content,"utf8")
            used = []
            with mock.patch("review_desk.serve",lambda store,*a,**k: used.append(store.cfg["language"])), \
                    mock.patch.object(sys,"argv",["review_desk.py","demo"]), \
                    mock.patch.dict(os.environ,REVIEW_DESK_HOME=str(self.home)):
                self.assertIsNone(main())
            self.assertEqual(used,[expected])

    def test_reject_and_limits(self):
        self.add()
        self.write("return",0,{"whole":{"text":"  "}},400)
        self.write("draft",0,{"whole":{"text":"字"*100001}},400)
        self.write("draft",0,{"whole":{"text":"字"*100000}})
        self.write("return",1)
        self.assertEqual(len(self.detail()["notes"]["whole"]["text"]),100000)

    def test_chain(self):
        rid = self.add("old.jpg",b"1","--project","p","--by","m","--ask","a")
        self.write("return",0,{"whole":{"text":"old"}})
        new = self.add("new.jpg",b"1","--prev",rid)
        self.assertEqual(self.detail()["next"],new)
        self.assertEqual(self.detail(new)["by"],"m")
        self.write("save",1,{"whole":{"text":"later"}})
        self.assertEqual(self.detail(new)["history"][0]["notes"]["whole"]["text"],"later")
        self.assertEqual(len(self.cli("list","--all")),2)
        with self.assertRaisesRegex(ValueError,new):
            self.add("fork.jpg",b"1","--prev",rid)

    def test_restart_dedup_conflict(self):
        self.add()
        changes = {"whole":{"text":"one"}}
        self.write("draft",0,changes)
        old = self.api("/api/session")["token"]
        self.servers[False].shutdown()
        self.start()
        self.write("draft",0,changes,403,**{"X-Review-Token":old})
        token = self.api("/api/session")["token"]
        self.write("draft",0,changes,**{"X-Review-Token":token})
        self.assertEqual(len(self.cli("events","R-1")),2)
        error = self.write("draft",0,{"whole":{"text":"two"}},409,uid="other")
        self.assertEqual(error["current"]["drafts"],changes)
        self.write("save",1)
        self.assertEqual(self.detail()["notes"],changes)

    def test_concurrent_and_tail(self):
        path = self.root/"并发.txt"
        path.write_bytes(b"x")
        cmd = [sys.executable,"-B",str(BASE/"review_desk.py"),"add",str(path),"--title","并发","--json"]
        env = dict(os.environ,REVIEW_DESK_HOME=str(self.home))
        procs = [subprocess.Popen(cmd,env=env,stdout=subprocess.PIPE) for _ in range(2)]
        rows = [json.loads(p.communicate(timeout=20)[0]) for p in procs]
        self.assertEqual({r["id"] for r in rows},{"R-1","R-2"})
        with self.store.log.open("ab") as out:
            out.write(b'{"number":3,"op":')
        with self.assertLogs(level="WARNING"):
            self.assertEqual(len(self.cli("list","--all")),2)
            self.assertEqual(self.add(),"R-3")
            self.assertEqual(len(self.cli("list","--all")),3)

    def test_changed_moved(self):
        self.home.mkdir()
        def configure(root):
            data = {"language":"zh","projects":{"p":{"root":str(root)}}}
            (self.home/"config.json").write_text(json.dumps(data),"utf8")
            self.store = Store(self.home)
        configure(self.root)
        rid = self.add("a.jpg",b"old","--project","p")
        self.write("approve",0,{"whole":{"text":"OK"}})
        new = self.dir/"new"
        self.root.rename(new)
        configure(new)
        show = self.cli("show",rid)
        self.assertEqual(show["path"],"a.jpg")
        self.assertEqual(show["status"],"ok")
        self.assertIn("OK",str(show["notes"]))
        (new/"a.jpg").write_bytes(b"new")
        self.servers[False].store = self.store
        self.assertEqual(self.detail()["status"],"changed")
        self.assertIn("登记以后",self.cli("show",rid)["warning"])

    def test_paths(self):
        self.add("demo.html",b'<img src="missing.png"><img src="../other"><a href="file:///z">')
        page = self.detail()
        self.assertEqual(len(page["warnings"]),4)
        (self.root/".secret").write_bytes(b"x")
        (self.dir/"other").write_bytes(b"x")
        base = "/asset/"+page["key"]+"/"
        for part in ("../other","%2e%2e/other",".secret","%5c..%5cother","","C:/x","demo.html:stream"):
            self.assertEqual(self.request(base+part,isolated=True)[0],404)
        self.add("a.html")
        other = self.detail("R-2")
        self.assertNotEqual(other["key"],page["key"])
        self.assertEqual(self.request("/asset/"+("0"*48)+"/a.html",isolated=True)[0],404)
        single = self.detail(self.add("single.jpg"))
        self.add("another.jpg")
        self.assertEqual(self.request("/asset/"+single["key"]+"/another.jpg")[0],404)

    def test_link(self):
        target = self.dir/"outside.txt"
        target.write_bytes(b"private")
        link = self.root/"linked"
        outside = self.dir/"outside"
        outside.mkdir()
        target.rename(outside/"file.txt")
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(outside), str(link))
            self.addCleanup(link.rmdir)
        else:
            link.symlink_to(outside, target_is_directory=True)
        self.assertTrue((link/"file.txt").is_file())
        page = self.detail(self.add("page.html"))
        self.assertEqual(self.request("/asset/"+page["key"]+"/linked/file.txt",isolated=True)[0],404)

    def test_config_and_io(self):
        self.home.mkdir()
        for key, value in (("port",0),("content_port",8765),("language","fr"),("projects",[])):
            (self.home/"config.json").write_text(json.dumps({key:value}),"utf8")
            with self.assertRaisesRegex(ValueError,key):
                Store(self.home)
        self.store.log.mkdir()
        with self.assertRaises(OSError):
            self.store.snapshot()

    def test_interrupted_line_with_newline(self):
        self.add()
        with self.store.log.open("ab") as out:
            out.write(b'{"number": 2, "op": "add", "at": "20')
        with self.assertLogs(level="WARNING"):
            self.assertEqual(self.add(),"R-2")
            self.assertEqual(len(self.cli("list","--all")),2)
        good = self.store.log.read_bytes()
        # Only the start of the next record counts as an interrupted write.
        for tail in (b'{"junk":', b'{"number": 9, "op"', b'{"number": 3, "op": "done"}}', b'{"number": 3, "op": "do\n'):
            self.store.log.write_bytes(good+tail)
            with self.assertLogs(level="WARNING"), self.assertRaisesRegex(Damaged,"line 4 of"):
                self.add()
            self.assertEqual(self.store.log.read_bytes(),good+tail)

    def test_retry_interrupted_again(self):
        self.add()
        base = self.store.log.read_bytes()
        # Cut the first write, then the write that continues after it, at every possible byte.
        for tail in (b'{', b'{"num', b'{"number": 2, ', b'{"number": 2, "op": "add", "at": "20'):
            self.store.log.write_bytes(base+tail)
            with self.assertLogs(level="WARNING"):
                self.add("b.jpg")
            full = self.store.log.read_bytes()
            for cut in range(len(base+tail), len(full)):
                self.store.log.write_bytes(full[:cut])
                with self.assertLogs(level="WARNING"):
                    logging.warning("cut %d", cut)
                    items = self.store.read()[0]
                    self.assertIn(len(items),(1,2))
                    if cut < len(base+tail)+20 or cut > len(full)-4:
                        self.add("c.jpg")
                        self.assertEqual(len(self.store.read()[0]),len(items)+1)
        # A complete record that was damaged still stops the desk.
        bad = base+b'{"number": 2, "op": "done", "id": "R-1"]\n'
        self.store.log.write_bytes(bad)
        with self.assertLogs(level="WARNING"), self.assertRaisesRegex(Damaged,"line 2 of"):
            self.add()
        self.assertEqual(self.store.log.read_bytes(),bad)

    def test_damaged_records_are_not_results(self):
        self.add()
        self.write("approve",0)
        self.write("return",1,{"whole":{"text":"latest"}})
        good = self.store.log.read_bytes()
        cases = [(good.replace(b'"return"',b'"retXrn"'),3), (good.replace(b'"published"',b'"publXshed"'),2),
                 (good.replace(b'"text": "latest"',b'"text": 12345678'),3), (good.replace(b'"title"',b'"tXtle"'),1),
                 (good.replace(b'{"number": 2',b'!{"number": 2').replace(b'{"number": 3',b'!{"number": 3'),2),
                 (good.replace(b'{"number": 3',b'!{"number": 3'),3)]
        for bad, line in cases:
            self.assertNotEqual(bad,good)
            self.store.log.write_bytes(bad)
            for args in (("list",),("done","R-1","--revision","2"),("add",str(self.root),"--title","x")):
                with self.assertRaisesRegex(Damaged,f"line {line} of"):
                    self.cli(*args)
            self.assertEqual(self.store.log.read_bytes(),bad)

    def test_other_item_with_same_id(self):
        self.add()
        old = self.detail()["key"]
        self.write("draft",0,{"whole":{"text":"private"}},uid="same")
        self.store.log.rename(self.home/"old.jsonl")
        self.add("new.jpg")
        for key in ({"key":old},{}):
            error = self.api("/api/write",dict(id="R-1",op="approve",uid="same",revision=0,changes={},**key),400)
            self.assertEqual(error["error"],"Different item")
        self.assertEqual(len(self.cli("events","R-1")),1)

    def test_no_credentials_in_warnings(self):
        page = self.root/"page.html"
        refs = ["gone.png?token=SECRET","gone.png#SECRET","//user:SECRET@host.invalid/a@2x.png?k=SECRET",
                "%5C%5Cuser:SECRET@host.invalid%5Ca@2x.png","file://user:SECRET@host.invalid/a.png?SECRET",
                "../a.png?SECRET","file://[SECRET@bad?SECRET"]
        page.write_text("".join(f'<img src="{x}">' for x in refs)+"<style>a{background:url(b.png?SECRET)}</style>","utf8")
        found = self.cli("add",str(page),"--title","page")["warnings"]
        self.assertEqual(len(found),9)
        self.assertNotIn("SECRET",str(found))
        for kept in ("Missing: gone.png","External reference, not checked: //host.invalid/a@2x.png",
                     "External reference, not checked: %5C%5Chost.invalid%5Ca@2x.png","Outside folder: ../a.png"):
            self.assertIn(kept,found)
        self.assertNotIn(b"SECRET",self.store.log.read_bytes())
        # Records written by earlier versions hold the full reference.
        self.store.log.write_bytes(self.store.log.read_bytes().replace(b"Missing: gone.png",b"Missing: gone.png?token=SECRET"))
        for args in (("list","--all"),("show","R-1"),("events","R-1")):
            self.assertIn("Missing: gone.png",str(self.cli(*args)))
            self.assertNotIn("SECRET",str(self.cli(*args)))
        self.assertNotIn("SECRET",str(self.detail()))

    def test_credentials_in_unusual_references(self):
        page = self.root/"page.html"
        page.write_text('''<img src="//user:DEMO%2FSECRET@host.invalid/a"><img src="///user:SECRET@host.invalid/b">
            <img srcset="a.png?x=first,SECRET 1x, b.png?y=SECRET,SECRET, c.png 2x,d.png 3x,
            data:image/png;base64,SECRET 4x">''',"utf8")
        found = self.cli("add",str(page),"--title","page")["warnings"]
        self.assertEqual(found[1:],["External reference, not checked: //host.invalid/a",
                                    "External reference, not checked: ///host.invalid/b",
                                    "Missing: a.png","Missing: b.png","Missing: c.png","Missing: d.png"])
        self.assertNotIn(b"SECRET",self.store.log.read_bytes())

    def test_retracted_decision_is_listed(self):
        rid = self.add()
        self.write("pending",0)
        self.assertFalse(self.cli("list"))
        self.write("approve",1)
        self.cli("done",rid,"--revision","2")
        self.write("pending",2)
        self.assertEqual([r["decision"] for r in self.cli("list")],["pending"])
        self.cli("done",rid,"--revision","3")
        self.assertFalse(self.cli("list"))

    def test_queued_conflict(self):
        self.add()
        self.write("draft",0,{"whole":{"text":"first"}},uid="first")
        self.api("/api/write",dict(id="R-1",op="save",revision=1,base="other",
                                   uid="second",changes={},key=self.detail()["key"]),409)
        self.assertFalse(self.detail()["notes"])

    def test_missing_item_and_folders(self):
        self.add("removed.jpg")
        (self.root/"removed.jpg").unlink()
        self.add("sound.wav")
        self.assertEqual(self.detail()["status"],"missing")
        self.assertEqual(self.detail("R-2")["status"],"ok")
        self.assertEqual(len(self.api("/api/items")["items"]),2)
        self.write("draft",0,{"a":{"text":"x","start":1}},400,rid="R-2")
        folder = self.cli("add",str(self.root),"--title","folder")["id"]
        note = {"clip":{"file":"sound.wav","text":"volume"}}
        self.write("save",0,note,rid=folder)
        self.assertEqual(self.detail(folder)["notes"],note)
        self.add("new.txt")
        self.assertEqual(self.detail(folder)["status"],"changed")

    def test_ports(self):
        active = self.start()
        self.store.cfg["port"] = active.server_port
        output = []
        serve(self.store,output.append)
        self.assertIn(str(active.server_port),output[0]["already_running"])
        occupied = self.start(True)
        self.store.cfg["port"] = occupied.server_port
        with self.assertRaisesRegex(OSError,str(occupied.server_port)):
            serve(self.store,output.append)

    def test_origins(self):
        self.add()
        isolated = self.start(True)
        self.write("approve",0,expect=403,Origin=f"http://127.0.0.1:{isolated.server_port}")
        self.write("approve",0,expect=403,Host="wrong")
        self.write("approve",0,expect=403,Origin="null")
        self.assertEqual(self.request("/api/write",{},True)[0],403)
        self.assertEqual(self.request("/api/session",isolated=True)[0],404)
        self.assertEqual(self.request("/",Host="localhost")[0],403)
        self.assertEqual(self.detail()["decision"],"pending")

    def test_range_and_time(self):
        self.add("a.mp4",b"0123456789")
        path = "/asset/"+self.detail()["key"]+"/a.mp4"
        code, body, headers = self.request(path,Range="bytes=2-5")
        self.assertEqual((code,body),(206,b"2345"))
        self.assertEqual(headers["Content-Range"],"bytes 2-5/10")
        self.assertEqual(self.request(path,Range="bytes=-3")[1],b"789")
        self.assertEqual(self.request(path,Range="bytes=10-")[0],416)
        self.write("save",0,{"id1":{"text":"here","start":65.25,"end":70,
            "mark":{"x":0.5,"y":0.3,"width":640,"height":480}}})
        self.assertEqual(self.detail()["notes"]["id1"]["start"],65.25)
        for args in (("list",),("show","R-1")):
            self.assertIn("1:05.250",str(self.cli(*args)))

    def test_damaged_log(self):
        for _ in range(3):
            self.add()
        self.keys = {"R-1": self.detail()["key"]}
        lines = self.store.log.read_bytes().split(b"\n")
        bad = b"\n".join([lines[0], lines[1][:30], *lines[2:]])
        self.store.log.write_bytes(bad)
        with self.assertLogs(level="WARNING"):
            for args in (("list",), ("add", str(self.root), "--title", "x")):
                with self.assertRaisesRegex(Damaged, "line 2 of"):
                    self.cli(*args)
            data = self.api("/api/items", expect=503)
            self.assertEqual((data["line"], data["log"]), (2, str(self.store.log)))
            # Not a 4xx, so a page keeps the work and retries.
            self.write("draft", 0, {"whole": {"text": "x"}}, 503)
        self.assertEqual(self.store.log.read_bytes(), bad)

    def test_repair_with_placeholder(self):
        self.add()
        self.write("draft", 0, {"whole": {"text": "one"}})
        self.write("save", 1, {"whole": {"text": "two"}})
        lines = self.store.log.read_bytes().split(b"\n")
        lines[1] = b'{"number":2,"op":"lost"}'
        self.store.log.write_bytes(b"\n".join(lines))
        self.assertIn("two", str(self.cli("show", "R-1")))
        self.assertEqual(len(self.cli("events", "R-1")), 2)
        self.write("approve", self.detail()["revision"])
        # A lost registration cannot be papered over.
        lines[0] = b'{"number":1,"op":"lost"}'
        self.store.log.write_bytes(b"\n".join(lines))
        with self.assertRaisesRegex(Damaged, "line 3 of"):
            self.cli("list")

    def test_repair_invalidates_earlier_revisions(self):
        rid = self.add()
        self.add("other.jpg")
        self.write("draft", 0, {"whole": {"text": "draft"}})
        self.write("save", 1, {"whole": {"text": "read"}})
        seen = str(self.cli("list")[0]["revision"])
        self.write("return", 2, {"whole": {"text": "unread"}})
        lines = self.store.log.read_bytes().split(b"\n")
        lines[2] = b'{"number":3,"op":"lost"}'
        self.store.log.write_bytes(b"\n".join(lines))
        with self.assertRaisesRegex(ValueError, "after revision 2"):
            self.cli("done", rid, "--revision", seen)
        row, = self.cli("list")
        self.assertIn("unread", str(row["notes"]))
        self.cli("done", rid, "--revision", str(row["revision"]))
        self.assertFalse(self.cli("list"))

    def test_repair_that_restores_feedback(self):
        rid = self.add()
        self.write("return", 0, {"whole": {"text": "never read"}})
        self.write("approve", 1, {"whole": None})
        self.write("draft", 2, {"whole": {"text": "draft"}})
        # What was read: approved, no comments. The repair brings the earlier return back.
        row, = self.cli("list")
        self.assertEqual((row["revision"], row["decision"], row["notes"]), (3, "approve", {}))
        lines = self.store.log.read_bytes().split(b"\n")
        lines[2] = b'{"number":3,"op":"lost"}'
        self.store.log.write_bytes(b"\n".join(lines))
        for seen in ("2", "3"):
            with self.assertRaisesRegex(ValueError, "Not closed"):
                self.cli("done", rid, "--revision", seen)
        row, = self.cli("list")
        self.assertIn("never read", str(row["notes"]))
        self.write("save", row["revision"])
        self.cli("done", rid, "--revision", str(row["revision"] + 1))
        self.assertFalse(self.cli("list"))

    def test_unreadable_log_is_not_empty(self):
        self.home.mkdir()
        for content in (b"\0" * 400, b"\0" * 90 + b"\n" + b"\0" * 90, b"rubbish"):
            self.store.log.write_bytes(content)
            with self.assertLogs(level="WARNING"), self.assertRaises(Damaged):
                self.add()
            self.assertEqual(self.store.log.read_bytes(), content)
        # The very first registration cut short still recovers.
        self.store.log.write_bytes(b'{"number": 1, "op"')
        with self.assertLogs(level="WARNING"):
            self.assertEqual(self.add(), "R-1")

    def test_short_numbers(self):
        self.add()
        spot = {"text": "x", "mark": {"x": 0, "y": 0, "width": 9, "height": 9}}
        self.write("draft", 0, {"whole": {"text": "w"}, "aa": spot})
        self.write("draft", 1, {"bb": spot})
        self.write("draft", 2, {"bb": None})
        self.write("save", 3, {"cc": spot})
        self.assertEqual(self.detail()["labels"], {"aa": 1, "bb": 2, "cc": 3})
        for row in (self.cli("list")[0], self.cli("show", "R-1")):
            self.assertEqual({k: n.get("no") for k, n in row["notes"].items()},
                             {"whole": None, "aa": 1, "cc": 3})
        self.assertEqual(self.cli("events", "R-1")[-1]["published"]["cc"]["no"], 3)

    def test_html_charset(self):
        def served(name, content):
            obj = self.detail(self.add(name, content))
            return self.request("/asset/"+obj["key"]+"/"+name, isolated=True)[2]["Content-Type"]
        plain = "<h1>页 甲</h1>"
        meta = '<meta http-equiv="Content-Type" content="text/html; charset=gbk">'
        self.assertEqual(served("a.html", plain.encode()), "text/html; charset=utf-8")
        self.assertEqual(served("b.html", ("<!-- <meta charset=x> -->"+plain).encode()), "text/html; charset=utf-8")
        self.assertEqual(served("c.html", ("<META charset='utf-8'>"+plain).encode()), "text/html")
        self.assertEqual(served("d.html", (meta+plain).encode("gbk")), "text/html")
        self.assertEqual(served("e.html", plain.encode("gbk")), "text/html")

    def test_missing_in_queue(self):
        self.add("gone.jpg")
        self.add("here.jpg")
        self.cli("add", "https://example.invalid", "--title", "URL")
        (self.root/"gone.jpg").unlink()
        self.assertEqual({i["id"]: i["missing"] for i in self.api("/api/items")["items"]},
                         {"R-1": True, "R-2": False, "R-3": False})
        self.assertIn("R-9", self.api("/api/item/R-9", expect=404)["error"])

    def test_title_bom_language(self):
        with self.assertRaisesRegex(ValueError, "Title"):
            self.cli("add", str(self.root), "--title", "  ")
        self.assertFalse(self.store.log.exists())
        (self.home/"config.json").write_text('{"language":"en"}', "utf-8-sig")
        self.store = Store(self.home)
        rid = self.add()
        self.write("draft", 0, {"whole": {"text": "x"}})
        (self.root/"图 片.jpg").write_bytes(b"new")
        self.assertEqual(self.cli("list")[0]["draft_status"], "Draft in progress")
        self.assertIn("File changed", self.cli("show", rid)["warning"])

    def test_demo_and_other_desk(self):
        active = self.start()
        other = Store(self.dir/"other data")
        other.cfg["port"] = active.server_port
        with self.assertRaisesRegex(OSError, "another review-desk"):
            serve(other, print)
        output = []

        def stop(row):
            output.append(row["address"])
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            serve(other, stop, free=True)
        self.assertNotIn(str(active.server_port), output[0])
        self.assertIn(str(other.cfg["port"]), output[0])
        self.assertNotEqual(other.cfg["port"], other.cfg["content_port"])


def sample():
    return json.loads((BASE/"examples"/"survey.json").read_text("utf8"))


class SurveyFixture(Fixture):
    def survey(self, data=None, name="问卷 1.json", *args):
        content = json.dumps(sample() if data is None else data, ensure_ascii=False).encode()
        return self.add(name, content, *args)

    def files(self, stem="问卷 1"):
        return [self.root/(stem+"_answers"+ext) for ext in (".json", ".md")]


class SurveyTest(SurveyFixture):
    def test_round(self):
        rid = self.survey()
        item = self.detail(rid)
        self.assertEqual((item["kind"],item["status"],len(item["survey"]["questions"])),("survey","ok",3))
        self.assertNotIn("survey",self.api("/api/items")["items"][0])
        half = {"q-place":{"text":"","choice":["A"]}}
        self.write("draft",0,half)
        # Half a survey survives a restart and is not given away.
        self.store = Store(self.home)
        self.assertEqual(self.detail(rid)["drafts"],half)
        row = self.cli("show",rid)
        self.assertTrue(row["writing"])
        self.assertNotIn("answers",row)
        self.assertFalse(any(f.exists() for f in self.files()))
        with self.assertRaisesRegex(ValueError,"handed in"):
            self.cli("answers",rid)
        reply = self.write("answer",1,{"q-food":{"text":"no nuts\n# please","choice":["C","A"]},"whole":{"text":"谢谢"}})
        self.assertEqual(reply["files"],[str(f) for f in self.files()])
        data = json.loads(self.files()[0].read_text("utf8"))
        self.assertEqual((data["format"],data["review"],data["revision"],data["comment"]),
                         ("review-desk-answers-v1",rid,2,"谢谢"))
        self.assertEqual([(a["id"],a["answered"],a["choice"],a["text"]) for a in data["answers"]],
                         [("place",True,["A"],""),("food",True,["A","C"],"no nuts\n# please"),("else",False,[],"")])
        self.assertEqual(data["answers"][0]["chosen"],["The park"])
        text = self.files()[1].read_text("utf8")
        self.assertTrue(text.startswith(MARK))
        for part in ("- [x] A. The park (recommended)","- [ ] B. The lake","> no nuts\n> # please","_Not answered_","> 谢谢"):
            self.assertIn(part,text)
        self.assertEqual(self.cli("list")[0]["answers"],data["answers"])
        self.assertFalse(self.cli("list","--pending"))
        self.assertFalse(list(self.root.glob(".*")))
        # Changed answers replace the files, and done notices them.
        self.write("answer",2,{"q-place":{"text":"","choice":["B"]},"whole":None})
        self.assertEqual(json.loads(self.files()[0].read_text("utf8"))["answers"][0]["choice"],["B"])
        with self.assertRaisesRegex(ValueError,"Not closed"):
            self.cli("done",rid,"--revision","2")
        self.cli("done",rid,"--revision","3")
        self.assertFalse(self.cli("list"))

    def test_refused_answers(self):
        self.survey()
        for changes in ({"q-place":{"text":"","choice":["A","B"]}},{"q-place":{"text":"","choice":["Z"]}},
                        {"q-place":{"text":"","choice":"A"}},{"q-food":{"text":"","choice":["A","A"]}},
                        {"q-else":{"text":"","choice":["A"]}},{"q-absent":{"text":"x"}},{"whole":{"text":"x","choice":["A"]}},
                        {"q-place":{"text":"x","mark":{}}}):
            self.write("draft",0,changes,400)
        for op in ("save","approve","return","pending","answer"):
            self.write(op,0,{},400)
        self.add()
        self.write("answer",0,{"whole":{"text":"x"}},400,"R-2")
        self.assertEqual(self.detail()["revision"],0)

    def test_file_in_the_way(self):
        rid = self.survey()
        for file, words in zip(self.files(),('{"mine":1}',"my notes")):
            file.write_text(words,"utf8")
            reply = self.write("answer",self.detail()["revision"],{"q-else":{"text":"rope"}})
            self.assertIn("Not overwritten",reply["unwritten"])
            self.assertEqual(file.read_text("utf8"),words)
            self.assertEqual(self.detail()["decision"],"answer")
            file.unlink()
        # Nothing is lost: the command writes the files later.
        self.assertEqual(self.cli("answers",rid)["answers"][2]["text"],"rope")
        self.assertTrue(all(f.exists() for f in self.files()))

    def test_wording_stays(self):
        rid = self.survey()
        changed = sample()
        changed["questions"][0]["options"].reverse()
        changed["questions"][0]["options"][0]["key"], changed["questions"][0]["options"][1]["key"] = "A", "B"
        (self.root/"问卷 1.json").write_text(json.dumps(changed),"utf8")
        self.assertEqual(self.detail()["status"],"changed")
        self.write("answer",0,{"q-place":{"text":"","choice":["A"]}})
        self.assertEqual(self.cli("answers",rid)["answers"][0]["chosen"],["The park"])

    def test_audio(self):
        data = sample()
        data["questions"][0]["audio"] = "clips/朗读 1.mp3"
        data["questions"][1]["audio"] = "absent.mp3"
        clips = self.root/"clips"
        clips.mkdir()
        for name in ("朗读 1.mp3","other.mp3"):
            (clips/name).write_bytes(b"sound")
        found = self.root/"问卷 1.json"
        found.write_text(json.dumps(data),"utf8")
        self.assertEqual(self.cli("add",str(found),"--title","t")["warnings"],["Missing audio: absent.mp3"])
        base = "/asset/"+self.detail()["key"]+"/"
        self.assertEqual(self.request(base+quote("clips/朗读 1.mp3"))[:2],(200,b"sound"))
        self.assertEqual(self.request(base+quote("clips/朗读 1.mp3"),isolated=True)[0],404)
        for name in ("clips/other.mp3","absent.mp3","问卷 1.json","clips/../问卷 1.json"):
            self.assertEqual(self.request(base+quote(name))[0],404)

    def test_bad_surveys(self):
        def broken(change, index=0):
            data = sample()
            change(data["questions"][index] if index is not None else data)
            return data
        cases = [broken(lambda d: d.update(questions=[]),None), broken(lambda d: d.update(format="review-desk-survey-v9"),None),
                 broken(lambda q: q.update(id="food")), broken(lambda q: q.update(id="a b")), broken(lambda q: q.update(text=" ")),
                 broken(lambda q: q.update(type="scale")), broken(lambda q: q.update(options=[])),
                 broken(lambda q: q["options"][1].update(key="A")), broken(lambda q: q.update(recommend=["Z"])),
                 broken(lambda q: q.update(recommend=["A","B"])), broken(lambda q: q.update(options=[{"key":"A","text":"x"}]),2)]
        cases += [broken(lambda q, a=a: q.update(audio=a)) for a in ("../a.mp3","/a.mp3","C:/a.mp3","a.html",".x/a.mp3")]
        for data in cases:
            with self.assertRaisesRegex(ValueError,"Survey: "):
                self.survey(data)
        with self.assertRaisesRegex(ValueError,"not valid JSON"):
            self.add("torn.json",b'{"format":"review-desk-survey-v1",')
        self.assertFalse(self.cli("list","--all"))
        # Other JSON files, also ones that only mention the format, are plain text as before.
        self.assertEqual(self.detail(self.add("a.json",b'{"note":"review-desk-survey-v1"}'))["kind"],"text")
        typo = sample()
        typo["questions"][0]["recomend"] = ["A"]
        self.root.joinpath("typo.json").write_text(json.dumps(typo),"utf8")
        self.assertEqual(self.cli("add",str(self.root/"typo.json"),"--title","t")["warnings"],
                         ["Unknown field ignored: place.recomend"])
        self.assertEqual(check(sample()),sample())

    def test_damaged_survey_record(self):
        self.survey()
        raw = self.store.log.read_text("utf8")
        self.store.log.write_text(raw.replace('"type": "single"','"type": "other"'),"utf8")
        with self.assertRaises(Damaged):
            self.cli("list")

    def test_chinese_copy(self):
        self.store.cfg["language"] = "zh"
        self.survey()
        self.write("answer",0,{"q-place":{"text":"看天气","choice":["A"]}})
        text = self.files()[1].read_text("utf8")
        self.assertTrue(all(part in text for part in ("(推荐)","你说:","_没答_")))


@unittest.skipUnless(shutil.which("node"), "Node.js is only used here, to exercise web/app.js")
class LastWordsTest(Fixture):
    SESSION = "0a1b2c3d-test"

    def setUp(self):
        super().setUp()
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CODE_SESSION_ID", "CLAUDE_CONFIG_DIR")}
        env["CLAUDE_CONFIG_DIR"] = str(self.dir/"claude")
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.file = self.dir/"claude"/"projects"/"some-project"/(self.SESSION+".jsonl")
        self.file.parent.mkdir(parents=True)
        self.rows = []

    def said(self, text, mid=None, **extra):
        n = len(self.rows)
        self.rows.append(dict({"type":"assistant","uuid":f"u{n}","timestamp":f"2026-01-02T03:{n:02d}:00.000Z",
                               "cwd":"D:\\work\\项目 A","message":{"id":mid or f"m{n}","content":[{"type":"text","text":text}]}},**extra))

    def tool(self, mid):
        self.said("", mid)
        self.rows[-1]["message"]["content"] = [{"type":"tool_use","name":"Bash","input":{"command":"secret command"}},
                                               {"type":"thinking","thinking":"hidden thought"}]
        self.rows.append({"type":"user","message":{"content":[{"type":"tool_result","content":"tool output"}]}})

    def prompt(self, text, **extra):
        self.rows.append(dict({"type":"user","message":{"content":text}},**extra))

    def save(self, tail=b""):
        self.file.write_bytes(b"".join(json.dumps(r,ensure_ascii=False).encode()+b"\n" for r in self.rows)+tail)

    def run_it(self, *args):
        self.save()
        return self.cli("last-words",*args)

    def copied(self, result):
        return Path(result["file"]).read_bytes().decode("utf8")

    def test_round(self):
        self.prompt("question")
        self.said("第一条")
        self.said("第二条，前半","same")
        self.tool("same")
        self.said("第二条，后半\n\n```\ncode\n```","same")
        self.said("第三条")
        result = self.run_it("--session",self.SESSION,"--count","2","--project","项目 A","--by","成员 1")
        self.assertEqual((result["id"],result["messages"]),("R-1",2))
        text = self.copied(result)
        order = [text.index(x) for x in ("第二条，前半","第二条，后半\n\n```\ncode\n```","第三条")]
        self.assertEqual(order,sorted(order))
        for absent in ("第一条","question","secret command","hidden thought","tool output"):
            self.assertNotIn(absent,text)
        # One message too few, and the copy says so itself.
        self.assertIn(result["warnings"][0],text)
        row = self.cli("list","--pending")[0]
        self.assertEqual((row["origin"],row["kind"],row["project"],row["by"]),("last-words","text","项目 A","成员 1"))
        self.assertTrue(row["title"].startswith("Last words · 项目 A · 01-0"))
        item = self.detail()
        self.assertEqual(item["status"],"ok")
        path = "/asset/"+item["key"]+"/"+quote(item["name"])
        self.assertEqual(self.request(path)[1].decode("utf8"),text)
        self.write("approve",0)
        self.assertEqual(self.cli("list")[0]["decision"],"approve")

    def test_whole_turn_has_no_warning(self):
        self.said("old")
        self.prompt("question")
        self.said("one")
        self.said("two")
        self.assertNotIn("warnings",self.run_it("--session",self.SESSION,"--count","2"))
        # Fewer messages than asked for is no problem either.
        self.assertEqual(self.run_it("--session",self.SESSION,"--count","50")["messages"],3)

    def test_notices_are_not_prompts(self):
        for extra in (dict(isMeta=True),dict(origin={"kind":"task"}),dict(isSidechain=True),{}):
            self.rows = []
            self.said("before")
            self.prompt("<task>done</task>" if not extra else "notice",**extra)
            self.said("after "+str(extra))
            self.assertIn("warnings",self.run_it("--session",self.SESSION,"--count","1"))

    def test_only_words_for_the_person(self):
        self.prompt("question")
        self.said("kept")
        self.said("from a subagent",isSidechain=True)
        self.said("API error",isApiErrorMessage=True)
        self.said("made up")
        self.rows[-1]["message"]["model"] = "<synthetic>"
        self.said("  \n")
        self.rows.append(self.rows[1])
        result = self.run_it("--session",self.SESSION)
        self.assertEqual(result["messages"],1)
        self.assertEqual(self.copied(result).count("kept"),1)

    def test_twice(self):
        self.said("one")
        first = self.run_it("--session",self.SESSION)
        again = self.run_it("--session",self.SESSION)
        self.assertEqual((again["id"],again["existing"],len(self.cli("list","--all"))),(first["id"],True,1))
        self.said("two")
        self.assertEqual(self.run_it("--session",self.SESSION)["id"],"R-2")
        self.cli("withdraw","R-2","--reason","test")
        self.assertEqual(self.run_it("--session",self.SESSION)["id"],"R-3")
        self.assertEqual(len(list((self.home/"last-words").iterdir())),2)

    def test_which_session(self):
        self.said("one")
        self.save()
        with self.assertRaisesRegex(ValueError,"Which session"):
            self.cli("last-words")
        with mock.patch.dict(os.environ,CLAUDE_CODE_SESSION_ID=self.SESSION):
            self.assertEqual(self.cli("last-words")["id"],"R-1")
        self.assertTrue(self.cli("last-words","--transcript",str(self.file))["existing"])
        with self.assertRaisesRegex(ValueError,"Invalid session"):
            self.cli("last-words","--session","../x")
        with self.assertRaises(FileNotFoundError):
            self.cli("last-words","--session","other")

    def test_nothing_and_unknown_format(self):
        self.prompt("question")
        self.tool("m")
        result = self.run_it("--session",self.SESSION)
        self.assertEqual((result["id"],len(result["warnings"])),(None,1))
        for content in (b"",b'{"kind":"new format"}\n',b"not json\n"):
            self.file.write_bytes(content)
            with self.assertRaisesRegex(ValueError,"recognized"):
                self.cli("last-words","--session",self.SESSION)
        self.assertFalse(self.cli("list","--all"))

    def test_unreadable_lines_are_named(self):
        self.said("one")
        for tail in (b'{"type":"assistant","mess',b'["list"]\n',b"\xff\n",b'{"type":"assistant","message":"text"}\n'):
            self.save(tail)
            result = self.cli("last-words","--session",self.SESSION)
            self.assertEqual((result["messages"],len(result["warnings"])),(1,1),tail)

    def test_odd_times(self):
        for stamp in (None,"soon",5):
            self.rows = []
            self.said("at "+str(stamp),timestamp=stamp)
            self.assertIn("time unknown",self.copied(self.run_it("--session",self.SESSION)))

    def test_long_lines_across_blocks(self):
        self.said("first 界")
        self.said("界"*3000)
        self.said("last 界")
        self.save()
        whole = self.file.read_bytes().split(b"\n")[::-1]
        for size in (1,7,4096,1<<20):
            with mock.patch.object(last_words,"BLOCK",size):
                self.assertEqual(list(last_words.backwards(self.file)),whole)

    def test_count(self):
        for n in range(5):
            self.said(f"m{n}")
        self.assertEqual(self.run_it("--session",self.SESSION)["messages"],3)
        for bad in ("0","-1","101"):
            with self.assertRaises(ValueError):
                self.cli("last-words","--session",self.SESSION,"--count",bad)
        (self.home/"config.json").write_text('{"last_words":2,"language":"zh"}',encoding="utf8")
        self.store = Store(self.home)
        self.assertEqual(self.run_it("--session",self.SESSION)["messages"],2)
        self.assertTrue(self.cli("list","--all")[0]["title"].startswith("最后的话 · 项目 A"))
        for bad in ("0","true",'"3"'):
            (self.home/"config.json").write_text('{"last_words":%s}'%bad,encoding="utf8")
            with self.assertRaises(ValueError):
                Store(self.home)

    def test_words_survive_a_damaged_log(self):
        self.said("precious")
        self.home.mkdir()
        self.store.log.write_bytes(b"broken\nbroken\n")
        with self.assertLogs(level="WARNING"), self.assertRaisesRegex(RuntimeError,"saved in"):
            self.run_it("--session",self.SESSION)
        file, = (self.home/"last-words").iterdir()
        self.assertIn("precious",file.read_text("utf8"))

    def hook(self, payload):
        env = dict(os.environ,REVIEW_DESK_HOME=str(self.home))
        return subprocess.run([sys.executable,"-B",str(BASE/"review_desk.py"),"last-words","--hook"],
                              input=payload,capture_output=True,env=env,timeout=60)

    def test_hook(self):
        self.said("说完了")
        self.save()
        payload = dict(hook_event_name="SessionEnd",reason="clear",session_id=self.SESSION,transcript_path=str(self.file))
        run = self.hook(json.dumps(payload,ensure_ascii=False).encode())
        self.assertEqual(run.returncode,0,run.stderr)
        self.assertIn("说完了",self.copied(json.loads(run.stdout)))
        for bad in (b"",b"[]",b"{}",json.dumps(dict(payload,transcript_path=str(self.dir/"absent"))).encode()):
            run = self.hook(bad)
            self.assertEqual(run.returncode,1)
            self.assertIn(b"review-desk last-words:",run.stderr)


class PageTest(SurveyFixture):
    """Queue and conflict logic of the page itself, driven without a browser."""

    def page(self, name):
        run = subprocess.run(["node", str(BASE/"tests"/"page_checks.js"), name, str(self.start().server_port)],
                             capture_output=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr.decode("utf8", "replace"))

    def test_conflict(self):
        self.add()
        self.page("conflict")

    def test_untouched(self):
        self.add()
        self.page("untouched")

    def test_long(self):
        self.add()
        self.page("long")

    def test_offline(self):
        self.add()
        self.page("offline")
        self.assertEqual([e["op"] for e in self.cli("events", "R-1")], ["add", "draft", "return", "draft"])

    def test_replaced_log(self):
        self.add()
        page = self.root/"new.jpg"
        page.write_bytes(b"2")
        with mock.patch.dict(os.environ,REVIEW_DESK_HOME=str(self.home),TEST_PYTHON=sys.executable,TEST_ASSET=str(page)):
            self.page("replaced_log")
        self.assertEqual([e["op"] for e in self.cli("events","R-1")],["add","draft","approve"])
        self.assertNotIn("private",self.store.log.read_text("utf8"))

    def test_reopen_quickly(self):
        self.add()
        self.page("reopen_quickly")

    def test_reopen(self):
        self.add()
        self.page("reopen")

    def test_insecure(self):
        self.add()
        self.page("insecure")

    def test_navigation(self):
        self.add("old.jpg")
        self.add("new.jpg", b"2", "--prev", "R-1")
        (self.root/"old.jpg").unlink()
        self.page("navigation")

    def test_language(self):
        self.add()
        self.page("language")

    def test_language_fixed(self):
        self.add()
        for chosen in ("en","zh"):
            self.store.cfg["language"] = chosen
            self.page("language_"+chosen)

    def test_blank_mark(self):
        self.add()
        self.page("blank_mark")

    def test_blank_mark_conflict(self):
        self.add()
        self.page("blank_mark_conflict")

    def test_subfolders(self):
        (self.root/"inner").mkdir()
        self.cli("add",str(self.root),"--title","folder")
        self.page("subfolders")

    def test_damaged(self):
        for _ in range(3):
            self.add()
        lines = self.store.log.read_bytes().split(b"\n")
        self.store.log.write_bytes(b"\n".join([lines[0], lines[1][:20], *lines[2:]]))
        with self.assertLogs(level="WARNING"):
            self.page("damaged")

    def test_survey(self):
        data = sample()
        data["questions"][0]["recommend"] = ["B"]
        data["questions"][0]["audio"] = "a b.mp3"
        self.survey(data)
        self.page("survey")
        answers = json.loads(self.files()[0].read_text("utf8"))["answers"]
        self.assertEqual([(a["choice"],a["text"]) for a in answers],[(["B"],""),(["A","C"],"and tea"),([],"")])

    def test_last_words(self):
        file = self.root/"words.md"
        file.write_text("words",encoding="utf8")
        self.store.write("add",source=str(file),title="x",origin="last-words")
        self.page("last_words")

    def test_survey_conflict(self):
        self.survey()
        self.page("survey_conflict")
