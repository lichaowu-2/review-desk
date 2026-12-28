// Runs web/app.js against a live test server with a tiny stand-in for the browser.
// Usage: node page_checks.js SCENARIO PORT. Real browser behavior is covered by docs/MANUAL.md.
"use strict";
const assert = require("node:assert");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const vm = require("node:vm");
const [scenario, port] = process.argv.slice(2);
const origin = "http://127.0.0.1:" + port;
const web = path.join(__dirname, "..", "web");
const source = ["strings.js","app.js"].map(f => fs.readFileSync(path.join(web,f),"utf8")).join("\n");
const sleep = ms => new Promise(done => setTimeout(done,ms));

class Storage {
  getItem(k) { return Object.hasOwn(this,k) ? this[k] : null; }
  setItem(k,v) { this[k] = String(v); }
  removeItem(k) { delete this[k]; }
}
const storage = new Storage();

class Node {
  constructor(tag) {
    Object.assign(this,{tag,children:[],dataset:{},style:{},value:"",className:"",own:""});
    this.classList = {toggle() {}};
  }
  get textContent() { return this.own + this.children.map(c => c.textContent ?? c).join(""); }
  set textContent(v) { this.children = []; this.own = String(v); }
  get childElementCount() { return this.children.length; }
  get length() { return this.children.length; }
  append(...nodes) {
    for (const n of nodes) {
      if (n instanceof Node) n.parent = this;
      this.children.push(n);
    }
  }
  add(node) {
    this.append(node);
    if (!this.value) this.value = node.value;
  }
  replaceChildren(...nodes) { this.own = ""; this.children = []; this.append(...nodes); }
  remove() {
    const list = this.parent?.children;
    if (list) list.splice(list.indexOf(this),1);
  }
  setAttribute() {}
  focus() {}
  all() { return this.children.flatMap(c => c instanceof Node ? [c,...c.all()] : []); }
}

const pages = [];
let active = 0;
function request(url, {method = "GET", headers = {}, body} = {}) {
  if (body) headers = {...headers,Origin:origin,"Content-Length":Buffer.byteLength(body)};
  active++;
  return new Promise((resolve,reject) => {
    http.request(origin+url,{method,headers,agent:false},response => {
      const parts = [];
      response.on("data",b => parts.push(b)).on("end",() => {
        const bytes = Buffer.concat(parts);
        resolve({ok:response.statusCode < 300,status:response.statusCode,
          json:async() => JSON.parse(bytes.toString()),arrayBuffer:async() => bytes});
      });
    }).on("error",reject).end(body);
  }).finally(() => active--);
}
function open(id, secure = true, language = "zh-CN") {
  const body = new Node("body"), timers = [], alerts = [], channels = [];
  for (const name of ["network","sync","issues","queue","filters","rows","detail"]) {
    const node = new Node("section");
    node.id = name;
    body.append(node);
  }
  const location = {hash:id ? "#"+id : "", pathname:"/", reload() {}};
  const context = {
    console, TextDecoder, location, navigator:{language}, localStorage:storage, setTimeout,
    fetch:(url,options) => page.down ? Promise.reject(Error("down")) : request(url,options),
    setInterval:(f,ms) => timers.push(setInterval(f,ms)),
    crypto:{getRandomValues:a => crypto.getRandomValues(a), ...(secure ? {randomUUID:() => crypto.randomUUID()} : {})},
    document:{documentElement:{},createElement:tag => new Node(tag),getElementById:x => body.all().find(n => n.id === x)},
    history:{pushState(state,title,url) { location.hash = url.startsWith("#") ? url : ""; }},
    alert:text => alerts.push(text),
    scrollTo() {},
    addEventListener() {},
    BroadcastChannel:function(name) {
      const channel = new BroadcastChannel(name);
      channels.push(channel);
      return channel;
    },
    Option:function(text, value) {
      const node = new Node("option");
      node.textContent = text;
      node.value = value;
      return node;
    }
  };
  context.window = context;
  const page = {
    alerts, location, body, down:false,
    get:name => body.all().find(n => n.id === name),
    texts:() => body.all().filter(n => n.tag === "textarea"),
    boxes:() => body.all().filter(n => n.className === "issue"),
    type(value) {
      const area = page.texts()[0];
      area.value = value;
      area.oninput();
    },
    click(label) {
      const node = body.all().find(n => n.tag === "button" && !n.hidden && n.textContent === label);
      assert(node,"No button " + label);
      return node.onclick();
    },
    close() {
      page.down = true;
      timers.forEach(clearInterval);
      channels.forEach(x => x.close());
    }
  };
  pages.push(page);
  vm.runInNewContext(source,context);
  return page;
}
async function until(check, what) {
  for (const end = Date.now() + 9000; Date.now() < end; await sleep(40)) if (check()) return;
  assert.fail("Timed out: " + what);
}
const ready = page => until(() => page.texts().length,"item opened");
const saved = () => until(() => !Object.keys(storage).length,"everything stored");
const server = async() => (await request("/api/item/R-1")).json();

async function labelled(language, label) {
  const page = open("R-1",true,language);
  await ready(page);
  page.click(label);
  await saved();
  page.close();
}
// Put a point in the middle of the image without writing anything.
function draw(page) {
  const image = page.body.all().find(n => n.tag === "img");
  Object.assign(image,{naturalWidth:200,naturalHeight:100,setPointerCapture() {},
    getBoundingClientRect:() => ({left:0,top:0,width:200,height:100})});
  page.click("点");
  const event = {preventDefault() {},pointerId:1,clientX:100,clientY:50};
  image.onpointerdown(event);
  image.onpointerup(event);
}

const scenarios = {
  async conflict() {
    const first = open("R-1"), second = open("R-1");
    await ready(first);
    await ready(second);
    first.type("one");
    await saved();
    for (const text of ["a","a b","a b c"]) {
      second.type(text);
      await sleep(1900);
    }
    assert.equal(second.boxes().length,1);
    assert(second.boxes()[0].textContent.includes("a b c"));
    assert(second.get("message").textContent.includes("还没存上"));
    second.click("通过");
    assert(second.get("message").textContent.includes("「通过」没提交上"));
    assert.equal((await server()).decision,"pending");
    second.type("a b c d");
    assert.equal(second.boxes().length,1);
    await second.click("采用本地修改，并提交「通过」");
    await saved();
    assert.equal(second.boxes().length,0);
    assert.equal(second.texts()[0].value,"a b c d");
    const item = await server();
    assert.equal(item.decision,"approve");
    assert.equal(item.notes.whole.text,"a b c d");
    second.type("later");
    await saved();
    assert.equal((await server()).drafts.whole.text,"later");
    first.type("mine");
    await until(() => first.boxes().length,"first window conflict");
    await first.click("保留服务端内容");
    assert.equal(first.texts()[0].value,"later");
    first.type("after");
    await saved();
    assert.equal((await server()).drafts.whole.text,"after");
    first.close();
    second.close();
  },
  // The first window decides on text it stored earlier and that another window has since replaced.
  async untouched() {
    const first = open("R-1"), blank = open("R-1");
    await ready(first);
    await ready(blank);
    first.type("first screen");
    await saved();
    const second = open("R-1");
    await ready(second);
    second.type("second screen");
    await saved();
    first.click("打回");
    await until(() => first.boxes().length,"conflict");
    const text = first.boxes()[0].textContent;
    assert(text.includes("first screen") && text.includes("second screen"));
    assert.equal((await server()).decision,"pending");
    await first.click("采用本地修改，并提交「打回」");
    await saved();
    const item = await server();
    assert.deepEqual([item.decision,item.notes.whole.text],["return","first screen"]);
    assert.equal(first.texts()[0].value,"first screen");
    // A screen without comments says so and does not remove anything.
    blank.click("通过");
    await until(() => blank.boxes().length,"second conflict");
    assert(blank.boxes()[0].textContent.includes("没有批注"));
    await blank.click("采用本地修改，并提交「通过」");
    await saved();
    const last = await server();
    assert.deepEqual([last.decision,last.notes.whole.text],["approve","first screen"]);
  },
  async long() {
    const page = open("R-1");
    await ready(page);
    page.type("字".repeat(100001));
    page.click("通过");
    assert(page.get("message").textContent.includes("「通过」没提交上"));
    await sleep(2200);
    assert.equal((await server()).revision,0);
    page.type("改短了");
    assert.equal(page.boxes().length,0);
    await saved();
    page.click("通过");
    await saved();
    const item = await server();
    assert.deepEqual([item.decision,item.notes.whole.text,item.revision],["approve","改短了",2]);
    page.close();
  },
  async offline() {
    const page = open("R-1");
    await ready(page);
    page.type("before");
    await saved();
    page.down = true;
    page.type("return this");
    page.click("打回");
    page.type("unfinished");
    await until(() => page.get("network").textContent === "连不上","offline notice");
    page.close();
    const again = open("R-1");
    await ready(again);
    assert.equal(again.texts()[0].value,"unfinished");
    await saved();
    const item = await server();
    assert.deepEqual([item.decision,item.notes.whole.text,item.drafts.whole.text],["return","return this","unfinished"]);
    again.close();
  },
  // The log is moved away and R-1 becomes something else while a closed page still holds work for the old one.
  async replaced_log() {
    const page = open("R-1"), still = open("R-1");
    await ready(page);
    await ready(still);
    page.down = true;
    page.type("old private");
    page.click("通过");
    page.close();
    // Left by a version that did not store which item was meant.
    const [name] = Object.keys(storage), task = JSON.parse(storage[name]);
    delete task.key;
    Object.assign(task,{uid:"legacy",owner:"gone",base:null,revision:0,op:"approve",due:0});
    storage.setItem(name.replace(/[^/]*$/,"legacy"),JSON.stringify(task));
    const home = process.env.REVIEW_DESK_HOME;
    fs.renameSync(path.join(home,"events.jsonl"),path.join(home,"moved"));
    require("node:child_process").execFileSync(process.env.TEST_PYTHON,
      ["-B",path.join(__dirname,"..","review_desk.py"),"add",process.env.TEST_ASSET,"--title","NEW"]);
    const next = open("R-1");
    await ready(next);
    await until(() => next.boxes().length === 2,"both kept");
    assert(next.boxes().every(b => b.textContent.includes("old private") && b.textContent.includes("现在是另一件")));
    assert(!next.body.all().some(n => n.tag === "button" && !n.hidden && n.textContent === "重试"));
    assert.equal(next.texts()[0].value,"");
    // A page that was open all along is refused as well.
    still.type("also private");
    await until(() => still.boxes().length === 3,"open page refused");
    assert.deepEqual([(await server()).revision,(await server()).title],[0,"NEW"]);
    // Work on the new item goes on beside the kept texts.
    next.type("for the new one");
    await sleep(2200);
    next.click("通过");
    await until(() => Object.keys(storage).length === 3,"new work stored");
    await sleep(300);
    const item = await server();
    assert.deepEqual([item.decision,item.notes.whole.text],["approve","for the new one"]);
    for (let left = 3; left; left--) {
      next.click("放弃这次提交");
      await until(() => next.boxes().length === left-1,"discarded");
    }
    await saved();
  },
  // The draft of a page closed at once is not due yet when the decision on top of it is made.
  async reopen_quickly() {
    const first = open("R-1");
    await ready(first);
    first.type("first");
    first.close();
    const second = open("R-1");
    await ready(second);
    assert.equal(second.texts()[0].value,"first");
    second.click("通过");
    await saved();
    const item = await server();
    assert.deepEqual([item.decision,item.notes.whole.text,item.revision],["approve","first",2]);
  },
  // A conflict left by a closed window comes back with its words and stays one box.
  async reopen() {
    const first = open("R-1"), second = open("R-1");
    await ready(first);
    await ready(second);
    first.type("one");
    await saved();
    second.type("two");
    await until(() => second.boxes().length,"conflict");
    second.close();
    const third = open("R-1");
    await ready(third);
    assert.equal(third.texts()[0].value,"two");
    third.type("two and more");
    first.type("one again");
    await until(() => third.boxes()[0].textContent.includes("one again"),"current copy refreshed");
    assert.equal(third.boxes().length,1);
    await third.click("采用本地修改");
    await saved();
    assert.equal((await server()).drafts.whole.text,"two and more");
    first.close();
    third.close();
  },
  async insecure() {
    const page = open("R-1",false);
    await ready(page);
    page.type("phone");
    await saved();
    assert.equal((await server()).drafts.whole.text,"phone");
    page.close();
  },
  async navigation() {
    const page = open("R-1");
    await ready(page);
    page.click("查看新版");
    await until(() => page.location.hash === "#R-2" && page.texts().length,"new version");
    page.click("← 返回列表");
    assert.equal(page.location.hash,"");
    await until(() => page.get("rows").textContent.includes("找不到文件"),"missing file flagged");
    page.close();
    const absent = open("R-99");
    await until(() => absent.body.textContent.includes("没有这个编号：R-99"),"unknown ID");
    assert.equal(absent.get("network").textContent,"");
  },
  async language() {
    for (const [language,label] of [["zh-CN","通过"],["zh-TW","通过"],["en-US","Approve"],["fr","Approve"]]) {
      await labelled(language,label);
    }
  },
  language_en:() => labelled("zh-CN","Approve"),
  language_zh:() => labelled("en-US","通过"),
  async blank_mark() {
    const page = open("R-1");
    await ready(page);
    page.type("overall");
    await saved();
    draw(page);
    for (const label of ["保存批注","通过","打回","没看"]) page.click(label);
    assert.equal(page.alerts.length,4);
    assert(page.alerts.every(x => x.includes("1 处标记没写字")));
    await sleep(400);
    assert.deepEqual([(await server()).revision,page.texts().length],[1,2]);
    const area = page.texts()[1];
    area.value = "here";
    area.oninput();
    page.click("通过");
    await saved();
    const item = await server();
    assert.equal(item.decision,"approve");
    assert.deepEqual(Object.values(item.notes).map(n => [n.text,n.mark?.x]),[["overall",undefined],["here",0.5]]);
    // Undo settles it as well.
    draw(page);
    page.click("打回");
    assert.equal(page.alerts.length,5);
    page.body.all().filter(n => n.tag === "button" && n.textContent === "撤销").at(-1).onclick();
    page.click("打回");
    await saved();
    assert.deepEqual([page.alerts.length,(await server()).decision],[5,"return"]);
  },
  async blank_mark_conflict() {
    const first = open("R-1"), second = open("R-1");
    await ready(first);
    await ready(second);
    first.type("one");
    await saved();
    second.type("two");
    second.click("通过");
    await until(() => second.boxes().length,"conflict");
    draw(second);
    await second.click("采用本地修改，并提交「通过」");
    assert.equal(second.alerts.length,1);
    assert.deepEqual([second.texts().length,second.boxes().length],[2,1]);
    assert.equal((await server()).decision,"pending");
  },
  async survey() {
    const page = open("R-1"), options = () => page.body.all().filter(n => n.className.startsWith("option") && n.tag === "button");
    const pick = text => options().find(n => n.textContent.includes(text)).onclick();
    const chosen = () => options().filter(n => n.className.includes("active")).map(n => n.textContent[0]);
    const visible = label => page.body.all().some(n => n.tag === "button" && !n.hidden && n.textContent === label);
    await ready(page);
    // The recommended option comes first, sound never starts by itself and nothing can be handed in yet.
    assert.deepEqual(options().map(n => n.textContent[0]),["B","A"]);
    assert(options()[0].textContent.includes("推荐"));
    const sound = page.body.all().find(n => n.tag === "audio");
    assert(sound.src.endsWith("/a%20b.mp3") && !sound.autoplay);
    assert(!visible("交卷") && !visible("通过"));
    pick("park");
    pick("lake");
    assert.deepEqual(chosen(),["B"]);
    page.click("下一题");
    pick("Fruit");
    pick("Lemonade");
    pick("Sandwiches");
    pick("Sandwiches");
    assert.deepEqual(chosen().sort(),["A","C"]);
    page.type("and tea");
    await saved();
    assert.equal((await server()).decision,"pending");
    page.close();
    // Half a survey is still there after closing the page.
    const again = open("R-1");
    await ready(again);
    again.click("下一题");
    assert.equal(again.texts()[0].value,"and tea");
    again.click("下一题");
    again.click("看一遍答案");
    const rows = again.body.all().filter(n => n.className === "option").map(n => n.textContent);
    assert.equal(rows.length,3);
    assert(rows[1].includes("A. Fruit\nC. Lemonade\nand tea") && rows[2].includes("没答"));
    again.click("交卷");
    await until(() => again.get("filed").textContent.includes("_answers.json"),"files named");
    assert.equal((await server()).decision,"answer");
  },
  async survey_conflict() {
    const first = open("R-1"), second = open("R-1");
    const pick = (page,text) => page.body.all().find(n => n.tag === "button" && n.className.startsWith("option") && n.textContent.includes(text)).onclick();
    await ready(first);
    await ready(second);
    for (const page of [first,second]) for (const label of ["下一题","下一题","看一遍答案"]) page.click(label);
    first.click("交卷");
    assert(first.alerts[0].includes("一题都没答"));
    first.body.all().find(n => n.className === "option").onclick();
    pick(first,"park");
    await saved();
    second.type("mine");
    second.click("交卷");
    await until(() => second.boxes().length,"conflict");
    const text = second.boxes()[0].textContent;
    assert(text.includes("mine") && text.includes("Where should the picnic be?\nA. The park"));
    await second.click("采用本地修改，并提交「交卷」");
    await saved();
    // Applying reads the item again. Where the answers went stays on the page.
    assert(second.get("filed").textContent.includes("_answers.json"));
    const item = await server();
    assert.deepEqual([item.decision,item.notes.whole.text,item.notes["q-place"].choice],["answer","mine",["A"]]);
  },
  async last_words() {
    for (const [language,label] of [["zh-CN","最后的话"],["en-US","Last words"]]) {
      const page = open("",true,language);
      await until(() => page.get("rows").textContent.includes(label),"tag in the queue");
    }
  },
  async subfolders() {
    const page = open("R-1");
    await ready(page);
    assert(page.get("detail").textContent.includes("有 1 个子文件夹没有列出"));
  },
  async damaged() {
    const page = open();
    await until(() => page.get("network").textContent.includes("第 2 行坏了"),"damaged line named");
  }
};
// Let the server finish before its temporary folder is removed.
async function finish(code) {
  for (const page of pages) page.close();
  while (active) await sleep(20);
  await sleep(100);
  process.exit(code);
}
scenarios[scenario]().then(() => finish(0),error => {
  console.error(error);
  return finish(1);
});
