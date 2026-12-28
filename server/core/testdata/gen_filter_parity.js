// Makes filter_parity.json: varied test leads, many filters and sorts, and the leads the PAGE's own code picks
// for each (index.html: matches, sortedLeads), run in local mode. core/tests_leadquery.py checks the server's
// filter engine (core/leadquery.py) picks exactly the same leads in the same order.
//
// Run again after changing the page's filters:   node server/core/testdata/gen_filter_parity.js
// (from the repository folder; it sets its own time zone and clock, so the output is the same on every computer).
process.env.TZ = "America/New_York";
const fs = require("fs"), path = require("path"), vm = require("vm");
const ROOT = path.resolve(__dirname, "../../..");
const html = fs.readFileSync(path.join(ROOT, "index.html"), "utf8");
const lines = html.split(/\r?\n/);
const start = lines.findIndex((l, i) => i > 400 && l === "<script>");
const end = lines.findIndex((l, i) => i > start && l === "</script>");
const body = lines.slice(start + 2, end - 1); // inside "<script>\n{" ... "}\n</script>"

// split into top-level statements: a line at column 0 starts one; indented lines and closing brackets continue it
const stmts = [];
for (const l of body) {
  if (stmts.length && (/^[\s})\]]/.test(l) || l === "")) stmts[stmts.length - 1] += "\n" + l;
  else stmts.push(l);
}

const NOW = Date.UTC(2026, 5, 17, 15, 30); // Wed 17 June 2026, 11:30 in New York
const anyObj = new Proxy(function () {}, { get: (t, k) => k === Symbol.toPrimitive ? () => "" : anyObj, apply: () => anyObj, construct: () => anyObj });
const ctx = vm.createContext({
  console, setTimeout: () => 0, clearTimeout: () => {}, requestAnimationFrame: () => 0, cancelAnimationFrame: () => {},
  localStorage: { getItem: () => null, setItem: () => {} }, location: { hash: "", search: "" }, document: anyObj,
  window: anyObj, navigator: { userAgent: "node" }, MutationObserver: function () { return { observe() {} } },
  ResizeObserver: function () { return { observe() {} } }, addEventListener: () => {}, innerWidth: 1200, scrollY: 0, innerHeight: 800,
  crypto: { randomUUID: () => "x" + Math.random().toString(36).slice(2) }, performance: { now: () => 0 }, indexedDB: undefined,
});
vm.runInContext(`(()=>{const R=Date;class FD extends R{constructor(...a){a.length?super(...a):super(${NOW})}static now(){return ${NOW}}}globalThis.Date=FD})()`, ctx);
let failed = 0;
// only declarations: statements that do something at load (start the app, wire up the screen) are left out
for (const s of stmts) { if (!/^(const|let|var|function|async function|class) /.test(s)) { failed++; continue; } try { vm.runInContext(s, ctx); } catch (e) { failed++; } }
const need = ["matches", "fdefs", "normF", "sortVal", "FOPS", "PERIODS", "allCols", "scanFields"];
for (const n of need) if (vm.runInContext(`typeof ${n}`, ctx) === "undefined") throw new Error("page code not loaded: " + n);

// ---- test data (seeded, so the same every run) ----
let seed = 7;
const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
const pick = a => a[Math.floor(rnd() * a.length)];
const maybe = (p, f) => rnd() < p ? f() : undefined;
const DAYMS = 864e5;
const anyDate = () => pick([
  () => NOW - Math.floor(rnd() * 400) * DAYMS - Math.floor(rnd() * DAYMS),
  () => NOW + Math.floor(rnd() * 60) * DAYMS,
  () => new Date(NOW - Math.floor(rnd() * 200) * DAYMS).toISOString(),
  () => new Date(NOW - Math.floor(rnd() * 200) * DAYMS).toISOString().slice(0, 10),
  () => new Date(NOW - Math.floor(rnd() * 200) * DAYMS).toISOString().slice(0, 16),
  () => "2026-06-" + String(1 + Math.floor(rnd() * 30)).padStart(2, "0"),
  () => "6/" + (1 + Math.floor(rnd() * 28)) + "/2026",
  () => "", () => 0, () => null, () => "not a date", () => "2026-02-30", () => "2026-13-01",
])();
const WORDS = ["acme", "fuel", "Gas", "station", "Mart", "quick-stop", "Café", "o'neil", "Bros.", "Fuel&Go", "north", "NORTH", "7-eleven", "x_y", "50%", "a"];
const name = () => Array.from({ length: 1 + Math.floor(rnd() * 3) }, () => pick(WORDS)).join(pick([" ", " ", "-", ", "]));
const phone = () => pick(["+15551234567", "(555) 123-4567", "555.987.6543", "+44 20 7946 0958", "12", "", "call me"]);
const email = () => pick(["bob@acme.com", "Sue@Fuel.co", "x@y.z", "", "noemail", "BOB@ACME.COM"]);
const owners = ["1001", "1002", "ai", "", "999", null];
const cfg = {
  stages: [{ k: "new", n: "New", t: "open" }, { k: "hot", n: "Hot", t: "open" }, { k: "won", n: "Won", t: "won" }, { k: "lost", n: "Lost", t: "lost" }],
  statuses: ["Potential", "Qualified", "Customer", "Bad Fit"],
  fields: [
    { k: "gallons", n: "Gallons", type: "number" }, { k: "renewal", n: "Renewal", type: "date" },
    { k: "brand", n: "Brand", type: "select", options: ["Shell", "BP", "Exxon"] }, { k: "notes2", n: "Extra notes", type: "text" },
    { k: "secret", n: "Secret", type: "text", view: "admin" }, { k: "hid", n: "Hidden one", type: "text", hidden: true },
    { k: "close_status", n: "Close status", type: "select", options: ["Old A", "Old B"] },
  ],
  contactFields: [{ k: "role", n: "Role", type: "select", options: ["Owner", "Manager"] }, { k: "bday", n: "Birthday", type: "date" }],
};
const leads = [];
for (let i = 0; i < 360; i++) {
  const legacy = rnd() < 0.05;
  const l = { id: "L" + i, name: maybe(0.95, name), createdAt: maybe(0.9, anyDate), updatedAt: maybe(0.9, anyDate) };
  l.stage = maybe(0.85, () => pick(["new", "hot", "won", "lost", "gone", "", 0]));
  l.owner = maybe(0.9, () => pick(owners));
  l.status = maybe(0.6, () => pick(["Potential", "Qualified", "Customer", "Bad Fit", "", null]));
  l.tags = maybe(0.8, () => Array.from({ length: Math.floor(rnd() * 3) }, () => pick(["vip", "Fuel", "north", "cold", ""])));
  l.source = maybe(0.6, () => pick(["Web", "Close", "Referral", "", 0]));
  l.value = maybe(0.7, () => pick([0, 100, 2500.5, "300", "", null, "abc", -5, "1e3", " 42 "]));
  l.url = maybe(0.4, () => pick(["https://acme.com", "www.fuel.co", "", "http://x.y/50%_off"]));
  l.desc = maybe(0.4, () => name() + " likes " + name());
  l.address = maybe(0.4, () => pick(["1 Main St, Austin, TX 78701", "22 North Rd", ""]));
  l.city = maybe(0.5, () => pick(["Austin", "austin", "New York", "", 12345]));
  l.state = maybe(0.5, () => pick(["TX", "NY", "tx", ""]));
  l.zip = maybe(0.5, () => pick(["78701", "10001-1234", 7870, ""]));
  l.street = maybe(0.3, () => pick(["1 Main St", "22 North Rd"]));
  l.lastContact = maybe(0.6, anyDate);
  l.wonAt = maybe(0.2, anyDate);
  l.createdBy = maybe(0.5, () => pick(["1001", "1002", "", null]));
  l.closeId = maybe(0.3, () => pick(["lead_abc123", "lead_XYZ", ""]));
  l.custom = maybe(0.85, () => {
    const c = {};
    if (rnd() < 0.6) c.gallons = pick([1000, 0, "2000", "", "lots", 12.5]);
    if (rnd() < 0.5) c.renewal = anyDate();
    if (rnd() < 0.5) c.brand = pick(["Shell", "BP", "Exxon", "", null, ["Shell"]]);
    if (rnd() < 0.4) c.notes2 = name();
    if (rnd() < 0.3) c.secret = "s3cret " + name();
    if (rnd() < 0.2) c.hid = name();
    if (rnd() < 0.3) c.close_status = pick(["Old A", "Old B"]);
    if (rnd() < 0.4) c.pumps = pick([2, 4, 8, 0]);
    if (rnd() < 0.3) c.inspectedAt = NOW - Math.floor(rnd() * 300) * DAYMS;
    if (rnd() < 0.3) c.brands_list = pick([["Shell", "BP"], ["Exxon"], [], [["Nested", "x"]]]);
    if (rnd() < 0.3) c.opened = pick(["2025-01-05", "2026-06-01", "2026-06-17"]);
    if (rnd() < 0.2) c.mixed = pick([5, "five", "2026-01-01"]);
    if (rnd() < 0.2) c.flag = pick([true, false]);
    return c;
  });
  if (rnd() < 0.3) l.region = pick(["South", "north east", "", 7]);
  if (rnd() < 0.2) l.employees = pick([5, 50, 500]);
  if (rnd() < 0.2) l.lastVisitAt = NOW - Math.floor(rnd() * 100) * DAYMS;
  if (rnd() < 0.2) l.brandsCarried = pick([["Shell"], ["BP", "Exxon"], []]);
  if (legacy) { l.contact = name(); l.phone = phone(); l.email = email(); }
  else l.contacts = maybe(0.9, () => Array.from({ length: Math.floor(rnd() * 4) }, () => {
    const c = { name: maybe(0.9, name), title: maybe(0.5, () => pick(["Owner", "GM", "owner/operator", ""])), phone: maybe(0.8, phone), email: maybe(0.8, email) };
    if (rnd() < 0.3) c.otherPhones = [phone(), phone()];
    if (rnd() < 0.3) c.otherEmails = [email()];
    if (rnd() < 0.2) c.urls = pick([["https://linkedin.com/in/bob"], ["", "x.com/sue"]]);
    if (rnd() < 0.4) c.custom = { role: pick(["Owner", "Manager", ""]), bday: anyDate(), shoe: pick([9, 10, "11"]), langs: pick([["en", "es"], ["fr"]]) };
    if (rnd() < 0.2) c.linkedinId = pick(["abc", 123, ""]);
    return c;
  }));
  for (const k of Object.keys(l)) if (l[k] === undefined) delete l[k];
  leads.push(l);
}
const tasks = [];
for (let i = 0; i < 260; i++) tasks.push({ id: "T" + i, leadId: "L" + Math.floor(rnd() * 360), text: "Call " + name(), due: pick(["2026-06-10", "2026-06-17", "2026-06-18", "2026-07-01", "", undefined, "2025-12-31"]), done: pick([false, false, true, undefined, 0, 1]) });
const acts = [];
for (let i = 0; i < 500; i++) {
  const type = pick(["call", "email", "note", "sms"]);
  const a = { id: "A" + i, leadId: "L" + Math.floor(rnd() * 360), type, at: NOW - Math.floor(rnd() * 120 * DAYMS), text: pick(["Talked about diesel prices", "Left voicemail", "Sent PRICE sheet", "follow up in fall", ""]) };
  if (type === "email") { a.outcome = pick(["sent", "Received", "received reply", ""]); if (rnd() < 0.5) a.openedAt = a.at + 3600e3; }
  acts.push(a);
}
for (const t of tasks) if (t.due === undefined) delete t.due;

// ---- load into the page code ----
ctx.__data = JSON.parse(JSON.stringify({ leads, tasks, acts, cfg }));
vm.runInContext(`cfg=__data.cfg;leads=__data.leads;tasks=__data.tasks;acts=__data.acts;serverMode=false;isAdmin=true;role="owner";me="1003";
  names={"1001":"Alice Smith","1002":"bob jones","1003":"Admin"};buildIndex();actRev={}`, ctx);

// ---- filters ----
const defs = vm.runInContext("fdefs().map(d=>({k:d.k,t:d.t,m:!!d.m,o:d.o?d.o().map(x=>x[0]):null}))", ctx);
const FOPS = vm.runInContext("FOPS", ctx), PERIODS = vm.runInContext("PERIODS.map(p=>p[0])", ctx);
const filters = [];
const add = (label, f) => filters.push({ label, f });
const textVals = ["acme", "FUEL", "north", "a", "o'neil", "50%", "x_y", "555", "5551234567", "123-4567", "bob@acme", "café", "  gas  ", "fuel station", "st", "zz-nothing", "7"];
for (const d of defs) {
  for (const [op] of FOPS[d.t] || []) {
    if (d.t === "text") { if (["empty", "nempty"].includes(op)) add(`${d.k} ${op}`, { rules: [{ f: d.k, op }] }); else for (const v of (["name", "cphone", "cemail", "city"].includes(d.k) ? textVals : textVals.filter((_, i) => (i + d.k.length) % 4 === 0))) add(`${d.k} ${op} ${v}`, { rules: [{ f: d.k, op, v }] }); }
    else if (d.t === "num") { if (["empty", "nempty"].includes(op)) add(`${d.k} ${op}`, { rules: [{ f: d.k, op }] }); else for (const v of ["0", "100", "2500.5", "-1", "1000", "3abc", "abc", ""]) add(`${d.k} ${op} ${v}`, { rules: [{ f: d.k, op, v, v2: "500" }] }); }
    else if (d.t === "date") {
      if (["period", "nperiod"].includes(op)) for (const v of PERIODS) add(`${d.k} ${op} ${v}`, { rules: [{ f: d.k, op, v }] });
      else if (["last", "notlast", "ago"].includes(op)) for (const v of ["0", "1", "7", "30", "365", "x"]) add(`${d.k} ${op} ${v}`, { rules: [{ f: d.k, op, v }] });
      else if (["never", "nempty"].includes(op)) add(`${d.k} ${op}`, { rules: [{ f: d.k, op }] });
      else for (const [v, v2] of [["2026-06-01", "2026-06-17"], ["2026-06-17", "2026-06-01"], ["2025-01-01", "2026-01-01"], ["bad", "2026-01-01"]]) add(`${d.k} ${op} ${v}`, { rules: [{ f: d.k, op, v, v2 }] });
    }
    else if (d.t === "choice") {
      if (["empty", "nempty"].includes(op)) add(`${d.k} ${op}`, { rules: [{ f: d.k, op }] });
      else { const o = d.o || []; const sets = [o.slice(0, 1), o.slice(1, 3), [""], ["_open"], ["nope"], o]; if (d.k === "stage") sets.push(["_open", "won"]); for (const v of sets) if (v.length) add(`${d.k} ${op} ${JSON.stringify(v)}`, { rules: [{ f: d.k, op, v }] }); }
    }
    else if (d.t === "task") add(`task ${op}`, { rules: [{ f: "task", op }] });
  }
}
add("tags any of other-lead tags", { rules: [{ f: "tags", op: "any", v: ["vip", "cold"] }] });
add("x: list", { rules: [{ f: "x:brandsCarried", op: "contains", v: "bp" }] });
add("or group", { mode: "or", rules: [{ f: "city", op: "is", v: "austin" }, { f: "value", op: "gt", v: "1000" }] });
add("nested", { rules: [{ f: "stage", op: "any", v: ["_open"] }, { g: 1, mode: "or", rules: [{ f: "cemail", op: "contains", v: "acme" }, { g: 1, mode: "and", rules: [{ f: "task", op: "overdue" }, { f: "owner", op: "none", v: ["1001"] }] }] }] });
add("empty group ignored", { rules: [{ g: 1, mode: "or", rules: [] }, { f: "name", op: "contains", v: "" }] });
add("unknown field ignored", { rules: [{ f: "nope", op: "contains", v: "x" }] });
add("hidden field ignored for rep", { rules: [{ f: "c:secret", op: "nempty" }] });
for (const q of ["acme", "fuel", "diesel", "price", "555", "bob@", "s3cret", "50%", "_", "café", "o'neil", "shell"]) add(`search ${q}`, { q });
add("search+rules", { q: "north", rules: [{ f: "value", op: "gte", v: "100" }] });
add("ids", { ids: "L1,L5,L77,L999" });
add("legacy fixed", { stage: "hot", owner: "_none", tag: "vip", contacted: "30", vmin: 50 });
add("legacy or", { status: "Qualified", mode: "or", rules: [{ f: "city", op: "contains", v: "aus" }, { f: "state", op: "is", v: "tx" }] });
add("legacy never contacted + task", { contacted: "never", task: "any", vmax: "1000" });

const run = (rank, admin) => {
  vm.runInContext(`role=${JSON.stringify(rank)};isAdmin=${admin};serverMode=false`, ctx);
  return filters.map(({ f }) => { ctx.__f = f; return vm.runInContext("leads.filter(l=>matches(l,__f)).map(l=>l.id)", ctx); });
};
const expectAdmin = run("owner", true);

// ---- sorts (all leads) ----
const cols = vm.runInContext("allCols().map(c=>c[0])", ctx);
const sorts = [];
for (const k of [...cols, "updatedAt"]) for (const dir of [1, -1]) {
  ctx.__k = k; ctx.__d = dir;
  const ids = vm.runInContext(`(()=>{const emp=v=>v===""||v===null||v===undefined;const A=leads.map(l=>[sortVal(l,__k),l]);
    A.sort((a,b)=>{const x=a[0],y=b[0];if(emp(x)!==emp(y))return emp(x)?1:-1;return(x<y?-1:x>y?1:0)*__d});return A.map(a=>a[1].id)})()`, ctx);
  const vals = vm.runInContext(`(()=>{const m={};for(const l of leads)m[l.id]=sortVal(l,__k);return m})()`, ctx);
  sorts.push({ k, dir, n: ids.length, vals: dir > 0 ? vals : undefined });
}
// which leads matched, as a hex bit string: bit i (counting from the left) is lead L<i>
const bits = ids => { const b = new Array(Math.ceil(leads.length / 4)).fill(0); for (const id of ids) { const i = +id.slice(1); b[i >> 2] |= 8 >> (i & 3); } return b.map(x => x.toString(16)).join(""); };
// ---- whole-list numbers (stats, Reports, Settings, the Pipeline board), the page's way ----
const SINCE = NOW - 30 * DAYMS;
const summary = vm.runInContext(`(()=>{const out={stages:{},open:{n:0,value:0},wonMonth:0,newLeads:0,won:{n:0,value:0},owners:{}};
  const d=new Date(),m0=new Date(d.getFullYear(),d.getMonth(),1).getTime(),since=${SINCE},inP=t=>(t||0)>=since;
  for(const l of leads){const s=stg(l.stage),v=+l.value||0,e=out.stages[s.k]||(out.stages[s.k]={n:0,value:0});e.n++;e.value+=v;
   const o=out.owners[l.owner||""]||(out.owners[l.owner||""]={open:0,val:0,won:0,n:0});o.n++;
   if(s.t==="open"){out.open.n++;out.open.value+=v;o.open++;o.val+=v}
   if(s.t==="won"&&(l.wonAt||0)>=m0)out.wonMonth+=v;
   if(s.t==="won"&&inP(l.wonAt)){out.won.n++;out.won.value+=v;o.won+=v}
   if(inP(l.createdAt))out.newLeads++}
  out.statuses=Object.fromEntries(stCounts());out.tags=allTags();out.sources=allSources();
  out.used={lead:{},contact:{}};for(const k of ["gallons","renewal","brand","pumps","secret"]){
   out.used.lead[k]=leads.filter(l=>(l.custom||{})[k]!==undefined&&(l.custom||{})[k]!=="").length;
   out.used.contact[k]=leads.filter(l=>contactsOf(l).some(c=>(c.custom||{})[k]!==undefined&&(c.custom||{})[k]!=="")).length}
  for(const k of ["role","bday","shoe"])out.used.contact[k]=leads.filter(l=>contactsOf(l).some(c=>(c.custom||{})[k]!==undefined&&(c.custom||{})[k]!=="")).length;
  const byS=new Map();for(const l of leads.filter(l=>matches(l,{rules:[{f:"value",op:"nempty"}]}))){const k=stg(l.stage).k;let a=byS.get(k);if(!a)byS.set(k,a=[]);a.push(l)}
  out.board={};for(const [k,a] of byS){a.sort((a1,b1)=>(b1.updatedAt||0)-(a1.updatedAt||0));out.board[k]={n:a.length,value:a.reduce((x,l)=>x+(+l.value||0),0),top:a.slice(0,5).map(l=>l.id),upd:Object.fromEntries(a.map(l=>[l.id,l.updatedAt||0]))}}
  return out})()`, ctx);
const out = { now: NOW, tz: process.env.TZ, cfg, leads, tasks, acts, names: { "1001": "Alice Smith", "1002": "bob jones", "1003": "Admin" },
  filters: filters.map((x, i) => ({ ...x, admin: bits(expectAdmin[i]) })), sorts, summary, since: SINCE };
fs.writeFileSync(path.join(__dirname, "filter_parity.json"), JSON.stringify(out));
console.log(`page code: ${stmts.length} statements (${failed} skipped). ${leads.length} leads, ${filters.length} filters, ${sorts.length} sorts.`);
