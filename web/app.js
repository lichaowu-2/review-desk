"use strict";
const $ = id => document.getElementById(id);
// crypto.randomUUID is missing on plain http pages other than localhost.
const uuid = () => Array.from(crypto.getRandomValues(new Uint8Array(16)),
  byte => byte.toString(16).padStart(2,"0")).join("");
function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function button(label, action, cls) {
  const node = el("button", label, cls);
  node.onclick = action;
  return node;
}
const browserLanguage = () => (navigator.language || "").toLowerCase().startsWith("zh") ? "zh" : "en";
let t = strings[browserLanguage()], config, token, prefix, items = [], serial;
let current, model, editor, buffer, revision, base, busy = false, sequence = 0;
let held = {}, denied = null;
const tab = uuid();
let place = {id:"",index:0};  // The card that is open, kept when the item is read again.
const media = new Map(), titles = new Map(), boxes = new Map(), editors = new Map();
const offline = () => $("network").textContent = t.offline;

// Open pages answer for their own work. Silence means the page is gone.
const channel = new BroadcastChannel("review-desk"), alive = new Set();
channel.onmessage = ({data}) => {
  if (data.ask?.includes(tab)) channel.postMessage({here:tab});
  if (data.here) alive.add(data.here);
};
async function abandoned(id) {
  const owners = new Set(pending().filter(x => x.id === id && x.owner !== tab).map(x => x.owner));
  if (!owners.size) return owners;
  alive.clear();
  channel.postMessage({ask:[...owners]});
  await new Promise(done => setTimeout(done,250));
  for (const owner of alive) owners.delete(owner);
  return owners;
}

async function fault(response) {
  const error = Error(response.status);
  error.status = response.status;
  try {
    const data = await response.json();
    if (response.status === 503 && data.line) error.damaged = t.damaged.replace("{line}",data.line).replace("{log}",data.log);
  } catch {}
  return error;
}
function report(error) {
  if (error.damaged) $("network").textContent = error.damaged;
  else offline();
}
async function read(path) {
  const response = await fetch(path);
  if (!response.ok) throw await fault(response);
  return response.json();
}
async function session() {
  const data = await read("/api/session");
  const key = "review-desk/" + encodeURIComponent(data.desk) + "/";
  if (prefix && key !== prefix) throw Error("Desk changed");
  prefix = key;
  config = data.config;
  if (config.language === "auto") config.language = browserLanguage();
  document.documentElement.lang = config.language;
  t = strings[config.language];
  token = data.token;
}
// Persist each operation separately so one tab cannot replace another tab’s queue.
function pending() {
  return Object.keys(localStorage).filter(k => k.startsWith(prefix))
    .map(k => JSON.parse(localStorage.getItem(k))).filter(Boolean)
    .sort((a,b) => a.created - b.created || a.revision - b.revision);
}
const verb = op => op === "answer" ? t.handIn : t[op];
const load = uid => JSON.parse(localStorage.getItem(prefix + uid));
const drop = uid => localStorage.removeItem(prefix + uid);
function persist(task) {
  try {
    localStorage.setItem(prefix + task.uid, JSON.stringify(task));
    return true;
  } catch {
    $("sync").textContent = t.storage;
    return false;
  }
}
// IDs start again in a new log. Work written for the earlier item stays in its box and never joins this one.
const matches = task => current?.id === task.id && current.key === task.key;
// A page keeps at most one stopped submission per item. Later edits join it.
function blocked(id) {
  return pending().find(x => x.id === id && matches(x) && x.owner === tab && x.error);
}
function tooLong(notes) {
  return Object.values(notes).some(n => n && n.text.length > 100000 && [...n.text].length > 100000);
}
function reason(task) {
  if (task.current) return t.conflict;
  if (task.error === "long") return t.long;
  return t.rejected + (t.reasons[task.error] || task.error);
}
function issue(uid) {
  const root = el("div",null,"issue"), title = el("div"), mine = el("pre");
  const heading = el("h3"), theirs = el("pre");
  const keep = button("",() => resolve(uid,true)), discard = button("",() => resolve(uid,false));
  root.append(title,el("h3",t.mine),mine,heading,theirs,keep,discard);
  let drawn;
  return {root, draw(task) {
    const state = JSON.stringify(task);
    if (state === drawn) return;
    drawn = state;
    const server = task.current;
    const labels = server?.labels || (current?.id === task.id ? current.labels : {});
    const survey = server?.survey || (current?.id === task.id ? current.survey : null);
    title.textContent = task.id + " · " + verb(task.op) + " · " + reason(task);
    mine.textContent = summary(task.changes,labels,survey) || t.nothing;
    heading.hidden = theirs.hidden = !server;
    if (server) {
      heading.textContent = t.theirs + " · " + t[server.decision];
      theirs.textContent = summary({...server.notes,...server.drafts},labels,survey);
    }
    keep.hidden = task.error === "long" || task.error === "Different item";
    keep.textContent = !server ? t.retry : task.op === "draft" ? t.useMine : t.useMineAnd.replace("{op}",verb(task.op));
    discard.textContent = server ? t.useServer : t.discard;
  }};
}
// Redraw in place so a click never lands on a button that was just replaced.
function status() {
  const tasks = pending();
  $("sync").textContent = tasks.length ? tasks.length + " " + t.unsent : "";
  const failures = tasks.filter(x => x.error);
  for (const [uid,box] of boxes) {
    if (failures.some(x => x.uid === uid)) continue;
    box.root.remove();
    boxes.delete(uid);
  }
  for (const task of failures) {
    if (!boxes.has(task.uid)) {
      boxes.set(task.uid,issue(task.uid));
      $("issues").append(boxes.get(task.uid).root);
    }
    boxes.get(task.uid).draw(task);
  }
  const message = $("message");
  if (!message) return;
  const task = current && blocked(current.id);
  const verdict = task && (task.current && task.op !== "draft" ? task.op : denied);
  const text = !task ? "" : (verdict ? t.denied.replace("{op}",verb(verdict)) : t.unsaved) +
    (task.current ? t.choose : reason(task));
  if (message.dataset.text === text) return;
  message.dataset.text = text;
  message.replaceChildren(text);
  if (task?.current) message.append(button(t.look,() => window.scrollTo(0,0)));
}
function summary(notes, labels, survey) {
  return Object.entries(notes).map(([id,n]) => {
    const question = survey?.questions.find(q => "q-"+q.id === id);
    if (question) return question.text + "\n" + (n ? answerText(question,n) : t.unanswered);
    return title(id,labels) + " " + (n ? describe(n) + "\n" + n.text : t.remove);
  }).join("\n");
}
function answerText(question, note) {
  const chosen = (question.options || []).filter(o => note?.choice?.includes(o.key)).map(o => o.key+". "+o.text);
  return [...chosen,note?.text.trim()].filter(Boolean).join("\n");
}
function title(id, labels) {
  if (id === "whole") return t.whole;
  return labels?.[id] ? t.number.replace("{n}",labels[id]) : t.fresh;
}
async function resolve(uid, keep) {
  const task = load(uid);
  if (!task?.error) return status();
  if (keep) {
    if (tooLong(task.changes)) return alert(t.long);
    if (matches(task) && unwritten()) return;
    // One submission with everything merged, on top of the copy shown in the box.
    const next = {...task,uid:uuid(),due:0};
    if (task.current) Object.assign(next,{revision:task.current.revision,base:task.current.base});
    delete next.current;
    delete next.error;
    if (!persist(next)) return alert(t.storage);
    if (task.owner === tab && matches(task)) {
      revision = next.revision + 1;
      base = next.uid;
      buffer = null;
    }
  }
  drop(uid);
  status();
  if (keep) {
    while (busy) await new Promise(done => setTimeout(done,50));
    await flush();
  }
  if (matches(task)) await openItem(task.id);
}
function enqueue(op, changes) {
  const stuck = blocked(current.id);
  const task = {op, changes:{...held,...changes}, id:current.id, key:current.key, uid:uuid(), owner:tab, revision, base,
    created:Date.now(), due:Date.now() + (op === "draft" ? 1500 : 0)};
  let old;
  if (stuck) {
    old = stuck;
    Object.assign(task,{changes:{...stuck.changes,...task.changes},revision:stuck.revision,base:stuck.base});
    if (stuck.current) {
      Object.assign(task,{uid:stuck.uid,created:stuck.created,current:stuck.current,error:stuck.error});
      if (op === "draft") task.op = stuck.op;
    } else if (tooLong(task.changes)) task.uid = stuck.uid;
  // Coalesce only the unsent part of this tab’s debounce window.
  } else if (buffer && load(buffer.uid) && buffer.due > Date.now()) {
    old = buffer;
    Object.assign(task,{changes:{...buffer.changes,...task.changes},revision:buffer.revision,base:buffer.base});
  }
  // Overlong text stays in this browser and is not sent until shortened.
  if (!task.current && tooLong(task.changes)) task.error = "long";
  if (!persist(task)) {
    held = {...held,...changes};
    alert(t.storage);
    return;
  }
  held = {};
  denied = null;
  if (old && old.uid !== task.uid) drop(old.uid);
  buffer = null;
  if (!task.error) {
    revision = task.revision + 1;
    base = task.uid;
    if (op === "draft") buffer = task;
  }
  status();
  if (!task.error && !buffer) flush();
}
// Fold a rejected submission and everything queued on top of it into one.
function reject(rejected, data) {
  const task = load(rejected.uid);
  if (!task || task.error) return;
  const tasks = pending(), chain = [task];
  for (let next; next = tasks.find(x => x.id === task.id && x.base === chain.at(-1).uid && !x.current && !chain.includes(x));) {
    chain.push(next);
  }
  const owner = chain.at(-1).owner;
  const earlier = tasks.find(x => x.id === task.id && x.key === task.key && x.owner === owner && x.error && !chain.includes(x));
  if (earlier) chain.unshift(earlier);
  const merged = {...task,owner,changes:Object.assign({},...chain.map(x => x.changes)),
    op:chain.map(x => x.op).filter(op => op !== "draft").pop() || "draft",
    error:data.current ? "conflict" : data.error, current:data.current};
  if (!persist(merged)) return;
  for (const x of chain) if (x.uid !== merged.uid) drop(x.uid);
}
async function send(task) {
  const post = () => fetch("/api/write", {method:"POST",
    headers:{"Content-Type":"application/json","X-Review-Token":token},
    body:JSON.stringify(task)});
  let response = await post();
  if (response.status === 403) {
    await session();
    response = await post();
  }
  if (response.ok) {
    drop(task.uid);
    if (task.op === "answer") filed(task,await response.json().catch(() => ({})));
    if (current?.id === task.id && task.owner === tab && revision === task.revision+1) {
      if (task.op !== "draft") {
        if (task.op !== "save") current.decision = task.op;
        current.writing = false;
      } else current.writing = true;
      updateHeading(current);
    }
  } else if (response.status >= 500) {
    throw await fault(response);
  } else reject(task,await response.json());
}
async function flush() {
  if (busy || !prefix) return;
  busy = true;
  try {
    for (const {uid} of pending()) {
      const task = load(uid);
      if (!task || task.error) continue;
      // Later work waits for the draft under it, so that draft is due as well.
      if (task.due <= Date.now() || pending().some(x => x.id === task.id && x.base === uid)) await send(task);
    }
    status();
  } catch (error) { report(error); }
  finally { busy = false; }
}

const project = el("select"), decision = el("select");
function filters() {
  const selected = project.value;
  project.replaceChildren(new Option(t.projects,""));
  for (const name of new Set(items.map(x => x.project).filter(Boolean))) project.add(new Option(name,name));
  project.value = selected;
  if (!decision.length) {
    for (const key of ["pending","approve","return","answer","all"]) decision.add(new Option(t[key],key));
    project.onchange = decision.onchange = list;
    $("filters").append(project,decision);
  }
}
function metadata(item) {
  const bar = el("div",null,"bar");
  bar.append(el("small",item.id),el("span",t[item.decision],"tag"));
  for (const [label,group] of [[item.project,config.projects],[item.by,config.members]]) {
    if (!label) continue;
    const tag = el("span",label,"tag");
    tag.style.color = group[label]?.color || "#42576c";
    bar.append(tag);
  }
  if (item.kind === "survey") bar.append(el("span",t.survey,"tag"));
  else if (item.commented) bar.append(el("small",t.commented));
  if (item.origin === "last-words") bar.append(el("span",t.lastWords,"tag"));
  if (item.writing) bar.append(el("small",t.writing));
  if (item.next) bar.append(el("strong",t.newer));
  if (item.missing) bar.append(el("strong",t.gone,"warning"));
  bar.append(el("small",new Date(item.created).toLocaleString(config.language)));
  return bar;
}
function list() {
  const rows = $("rows");
  rows.replaceChildren();
  for (const item of items) {
    if (item.withdrawn || (project.value && item.project !== project.value) ||
        (decision.value !== "all" && item.decision !== decision.value)) continue;
    const row = button("", () => navigate(item.id),"row");
    row.append(el("strong",item.title),el("p",item.ask),metadata(item));
    rows.append(row);
  }
  if (!rows.childElementCount) rows.append(el("p",t.empty));
}
function navigate(id) {
  history.pushState({id},"","#"+id);
  openItem(id);
}
function home() {
  history.pushState(null,"",location.pathname);
  openItem("");
}
window.onpopstate = () => openItem(location.hash.slice(1));
function updateHeading(item) {
  if (!$("heading")) return;
  const head = $("heading");
  head.replaceChildren(button("← "+t.back, home));
  if (item.next) {
    const banner = el("div",t.newer+" · "+item.next+" ","warning");
    banner.append(button(t.jump,() => navigate(item.next)));
    head.append(banner);
  }
  head.append(el("h2",item.title),el("p",item.ask),metadata(item));
  if (item.withdrawn) head.append(el("p",t.withdrawn,"warning"));
  if (item.status !== "ok") head.append(el("p",t[item.status],"warning"));
}
function historyPanel(item) {
  const panel = $("history");
  panel.replaceChildren();
  if (item.history.length) panel.append(el("h3",t.history));
  for (const old of item.history) {
    panel.append(el("strong",old.id+" · "+t[old.decision]),el("pre",summary(old.notes,old.labels,old.survey)));
  }
}
async function poll() {
  try {
    const data = await read("/api/items");
    $("network").textContent = "";
    // Files can vanish without any new event.
    const state = data.number + "/" + data.items.filter(x => x.missing).map(x => x.id);
    if (serial !== state) {
      items = data.items;
      filters();
      list();
      serial = state;
    }
    if (current) {
      const before = current;
      const fresh = await read("/api/item/"+current.id);
      if (current !== before || fresh.key !== current.key) return;
      if (["next","decision","writing","commented","status","withdrawn"].some(k => fresh[k] !== current[k])) {
        for (const k of ["next","decision","writing","commented","status","withdrawn"]) current[k] = fresh[k];
        updateHeading(current);
      }
      current.labels = fresh.labels;
      for (const [id,node] of titles) node.textContent = title(id,fresh.labels);
      const stuck = blocked(current.id);
      if (stuck?.current && fresh.revision > stuck.current.revision) {
        for (const k of ["revision","base","decision","notes","drafts","labels"]) stuck.current[k] = fresh[k];
        persist(stuck);
        status();
      }
      if (JSON.stringify(current.history) !== JSON.stringify(fresh.history)) {
        current.history = fresh.history;
        historyPanel(current);
      }
    }
  } catch (error) { report(error); }
}

function stamp(seconds) {
  const ms = Math.round(seconds*1000);
  return Math.floor(ms/60000)+":"+String(Math.floor(ms/1000)%60).padStart(2,"0")+"."+String(ms%1000).padStart(3,"0");
}
function parseTime(value) {
  const match = /^(\d+):([0-5]\d)\.(\d{3})$/.exec(value);
  if (!match) throw Error(t.invalid);
  return (+match[1]*60000 + +match[2]*1000 + +match[3])/1000;
}
function describe(n) {
  const parts = [n.file];
  if (n.start != null) parts.push(stamp(n.start)+(n.end != null ? " – "+stamp(n.end) : ""));
  if (n.mark) {
    const m = n.mark;
    parts.push([m.x,m.y,m.x2,m.y2].filter(v => v!=null).map(v => v.toFixed(4)).join(", "),
      m.width+" × "+m.height);
  }
  return parts.filter(Boolean).join(" · ");
}
function update(id, note) {
  model[id] = note;
  enqueue("draft",{[id]:note});
}
function addEditor(id, note, clock) {
  const group = el("div",null,"note");
  const line = el("div",null,"bar");
  const label = el("small",describe(note));
  const input = el("textarea");
  input.value = note.text;
  const heading = el("strong",title(id,current.labels));
  titles.set(id,heading);
  editors.set(id,{note,input});
  input.placeholder = clock ? t.time : id === "whole" ? t.whole : t.fresh;
  line.append(heading,label);
  function save() {
    if (clock && note.start == null && input.value) {
      note.start = Math.round(clock.currentTime*1000)/1000;
      label.textContent = describe(note);
    }
    note.text = input.value;
    update(id,{...note});
  }
  input.oninput = save;
  if (clock || note.start != null) {
    line.append(button(t.play,() => {
      const video = media.get(note.file || "");
      if (video && note.start != null) {
        video.pause();
        video.currentTime = note.start;
        video.scrollIntoView({block:"center"});
      }
    }), button(t.edit,() => {
      try {
        const raw = prompt(t.time,stamp(note.start || 0));
        if (raw === null) return;
        const start = parseTime(raw);
        if (note.end != null) {
          const until = prompt(t.until,stamp(note.end));
          if (until === null) return;
          const end = parseTime(until);
          if (end < start) throw Error(t.invalid);
          note.end = end;
        }
        note.start = start;
        label.textContent = describe(note);
        save();
      } catch { alert(t.invalid); }
    }));
  }
  line.append(button(t.remove,() => {
    update(id,null);
    if (id === "whole") input.value = "";
    else {
      group.remove();
      editors.delete(id);
    }
  }));
  group.append(line,input);
  editor.append(group);
  return input;
}
function newNote(file, fields, clock) {
  const note = {text:"",...fields};
  if (file) note.file = file;
  const id = uuid();
  addEditor(id,note,clock).focus();
}
function controls(panel, player, file, video) {
  const bar = el("div", null, "bar");
  let mode, origin, start;
  const now = () => Math.round(player.currentTime*1000)/1000;
  function select(value) {
    mode = value;
    player.classList.toggle("marking",!!mode);
    if (video) player.controls = !mode;
    point.classList.toggle("active",mode === "point");
    box.classList.toggle("active",mode === "box");
  }
  function mark(type) {
    if (video && !player.paused) return alert(t.pause);
    select(mode === type ? null : type);
  }
  const point = button(t.point,() => mark("point"));
  const box = button(t.box,() => mark("box"));
  bar.append(point,box);
  player.draggable = false;
  function coords(event) {
    const rect = player.getBoundingClientRect();
    const width = player.naturalWidth || player.videoWidth;
    const height = player.naturalHeight || player.videoHeight;
    const scale = Math.min(rect.width/width,rect.height/height);
    const x = (event.clientX-rect.left-(rect.width-width*scale)/2)/(width*scale);
    const y = (event.clientY-rect.top-(rect.height-height*scale)/2)/(height*scale);
    const clamp = v => Math.min(1,Math.max(0,v));
    return {width,height,x:clamp(x),y:clamp(y)};
  }
  player.onpointerdown = e => {
    if (!mode) return;
    e.preventDefault();
    player.setPointerCapture(e.pointerId);
    origin = coords(e);
  };
  player.onpointercancel = () => origin = null;
  player.onpointerup = e => {
    if (!mode || !origin || !origin.width) return;
    const end = coords(e);
    const fields = {mark:origin};
    // Store the top left corner first whichever way the box was dragged.
    if (mode === "box") Object.assign(origin,{x:Math.min(origin.x,end.x),y:Math.min(origin.y,end.y),
      x2:Math.max(origin.x,end.x),y2:Math.max(origin.y,end.y)});
    if (video) fields.start = now();
    origin = null;
    select(null);
    newNote(file, fields);
  };
  if (video) {
    const input = el("input");
    input.placeholder = "1:05.250";
    function seek() {
      try {
        player.currentTime = parseTime(input.value);
        player.pause();
      } catch { alert(t.invalid); }
    }
    input.onkeydown = e => { if (e.key === "Enter") seek(); };
    const from = button(t.from,() => {
      start = now();
      from.textContent = t.from+" "+stamp(start);
    });
    bar.append(input,button(t.seek,seek),button(t.time,() => newNote(file,{},player)),
      from,button(t.to,() => {
        if (start == null || now() < start) return alert(t.invalid);
        newNote(file,{start,end:now()});
        start = null;
        from.textContent = t.from;
      }),el("small",t.pause));
    player.onplay = () => select(null);
  } else bar.append(button(t.zoom,() => player.classList.toggle("large")));
  panel.append(bar);
}
function asset(item, data, letter) {
  const panel = el("section",null,"panel");
  const type = data.kind, file = letter ? data.name : "";
  const path = "/asset/"+item.key+"/"+encodeURIComponent(data.name);
  if (letter) {
    panel.append(el("h3",letter+" · "+file),button(t.file,() => newNote(file,{})));
  }
  if (type === "url" || type === "web") {
    const url = type === "url" ? item.path : "http://127.0.0.1:"+config.content_port+path;
    const link = el("a",t.open);
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    const frame = el("iframe");
    frame.setAttribute("sandbox","allow-scripts allow-same-origin allow-forms allow-popups");
    frame.referrerPolicy = "no-referrer";
    frame.src = url;
    frame.onerror = () => frame.remove();
    panel.append(link,frame);
  } else if (type === "text") {
    const view = el("pre");
    panel.append(view);
    fetch(path).then(r => { if (!r.ok) throw Error(); return r.arrayBuffer(); }).then(bytes => {
      try {
        view.textContent = new TextDecoder("utf-8",{fatal:true}).decode(bytes);
      } catch {
        view.before(el("p",t.encoding,"warning"));
        view.textContent = new TextDecoder().decode(bytes);
      }
    }).catch(() => view.textContent = t.failed);
  } else if (["image","video","audio"].includes(type)) {
    const player = el(type === "image" ? "img" : type);
    const stage = el("div",null,"stage");
    if (type !== "image") {
      player.controls = true;
      player.preload = "metadata";
    }
    media.set(file,player);
    player.onerror = () => stage.replaceChildren(el("p",t.failed,"warning"));
    player.src = path;
    stage.append(player);
    panel.append(stage);
    if (type !== "audio") controls(panel,player,file,type === "video");
  } else panel.append(el("p",data.name+" · "+item.location));
  return panel;
}
// Where the answers of a handed-in survey went.
function filed(task, result) {
  const text = result.unwritten ? t.unwritten.replace("{id}",task.id)+" "+result.unwritten
    : result.files ? t.filed+result.files.join("\n") : "";
  if (matches(task) && place.id === task.id) {
    place.filed = {text,cls:result.unwritten ? "warning" : ""};
    drawFiled();
  } else if (result.unwritten) alert(text);
}
function drawFiled() {
  if (!$("filed") || !place.filed) return;
  $("filed").textContent = place.filed.text;
  $("filed").className = place.filed.cls;
}
// One question per card and a last card that lists every answer before handing in.
function cards(item, actions) {
  const {questions,intro} = item.survey, panel = el("section",null,"panel");
  if (place.id !== item.id) place = {id:item.id,index:0};
  const back = button(t.previous,() => show(place.index-1));
  const next = button(t.next,() => show(place.index+1),"primary");
  const hand = button(t.handIn,() => submit("answer"),"primary");
  actions.append(back,next,hand);
  function answer(id, fields) {
    const note = {text:"",...model[id],...fields};
    if (!note.choice?.length) delete note.choice;
    update(id,note.text.trim() || note.choice ? note : null);
  }
  function words(id, label) {
    const input = el("textarea");
    input.value = model[id]?.text || "";
    input.placeholder = label;
    input.setAttribute("aria-label",label);
    input.oninput = () => answer(id,{text:input.value});
    return input;
  }
  function choices(q, id) {
    const box = el("div",null,"options"), recommended = q.recommend || [], drawn = [];
    const first = o => recommended.includes(o.key) ? 0 : 1;
    function mark() {
      for (const [key,node] of drawn) {
        const on = !!model[id]?.choice?.includes(key);
        node.className = on ? "option active" : "option";
        node.setAttribute("aria-pressed",String(on));
      }
    }
    for (const o of [...q.options].sort((a,b) => first(a)-first(b))) {
      const node = button("",() => {
        const now = model[id]?.choice || [];
        const rest = now.filter(k => k !== o.key);
        answer(id,{choice:now.includes(o.key) ? rest : q.type === "single" ? [o.key] : [...rest,o.key]});
        mark();
      });
      node.append(el("strong",o.key+". "+o.text));
      if (recommended.includes(o.key)) node.append(el("span",t.recommended,"tag"));
      if (o.detail) node.append(el("small",o.detail));
      drawn.push([o.key,node]);
      box.append(node);
    }
    mark();
    return box;
  }
  function question(q) {
    const id = "q-"+q.id;
    if (place.index === 0 && intro) panel.append(el("p",intro));
    panel.append(el("small",(place.index+1)+" / "+questions.length+(q.type === "multi" ? " · "+t.several : "")),el("h3",q.text));
    if (q.detail) panel.append(el("p",q.detail));
    if (q.audio) {
      // Never starts by itself. The reader decides when there is sound.
      const player = el("audio");
      player.controls = true;
      player.preload = "metadata";
      player.onerror = () => player.replaceWith(el("p",t.failed,"warning"));
      player.src = "/asset/"+item.key+"/"+q.audio.split("/").map(encodeURIComponent).join("/");
      media.set("",player);
      panel.append(player);
    }
    if (q.type !== "text") panel.append(choices(q,id));
    if (q.reason) panel.append(el("p",t.why+q.reason));
    panel.append(words(id,q.type === "text" ? t.yourAnswer : t.yourWords));
  }
  function overview() {
    panel.append(el("h3",t.overview));
    questions.forEach((q,index) => {
      const said = answerText(q,model["q-"+q.id]);
      const row = button("",() => show(index),"option");
      row.append(el("strong",(index+1)+". "+q.text),said ? el("span",said) : el("span",t.unanswered,"warning"));
      panel.append(row);
    });
    panel.append(words("whole",t.anything));
  }
  function show(index) {
    media.get("")?.pause?.();
    media.clear();
    place.index = Math.max(0,Math.min(questions.length,index));
    panel.replaceChildren();
    const last = place.index === questions.length;
    if (last) overview();
    else question(questions[place.index]);
    back.disabled = place.index === 0;
    next.hidden = last;
    hand.hidden = !last;
    next.textContent = place.index === questions.length-1 ? t.toOverview : t.next;
    window.scrollTo(0,0);
  }
  show(place.index);
  return panel;
}
function letters(n) {
  return (n >= 26 ? letters(Math.floor(n/26)-1) : "") + String.fromCharCode(65+n%26);
}
// A point, box or time without words would be dropped, so ask before submitting anything.
function unwritten() {
  const blank = [...editors.values()].filter(({note,input}) => (note.mark || note.start != null) && !input.value.trim());
  if (!blank.length) return false;
  alert(t.blank.replace("{n}",blank.length));
  blank[0].input.focus();
  return true;
}
function submit(op) {
  if (tooLong(model)) {
    denied = op;
    if (!blocked(current.id)) alert(t.long);
    return status();
  }
  if (unwritten()) return;
  if (op === "return" && !Object.values(model).some(n => n && n.text.trim())) return alert(t.required);
  if (op === "answer" && !Object.values(model).some(n => n && (n.text.trim() || n.choice))) return alert(t.noAnswer);
  // A decision covers every comment on screen, including ones stored earlier. If another
  // window changed them since, the conflict box must show and apply this screen’s text.
  enqueue(op,{...model});
}
async function openItem(id) {
  const seq = ++sequence;
  const detail = $("detail");
  current = buffer = denied = null;
  held = {};
  for (const player of media.values()) player.pause?.();
  media.clear();
  titles.clear();
  editors.clear();
  detail.replaceChildren();
  detail.hidden = !id;
  $("queue").hidden = !!id;
  window.scrollTo(0,0);
  if (!id) return poll();
  try {
    // Read again if a queued edit was stored meanwhile, or the copy would lack it.
    let item, queued;
    const gone = await abandoned(id);
    do {
      queued = pending().filter(x => x.id === id && !x.error);
      item = await read("/api/item/"+encodeURIComponent(id));
      if (seq !== sequence) return;
    } while (queued.some(x => !load(x.uid)));
    current = item;
    model = {...item.notes,...item.drafts};
    revision = item.revision;
    base = item.base;
    // Continue work of this page or of a closed one, but not of another open window.
    const waiting = pending().filter(x => matches(x) && (x.owner === tab || gone.has(x.owner)));
    for (const task of waiting) {
      if (!task.error && task.revision === revision && task.base === base) {
        Object.assign(model,task.changes);
        persist({...task,owner:tab});
        revision++;
        base = task.uid;
      }
    }
    const stuck = blocked(id) || waiting.find(x => x.error);
    if (stuck) {
      Object.assign(model,stuck.changes);
      persist({...stuck,owner:tab});
    }
    const head = el("div");
    head.id = "heading";
    detail.append(head);
    updateHeading(item);
    if (item.status !== "missing" && !item.survey) {
      if (item.files) {
        let index = 0;
        if (item.subfolders.length) {
          detail.append(el("p",t.subfolders.replace("{n}",item.subfolders.length),"warning"));
        }
        item.files.forEach(file => detail.append(asset(item,file,file.kind === "text" ? "•" : letters(index++))));
      }
      else detail.append(asset(item,item));
    }
    const actions = el("div",null,"actions");
    if (item.survey) {
      const result = el("p");
      result.id = "filed";
      detail.append(result,cards(item,actions));
      drawFiled();
    } else {
      editor = el("section",null,"panel");
      editor.append(el("h3",t.notes));
      addEditor("whole",model.whole || {text:""});
      for (const [key,note] of Object.entries(model)) if (key !== "whole" && note) addEditor(key,note);
      detail.append(editor);
    }
    const msg = el("small");
    msg.id = "message";
    if (!item.survey) for (const op of ["save","approve","return","pending"]) {
      actions.append(button(t[op],() => submit(op),op === "approve" ? "primary" : op === "return" ? "danger" : ""));
    }
    actions.append(msg);
    const previous = el("section",null,"panel");
    previous.id = "history";
    previous.hidden = !item.history.length;
    detail.append(previous,actions);
    historyPanel(item);
    status();
  } catch (error) {
    if (seq !== sequence) return;
    const unknown = error.status === 404;
    detail.append(button("← "+t.back,home),el("p",unknown ? t.unknown+id : t.failed,"warning"));
    if (!unknown) report(error);
  }
}
async function boot() {
  try {
    await session();
    status();
    await flush();
    await poll();
    if (location.hash) await openItem(location.hash.slice(1));
    setInterval(poll,3500);
    setInterval(flush,250);
    window.addEventListener("storage",e => {
      status();
      // Another window settled this page’s conflict, so load the outcome.
      if (e.key?.startsWith(prefix) && e.oldValue && !e.newValue) {
        const old = JSON.parse(e.oldValue);
        if (old.error && old.owner === tab && old.id === current?.id && !blocked(old.id)) openItem(old.id);
      }
    });
  } catch (error) {
    report(error);
    setTimeout(boot,2500);
  }
}
boot();