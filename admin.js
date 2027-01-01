/* CRM Ninja Admin: overview, users & access, phone setup (Twilio, voip.ms), AI calling keys, audit log with restore,
   a data browser for every table, and raw settings. Loaded by index.html in the full (server) version. */
(()=>{
const C=window.CRM,esc=C.esc,toast=C.toast,api=C.api;
const $q=(s,r=document)=>r.querySelector(s),$$=(s,r=document)=>[...r.querySelectorAll(s)];
const S={tab:"overview",ov:null,ph:null,tables:null,table:null,tkey:"",tq:"",toff:0,tf:{},audit:null,af:{},dnc:null,search:null,buyP:null,cfg:null,ai:null,voices:null,busy:{}};
const TABS=[["overview","Overview",null],["users","Users & access","users"],["phone","Phone setup","phone"],["ai","AI calling","!admin"],["audit","Audit log","audit"],["data","Data","*"],["close","Import from Close","!admin"],["outscraper","Find leads (Outscraper)","!admin"],["settings","Settings","settings"]];
const areas=()=>(C.meInfo&&C.meInfo.areas)||[];
const has=a=>a==="!admin"?!!C.isAdmin:a==="*"?areas().some(x=>["records","email","phone","calls","dialer","users","audit","settings"].includes(x)):!a||areas().includes(a);
const sub=()=>{const h=location.hash.slice(1).split("/");return TABS.some(t=>t[0]===h[1])?h[1]:"overview"};
const dt=d=>d?new Date(d).toLocaleString([],{month:"short",day:"numeric",year:"numeric",hour:"numeric",minute:"2-digit"}):"";
const ago=d=>{if(!d)return"never";const s=(Date.now()-new Date(d))/1000;return s<90?"just now":s<5400?Math.round(s/60)+" min ago":s<129600?Math.round(s/3600)+" h ago":Math.round(s/86400)+" days ago"};
const bytes=n=>n>1e9?(n/1e9).toFixed(1)+" GB":n>1e6?(n/1e6).toFixed(1)+" MB":Math.round(n/1e3)+" KB";
const AREA_INFO={users:"Users & teams",audit:"Audit log",records:"Raw records",settings:"CRM settings",email:"Email admin",phone:"Phone setup",calls:"All calls & texts",dialer:"Dialer & monitor"};

document.head.insertAdjacentHTML("beforeend",`<style id="adm-css">
body.v-admin .stats{display:none}
.adm-tabs{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:14px;align-items:center}
.adm-tabs a{color:var(--mute);text-decoration:none;font-weight:700;padding:8px 14px;border-radius:10px;min-height:40px;display:flex;align-items:center}
.adm-tabs a[aria-current=page]{background:var(--panel2);color:var(--ink)}
.adm-tabs h2{font-size:24px;margin-right:12px}
.adm-cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin-bottom:14px}
.adm-cards .box b{display:block;font:800 30px/1.1 "Red Hat Display",system-ui,sans-serif}.adm-cards .box small{color:var(--mute)}
.adm-cards .box.warn b{color:var(--yel)}
.adm-h{display:flex;gap:10px;align-items:flex-start;padding:10px 12px;border-radius:10px;background:var(--panel2);margin-bottom:8px}
.adm-h i{font-style:normal;font-size:18px;line-height:1.3}.adm-h.bad{background:#e8452c22}.adm-h.warn{background:#f7e46322}.adm-h.ok{background:#7ee08a1c}
.adm-h a{margin-left:auto;white-space:nowrap}
.adm-data{display:grid;grid-template-columns:230px minmax(0,1fr);gap:16px}@media(max-width:900px){.adm-data{grid-template-columns:minmax(0,1fr)}}
.adm-tl{background:var(--panel);border-radius:14px;padding:10px;align-self:start}
.adm-tl h4{margin:10px 6px 4px;font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--mute)}
.adm-tl button{display:flex;justify-content:space-between;width:100%;background:transparent;min-height:36px;padding:0 10px;font-weight:600;color:var(--mute);font-size:15px}
.adm-tl button[aria-current=true]{background:var(--blue);color:#fff}.adm-tl small{font-weight:500;opacity:.8}
.adm-bar{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:10px}.adm-bar input,.adm-bar select{width:auto;min-height:38px;font-size:14px;padding:4px 10px}
.adm-bar .sp{flex:1}
table.adm tr.r{cursor:pointer}table.adm tr.r:hover td{background:var(--panel2)}
table.adm td{font-size:14px;max-width:320px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.adm-pg{display:flex;gap:8px;align-items:center;justify-content:flex-end;margin-top:10px;color:var(--mute);font-size:14px}
#adm-ov .modal{width:min(820px,96vw)}
.adm-form{display:grid;gap:10px}.adm-form label{display:grid;gap:4px;color:var(--mute);font-size:14px}
.adm-form label.cb{display:flex;align-items:center;gap:8px;color:var(--ink)}.adm-form .help{font-size:12px;color:var(--mute)}
.adm-form textarea{min-height:90px;font-family:ui-monospace,Menlo,Consolas,monospace;font-size:13px}
.adm-diff td{white-space:pre-wrap;word-break:break-word;font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px;vertical-align:top}
.adm-diff td.b{background:#e8452c18}.adm-diff td.a{background:#7ee08a18}
.adm-json{width:100%;min-height:52vh;font-family:ui-monospace,Menlo,Consolas,monospace;font-size:13px}
.pcard{border:1px solid var(--line);border-radius:12px;padding:12px;margin-bottom:10px;background:var(--bg)}
.pcard h4{margin:0;font-size:18px;display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.pcard .err{color:#ff8c78;font-size:14px;margin:6px 0}
.okc{color:#7ee08a}.warnc{color:var(--yel)}
.ntab td input,.ntab td select{min-height:34px;font-size:14px;padding:2px 8px}.ntab td input[type=checkbox]{width:18px;height:18px;min-height:18px}
.kind-pick{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px;margin-bottom:12px}
.kind-pick button{display:block;text-align:left;padding:12px 14px;min-height:96px;border:2px solid var(--line);background:var(--bg)}
.kind-pick button[aria-pressed=true]{border-color:var(--teal)}.kind-pick b{display:block;font-size:17px}.kind-pick small{color:var(--mute);font-weight:500}
.permc{display:flex;flex-wrap:wrap;gap:4px 10px}.permc label{display:flex;gap:5px;align-items:center;font-size:13px;color:var(--ink)}.permc input{width:16px;height:16px;min-height:16px}
</style>`);
document.body.insertAdjacentHTML("beforeend",`<div class="ov" id="adm-ov" aria-hidden="true"><div class="shade" data-admclose></div><div class="modal" role="dialog" aria-modal="true" aria-labelledby="admTitle"><div class="dhead"><h2 id="admTitle"></h2><button class="ghost" data-admclose>Close</button></div><div id="admBody"></div></div></div>`);
const ov=$q("#adm-ov");
function openM(title,html){$q("#admTitle").textContent=title;$q("#admBody").innerHTML=html;ov.classList.add("open");ov.setAttribute("aria-hidden","false");setTimeout(()=>{const f=$q("#admBody input:not([type=hidden]),#admBody textarea,#admBody select");if(f)f.focus()},30)}
function closeM(){ov.classList.remove("open");ov.setAttribute("aria-hidden","true")}
ov.addEventListener("click",e=>{if(e.target.closest("[data-admclose]"))closeM()});
document.addEventListener("keydown",e=>{if(e.key==="Escape"&&ov.classList.contains("open"))closeM()});

let root=null;
function mount(M){
 document.body.classList.add("v-admin");
 S.tab=sub();
 const tabs=TABS.filter(t=>has(t[2]));
 if(!tabs.some(t=>t[0]===S.tab))S.tab="overview";
 if(!areas().length){M.innerHTML=`<div class="welcome"><h2>Admin</h2><p>You don't have access to any part of Admin. An Owner or Admin can give you access on the Users page.</p></div>`;return}
 M.innerHTML=`<div id="adm-root"><div class="adm-tabs"><h2>Admin</h2>${tabs.map(([k,n])=>`<a href="#admin/${k}" ${S.tab===k?'aria-current="page"':""}>${n}</a>`).join("")}<span style="flex:1"></span><a href="#dialer" class="ebtn">Dialer</a><a href="#phone" class="ebtn">Phone</a></div><div id="adm-p"></div></div>`;
 root=$q("#adm-root");bind(root);
 const P=$q("#adm-p");
 if(S.tab==="users")return C.renderUsers(P);
 ({overview:rOverview,phone:rPhone,ai:rAI,audit:rAudit,data:rData,settings:rSettings,close:rClose,outscraper:rOutscraper}[S.tab]||rOverview)(P);
}
function rerender(){if(C.view==="admin")C.render()}

/* ---------- overview ---------- */
function rOverview(P){
 if(!S.ov){P.innerHTML=`<p class="mute">Loading…</p>`;load("ov",async()=>{S.ov=await api("GET","/api/admin/overview")});return}
 if(S.ov.error){P.innerHTML=`<p class="mute">${esc(S.ov.error)}</p>`;return}
 const o=S.ov;
 const icon={ok:"✅",warn:"⚠️",bad:"⛔",info:"ℹ️"};
 P.innerHTML=`<div class="adm-cards">${o.cards.map(c=>`<div class="box ${c.warn&&c.v?"warn":""}"><b>${(+c.v).toLocaleString()}</b><small>${esc(c.n)}</small></div>`).join("")}${o.dbSize?`<div class="box"><b>${bytes(o.dbSize)}</b><small>Database size</small></div>`:""}</div>
 <div class="set"><section class="box"><h3>System health</h3>${o.health.length?o.health.map(h=>`<div class="adm-h ${h.level}"><i>${icon[h.level]||"•"}</i><span>${esc(h.text)}</span>${h.go?`<a class="ebtn" href="#${esc(h.go)}">Open</a>`:""}</div>`).join(""):`<p class="mute">All good.</p>`}<button class="ghost sm" data-ovr>Refresh</button></section>
 <section class="box"><h3>Your access</h3><p class="mute">${C.isAdmin?"As an "+(C.meInfo.role==="owner"?"Owner":"Admin")+" you can open every part of Admin.":"You can open these parts of Admin. An Owner or Admin can change this on the Users page."}</p><div class="permc">${areas().map(a=>`<span class="pill">${esc(AREA_INFO[a]||a)}</span>`).join("")}</div>
 ${C.meInfo.role==="owner"?`<p class="mute" style="margin-top:14px;font-size:14px">The old database screen is still there for rare jobs: <a href="/admin/" target="_blank" rel="noopener" style="color:var(--teal)">advanced database admin</a>.</p>`:""}</section></div>`;
}

/* ---------- phone setup ---------- */
const KIND_INFO={twilio:["Twilio","Calls in the browser, the predictive dialer, texts, recordings, voicemail. Buy numbers here."],voipms:["voip.ms","Texts in and out, call history, and calling from your own SIP or desk phone. (voip.ms can't run the dialer.)"],practice:["Practice mode","Pretend calls and texts to train agents and try dialer settings. Nothing is really dialed."]};
function rPhone(P){
 if(!S.ph){P.innerHTML=`<p class="mute">Loading…</p>`;load("ph",async()=>{S.ph=await api("GET","/api/phone/admin")});return}
 if(S.ph.error){P.innerHTML=`<p class="mute">${esc(S.ph.error)}</p>`;return}
 const d=S.ph,st=d.settings,userOpts=(sel,blank)=>(blank?`<option value="">${blank}</option>`:"")+d.users.map(u=>`<option value="${esc(u.id)}" ${String(sel)===u.id?"selected":""}>${esc(u.name)}</option>`).join("");
 P.innerHTML=`<section class="box"><div class="btns" style="justify-content:space-between;align-items:center"><h3 style="margin:0">Phone providers</h3><button class="pri" data-padd>+ Add a provider</button></div>
 <p class="mute">Connect Twilio for browser calling and the predictive dialer. voip.ms works for texts and call history. Webhooks are set up for you.</p>
 ${d.providers.map(p=>`<div class="pcard"><h4>${esc(p.name)} <span class="pill">${esc(p.kindLabel)}</span>${p.isDefault?`<span class="pill" style="border-color:var(--teal);color:var(--teal)">Default</span>`:""}${p.enabled?"":`<span class="pill">Turned off</span>`}</h4>
  <p class="mute" style="font-size:14px;margin:6px 0">${p.kind==="twilio"?`Account ${esc(p.account)} · Browser calling: ${p.browserReady?`<span class="okc">ready</span>`:`<span class="warnc">not set up</span>`} · Calls per second: ${p.cps}`:p.kind==="voipms"?`API user ${esc(p.account)}`:"No real calls."} · ${p.numbers} number${p.numbers===1?"":"s"}${p.lastCheck?" · checked "+ago(p.lastCheck):""}</p>
  ${p.lastError?`<p class="err">⚠ ${esc(p.lastError)}</p>`:""}
  ${p.kind==="voipms"?`<details style="font-size:14px;margin:6px 0"><summary>Incoming texts link (paste into voip.ms)</summary><p class="mute">In voip.ms go to DID Numbers > Manage DIDs > Edit, tick <b>SMS URL Callback</b> and paste this link. (We also check voip.ms every 2 minutes as a backup.)</p><input readonly value="${esc(p.smsHook)}" onclick="this.select()"></details>`:""}
  <div class="btns"><button class="ghost sm" data-pact="test" data-pid="${p.id}">Test connection</button>${p.kind==="twilio"?`<button class="ghost sm" data-pact="setup" data-pid="${p.id}">${p.browserReady?"Redo":"Set up"} browser calling</button>`:""}<button class="ghost sm" data-pact="sync" data-pid="${p.id}">Get my numbers</button>${p.kind!=="voipms"?`<button class="ghost sm" data-pbuy="${p.id}">Buy a number</button>`:""}<button class="ghost sm" data-pedit="${p.id}">Edit</button>${p.isDefault?"":`<button class="ghost sm" data-pdef="${p.id}">Make default</button>`}<button class="danger sm" data-pdel="${p.id}">Remove</button></div></div>`).join("")||`<p class="empty">No providers yet. Add Twilio to start calling, or Practice mode to try the dialer for free.</p>`}</section>
 <section class="box" style="margin-top:16px"><h3>Phone numbers</h3><p class="mute">Owner: that person's caller ID. Ring: who rings for incoming calls (empty: everyone signed in). Dialer: may be used as dialer caller ID.</p>
 ${d.numbers.length?`<div class="scroll"><table class="stack ntab"><thead><tr><th>Number</th><th>Label</th><th>Owner</th><th>Calls</th><th>Texts</th><th>Dialer</th><th>Incoming</th><th>Ring</th><th>If no answer</th><th></th></tr></thead><tbody>
 ${d.numbers.map(n=>`<tr data-num="${n.id}"><td data-l="Number"><b>${esc(n.pretty)}</b><br><small class="mute">${esc(n.region||"")} · ${esc(n.providerName)}</small></td>
 <td data-l="Label"><input data-nf="label" value="${esc(n.label)}" style="width:130px"></td>
 <td data-l="Owner"><select data-nf="owner">${userOpts(n.owner,"Shared")}</select></td>
 <td data-l="Calls"><input type="checkbox" data-nf="voice" ${n.voice?"checked":""} aria-label="Calls"></td><td data-l="Texts"><input type="checkbox" data-nf="sms" ${n.sms?"checked":""} aria-label="Texts"></td><td data-l="Dialer"><input type="checkbox" data-nf="dialer" ${n.dialer?"checked":""} aria-label="Dialer caller ID"></td>
 <td data-l="Incoming">${n.routed?`<span class="okc">To CRM</span>`:`<button class="ghost sm" data-nroute="${n.id}">Send to CRM</button>`}</td>
 <td data-l="Ring"><details><summary>${n.ringUsers.length?n.ringUsers.length+" people":"Everyone"}</summary><div class="permc" style="padding:6px 0;min-width:180px">${d.users.map(u=>`<label><input type="checkbox" data-nring value="${esc(u.id)}" ${n.ringUsers.includes(u.id)?"checked":""}>${esc(u.name)}</label>`).join("")}</div></details></td>
 <td data-l="If no answer"><select data-nf="voicemail"><option value="1" ${n.voicemail?"selected":""}>Voicemail</option><option value="0" ${!n.voicemail?"selected":""}>Hang up</option></select><input data-nf="forwardTo" value="${esc(n.forwardTo)}" placeholder="or forward to…" style="width:130px;margin-top:4px"></td>
 <td><button class="pri sm" data-nsave="${n.id}">Save</button> <button class="ghost sm" data-ndel="${n.id}" title="Remove from CRM (doesn't release it at the provider)">✕</button></td></tr>`).join("")}</tbody></table></div>`:`<p class="empty">No numbers yet. Click "Get my numbers" on a provider.</p>`}</section>
 <div class="set" style="margin-top:16px"><section class="box"><h3>Calling settings</h3><form class="adm-form" id="phSet">
  <label class="cb"><input type="checkbox" name="record_calls" ${st.record_calls?"checked":""}> Record calls</label>
  <label>Recording notice (played to incoming callers)<input name="recording_notice" value="${esc(st.recording_notice)}"></label>
  <label>Voicemail greeting<textarea name="voicemail_greeting" style="min-height:60px;font-family:inherit">${esc(st.voicemail_greeting)}</textarea></label>
  <label>Ring for how many seconds before voicemail<input type="number" name="ring_secs" min="5" max="90" value="${st.ring_secs}"></label>
  <label>Default country (for numbers typed without +)<input name="default_country" value="${esc(st.default_country)}" maxlength="2" style="width:80px"></label>
  <label class="cb"><input type="checkbox" name="calling_hours" ${st.calling_hours?"checked":""}> Suggested calling hours in the lead's time zone (dialer default)</label>
  <div class="btns"><label>From<input type="time" name="hours_start" value="${esc(st.hours_start)}"></label><label>To<input type="time" name="hours_end" value="${esc(st.hours_end)}"></label></div>
  <p class="help mute" style="margin:0">US rules allow calls from 8 AM to 9 PM in the person's own time zone. These are suggestions you can change.</p>
  <label class="cb"><input type="checkbox" name="dnc_check" ${st.dnc_check?"checked":""}> Never call or text numbers on the Do Not Call list</label>
  <label>Opt-out line on the first bulk text<input name="sms_opt_out_text" value="${esc(st.sms_opt_out_text)}"></label>
  <label>Bulk texts per minute<input type="number" name="sms_per_minute" min="1" max="600" value="${st.sms_per_minute}"></label>
  <label class="cb"><input type="checkbox" name="line_lookup" ${st.line_lookup!==false?"checked":""}> Look up whether numbers are landlines or cell phones (Twilio Lookup, about $0.008 a number, once each)</label><p class="help mute" style="margin:0">Lets AI and voice broadcast campaigns call landlines without consent while cell phones still need it.</p>
  <div><button class="pri">Save calling settings</button> <span class="mute" style="font-size:13px">Phone worker: ${st.workerSeen?(Date.now()-new Date(st.workerSeen)<120000?`<span class="okc">running</span>`:`<span class="warnc">last seen ${ago(st.workerSeen)}</span>`):`<span class="warnc">not started</span>`}</span></div></form></section>
 <section class="box"><h3>Do Not Call list <small class="mute" style="font-size:15px">${d.dncCount.toLocaleString()} numbers</small></h3>
  <form class="btns" id="dncAdd"><input name="number" placeholder="Phone number" style="flex:1 1 160px;width:auto" required><input name="reason" placeholder="Reason (optional)" style="flex:1 1 160px;width:auto"><button class="ghost">Add</button></form>
  <details style="margin-top:10px"><summary>Import a list (CSV or one number per line)</summary><form id="dncImp" class="adm-form" style="margin-top:8px"><textarea name="csv" placeholder="+15551234567&#10;(555) 222-3333"></textarea><input type="file" accept=".csv,.txt" data-dncfile><button class="ghost">Import</button></form></details>
  <div class="adm-bar" style="margin-top:12px"><input type="search" id="dncQ" placeholder="Search numbers" value="${esc(S.dncQ||"")}"><button class="ghost sm" data-dncload>Show list</button></div>
  <div id="dncList">${S.dnc?dncTable():""}</div></section></div>`;
}
function dncTable(){const r=S.dnc.rows;return r.length?`<div class="scroll" style="max-height:340px;overflow:auto"><table class="adm"><thead><tr><th>Number</th><th>Reason</th><th>From</th><th>Added</th><th></th></tr></thead><tbody>${r.map(x=>`<tr><td>${esc(x.pretty)}</td><td>${esc(x.reason)}</td><td>${esc(x.source)}${x.by?" · "+esc(x.by):""}</td><td>${dt(x.at)}</td><td><button class="ghost sm" data-dncdel="${x.id}" aria-label="Remove">✕</button></td></tr>`).join("")}</tbody></table></div>${S.dnc.total>r.length?`<p class="mute" style="font-size:13px">Showing ${r.length} of ${S.dnc.total}. Search to narrow.</p>`:""}`:`<p class="empty">No numbers found.</p>`}
function providerForm(p){
 const kind=p?p.kind:(S.newKind||"twilio");
 const pick=p?"":`<div class="kind-pick">${Object.entries(KIND_INFO).map(([k,[n,t]])=>`<button type="button" data-kind="${k}" aria-pressed="${kind===k}"><b>${n}</b><small>${t}</small></button>`).join("")}</div>`;
 const f=kind==="twilio"?`<label>Account SID<input name="account" value="${esc(p?p.account:"")}" placeholder="AC…" required autocomplete="off"></label><label>Auth Token<input name="secret" type="password" placeholder="${p&&p.hasSecret?"Saved. Type to replace.":""}" ${p?"":"required"} autocomplete="new-password"></label><p class="help">Both are on the front page of your Twilio Console. We create the API key and the browser-calling app for you, and send your numbers' calls and texts to the CRM.</p>`
 :kind==="voipms"?`<label>API username (your voip.ms login email)<input name="account" value="${esc(p?p.account:"")}" required autocomplete="off"></label><label>API password<input name="secret" type="password" placeholder="${p&&p.hasSecret?"Saved. Type to replace.":""}" ${p?"":"required"} autocomplete="new-password"></label><p class="help">In voip.ms: Main Menu > SOAP and REST/JSON API. Set an API password, turn the API on, and add this server's IP address (ask your admin, or use the Lightsail static IP).</p>`
 :`<p class="mute">Practice mode adds three pretend numbers. Calls ring, get answered by pretend people or machines, and you can run the dialer end to end.</p>`;
 return `<form class="adm-form" id="provForm" data-pid="${p?p.id:""}" data-pkind="${kind}">${pick}<label>Name<input name="name" value="${esc(p?p.name:(KIND_INFO[kind]||[""])[0])}"></label>${f}
 ${p?`<label>Calls started per second (dialer)<input type="number" name="cps" step="0.5" min="0.2" max="50" value="${p.cps}"></label><label class="cb"><input type="checkbox" name="enabled" ${p.enabled?"checked":""}> Turned on</label>`:`<label class="cb"><input type="checkbox" name="route" checked> Send incoming calls and texts on my numbers to the CRM</label>`}
 <div class="btns"><button class="pri">${p?"Save":"Connect"}</button><button type="button" class="ghost" data-admclose>Cancel</button></div><p class="mute" id="provMsg"></p></form>`;
}

/* ---------- AI calling ---------- */
const AI_INFO={mistral:["Mistral","Get a key at console.mistral.ai under API Keys."],elevenlabs:["ElevenLabs","Get a key at elevenlabs.io under Developers > API Keys. Allow Text to Speech, Speech to Text, Voices and Models."],anthropic:["Anthropic","Get a key at console.anthropic.com under API Keys."]};
const AI_SPEECH={mistral:["Mistral","Voxtral voices and transcription. Starts replies early when the caller is probably done, so it's often a little quicker."],
 elevenlabs:["ElevenLabs","ElevenLabs voices (including your cloned and library voices) and Scribe transcription. The most natural-sounding voices."]};
function aiSpeechHtml(a){const cur=a.speechProvider||"mistral",p=a[cur]||{};
 return `<div class="pcard" id="aiSpeech"><h4>Voice service</h4><p class="mute" style="font-size:14px;margin:6px 0">Who listens to the caller and speaks the AI's words. Claude (Anthropic) writes what the AI says either way.</p>
 ${aiChoice("speechProvider",AI_SPEECH,cur)}${p.hasKey?"":`<p class="warnc" style="font-size:14px;margin:6px 0 0">Add a ${esc(a.speechName||"Mistral")} API key below, or AI calls won't start.</p>`}
 <p class="help mute" style="margin:6px 0 0">Each service keeps its own default voice. Campaign voices from the other service are skipped (the default voice is used).</p></div>`}
function rAI(P){
 if(!S.ai){P.innerHTML=`<p class="mute">Loading…</p>`;load("ai",async()=>{S.ai=await api("GET","/api/ai/settings")});return}
 if(S.ai.error){P.innerHTML=`<p class="mute">${esc(S.ai.error)}</p>`;return}
 if(!S.voices)loadVoices();
 const a=S.ai,dv=a.defaultVoice||{};
 P.innerHTML=`<section class="box"><h3>AI calling</h3><p class="mute">Connect the AI services that run AI phone calls. Keys are saved encrypted and never shown again, only their last 4 characters.</p>
 ${aiSpeechHtml(a)}<form class="adm-form" id="aiForm" autocomplete="off">${Object.entries(AI_INFO).map(([k,[n,help]])=>{const p=a[k]||{};return `<div class="pcard"><h4>${n} ${p.hasKey?`<span class="pill">Key ${esc(p.masked)}</span>`:`<span class="pill">No key yet</span>`}</h4>
  <p class="mute" style="font-size:14px;margin:6px 0">${!p.hasKey?"Not connected.":!p.lastCheck?"Saved, not tested yet.":p.lastError?`<span class="warnc">Test failed</span> · checked ${ago(p.lastCheck)}`:`<span class="okc">Working</span> · checked ${ago(p.lastCheck)}`}</p>
  ${p.hasKey&&p.lastError?`<p class="err">⚠ ${esc(p.lastError)}</p>`:""}
  <label>${n} API key<input name="${k}Key" type="password" placeholder="${p.hasKey?"Saved. Type to replace.":"Paste your key"}" autocomplete="new-password" spellcheck="false"></label><p class="help mute" style="margin:0">${esc(help)}</p>
  <div class="btns"><button type="button" class="ghost sm" data-aitest="${k}" ${p.hasKey?"":"disabled"}>Test</button>${p.hasKey?`<button type="button" class="danger sm" data-aiclear="${k}">Remove key</button>`:""}</div></div>`}).join("")}
  <div><button class="pri">Save keys</button> <span class="mute" style="font-size:13px">Leave a box empty to keep the saved key.</span></div></form></section>
 ${aiTryHtml(a)}
 ${aiTrainHtml(a)}
 <div class="set" style="margin-top:16px"><section class="box"><div class="btns" style="justify-content:space-between;align-items:center"><h3 style="margin:0">Voice library</h3><button class="ghost sm" data-aivref>Refresh</button></div>
  <p class="mute">${esc(a.speechName||"Mistral")} voices for AI calls. Default: <b>${dv.id?esc(dv.name||dv.id):"none yet"}</b>. Campaigns can pick their own.</p>
  <div id="aiVoices">${voicesHtml()}</div></section>
 <section class="box"><h3>AI disclosure</h3><form class="adm-form" id="aiDisc">
  <label class="cb"><input type="checkbox" name="disclosureOn" ${a.disclosureOn?"checked":""}> The AI says it's an AI in its first line (suggested)</label>
  <label>First line${a.disclosureOn?"":` <span class="mute" style="font-weight:400">(not used while the box above is unticked)</span>`}<textarea name="disclosureText" maxlength="300" style="min-height:60px;font-family:inherit">${esc(a.disclosureText||"")}</textarea></label>
  ${a.company?"":`<p class="warnc" style="font-size:14px;margin:0">Your company name isn't set, so {{company}} is left out ("calling on behalf of …" is skipped). Set it in Email > Accounts &amp; settings > Team email settings > Company name.</p>`}
  <p class="help mute" style="margin:0">Fill-in: {{company}} will be your company name from Email settings. The campaign's opening line comes after this. In the US, AI voice calls to cell phones need the person's prior consent.</p>
  <div><button class="pri">Save disclosure</button></div></form></section></div>
 <section class="box" style="margin-top:16px"><div class="btns" style="justify-content:space-between;align-items:center"><h3 style="margin:0">Recent AI calls</h3><button class="ghost sm" data-aicallsref>Refresh</button></div><div id="aiCalls">${aiCallsHtml()}</div></section>`;
 if(!S.aiCalls)loadAICalls();
}
/* Agent training: general instructions, knowledge base and how the AI talks. Applies to every AI call. */
const AI_SPEED={fast:["Fast","Answers about a third of a second after the person stops. Snappy, but may jump in when someone pauses mid-thought."],
 normal:["Normal","Waits about half a second. A good balance for most calls."],
 patient:["Patient","Waits almost a second. Fewer interruptions of slow talkers and older callers, but feels slower."]};
const AI_INTERRUPT={easy:["Easy","Stops for any word, even \"okay\" or \"yeah\"."],
 normal:["Normal","Stops for real words. Ignores \"mm-hmm\", noise and its own echo."],
 hard:["Hard","Keeps talking unless the person clearly takes over (a few words, or \"wait\" / \"stop\"). Good for noisy lines."]};
const AI_LENGTH={short:["Short","One or two sentences, then lets them talk."],normal:["Normal","Two or three sentences."],detailed:["Detailed","Fuller answers to questions, up to four or five sentences."]};
function kbRow(k){k=k||{};return `<div class="pcard kb-row" style="margin:0"><div class="btns" style="align-items:center"><input class="kb-title" placeholder="Title, e.g. Pricing" maxlength="150" value="${esc(k.title||"")}" style="flex:1" aria-label="Entry title"><button type="button" class="ghost sm" data-kbdel>Remove</button></div>
 <textarea class="kb-text" placeholder="What the AI should know, in plain words." style="min-height:90px;font-family:inherit;margin-top:6px" aria-label="Entry text">${esc(k.text||"")}</textarea></div>`}
function aiChoice(name,opts,cur){return `<div class="set" style="gap:6px">${Object.entries(opts).map(([v,[n,d]])=>`<label class="cb" style="align-items:flex-start"><input type="radio" name="${name}" value="${v}" ${cur===v?"checked":""}> <span><b>${n}</b> <span class="mute" style="font-size:13px">${esc(d)}</span></span></label>`).join("")}</div>`}
function aiTrainHtml(a){const kb=a.knowledge||[];
 return `<section class="box" style="margin-top:16px"><h3>Agent training</h3><p class="mute">Applies to every AI call: campaigns, test calls and practice. Each campaign's own instructions add to this (and win where they disagree).</p>
 <form class="adm-form" id="aiTrain" autocomplete="off"><div class="set" style="gap:16px">
  <label>General instructions<textarea name="instructions" maxlength="20000" style="min-height:140px;font-family:inherit" placeholder="Who we are, how to talk, what never to say. E.g. Be warm and plain-spoken. Never promise a price; say a specialist will confirm. If they're busy, offer to call back.">${esc(a.instructions||"")}</textarea></label>
  <div><h4 style="margin:0 0 4px">Knowledge base</h4><p class="help mute" style="margin:0 0 8px">Facts the AI can answer from: company info, products, pricing, FAQs, objections and how to answer them. If something isn't here, the AI says someone will follow up instead of guessing.</p>
   <div id="kbRows" class="set" style="gap:10px">${(kb.length?kb:[{}]).map(kbRow).join("")}</div>
   <div class="btns" style="margin-top:8px"><button type="button" class="ghost sm" data-kbadd>+ Add entry</button><button type="button" class="ghost sm" data-kbpick>Add from a text file</button><input type="file" accept=".txt,.md,.csv,text/plain" data-kbfile hidden></div></div>
  <div class="grid2" style="gap:16px"><div><h4 style="margin:0 0 6px">Response speed</h4>${aiChoice("responseSpeed",AI_SPEED,a.responseSpeed||"normal")}</div>
   <div><h4 style="margin:0 0 6px">Interruptions</h4><p class="help mute" style="margin:0 0 6px">When someone talks over the AI.</p>${aiChoice("interruptions",AI_INTERRUPT,a.interruptions||"normal")}</div>
   <div><h4 style="margin:0 0 6px">Reply length</h4>${aiChoice("replyLength",AI_LENGTH,a.replyLength||"short")}</div>
   <div><h4 style="margin:0 0 6px">Talking speed</h4><p class="help mute" style="margin:0">There's no speed setting yet, so how fast the voice talks depends on the voice you pick. Try a few with Play sample in the Voice library.</p></div></div>
  <div><button class="pri">Save training</button> <span class="mute" style="font-size:13px">Takes effect on the next call. Try it with Start practice.</span></div>
 </div></form></section>`}
function aiTryHtml(a){const sp=a[a.speechProvider||"mistral"],ready=sp&&sp.hasKey&&a.anthropic&&a.anthropic.hasKey;
 return `<section class="box" style="margin-top:16px"><h3>Try it</h3>${ready?"":`<p class="warnc" style="font-size:14px">Add the ${esc(a.speechName||"Mistral")} and Anthropic keys above first.</p>`}
 <form class="adm-form" id="aiTry" autocomplete="off"><div class="set" style="gap:12px">
  <div><h4 style="margin:0 0 6px">Practice in the browser</h4><p class="mute" style="font-size:14px;margin:0 0 8px">Talk to the AI with your microphone (or type) and hear its replies. No phone call is made.</p>
   <button type="button" class="pri" data-aipractice ${ready?"":"disabled"}>Start practice</button></div>
  <div><h4 style="margin:0 0 6px">Test AI call</h4><p class="mute" style="font-size:14px;margin:0 0 8px">The AI calls a phone (your cell) through Twilio, and you watch the transcript live.</p>
   <label>Phone number<input name="to" type="tel" placeholder="(902) 555-0142" value="${esc(localStorage.getItem("crm.aiSetupPhone")||"")}" ${ready&&a.canTestCall?"":"disabled"}></label>
   <button class="pri" ${ready&&a.canTestCall?"":"disabled"}>Call my phone</button>${a.canTestCall?"":`<p class="help mute" style="margin:6px 0 0">Needs Twilio connected in Admin > Phone setup.</p>`}</div>
 </div><p class="help mute" style="margin:8px 0 0">Both use the default voice and a short test script. To try a campaign's script, use Practice in its AI agent tab in the dialer.</p></form></section>`}
function voicesHtml(){const v=S.voices;if(!v)return `<p class="mute">Loading voices…</p>`;if(v.loadError)return `<p class="err">⚠ ${esc(v.loadError)}</p>`;
 const dv=(S.ai&&S.ai.defaultVoice||{}).id;
 return `${v.source==="presets"?`<p class="warnc" style="font-size:14px">Showing the built-in list of ${esc(v.providerName||"Mistral")} voices. ${esc(v.error||"")}</p>`:""}
 <div class="scroll" style="max-height:460px;overflow:auto"><table class="adm"><thead><tr><th>Voice</th><th>Language</th><th>Gender / style</th><th></th></tr></thead><tbody>
 ${v.voices.map(x=>`<tr><td><b>${esc(x.name)}</b>${x.custom?` <span class="pill">Yours</span>`:""}<br><small class="mute">${esc(x.slug||x.id)}</small></td><td>${esc((x.languages||[]).join(", "))}</td><td>${esc([x.gender,...(x.tags||[])].filter(Boolean).join(" · "))}</td>
 <td style="white-space:nowrap;text-align:right"><button class="ghost sm" data-aiplay="${esc(x.id)}" aria-label="Play a sample of ${esc(x.name)}">▶ Play sample</button> ${dv===x.id?`<span class="pill" style="border-color:var(--teal);color:var(--teal)">Default</span>`:`<button class="ghost sm" data-aidef="${esc(x.id)}" data-ainame="${esc(x.name)}">Make default</button>`}</td></tr>`).join("")||`<tr><td colspan="4" class="empty">No voices.</td></tr>`}</tbody></table></div>`}
async function loadVoices(refresh){if(S.busy.voices)return;S.busy.voices=1;try{S.voices=await api("GET","/api/ai/voices"+(refresh?"?refresh=1":""))}catch(e){S.voices={loadError:e.message}}S.busy.voices=0;const el=$q("#aiVoices");if(el)el.innerHTML=voicesHtml()}
/* Play a voice sample (made once on the server, then cached). Shared with the dialer's campaign editor. */
let aiAudio=null;
async function playVoice(id,btn){if(aiAudio){aiAudio.pause();aiAudio=null}const old=btn&&btn.textContent;if(btn){btn.disabled=true;btn.textContent="Loading…"}
 try{const r=await fetch(`/api/ai/voices/${encodeURIComponent(id)}/sample`,{credentials:"same-origin"});if(!r.ok){let m="Error "+r.status;try{m=(await r.json()).detail||m}catch(e){}throw new Error(m)}
  const url=URL.createObjectURL(await r.blob());aiAudio=new Audio(url);aiAudio.onended=()=>URL.revokeObjectURL(url);await aiAudio.play()}catch(e){toast(e.message)}
 if(btn){btn.disabled=false;btn.textContent=old}}
window.AIVoice={play:playVoice};
const reloadAI=async()=>{try{S.ai=await api("GET","/api/ai/settings")}catch(e){}rerender()};

/* ---------- AI call panel: live transcript of a test call, and the browser practice session ----------
   Used here (Admin > AI calling) and by the dialer's campaign editor (window.AIPractice.open). */
const AIP={setup:false,proposed:{},onApply:null,el:null,id:null,kind:"",poll:null,ws:null,ctx:null,mic:null,node:null,play:0,srcs:[],lines:[],partial:"",state:"",timings:[],ended:false};
function aipEnsure(){if(AIP.el)return AIP.el;document.body.insertAdjacentHTML("beforeend",`<div class="ov" id="aip-ov" aria-hidden="true"><div class="shade" data-aipclose></div><div class="modal" role="dialog" aria-modal="true" aria-labelledby="aipTitle" style="max-width:640px"><div class="dhead"><h2 id="aipTitle">AI call</h2><button class="ghost" data-aipclose>Close</button></div><div id="aipBody"></div></div></div>`);
 AIP.el=$q("#aip-ov");AIP.el.addEventListener("click",e=>{if(e.target.closest("[data-aipclose]"))aipClose();const h=e.target.closest("[data-aiphang]");if(h)aipHang();if(e.target.closest("[data-aipapply]"))aipApplySettings();const tk=e.target.closest("[data-aiptake]");if(tk)aipTake()});
 AIP.el.addEventListener("submit",e=>{if(e.target.id==="aipCallMe"){e.preventDefault();aipCallInstead(e.target.querySelector("input").value.trim());return}if(e.target.id!=="aipSay")return;e.preventDefault();const i=e.target.querySelector("input"),v=i.value.trim();if(v&&AIP.ws&&AIP.ws.readyState===1){aipStopAudio();AIP.ws.send(JSON.stringify({type:"text",text:v}));i.value=""}});
 document.addEventListener("keydown",e=>{if(e.key==="Escape"&&AIP.el.classList.contains("open"))aipClose()});return AIP.el}
function aipOpen(title){aipEnsure();Object.assign(AIP,{lines:[],partial:"",state:"",timings:[],ended:false,error:"",proposed:{}});$q("#aipTitle").textContent=title;AIP.el.classList.add("open");AIP.el.setAttribute("aria-hidden","false");aipDraw()}
const SETUP_LABELS={ai_goal:"Goal",ai_opening_line:"Opening line",ai_script:"Instructions for the AI",ai_voice_id:"Voice",ai_transfer_to:"Hand calls to",ai_transfer_number:"Transfer number",ai_max_minutes:"Longest call (minutes)",ai_concurrent:"Concurrent AI calls",calling_hours:"Use calling hours",hours_start:"Calls from",hours_end:"Calls until",days:"Days",max_attempts:"Tries per lead",retry_minutes:"Minutes between tries",dispositions:"Call results"};
const DAYN=["Mon","Tue","Wed","Thu","Fri","Sat","Sun"],THEN={done:"lead finished",retry:"call again later",callback:"call back",next_number:"try next number",dnc:"Do Not Call"};
function setupVal(k,v,p){if(k==="ai_voice_id")return p.ai_voice_name||v;if(k==="ai_transfer_to")return {agents:"The next free agent on this campaign",number:"A phone number",none:"Don't transfer"}[v]||v;
 if(k==="calling_hours")return v?"Yes":"No";if(k==="days")return v.length?v.map(d=>DAYN[d]).join(", "):"Every day";if(k==="ai_transfer_number"&&window.showPhone)return showPhone(v);
 if(k==="dispositions")return v.map(d=>`${d.n} (${THEN[Object.keys(THEN).find(t=>d[t])]||"lead finished"})`).join(" · ");return String(v)}
function setupHtml(){const p=AIP.proposed||{},ks=Object.keys(SETUP_LABELS).filter(k=>k in p);
 return `<div class="box" style="margin-top:12px"><h4 style="margin:0 0 6px">Settings agreed so far</h4>${ks.length?`<div style="max-height:260px;overflow:auto">${ks.map(k=>`<div style="margin:6px 0"><small class="mute">${esc(SETUP_LABELS[k])}</small><div style="white-space:pre-wrap">${esc(setupVal(k,p[k],p))}</div></div>`).join("")}</div>`:`<p class="mute" style="margin:0">As you agree on things, they show here. Nothing changes until you click Apply.</p>`}
 <div class="btns" style="margin-top:8px"><button class="pri sm" data-aipapply ${ks.length?"":"disabled"}>Apply to campaign</button></div></div>`}
async function aipApplySettings(){try{await api("POST",`/api/ai/calls/${AIP.id}/apply`);toast("Campaign settings updated");if(AIP.onApply)AIP.onApply()}catch(e){toast(e.message)}}
function aipDraw(){const b=$q("#aipBody");if(!b)return;
 const keep={},act=document.activeElement,actId=act&&b.contains(act)&&act.closest("form")?act.closest("form").id:"";["aipSay","aipCallMe"].forEach(id=>{const i=$q(`#${id} input`);if(i)keep[id]=[i.value,i.selectionStart]});const who={ai:"AI",caller:AIP.kind==="practice"?"You":"Caller",note:"Note"};
 const st={starting:"Calling…",live:"Talking",transferring:"Transferring",ended:"Ended",failed:"Failed",listening:"Listening…",speaking:"AI is talking",connecting:"Connecting…"}[AIP.state]||AIP.state||"";
 const t=AIP.timings,avg=t.length?Math.round(t.reduce((s,x)=>s+x.audio_ms,0)/t.length):0;
 b.innerHTML=`<p class="mute" style="margin:0 0 8px">${esc(st)}${t.length?` · reply delay ${avg} ms on average (last ${t[t.length-1].audio_ms} ms)`:""}</p>
 ${AIP.error?`<p class="err">⚠ ${esc(AIP.error)}</p>`:""}
 <div id="aipLines" style="max-height:340px;overflow:auto;border:1px solid var(--line,#333);border-radius:8px;padding:10px;display:flex;flex-direction:column;gap:8px" aria-live="polite">
 ${AIP.lines.map(l=>`<div style="${l.who==="ai"?"":"align-self:flex-end;text-align:right"}"><small class="mute">${esc(who[l.who]||l.who)}${l.cut?" (cut off)":""}</small><div>${esc(l.text)}</div></div>`).join("")||`<p class="mute" style="margin:0">The conversation shows here as it happens.</p>`}
 ${AIP.partial?`<div style="align-self:flex-end;text-align:right;opacity:.6"><small class="mute">Hearing…</small><div>${esc(AIP.partial)}</div></div>`:""}</div>
 ${AIP.kind==="practice"&&!AIP.ended?`<form id="aipSay" class="btns" style="margin-top:10px"><input placeholder="Talk, or type here and press Enter" style="flex:1" aria-label="Type what you'd say"><button class="ghost sm">Send</button><button type="button" class="danger sm" data-aiphang>End</button></form>
  <p class="help mute" style="margin:6px 0 0">Use headphones so the AI doesn't hear itself. Talking over the AI interrupts it, like on a real call.</p>`:""}
 ${AIP.kind==="practice"?`<form id="aipCallMe" class="btns" style="margin-top:10px;align-items:center"><input type="tel" placeholder="Your phone, e.g. 858-583-6130" value="${esc(localStorage.getItem("crm.aiSetupPhone")||"")}" style="flex:1" aria-label="Your phone number"><button class="ghost sm">📞 Call my phone instead</button></form>`:""}
 ${AIP.kind==="test"&&!AIP.ended?`<div class="btns" style="margin-top:10px"><button class="danger sm" data-aiphang>Hang up</button>${AIP.setup?"":`<button class="ghost sm" data-aiptake>Take over the call</button>`}</div>`:""}
 ${AIP.setup?setupHtml():""}
 ${AIP.ended&&AIP.summary?`<p style="margin-top:10px"><b>Summary:</b> ${esc(AIP.summary)}</p>`:""}${AIP.ended&&AIP.outcome?`<p class="mute" style="margin:4px 0">Outcome: ${esc(AIP.outcome)}${AIP.cost!=null?` · about $${Number(AIP.cost).toFixed(3)}`:""}</p>`:""}`;
 Object.entries(keep).forEach(([id,[v,pos]])=>{const i=$q(`#${id} input`);if(i){i.value=v;if(actId===id){i.focus();try{i.setSelectionRange(pos,pos)}catch(e){}}}});
 const L=$q("#aipLines");if(L)L.scrollTop=L.scrollHeight;const inp=$q("#aipSay input");if(inp&&document.activeElement!==inp&&!AIP.typed){AIP.typed=1;inp.focus()}}
function aipClose(){if(AIP.kind==="practice")aipEndPractice();clearInterval(AIP.poll);AIP.poll=null;if(AIP.el){AIP.el.classList.remove("open");AIP.el.setAttribute("aria-hidden","true")}if(S.tab==="ai")loadAICalls()}

/* test call: the server talks to Twilio; we read the transcript from the API */
async function aipTestCall(body,opts){opts=opts||{};AIP.kind="test";AIP.setup=!!body.setup;AIP.onApply=opts.onApply||null;aipOpen(opts.title||"Test AI call to "+body.to);AIP.state="starting";aipDraw();
 try{const a=await api("POST","/api/ai/test-call",body);AIP.id=a.id;aipApply(a)}catch(e){AIP.error=e.message;AIP.ended=true;aipDraw();return}
 AIP.poll=setInterval(async()=>{try{aipApply(await api("GET","/api/ai/calls/"+AIP.id))}catch(e){}},1000)}
function aipApply(a){AIP.lines=a.transcript||[];if(a.proposed)AIP.proposed=a.proposed;AIP.state=a.status;AIP.timings=(a.timings||[]).filter(x=>x.audio_ms!=null);AIP.summary=a.summary;AIP.outcome=a.outcomeName;AIP.cost=a.cost&&a.cost.total;AIP.error=a.error||"";
 if(a.endedAt||a.status==="ended"||a.status==="failed"){AIP.ended=true;if(a.summary||a.status==="failed"||(a.endedAt&&Date.now()-new Date(a.endedAt)>6000)){clearInterval(AIP.poll);AIP.poll=null}}aipDraw()}
async function aipHang(){if(AIP.kind==="practice"){aipEndPractice();return}try{await api("POST",`/api/ai/calls/${AIP.id}/hangup`)}catch(e){toast(e.message)}}
async function aipTake(){try{await api("POST",`/api/ai/calls/${AIP.id}/takeover`);toast("The call is coming to your browser phone")}catch(e){toast(e.message)}}

/* practice: talk to the AI in the browser. Mic -> 16 kHz 16-bit PCM over a WebSocket; AI speech comes back as 24 kHz float32 PCM. */
const AIP_WORKLET=`class Cap extends AudioWorkletProcessor{constructor(){super();this.b=new Int16Array(640);this.n=0}process(i){const c=i[0]&&i[0][0];if(c){for(let k=0;k<c.length;k++){const v=Math.max(-1,Math.min(1,c[k]));this.b[this.n++]=v<0?v*32768:v*32767;if(this.n===640){this.port.postMessage(this.b.buffer.slice(0));this.n=0}}}return true}}registerProcessor("cap",Cap)`;
async function aipPractice(opts){opts=opts||{};AIP.popts=opts;AIP.kind="practice";AIP.typed=0;AIP.setup=!!opts.setup;AIP.onApply=opts.onApply||null;aipOpen(opts.title||"Practice AI call");AIP.state="connecting";aipDraw();
 let base=(S.ai&&S.ai.wsBase)||"";if(!base){try{base=(await api("GET","/api/ai/calls?kind=practice")).wsBase}catch(e){}}
 if(!base){AIP.error="The AI calling service address isn't set.";AIP.ended=true;aipDraw();return}
 try{AIP.ctx=new AudioContext({sampleRate:16000});const url=URL.createObjectURL(new Blob([AIP_WORKLET],{type:"text/javascript"}));await AIP.ctx.audioWorklet.addModule(url);URL.revokeObjectURL(url)}catch(e){AIP.error="This browser can't play live audio: "+e.message;AIP.ended=true;aipDraw();return}
 try{AIP.mic=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true,channelCount:1}})}catch(e){AIP.mic=null;AIP.error="No microphone (you can still type below).";}
 const q=new URLSearchParams();if(opts.campaign)q.set("campaign",opts.campaign);if(opts.setup)q.set("setup","1");if(opts.voice){q.set("voice",opts.voice);q.set("voiceName",opts.voiceName||"")}
 const ws=AIP.ws=new WebSocket(base.replace(/\/$/,"")+"/voice-ai/practice?"+q);ws.binaryType="arraybuffer";AIP.play=0;AIP.srcs=[];
 ws.onopen=()=>{if(AIP.mic){const src=AIP.ctx.createMediaStreamSource(AIP.mic);AIP.node=new AudioWorkletNode(AIP.ctx,"cap");AIP.node.port.onmessage=e=>{if(ws.readyState===1)ws.send(e.data)};src.connect(AIP.node)}};
 ws.onmessage=e=>{if(AIP.ws!==ws)return;if(typeof e.data!=="string"){aipPlay(e.data);return}let m;try{m=JSON.parse(e.data)}catch(x){return}
  if(m.type==="ready")AIP.id=m.id;else if(m.type==="state"){AIP.state=m.state}else if(m.type==="partial"){AIP.partial=m.text}else if(m.type==="line"){AIP.lines.push(m);if(m.who==="caller")AIP.partial=""}
  else if(m.type==="timing"){AIP.timings.push(m)}else if(m.type==="clear"){aipStopAudio()}else if(m.type==="mark"){const at=Math.max(0,AIP.play-AIP.ctx.currentTime);setTimeout(()=>{if(ws.readyState===1)ws.send(JSON.stringify({type:"played",mark:m.mark}))},at*1000)}
  else if(m.type==="transfer"){AIP.lines.push({who:"note",text:"Transferred to a person (practice: nobody is connected)."})}else if(m.type==="proposed"){AIP.proposed=m.proposed||{}}else if(m.type==="ended"){AIP.state="ended"}else if(m.type==="error"){AIP.error=m.message}aipDraw()};
 ws.onclose=e=>{if(AIP.ws!==ws)return;if(e.code===1008&&!AIP.lines.length)AIP.error=AIP.error||"Couldn't start: sign in again, and open the CRM from its usual address.";AIP.ended=true;if(AIP.state!=="ended")AIP.state="ended";aipStopMic();setTimeout(aipDraw,50);setTimeout(()=>{if(AIP.id&&AIP.ended)api("GET","/api/ai/calls/"+AIP.id).then(a=>{AIP.summary=a.summary;AIP.outcome=a.outcomeName;AIP.cost=a.cost&&a.cost.total;aipDraw()}).catch(()=>{})},4000)};
 ws.onerror=()=>{if(AIP.ws!==ws)return;AIP.error=AIP.error||"Couldn't reach the AI calling service."}}
function aipPlay(buf){const n=Math.floor(buf.byteLength/4);if(!n||!AIP.ctx)return;const f=new Float32Array(buf,0,n),b=AIP.ctx.createBuffer(1,n,24000);b.copyToChannel(f,0);
 const s=AIP.ctx.createBufferSource();s.buffer=b;s.connect(AIP.ctx.destination);
 // a short buffer at the start of each reply (and after a hiccup) so network jitter doesn't make gaps
 const now=AIP.ctx.currentTime,t=AIP.play>now+0.02?AIP.play:now+0.25;s.start(t);AIP.play=t+b.duration;AIP.srcs.push(s);s.onended=()=>{AIP.srcs=AIP.srcs.filter(x=>x!==s)}}
function aipStopAudio(){AIP.srcs.forEach(s=>{try{s.stop()}catch(e){}});AIP.srcs=[];AIP.play=0}
function aipStopMic(){if(AIP.mic){AIP.mic.getTracks().forEach(t=>t.stop());AIP.mic=null}if(AIP.node){AIP.node.disconnect();AIP.node=null}}
function aipEndPractice(){const w=AIP.ws;AIP.ws=null;if(w&&w.readyState<2){try{w.send(JSON.stringify({type:"hangup"}))}catch(e){}w.close()}aipStopMic();aipStopAudio();if(AIP.ctx){const c=AIP.ctx;AIP.ctx=null;setTimeout(()=>c.close().catch(()=>{}),300)}}
/* switch from the browser to a real call to my phone, with the same campaign / set-up choice */
function aipCallInstead(to){if(!to){toast("Enter your phone number");return}localStorage.setItem("crm.aiSetupPhone",to);const o=AIP.popts||{},onApply=AIP.onApply;aipEndPractice();
 const body={to,voiceId:o.voice||"",voiceName:o.voiceName||""};if(o.campaign)body.campaign=o.campaign;if(o.setup)body.setup=true;
 aipTestCall(body,{title:(o.setup?"Set-up call":"Test AI call")+" to "+to,onApply})}
window.AIPractice={open:aipPractice,call:aipTestCall};

/* recent AI calls on Admin > AI calling */
async function loadAICalls(){try{S.aiCalls=(await api("GET","/api/ai/calls")).calls}catch(e){S.aiCalls=[]}const el=$q("#aiCalls");if(el)el.innerHTML=aiCallsHtml()}
function aiCallsHtml(){const c=S.aiCalls;if(!c)return `<p class="mute">Loading…</p>`;if(!c.length)return `<p class="mute">No AI calls yet.</p>`;
 return `<div class="scroll" style="max-height:360px;overflow:auto"><table class="adm"><thead><tr><th>When</th><th>Kind</th><th>Who</th><th>Outcome</th><th>Cost</th><th></th></tr></thead><tbody>${c.map(a=>`<tr><td>${ago(a.startedAt)}</td><td>${esc(a.kindLabel)}${a.campaign?`<br><small class="mute">${esc(a.campaign)}</small>`:""}</td>
 <td>${esc(a.contact||a.leadName||"")}${a.phone?`<br><small class="mute">${esc(a.phone)}</small>`:""}</td><td>${a.error&&a.status==="failed"?`<span class="warnc">${esc(a.error)}</span>`:esc(a.outcomeName||a.statusLabel)}${a.transferred?` · transferred`:""}${a.summary?`<br><small class="mute">${esc(a.summary)}</small>`:""}</td>
 <td>${a.cost&&a.cost.total!=null?"$"+Number(a.cost.total).toFixed(3):""}</td><td><button class="ghost sm" data-aicall="${a.id}">Transcript</button></td></tr>`).join("")}</tbody></table></div>`}
async function aipShow(id){AIP.kind="view";aipOpen("AI call");try{const a=await api("GET","/api/ai/calls/"+id);AIP.setup=a.kind==="setup";AIP.id=id;AIP.onApply=null;AIP.kind=a.kind==="practice"?"practice-view":a.kind;$q("#aipTitle").textContent=`${a.kindLabel}${a.phone?" · "+a.phone:""}`;aipApply(a);
 if(!a.endedAt){AIP.id=id;AIP.kind="test";AIP.poll=setInterval(async()=>{try{aipApply(await api("GET","/api/ai/calls/"+id))}catch(e){}},1000)}}catch(e){AIP.error=e.message;aipDraw()}}

/* ---------- audit ---------- */
function rAudit(P){
 if(!S.audit){P.innerHTML=`<p class="mute">Loading…</p>`;loadAudit();return}
 if(S.audit.error){P.innerHTML=`<p class="mute">${esc(S.audit.error)}</p>`;return}
 const a=S.audit,f=S.af;
 P.innerHTML=`<section class="box"><form class="adm-bar" id="audF"><input type="search" name="q" placeholder="Search names, values, ids" value="${esc(f.q||"")}" style="flex:1 1 200px">
 <select name="user"><option value="">Anyone</option>${a.users.map(u=>`<option value="${u.id}" ${String(f.user)===String(u.id)?"selected":""}>${esc(u.name)}</option>`).join("")}</select>
 <select name="collection"><option value="">Anything</option>${a.collections.map(c=>`<option ${f.collection===c?"selected":""}>${esc(c)}</option>`).join("")}</select>
 <select name="action"><option value="">Any change</option>${["create","update","delete","restore"].map(x=>`<option ${f.action===x?"selected":""}>${x}</option>`).join("")}</select>
 <label class="mute" style="font-size:13px">From <input type="date" name="since" value="${esc(f.since||"")}"></label><label class="mute" style="font-size:13px">To <input type="date" name="until" value="${esc(f.until||"")}"></label><button class="ghost sm">Filter</button></form>
 <div class="scroll"><table class="adm"><thead><tr><th>When</th><th>Who</th><th>Change</th><th>What</th><th>Name</th><th>Fields</th></tr></thead><tbody>
 ${a.rows.map(r=>`<tr class="r" data-aud="${r.id}"><td>${dt(r.at)}</td><td>${esc(r.user||"System")}</td><td>${esc(r.action)}</td><td>${esc(r.collection)}</td><td>${esc(r.name||r.rid)}</td><td class="mute">${esc(r.fields.join(", "))}</td></tr>`).join("")||`<tr><td colspan="6" class="empty">No changes match.</td></tr>`}</tbody></table></div>${pager(a,"aud")}</section>`;
}
async function loadAudit(off){const f={...S.af,offset:off||0};const qs=new URLSearchParams(Object.entries(f).filter(([,v])=>v!==""&&v!=null)).toString();
 try{S.audit=await api("GET","/api/admin/audit/list?"+qs)}catch(e){S.audit={error:e.message}}rerender()}
const pager=(d,k)=>d.total>d.page?`<div class="adm-pg">${d.offset+1}–${Math.min(d.offset+d.page,d.total)} of ${d.total.toLocaleString()} <button class="ghost sm" data-pg="${k}" data-off="${Math.max(0,d.offset-d.page)}" ${d.offset?"":"disabled"}>‹ Newer</button><button class="ghost sm" data-pg="${k}" data-off="${d.offset+d.page}" ${d.offset+d.page<d.total?"":"disabled"}>Older ›</button></div>`:`<div class="adm-pg">${d.total.toLocaleString()} total</div>`;
const show=v=>v===undefined?"":typeof v==="string"?v:JSON.stringify(v,null,1);
async function openAudit(id){
 openM("Change","<p class='mute'>Loading…</p>");
 let r;try{r=await api("GET","/api/admin/audit/"+id)}catch(e){$q("#admBody").innerHTML=esc(e.message);return}
 $q("#admTitle").textContent=`${r.action} · ${r.collection} · ${dt(r.at)}`;
 const keys=r.changed.length?r.changed:[...new Set([...Object.keys(r.before||{}),...Object.keys(r.after||{})])];
 $q("#admBody").innerHTML=`<p class="mute">By <b>${esc(r.user||"System")}</b> · id ${esc(r.rid)}</p>
 ${r.before&&r.after&&typeof r.before==="object"?`<div class="scroll"><table class="adm-diff"><thead><tr><th>Field</th><th>Before</th><th>After</th></tr></thead><tbody>${keys.map(k=>`<tr><td><b>${esc(k)}</b></td><td class="b">${esc(show((r.before||{})[k]))}</td><td class="a">${esc(show((r.after||{})[k]))}</td></tr>`).join("")}</tbody></table></div>`
 :`<pre class="adm-json" style="white-space:pre-wrap;min-height:0;max-height:50vh;overflow:auto;background:var(--panel);padding:10px;border-radius:10px">${esc(JSON.stringify(r.after??r.before,null,2))}</pre>`}
 <div class="btns" style="margin-top:12px">${r.restorable?`<button class="pri" data-admrestore="${r.id}">Restore the "before" version</button>`:""}${["leads","tasks","activities","views"].includes(r.collection)&&has("records")?`<button class="ghost" data-raw="${esc(r.collection)}|${esc(r.rid)}">Open record</button>`:""}${r.collection==="leads"?`<a class="ebtn" href="${C.leadHref(r.rid)}" data-admclose>Open lead</a>`:""}</div>`;
}

/* ---------- data browser ---------- */
/* ---------- import from Close ---------- */
// A Close API key that works is saved on the server, encrypted; the page only ever sees its last 4 characters.
// Close: Settings > Developer > API keys.
const CL=S.close={key:"",info:null,views:null,sel:new Set(),parts:new Set(["statuses","fields","templates","views"]),bring:true,job:null,timer:0,busy:false,saved:null};
async function closeConnect(P,key){CL.busy=true;rClose(P);
 try{const r=await api("POST","/api/admin/close/check",{key});CL.info=r;CL.views=r.views;CL.saved=r.key||CL.saved;CL.key="";if(!CL.sel.size)r.views.forEach(v=>CL.sel.add(v.id))}catch(err){CL.info=null;toast(err.message)}
 CL.busy=false;rClose(P)}
function rClose(P){
 const j=CL.job,running=j&&j.step&&!j.done;
 const vs=CL.views||[],live=vs.filter(v=>v.how?v.how==="live filter":v.live).length;
 P.innerHTML=`<div class="set" style="max-width:900px">
 <section class="box"><h3>Bring things over from Close</h3><p class="mute">Lead statuses, lead custom fields, email templates (with their attachments), text templates, and lead Smart Views as Lead Groups. Each Smart View becomes a Lead Group with the same search, so it keeps updating as leads change. A Smart View whose search uses something CRM Ninja can't filter on (like related contacts or imports) becomes a fixed list of its leads, and the list says why. Running it again updates what it brought before instead of making copies.</p>
  <form id="clKey" class="btns" style="align-items:end"><label style="flex:1 1 320px">Close API key <span class="mute" style="font-size:12px">(Close: Settings › Developer › API keys. Saved encrypted once it works, so you don't paste it again.)</span><input type="password" autocomplete="off" value="${esc(CL.key)}" placeholder="${CL.saved&&CL.saved.saved?`Saved key ••••${esc(CL.saved.hint)} · paste a new one to replace it`:"api_…"}" ${CL.saved&&CL.saved.saved?"":"required"}></label><button class="pri" ${CL.busy?"disabled":""}>${CL.busy?"Checking…":CL.info?"Check again":"Connect"}</button>${CL.saved&&CL.saved.saved?`<button type="button" class="ghost" data-clforget ${CL.busy?"disabled":""}>Forget key</button>`:""}</form>
  ${CL.saved&&CL.saved.saved?`<p class="mute" style="font-size:13px;margin-top:6px">Key ending in ••••${esc(CL.saved.hint)} is saved${CL.saved.by?` (by ${esc(CL.saved.by)}${CL.saved.at?`, ${ago(CL.saved.at)}`:""})`:""}. Forget key removes it from CRM Ninja; it keeps working in Close until you delete it there.</p>`:""}
  ${CL.info?`<p style="margin-top:8px">✓ Connected to <b>${esc(CL.info.org||"Close")}</b>${CL.info.name?` as ${esc(CL.info.name)}`:""}.</p>`:""}
 </section>
 ${CL.info?`<section class="box"><h3>What to bring</h3>
  <label class="cb"><input type="checkbox" data-clpart="statuses" ${CL.parts.has("statuses")?"checked":""}> Lead statuses (added to the Status list; nothing is removed)</label>
  <label class="cb"><input type="checkbox" data-clpart="fields" ${CL.parts.has("fields")?"checked":""}> Lead custom fields (Group, Industry and the rest), added to Settings, with their values filled in on leads brought over before (only empty values; nothing is overwritten)</label>
  <label class="cb"><input type="checkbox" data-clpart="templates" ${CL.parts.has("templates")?"checked":""}> Email and text templates, with attachments</label>
  <label class="cb"><input type="checkbox" data-clpart="views" ${CL.parts.has("views")?"checked":""}> Smart Views as Lead Groups</label>
  ${CL.parts.has("views")?`<div style="margin:10px 0 0 26px"><p class="mute" style="font-size:13px">${vs.length} lead Smart Views · ${live} become live filters (same search as in Close) · ${vs.length-live} become fixed lists. Pick the ones you want.</p>
   <div class="btns" style="margin:6px 0"><button type="button" class="ghost sm" data-clall="1">Select all</button><button type="button" class="ghost sm" data-clall="0">Select none</button><span class="mute" style="font-size:13px;align-self:center">${CL.sel.size} selected</span></div>
   <div style="max-height:300px;overflow:auto;border:1px solid var(--line);border-radius:10px;padding:6px 10px">${vs.map(v=>`<label class="cb"><input type="checkbox" data-clview="${esc(v.id)}" ${CL.sel.has(v.id)?"checked":""}> ${esc(v.name)} <span class="mute" style="font-size:12px">${esc(v.how||(v.live?"live filter":"fixed list"))}</span></label>`).join("")||`<p class="mute">No lead Smart Views in Close.</p>`}</div>
   <label class="cb" style="margin-top:10px"><input type="checkbox" data-clbring ${CL.bring?"checked":""}> Also bring over leads in these Smart Views that aren't in CRM Ninja yet <span class="mute" style="font-size:12px">(Close has many more leads than CRM Ninja. Without this, a Lead Group only shows the leads already here. A big Smart View can take a while and makes every lead list slower to load.)</span></label></div>`:""}
  <div class="btns" style="margin-top:12px"><button class="pri" data-clgo ${running||!CL.parts.size||(CL.parts.has("views")&&!CL.sel.size&&CL.parts.size===1)?"disabled":""}>${running?"Importing…":"Start import"}</button></div>
 </section>`:""}
 ${j&&j.step?`<section class="box"><h3>${running?"Importing":"Last import"}</h3><p><b>${esc(j.step)}</b>${j.by?` <span class="mute">· started by ${esc(j.by)} ${ago(j.started)}</span>`:""}</p>${j.error?`<p class="err">⚠ ${esc(j.error)}</p>`:""}
  <div style="max-height:320px;overflow:auto;font-size:14px">${(j.log||[]).map(x=>`<div style="padding:3px 0;border-bottom:1px solid var(--line)">${esc(x)}</div>`).join("")}</div></section>`:""}
 </div>`;
 P.querySelector("#clKey").onsubmit=e=>{e.preventDefault();closeConnect(P,e.target.querySelector("input").value.trim())};
 P.onchange=e=>{const t=e.target;if(t.dataset.clpart){t.checked?CL.parts.add(t.dataset.clpart):CL.parts.delete(t.dataset.clpart);rClose(P)}else if(t.dataset.clview){t.checked?CL.sel.add(t.dataset.clview):CL.sel.delete(t.dataset.clview);rClose(P)}else if(t.dataset.clbring!==undefined){CL.bring=t.checked}};
 P.onclick=async e=>{const t=e.target.closest("button");if(!t)return;
  if(t.dataset.clforget!==undefined){if(!confirm("Forget the saved Close API key? You'll paste it again next time."))return;
   try{CL.saved=await api("DELETE","/api/admin/close/key");CL.info=null;CL.views=null;toast("Close API key forgotten")}catch(err){toast(err.message)}rClose(P);return}
  if(t.dataset.clall){CL.sel=new Set(t.dataset.clall==="1"?vs.map(v=>v.id):[]);rClose(P);return}
  if(t.dataset.clgo!==undefined){try{await api("POST","/api/admin/close/import",{key:CL.key,parts:[...CL.parts],views:[...CL.sel],bring_leads:CL.bring});toast("Import started");pollClose(P)}catch(err){toast(err.message)}}};
 if(!CL.job||running)pollClose(P,!CL.job);
 if(CL.saved===null){CL.saved=false;api("GET","/api/admin/close/key").then(k=>{CL.saved=k;if(k.saved&&!CL.info&&!CL.busy&&document.body.contains(P))closeConnect(P,"");else rClose(P)}).catch(()=>{})}
}
async function pollClose(P,once){clearTimeout(CL.timer);try{CL.job=await api("GET","/api/admin/close/import")}catch(e){return}
 if(S.tab!=="close"||!document.body.contains(P))return;rClose(P);
 if(CL.job&&CL.job.step&&!CL.job.done)CL.timer=setTimeout(()=>pollClose(P),1500);else if(CL.job&&CL.job.done&&!once&&CL.job.ok){toast("Close import finished");C.render&&setTimeout(()=>location.reload(),1500)}}
// Outscraper lead finder: search Google Maps, sort the places before paying for emails (chains, shared sites,
// leads already in the CRM), look up each new website once, then add the leads and Lead Groups. core/outscraper.py.
const OS=S.os={key:null,job:null,cfg:null,timer:0,busy:false,what:"gas station",where:"",limit:500,name:"",ov:null,max:"",noEmail:true,showCfg:false,logOpen:false,sharedOpen:false,gid:"",into:""};
const osApi=(m,p,b)=>api(m,"/api/admin/outscraper/"+p,b);
function rOutscraper(P){
 const k=OS.key,j=OS.job,c=OS.cfg,st=j&&j.state,s=(j&&j.summary)||{},n=x=>(+x||0).toLocaleString();
 const work=["searching","enriching","importing"].includes(st);
 if(OS.ov===null&&st==="review")OS.ov=new Set(s.overrides||[]);
 const where=OS.where.split("\n").map(x=>x.trim()).filter(Boolean),queries=where.map(w=>OS.what.trim()?`${OS.what.trim()}, ${w}`:w);
 const kinds=[["new","Has its own website","Yes, once per website","Yes"],["crm","Website already in the CRM","No (you have it)","Yes"],["chain","Chain or shared website (Exxon, BP, Facebook…)","No (head-office inbox)","Yes"],["nosite","No website","No (nothing to look up)","Yes"],["dupe","Already a lead in the CRM","No","No (already there)"],["closed","Permanently closed","No","No"]];
 P.innerHTML=`<div style="display:grid;gap:14px;max-width:960px">
 <section class="box"><h3>Outscraper API key</h3><p class="mute">Outscraper: Profile › API token. Saved encrypted once it works; the page only ever sees its last 4 characters.</p>
  <form id="osKey" class="btns" style="align-items:end"><label style="flex:1 1 320px">API key<input type="password" autocomplete="off" placeholder="${k&&k.saved?`Saved key ••••${esc(k.hint)} · paste a new one to replace it`:"Paste your Outscraper API key"}" ${k&&k.saved?"":"required"}></label><button class="pri" ${OS.busy?"disabled":""}>${OS.busy?"Checking…":k&&k.saved?"Check again":"Save key"}</button>${k&&k.saved?`<button type="button" class="ghost" data-osforget>Forget key</button>`:""}</form>
  ${k&&k.saved?`<p class="mute" style="font-size:13px;margin-top:6px">✓ Key ending in ••••${esc(k.hint)} saved${k.by?` by ${esc(k.by)}${k.at?`, ${ago(k.at)}`:""}`:""}.</p>`:""}</section>
 ${!st||st==="done"?`<section class="box"><h3>New search</h3><p class="mute">Step 1 searches Google Maps only (no emails yet). You then see which websites are worth an email lookup, and approve the cost, before anything else is paid for.</p>
  <form id="osSearch"><div class="btns" style="align-items:end"><label style="flex:1 1 220px">What<input id="osWhat" value="${esc(OS.what)}" placeholder="gas station"></label><label style="flex:0 0 150px">Places per search<input id="osLimit" type="number" min="1" max="5000" value="${esc(OS.limit)}"></label><label style="flex:1 1 220px">Name for the Lead Groups<input id="osName" value="${esc(OS.name)}" placeholder="Gas Stations CA"></label></div>
  <label style="display:block;margin-top:8px">Where (one city, county or state per line)<textarea id="osWhere" rows="5" placeholder="San Diego, CA&#10;Los Angeles, CA&#10;Fresno, CA">${esc(OS.where)}</textarea></label>
  <p class="mute" style="font-size:13px">${queries.length?`${queries.length} search${queries.length>1?"es":""}, up to ${n(queries.length*OS.limit)} places: ${esc(queries.slice(0,3).join(" · "))}${queries.length>3?" …":""}. Google Maps shows at most about 500 places per search, so use cities or counties, not a whole state.`:"Add at least one place."}</p>
  <div class="btns"><button class="pri" ${!queries.length||!(k&&k.saved)?"disabled":""}>Search Google Maps</button>${k&&k.saved?"":`<span class="mute" style="align-self:center">Save your API key first.</span>`}</div></form></section>`:""}
 ${!st||st==="done"?`<section class="box"><h3>Find emails for leads already in the CRM</h3><p class="mute">Pick a Lead Group. Leads that already have an email, chains, repeat websites and leads with no website are skipped. You see the count and cost before anything is paid for.</p>
  <div class="btns" style="align-items:end"><label style="flex:1 1 320px">Lead Group<select id="osGroup"><option value="">Choose a Lead Group…</option>${(C.orderedViews?C.orderedViews():(C.views||[])).map(v=>`<option value="${esc(v.id)}" ${OS.gid===v.id?"selected":""}>${esc(v.name||"")}</option>`).join("")}</select></label><button class="pri" data-osact="group" ${OS.gid&&k&&k.saved?"":"disabled"}>Check this group</button></div>${k&&k.saved?"":`<p class="mute" style="font-size:13px">Save your API key first.</p>`}</section>`:""}
 ${st?`<section class="box"><h3>${esc(j.name||"Search")}</h3><p class="mute" style="font-size:13px">Started by ${esc(j.by||"")} ${ago(j.started)}${j.queries?` · ${j.queries.length} search${j.queries.length>1?"es":""}`:""}</p>
  ${work?`<p><b>${esc(j.step||"Working")}</b>${j.running?" …":""}</p>${j.running&&st!=="importing"&&!j.stop?`<div class="btns"><button class="ghost" data-osact="stop">Stop</button></div>`:""}${j.running?"":`<p class="err">It stopped (the server may have restarted). Carry on picks up where it left off; nothing is paid for twice.</p><div class="btns"><button class="pri" data-osact="resume">Carry on</button><button class="ghost" data-osact="discard">Discard</button></div>`}`:""}
  ${st==="error"?`<p class="err">⚠ ${esc(j.error||"It stopped")}</p><div class="btns">${j.batches?`<button class="pri" data-osact="resume">Try again</button>`:j.search_id?`<button class="pri" data-osact="refetch">Read the results again</button>`:""}<button class="ghost" data-osact="discard">Discard</button></div>`:""}
  ${st==="review"&&j.mode!=="group"?(()=>{const lim=OS.max!==""?Math.min(+OS.max,s.domains):s.domains,adds=(+s.places||0)-(+s.dupe||0)-(+s.closed||0);const l30=(c.costs||{}).last30||{},lcost=osTier(+l30.domains||0,lim),scost=osTier(Math.max(0,(+l30.places||0)),+s.places||0),grps=c.groups||[];return `<p style="font-size:16px"><b>Step 1 done: ${n(s.places)} places found</b> <span class="mute">(Outscraper charge about ${osMoney(scost)}${scost?"":", inside the 500 free each 30 days"}). Nothing has been added to the CRM yet.</span></p>
   <div class="scroll" style="margin:8px 0"><table class="adm"><thead><tr><th>Place</th><th style="text-align:right">How many</th><th>Email lookup (paid)?</th><th>Added to the CRM?</th></tr></thead><tbody>${kinds.map(([kk,label,look,add])=>`<tr><td>${label}</td><td style="text-align:right;white-space:nowrap"><b>${n(s[kk])}</b></td><td class="mute" style="white-space:nowrap">${look}</td><td class="mute" style="white-space:nowrap">${add==="Yes"&&!OS.noEmail?(kk==="new"?"Only if an email is found":"No"):add}</td></tr>`).join("")}</tbody></table></div>
   <p style="font-size:16px;margin:12px 0"><b>Step 2:</b> ${s.domains?`look up emails for <b>${n(lim)} website${lim===1?"":"s"}</b> (about <b>${osMoney(lcost)}</b>${lcost?"":", inside the 500 free each 30 days"}), then add the leads.`:`no websites to look up, so nothing is paid. The button just adds the leads.`} <span class="mute" style="font-size:13px">Leads already in the CRM are never added twice.</span></p>
   ${(s.shared||[]).length?`<details id="osSharedD" style="margin:8px 0" ${OS.sharedOpen?"open":""}><summary>${s.shared.length} chain or shared websites skipped (tick one to look it up anyway)</summary><div style="max-height:260px;overflow:auto;border:1px solid var(--line);border-radius:10px;padding:6px 10px;margin-top:6px">${s.shared.map(x=>`<label class="cb" style="display:flex;align-items:center;gap:8px;margin:4px 0"><input type="checkbox" style="width:auto;min-height:0" data-osov="${esc(x.domain)}" ${OS.ov.has(x.domain)?"checked":""}> ${esc(x.domain)} <span class="mute" style="font-size:12px">${x.places} place${x.places>1?"s":""}${x.brand?" · brand list":" · shared in this search"}</span></label>`).join("")}</div><button class="ghost sm" style="margin-top:6px" data-osact="review">Update the count</button></details>`:""}
   ${s.domains?`<div class="btns" style="align-items:end;margin-top:8px"><label style="flex:0 0 220px">Look up at most (optional)<input id="osMax" type="number" min="0" value="${esc(OS.max)}" placeholder="all ${n(s.domains)}"></label></div>`:""}
   <label class="cb" style="display:flex;align-items:center;gap:8px;margin-top:8px"><input type="checkbox" style="width:auto;min-height:0" id="osNoEmail" ${OS.noEmail?"checked":""}> Also add places that end up with no email (name, address and phone, for calling)</label>
   <div class="btns" style="align-items:end;margin-top:8px"><label style="flex:1 1 360px">Put the new leads in<select id="osInto"><option value="">A new Lead Group: ${esc(j.name||"")} Outscraper (today's date)</option>${grps.map(g=>`<option value="${esc(g.id)}" ${OS.into===g.id?"selected":""}>${esc(g.name)} (${n(g.n)} leads)</option>`).join("")}</select></label></div>
   <div class="btns" style="margin-top:10px"><button class="pri" data-osact="enrich" ${s.domains||OS.noEmail?"":"disabled"}>${s.domains?`Look up ${n(lim)} websites, then add the leads`:`Add ${n(adds)} leads to the CRM`}</button><button class="ghost" data-osact="discard">Discard (add nothing)</button></div>`})():""}
  ${st==="review"&&j.mode==="group"?(()=>{const lim=OS.max!==""?Math.min(+OS.max,s.domains):s.domains,gk=[["new","Has its own website, no email yet","Yes, once per website"],["crm","Another lead already has an email at this website","No"],["chain","Chain or shared website (Exxon, BP, Facebook…)","No (head-office inbox)"],["nosite","No website saved","No (nothing to look up)"],["has","Already has an email","No"]];return `<p style="font-size:16px"><b>Step 1 done: ${n(s.leads)} leads in this Lead Group.</b> <span class="mute">Nothing has been changed yet.</span></p>
   <div class="scroll" style="margin:8px 0"><table class="adm"><thead><tr><th>Lead</th><th style="text-align:right">How many</th><th>Email lookup (paid)?</th></tr></thead><tbody>${gk.map(([kk,label,look])=>`<tr><td>${label}</td><td style="text-align:right;white-space:nowrap"><b>${n(s[kk])}</b></td><td class="mute" style="white-space:nowrap">${look}</td></tr>`).join("")}</tbody></table></div>
   <p style="font-size:16px;margin:12px 0"><b>Step 2:</b> ${s.domains?`look up emails for <b>${n(lim)} website${lim===1?"":"s"}</b> (about <b>${osMoney(osTier(+(((c.costs||{}).last30||{}).domains)||0,lim))}</b>), then save them on those leads.`:`there are no websites to look up in this group, so there is nothing to pay for.${s.nosite?" Leads with no website saved can't be looked up.":""}`}</p>
   ${(s.shared||[]).length?`<details id="osSharedD" style="margin:8px 0" ${OS.sharedOpen?"open":""}><summary>${s.shared.length} chain or shared websites skipped (tick one to look it up anyway)</summary><div style="max-height:260px;overflow:auto;border:1px solid var(--line);border-radius:10px;padding:6px 10px;margin-top:6px">${s.shared.map(x=>`<label class="cb" style="display:flex;align-items:center;gap:8px;margin:4px 0"><input type="checkbox" style="width:auto;min-height:0" data-osov="${esc(x.domain)}" ${OS.ov.has(x.domain)?"checked":""}> ${esc(x.domain)} <span class="mute" style="font-size:12px">${x.places} place${x.places>1?"s":""}${x.brand?" · brand list":" · shared in this search"}</span></label>`).join("")}</div><button class="ghost sm" style="margin-top:6px" data-osact="review">Update the count</button></details>`:""}
   ${s.domains?`<div class="btns" style="align-items:end;margin-top:8px"><label style="flex:0 0 220px">Look up at most (optional)<input id="osMax" type="number" min="0" value="${esc(OS.max)}" placeholder="all ${n(s.domains)}"></label></div>`:""}
   <div class="btns" style="margin-top:10px">${s.domains?`<button class="pri" data-osact="enrich">Look up ${n(lim)} websites, save the emails on the leads</button>`:""}<button class="ghost" data-osact="discard">${s.domains?"Cancel (change nothing)":"Close"}</button></div>`})():""}
  ${st==="done"&&j.result&&j.mode==="group"?`<p>✓ Emails saved on <b>${n(j.result.updated)}</b> leads · <b>${n(j.result.unique)}</b> with an email no other lead has · emails found for ${n(j.found)} websites.</p>${(j.result.groups||[]).length?`<p>New Lead Group:</p><ul>${j.result.groups.map(g=>`<li><b>${esc(g.name)}</b> (${n(g.n)} leads)</li>`).join("")}</ul><p class="mute" style="font-size:13px">Add it to a blast, or pick it from the Lead Group list on the Leads screen.</p>`:""}<div class="btns"><a class="ebtn" href="#leads">Go to Leads</a><button class="ghost" data-osact="discard">Clear</button></div>`:""}
  ${st==="done"&&j.result&&j.mode!=="group"?`<p>✓ Added <b>${n(j.result.leads)}</b> leads · <b>${n(j.result.unique)}</b> with an email no other lead has · emails found for ${n(j.found)} websites.</p>
   <p>Lead Groups:</p><ul>${(j.result.groups||[]).map(g=>`<li><b>${esc(g.name)}</b> (${g.added!=null?`${n(g.added)} added, ${n(g.n)} leads now`:`${n(g.n)} leads`})</li>`).join("")}</ul><p class="mute" style="font-size:13px">Pick them from the Lead Group list on the Leads screen, or add the "unique emails" one to a blast.</p><div class="btns"><a class="ebtn" href="#leads">Go to Leads</a><button class="ghost" data-osact="discard">Clear</button></div>`:""}
  ${(j.log||[]).length?`<details id="osLogD" style="margin-top:10px" ${OS.logOpen?"open":""}><summary>Log</summary>${st==="review"&&j.search_id?`<p style="margin:6px 0"><button class="ghost sm" data-osact="refetch" title="Free for about 2 hours after the search finished">Read this search from Outscraper again</button></p>`:""}<div style="max-height:220px;overflow:auto;font-size:13px">${j.log.map(x=>`<div style="padding:3px 0;border-bottom:1px solid var(--line)">${esc(x)}</div>`).join("")}</div></details>`:""}
 </section>`:""}
 ${c?`<section class="box"><details ${OS.showCfg?"open":""} id="osCfgD"><summary><b>Chains and shared sites</b> <span class="mute">(${c.chains.length} domains never looked up)</span></summary>
  <p class="mute" style="font-size:13px">Websites shared by many unrelated places: a lookup on these returns a brand's head office or a platform, never the owner. A domain used by ${c.shared_at} or more places in one search is skipped too.</p>
  <form id="osCfg"><label>Domains (one per line)<textarea id="osChains" rows="8">${esc(c.chains.join("\n"))}</textarea></label>
  <div class="btns" style="align-items:end"><label style="flex:0 0 200px">Skip a domain shared by<input id="osShared" type="number" min="2" value="${esc(c.shared_at)}"></label><label style="flex:0 0 220px">Estimated $ per 1,000 lookups<input id="osRate" type="number" step="0.01" min="0" value="${esc(c.rate)}"></label><button class="pri">Save</button><button type="button" class="ghost" data-osreset>Reset the list</button></div></form></details></section>
 ${(c.history||[]).length?`<section class="box"><h3>Outscraper costs</h3>${(()=>{const t=(c.costs||{}).last30||{};return `<p style="font-size:16px">Last 30 days: <b>${n(t.places)}</b> places searched (${n(t.free_places_left)} of 500 free left) · <b>${n(t.domains)}</b> websites looked up (${n(t.free_domains_left)} of 500 free left) · about <b>${osMoney(t.cost)}</b></p><p class="mute" style="font-size:13px">Estimated from Outscraper's prices: the first 500 places and 500 websites each 30 days are free, then $3 per 1,000 (after 100,000, $1). Outscraper charges for every place a search returns, including ones already in the CRM. The exact bill, including anything run in Outscraper's own app, is on app.outscraper.com under Billing.</p>`})()}
  <h3 style="margin-top:14px">Past searches</h3><div class="scroll"><table class="adm"><thead><tr><th>When</th><th>Name</th><th style="text-align:right">Places</th><th style="text-align:right">Search cost</th><th style="text-align:right">Websites looked up</th><th style="text-align:right">Lookup cost</th><th style="text-align:right">Total</th><th style="text-align:right">Leads added</th><th style="text-align:right">Unique emails</th></tr></thead><tbody>${c.history.map(h=>{const k=((c.costs||{}).by_at||{})[h.at]||{};return `<tr><td>${dt(h.at)}</td><td>${esc(h.name)}</td><td style="text-align:right">${h.kind==="group"?"–":n(h.places)}</td><td style="text-align:right">${osMoney(k.search_cost)}</td><td style="text-align:right">${n(h.domains)}</td><td style="text-align:right">${osMoney(k.lookup_cost)}</td><td style="text-align:right"><b>${osMoney(k.cost)}</b></td><td style="text-align:right">${n(h.leads)}</td><td style="text-align:right">${n(h.unique)}</td></tr>`}).join("")}</tbody></table></div></section>`:""}`:""}
 </div>`;
 const f=P.querySelector("#osSearch");if(f){f.oninput=()=>{OS.what=$q("#osWhat").value;OS.where=$q("#osWhere").value;OS.limit=+$q("#osLimit").value||500;OS.name=$q("#osName").value;const keep=document.activeElement&&document.activeElement.id,pos=document.activeElement&&document.activeElement.selectionStart;rOutscraper(P);const el=keep&&$q("#"+keep);if(el){el.focus();try{el.setSelectionRange(pos,pos)}catch(e){}}};
  f.onsubmit=async e=>{e.preventDefault();try{OS.job=await osApi("POST","job",{action:"search",queries,limit:OS.limit,name:OS.name.trim()});OS.ov=null;toast("Search sent to Outscraper");osPoll(P)}catch(err){toast(err.message)}}}
 P.querySelector("#osKey").onsubmit=async e=>{e.preventDefault();OS.busy=true;rOutscraper(P);try{OS.key=await osApi("POST","key",{key:e.target.querySelector("input").value.trim()});toast("Outscraper key works")}catch(err){toast(err.message)}OS.busy=false;rOutscraper(P)};
 const cf=P.querySelector("#osCfg");if(cf)cf.onsubmit=async e=>{e.preventDefault();try{OS.cfg=await osApi("POST","settings",{chains:$q("#osChains").value.split(/[\n,]/),shared_at:$q("#osShared").value,rate:$q("#osRate").value});OS.showCfg=true;toast("Saved");OS.job=await osApi("GET","job")}catch(err){toast(err.message)}rOutscraper(P)};
 const cd=P.querySelector("#osCfgD");if(cd)cd.ontoggle=()=>{OS.showCfg=cd.open};
 const ld=P.querySelector("#osLogD");if(ld)ld.ontoggle=()=>{OS.logOpen=ld.open};
 const sd=P.querySelector("#osSharedD");if(sd)sd.ontoggle=()=>{OS.sharedOpen=sd.open};
 P.onchange=e=>{const t=e.target;if(t.dataset.osov){t.checked?OS.ov.add(t.dataset.osov):OS.ov.delete(t.dataset.osov)}else if(t.id==="osNoEmail"){OS.noEmail=t.checked;rOutscraper(P)}else if(t.id==="osMax"){OS.max=t.value;rOutscraper(P)}else if(t.id==="osGroup"){OS.gid=t.value;rOutscraper(P)}else if(t.id==="osInto"){OS.into=t.value}};
 P.onclick=async e=>{const t=e.target.closest("button");if(!t)return;
  if(t.dataset.osforget!==undefined){if(!confirm("Forget the saved Outscraper API key?"))return;try{OS.key=await osApi("DELETE","key");toast("Key forgotten")}catch(err){toast(err.message)}rOutscraper(P);return}
  if(t.dataset.osreset!==undefined){if(!confirm("Put the chain list back to the built-in one? Domains you added are removed."))return;try{OS.cfg=await osApi("POST","settings",{chains_reset:true});OS.showCfg=true;OS.job=await osApi("GET","job")}catch(err){toast(err.message)}rOutscraper(P);return}
  const a=t.dataset.osact;if(!a)return;
  if(a==="stop"&&!confirm("Stop waiting for Outscraper? If it already started the request, it may still finish (and bill) on its side."))return;
  if(a==="discard"&&OS.job&&OS.job.state==="review"&&!confirm("Discard this search? Its places aren't added and you'd pay for the search again to get them back."))return;
  if(a==="enrich"){const s=OS.job.summary||{},m=OS.max!==""?Math.min(+OS.max,s.domains):s.domains;if(m&&!confirm(`Look up ${m.toLocaleString()} websites at Outscraper (about $${(m*(+s.rate||0)/1000).toFixed(2)})${OS.job.mode==="group"?" and save the emails on the leads":" and add the leads"}?`))return}
  t.disabled=true;try{OS.job=await osApi("POST","job",{action:a,view_id:OS.gid,into:OS.into,overrides:OS.ov?[...OS.ov]:[],max_domains:OS.max,with_no_email:OS.noEmail});if(a==="discard"){OS.ov=null;OS.max=""}if(a==="group")OS.ov=null;if(a==="enrich"||a==="resume"||a==="refetch")toast("Working on it");if(a==="review")toast("Count updated")}catch(err){toast(err.message)}
  rOutscraper(P);osPoll(P)};
 if(OS.key===null){OS.key=false;osApi("GET","key").then(x=>{OS.key=x;rOutscraper(P)}).catch(()=>{})}
 if(!OS.cfg){osApi("GET","settings").then(x=>{OS.cfg=x;if(document.body.contains(P))rOutscraper(P)}).catch(()=>{})}
 if(!OS.job)osPoll(P);
}
function osTier(before,n){let c=0,lo=0;for(const[top,pr]of[[500,0],[100000,3],[Infinity,1]]){const a=Math.max(before,lo),b=Math.min(before+n,top);if(b>a)c+=(b-a)*pr/1000;lo=top}return c}
function osMoney(x){return "$"+(+x||0).toFixed(2)}
async function osPoll(P){clearTimeout(OS.timer);try{const prev=OS.job&&OS.job.state;OS.job=await osApi("GET","job");if(prev&&prev!=="done"&&OS.job.state==="done"){OS.cfg=null;OS.into="";toast("Outscraper leads added");C.render&&setTimeout(()=>location.reload(),2500)}}catch(e){return}
 if(S.tab!=="outscraper"||!document.body.contains(P))return;
 const a=document.activeElement;if(!(a&&P.contains(a)&&/INPUT|TEXTAREA/.test(a.tagName)))rOutscraper(P);
 if(OS.job&&OS.job.running)OS.timer=setTimeout(()=>osPoll(P),3000)}
function rData(P){
 if(!S.tables){P.innerHTML=`<p class="mute">Loading…</p>`;load("tables",async()=>{S.tables=await api("GET","/api/admin/tables")});return}
 if(S.tables.error){P.innerHTML=esc(S.tables.error);return}
 if(!S.tkey&&S.tables.length){S.tkey=S.tables[0].key;loadTable()}
 const groups=[...new Set(S.tables.map(t=>t.group))];
 const t=S.table;
 P.innerHTML=`<div class="adm-data"><nav class="adm-tl" aria-label="Tables">${groups.map(g=>`<h4>${esc(g)}</h4>${S.tables.filter(x=>x.group===g).map(x=>`<button data-tbl="${x.key}" aria-current="${S.tkey===x.key}"><span>${esc(x.label)}</span><small>${x.count.toLocaleString()}</small></button>`).join("")}`).join("")}</nav>
 <section class="box">${!t?`<p class="mute">Loading…</p>`:t.error?esc(t.error):`<div class="adm-bar"><h3 style="margin:0">${esc(t.label)}</h3><span class="sp"></span>
 <input type="search" id="tblQ" placeholder="Search" value="${esc(S.tq)}">${t.filters.map(f=>`<select data-tfil="${esc(f.k)}"><option value="">${esc(f.n)}: any</option>${f.choices.map(([v,n])=>`<option value="${esc(v)}" ${S.tf[f.k]===v?"selected":""}>${esc(n)}</option>`).join("")}</select>`).join("")}<button class="ghost sm" data-tcsv>Export CSV</button></div>
 <div class="scroll"><table class="adm"><thead><tr><th>#</th>${t.cols.map(c=>`<th>${esc(c.n)}</th>`).join("")}</tr></thead><tbody>${t.rows.map(r=>`<tr class="r" data-row="${r.id}"><td class="mute">${r.id}</td>${t.cols.map(c=>`<td>${cell(r.cells[c.k])}</td>`).join("")}</tr>`).join("")||`<tr><td colspan="${t.cols.length+1}" class="empty">Nothing here.</td></tr>`}</tbody></table></div>${pager(t,"tbl")}`}</section></div>`;
}
const cell=v=>v===null||v===undefined?"":typeof v==="boolean"?(v?"✓":"–"):typeof v==="object"&&v.label!==undefined?esc(v.label):typeof v==="object"?esc(JSON.stringify(v).slice(0,80)):/^\d{4}-\d\d-\d\dT/.test(String(v))?dt(v):esc(String(v).slice(0,120));
async function loadTable(off){
 const p=new URLSearchParams({offset:off||0});if(S.tq)p.set("q",S.tq);Object.entries(S.tf).forEach(([k,v])=>{if(v)p.set("f."+k,v)});
 try{S.table=await api("GET",`/api/admin/tables/${S.tkey}?`+p)}catch(e){S.table={error:e.message}}rerender()}
async function openRow(id){
 if(S.tkey==="records"){const r=S.table.rows.find(x=>x.id===+id);const m=String(r&&r.label||"").match(/^(\w+)\/(\S+)/);if(m)return openRaw(m[1],m[2])}
 openM("Loading…","<p class='mute'>Loading…</p>");
 let r;try{r=await api("GET",`/api/admin/tables/${S.tkey}/${id}`)}catch(e){$q("#admBody").innerHTML=esc(e.message);return}
 $q("#admTitle").textContent=r.label||("#"+r.id);
 const inp=f=>{const v=r.values[f.k],dis=f.edit?"":" disabled";
  if(f.kind==="bool")return `<label class="cb"><input type="checkbox" data-fk="${f.k}" ${v?"checked":""}${dis}> ${esc(f.n)}</label>`;
  if(f.choices)return `<label>${esc(f.n)}<select data-fk="${f.k}"${dis}>${f.choices.map(([a,b])=>`<option value="${esc(a)}" ${String(v)===a?"selected":""}>${esc(b)}</option>`).join("")}</select></label>`;
  if(f.kind==="json")return `<label>${esc(f.n)}<textarea data-fk="${f.k}" data-json${dis}>${esc(JSON.stringify(v,null,2))}</textarea></label>`;
  if(f.kind==="fk")return `<label>${esc(f.n)}<input value="${esc(v?v.label+" (#"+v.id+")":"")}" disabled></label>`;
  if(f.kind==="datetime")return `<label>${esc(f.n)}<input type="datetime-local" data-fk="${f.k}" value="${v?esc(new Date(new Date(v)-new Date().getTimezoneOffset()*6e4).toISOString().slice(0,16)):""}"${dis}></label>`;
  if(f.kind==="text")return `<label>${esc(f.n)}<textarea data-fk="${f.k}" style="font-family:inherit"${dis}>${esc(v??"")}</textarea></label>`;
  return `<label>${esc(f.n)}<input ${f.kind==="number"?'type="number" step="any"':""} data-fk="${f.k}" value="${esc(v??"")}"${dis}></label>`};
 const any=r.fields.some(f=>f.edit);
 $q("#admBody").innerHTML=`<form class="adm-form" id="rowForm" data-id="${r.id}">${r.fields.map(f=>inp(f)+(f.help&&f.edit?`<span class="help">${esc(f.help)}</span>`:"")).join("")}
 <div class="btns">${any?`<button class="pri">Save</button>`:`<span class="mute">Read only here.</span>`}${r.canDelete?`<button type="button" class="danger" data-rowdel="${r.id}">Delete</button>`:""}</div></form>`;
}
async function openRaw(col,rid){
 openM(`${col} / ${rid}`,"<p class='mute'>Loading…</p>");
 let r;try{r=await api("GET",`/api/admin/records/${encodeURIComponent(col)}/${encodeURIComponent(rid)}`)}catch(e){$q("#admBody").innerHTML=esc(e.message);return}
 $q("#admBody").innerHTML=`<p class="mute">Created ${dt(r.created_at)}${r.created_by?" by "+esc(r.created_by):""} · Changed ${dt(r.updated_at)}</p>
 <form id="rawForm" data-rcol="${esc(col)}" data-rid="${esc(rid)}"><textarea class="adm-json" spellcheck="false">${esc(JSON.stringify(r.data,null,2))}</textarea>
 <div class="btns" style="margin-top:8px"><button class="pri">Save record</button><button type="button" class="danger" data-rawdel>Delete record</button>${col==="leads"?`<a class="ebtn" href="${C.leadHref(rid)}" data-admclose>Open lead</a>`:""}</div></form>
 ${r.history.length?`<h3 style="margin-top:16px">History</h3><table class="adm">${r.history.map(h=>`<tr class="r" data-aud="${h.id}"><td>${dt(h.at)}</td><td>${esc(h.user||"System")}</td><td>${esc(h.action)}</td></tr>`).join("")}</table>`:""}`;
}

/* ---------- settings ---------- */
function rSettings(P){
 if(!S.cfg){P.innerHTML=`<p class="mute">Loading…</p>`;load("cfg",async()=>{S.cfg=await api("GET","/api/config/main")});return}
 P.innerHTML=`<div class="set"><section class="box"><h3>Pipeline, fields and access</h3><p class="mute">Stages, custom fields, who can see and edit each field: use the Settings page.</p><a class="ebtn" href="#settings">Open Settings</a>
 <h3 style="margin-top:18px">Email</h3><p class="mute">Company name, mailing address and footer for bulk email, mailboxes and campaigns.</p><a class="ebtn" href="#email/accounts">Email accounts & settings</a> <a class="ebtn" href="#email/accounts" onclick="try{sessionStorage.setItem('crmninja.goSig','1')}catch(e){}" title="A signature for each user and each address they send from">Signatures for each user</a>
 <h3 style="margin-top:18px">Phone & dialer</h3><p class="mute">Providers, numbers, calling hours and the Do Not Call list.</p><a class="ebtn" href="#admin/phone">Phone setup</a> <a class="ebtn" href="#dialer/campaigns">Dialer campaigns</a></section>
 <section class="box"><h3>Raw settings (advanced)</h3><p class="mute">Everything the Settings page saves, as JSON. Mistakes here can hide fields or stages; every save is in the audit log and can be restored.</p>
 <form id="cfgForm"><textarea class="adm-json" spellcheck="false" style="min-height:40vh">${esc(JSON.stringify(S.cfg.data||{},null,2))}</textarea><div class="btns" style="margin-top:8px"><button class="pri">Save raw settings</button></div></form></section></div>`;
}

/* ---------- shared ---------- */
async function load(k,fn){if(S.busy[k])return;S.busy[k]=1;try{await fn()}catch(e){({ov:()=>S.ov={error:e.message},ph:()=>S.ph={error:e.message},tables:()=>S.tables={error:e.message},cfg:()=>S.cfg={data:{},error:e.message},ai:()=>S.ai={error:e.message}}[k]||(()=>{}))()}S.busy[k]=0;rerender()}
const reloadPh=async()=>{try{S.ph=await api("GET","/api/phone/admin")}catch(e){}rerender();if(window.PhoneUI&&PhoneUI.refresh)PhoneUI.refresh()};

function bind(r){
 if(r._b)return;r._b=1;
 r.addEventListener("click",async e=>{const t=e.target;
  if(t.closest("[data-ovr]")){S.ov=null;rerender();return}
  const tb=t.closest("[data-tbl]");if(tb){S.tkey=tb.dataset.tbl;S.tq="";S.tf={};S.table=null;loadTable();rerender();return}
  const rw=t.closest("tr[data-row]");if(rw){openRow(rw.dataset.row);return}
  const au=t.closest("tr[data-aud]");if(au){openAudit(au.dataset.aud);return}
  const pg=t.closest("[data-pg]");if(pg){const o=+pg.dataset.off;if(pg.dataset.pg==="aud")loadAudit(o);else loadTable(o);return}
  if(t.closest("[data-tcsv]")){exportCsv();return}
  if(t.closest("[data-padd]")){S.newKind="twilio";openM("Add a phone provider",providerForm(null));return}
  const pe=t.closest("[data-pedit]");if(pe){openM("Edit provider",providerForm(S.ph.providers.find(p=>p.id===+pe.dataset.pedit)));return}
  const pa=t.closest("[data-pact]");if(pa){pa.disabled=true;const old=pa.textContent;pa.textContent="Working…";
   try{const x=await api("POST",`/api/phone/providers/${pa.dataset.pid}/${pa.dataset.pact}`,{route:true});toast(x.message||"Done")}catch(err){toast(err.message)}pa.disabled=false;pa.textContent=old;reloadPh();return}
  const pd=t.closest("[data-pdef]");if(pd){try{await api("PATCH","/api/phone/providers/"+pd.dataset.pdef,{isDefault:true});toast("Default provider changed")}catch(err){toast(err.message)}reloadPh();return}
  const pdel=t.closest("[data-pdel]");if(pdel){const p=S.ph.providers.find(x=>x.id===+pdel.dataset.pdel);if(!confirm(`Remove ${p.name}? Its numbers are removed from the CRM too (nothing changes at ${p.kindLabel}).`))return;try{await api("DELETE","/api/phone/providers/"+p.id);toast("Removed")}catch(err){toast(err.message)}reloadPh();return}
  const pb=t.closest("[data-pbuy]");if(pb){S.buyP=+pb.dataset.pbuy;S.search=null;openM("Buy a phone number",buyHtml());return}
  const nr=t.closest("[data-nroute]");if(nr){try{await api("PATCH","/api/phone/numbers/"+nr.dataset.nroute,{route:true});toast("Calls and texts now come to the CRM")}catch(err){toast(err.message)}reloadPh();return}
  const ns=t.closest("[data-nsave]");if(ns){const tr=ns.closest("tr");const v=k=>tr.querySelector(`[data-nf="${k}"]`);
   const body={label:v("label").value,owner:v("owner").value,voice:v("voice").checked,sms:v("sms").checked,dialer:v("dialer").checked,voicemail:v("voicemail").value==="1",forwardTo:v("forwardTo").value,ringUsers:$$("[data-nring]:checked",tr).map(x=>x.value)};
   try{await api("PATCH","/api/phone/numbers/"+ns.dataset.nsave,body);toast("Number saved")}catch(err){toast(err.message)}reloadPh();return}
  const nd=t.closest("[data-ndel]");if(nd){if(!confirm("Remove this number from the CRM? It stays in your provider account."))return;try{await api("DELETE","/api/phone/numbers/"+nd.dataset.ndel);toast("Removed")}catch(err){toast(err.message)}reloadPh();return}
  if(t.closest("[data-dncload]")){loadDnc();return}
  const at=t.closest("[data-aitest]");if(at){at.disabled=true;const old=at.textContent;at.textContent="Testing…";
   try{const x=await api("POST","/api/ai/settings/test/"+at.dataset.aitest);toast(x.message||"Connected")}catch(err){toast(err.message)}at.disabled=false;at.textContent=old;reloadAI();return}
  if(t.closest("[data-kbpick]")){$q("[data-kbfile]").click();return}
  if(t.closest("[data-kbadd]")){const R=$q("#kbRows");R.insertAdjacentHTML("beforeend",kbRow());R.lastElementChild.querySelector("input").focus();return}
  if(t.closest("[data-kbdel]")){const r=t.closest(".kb-row");if((r.querySelector(".kb-text").value.trim())&&!confirm("Remove this entry? It's gone once you save."))return;r.remove();if(!$q("#kbRows .kb-row"))$q("#kbRows").insertAdjacentHTML("beforeend",kbRow());return}
  if(t.closest("[data-aivref]")){S.voices=null;$q("#aiVoices").innerHTML=voicesHtml();loadVoices(true);return}
  const ap=t.closest("[data-aiplay]");if(ap){playVoice(ap.dataset.aiplay,ap);return}
  if(t.closest("[data-aipractice]")){const dv=S.ai&&S.ai.defaultVoice||{};aipPractice({voice:dv.id,voiceName:dv.name});return}
  if(t.closest("[data-aicallsref]")){S.aiCalls=null;loadAICalls();return}
  const acv=t.closest("[data-aicall]");if(acv){aipShow(+acv.dataset.aicall);return}
  const ad=t.closest("[data-aidef]");if(ad){try{const x=await api("POST","/api/ai/voices/default",{id:ad.dataset.aidef,name:ad.dataset.ainame});S.ai.defaultVoice=x.defaultVoice;toast(`${x.defaultVoice.name} is the default voice`)}catch(err){toast(err.message)}rerender();return}
  const ac=t.closest("[data-aiclear]");if(ac){const k=ac.dataset.aiclear,n=(AI_INFO[k]||[k])[0];if(!confirm(`Remove the ${n} API key? AI calls that need ${n} stop working until you add a key again.`))return;
   try{await api("POST","/api/ai/settings",{["clear"+k[0].toUpperCase()+k.slice(1)]:true});toast(`${n} key removed`);if(k===(S.ai.speechProvider||"mistral"))S.voices=null}catch(err){toast(err.message)}reloadAI();return}
  const dd=t.closest("[data-dncdel]");if(dd){if(!confirm("Take this number off the Do Not Call list?"))return;try{await api("DELETE","/api/phone/dnc",{ids:[+dd.dataset.dncdel]});toast("Removed")}catch(err){toast(err.message)}loadDnc();return}
 });
 r.addEventListener("change",e=>{const t=e.target;
  if(t.name==="speechProvider"&&t.closest("#aiSpeech")){api("POST","/api/ai/settings",{speechProvider:t.value}).then(x=>{S.ai=x;S.voices=null;toast(`AI calls now use ${x.speechName}`)}).catch(err=>toast(err.message)).finally(rerender);return}
  if(t.matches("[data-kbfile]")){const file=t.files&&t.files[0];t.value="";if(!file)return;if(file.size>200000){toast("That file is too big. Paste the important parts instead.");return}
   file.text().then(txt=>{const R=$q("#kbRows"),blank=[...R.querySelectorAll(".kb-row")].find(x=>!x.querySelector(".kb-text").value.trim()&&!x.querySelector(".kb-title").value.trim());
    if(blank)blank.remove();R.insertAdjacentHTML("beforeend",kbRow({title:file.name.replace(/\.[^.]+$/,""),text:txt.trim()}));toast("Added. Check it, then Save training.")});return}
  if(t.id==="tblQ"){S.tq=t.value.trim();loadTable();return}
  if(t.dataset.tfil){S.tf[t.dataset.tfil]=t.value;loadTable();return}
  if(t.dataset.dncfile!==undefined&&t.files[0]){t.files[0].text().then(x=>{$q("#dncImp textarea").value=x})}
 });
 r.addEventListener("keydown",e=>{if(e.key==="Enter"&&e.target.id==="dncQ"){e.preventDefault();loadDnc()}});
 r.addEventListener("submit",async e=>{const f=e.target;
  if(f.id==="audF"){e.preventDefault();S.af=Object.fromEntries(new FormData(f));loadAudit();return}
  if(f.id==="phSet"){e.preventDefault();const fd=new FormData(f),body={};
   ["recording_notice","voicemail_greeting","default_country","hours_start","hours_end","sms_opt_out_text"].forEach(k=>body[k]=fd.get(k));["ring_secs","sms_per_minute"].forEach(k=>body[k]=+fd.get(k));
   ["record_calls","calling_hours","dnc_check","line_lookup"].forEach(k=>body[k]=!!fd.get(k));body.default_country=String(body.default_country||"US").toUpperCase();
   try{await api("PATCH","/api/phone/settings",body);toast("Calling settings saved")}catch(err){toast(err.message)}reloadPh();return}
  if(f.id==="aiForm"){e.preventDefault();const fd=new FormData(f),body={};Object.keys(AI_INFO).forEach(k=>{const v=String(fd.get(k+"Key")||"").trim();if(v)body[k+"Key"]=v});
   if(!Object.keys(body).length){toast("Paste a key to save it.");return}
   try{S.ai=await api("POST","/api/ai/settings",body);toast("AI keys saved");f.reset();if(body[(S.ai.speechProvider||"mistral")+"Key"]){S.voices=null}}catch(err){toast(err.message)}rerender();return}
  if(f.id==="aiTry"){e.preventDefault();const to=String(new FormData(f).get("to")||"").trim();if(!to){toast("Enter the phone number to call");return}localStorage.setItem("crm.aiSetupPhone",to);
   if(!confirm(`The AI will call ${to} now. Calls cost money at Twilio, ${S.ai.speechName||"Mistral"} and Anthropic. Go ahead?`))return;const dv=S.ai.defaultVoice||{};aipTestCall({to,voiceId:dv.id||"",voiceName:dv.name||""});return}
  if(f.id==="aiTrain"){e.preventDefault();const fd=new FormData(f);
   const knowledge=[...f.querySelectorAll(".kb-row")].map(r=>({title:r.querySelector(".kb-title").value.trim(),text:r.querySelector(".kb-text").value.trim()})).filter(k=>k.title||k.text);
   if(knowledge.some(k=>!k.text)){toast("An entry has a title but no text");return}
   try{S.ai=await api("POST","/api/ai/settings",{instructions:String(fd.get("instructions")||""),knowledge,responseSpeed:fd.get("responseSpeed"),interruptions:fd.get("interruptions"),replyLength:fd.get("replyLength")});toast("Training saved")}catch(err){toast(err.message);return}rerender();return}
  if(f.id==="aiDisc"){e.preventDefault();const fd=new FormData(f);try{S.ai=await api("POST","/api/ai/settings",{disclosureOn:!!fd.get("disclosureOn"),disclosureText:String(fd.get("disclosureText")||"").trim()});toast("Disclosure saved")}catch(err){toast(err.message)}rerender();return}
  if(f.id==="dncAdd"){e.preventDefault();const fd=Object.fromEntries(new FormData(f));try{await api("POST","/api/phone/dnc",fd);toast("Added to Do Not Call");f.reset()}catch(err){toast(err.message)}reloadPh();if(S.dnc)loadDnc();return}
  if(f.id==="dncImp"){e.preventDefault();try{const x=await api("POST","/api/phone/dnc",{csv:f.querySelector("textarea").value});toast(`Added ${x.added} number${x.added===1?"":"s"}`);f.reset()}catch(err){toast(err.message)}reloadPh();return}
  if(f.id==="cfgForm"){e.preventDefault();let data;try{data=JSON.parse(f.querySelector("textarea").value)}catch(err){toast("That isn't valid JSON: "+err.message);return}
   if(!confirm("Save these raw settings for everyone?"))return;try{await api("PUT","/api/config/main",{data});toast("Settings saved");S.cfg=null}catch(err){toast(err.message)}rerender();return}
 });
}
async function loadDnc(){const q=($q("#dncQ")||{}).value||"";S.dncQ=q;try{S.dnc=await api("GET","/api/phone/dnc?q="+encodeURIComponent(q))}catch(e){S.dnc={rows:[],total:0}}const el=$q("#dncList");if(el)el.innerHTML=dncTable()}
function buyHtml(){const s=S.search;return `<form class="adm-bar" id="buyF"><input name="area" placeholder="Area code, e.g. 415" inputmode="numeric" maxlength="3" style="width:150px"><input name="contains" placeholder="Contains digits (optional)" style="width:200px"><select name="country"><option>US</option><option>CA</option></select><button class="pri">Search</button></form>
 <div id="buyR">${!s?`<p class="mute">Numbers usually cost about $1.15 a month at Twilio, plus calls and texts.</p>`:s.length?`<table class="adm"><tbody>${s.map(n=>`<tr><td><b>${esc(n.number)}</b></td><td>${esc([n.locality,n.region].filter(Boolean).join(", "))}</td><td style="text-align:right"><button class="pri sm" data-buy="${esc(n.number)}">Buy</button></td></tr>`).join("")}</tbody></table>`:`<p class="empty">No numbers found. Try another area code.</p>`}</div>`}
ov.addEventListener("click",async e=>{const t=e.target;
 const k=t.closest("button[data-kind]");if(k){S.newKind=k.dataset.kind;$q("#admBody").innerHTML=providerForm(null);return}
 const b=t.closest("[data-buy]");if(b){if(!confirm(`Buy ${b.dataset.buy}? Your provider will charge you for it every month.`))return;b.disabled=true;b.textContent="Buying…";
  try{await api("POST",`/api/phone/providers/${S.buyP}/buy`,{number:b.dataset.buy});toast(`Bought ${b.dataset.buy}`);closeM();reloadPh()}catch(err){toast(err.message);b.disabled=false;b.textContent="Buy"}return}
 if(t.closest("[data-admrestore]")){if(!confirm("Put this back the way it was before this change? The current version is kept in the audit log."))return;
  try{await api("POST",`/api/admin/audit/${t.closest("[data-admrestore]").dataset.admrestore}/restore`);toast("Restored");closeM();S.audit=null;rerender()}catch(err){toast(err.message)}return}
 const raw=t.closest("[data-raw]");if(raw){const [c,i]=raw.dataset.raw.split("|");openRaw(c,i);return}
 const au=t.closest("tr[data-aud]");if(au){openAudit(au.dataset.aud);return}
 const rd=t.closest("[data-rowdel]");if(rd){if(!confirm("Delete this for good? This can't be undone."))return;try{await api("DELETE",`/api/admin/tables/${S.tkey}/${rd.dataset.rowdel}`);toast("Deleted");closeM();loadTable(S.table&&S.table.offset)}catch(err){toast(err.message)}return}
 if(t.closest("[data-rawdel]")){const f=$q("#rawForm");if(!confirm("Delete this record for good? It stays in the audit log and can be restored from there."))return;
  try{await api("DELETE",`/api/admin/records/${encodeURIComponent(f.dataset.rcol)}/${encodeURIComponent(f.dataset.rid)}`);toast("Deleted");closeM();loadTable()}catch(err){toast(err.message)}return}
});
ov.addEventListener("submit",async e=>{const f=e.target;e.preventDefault();
 if(f.id==="provForm"){const fd=new FormData(f),body={name:fd.get("name")};if(fd.get("account")!==null)body.account=fd.get("account");if(fd.get("secret"))body.secret=fd.get("secret");
  const btn=f.querySelector("button.pri");btn.disabled=true;btn.textContent="Connecting…";
  try{if(f.dataset.pid){body.cps=+fd.get("cps");body.enabled=!!fd.get("enabled");await api("PATCH","/api/phone/providers/"+f.dataset.pid,body);toast("Saved");closeM()}
   else{body.kind=f.dataset.pkind;body.route=!!fd.get("route");const x=await api("POST","/api/phone/providers",body);if(x.provider.lastError){$q("#provMsg").innerHTML=`<span style="color:#ff8c78">⚠ ${esc(x.provider.lastError)}</span> It was saved; fix the details with Edit, then Test connection.`;btn.disabled=false;btn.textContent="Connect";reloadPh();return}toast(x.message||"Connected");closeM()}}
  catch(err){$q("#provMsg").textContent=err.message;btn.disabled=false;btn.textContent=f.dataset.pid?"Save":"Connect";return}reloadPh();return}
 if(f.id==="buyF"){const fd=Object.fromEntries(new FormData(f));$q("#buyR").innerHTML=`<p class="mute">Searching…</p>`;try{S.search=(await api("POST",`/api/phone/providers/${S.buyP}/search`,fd)).numbers}catch(err){S.search=[];toast(err.message)}$q("#buyR").outerHTML=buyHtml().match(/<div id="buyR">[\s\S]*$/)[0];return}
 if(f.id==="rowForm"){const body={};$$("[data-fk]:not([disabled])",f).forEach(i=>{body[i.dataset.fk]=i.type==="checkbox"?i.checked:i.value});
  try{await api("PATCH",`/api/admin/tables/${S.tkey}/${f.dataset.id}`,body);toast("Saved");closeM();loadTable(S.table&&S.table.offset)}catch(err){toast(err.message)}return}
 if(f.id==="rawForm"){let data;try{data=JSON.parse(f.querySelector("textarea").value)}catch(err){toast("That isn't valid JSON: "+err.message);return}
  try{await api("PUT",`/api/admin/records/${encodeURIComponent(f.dataset.rcol)}/${encodeURIComponent(f.dataset.rid)}`,{data});toast("Record saved");closeM()}catch(err){toast(err.message)}return}
});
async function exportCsv(){const t=S.table;if(!t)return;const all=[];let off=0;
 do{const p=new URLSearchParams({offset:off});if(S.tq)p.set("q",S.tq);Object.entries(S.tf).forEach(([k,v])=>{if(v)p.set("f."+k,v)});const d=await api("GET",`/api/admin/tables/${S.tkey}?`+p);all.push(...d.rows);off+=d.page;if(off>=d.total||off>=20000)break}while(true);
 const q=v=>{v=v&&typeof v==="object"&&v.label!==undefined?v.label:v&&typeof v==="object"?JSON.stringify(v):v??"";return `"${String(v).replace(/"/g,'""')}"`};
 const csv=[["id",...t.cols.map(c=>c.n)].map(q).join(","),...all.map(r=>[r.id,...t.cols.map(c=>r.cells[c.k])].map(q).join(","))].join("\n");
 const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([csv],{type:"text/csv"}));a.download=`${S.tkey}.csv`;a.click()}

window.AdminUI={mount,refresh(){S.ov=S.ph=S.tables=S.audit=S.cfg=S.ai=S.voices=null}};
if(C.view==="admin")C.render();
})();
