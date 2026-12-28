/* CRM Ninja Calendar: appointments (week / day / month / agenda), the appointment editor, meetings on each lead,
   connected Google and Microsoft 365 calendars, and (admins) the Google / Microsoft apps, Calendly and reminders.
   Loaded by index.html in the full (server) version. Uses window.CRM. */
(()=>{
const C=window.CRM,esc=C.esc,toast=C.toast,api=C.api;
const $q=(s,r=document)=>r.querySelector(s),$$=(s,r=document)=>[...r.querySelectorAll(s)];
const DAY=864e5,HOUR_PX=48;
const S={mode:localStorage.getItem("crmninja.calMode")||"week",day:startOfDay(new Date()),who:"me",events:[],accts:null,set:null,root:null,loading:false};
function startOfDay(d){const x=new Date(d);x.setHours(0,0,0,0);return x}
function startOfWeek(d){const x=startOfDay(d);x.setDate(x.getDate()-x.getDay());return x}
function addDays(d,n){const x=new Date(d);x.setDate(x.getDate()+n);return x}
function sameDay(a,b){return a.getFullYear()===b.getFullYear()&&a.getMonth()===b.getMonth()&&a.getDate()===b.getDate()}
const tFmt=d=>d.toLocaleTimeString([],{hour:"numeric",minute:"2-digit"});
const dFmt=(d,o)=>d.toLocaleDateString([],o||{weekday:"short",month:"short",day:"numeric"});
const pad=n=>String(n).padStart(2,"0");
const localInput=d=>`${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
const leadName=id=>{if(C.leadName)return C.leadName(id);const l=(C.leads||[]).find(x=>x.id===id);return l?l.name:""};
/* the leads the page has (in the full version only some: typing in the Lead box searches the server for more) */
const allLeads=()=>C.leads||[];
const SRC={crm:"",google:"Google",microsoft:"Outlook",calendly:"Calendly",ai:"AI agent"};

document.head.insertAdjacentHTML("beforeend",`<style id="cal-css">
.cal-top{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:12px}.cal-top h2{margin:0 8px 0 0;font-size:20px;min-width:200px}
.cal-seg{display:inline-flex;border:1px solid var(--line);border-radius:10px;overflow:hidden}.cal-seg button{border:0;border-radius:0;min-height:34px;background:transparent}.cal-seg button[aria-pressed=true]{background:var(--blue);color:#fff}
.cal-week{display:grid;grid-template-columns:56px repeat(var(--n),1fr);border:1px solid var(--line);border-radius:12px;overflow:hidden;background:var(--panel)}
.cal-head{position:sticky;top:0;z-index:2;background:var(--panel2);padding:6px 4px;text-align:center;font-size:13px;border-bottom:1px solid var(--line);border-left:1px solid var(--line)}.cal-head.today{color:var(--teal);font-weight:800}
.cal-scroll{max-height:calc(100vh - 220px);overflow:auto}
.cal-hours{position:relative}.cal-hours div{height:${HOUR_PX}px;font-size:11px;color:var(--mute);text-align:right;padding-right:6px;transform:translateY(-7px)}
.cal-col{position:relative;border-left:1px solid var(--line);background:repeating-linear-gradient(to bottom,transparent 0,transparent ${HOUR_PX-1}px,var(--line) ${HOUR_PX-1}px,var(--line) ${HOUR_PX}px);cursor:copy}
.cal-ev{position:absolute;left:3px;right:3px;border-radius:7px;padding:3px 6px;font-size:12px;line-height:1.25;overflow:hidden;cursor:pointer;background:var(--blue);color:#fff;border:1px solid rgba(255,255,255,.18)}
.cal-ev.src-google{background:#2f7d4f}.cal-ev.src-microsoft{background:#2864b4}.cal-ev.src-calendly{background:#7a4fd8}.cal-ev.st-done{opacity:.6}.cal-ev.st-no_show{background:#8a3b2c}
.cal-ev b{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.cal-now{position:absolute;left:0;right:0;height:2px;background:var(--red);z-index:1}
.cal-allday{grid-column:2/-1;display:flex;flex-wrap:wrap;gap:4px;padding:4px;border-bottom:1px solid var(--line)}
.cal-month{display:grid;grid-template-columns:repeat(7,1fr);border:1px solid var(--line);border-radius:12px;overflow:hidden}
.cal-month .md{min-height:104px;border-right:1px solid var(--line);border-bottom:1px solid var(--line);padding:4px;background:var(--panel);cursor:copy}.cal-month .md.out{opacity:.5}.cal-month .md.today .n{color:var(--teal);font-weight:800}
.cal-month .n{font-size:12px;color:var(--mute)}.cal-chip{display:block;font-size:12px;border-radius:6px;padding:1px 5px;margin-top:2px;background:var(--blue);color:#fff;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;cursor:pointer}
.cal-chip.src-google{background:#2f7d4f}.cal-chip.src-microsoft{background:#2864b4}.cal-chip.src-calendly{background:#7a4fd8}
.cal-ag .row{display:grid;grid-template-columns:150px 1fr auto;gap:10px;padding:10px;border-bottom:1px solid var(--line);cursor:pointer}.cal-ag .row:hover{background:var(--panel2)}
#cal-ed{position:fixed;inset:0;background:rgba(0,0,0,.45);z-index:70;display:flex;align-items:flex-start;justify-content:center;padding:5vh 12px;overflow:auto}
#cal-ed .box{width:min(620px,100%)}.cal-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}.cal-grid .full{grid-column:1/-1}
.cal-meet{display:flex;gap:8px;align-items:center;padding:6px 0;border-bottom:1px solid var(--line);font-size:14px}.cal-meet:last-child{border:0}
.cal-acct{display:flex;flex-wrap:wrap;gap:10px;align-items:center;padding:10px;border:1px solid var(--line);border-radius:10px;margin:8px 0}
@media(max-width:700px){.cal-grid{grid-template-columns:1fr}.cal-ag .row{grid-template-columns:1fr}}
</style>`);

/* ---------- data ---------- */
function range(){const d=S.day;if(S.mode==="day")return[startOfDay(d),addDays(startOfDay(d),1)];if(S.mode==="week")return[startOfWeek(d),addDays(startOfWeek(d),7)];
 if(S.mode==="month"){const f=new Date(d.getFullYear(),d.getMonth(),1),s=startOfWeek(f);return[s,addDays(s,42)]}return[startOfDay(d),addDays(startOfDay(d),60)]}
async function load(){const[a,b]=range();S.loading=true;try{S.events=(await api("GET",`/api/cal/events?start=${encodeURIComponent(a.toISOString())}&end=${encodeURIComponent(b.toISOString())}&user=${S.who}`)).map(e=>({...e,s:new Date(e.start),e:new Date(e.end)}))}catch(e){toast(e.message);S.events=[]}S.loading=false;draw()}

/* ---------- screen ---------- */
function mount(M){S.root=M;document.body.classList.add("v-calendar");const sub=location.hash.split("/")[1]||"";if(sub.startsWith("settings")){drawSettings();return}
 M.innerHTML=`<div class="cal-top" id="cal-top"></div><div id="cal-body"><p class="mute">Loading…</p></div>`;drawTop();load()}
function title(){const[a,b]=range();if(S.mode==="day")return dFmt(S.day,{weekday:"long",month:"long",day:"numeric"});if(S.mode==="month")return S.day.toLocaleDateString([],{month:"long",year:"numeric"});
 if(S.mode==="week"){const e=addDays(b,-1);return a.getMonth()===e.getMonth()?`${a.toLocaleDateString([],{month:"long"})} ${a.getDate()}–${e.getDate()}`:`${dFmt(a,{month:"short",day:"numeric"})} – ${dFmt(e,{month:"short",day:"numeric"})}`}return"Coming up"}
function drawTop(){const el=$q("#cal-top");if(!el)return;const mgr=C.meInfo&&(C.meInfo.isManager||C.meInfo.isAdmin);
 el.innerHTML=`<h2>${esc(title())}</h2><button class="ghost sm" data-cnav="-1" aria-label="Previous">‹</button><button class="ghost sm" data-cnav="0">Today</button><button class="ghost sm" data-cnav="1" aria-label="Next">›</button>
 <span class="cal-seg" role="group" aria-label="View">${[["day","Day"],["week","Week"],["month","Month"],["agenda","Agenda"]].map(([k,n])=>`<button data-cmode="${k}" aria-pressed="${S.mode===k}">${n}</button>`).join("")}</span>
 ${mgr?`<select data-cwho aria-label="Whose calendar"><option value="me" ${S.who==="me"?"selected":""}>My calendar</option><option value="all" ${S.who==="all"?"selected":""}>Everyone</option>${(C.users||[]).filter(u=>u.id!==C.me).map(u=>`<option value="${esc(u.id)}" ${S.who===String(u.id)?"selected":""}>${esc(u.name)}</option>`).join("")}</select>`:""}
 <span style="flex:1"></span><a class="ebtn ghost" href="#calendar/settings" style="text-decoration:none">⚙ Connected calendars</a><button class="pri" data-cnew>+ Appointment</button>`}
function draw(){drawTop();const B=$q("#cal-body");if(!B)return;if(S.mode==="month")return drawMonth(B);if(S.mode==="agenda")return drawAgenda(B);drawWeek(B)}
function evTitle(e){const who=S.who!=="me"&&e.owner?` · ${C.nm(e.owner)}`:"";return `${esc(e.title)}${who}`}
function drawWeek(B){const[a]=range(),n=S.mode==="day"?1:7,days=[...Array(n)].map((_,i)=>addDays(a,i)),today=new Date();
 const allDay=S.events.filter(e=>e.allDay||e.e-e.s>=DAY);
 B.innerHTML=`<div class="cal-week" style="--n:${n}"><div class="cal-head"></div>${days.map(d=>`<div class="cal-head ${sameDay(d,today)?"today":""}">${dFmt(d)}</div>`).join("")}
 ${allDay.length?`<div class="cal-head" style="font-size:11px">all day</div><div class="cal-allday">${allDay.filter(e=>days.some(d=>e.s<addDays(d,1)&&e.e>d)).map(e=>`<span class="cal-chip src-${e.source}" data-cev="${e.id}">${evTitle(e)}</span>`).join("")}</div>`:""}</div>
 <div class="cal-scroll" id="cal-scroll"><div class="cal-week" style="--n:${n};border-top:0;border-radius:0 0 12px 12px"><div class="cal-hours">${[...Array(24)].map((_,h)=>`<div>${h?tFmt(new Date(2000,0,1,h)):""}</div>`).join("")}</div>
 ${days.map(d=>{const evs=S.events.filter(e=>!e.allDay&&e.e-e.s<DAY&&e.s<addDays(d,1)&&e.e>d).sort((x,y)=>x.s-y.s);const lanes=[];
  const parts=evs.map(e=>{const s=Math.max(0,(e.s-d)/6e4),en=Math.min(1440,(e.e-d)/6e4);let L=lanes.findIndex(x=>x<=s);if(L<0){L=lanes.length;lanes.push(en)}else lanes[L]=en;return{e,s,en,L}});
  const nl=Math.max(1,lanes.length);
  return `<div class="cal-col" data-cday="${d.getTime()}" style="height:${24*HOUR_PX}px">${sameDay(d,today)?`<div class="cal-now" style="top:${(today-d)/6e4/60*HOUR_PX}px"></div>`:""}
  ${parts.map(({e,s,en,L})=>`<div class="cal-ev src-${e.source} st-${e.status}" data-cev="${e.id}" style="top:${s/60*HOUR_PX}px;height:${Math.max(18,(en-s)/60*HOUR_PX-2)}px;left:calc(${L/nl*100}% + 3px);width:calc(${100/nl}% - 6px);right:auto" title="${esc(e.title)}"><b>${evTitle(e)}</b>${tFmt(e.s)}${e.leadId&&leadName(e.leadId)?` · ${esc(leadName(e.leadId))}`:""}${SRC[e.source]?` · ${SRC[e.source]}`:""}</div>`).join("")}</div>`}).join("")}</div></div>`;
 const sc=$q("#cal-scroll");if(sc&&!S.scrolled){sc.scrollTop=7*HOUR_PX;S.scrolled=true}else if(sc)sc.scrollTop=S.scrollTop||7*HOUR_PX;if(sc)sc.onscroll=()=>{S.scrollTop=sc.scrollTop}}
function drawMonth(B){const[a]=range(),m=S.day.getMonth(),today=new Date();
 B.innerHTML=`<div class="cal-month">${["Sun","Mon","Tue","Wed","Thu","Fri","Sat"].map(d=>`<div class="cal-head" style="border-left:0">${d}</div>`).join("")}${[...Array(42)].map((_,i)=>{const d=addDays(a,i),evs=S.events.filter(e=>e.s<addDays(d,1)&&e.e>d);
  return `<div class="md ${d.getMonth()!==m?"out":""} ${sameDay(d,today)?"today":""}" data-cmday="${d.getTime()}"><span class="n">${d.getDate()}</span>${evs.slice(0,4).map(e=>`<span class="cal-chip src-${e.source}" data-cev="${e.id}">${e.allDay?"":tFmt(e.s)+" "}${evTitle(e)}</span>`).join("")}${evs.length>4?`<span class="mute" style="font-size:12px">+${evs.length-4} more</span>`:""}</div>`}).join("")}</div>`}
function drawAgenda(B){const evs=S.events.filter(e=>e.e>=new Date());
 B.innerHTML=`<div class="box cal-ag" style="padding:0">${evs.length?evs.map(e=>`<div class="row" data-cev="${e.id}"><span>${dFmt(e.s)}<br><span class="mute">${e.allDay?"All day":tFmt(e.s)+" – "+tFmt(e.e)}</span></span><span><b>${evTitle(e)}</b>${e.leadId?`<br><a class="lnk" href="${C.leadHref(e.leadId)}">${esc(leadName(e.leadId)||"Lead")}</a>`:""}${e.location?`<br><span class="mute">${esc(e.location)}</span>`:""}</span><span class="mute">${SRC[e.source]||""}${e.status!=="scheduled"?" · "+esc(e.status):""}</span></div>`).join(""):`<p class="empty" style="padding:20px">Nothing booked in the next 60 days.</p>`}</div>`}

/* ---------- editor ---------- */
function editor(e){e=e||{};const isNew=!e.id,s=e.s||e.start&&new Date(e.start)||(()=>{const d=new Date();d.setMinutes(0,0,0);d.setHours(d.getHours()+1);return d})(),en=e.e||e.end&&new Date(e.end)||new Date(+s+30*6e4);
 const mgr=C.meInfo&&(C.meInfo.isManager||C.meInfo.isAdmin),leads=allLeads().slice().sort((a,b)=>(a.name||"").localeCompare(b.name||""));
 const ro=!isNew&&!(e.owner===String(C.me)||mgr);
 document.body.insertAdjacentHTML("beforeend",`<div id="cal-ed" role="dialog" aria-label="${isNew?"New appointment":"Appointment"}"><form class="box" id="cal-form">
 <div class="btns" style="align-items:center"><h3 style="flex:1;margin:0">${isNew?"New appointment":"Appointment"}${e.source&&SRC[e.source]?` <span class="pill">${SRC[e.source]}</span>`:""}</h3><button type="button" class="ghost sm" data-cclose aria-label="Close">✕</button></div>
 <div class="cal-grid" style="margin-top:10px">
 <label class="full">Title<input name="title" required value="${esc(e.title||"")}" placeholder="Demo call with Acme"></label>
 <label>Starts<input name="start" type="datetime-local" required value="${localInput(s)}"></label>
 <label>Ends<input name="end" type="datetime-local" required value="${localInput(en)}"></label>
 <label class="cb full"><input type="checkbox" name="allDay" ${e.allDay?"checked":""}> All day</label>
 <label class="full">Lead<input name="leadQ" list="cal-leads" value="${esc(e.leadId?leadName(e.leadId):"")}" placeholder="Type a lead's name (optional)" autocomplete="off"><datalist id="cal-leads">${leads.slice(0,3000).map(l=>`<option value="${esc(l.name||"")}"></option>`).join("")}</datalist></label>
 <label>Contact name<input name="contactName" value="${esc(e.contactName||"")}"></label>
 <label>Contact email<input name="contactEmail" type="email" value="${esc(e.contactEmail||"")}"></label>
 <label>Contact phone<input name="contactPhone" type="tel" value="${esc(e.contactPhone||"")}"></label>
 <label>Location<input name="location" value="${esc(e.location||"")}" placeholder="Address or phone"></label>
 <label class="full">Video link<input name="meetUrl" type="url" value="${esc(e.meetUrl||"")}" placeholder="https://meet.google.com/…"></label>
 <label class="full">Notes<textarea name="description" rows="3">${esc(e.description||"")}</textarea></label>
 ${mgr?`<label>Owner<select name="owner">${[{id:C.me,name:"Me"},...(C.users||[]).filter(u=>u.id!==C.me)].map(u=>`<option value="${esc(u.id)}" ${String(e.owner||C.me)===String(u.id)?"selected":""}>${esc(u.name)}</option>`).join("")}</select></label>`:""}
 ${isNew?"":`<label>Status<select name="status">${[["scheduled","Scheduled"],["done","Done"],["no_show","No-show"],["cancelled","Cancelled"]].map(([k,n])=>`<option value="${k}" ${e.status===k?"selected":""}>${n}</option>`).join("")}</select></label>`}
 <label class="cb full"><input type="checkbox" name="remind" ${e.remind!==false?"checked":""}> Send the contact reminders (email and text, as set by your admin)</label>
 </div>
 ${e.synced&&e.synced.length?`<p class="help">On your connected calendar${e.synced.length>1?"s":""} too.</p>`:""}
 <div class="btns" style="margin-top:10px">${ro?"":`<button class="pri">${isNew?"Book it":"Save"}</button>`}${!isNew&&!ro?`<button type="button" class="danger" data-cdel="${e.id}">Delete</button>`:""}${e.leadId?`<a class="ebtn ghost" href="${C.leadHref(e.leadId)}" data-cclose style="text-decoration:none">Open lead</a>`:""}</div>
 </form></div>`);
 const f=$q("#cal-form");f.dataset.id=e.id||"";f.dataset.lead=e.leadId||"";
 if(C.serverLeads){let t=0,seq=0;f.leadQ.addEventListener("input",()=>{const q=f.leadQ.value.trim();if(q.length<2)return;clearTimeout(t);const n=++seq;
  t=setTimeout(()=>C.findLeads(q,30).then(L=>{const d=$q("#cal-leads");if(d&&n===seq)d.innerHTML=L.map(l=>`<option value="${esc(l.name||"")}"></option>`).join("")}).catch(()=>{}),250)})}
 f.leadQ.addEventListener("change",()=>{const l=allLeads().find(x=>(x.name||"")===f.leadQ.value);if(!l)return;f.dataset.lead=l.id;const c=(C.contactsOf(l)||[]).find(c=>c.email||c.phone)||{};
  if(!f.contactName.value)f.contactName.value=c.name||"";if(!f.contactEmail.value)f.contactEmail.value=c.email||"";if(!f.contactPhone.value)f.contactPhone.value=c.phone||"";if(!f.title.value)f.title.value="Meeting with "+(l.name||"")});
 f.start.addEventListener("change",()=>{const a=new Date(f.start.value),old=new Date(localInputBack(f.dataset.prevStart||localInput(s))),b=new Date(f.end.value);if(!isNaN(a)&&!isNaN(b)){f.end.value=localInput(new Date(+a+(b-old)))}f.dataset.prevStart=f.start.value});
 setTimeout(()=>f.title.focus(),30)}
function localInputBack(v){return v}
function closeEd(){const el=$q("#cal-ed");if(el)el.remove()}
async function saveEd(f){const leadQ=f.leadQ.value.trim(),l=leadQ?allLeads().find(x=>(x.name||"")===leadQ):null;
 if(leadQ&&!l){toast("Pick a lead from the list, or clear the Lead box");return}
 const b={title:f.title.value.trim(),start:new Date(f.start.value).toISOString(),end:new Date(f.end.value).toISOString(),allDay:f.allDay.checked,leadId:l?l.id:"",
  contactName:f.contactName.value.trim(),contactEmail:f.contactEmail.value.trim(),contactPhone:f.contactPhone.value.trim(),location:f.location.value.trim(),meetUrl:f.meetUrl.value.trim(),description:f.description.value,remind:f.remind.checked};
 if(f.owner)b.owner=f.owner.value;if(f.status)b.status=f.status.value;
 try{const id=f.dataset.id;await api(id?"PUT":"POST",id?"/api/cal/events/"+id:"/api/cal/events",b);toast(id?"Saved":"Booked");closeEd();if(S.root&&C.view==="calendar")load();if(b.leadId)leadBox(b.leadId)}catch(e){toast(e.message)}}

/* ---------- meetings on a lead ---------- */
async function leadBox(id){const el=$q("#dMeet");if(!el)return;el.dataset.lead=id;let rows=[];try{rows=await api("GET","/api/cal/lead/"+encodeURIComponent(id))}catch(e){el.innerHTML=`<p class="mute">${esc(e.message)}</p>`;return}
 if(el.dataset.lead!==id)return;const now=new Date();
 el.innerHTML=rows.length?rows.map(r=>{const s=new Date(r.start);return `<div class="cal-meet"><span style="flex:1"><b>${esc(r.title)}</b><br><span class="mute">${dFmt(s)} ${r.allDay?"":tFmt(s)}${r.status!=="scheduled"?" · "+esc(r.status.replace("_","-")):s<now?" · past":""}${SRC[r.source]?" · "+SRC[r.source]:""}</span></span><button type="button" class="ghost sm" data-cevopen="${r.id}">Open</button></div>`}).join(""):`<p class="mute" style="margin:6px 0">No meetings yet.</p>`}

/* ---------- connected calendars and settings ---------- */
async function drawSettings(){const M=S.root;M.innerHTML=`<p class="mute">Loading…</p>`;try{S.accts=await api("GET","/api/cal/accounts")}catch(e){M.innerHTML=`<p>${esc(e.message)}</p>`;return}
 if(C.isAdmin){try{S.set=await api("GET","/api/cal/settings")}catch(e){S.set=null}}
 const q=new URLSearchParams(location.hash.split("?")[1]||"");if(q.get("connected"))toast("Calendar connected. Your events come in within a couple of minutes.");if(q.get("error"))toast({expired:"That took too long. Try again.",mismatch:"Sign in as yourself and try again.",denied:"Not connected: access wasn't allowed.",failed:"Couldn't connect. Check the app details in Admin > Calendar."}[q.get("error")]||"Couldn't connect.");
 const A=S.accts,set=S.set;
 M.innerHTML=`<div class="cal-top"><a class="ebtn ghost" href="#calendar" style="text-decoration:none">‹ Calendar</a><h2>Connected calendars</h2></div>
 <section class="box"><p class="help" style="margin-top:0">Connect your Google or Microsoft 365 calendars (as many as you like). Appointments you book here are added to the calendars with “Add CRM appointments” on, and events from calendars with “Show its events” on appear here.</p>
 ${A.accounts.map(a=>`<div class="cal-acct"><b style="flex:1 1 220px">${a.provider==="google"?"🟢":"🔷"} ${esc(a.providerName)}<br><span class="mute" style="font-weight:400">${esc(a.email)}</span></b>
  <label class="cb"><input type="checkbox" data-capush="${a.id}" ${a.push?"checked":""}> Add CRM appointments</label><label class="cb"><input type="checkbox" data-capull="${a.id}" ${a.pull?"checked":""}> Show its events</label>
  <span class="mute" style="font-size:13px">${a.error?`⚠ ${esc(a.error)}`:a.lastSync?"Synced "+new Date(a.lastSync).toLocaleString():"Not synced yet"}</span>
  <button class="ghost sm" data-casync="${a.id}">Sync now</button><button class="ghost sm" data-cadel="${a.id}">Disconnect</button></div>`).join("")||`<p class="mute">No calendars connected.</p>`}
 <div class="btns" style="margin-top:10px"><button class="pri" data-cconn="google" ${A.google?"":"disabled"}>Connect Google Calendar</button><button class="pri" data-cconn="microsoft" ${A.microsoft?"":"disabled"}>Connect Microsoft 365 / Outlook</button></div>
 ${!A.google||!A.microsoft?`<p class="help">${C.isAdmin?"Add the Google and/or Microsoft app details below first.":"Ask an admin to set up "+(!A.google&&!A.microsoft?"Google and Microsoft":!A.google?"Google":"Microsoft")+" calendar connections."}</p>`:""}
 ${A.calendly?`<p class="help">📅 Calendly bookings come in automatically.</p>`:""}</section>
 ${set?settingsForm(set):""}`}
function settingsForm(s){return `<section class="box" style="margin-top:14px"><h3>Admin: calendar apps</h3>
 <form id="cal-set" class="cal-grid">
 <p class="help full" style="margin:0">Google: in Google Cloud Console create an OAuth client (Web application) with the Calendar API on, and add this redirect URI: <code>${esc(s.redirectGoogle)}</code></p>
 <label>Google client ID<input name="googleClientId" value="${esc(s.googleClientId)}"></label><label>Google client secret<input name="googleClientSecret" type="password" placeholder="${s.hasGoogleSecret?"Saved (type to replace)":""}" autocomplete="off"></label>
 <p class="help full" style="margin:0">Microsoft: in Entra ID (Azure) register an app with the Calendars.ReadWrite delegated permission and this redirect URI: <code>${esc(s.redirectMicrosoft)}</code></p>
 <label>Microsoft client ID<input name="msClientId" value="${esc(s.msClientId)}"></label><label>Microsoft client secret<input name="msClientSecret" type="password" placeholder="${s.hasMsSecret?"Saved (type to replace)":""}" autocomplete="off"></label>
 <label>Microsoft tenant<input name="msTenant" value="${esc(s.msTenant)}" placeholder="common"></label><span></span>
 <h3 class="full" style="margin:8px 0 0">Reminders to the contact</h3>
 <label>Email reminders (minutes before)<input name="emailReminders" value="${esc((s.emailReminders||[]).join(", "))}" placeholder="1440, 60"></label>
 <label>Text reminders (minutes before)<input name="smsReminders" value="${esc((s.smsReminders||[]).join(", "))}" placeholder="60"></label>
 <label class="full">Email subject<input name="reminderSubject" value="${esc(s.reminderSubject)}"></label>
 <label class="full">Email<textarea name="reminderEmail" rows="3">${esc(s.reminderEmail)}</textarea></label>
 <label class="full">Text<textarea name="reminderSms" rows="2">${esc(s.reminderSms)}</textarea></label>
 <p class="help full" style="margin:0">Fill-ins: {{first_name}} {{name}} {{title}} {{when}} {{where}} {{owner}}. Emails go from the owner's mailbox, texts from their number. 1440 = one day.</p>
 <div class="full"><button class="pri">Save calendar settings</button></div></form></section>
 <section class="box" style="margin-top:14px"><h3>Calendly</h3>
 ${s.calendly?`<p>✅ Connected. New bookings and cancellations come in as appointments${s.calendlyNewLeads?", and people who aren't leads yet become new leads":""}.</p>${s.calendlyError?`<p class="help">Last problem: ${esc(s.calendlyError)}</p>`:""}
 <div class="btns"><label class="cb"><input type="checkbox" data-clnew ${s.calendlyNewLeads?"checked":""}> Make a lead for new people</label><button class="ghost" data-cldis>Disconnect Calendly</button></div>`:
 `<form id="cal-cly" class="btns"><input name="token" type="password" placeholder="Calendly personal access token" style="flex:1" autocomplete="off" aria-label="Calendly token"><button class="pri">Connect Calendly</button></form><p class="help">In Calendly: Integrations → API and webhooks → Personal access token. Bookings are sent to <code>${esc(s.calendlyHook)}</code> (it must be reachable from the internet).</p>`}</section>`}

/* ---------- events ---------- */
document.addEventListener("click",async e=>{const t=e.target;
 if(t.closest("[data-calbook]")){const l=C.cur;const c=l?((C.contactsOf(l)||[]).find(c=>c.email||c.phone)||{}):{};editor({leadId:l?l.id:"",title:l?"Meeting with "+(l.name||""):"",contactName:c.name||"",contactEmail:c.email||"",contactPhone:c.phone||""});return}
 const op=t.closest("[data-cevopen]");if(op){try{const a=await api("GET","/api/cal/events/"+op.dataset.cevopen);editor(a)}catch(err){toast(err.message)}return}
 if(t.closest("#cal-ed")){if(t.id==="cal-ed"||t.closest("[data-cclose]")){closeEd();return}
  const d=t.closest("[data-cdel]");if(d){if(!confirm("Delete this appointment? It's removed from connected calendars too."))return;try{await api("DELETE","/api/cal/events/"+d.dataset.cdel);closeEd();toast("Deleted");if(C.view==="calendar")load();const m=$q("#dMeet");if(m&&m.dataset.lead)leadBox(m.dataset.lead)}catch(err){toast(err.message)}}return}
 if(C.view!=="calendar"||!S.root||!S.root.contains(t))return;
 const nv=t.closest("[data-cnav]");if(nv){const k=+nv.dataset.cnav;if(!k)S.day=startOfDay(new Date());else if(S.mode==="month")S.day=new Date(S.day.getFullYear(),S.day.getMonth()+k,1);else S.day=addDays(S.day,k*(S.mode==="day"?1:S.mode==="agenda"?60:7));load();return}
 const md=t.closest("[data-cmode]");if(md){S.mode=md.dataset.cmode;localStorage.setItem("crmninja.calMode",S.mode);load();return}
 if(t.closest("[data-cnew]")){editor();return}
 const ev=t.closest("[data-cev]");if(ev){const x=S.events.find(y=>String(y.id)===ev.dataset.cev);if(x)editor(x);return}
 const col=t.closest("[data-cday]");if(col){const r=col.getBoundingClientRect(),mins=Math.floor(((e.clientY-r.top)/HOUR_PX*60)/30)*30,s=new Date(+col.dataset.cday+mins*6e4);editor({s,e:new Date(+s+30*6e4)});return}
 const mday=t.closest("[data-cmday]");if(mday){const s=new Date(+mday.dataset.cmday);s.setHours(10);editor({s,e:new Date(+s+30*6e4)});return}
 const cn=t.closest("[data-cconn]");if(cn){try{const r=await api("GET","/api/cal/connect/"+cn.dataset.cconn);location.href=r.url}catch(err){toast(err.message)}return}
 const cs=t.closest("[data-casync]");if(cs){cs.disabled=true;try{const r=await api("POST","/api/cal/accounts/"+cs.dataset.casync);toast(r.error?r.error:`Synced (${r.count} change${r.count===1?"":"s"})`)}catch(err){toast(err.message)}drawSettings();return}
 const cd=t.closest("[data-cadel]");if(cd){if(!confirm("Disconnect this calendar? Its events stop showing here (nothing is deleted from it)."))return;await api("DELETE","/api/cal/accounts/"+cd.dataset.cadel);drawSettings();return}
 if(t.closest("[data-cldis]")){if(!confirm("Disconnect Calendly? New bookings stop coming in."))return;try{await api("DELETE","/api/cal/calendly")}catch(err){toast(err.message)}drawSettings();return}});
document.addEventListener("change",async e=>{const t=e.target;
 if(t.matches("[data-cwho]")){S.who=t.value;load();return}
 const p=t.closest("[data-capush],[data-capull]");if(p){const id=p.dataset.capush||p.dataset.capull;try{await api("PATCH","/api/cal/accounts/"+id,{[p.dataset.capush?"push":"pull"]:p.checked})}catch(err){toast(err.message)}return}
 if(t.matches("[data-clnew]")){try{await api("PUT","/api/cal/settings",{calendlyNewLeads:t.checked})}catch(err){toast(err.message)}}});
document.addEventListener("submit",async e=>{const f=e.target;
 if(f.id==="cal-form"){e.preventDefault();saveEd(f);return}
 if(f.id==="cal-set"){e.preventDefault();const b=Object.fromEntries(new FormData(f));try{S.set=await api("PUT","/api/cal/settings",b);toast("Saved");drawSettings()}catch(err){toast(err.message)}return}
 if(f.id==="cal-cly"){e.preventDefault();try{const r=await api("POST","/api/cal/calendly",{token:f.token.value.trim()});toast("Calendly connected"+(r.connectedAs?" ("+r.connectedAs+")":""));drawSettings()}catch(err){toast(err.message)}}});
document.addEventListener("keydown",e=>{if(e.key==="Escape"&&$q("#cal-ed"))closeEd()});
window.addEventListener("hashchange",()=>{if(C.view==="calendar"&&S.root&&location.hash.startsWith("#calendar"))mount(S.root)});

window.CalUI={mount,leadBox,book:o=>editor(o)};
})();
