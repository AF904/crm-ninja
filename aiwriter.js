/* CRM Ninja AI email writer: Email > AI writer. Loaded by email.js the first time the tab opens.
   Create: describe an email, pick library items, look things up on the web, get 1-3 versions.
   Library: images, content, color themes (backgrounds) and instructions the AI writes from.
   Auto plans: a new email on the next topic every 1-365 days, emailed to reviewers for approval.
   Approvals / review: approve and it goes out as a blast to the Lead Group (worked out here in the browser).
   Settings: the team's own AI keys (OpenAI, Gemini, OpenRouter or Anthropic), photo and web search. */
(()=>{
const C=window.CRM,E=window.EmailUI,esc=C.esc,toast=C.toast,api=C.api;
const $q=(s,r=document)=>r.querySelector(s),$$=(s,r=document)=>[...r.querySelectorAll(s)];
const A={st:null,lib:null,tpls:null,plans:null,drafts:null,results:[],busy:false,instr:new Set(),libSel:new Set(),bg:"",tpl:"",n:2,sources:[],prompt:"",
 libKind:"image",libEdit:null,found:[],plan:null,draft:null,keys:{}};
const PAGES=[["create","Create"],["library","Library"],["plans","Auto plans"],["approvals","Approvals"],["settings","Settings"]];
const KINDS=[["image","Images"],["content","Content"],["background","Backgrounds"],["instruction","Instructions"]];
const page=()=>{const h=location.hash.slice(1).split("/");return{p:["library","plans","approvals","review","settings"].includes(h[2])?h[2]:"create",id:h[3]||""}};
const meta=()=>E.meta||{accounts:[],settings:{}};
const canBlast=()=>!!meta().canBlast,isAdmin=()=>!!meta().isAdmin,canWrite=()=>meta().canWrite!==false;
const groups=()=>(C.orderedViews?C.orderedViews():C.views)||[];
const people=()=>(C.users||[]).filter(u=>u&&u.id);
const when=d=>d?new Date(d).toLocaleString([],{month:"short",day:"numeric",hour:"numeric",minute:"2-digit"}):"";
const STATUS={draft:"Draft",proposed:"Waiting for approval",approved:"Approved and sent",rejected:"Rejected",failed:"Failed"};
const isoLocal=d=>{const z=new Date(d.getTime()-d.getTimezoneOffset()*6e4);return z.toISOString().slice(0,16)};

/* merge fields filled for a sample contact, for previews */
function fill(h){const s=meta().settings||{},S={"contact.first_name":"Alex","contact.last_name":"Sample","contact.name":"Alex Sample","contact.email":"alex@example.com","contact.title":"Owner",
 "lead.name":"Sample Company","lead.url":"https://example.com","user.name":(C.meInfo&&C.meInfo.name)||"You","user.first_name":((C.meInfo&&C.meInfo.name)||"You").split(" ")[0],
 "user.signature":"<i style='color:#6a7090'>Your signature</i>","company.name":s.company||"Your company","today":new Date().toLocaleDateString([],{month:"long",day:"numeric",year:"numeric"})};
 return String(h||"").replace(/\{\{\s*([\w.]+)\s*(?:\|\s*([^}]*?))?\s*\}\}/g,(m,k,fb)=>S[k]!=null?S[k]:(fb||""))}
const doc=h=>`<!doctype html><html><head><meta charset="utf-8"><base target="_blank"></head><body style="margin:0">${fill(h)}</body></html>`;
function groupCount(id){if(!id)return null;const L=E.groupLeads(id);return{leads:L.length,emails:L.filter(l=>C.contactsOf(l).some(c=>c.email)).length,ids:L.map(l=>l.id)}}

document.head.insertAdjacentHTML("beforeend",`<style id="aiw-css">
#aiw .aw-nav{display:flex;gap:6px;flex-wrap:wrap;margin:0 0 14px}
#aiw .aw-nav a{color:var(--mute);text-decoration:none;font-weight:700;padding:7px 12px;border-radius:9px;font-size:15px;display:flex;gap:6px;align-items:center;min-height:40px}
#aiw .aw-nav a[aria-current=page]{background:var(--panel2);color:var(--ink)}
#aiw .aw-nav .n{font-size:12px;background:var(--yel);color:#0b1433;border-radius:99px;padding:0 7px;font-weight:800}
#aiw .aw-cols{display:flex;flex-wrap:wrap;gap:16px;align-items:flex-start}
#aiw .aw-side{flex:1 1 340px;max-width:460px;display:grid;gap:12px}
#aiw .aw-main{flex:999 1 520px;display:grid;gap:12px;min-width:0}
#aiw .aw-chips{display:flex;flex-wrap:wrap;gap:6px}
#aiw .aw-chip{display:inline-flex;gap:6px;align-items:center;border:1px solid var(--line);border-radius:99px;padding:4px 10px;font-size:14px;color:var(--ink);min-height:36px;cursor:pointer}
#aiw .aw-chip input{width:auto;min-height:0}
#aiw .aw-thumbs{display:grid;grid-template-columns:repeat(auto-fill,minmax(110px,1fr));gap:8px}
#aiw .aw-thumb{position:relative;border:2px solid transparent;border-radius:10px;overflow:hidden;background:var(--bg);padding:0;min-height:0;display:block;text-align:left}
#aiw .aw-thumb img{width:100%;height:84px;object-fit:cover;display:block}
#aiw .aw-thumb span{display:block;font-size:12px;padding:4px 6px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:var(--ink)}
#aiw .aw-thumb[aria-pressed=true]{border-color:var(--yel)}
#aiw .aw-results{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:12px}
#aiw .aw-card{background:var(--panel);border-radius:14px;padding:12px;display:grid;gap:10px;align-content:start}
#aiw .aw-card iframe,#aiw .aw-pv iframe{width:100%;height:460px;border:0;border-radius:10px;background:#fff;display:block}
#aiw .aw-pv{background:#e9ecf5;border-radius:14px;padding:12px}
#aiw .aw-pv iframe{height:calc(100vh - 300px);min-height:520px}
#aiw .aw-wait{height:460px;border-radius:10px;background:var(--bg);display:grid;place-items:center;color:var(--mute);text-align:center;padding:20px}
#aiw .aw-src{font-size:13px;display:flex;gap:8px;align-items:center;justify-content:space-between;border-top:1px solid var(--line);padding-top:6px}
#aiw .aw-src a{color:var(--teal);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#aiw .aw-row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
#aiw .aw-grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
#aiw .aw-libgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:10px}
#aiw .aw-item{background:var(--panel);border-radius:12px;padding:10px;display:grid;gap:6px;align-content:start}
#aiw .aw-item img{width:100%;height:130px;object-fit:cover;border-radius:8px;background:var(--bg)}
#aiw .aw-item p{margin:0;font-size:13px;color:var(--mute);max-height:5.2em;overflow:hidden}
#aiw .aw-swatch{height:70px;border-radius:8px;display:grid;place-items:center;font-size:13px;border:1px solid var(--line)}
#aiw .aw-st{font-size:12px;font-weight:800;border-radius:99px;padding:2px 9px;background:var(--panel2);white-space:nowrap}
#aiw .aw-st.proposed{background:#f7e46333;color:var(--yel)}#aiw .aw-st.approved{background:#7ee08a33;color:#7ee08a}#aiw .aw-st.rejected,#aiw .aw-st.failed{background:#e8452c33;color:#ff8c78}
#aiw .aw-err{color:#ff8c78;font-size:14px}
#aiw table.aw-tab{width:100%;border-collapse:collapse;font-size:15px}#aiw .aw-tab th,#aiw .aw-tab td{text-align:left;padding:10px;border-bottom:1px solid var(--line);vertical-align:top}
#aiw .aw-tab th{color:var(--mute);font-size:13px}
#aiw label.cb{display:flex;gap:8px;align-items:center;color:var(--ink);font-size:15px}#aiw label.cb input{width:auto;min-height:0}
#aiw textarea{resize:vertical}
@media(max-width:700px){#aiw .aw-grid2{grid-template-columns:minmax(0,1fr)}}
</style>`);

/* ---------- loading ---------- */
async function load(what,force){
 if(what.includes("st")&&(force||!A.st))A.st=await api("GET","/api/aiw/settings").catch(()=>A.st);
 if(what.includes("lib")&&(force||!A.lib))A.lib=await api("GET","/api/aiw/library").catch(()=>A.lib||[]);
 if(what.includes("tpl")&&(force||!A.tpls))A.tpls=await api("GET","/api/mail/templates").catch(()=>A.tpls||[]);
 if(what.includes("plans")&&(force||!A.plans))A.plans=await api("GET","/api/aiw/plans").catch(()=>A.plans||[]);
 if(what.includes("drafts")&&(force||!A.drafts))A.drafts=await api("GET","/api/aiw/drafts").catch(()=>A.drafts||[]);}
const libOf=k=>(A.lib||[]).filter(i=>i.kind===k);
function count(){E.loadMeta().then(m=>{for(const el of $$("[data-aicount]")){el.textContent=m.ai_approvals||"";el.hidden=!m.ai_approvals}})}

/* ---------- frame ---------- */
async function draw(B){
 const {p}=page(),n=meta().ai_approvals||0;
 B.innerHTML=`<div id="aiw"><nav class="aw-nav" aria-label="AI writer">${PAGES.map(([k,t])=>`<a href="#email/ai${k==="create"?"":"/"+k}" ${p===k||(p==="review"&&k==="approvals")?'aria-current="page"':""}>${t}${k==="approvals"?`<span class="n" data-aicount ${n?"":"hidden"}>${n||""}</span>`:""}</a>`).join("")}</nav><div id="aw-body"><p class="mute">Loading…</p></div></div>`;
 const root=$q("#aiw");root.addEventListener("click",onClick);root.addEventListener("change",onChange);root.addEventListener("input",onInput);
 await load(["st"]);
 if(p==="create"){await load(["lib","tpl"]);return drawCreate()}
 if(p==="library"){await load(["lib"]);return drawLibrary()}
 if(p==="plans"){await load(["lib","tpl","plans"]);return drawPlans()}
 if(p==="approvals"){await load(["drafts"],true);return drawApprovals()}
 if(p==="review")return drawReview(page().id);
 return drawSettings()}
const body=()=>$q("#aw-body");
const notReady=()=>A.st&&!A.st.ready?`<div class="box" style="border:2px solid var(--yel)"><b>Add an AI key first.</b> <span class="mute">${isAdmin()?`Go to <a href="#email/ai/settings" style="color:var(--teal)">Settings</a> and paste an OpenAI, Gemini, OpenRouter or Anthropic key.`:"Ask an Owner or Admin to add one in AI writer › Settings."}</span></div>`:"";

/* ---------- create ---------- */
function picker(kind,sel,attr){const L=libOf(kind);if(!L.length)return `<p class="mute" style="font-size:13px;margin:0">None yet. <a href="#email/ai/library" style="color:var(--teal)">Add some in the Library</a>.</p>`;
 if(kind==="image")return `<div class="aw-thumbs">${L.map(i=>`<button type="button" class="aw-thumb" data-${attr}="${i.id}" aria-pressed="${sel.has(i.id)}" title="${esc(i.title)}"><img src="${esc(i.url)}" alt="" loading="lazy"><span>${esc(i.title)}</span></button>`).join("")}</div>`;
 return `<div class="aw-chips">${L.map(i=>`<label class="aw-chip" title="${esc((i.text||"").slice(0,200))}"><input type="checkbox" data-${attr}="${i.id}" ${sel.has(i.id)?"checked":""}> ${esc(i.title)}</label>`).join("")}</div>`}
function bgOpts(v){return `<option value="">Default colors</option>`+libOf("background").map(i=>`<option value="${i.id}" ${String(v)===String(i.id)?"selected":""}>${esc(i.title)}</option>`).join("")}
function tplOpts(v){return `<option value="">No template: write freely</option>`+(A.tpls||[]).map(t=>`<option value="${t.id}" ${String(v)===String(t.id)?"selected":""}>${esc(t.name)}</option>`).join("")}
function drawCreate(){const st=A.st||{};
 body().innerHTML=`${notReady()}<div class="aw-cols"><div class="aw-side">
 <section class="box" style="display:grid;gap:10px"><label>Describe the email<textarea id="awPrompt" rows="6" placeholder="e.g. Holiday promo for online store owners: zero-fee card processing, free setup until Jan 15. Friendly, a little funny. Button: book a 10-minute call at https://…">${esc(A.prompt)}</textarea></label>
  <div class="aw-grid2"><label>Colors<select id="awBg">${bgOpts(A.bg)}</select></label><label>Versions<select id="awN">${[1,2,3].map(n=>`<option ${A.n===n?"selected":""}>${n}</option>`).join("")}</select></label></div>
  <label>Follow a template's layout and tone<select id="awTpl">${tplOpts(A.tpl)}</select></label>
  <button class="pri" data-awgen ${A.busy||!canWrite()?"disabled":""}>${A.busy?"Writing…":"✨ Write it"}</button>
  <small class="mute">Uses ${esc((st.services&&st.services.text||[]).find(x=>x[0]===st.text_service)?.[1]||"your AI")}${st.text_model?` (${esc(st.text_model)})`:""}. Each version is one AI request.</small></section>
 <section class="box"><h3>Instructions</h3><p class="mute">How to write: tone, rules, offers. Pick any.</p>${picker("instruction",A.instr,"awinstr")}</section>
 <section class="box"><h3>Content to use</h3><p class="mute">Facts, offers, product notes from the Library.</p>${picker("content",A.libSel,"awlib")}</section>
 <section class="box"><h3>Images</h3><p class="mute">Picked images are used first. Otherwise the AI finds a free photo (${esc(st.image_service||"openverse")}).</p>${picker("image",A.libSel,"awlib")}</section>
 <section class="box" style="display:grid;gap:8px"><h3>Look it up on the web</h3><p class="mute" style="margin:0">Facts from these pages go to the AI with a link back. ${st.web_service==="none"?"Web search is off; you can still paste page links.":""}</p>
  ${st.web_service!=="none"?`<input id="awQ" placeholder="Search the web, e.g. holiday shopping trends 2026">`:""}
  <textarea id="awUrls" rows="2" placeholder="Or paste page links, one per line"></textarea>
  <button class="ghost" data-awlook>🔎 Look up</button><div id="awSources">${srcList()}</div></section>
 </div><div class="aw-main" id="awResults">${resultsHTML()}</div></div>`;
 fillFrames()}
function srcList(){return A.sources.map((s,i)=>`<div class="aw-src"><a href="${esc(s.url)}" target="_blank" rel="noopener" title="${esc(s.url)}">${esc(s.title||s.url)}</a><button class="ghost sm" data-awsrcx="${i}" aria-label="Remove ${esc(s.title||s.url)}">✕</button></div>`).join("")}
function resultsHTML(){if(!A.results.length)return `<div class="box" style="padding:28px;text-align:center"><h3>Your versions show up here</h3><p class="mute">Describe the email, pick anything from the Library, and press Write it. You can then open a version in the template builder, save it as a template, or send it for approval.</p></div>`;
 return `<div class="aw-results">${A.results.map((r,i)=>r.wait?`<div class="aw-card"><b>Version ${i+1}</b><div class="aw-wait">Writing version ${i+1}…<br>This takes 10–40 seconds.</div></div>`:r.error?`<div class="aw-card"><b>Version ${i+1}</b><p class="aw-err">${esc(r.error)}</p></div>`:cardHTML(r,i)).join("")}</div>`}
function cardHTML(d,i){return `<div class="aw-card"><div class="aw-row" style="justify-content:space-between"><b>Version ${i+1}</b><span class="mute" style="font-size:13px">${d.sources&&d.sources.length?`${d.sources.length} source${d.sources.length>1?"s":""}`:""}</span></div>
 <label>Subject<select data-awsubj="${d.id}">${(d.subjects||[d.subject]).map(s=>`<option ${s===d.subject?"selected":""}>${esc(s)}</option>`).join("")}</select></label>
 ${d.preheader?`<small class="mute">Preview text: ${esc(d.preheader)}</small>`:""}
 <iframe sandbox="allow-same-origin allow-popups" data-awframe="${d.id}" title="Version ${i+1} preview"></iframe>
 <div class="aw-row"><input data-awfb="${d.id}" placeholder="Ask for a change: shorter, funnier, new photo…" aria-label="Change request for version ${i+1}" style="flex:1 1 200px"><button class="ghost sm" data-awredo="${d.id}">Rewrite</button></div>
 <div class="aw-row"><a class="ebtn" href="#email/ai/review/${d.id}" style="display:inline-flex;align-items:center;min-height:40px;padding:0 14px;border-radius:10px;background:var(--blue);color:#fff;text-decoration:none;font-weight:700">Review &amp; send →</a><button class="ghost sm" data-awedit="${d.id}">Open in builder</button><button class="ghost sm" data-awsave="${d.id}">Save as template</button></div></div>`}
function fillFrames(){for(const f of $$("[data-awframe]")){const d=A.results.find(r=>r.id===+f.dataset.awframe)||(A.draft&&A.draft.id===+f.dataset.awframe?A.draft:null);if(d)f.srcdoc=doc(d.html)}}
async function generate(){
 const prompt=($q("#awPrompt")||{}).value||"";A.prompt=prompt;
 if(!prompt.trim()){toast("Describe the email first");return}
 const args={prompt,instruction_ids:[...A.instr],library_ids:[...A.libSel],background_id:A.bg||null,template_id:A.tpl||null,sources:A.sources};
 A.busy=true;A.results=Array.from({length:A.n},()=>({wait:true}));drawCreate();
 await Promise.all(A.results.map((_,i)=>api("POST","/api/aiw/generate",args).then(d=>{A.results[i]=d}).catch(e=>{A.results[i]={error:e.message||"Couldn't write it"}}).finally(()=>{const el=$q("#awResults");if(el){el.innerHTML=resultsHTML();fillFrames()}})));
 A.busy=false;const b=$q("[data-awgen]");if(b){b.disabled=false;b.textContent="✨ Write it"}}
async function lookUp(){const q=($q("#awQ")||{}).value||"",urls=(($q("#awUrls")||{}).value||"").split(/\s+/).filter(Boolean);
 if(!q.trim()&&!urls.length){toast("Type a search or paste a link");return}
 const b=$q("[data-awlook]");b.disabled=true;b.textContent="Looking…";
 try{const r=await api("POST","/api/aiw/research",{query:q,urls});const have=new Set(A.sources.map(s=>s.url));for(const s of r.sources)if(!have.has(s.url))A.sources.push(s);
  A.sources=A.sources.slice(0,8);$q("#awSources").innerHTML=srcList();if(r.errors&&r.errors.length)toast(r.errors[0]);else toast(`Found ${r.sources.length} source${r.sources.length===1?"":"s"}`)}
 catch(e){toast(e.message||"Couldn't look that up")}b.disabled=false;b.textContent="🔎 Look up"}
const draftById=id=>A.results.find(r=>r.id===id)||(A.draft&&A.draft.id===id?A.draft:null);
async function redo(id,fb){const d=draftById(id);if(!d)return;if(!fb.trim()){toast("Type what to change");return}
 const i=A.results.indexOf(d);if(i>=0){A.results[i]={wait:true};$q("#awResults").innerHTML=resultsHTML()}else toast("Rewriting…");
 try{const nd=await api("POST",`/api/aiw/drafts/${id}/redo`,{feedback:fb});if(i>=0)A.results[i]=nd;else{A.draft=nd;return drawReview(id)}}catch(e){if(i>=0)A.results[i]=d;toast(e.message||"Couldn't rewrite it")}
 if(i>=0){$q("#awResults").innerHTML=resultsHTML();fillFrames()}}
async function saveTpl(d){const name=prompt("Template name",(d.topic||d.subject||"AI email").slice(0,80));if(name==null)return;
 try{await api("POST","/api/mail/templates",{name:name||"AI email",category:"AI writer",subject:d.subject,design:d.design,html:E.designHTML(d.design)});A.tpls=null;toast("Saved to Templates")}catch(e){toast(e.message||"Couldn't save")}}
function openBuilder(d){E.openInEditor({name:(d.topic||d.subject||"AI email").slice(0,80),category:"AI writer",subject:d.subject,design:d.design})}

/* ---------- review one draft ---------- */
async function drawReview(id){
 if(!A.draft||A.draft.id!==+id){body().innerHTML=`<p class="mute">Loading…</p>`;try{A.draft=await api("GET",`/api/aiw/drafts/${id}`)}catch(e){body().innerHTML=`<div class="box"><p>That draft wasn't found, or you can't see it.</p><a href="#email/ai/approvals" style="color:var(--teal)">Back to approvals</a></div>`;return}}
 const d=A.draft,aud=d.audience||{},open=["draft","proposed","rejected","failed"].includes(d.status),gc=groupCount(aud.group);
 const accts=(meta().accounts||[]),me=String(C.me||""),rv=new Set((d.reviewers&&d.reviewers.length?d.reviewers:[me]).map(String));
 body().innerHTML=`<div class="aw-row" style="margin-bottom:12px"><a href="#email/ai/approvals" style="color:var(--teal)">← Approvals</a><h2 style="font-size:22px;margin:0">${esc(d.subject||"AI draft")}</h2><span class="aw-st ${d.status}">${esc(STATUS[d.status]||d.status)}</span></div>
 <div class="aw-cols"><div class="aw-main"><div class="aw-pv"><iframe sandbox="allow-same-origin allow-popups" data-awframe="${d.id}" title="Email preview, filled in for a sample contact"></iframe></div></div>
 <div class="aw-side">
  <section class="box" style="display:grid;gap:8px"><div class="mute" style="font-size:14px">${d.plan?`Auto plan <b>${esc(d.plan.name)}</b>`:"Written by "+esc(d.owner)}${d.topic?` · topic <b>${esc(d.topic)}</b>`:""} · ${esc(when(d.created_at))}</div>
   ${d.error?`<p class="aw-err">${esc(d.error)}</p>`:""}${d.status==="rejected"&&d.feedback?`<p class="mute">Rejected by ${esc(d.decided_by)}: ${esc(d.feedback)}</p>`:""}
   ${d.status==="approved"?`<p>Approved by ${esc(d.decided_by)} ${esc(when(d.decided_at))}. <a href="#email/campaigns" style="color:var(--teal)">See it in Drips &amp; blasts</a>.</p>`:""}
   <label>Subject<select id="awRSubj" ${open?"":"disabled"}>${[...new Set([d.subject,...(d.subjects||[])])].filter(Boolean).map(s=>`<option ${s===d.subject?"selected":""}>${esc(s)}</option>`).join("")}</select></label>
   ${(d.sources||[]).length?`<div><b style="font-size:14px">Sources</b>${d.sources.map(s=>`<div class="aw-src"><a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.title||s.url)}</a></div>`).join("")}</div>`:""}</section>
  ${open?`<section class="box" style="display:grid;gap:10px"><h3>Who gets it</h3>
   <label>Lead Group<select id="awRGroup"><option value="">Choose a Lead Group…</option>${groups().map(g=>`<option value="${esc(g.id)}" ${aud.group===g.id?"selected":""}>${esc(g.name)}</option>`).join("")}</select></label>
   <small class="mute" id="awRCount">${gc?`${gc.leads} leads, ${gc.emails} with an email`:""}</small>
   <label class="cb"><input type="checkbox" id="awRAll" ${aud.all_contacts?"checked":""}> Every contact at each lead (not just the first)</label>
   <label>Send from<select id="awRAcct"><option value="">Each lead owner's own mailbox</option>${accts.map(a=>`<option value="${a.id}" ${d.account===a.id?"selected":""}>${esc(a.label||a.email)}</option>`).join("")}</select></label>
   ${canBlast()&&d.status!=="rejected"?`<button class="pri" data-awapprove>✓ Approve and send now</button>`:""}
   ${canBlast()?"":`<p class="mute" style="margin:0;font-size:14px">A manager or admin approves and sends it.</p>`}</section>
  <section class="box" style="display:grid;gap:8px"><h3>Reviewers</h3><p class="mute" style="margin:0">They get an email with a preview and a link back here.</p>
   <div class="aw-chips">${people().map(u=>`<label class="aw-chip"><input type="checkbox" data-awrev="${esc(u.id)}" ${rv.has(String(u.id))?"checked":""}> ${esc(u.name||"Teammate")}</label>`).join("")}</div>
   ${d.status!=="proposed"?`<button class="ghost" data-awpropose>Send for approval</button>`:`<button class="ghost" data-awpropose>Save reviewers and email them again</button>`}</section>
  <section class="box" style="display:grid;gap:8px"><h3>Change it</h3><textarea id="awRFb" rows="3" placeholder="What should change? e.g. Shorter, mention free setup, use a winter photo"></textarea>
   <div class="aw-row"><button class="ghost" data-awrredo>Rewrite with these changes</button>${d.status==="proposed"&&canBlast()?`<button class="danger" data-awreject>Reject</button>`:""}</div>
   <div class="aw-row"><button class="ghost sm" data-awedit="${d.id}">Open in builder</button><button class="ghost sm" data-awsave="${d.id}">Save as template</button><button class="ghost sm danger" data-awdel="${d.id}">Delete draft</button></div></section>`:""}
 </div></div>`;
 fillFrames()}
function reviewForm(){const g=($q("#awRGroup")||{}).value||"",gname=g?(groups().find(x=>x.id===g)||{}).name||"":"";
 return{subject:($q("#awRSubj")||{}).value,audience:{group:g,group_name:gname,all_contacts:!!($q("#awRAll")||{}).checked},account:($q("#awRAcct")||{}).value?+$q("#awRAcct").value:null,
  reviewers:$$("[data-awrev]").filter(x=>x.checked).map(x=>x.dataset.awrev)}}
async function approve(){const f=reviewForm(),d=A.draft;
 if(!f.audience.group){toast("Choose a Lead Group");return}
 const gc=groupCount(f.audience.group);if(!gc||!gc.emails){toast("No one in that Lead Group has an email");return}
 if(!confirm(`Send "${f.subject}" now to ${gc.emails} lead${gc.emails===1?"":"s"} in ${f.audience.group_name}?\n\nIt goes out as a blast right away. People on the do-not-email list are skipped.`))return;
 const b=$q("[data-awapprove]");b.disabled=true;b.textContent="Sending…";
 try{const r=await api("POST",`/api/aiw/drafts/${d.id}/approve`,{...f,lead_ids:gc.ids});A.draft=r;A.drafts=null;
  toast(`Approved: sending to ${r.added}${r.skipped?`, skipped ${r.skipped}`:""}${r.no_email?`, ${r.no_email} without an email`:""}`);count();drawReview(d.id)}
 catch(e){toast(e.message||"Couldn't send it");b.disabled=false;b.textContent="✓ Approve and send now"}}
async function propose(){const f=reviewForm();if(!f.reviewers.length){toast("Pick at least one reviewer");return}
 try{const d=A.draft,r=d.status==="proposed"?await api("PUT",`/api/aiw/drafts/${d.id}`,f).then(async x=>{await api("POST",`/api/aiw/drafts/${d.id}/propose`,{}).catch(()=>null);return x}):await api("POST",`/api/aiw/drafts/${d.id}/propose`,f);
  A.draft=await api("GET",`/api/aiw/drafts/${d.id}`);A.drafts=null;toast(r.emailed===0?"Waiting for approval. No email went out: connect a mailbox in Accounts & settings.":"Sent for approval");count();drawReview(d.id)}
 catch(e){toast(e.message||"Couldn't send it for approval")}}

/* ---------- approvals list ---------- */
function drawApprovals(){const L=A.drafts||[],wait=L.filter(d=>d.status==="proposed"),rest=L.filter(d=>d.status!=="proposed");
 const rows=list=>`<div class="scroll"><table class="aw-tab"><thead><tr><th>Subject</th><th>From</th><th>Status</th><th>Written</th></tr></thead><tbody>${list.map(d=>`<tr><td><a href="#email/ai/review/${d.id}" style="color:var(--ink);font-weight:700">${esc(d.subject||"(no subject)")}</a>${d.topic?`<br><small class="mute">${esc(d.topic)}</small>`:""}</td><td>${d.plan?esc(d.plan.name):esc(d.owner)}</td><td><span class="aw-st ${d.status}">${esc(STATUS[d.status]||d.status)}</span>${d.error?`<br><small class="aw-err">${esc(d.error.slice(0,120))}</small>`:""}</td><td style="white-space:nowrap">${esc(when(d.created_at))}</td></tr>`).join("")}</tbody></table></div>`;
 body().innerHTML=`<section class="box" style="margin-bottom:14px"><h3>Waiting for approval</h3>${wait.length?rows(wait):`<p class="mute">Nothing waiting. Drafts from auto plans, and ones sent for approval from Create, show up here.</p>`}</section>
 <section class="box"><h3>Recent drafts</h3>${rest.length?rows(rest.slice(0,100)):`<p class="mute">None yet.</p>`}</section>`}

/* ---------- library ---------- */
function drawLibrary(){const k=A.libKind,L=libOf(k),e=A.libEdit&&A.libEdit.kind===k?A.libEdit:null,st=A.st||{};
 body().innerHTML=`<div class="seg" role="group" aria-label="Library section">${KINDS.map(([x,n])=>`<button data-awkind="${x}" aria-pressed="${k===x}">${n} <span class="mute">${libOf(x).length}</span></button>`).join("")}</div>
 <div class="aw-cols"><div class="aw-side"><section class="box" style="display:grid;gap:10px">${libForm(k,e)}</section>
 ${k==="image"?`<section class="box" style="display:grid;gap:8px"><h3>Find photos on the web</h3><p class="mute" style="margin:0">Free to use with credit (${esc((st.services&&st.services.image||[]).find(x=>x[0]===st.image_service)?.[1]||"Openverse")}). The credit is added under the photo.</p><div class="aw-row"><input id="awImgQ" placeholder="e.g. small shop owner holiday" style="flex:1 1 180px"><button class="ghost" data-awimgsearch>Search</button></div><div class="aw-thumbs" id="awFound">${foundHTML()}</div></section>`:""}
 ${k==="content"?`<section class="box" style="display:grid;gap:8px"><h3>Import from a web page</h3><div class="aw-row"><input id="awImpUrl" placeholder="https://…" style="flex:1 1 180px"><button class="ghost" data-awimport>Import</button></div><p class="mute" style="margin:0;font-size:13px">Pulls the page's text into the form, with a link back. Edit it down to what matters.</p></section>`:""}
 </div><div class="aw-main">${L.length?`<div class="aw-libgrid">${L.map(itemHTML).join("")}</div>`:`<div class="box" style="padding:24px;text-align:center"><p class="mute">${{image:"No images yet. Upload your own, paste an address, or search the web.",content:"No content yet. Add offers, product facts, testimonials you have permission to use, or import a page.",background:"No color themes yet. Add your brand colors so every email matches.",instruction:"No instructions yet. Add how you want emails written: tone, length, what to always or never say."}[k]}</p></div>`}</div></div>`}
function libForm(k,e){const d=(e&&e.data)||{};const h=`<h3>${e?"Edit":"Add"} ${{image:"an image",content:"content",background:"a color theme",instruction:"instructions"}[k]}</h3><label>Name<input id="awLTitle" value="${esc(e?e.title:"")}" placeholder="${{image:"e.g. Team photo",content:"e.g. Holiday offer details",background:"e.g. Brand blue",instruction:"e.g. Our tone"}[k]}"></label>`;
 const foot=`<label class="cb"><input type="checkbox" id="awLShared" ${!e||e.shared?"checked":""}> Share with the team</label><div class="aw-row"><button class="pri" data-awlsave>${e?"Save":"Add"}</button>${e?`<button class="ghost" data-awlcancel>Cancel</button>`:""}</div>`;
 if(k==="image")return h+(e?"":`<label>Upload<input type="file" id="awLFile" accept="image/png,image/jpeg,image/gif,image/webp"></label><div class="mute" style="font-size:13px;text-align:center">or</div>`)+`<label>Image address<input id="awLUrl" value="${esc(e&&!e.uploaded?e.url:"")}" placeholder="https://…" ${e&&e.uploaded?"disabled":""}></label><label>What it shows (helps the AI pick it)<input id="awLText" value="${esc(e?e.text:"")}"></label><label>Tags<input id="awLTags" value="${esc(e?e.tags:"")}" placeholder="holiday, team, product"></label><label>Credit<input id="awLCredit" value="${esc(e?e.credit:"")}" placeholder="Photographer and license, if needed"></label>`+foot;
 if(k==="background")return h+`<div class="aw-grid2">${[["bg","Background","#eef1f7"],["card","Content box","#ffffff"],["color","Text","#1f2433"],["link","Links and buttons","#3b4fd8"]].map(([f,n,v])=>`<label>${n}<input type="color" data-awcol="${f}" value="${esc(d[f]||v)}" style="padding:2px;height:44px"></label>`).join("")}</div><label>Header image address (optional)<input id="awLBanner" value="${esc(d.banner||"")}" placeholder="https://… shown at the top of every email"></label>`+foot;
 return h+`<label>${k==="content"?"Content":"Instructions"}<textarea id="awLText" rows="${k==="content"?10:8}" placeholder="${k==="content"?"Facts, offers, details the AI can use. Only what's true.":"e.g. Write like a friendly local business owner. Under 150 words. Always offer the 10-minute call. Never promise savings amounts."}">${esc(e?e.text:"")}</textarea></label>${k==="content"?`<label>Source link<input id="awLSrc" value="${esc(e?e.source_url:"")}" placeholder="https://… (optional)"></label>`:""}<label>Tags<input id="awLTags" value="${esc(e?e.tags:"")}"></label>`+foot}
function itemHTML(i){const d=i.data||{};const top=i.kind==="image"?`<img src="${esc(i.url)}" alt="${esc(i.text||i.title)}" loading="lazy">`:i.kind==="background"?`<div class="aw-swatch" style="background:${esc(d.bg||"#eef1f7")}"><span style="background:${esc(d.card||"#fff")};color:${esc(d.color||"#1f2433")};padding:6px 12px;border-radius:6px">Text <b style="color:${esc(d.link||"#3b4fd8")}">Link</b></span></div>`:`<p>${esc((i.text||"").slice(0,260))}</p>`;
 return `<div class="aw-item">${top}<b>${esc(i.title)}</b>${i.credit?`<small class="mute">${esc(i.credit)}</small>`:""}${i.source_url?`<a href="${esc(i.source_url)}" target="_blank" rel="noopener" style="color:var(--teal);font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(i.source_url)}</a>`:""}<small class="mute">${i.shared?"Team":"Only me"} · ${esc(i.owner)}</small>${i.can_edit?`<div class="aw-row"><button class="ghost sm" data-awledit="${i.id}">Edit</button><button class="ghost sm danger" data-awldel="${i.id}">Delete</button></div>`:""}</div>`}
function foundHTML(){return A.found.map((f,i)=>`<button type="button" class="aw-thumb" data-awfound="${i}" title="Add to library: ${esc(f.title)} (${esc(f.credit)})"><img src="${esc(f.thumb)}" alt="" loading="lazy"><span>+ ${esc(f.title)}</span></button>`).join("")}
async function saveLib(){const k=A.libKind,e=A.libEdit,v=id=>($q("#"+id)||{}).value||"";
 const d={kind:k,title:v("awLTitle"),shared:!!($q("#awLShared")||{}).checked,tags:v("awLTags")};
 if(k==="image")Object.assign(d,{url:v("awLUrl"),text:v("awLText"),credit:v("awLCredit")});
 else if(k==="background"){d.data={banner:v("awLBanner")};for(const c of $$("[data-awcol]"))d.data[c.dataset.awcol]=c.value}
 else Object.assign(d,{text:v("awLText"),source_url:v("awLSrc")});
 const file=($q("#awLFile")||{}).files?.[0];
 try{if(e)await api("PUT",`/api/aiw/library/${e.id}`,d);
  else if(file){const fd=new FormData();fd.append("file",file);for(const [x,y] of Object.entries(d))if(typeof y!=="object")fd.append(x,y);const r=await fetch("/api/aiw/library",{method:"POST",body:fd,headers:{"X-CSRFToken":(document.cookie.match(/csrftoken=([^;]+)/)||[])[1]||""}});const j=await r.json();if(!r.ok)throw new Error(j.detail||"Couldn't upload")}
  else await api("POST","/api/aiw/library",d);
  A.libEdit=null;await load(["lib"],true);drawLibrary();toast(e?"Saved":"Added to the library")}catch(err){toast(err.message||"Couldn't save")}}

/* ---------- auto plans ---------- */
function drawPlans(){if(A.plan)return drawPlan();const L=A.plans||[];
 body().innerHTML=`${notReady()}<div class="aw-row" style="margin-bottom:12px"><h2 style="font-size:22px;margin:0">Auto plans</h2><span style="flex:1"></span>${canBlast()?`<button class="pri" data-awpnew>+ New plan</button>`:""}</div>
 <p class="mute" style="margin:0 0 12px">A plan writes a new email on its next topic every few days and emails the reviewers. Nothing is sent until someone approves it.</p>
 ${L.length?`<div class="box"><div class="scroll"><table class="aw-tab"><thead><tr><th>Plan</th><th>Schedule</th><th>Next</th><th>Goes to</th><th>Waiting</th></tr></thead><tbody>${L.map(p=>`<tr><td><a href="#email/ai/plans" data-awpopen="${p.id}" style="color:var(--ink);font-weight:700">${esc(p.name)}</a> ${p.status==="paused"?`<span class="aw-st">Paused</span>`:""}${p.last_error?`<br><small class="aw-err">${esc(p.last_error.slice(0,140))}</small>`:""}</td><td>Every ${p.every_days} day${p.every_days===1?"":"s"} at ${hourName(p.at_hour)}</td><td>${p.status==="active"?esc(when(p.next_run)):"—"}${p.next_topic?`<br><small class="mute">${esc(p.next_topic)}</small>`:""}</td><td>${esc((p.audience||{}).group_name||"—")}</td><td>${p.waiting?`<a href="#email/ai/approvals" style="color:var(--yel)">${p.waiting}</a>`:"0"}</td></tr>`).join("")}</tbody></table></div></div>`:`<div class="box" style="padding:24px;text-align:center"><p class="mute">No auto plans yet.${canBlast()?"":" Managers and admins can set them up."}</p></div>`}`}
const hourName=h=>new Date(2000,0,1,h).toLocaleTimeString([],{hour:"numeric"});
function drawPlan(){const p=A.plan,ro=p.id&&!p.can_edit,aud=p.audience||{},ins=new Set((p.instruction_ids||[]).map(Number)),lib=new Set((p.library_ids||[]).map(Number)),rv=new Set((p.reviewers&&p.reviewers.length?p.reviewers:[C.me]).map(String));
 const gc=groupCount(aud.group),dis=ro?"disabled":"";
 body().innerHTML=`<div class="aw-row" style="margin-bottom:12px"><button class="ghost sm" data-awpback>← Auto plans</button><h2 style="font-size:22px;margin:0">${p.id?esc(p.name):"New auto plan"}</h2>${p.id&&p.last_run?`<span class="mute" style="font-size:14px">Last written ${esc(when(p.last_run))} · ${p.drafts} draft${p.drafts===1?"":"s"}</span>`:""}</div>
 ${p.last_error?`<div class="box aw-err" style="margin-bottom:12px">Last try failed: ${esc(p.last_error)}</div>`:""}
 <div class="aw-cols"><div class="aw-main"><section class="box" style="display:grid;gap:10px">
  <label>Name<input id="awPName" value="${esc(p.name||"")}" placeholder="e.g. Weekly tips for store owners" ${dis}></label>
  <label>What every email should do<textarea id="awPBrief" rows="4" placeholder="e.g. A short, useful tip for online store owners, then a soft invitation to a 10-minute call about zero-fee processing." ${dis}>${esc(p.brief||"")}</textarea></label>
  <label>Topics, one per line (each email takes the next one, then it starts over)<textarea id="awPTopics" rows="7" placeholder="Holiday checkout tips&#10;Cutting chargebacks&#10;Card fees explained&#10;Customer story" ${dis}>${esc(p.topics||"")}</textarea></label>
  ${p.next_topic?`<small class="mute">Next topic: <b>${esc(p.next_topic)}</b></small>`:""}
  <label class="cb"><input type="checkbox" id="awPWeb" ${p.use_web?"checked":""} ${dis}> Look up fresh facts on the web for each topic${A.st&&A.st.web_service==="none"?" (turn on web search in Settings first)":""}</label></section>
 <section class="box"><h3>Instructions</h3>${planChecks("instruction",ins,"awpins",dis)}</section>
 <section class="box"><h3>Content and images to draw from</h3>${planChecks("content",lib,"awplib",dis)}<div style="height:8px"></div>${planChecks("image",lib,"awplib",dis)}</section></div>
 <div class="aw-side"><section class="box" style="display:grid;gap:10px"><h3>When</h3>
  <div class="aw-grid2"><label>Every (days)<input type="number" id="awPEvery" min="1" max="365" value="${p.every_days||7}" ${dis}></label><label>At<select id="awPHour" ${dis}>${Array.from({length:24},(_,h)=>`<option value="${h}" ${(p.at_hour??9)===h?"selected":""}>${hourName(h)}</option>`).join("")}</select></label></div>
  <label>Next one (optional)<input type="datetime-local" id="awPNext" value="${p.next_run?isoLocal(new Date(p.next_run)):""}" ${dis}></label>
  <label class="cb"><input type="checkbox" id="awPOn" ${p.status!=="paused"?"checked":""} ${dis}> Plan is on</label></section>
 <section class="box" style="display:grid;gap:10px"><h3>Who gets it once approved</h3>
  <label>Lead Group<select id="awPGroup" ${dis}><option value="">Choose a Lead Group…</option>${groups().map(g=>`<option value="${esc(g.id)}" ${aud.group===g.id?"selected":""}>${esc(g.name)}</option>`).join("")}</select></label>
  <small class="mute" id="awPCount">${gc?`${gc.leads} leads, ${gc.emails} with an email today`:""}</small>
  <label class="cb"><input type="checkbox" id="awPAll" ${aud.all_contacts?"checked":""} ${dis}> Every contact at each lead</label>
  <label>Send from<select id="awPAcct" ${dis}><option value="">Each lead owner's own mailbox</option>${(meta().accounts||[]).map(a=>`<option value="${a.id}" ${p.account===a.id?"selected":""}>${esc(a.label||a.email)}</option>`).join("")}</select></label>
  <label>Colors<select id="awPBg" ${dis}>${bgOpts(p.background_id||"")}</select></label>
  <label>Follow a template<select id="awPTpl" ${dis}>${tplOpts(p.template_id||"")}</select></label></section>
 <section class="box" style="display:grid;gap:8px"><h3>Reviewers</h3><p class="mute" style="margin:0">Each new draft is emailed to them with an Approve link.</p><div class="aw-chips">${people().map(u=>`<label class="aw-chip"><input type="checkbox" data-awprev="${esc(u.id)}" ${rv.has(String(u.id))?"checked":""} ${dis}> ${esc(u.name||"Teammate")}</label>`).join("")}</div></section>
 ${ro?"":`<div class="aw-row"><button class="pri" data-awpsave>Save plan</button>${p.id?`<button class="ghost" data-awprun>Write one now</button><button class="ghost danger" data-awpdel>Delete</button>`:""}</div>`}
 </div></div>`}
function planChecks(kind,sel,attr,dis){const L=libOf(kind);if(!L.length)return `<p class="mute" style="font-size:13px;margin:0">No ${kind==="instruction"?"instructions":kind==="image"?"images":"content"} in the Library yet.</p>`;
 return `<div class="aw-chips">${L.map(i=>`<label class="aw-chip"><input type="checkbox" data-${attr}="${i.id}" ${sel.has(i.id)?"checked":""} ${dis}> ${kind==="image"?"🖼 ":""}${esc(i.title)}</label>`).join("")}</div>`}
function planForm(){const v=id=>($q("#"+id)||{}).value||"",g=v("awPGroup");
 return{name:v("awPName"),brief:v("awPBrief"),topics:v("awPTopics"),use_web:!!$q("#awPWeb").checked,every_days:+v("awPEvery")||7,at_hour:+v("awPHour"),
  next_run:v("awPNext")?new Date(v("awPNext")).toISOString():null,status:$q("#awPOn").checked?"active":"paused",
  audience:{group:g,group_name:g?(groups().find(x=>x.id===g)||{}).name||"":"",all_contacts:!!$q("#awPAll").checked},account:v("awPAcct")?+v("awPAcct"):null,
  background_id:v("awPBg")?+v("awPBg"):null,template_id:v("awPTpl")?+v("awPTpl"):null,
  instruction_ids:$$("[data-awpins]").filter(x=>x.checked).map(x=>+x.dataset.awpins),library_ids:$$("[data-awplib]").filter(x=>x.checked).map(x=>+x.dataset.awplib),
  reviewers:$$("[data-awprev]").filter(x=>x.checked).map(x=>x.dataset.awprev)}}
async function savePlan(){const f=planForm();if(!f.topics.trim()&&!f.brief.trim()){toast("Add topics or say what the emails should do");return}
 if(f.every_days<1||f.every_days>365){toast("Every 1 to 365 days");return}
 if(f.status==="active"&&!f.audience.group){toast("Choose the Lead Group it goes to");return}
 try{A.plan=A.plan.id?await api("PUT",`/api/aiw/plans/${A.plan.id}`,f):await api("POST","/api/aiw/plans",f);A.plans=null;await load(["plans"]);toast(`Saved. Next email ${A.plan.next_run&&A.plan.status==="active"?"written "+when(A.plan.next_run):"when you turn the plan on"}`);drawPlan()}
 catch(e){toast(e.message||"Couldn't save")}}

/* ---------- settings ---------- */
function drawSettings(){const s=A.st||{},ro=!s.can_edit,dis=ro?"disabled":"",sv=s.services||{text:[],image:[],web:[]},k=s.keys||{};
 const keyRow=(svc,name,help)=>`<div style="display:grid;gap:4px"><label>${name} key${help?` <span class="mute" style="font-weight:400">· ${help}</span>`:""}<div class="aw-row"><input type="password" autocomplete="off" data-awkey="${svc}" placeholder="${k[svc]&&k[svc].has?"Saved "+esc(k[svc].hint||"")+" · type to replace":"Paste key"}" style="flex:1 1 200px" ${dis}>${k[svc]&&k[svc].has&&!ro?`<button class="ghost sm" data-awtest="${svc}">Test</button><button class="ghost sm" data-awkeyx="${svc}" aria-label="Remove ${name} key">Remove</button>`:""}</div></label><small data-awkres="${svc}" class="${k[svc]&&k[svc].error?"aw-err":"mute"}">${k[svc]&&k[svc].checked_at?(k[svc].error?esc(k[svc].error):"Works ✓ "+esc(when(k[svc].checked_at))):""}</small></div>`;
 body().innerHTML=`${ro?`<div class="box" style="margin-bottom:12px"><p class="mute" style="margin:0">Only Owners and Admins can change these.</p></div>`:""}<div class="aw-cols"><div class="aw-main">
 <section class="box" style="display:grid;gap:12px"><h3>Writing AI</h3><p class="mute" style="margin:0">Your own key, billed by that company. Separate from the AI calling key.</p>
  <div class="aw-grid2"><label>Service<select id="awSText" ${dis}>${sv.text.map(([v,n])=>`<option value="${v}" ${s.text_service===v?"selected":""}>${esc(n)}</option>`).join("")}</select></label>
  <label>Model<input id="awSModel" value="${esc(s.text_model||"")}" placeholder="${esc((s.default_models||{})[s.text_service]||"")}" ${dis}></label></div>
  ${keyRow("openai","OpenAI","platform.openai.com")}${keyRow("gemini","Google Gemini","aistudio.google.com")}${keyRow("openrouter","OpenRouter","one key for many models")}${keyRow("anthropic","Anthropic","empty: uses the AI calling key")}</section>
 <section class="box" style="display:grid;gap:12px"><h3>Photos and web search</h3>
  <div class="aw-grid2"><label>Photos<select id="awSImg" ${dis}>${sv.image.map(([v,n])=>`<option value="${v}" ${s.image_service===v?"selected":""}>${esc(n)}</option>`).join("")}</select></label>
  <label>Web search<select id="awSWeb" ${dis}>${sv.web.map(([v,n])=>`<option value="${v}" ${s.web_service===v?"selected":""}>${esc(n)}</option>`).join("")}</select></label></div>
  ${keyRow("pexels","Pexels","pexels.com/api, free")}${keyRow("unsplash","Unsplash","Access Key, free")}${keyRow("tavily","Tavily","tavily.com")}${keyRow("brave","Brave Search","api.search.brave.com")}</section></div>
 <div class="aw-side"><section class="box" style="display:grid;gap:10px"><h3>Brand voice</h3><p class="mute" style="margin:0">Goes with every request.</p>
  <label>Who we are and how we sound<textarea id="awSVoice" rows="8" placeholder="e.g. Zero Fee Commerce helps online stores stop paying card fees. Friendly, plain-spoken, a little funny. Short sentences. Sign off with first names." ${dis}>${esc(s.brand_voice||"")}</textarea></label>
  <label>Never say or use<textarea id="awSAvoid" rows="4" placeholder="e.g. guaranteed savings, competitor names, 'synergy'" ${dis}>${esc(s.avoid||"")}</textarea></label>
  ${ro?"":`<button class="pri" data-awssave>Save settings</button>`}</section></div></div>`}
async function saveSettings(){const keys={};for(const i of $$("[data-awkey]"))if(i.value.trim())keys[i.dataset.awkey]=i.value.trim();Object.assign(keys,A.keys);A.keys={};
 try{A.st=await api("PUT","/api/aiw/settings",{text_service:$q("#awSText").value,text_model:$q("#awSModel").value,image_service:$q("#awSImg").value,web_service:$q("#awSWeb").value,
  brand_voice:$q("#awSVoice").value,avoid:$q("#awSAvoid").value,keys});drawSettings();toast("Saved")}catch(e){toast(e.message||"Couldn't save")}}

/* ---------- events ---------- */
async function onClick(ev){const t=ev.target,g=s=>t.closest(s);let x;
 if(g("[data-awgen]"))return generate();
 if(g("[data-awlook]"))return lookUp();
 if(x=g("[data-awsrcx]")){A.sources.splice(+x.dataset.awsrcx,1);$q("#awSources").innerHTML=srcList();return}
 if(x=g("[data-awlib]")){if(x.tagName==="BUTTON"){const id=+x.dataset.awlib;A.libSel.has(id)?A.libSel.delete(id):A.libSel.add(id);x.setAttribute("aria-pressed",A.libSel.has(id))}return}
 if(x=g("[data-awredo]")){const id=+x.dataset.awredo;return redo(id,($q(`[data-awfb="${id}"]`)||{}).value||"")}
 if(x=g("[data-awedit]")){const d=draftById(+x.dataset.awedit);if(d)openBuilder(d);return}
 if(x=g("[data-awsave]")){const d=draftById(+x.dataset.awsave);if(d)saveTpl(d);return}
 if(g("[data-awapprove]"))return approve();
 if(g("[data-awpropose]"))return propose();
 if(g("[data-awrredo]"))return redo(A.draft.id,$q("#awRFb").value);
 if(g("[data-awreject]")){const fb=$q("#awRFb").value;try{A.draft=await api("POST",`/api/aiw/drafts/${A.draft.id}/reject`,{feedback:fb});A.drafts=null;count();drawReview(A.draft.id)}catch(e){toast(e.message||"Couldn't reject")}return}
 if(x=g("[data-awdel]")){if(!confirm("Delete this draft?"))return;try{await api("DELETE",`/api/aiw/drafts/${x.dataset.awdel}`);A.results=A.results.filter(r=>r.id!==+x.dataset.awdel);A.draft=null;A.drafts=null;count();location.hash="#email/ai/approvals"}catch(e){toast(e.message||"Couldn't delete")}return}
 if(x=g("[data-awkind]")){A.libKind=x.dataset.awkind;A.libEdit=null;A.found=[];return drawLibrary()}
 if(g("[data-awlsave]"))return saveLib();
 if(g("[data-awlcancel]")){A.libEdit=null;return drawLibrary()}
 if(x=g("[data-awledit]")){A.libEdit=(A.lib||[]).find(i=>i.id===+x.dataset.awledit)||null;drawLibrary();window.scrollTo({top:0});return}
 if(x=g("[data-awldel]")){const i=(A.lib||[]).find(i=>i.id===+x.dataset.awldel);if(!i||!confirm(`Delete "${i.title}" from the library?`))return;try{await api("DELETE",`/api/aiw/library/${i.id}`);A.libSel.delete(i.id);A.instr.delete(i.id);await load(["lib"],true);drawLibrary()}catch(e){toast(e.message||"Couldn't delete")}return}
 if(g("[data-awimgsearch]")){const q=$q("#awImgQ").value;if(!q.trim())return;const el=$q("#awFound");el.innerHTML=`<p class="mute">Searching…</p>`;try{A.found=(await api("GET","/api/aiw/images?q="+encodeURIComponent(q))).results;el.innerHTML=foundHTML()||`<p class="mute">No photos found.</p>`}catch(e){el.innerHTML=`<p class="aw-err">${esc(e.message||"Search failed")}</p>`}return}
 if(x=g("[data-awfound]")){const f=A.found[+x.dataset.awfound];if(!f)return;try{await api("POST","/api/aiw/library",{kind:"image",title:f.title.slice(0,200),url:f.url,credit:f.credit,source_url:f.source_url,text:f.title});await load(["lib"],true);toast("Added to the library");const keep=A.found;drawLibrary();A.found=keep;$q("#awFound").innerHTML=foundHTML()}catch(e){toast(e.message||"Couldn't add")}return}
 if(g("[data-awimport]")){const u=$q("#awImpUrl").value.trim();if(!u)return;const b=g("[data-awimport]");b.disabled=true;try{const r=await api("POST","/api/aiw/research",{urls:[u]});const s=r.sources[0];if(!s){toast((r.errors||[])[0]||"Couldn't read that page");return}$q("#awLTitle").value=s.title.slice(0,200);$q("#awLText").value=s.text;$q("#awLSrc").value=s.url;toast("Imported. Trim it to what matters, then Add.")}catch(e){toast(e.message||"Couldn't read that page")}finally{b.disabled=false}return}
 if(g("[data-awpnew]")){A.plan={every_days:7,at_hour:9,status:"active",reviewers:[String(C.me||"")],can_edit:true};return drawPlan()}
 if(x=g("[data-awpopen]")){ev.preventDefault();A.plan=(A.plans||[]).find(p=>p.id===+x.dataset.awpopen)||null;return drawPlan()}
 if(g("[data-awpback]")){A.plan=null;return drawPlans()}
 if(g("[data-awpsave]"))return savePlan();
 if(g("[data-awprun]")){const b=g("[data-awprun]");b.disabled=true;b.textContent="Writing…";try{const r=await api("POST",`/api/aiw/plans/${A.plan.id}/run`,{});A.plan=r.plan;A.plans=null;count();toast("Written and sent for approval");location.hash=`#email/ai/review/${r.draft.id}`}catch(e){toast(e.message||"Couldn't write it");b.disabled=false;b.textContent="Write one now"}return}
 if(g("[data-awpdel]")){if(!confirm(`Delete the plan "${A.plan.name}"? Drafts it already wrote stay.`))return;try{await api("DELETE",`/api/aiw/plans/${A.plan.id}`);A.plan=null;A.plans=null;await load(["plans"]);drawPlans()}catch(e){toast(e.message||"Couldn't delete")}return}
 if(g("[data-awssave]"))return saveSettings();
 if(x=g("[data-awkeyx]")){A.keys[x.dataset.awkeyx]="";return saveSettings()}
 if(x=g("[data-awtest]")){const svc=x.dataset.awtest,el=$q(`[data-awkres="${svc}"]`);el.className="mute";el.textContent="Testing…";try{const r=await api("POST",`/api/aiw/settings/test/${svc}`,{});el.className=r.ok?"mute":"aw-err";el.textContent=r.ok?"Works ✓":r.error;A.st=null}catch(e){el.className="aw-err";el.textContent=e.message||"Test failed"}return}}
function onChange(ev){const t=ev.target;
 if(t.dataset.awinstr){const id=+t.dataset.awinstr;t.checked?A.instr.add(id):A.instr.delete(id);return}
 if(t.dataset.awlib){const id=+t.dataset.awlib;t.checked?A.libSel.add(id):A.libSel.delete(id);return}
 if(t.id==="awBg"){A.bg=t.value;return}if(t.id==="awTpl"){A.tpl=t.value;return}if(t.id==="awN"){A.n=+t.value;return}
 if(t.dataset.awsubj){const d=draftById(+t.dataset.awsubj);if(d){d.subject=t.value;api("PUT",`/api/aiw/drafts/${d.id}`,{subject:t.value}).catch(()=>{})}return}
 if(t.id==="awRGroup"||t.id==="awPGroup"){const gc=groupCount(t.value),el=$q(t.id==="awRGroup"?"#awRCount":"#awPCount");if(el)el.textContent=gc?`${gc.leads} leads, ${gc.emails} with an email`:"";return}
 if(t.id==="awSText"){const m=$q("#awSModel");if(m)m.placeholder=((A.st||{}).default_models||{})[t.value]||""}}
function onInput(ev){if(ev.target.id==="awPrompt")A.prompt=ev.target.value}

window.addEventListener("hashchange",()=>{if(location.hash.startsWith("#email/ai")&&$q("#aiw")){const B=$q("#em-body");if(B)draw(B)}});
window.AIWriter={draw};
})();
