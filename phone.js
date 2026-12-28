/* CRM Ninja Phone & Dialer: browser phone (Twilio), click-to-call, texts, call history with recordings,
   the predictive dialer agent console, campaign setup, live monitor (listen / whisper / barge) and reports.
   Loaded by index.html in the full (server) version. */
(()=>{
const C=window.CRM,esc=C.esc,toast=C.toast,api=C.api;
const $q=(s,r=document)=>r.querySelector(s),$$=(s,r=document)=>[...r.querySelectorAll(s)];
const S={me:null,dev:null,devState:"off",call:null,callRow:null,muted:false,incoming:null,wrap:null,poll:0,lastPoll:null,
 calls:null,cq:{},threads:null,thread:null,tnum:"",tq:"",report:null,rq:{},
 camps:null,camp:null,ctab:"general",aiv:null,queue:null,agent:null,agentT:0,mon:null,monT:0,monitoring:null,startT:0,timer:0};
const DISP=[["Connected","Connected"],["Interested","Interested"],["Not interested","Not interested"],["Left voicemail","Left voicemail"],["No answer","No answer"],["Busy","Busy"],["Wrong number","Wrong number"],["Call back","Call back"]];
const PAUSES=["Break","Lunch","Meeting","Training","Admin work","Other"];
const pretty=n=>{n=String(n||"");const m=n.match(/^\+1(\d{3})(\d{3})(\d{4})$/);return m?`(${m[1]}) ${m[2]}-${m[3]}`:n};
const dur=s=>{s=Math.max(0,Math.round(s||0));const h=Math.floor(s/3600),m=Math.floor(s%3600/60),x=s%60;return h?`${h}:${String(m).padStart(2,"0")}:${String(x).padStart(2,"0")}`:`${m}:${String(x).padStart(2,"0")}`};
const since=d=>d?(Date.now()-new Date(d))/1000:0;
const dt=d=>d?new Date(d).toLocaleString([],{month:"short",day:"numeric",hour:"numeric",minute:"2-digit"}):"";
const areas=()=>(C.meInfo&&C.meInfo.areas)||[];
const can=a=>areas().includes(a);
const leadLink=(id,name)=>id?`<a href="${C.leadHref(id)}" class="lnk">${esc(name||"Open lead")}</a>`:"";
const first=n=>String(n||"").trim().split(/\s+/)[0]||"";

document.head.insertAdjacentHTML("beforeend",`<style id="ph-css">
body.v-phone .stats,body.v-dialer .stats{display:none}
.ph-tabs{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:14px;align-items:center}
.ph-tabs a{color:var(--mute);text-decoration:none;font-weight:700;padding:8px 14px;border-radius:10px;min-height:40px;display:flex;align-items:center;gap:6px}
.ph-tabs a[aria-current=page]{background:var(--panel2);color:var(--ink)}.ph-tabs h2{font-size:24px;margin-right:12px}
.ph-n{font-size:12px;background:var(--yel);color:#0b1433;border-radius:99px;padding:0 7px;font-weight:800}
nav a .ph-n{margin-left:6px}
#ph-dock{position:fixed;right:18px;bottom:18px;z-index:30;display:flex;flex-direction:column;align-items:flex-end;gap:10px}
#qc-bar{position:fixed;left:50%;bottom:14px;transform:translateX(-50%);z-index:60;width:min(1000px,calc(100vw - 100px));background:var(--bg);border:1px solid var(--teal);border-radius:16px;box-shadow:0 14px 44px #000c;padding:10px 12px}
#qc-bar .qc-top{display:flex;gap:8px;align-items:center;flex-wrap:wrap}#qc-bar .qc-who{flex:1;min-width:160px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}#qc-bar .qc-who a{font-weight:700}
#qc-bar .qc-disp{margin-top:8px;display:grid;gap:6px}#qc-bar .qc-btns{display:flex;flex-wrap:wrap;gap:6px}#qc-bar .qc-row{display:flex;gap:6px;align-items:center}#qc-bar .qc-row input[name=notes]{flex:1}
#qc-bar .qc-pa{font-size:13px;margin:0}#qc-bar .sm{min-height:32px}@media(max-width:700px){#qc-bar{width:calc(100vw - 16px);bottom:84px}}
body:has(#qc-bar) main{padding-bottom:170px}
#ph-fab{width:58px;height:58px;border-radius:50%;background:var(--teal);color:#0b1433;font-size:26px;padding:0;box-shadow:0 8px 24px #0008;position:relative}
#ph-fab .ph-n{position:absolute;top:-4px;right:-4px}
#ph-fab.live{background:#7ee08a;animation:phpulse 1.6s infinite}@keyframes phpulse{50%{box-shadow:0 0 0 10px #7ee08a33}}
#ph-panel{width:340px;max-width:calc(100vw - 24px);background:var(--bg);border:1px solid var(--line);border-radius:18px;box-shadow:0 18px 50px #000b;padding:14px;display:none}
#ph-panel.open{display:block}
.ph-st{display:flex;align-items:center;gap:8px;font-size:13px;color:var(--mute);margin-bottom:8px}.ph-dot{width:9px;height:9px;border-radius:50%;background:var(--mute)}.ph-dot.on{background:#7ee08a}.ph-dot.warn{background:var(--yel)}
.ph-num{font:700 24px "Red Hat Display",system-ui,sans-serif;text-align:center;min-height:52px}
.ph-pad{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:8px 0}.ph-pad button{min-height:50px;font-size:20px;background:var(--panel)}.ph-pad button small{display:block;font-size:9px;color:var(--mute);letter-spacing:.1em}
.ph-big{width:100%;min-height:52px;font-size:18px}.ph-go{background:#2fa84f;color:#fff}.ph-end{background:var(--red);color:#fff}
.ph-who{text-align:center;padding:6px 0 10px}.ph-who b{display:block;font:800 20px "Red Hat Display",system-ui,sans-serif}.ph-who .t{font:700 28px "Red Hat Display",system-ui,sans-serif;color:var(--teal)}
.ph-row{display:flex;gap:8px;flex-wrap:wrap}.ph-row>*{flex:1}
.ph-ring{position:fixed;left:50%;top:18px;transform:translateX(-50%);z-index:60;background:var(--panel);border:2px solid var(--teal);border-radius:16px;padding:14px 18px;box-shadow:0 18px 50px #000b;display:flex;gap:14px;align-items:center;min-width:320px}
.ph-ring b{font-size:18px}
.ph-list td{font-size:14px;vertical-align:middle}.ph-list audio{height:34px;max-width:240px}
.ph-texts{display:grid;grid-template-columns:320px minmax(0,1fr);height:calc(100vh - 190px);min-height:460px;border:1px solid var(--line);border-radius:14px;overflow:hidden;background:var(--panel)}
@media(max-width:800px){.ph-texts{grid-template-columns:minmax(0,1fr)}.ph-texts.sel .ph-tl{display:none}.ph-texts:not(.sel) .ph-conv{display:none}}
.ph-tl{border-right:1px solid var(--line);display:flex;flex-direction:column;min-height:0;background:var(--bg)}.ph-tl .h{padding:10px;border-bottom:1px solid var(--line);display:flex;gap:6px}
.ph-tl .rows{overflow-y:auto;flex:1}.ph-th{padding:10px 12px;border-bottom:1px solid var(--line);cursor:pointer;display:grid;grid-template-columns:minmax(0,1fr) auto;gap:2px 8px}
.ph-th:hover{background:var(--panel)}.ph-th[aria-selected=true]{background:var(--panel2)}.ph-th b{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.ph-th small{color:var(--mute);font-size:12px}
.ph-th .p{grid-column:1/3;color:var(--mute);font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.ph-th.unread b,.ph-th.unread .p{color:var(--ink);font-weight:800}
.ph-conv{display:flex;flex-direction:column;min-height:0}.ph-ch{padding:10px 14px;border-bottom:1px solid var(--line);display:flex;gap:8px;align-items:center;flex-wrap:wrap;background:var(--bg)}
.ph-msgs{flex:1;overflow-y:auto;padding:14px;display:flex;flex-direction:column;gap:8px}
.ph-b{max-width:72%;padding:8px 12px;border-radius:14px;white-space:pre-wrap;word-break:break-word}.ph-b.in{background:var(--panel2);align-self:flex-start;border-bottom-left-radius:4px}
.ph-b.out{background:var(--blue);color:#fff;align-self:flex-end;border-bottom-right-radius:4px}.ph-b small{display:block;font-size:11px;opacity:.75;margin-top:2px}.ph-b.failed{background:#e8452c55}
#ph-xfer{position:fixed;right:16px;bottom:16px;z-index:61;width:min(400px,calc(100vw - 32px));background:var(--card,#1b2030);border:1px solid var(--line);border-radius:12px;padding:12px;box-shadow:0 10px 30px rgba(0,0,0,.35);max-height:80vh;overflow:auto}
#ai-listen{position:fixed;right:16px;bottom:16px;z-index:60;width:min(420px,calc(100vw - 32px));background:var(--card,#1b2030);border:1px solid var(--line);border-radius:12px;padding:12px;box-shadow:0 10px 30px rgba(0,0,0,.35)}
.ph-comp{border-top:1px solid var(--line);padding:10px;display:flex;flex-wrap:wrap;gap:8px;align-items:flex-end;background:var(--bg)}.ph-comp textarea{min-height:44px;max-height:160px;resize:vertical}
.dl-wrap{display:grid;grid-template-columns:minmax(0,1fr) 340px;gap:16px}@media(max-width:1000px){.dl-wrap{grid-template-columns:minmax(0,1fr)}}
.dl-state{display:flex;align-items:center;gap:12px;padding:14px 16px;border-radius:14px;background:var(--panel);margin-bottom:14px;flex-wrap:wrap}
.dl-state .big{font:800 22px "Red Hat Display",system-ui,sans-serif}.dl-state .tm{font:700 20px "Red Hat Display",system-ui,sans-serif;color:var(--mute)}
.dl-state.ready{border-left:6px solid #7ee08a}.dl-state.on_call{border-left:6px solid var(--teal);background:#4fc1c61a}.dl-state.wrap{border-left:6px solid var(--yel)}.dl-state.paused{border-left:6px solid var(--mute)}.dl-state.reserved,.dl-state.connecting{border-left:6px solid var(--blue)}
.dl-lead h3{font-size:26px;margin-bottom:4px}.dl-kv{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:6px 14px;margin:10px 0;font-size:14px}.dl-kv div small{display:block;color:var(--mute);font-size:12px}
.dl-script{white-space:pre-wrap;background:var(--bg);border:1px solid var(--line);border-radius:12px;padding:12px;font-size:16px;line-height:1.55;max-height:46vh;overflow:auto}
.dl-disp{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px;margin:10px 0}.dl-disp button{min-height:48px;text-align:left;border:1px solid var(--line);background:var(--bg)}
.dl-disp button kbd{float:right;font-size:12px;color:var(--mute);font-family:inherit}.dl-disp button.sel{border-color:var(--teal);background:#4fc1c62a}
.dl-tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:10px;margin-bottom:12px}.dl-tiles .box{padding:10px 12px}.dl-tiles b{display:block;font:800 24px "Red Hat Display",system-ui,sans-serif}.dl-tiles small{color:var(--mute);font-size:12px}
.dl-tiles .bad b{color:#ff8c78}.dl-tiles .ok b{color:#7ee08a}
.st-pill{display:inline-block;border-radius:99px;padding:2px 10px;font-size:12px;font-weight:800}.st-ready{background:#7ee08a33;color:#7ee08a}.st-on_call{background:#4fc1c633;color:var(--teal)}.st-wrap{background:#f7e46333;color:var(--yel)}.st-paused,.st-offline{background:var(--panel2);color:var(--mute)}.st-reserved,.st-connecting{background:#3b4fd855;color:#c9d0ff}
.st-running{background:#7ee08a33;color:#7ee08a}.st-draft{background:var(--panel2);color:var(--mute)}.st-done{background:var(--panel2);color:var(--mute)}
.ce-tabs{display:flex;gap:4px;flex-wrap:wrap;border-bottom:1px solid var(--line);margin-bottom:12px}.ce-tabs button{background:transparent;border-radius:10px 10px 0 0;color:var(--mute)}.ce-tabs button[aria-pressed=true]{background:var(--panel2);color:var(--ink)}
.ce-form{display:grid;gap:10px;max-width:760px}.ce-form label{display:grid;gap:4px;font-size:14px;color:var(--mute)}.ce-form label.cb{display:flex;gap:8px;align-items:center;color:var(--ink)}.ce-form label.cb input{width:18px;height:18px;min-height:18px}
.ce-form .help{font-size:12px;color:var(--mute);margin-top:-4px}.ce-form .warn{background:#f7e46322;border-radius:10px;padding:8px 12px;font-size:14px;color:var(--ink)}
.ai-switch{border:2px solid var(--line)}.ai-switch.on{border-color:#7ee08a;background:#7ee08a12}
.drow{display:grid;grid-template-columns:minmax(120px,1fr) 170px 170px 40px;gap:6px;align-items:center;margin-bottom:6px}.drow input,.drow select{min-height:38px;font-size:14px;padding:4px 8px}
@media(max-width:700px){.drow{grid-template-columns:1fr 1fr}}
.bars2{display:grid;gap:6px}.bars2 .bar{grid-template-columns:minmax(100px,200px) minmax(0,1fr) auto}
</style>`);

/* ================= the phone itself ================= */
async function init(){
 try{S.me=await api("GET","/api/phone/me")}catch(e){S.me={enabled:false}}
 dock();
 if(S.me.browser&&S.me.browserKind==="twilio")startDevice().then(()=>agentPoll());
 else{if(S.me.browser&&S.me.browserKind==="practice")S.devState="practice";agentPoll()}
 pollLoop();
 if(["phone","dialer"].includes(C.view))C.render();
}
const ready=()=>!!(S.me&&S.me.enabled);
function loadSdk(){return window.Twilio&&Twilio.Device?Promise.resolve():new Promise((res,rej)=>{const s=document.createElement("script");s.src="/app/twilio-voice.min.js";s.onload=res;s.onerror=rej;document.head.appendChild(s)})}
async function startDevice(){
 S.devState="connecting";paintDock();
 try{await loadSdk();const t=await api("GET","/api/phone/token");
  const d=new Twilio.Device(t.token,{codecPreferences:["opus","pcmu"],closeProtection:"A call is still connected. Leave anyway?"});
  d.on("registered",()=>{S.devState="on";paintDock()});
  d.on("unregistered",()=>{S.devState="off";paintDock()});
  d.on("error",e=>{S.devState="error";S.devErr=e.message||String(e);paintDock();if(e.code===31201||e.code===31208)toast("Allow the microphone in your browser to make calls.")});
  d.on("tokenWillExpire",async()=>{try{const x=await api("GET","/api/phone/token");d.updateToken(x.token)}catch(e){}});
  d.on("incoming",c=>incoming(c));
  S.dev=d;await d.register();
 }catch(e){S.devState="error";S.devErr=e.message;paintDock()}
}
function dock(){
 if($q("#ph-dock")||!ready())return;
 document.body.insertAdjacentHTML("beforeend",`<div id="ph-dock"><div id="ph-panel" role="dialog" aria-label="Phone"></div><button id="ph-fab" aria-label="Phone" title="Phone">📞</button></div>`);
 $q("#ph-fab").addEventListener("click",()=>{$q("#ph-panel").classList.toggle("open");paintDock();const i=$q("#ph-to");if(i)i.focus()});
 const P=$q("#ph-panel");
 P.addEventListener("click",dockClick);
 P.addEventListener("keydown",e=>{if(e.key==="Enter"&&e.target.id==="ph-to"){e.preventDefault();call({to:e.target.value})}});
 paintDock();
}
function stLine(){return `<span style="display:contents">${stLine0()}</span><span style="flex:1"></span><button class="ghost sm" data-phmin aria-label="Close phone" style="min-height:28px;padding:0 8px">✕</button>`}
function stLine0(){
 const k=S.me.browserKind;
 if(!S.me.browser)return `<span class="ph-dot warn"></span>Calls open your own phone app (no browser calling set up)`;
 if(k==="practice")return `<span class="ph-dot on"></span>Practice mode: calls are pretend`;
 return {on:`<span class="ph-dot on"></span>Ready for calls`,connecting:`<span class="ph-dot warn"></span>Connecting…`,error:`<span class="ph-dot warn"></span>${esc(S.devErr||"Phone error")} <button class="ghost sm" data-phretry>Retry</button>`,off:`<span class="ph-dot"></span>Offline <button class="ghost sm" data-phretry>Connect</button>`}[S.devState]||"";
}
function paintDock(){
 runWatch();paintRun();const P=$q("#ph-panel"),F=$q("#ph-fab");if(!P)return;
 const live=S.call||S.callRow&&!S.callRow.endedAt&&S.callRow.status!=="logged";
 F.classList.toggle("live",!!live);
 const n=(S.me.unreadSms||0)+(S.me.missed||0);F.innerHTML=`📞${n?`<span class="ph-n">${n}</span>`:""}`;
 navBadge();
 if(!P.classList.contains("open"))return;
 const nums=S.me.numbers||[];
 if(S.wrap){const w=S.wrap;P.innerHTML=`${heldLine()}<div class="ph-who"><b>${esc(w.contact||w.leadName||pretty(w.to||w.from))}</b><span class="mute">${esc(w.leadName&&w.contact?w.leadName:pretty(w.direction==="in"?w.from:w.to))} · ${dur(w.duration)}</span></div>
  <form id="ph-wrap" class="ce-form" style="gap:8px"><label>How did it go?<select name="disposition">${DISP.map(([v,n])=>`<option ${w.disposition===v?"selected":""}>${n}</option>`).join("")}</select></label>
  <label>Notes<textarea name="notes" rows="3">${esc(w.notes||"")}</textarea></label>${w.leadId?"":`<p class="mute" style="font-size:13px;margin:0">This number isn't on a lead, so the call is only kept in call history.</p>`}
  <div class="ph-row"><button class="pri">${w.leadId?"Save to timeline":"Save"}</button><button type="button" class="ghost" data-phskip>Skip</button></div></form>`;return}
 if(S.call||S.callRow&&S.callRow.status!=="logged"&&!S.callRow.endedAt){const r=S.callRow||{};const o=S.pending||{};
  const t=S.startT?dur((Date.now()-S.startT)/1000):(r.status==="ringing"||!r.status?"Ringing…":"");
  P.innerHTML=`<div class="ph-st">${stLine()}</div>${heldLine(1)}<div class="ph-who"><b>${esc(o.contact||r.contact||o.leadName||r.leadName||pretty(o.to||r.to))}</b><span class="mute">${esc(pretty(o.to||r.to||r.from))}${(o.leadName||r.leadName)&&(o.contact||r.contact)?" · "+esc(o.leadName||r.leadName):""}</span><div class="t" id="ph-t">${t}</div></div>
  <div class="ph-row" style="margin-bottom:8px">${S.call?`<button class="ghost" data-phmute aria-pressed="${S.muted}">${S.muted?"🔇 Unmute":"🎙 Mute"}</button><button class="ghost" data-phkeys>⌨ Keypad</button><button class="ghost" data-xfer>⇄ Transfer / add</button>`:""}${(o.leadId||r.leadId)?`<a class="ebtn" href="${C.leadHref(o.leadId||r.leadId)}" style="justify-content:center">Open lead</a>`:""}</div>
  <div id="ph-dtmf" style="display:none" class="ph-pad">${"123456789*0#".split("").map(k=>`<button data-dtmf="${k}">${k}</button>`).join("")}</div>
  <textarea id="ph-notes" placeholder="Notes while you talk…" rows="2" style="margin-bottom:8px">${esc(S.notes||"")}</textarea>
  <button class="ph-big ph-end" data-phhang>Hang up</button>`;return}
 P.innerHTML=`<div class="ph-st">${stLine()}</div>${heldLine()}
 <input id="ph-to" class="ph-num" placeholder="Number" value="${esc(S.typed||"")}" autocomplete="off" inputmode="tel">
 <div class="ph-pad">${[["1",""],["2","ABC"],["3","DEF"],["4","GHI"],["5","JKL"],["6","MNO"],["7","PQRS"],["8","TUV"],["9","WXYZ"],["*",""],["0","+"],["#",""]].map(([k,l])=>`<button data-key="${k}">${k}<small>${l}</small></button>`).join("")}</div>
 ${nums.length>1?`<label class="mute" style="font-size:13px">Call from<select id="ph-from" style="min-height:38px;font-size:14px">${nums.map(n=>`<option value="${esc(n.number)}" ${n.number===S.from?"selected":""}>${esc(pretty(n.number))}${n.label?" · "+esc(n.label):""}${n.mine?" (mine)":""}</option>`).join("")}</select></label>`:""}
 <div class="ph-row" style="margin-top:8px"><button class="ph-big ph-go" data-phcall>Call</button><button class="ghost" data-phtext title="Text this number" style="flex:0 0 60px">💬</button></div>
 <div class="ph-row" style="margin-top:10px"><a class="ebtn" href="#phone/calls" style="justify-content:center">Calls${S.me.missed?` <span class="ph-n">${S.me.missed}</span>`:""}</a><a class="ebtn" href="#phone/texts" style="justify-content:center">Texts${S.me.unreadSms?` <span class="ph-n">${S.me.unreadSms}</span>`:""}</a><a class="ebtn" href="#dialer" style="justify-content:center">Dialer</a></div>`;
}
function navBadge(){const a=$q('nav a[data-v="phone"]');if(!a)return;const n=(S.me.unreadSms||0)+(S.me.missed||0);let b=a.querySelector(".ph-n");if(n){if(!b){b=document.createElement("span");b.className="ph-n";a.appendChild(b)}b.textContent=n}else if(b)b.remove()}
async function dockClick(e){const t=e.target;
 const k=t.closest("[data-key]");if(k){const i=$q("#ph-to");i.value+=k.dataset.key;S.typed=i.value;i.focus();return}
 if(t.closest("[data-phcall]")){const i=$q("#ph-to");S.typed=i.value;const f=$q("#ph-from");if(f)S.from=f.value;call({to:i.value});return}
 if(t.closest("[data-phtext]")){const v=$q("#ph-to").value;if(!v){toast("Type a number first");return}text({to:v});return}
 if(t.closest("[data-phretry]")){startDevice();return}
 if(t.closest("[data-phhang]")){hangup();return}
 if(t.closest("[data-phmute]")){S.muted=!S.muted;if(S.call)S.call.mute(S.muted);paintDock();return}
 if(t.closest("[data-phkeys]")){const p=$q("#ph-dtmf");p.style.display=p.style.display==="none"?"grid":"none";return}
 const d=t.closest("[data-dtmf]");if(d&&S.call){S.call.sendDigits(d.dataset.dtmf);return}
 if(t.closest("[data-phskip]")){if(S.run)S.run.label="Called";S.wrap=null;paintDock();heldDone();return}
 if(t.closest("[data-phback]")){resumeHeld();return}
 if(t.closest("[data-phmin]")){$q("#ph-panel").classList.remove("open");return}
}
document.addEventListener("submit",async e=>{if(e.target.id!=="ph-wrap")return;e.preventDefault();const fd=Object.fromEntries(new FormData(e.target));
 const w=S.wrap;if(S.run)S.run.label=fd.disposition||"Called";if(w&&w.id){try{await api("PATCH","/api/phone/calls/"+w.id,{...fd,log:true,seen:true});toast(w.leadId?"Call saved to the lead's timeline":"Call saved")}catch(err){toast(err.message)}}
 S.wrap=null;S.notes="";$q("#ph-panel").classList.remove("open");paintDock();if(C.view==="phone"){S.calls=null;C.render()}heldDone()});
document.addEventListener("input",e=>{if(e.target.id==="ph-notes")S.notes=e.target.value;if(e.target.id==="ph-to")S.typed=e.target.value});

async function call(o){
 if(!ready()){toast("No phone provider is set up yet. An admin can add Twilio under Admin > Phone setup.");return}
 if(!o.to){toast("Type a number first");return}
 if(S.call||(S.callRow&&!S.callRow.endedAt&&S.callRow.status!=="logged")){toast("You're already on a call");return}
 if(S.agentOn()&&!S.held){holdPrompt(o);return}
 $q("#ph-panel").classList.add("open");S.pending=o;S.notes="";S.wrap=null;S.startT=0;S.callRow=null;
 if(S.me.browserKind==="twilio"){
  if(!S.dev||S.devState!=="on"){await startDevice();if(S.devState!=="on"){toast("The phone isn't connected: "+(S.devErr||"try again"));paintDock();return}}
  const params={To:o.to,leadId:o.leadId||"",leadName:o.leadName||"",contact:o.contact||""};if(S.from)params.callerId=S.from;
  try{const c=await S.dev.connect({params});wireCall(c,"out")}catch(e){toast(e.message);S.pending=null}
  paintDock();return}
 try{const r=await api("POST","/api/phone/calls",{to:o.to,leadId:o.leadId||"",leadName:o.leadName||"",contact:o.contact||""});
  S.callRow=r;if(r.tel){location.href=r.tel;S.wrap={...r,contact:o.contact||r.contact};S.callRow=null;toast("Calling from your own phone. Log how it went here.")}
  else watchRow()}catch(e){toast(e.message);S.pending=null}
 paintDock();
}
function wireCall(c,dir){
 S.call=c;S.muted=false;
 c.on("accept",async()=>{S.startT=Date.now();tick();const sid=c.parameters&&c.parameters.CallSid;
  for(let i=0;i<6&&!S.callRow;i++){try{S.callRow=await api("GET","/api/phone/calls/latest?sid="+encodeURIComponent(sid))}catch(e){}if(!S.callRow)await new Promise(r=>setTimeout(r,700))}paintDock()});
 const done=async()=>{const row=S.callRow;S.call=null;stopTick();
  if(row){try{S.wrap=await api("GET","/api/phone/calls/"+row.id)}catch(e){S.wrap=row}S.wrap.notes=S.notes||S.wrap.notes;if(!S.wrap.duration&&S.startT)S.wrap.duration=(Date.now()-S.startT)/1000}
  S.callRow=null;S.pending=null;S.startT=0;if(!S.run)$q("#ph-panel").classList.add("open");paintDock()};
 c.on("disconnect",done);c.on("cancel",()=>{S.call=null;S.incoming=null;ringUI();paintDock()});c.on("reject",done);
 c.on("error",e=>toast(e.message||"Call error"));
 paintDock();
}
function watchRow(){clearInterval(S.rowT);S.rowT=setInterval(async()=>{if(!S.callRow){clearInterval(S.rowT);return}
 try{const r=await api("GET","/api/phone/calls/"+S.callRow.id);S.callRow=r;if(r.answeredAt&&!S.startT){S.startT=Date.now();tick()}
  if(r.endedAt){clearInterval(S.rowT);stopTick();S.wrap={...r,notes:S.notes};S.callRow=null;S.pending=null;S.startT=0}paintDock()}catch(e){}},1000)}
async function hangup(){
 if(S.call){S.call.disconnect();return}
 if(S.callRow){try{const r=await api("POST",`/api/phone/calls/${S.callRow.id}/hangup`);clearInterval(S.rowT);stopTick();S.wrap={...r,notes:S.notes};S.callRow=null;S.pending=null;S.startT=0}catch(e){toast(e.message)}paintDock()}
}
function tick(){stopTick();S.timer=setInterval(()=>{const el=$q("#ph-t");if(el&&S.startT)el.textContent=dur((Date.now()-S.startT)/1000)},1000)}
function stopTick(){clearInterval(S.timer)}
function incoming(c){
 if(S.call||S.agentOn()&&!S.held){c.reject();return}
 S.incoming=c;const p={};(c.customParameters||new Map()).forEach((v,k)=>p[k]=v);
 S.incomingInfo={from:c.parameters.From,leadId:p.leadId||"",leadName:p.leadName||""};ringUI();
 c.on("cancel",()=>{S.incoming=null;ringUI();refreshMe()});c.on("disconnect",()=>{if(S.incoming===c){S.incoming=null;ringUI()}});
}
function ringUI(){let el=$q(".ph-ring");if(!S.incoming){if(el)el.remove();return}
 const i=S.incomingInfo;if(!el){document.body.insertAdjacentHTML("beforeend",`<div class="ph-ring" role="alertdialog" aria-label="Incoming call"></div>`);el=$q(".ph-ring")}
 el.innerHTML=`<span style="font-size:30px">📲</span><div style="flex:1"><b>${esc(i.leadName||pretty(i.from))}</b><div class="mute">${i.leadName?esc(pretty(i.from))+" · ":""}Incoming call</div></div><button class="ph-go" data-ans>Answer</button><button class="ph-end" data-dec>Decline</button>`;
 el.onclick=e=>{if(e.target.closest("[data-ans]")){const c=S.incoming;S.incoming=null;ringUI();c.accept();S.pending={to:i.from,leadId:i.leadId,leadName:i.leadName};S.startT=Date.now();tick();wireCall(c,"in");$q("#ph-panel").classList.add("open");
  (async()=>{for(let k=0;k<6&&!S.callRow;k++){await new Promise(r=>setTimeout(r,800));try{const x=await api("GET","/api/phone/calls?mine=1&kind=inbound");S.callRow=(x.rows||[]).find(r=>!r.endedAt)||null}catch(e){}}paintDock()})();paintDock()}
  if(e.target.closest("[data-dec]")){S.incoming.reject();S.incoming=null;ringUI()}}}
async function refreshMe(){try{Object.assign(S.me,await api("GET","/api/phone/me"))}catch(e){}paintDock()}
async function refresh(){const was=S.me&&S.me.browserKind;await refreshMe();dock();
 if(S.me.browser&&S.me.browserKind==="twilio"&&(!S.dev||was!=="twilio"))startDevice();else if(S.me.browserKind==="practice")S.devState="practice";paintDock()}
function pollLoop(){clearInterval(S.poll);S.lastPoll=new Date().toISOString();
 S.poll=setInterval(async()=>{if(document.hidden)return;try{const r=await api("GET","/api/phone/poll?since="+encodeURIComponent(S.lastPoll));S.lastPoll=r.now;
  const changed=r.unreadSms!==S.me.unreadSms||r.missed!==S.me.missed;S.me.unreadSms=r.unreadSms;S.me.missed=r.missed;
  (r.newSms||[]).forEach(m=>toast(`💬 ${m.leadName||pretty(m.from)}: ${m.body.slice(0,60)}`));
  if((r.newSms||[]).length&&C.view==="phone"&&sub()==="texts"){loadThreads();if(S.tnum)openThread(S.tnum,true)}
  if(changed)paintDock()}catch(e){}},8000)}

/* ================= texts ================= */
/* text templates: picked from a list above the message box; {{contact.first_name}} etc. are filled in when sent */
let smsTpls=null;
async function loadSmsTpls(force){if(smsTpls&&!force)return smsTpls;try{smsTpls=await api("GET","/api/phone/sms/templates")}catch(e){smsTpls=[]}document.querySelectorAll("select[data-smstpl]").forEach(x=>x.outerHTML=tplPick());return smsTpls}
function tplPick(){if(!smsTpls){loadSmsTpls();return `<select data-smstpl style="display:none"></select>`}if(!smsTpls.length)return `<select data-smstpl style="display:none"></select>`;
 return `<select data-smstpl data-search aria-label="Use a text template" style="flex:1 0 100%;width:100%;min-height:34px;font-size:13px"><option value="">Use a template…</option>${smsTpls.map(t=>`<option value="${t.id}">${esc(t.name)}</option>`).join("")}</select>`}
document.addEventListener("change",e=>{const t=e.target;if(!t.matches||!t.matches("select[data-smstpl]")||!t.value)return;const T=(smsTpls||[]).find(x=>x.id===+t.value);const ta=t.form&&t.form.querySelector("textarea");if(T&&ta){ta.value=T.body;ta.focus()}t.value=""});
function pTemplates(P){
 if(!smsTpls){P.innerHTML=`<p class="mute">Loading…</p>`;loadSmsTpls(true).then(()=>C.view==="phone"&&C.render());return}
 P.innerHTML=`<div class="set" style="max-width:820px"><section class="box"><h3>Text templates</h3><p class="mute">Pick one above any text box. Merge fields: {{contact.first_name}}, {{contact.name}}, {{lead.name}}, {{user.first_name}}, {{company.name}}.</p>
 ${smsTpls.map(t=>`<form class="pcard" data-smsform="${t.id}" style="display:grid;gap:6px"><div class="btns"><input name="name" value="${esc(t.name)}" aria-label="Name" style="flex:1" ${t.can_edit?"":"disabled"}><label class="cb" style="font-size:13px"><input type="checkbox" name="shared" ${t.shared?"checked":""} ${t.can_edit?"":"disabled"}> Team</label></div><textarea name="body" rows="3" ${t.can_edit?"":"disabled"}>${esc(t.body)}</textarea>${t.can_edit?`<div class="btns"><button class="pri sm">Save</button><button type="button" class="danger sm" data-smsdel="${t.id}">Delete</button></div>`:`<p class="mute" style="font-size:12px">By ${esc(t.owner)}</p>`}</form>`).join("")||`<p class="empty">No text templates yet.</p>`}
 <form class="pcard" data-smsform="new" style="display:grid;gap:6px"><b>New template</b><input name="name" placeholder="Name, e.g. Missed you" required><textarea name="body" rows="3" placeholder="Hi {{contact.first_name}}, …" required></textarea><label class="cb" style="font-size:13px"><input type="checkbox" name="shared" checked> Share with the team</label><div><button class="pri sm">Add template</button></div></form>
 </section></div>`;
 P.onsubmit=async e=>{const f=e.target.closest("[data-smsform]");if(!f)return;e.preventDefault();const id=f.dataset.smsform,b={name:f.name.value.trim(),body:f.body.value,shared:f.shared.checked};
  try{await api(id==="new"?"POST":"PUT","/api/phone/sms/templates"+(id==="new"?"":"/"+id),b);await loadSmsTpls(true);toast("Saved");pTemplates(P)}catch(err){toast(err.message)}};
 P.onclick=async e=>{const d=e.target.closest("[data-smsdel]");if(!d||!confirm("Delete this text template?"))return;try{await api("DELETE","/api/phone/sms/templates/"+d.dataset.smsdel);await loadSmsTpls(true);pTemplates(P)}catch(err){toast(err.message)}};
}
async function text(o){
 openModal(`Text ${esc(o.contact||o.leadName||pretty(o.to))}`,`<div id="ph-mthread" style="max-height:46vh;overflow:auto;display:flex;flex-direction:column;gap:8px;margin-bottom:10px"><p class="mute">Loading…</p></div>
 <form id="ph-msend" class="ph-comp" style="border:0;padding:0" data-to="${esc(o.to)}" data-lead="${esc(o.leadId||"")}">${tplPick()}<textarea name="body" placeholder="Write a text…" required></textarea><button class="pri">Send</button></form>`);
 try{const t=await api("GET","/api/phone/sms/thread?number="+encodeURIComponent(o.to));$q("#ph-mthread").innerHTML=bubbles(t.messages)||`<p class="mute">No texts yet.</p>`;if(t.dnc)$q("#ph-mthread").insertAdjacentHTML("afterbegin",`<p class="warnc">This number is on the Do Not Call list.</p>`);const b=$q("#ph-mthread");b.scrollTop=b.scrollHeight}catch(e){$q("#ph-mthread").textContent=e.message}
}
const bubbles=ms=>ms.map(m=>`<div class="ph-b ${m.direction} ${["failed","undelivered"].includes(m.status)?"failed":""}">${esc(m.body)}${(m.media||[]).map(u=>`<br><a href="${esc(u)}" target="_blank" rel="noopener" style="color:inherit">📎 picture</a>`).join("")}<small>${dt(m.at)}${m.direction==="out"?` · ${esc(m.status)}${m.user?" · "+esc(m.user):""}`:""}${m.error?" · "+esc(m.error):""}</small></div>`).join("");
document.addEventListener("submit",async e=>{const f=e.target;if(f.id!=="ph-msend"&&f.id!=="ph-tsend")return;e.preventDefault();const body=f.querySelector("textarea").value.trim();if(!body)return;
 const btn=f.querySelector("button");btn.disabled=true;
 try{await api("POST","/api/phone/sms/send",{to:f.dataset.to,body,leadId:f.dataset.lead||""});f.querySelector("textarea").value="";
  if(f.id==="ph-msend"){const t=await api("GET","/api/phone/sms/thread?number="+encodeURIComponent(f.dataset.to));$q("#ph-mthread").innerHTML=bubbles(t.messages);const b=$q("#ph-mthread");b.scrollTop=b.scrollHeight}
  else{openThread(f.dataset.to,true);loadThreads()}}catch(err){toast(err.message)}btn.disabled=false});
document.addEventListener("keydown",e=>{if(e.key==="Enter"&&(e.ctrlKey||e.metaKey)&&e.target.closest("#ph-msend,#ph-tsend")){e.preventDefault();e.target.closest("form").requestSubmit()}});

/* ================= pages ================= */
let root=null;
const sub=()=>{const h=location.hash.slice(1).split("/");return h[1]||""};
function mount(M,view){
 document.body.classList.add("v-"+view);
 if(!S.me){M.innerHTML=`<p class="mute">Loading…</p>`;return}
 if(view==="phone")return pagePhone(M);
 return pageDialer(M);
}
function noProvider(M){M.innerHTML=`<div class="welcome"><h2>Phone isn't set up yet</h2><p>Connect Twilio (calls in the browser, the dialer, texts) or voip.ms (texts and call history). You can also try everything in Practice mode first.</p>${can("phone")?`<div><a class="ebtn" href="#admin/phone">Set up the phone</a></div>`:`<p class="mute">Ask an Owner or Admin to set it up under Admin > Phone setup.</p>`}</div>`}

function pagePhone(M){
 if(!ready())return noProvider(M);
 const tab=["calls","texts","templates","report"].includes(sub())?sub():"calls";
 const tabs=[["calls","Calls",S.me.missed],["texts","Texts",S.me.unreadSms],["templates","Text templates",0]];if(can("calls")||can("dialer"))tabs.push(["report","Report",0]);
 M.innerHTML=`<div id="ph-root"><div class="ph-tabs"><h2>Phone</h2>${tabs.map(([k,n,b])=>`<a href="#phone/${k}" ${tab===k?'aria-current="page"':""}>${n}${b?` <span class="ph-n">${b}</span>`:""}</a>`).join("")}<span style="flex:1"></span><button class="pri" data-newcall>📞 New call</button><button class="ghost" data-newtext>💬 New text</button></div><div id="ph-p"></div></div>`;
 root=$q("#ph-root");bindPage(root);const P=$q("#ph-p");
 if(tab==="texts")return pTexts(P);if(tab==="templates")return pTemplates(P);if(tab==="report")return pReport(P);pCalls(P);
}
async function loadCalls(off){const p=new URLSearchParams({offset:off||0,...S.cq});[...p.keys()].forEach(k=>{if(!p.get(k))p.delete(k)});try{S.calls=await api("GET","/api/phone/calls?"+p)}catch(e){S.calls={rows:[],total:0,error:e.message}}if(C.view==="phone")C.render()}
function pCalls(P){
 if(!S.calls){P.innerHTML=`<p class="mute">Loading…</p>`;loadCalls();return}
 const q=S.cq,d=S.calls;
 P.innerHTML=`<section class="box"><form class="adm-bar" id="cF" style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:10px"><input type="search" name="q" placeholder="Search names, numbers, notes" value="${esc(q.q||"")}" style="flex:1 1 220px;width:auto">
 <select name="mine" style="width:auto">${can("calls")?`<option value="">Everyone's calls</option>`:`<option value="">Calls I can see</option>`}<option value="1" ${q.mine?"selected":""}>My calls</option></select>
 <select name="status" style="width:auto"><option value="">Any result</option><option value="voicemail" ${q.status==="voicemail"?"selected":""}>Voicemails</option><option value="no-answer,busy,canceled" ${q.status==="no-answer,busy,canceled"?"selected":""}>Missed / no answer</option><option value="completed" ${q.status==="completed"?"selected":""}>Connected</option><option value="abandoned" ${q.status==="abandoned"?"selected":""}>Abandoned</option></select>
 <select name="kind" style="width:auto"><option value="">All kinds</option><option value="manual" ${q.kind==="manual"?"selected":""}>Phone</option><option value="inbound" ${q.kind==="inbound"?"selected":""}>Incoming</option><option value="dialer" ${q.kind==="dialer"?"selected":""}>Dialer</option></select><button class="ghost sm">Filter</button>${d.total&&S.me.dialer?`<button type="button" class="sm pri" data-qcalls title="Call these numbers one after another, newest first">📞 Start calling (${Math.min(d.total,1000)})</button>`:""}</form>
 <div class="scroll"><table class="ph-list stack"><thead><tr><th></th><th>When</th><th>Who</th><th>Number</th><th>By</th><th>Result</th><th>Length</th><th>Recording</th><th></th></tr></thead><tbody>
 ${d.rows.map(r=>{const other=r.direction==="in"?r.from:r.to;return `<tr ${!r.seen?'style="background:#f7e46314"':""}><td>${r.direction==="in"?"↙":"↗"}${r.kind==="dialer"?" 🤖":""}</td><td data-l="When">${dt(r.at)}</td><td data-l="Who">${r.leadId?leadLink(r.leadId,r.contact?r.contact+" · "+r.leadName:r.leadName):esc(r.contact||"Unknown")}</td>
 <td data-l="Number">${esc(pretty(other))}</td><td data-l="By">${esc(r.user||"")}</td><td data-l="Result">${esc(r.disposition||r.statusLabel)}${r.campaign?`<br><small class="mute">${esc(r.campaign)}</small>`:""}</td><td data-l="Length">${r.duration?dur(r.duration):""}</td>
 <td data-l="Recording">${r.recording?`<audio controls preload="none" src="/api/phone/recordings/${r.id}"></audio>`:""}</td>
 <td><button class="ghost sm" data-callopen="${r.id}">Details</button> <button class="ghost sm" data-redial="${esc(other)}" data-lead="${esc(r.leadId)}" data-lname="${esc(r.leadName)}" data-contact="${esc(r.contact)}" title="Call back">📞</button></td></tr>`}).join("")||`<tr><td colspan="9" class="empty">No calls yet.</td></tr>`}</tbody></table></div>
 ${d.total>50?`<div class="adm-pg" style="display:flex;gap:8px;justify-content:flex-end;color:var(--mute);margin-top:8px">${d.offset+1}–${Math.min(d.offset+50,d.total)} of ${d.total} <button class="ghost sm" data-cpg="${Math.max(0,d.offset-50)}" ${d.offset?"":"disabled"}>‹ Newer</button><button class="ghost sm" data-cpg="${d.offset+50}" ${d.offset+50<d.total?"":"disabled"}>Older ›</button></div>`:""}</section>`;
}
async function openCall(id){
 openModal("Call","<p class='mute'>Loading…</p>");
 let r;try{r=await api("GET","/api/phone/calls/"+id)}catch(e){$q("#phmBody").textContent=e.message;return}
 if(!r.seen)api("PATCH","/api/phone/calls/"+id,{seen:true}).then(refreshMe).catch(()=>{});
 const other=r.direction==="in"?r.from:r.to;
 $q("#phmTitle").textContent=`${r.direction==="in"?"Call from":"Call to"} ${r.contact||r.leadName||pretty(other)}`;
 $q("#phmBody").innerHTML=`<p class="mute">${dt(r.at)} · ${esc(pretty(r.from))} → ${esc(pretty(r.to))}${r.user?" · "+esc(r.user):""} · ${esc(r.statusLabel)}${r.duration?" · "+dur(r.duration):""}${r.campaign?" · Dialer: "+esc(r.campaign):""}${r.answeredBy&&r.answeredBy!=="human"?" · answered by "+esc(r.answeredBy.replace(/_/g," ")):""}</p>
 ${r.recording?`<audio controls autoplay src="/api/phone/recordings/${r.id}" style="width:100%;margin:8px 0"></audio><p><a class="ebtn" href="/api/phone/recordings/${r.id}" download>Download recording</a></p>`:""}
 ${r.error?`<p class="warnc">${esc(r.error)}</p>`:""}
 <form class="ce-form" id="ph-callf" data-id="${r.id}"><label>Result<input name="disposition" value="${esc(r.disposition)}" list="ph-dl"></label><datalist id="ph-dl">${DISP.map(([v])=>`<option>${v}</option>`).join("")}</datalist>
 <label>Notes<textarea name="notes" rows="4">${esc(r.notes)}</textarea></label>
 <div class="btns"><button class="pri">Save${r.leadId&&!r.logged?" and add to timeline":""}</button>${r.leadId?`<a class="ebtn" href="${C.leadHref(r.leadId)}" data-phclose>Open lead</a>`:""}<button type="button" class="ghost" data-redial="${esc(other)}" data-lead="${esc(r.leadId)}" data-lname="${esc(r.leadName)}" data-contact="${esc(r.contact)}">📞 Call back</button><button type="button" class="ghost" data-textto="${esc(other)}" data-lead="${esc(r.leadId)}">💬 Text</button></div></form>`;
}
document.addEventListener("submit",async e=>{if(e.target.id!=="ph-callf")return;e.preventDefault();const f=e.target;const fd=Object.fromEntries(new FormData(f));
 try{await api("PATCH","/api/phone/calls/"+f.dataset.id,{...fd,log:true});toast("Saved");closeModal();S.calls=null;if(C.view==="phone")C.render()}catch(err){toast(err.message)}});

async function loadThreads(){try{const r=await api("GET","/api/phone/sms/threads?q="+encodeURIComponent(S.tq||""));S.threads=r.threads}catch(e){S.threads=[]}paintThreads()}
async function openThread(n,keep){S.tnum=n;try{S.thread=await api("GET","/api/phone/sms/thread?number="+encodeURIComponent(n))}catch(e){S.thread=null}paintConv(keep);if(S.threads){const t=S.threads.find(x=>x.number===n);if(t&&t.unread){t.unread=0;paintThreads();refreshMe()}}}
function pTexts(P){
 P.innerHTML=`<div class="ph-texts ${S.tnum?"sel":""}"><div class="ph-tl"><div class="h"><input type="search" id="tq" placeholder="Search texts" value="${esc(S.tq)}" style="min-height:38px;font-size:14px"></div><div class="rows" id="ph-trows"><p class="mute" style="padding:12px">Loading…</p></div></div><div class="ph-conv" id="ph-conv"></div></div>`;
 if(!S.threads)loadThreads();else paintThreads();
 paintConv();
}
function paintThreads(){const el=$q("#ph-trows");if(!el)return;el.innerHTML=(S.threads||[]).map(t=>`<div class="ph-th ${t.unread?"unread":""}" data-thread="${esc(t.number)}" aria-selected="${S.tnum===t.number}" tabindex="0"><b>${esc(t.contact||t.leadName||t.pretty)}</b><small>${dt(t.at)}</small><span class="p">${t.unread?`<span class="ph-n">${t.unread}</span> `:""}${t.direction==="out"?"You: ":""}${esc(t.last)}</span></div>`).join("")||`<p class="mute" style="padding:12px">No texts yet. Use “New text”.</p>`}
function paintConv(keep){const el=$q("#ph-conv");if(!el)return;const t=S.thread;
 if(!S.tnum||!t){el.innerHTML=`<div class="em-empty" style="display:grid;place-items:center;height:100%;color:var(--mute)">Pick a conversation</div>`;return}
 el.innerHTML=`<div class="ph-ch"><button class="ghost sm" data-phtback style="display:none">‹</button><b style="font-size:18px">${esc(t.contact||t.leadName||t.pretty)}</b><span class="mute">${esc(t.pretty)}</span>${t.leadId?leadLink(t.leadId,t.leadName):""}${t.dnc?`<span class="pill" style="color:#ff8c78">Do Not Call</span>`:""}<span style="flex:1"></span><button class="ghost sm" data-redial="${esc(t.number)}" data-lead="${esc(t.leadId)}" data-lname="${esc(t.leadName)}" data-contact="${esc(t.contact||"")}">📞 Call</button></div>
 <div class="ph-msgs" id="ph-msgs">${bubbles(t.messages)||`<p class="mute">No texts yet.</p>`}</div>
 <form class="ph-comp" id="ph-tsend" data-to="${esc(t.number)}" data-lead="${esc(t.leadId)}">${tplPick()}<textarea placeholder="Write a text… (Ctrl+Enter sends)" required></textarea><button class="pri">Send</button></form>`;
 const m=$q("#ph-msgs");m.scrollTop=m.scrollHeight;if(innerWidth<800)$q("[data-phtback]").style.display="";const wrap=$q(".ph-texts");if(wrap)wrap.classList.toggle("sel",!!S.tnum)}

async function pReport(P){
 const q=S.rq;if(!S.report){P.innerHTML=`<p class="mute">Loading…</p>`;try{S.report=await api("GET","/api/phone/report?"+new URLSearchParams(q))}catch(e){S.report={error:e.message}}if(C.view==="phone")C.render();return}
 const r=S.report;if(r.error){P.innerHTML=esc(r.error);return}
 const max=Math.max(1,...Object.values(r.days).map(x=>x.calls)),dmax=Math.max(1,...r.dispositions.map(x=>x.n));
 P.innerHTML=`<form class="btns" id="rF" style="align-items:center;margin-bottom:12px"><label class="mute">From <input type="date" name="since" value="${esc(r.since)}" style="width:auto"></label><label class="mute">To <input type="date" name="until" value="${esc(r.until)}" style="width:auto"></label><button class="ghost sm">Show</button></form>
 <div class="dl-tiles"><div class="box"><b>${r.total}</b><small>calls</small></div><div class="box"><b>${r.connected}</b><small>connected</small></div><div class="box"><b>${dur(r.talk)}</b><small>talk time</small></div><div class="box ${r.abandoned?"bad":""}"><b>${r.abandoned}</b><small>abandoned</small></div><div class="box"><b>${r.smsSent}</b><small>texts sent</small></div><div class="box"><b>${r.smsReceived}</b><small>texts received</small></div></div>
 <div class="set"><section class="box"><h3>By person</h3><div class="scroll"><table class="stack"><thead><tr><th>Person</th><th>Calls</th><th>Connected</th><th>Talk time</th><th>Top results</th></tr></thead><tbody>${r.agents.map(a=>`<tr><td data-l="Person"><b>${esc(a.user)}</b></td><td data-l="Calls">${a.calls}</td><td data-l="Connected">${a.connected}</td><td data-l="Talk">${dur(a.talk)}</td><td data-l="Results">${Object.entries(a.dispositions).sort((x,y)=>y[1]-x[1]).slice(0,3).map(([k,v])=>`<span class="pill">${esc(k)} ${v}</span>`).join("")}</td></tr>`).join("")||`<tr><td colspan="5" class="empty">No calls in these dates.</td></tr>`}</tbody></table></div></section>
 <section class="box"><h3>Calls per day</h3><div class="bars2">${Object.entries(r.days).map(([d,x])=>`<div class="bar"><span>${new Date(d+"T12:00").toLocaleDateString([],{weekday:"short",month:"short",day:"numeric"})}</span><i style="width:${100*x.calls/max}%"></i><span>${x.calls} (${x.connected} conn.)</span></div>`).join("")||`<p class="empty">Nothing yet.</p>`}</div>
 <h3 style="margin-top:16px">Results</h3><div class="bars2">${r.dispositions.map(x=>`<div class="bar" style="--c:var(--teal)"><span>${esc(x.disposition)}</span><i style="width:${100*x.n/dmax}%"></i><span>${x.n}</span></div>`).join("")||`<p class="empty">No results logged yet.</p>`}</div></section></div>`;
}

/* ================= dialer ================= */
S.agentOn=()=>S.agent&&S.agent.state&&S.agent.state!=="offline";
function pageDialer(M){
 const tab=["dial","campaigns","monitor"].includes(sub())?sub():"dial";
 const mg=can("dialer");
 const tabs=[["dial","Dial"]];if(mg)tabs.push(["campaigns","Campaigns"],["monitor","Live monitor"]);
 M.innerHTML=`<div id="dl-root"><div class="ph-tabs"><h2>Dialer</h2>${tabs.map(([k,n])=>`<a href="#dialer/${k}" ${tab===k?'aria-current="page"':""}>${n}</a>`).join("")}</div><div id="dl-p"></div></div>`;
 root=$q("#dl-root");bindPage(root);const P=$q("#dl-p");
 if(!S.me.dialer&&!mg){noProvider(P);return}
 stopMon();
 if(tab==="campaigns"&&mg)return pCampaigns(P);
 if(tab==="monitor"&&mg)return pMonitor(P);
 pDial(P);
}

/* ---------- agent console ---------- */
async function agentPoll(){try{const a=await api("GET","/api/dialer/agent");const was=S.agent&&S.agent.state;S.agent=a;
 if(a.state!=="offline"&&!S.agentT)startAgentLoop();
 if(a.state!=="offline"&&a.provider==="twilio"&&!S.agentCall&&!S.held&&S.devState==="on"&&!S.reconnecting){S.reconnecting=1;reconnectAgent().finally(()=>S.reconnecting=0)}
 if(a.state==="offline"){stopAgentLoop();S.held=null;if(S.agentCall){try{S.agentCall.disconnect()}catch(e){}S.agentCall=null}}
 if(S.held&&a.state!=="paused")S.held=null;
 if(was!==a.state&&a.state==="on_call")ding();
 if(C.view==="dialer"&&sub()!=="campaigns"&&sub()!=="monitor"){if(was!==a.state||a.state!=="on_call"&&a.state!=="wrap")paintDial(true);else paintTimers()}
 }catch(e){}}
function startAgentLoop(){if(S.agentT)return;S.agentT=setInterval(agentPoll,1500);S.agentTick=setInterval(paintTimers,1000)}
function stopAgentLoop(){clearInterval(S.agentT);clearInterval(S.agentTick);S.agentT=0}
function ding(){try{const a=new (window.AudioContext||window.webkitAudioContext)(),o=a.createOscillator(),g=a.createGain();o.frequency.value=880;o.connect(g);g.connect(a.destination);g.gain.setValueAtTime(.15,a.currentTime);g.gain.exponentialRampToValueAtTime(.001,a.currentTime+.4);o.start();o.stop(a.currentTime+.4)}catch(e){}}
function paintTimers(){$$("[data-since]").forEach(el=>el.textContent=dur(since(el.dataset.since)));const w=$q("[data-wrapuntil]");if(w){const s=(new Date(w.dataset.wrapuntil)-Date.now())/1000;w.textContent=s>0?`Ready again in ${Math.ceil(s)}s`:""}}
async function pDial(P){
 P.innerHTML=`<div id="dl-dial"><p class="mute">Loading…</p></div>`;
 if(!S.agent){await agentPoll()}
 if(!S.agent||S.agent.state==="offline"){if(!S.camps)await loadCamps()}
 paintDial();
}
/* auto: the 1.5 s refresh. It skips redrawing when nothing changed, and while you're using a dropdown or box on this
   screen (redrawing would close the Pause menu and lose your pick), unless your state changed (a call came in). */
function paintDial(auto){const el=$q("#dl-dial");if(!el)return;const a=S.agent||{state:"offline"};syncLead(a);
 const k=JSON.stringify(a);
 if(auto){if(el.dataset.k===k)return;const f=document.activeElement;if(f&&el.contains(f)&&f.matches("select,input,textarea")&&el.dataset.st===a.state)return}
 el.dataset.k=k;el.dataset.st=a.state;
 if(a.state==="offline"){const run=(S.camps&&S.camps.campaigns||[]).filter(c=>c.status==="running");
  el.innerHTML=`<section class="box"><h3>Start dialing</h3><p class="mute">Pick a campaign. ${S.me.browserKind==="twilio"?"Put on your headset: your browser will ask to use the microphone.":S.me.browserKind==="practice"?"This is Practice mode: calls are pretend.":""}</p>
  ${run.length?run.map(c=>`<div class="pcard" style="display:flex;gap:12px;align-items:center;flex-wrap:wrap"><div style="flex:1"><h4 style="margin:0">${esc(c.name)}</h4><span class="mute" style="font-size:14px">${esc(c.modeLabel)} · ${c.agentsOn} agent${c.agentsOn===1?"":"s"} dialing${c.stats?` · ${c.stats.due} leads ready`:""}</span></div><button class="pri" data-join="${c.id}">Start dialing</button></div>`).join("")
  :`<p class="empty">No campaign is running.${can("dialer")?` <a href="#dialer/campaigns">Set one up</a>.`:" Ask your manager to start one."}</p>`}</section>`;return}
 const c=a.campaign,L=a.lead,call=a.call,st=a.stats||{};
 const label={connecting:"Connecting your headset…",ready:c.mode==="preview"?(L?"Review the lead, then call":"Looking for the next lead…"):"Waiting for the next call…",reserved:"Dialing…",on_call:"On a call",wrap:"Wrap up the call",paused:"Paused"}[a.state]||a.stateLabel;
 const disp=c.dispositions||[];
 const leadCard=L?leadHtml(L,c,a):"";
 el.innerHTML=`<div class="dl-state ${a.state}"><span class="big">${label}</span><span class="tm" data-since="${esc(a.since)}">${dur(since(a.since))}</span>${a.state==="paused"?`<span class="pill">${esc(a.pauseReason)}</span>`:""}${a.pauseAfter&&a.state!=="paused"?`<span class="pill">Pausing after this call</span>`:""}<span style="flex:1"></span>
 ${a.state==="paused"?`<button class="pri" data-astate="ready">Resume</button>`:a.state!=="connecting"?`<select data-apause style="width:auto;min-height:40px"><option value="">${a.state==="ready"?"Pause…":"Pause after this call…"}</option>${PAUSES.map(p=>`<option>${p}</option>`).join("")}</select>`:""}
 ${canSkip(a)?`<button class="ghost" data-askip title="Skip this lead and go to the next (S)">Skip ⏭</button>`:""}
 ${a.state==="on_call"?`<button class="ghost" data-amute aria-pressed="${!!S.agentMuted}">${S.agentMuted?"🔇 Unmute":"🎙 Mute"}</button><button class="ghost" data-xfer>⇄ Transfer</button><button class="ph-end" data-ahang>Hang up</button>`:""}<button class="ghost" data-aleave>Sign out</button></div>
 <div class="dl-wrap"><div>
 ${a.state==="ready"&&!L&&c.mode!=="preview"?`<section class="box" style="text-align:center;padding:40px 20px"><div style="font-size:44px">🎧</div><h3>Waiting for a live person</h3><p class="mute">The dialer is calling ${st.agents?"":""}for you. When someone answers you'll hear them and their lead opens here.</p></section>`:""}
 ${a.state==="connecting"?`<section class="box" style="text-align:center;padding:40px 20px"><p class="mute">Connecting… If your browser asks to use the microphone, click Allow.</p><button class="ghost" data-areconnect>Try again</button></section>`:""}
 ${a.state==="wrap"||a.state==="on_call"?`<section class="box" style="margin-bottom:14px"><h3>${a.state==="wrap"?"How did it go?":"Result"} <small class="mute" style="font-size:14px">${a.state==="wrap"?"click one: it's saved and the next call starts":"pick one, then Save and hang up"}</small></h3><div class="dl-disp">${disp.map((d,i)=>`<button data-disp="${esc(d.k)}" class="${S.pick===d.k?"sel":""}">${esc(d.n)}${i<9?`<kbd>${i+1}</kbd>`:""}</button>`).join("")}</div>
  <form id="dl-dispf" class="ce-form" style="max-width:none"><label>Notes<textarea name="notes" rows="3">${esc(S.dnotes||"")}</textarea></label>
  ${S.pick&&(disp.find(d=>d.k===S.pick)||{}).callback?`<label>Call back at<input type="datetime-local" name="callbackAt" required value="${esc(S.cbAt||defCb())}"></label>`:""}
  <label class="cb"><input type="checkbox" name="pauseAfter" ${a.pauseAfter?"checked":""}> Pause after this call</label>
  <div class="btns"><button class="pri" ${S.pick?"":"disabled"}>Save${a.state==="on_call"?" and hang up":""}</button>${a.wrapUntil?`<span class="mute" data-wrapuntil="${esc(a.wrapUntil)}"></span>`:""}</div></form></section>`:""}
 ${leadCard}
 </div><aside>
 ${c.script?`<section class="box"><h3>Script</h3><div class="dl-script">${esc(merge(c.script,L,a))}</div></section>`:""}
 <section class="box" style="margin-top:${c.script?14:0}px"><h3>${esc(c.name)}</h3><div class="dl-tiles" style="grid-template-columns:repeat(2,1fr)"><div class="box"><b>${a.me.calls}</b><small>my calls</small></div><div class="box"><b>${dur(a.me.talk)}</b><small>my talk time</small></div><div class="box"><b>${st.due||0}</b><small>leads ready</small></div><div class="box"><b>${(st.agents||{}).ready||0}/${Object.values(st.agents||{}).reduce((x,y)=>x+y,0)}</b><small>agents ready</small></div></div>
 ${a.me.dispositions.length?`<div class="bars2">${a.me.dispositions.map(x=>`<div class="bar" style="--c:var(--teal)"><span>${esc(x.disposition)}</span><i style="width:${100*x.n/Math.max(...a.me.dispositions.map(y=>y.n))}%"></i><span>${x.n}</span></div>`).join("")}</div>`:""}
 <p class="mute" style="font-size:13px;margin-top:10px">Keys: 1–9 pick a result${a.state==="wrap"?" (saves it)":""}, Enter saves, S skips.</p></section></aside></div>`;
}
const defCb=()=>{const d=new Date(Date.now()+864e5);d.setHours(10,0,0,0);return new Date(d-d.getTimezoneOffset()*6e4).toISOString().slice(0,16)};
function merge(t,L,a){const d=(L&&L.data)||{},c=((d.contacts||[]).find(x=>x.name===L.contact)||(d.contacts||[])[0]||{});const me=(C.meInfo||{}).name||"";
 return String(t).replace(/\{\{\s*([\w.]+)(?:\|([^}]*))?\s*\}\}/g,(m,k,fb)=>{const v={"contact.first_name":first(L&&L.contact||c.name),"contact.name":L&&L.contact||c.name,"contact.title":c.title,"lead.name":L&&L.name,"agent.name":me,"agent.first_name":first(me),"lead.phone":L&&L.pretty}[k]??(k.startsWith("lead.")?(d.custom||{})[k.slice(5)]??d[k.slice(5)]:undefined);return v==null||v===""?(fb||""):v})}
function leadHtml(L,c,a){const d=L.data||{};const cs=d.contacts||[];const stg=(C.stages()||[]).find(s=>s.k===d.stage);
 const custom=Object.entries(d.custom||{}).filter(([k,v])=>v!==""&&v!=null).slice(0,12);
 return `<section class="box dl-lead"><div class="btns" style="justify-content:space-between;align-items:flex-start"><div><h3>${esc(L.name)}</h3><span class="mute">${esc(L.contact||"")} · <b style="color:var(--ink)">${esc(L.pretty)}</b> · ${esc(L.region||"")}${L.tz?" · "+new Date().toLocaleTimeString([],{timeZone:L.tz,hour:"numeric",minute:"2-digit"})+" there":""}</span></div>${L.id&&leadKnown(L.id)?`<button class="ghost sm" data-dlshow="${esc(L.id)}">Show full lead</button>`:L.id?`<a class="ebtn" href="${C.leadHref(L.id)}">Open full lead</a>`:""}</div>
 ${c.mode==="preview"&&a.state==="ready"?`<div class="btns" style="margin:12px 0"><select id="dl-pnum" style="width:auto">${(L.phones||[]).map(p=>`<option value="${esc(p.phone)}" ${p.phone===L.phone?"selected":""}>${esc(pretty(p.phone))}${p.name?" · "+esc(p.name):""}</option>`).join("")}</select><button class="ph-go" data-pdial style="min-width:160px">📞 Call</button><button class="ghost" data-pskip>Skip</button></div>`:""}
 <div class="dl-kv"><div><small>Stage</small>${esc(stg?stg.n:d.stage||"")}</div><div><small>Attempts</small>${L.attempts}</div>${L.lastDisposition?`<div><small>Last result</small>${esc(L.lastDisposition)}</div>`:""}${d.address?`<div><small>Address</small>${esc(d.address)}</div>`:""}${d.url?`<div><small>Website</small>${esc(d.url)}</div>`:""}${d.source?`<div><small>Source</small>${esc(d.source)}</div>`:""}${(d.tags||[]).length?`<div><small>Tags</small>${d.tags.map(t=>`<span class="pill">${esc(t)}</span>`).join("")}</div>`:""}
 ${custom.map(([k,v])=>`<div><small>${esc(fieldName(k))}</small>${esc(v)}</div>`).join("")}</div>
 ${cs.length>1?`<details><summary class="mute">${cs.length} contacts</summary>${cs.map(x=>`<div style="font-size:14px;padding:3px 0"><b>${esc(x.name||"")}</b> ${esc(x.title||"")} ${esc(x.phone||"")} ${esc(x.email||"")}</div>`).join("")}</details>`:""}
 ${d.desc?`<p class="mute" style="white-space:pre-wrap">${esc(d.desc)}</p>`:""}</section>`}
const fieldName=k=>{try{const cfg=C.fieldsCfg&&C.fieldsCfg();const f=(cfg||[]).find(x=>x.k===k);return f?f.n:k.replace(/^close_/,"").replace(/_/g," ")}catch(e){return k}};
async function join(cid){
 try{S.agent=await api("POST","/api/dialer/agent/join",{campaign:cid})}catch(e){toast(e.message);return}
 await connectAgent();
}
/* Start calling: from the Leads list (leadIds, in the list's order) or the Calls list (its filters). */
/* ---------- Start calling: the normal phone calls a list one after another (no dialer, no campaign) ----------
   You hear each call ring. After each call pick how it went (one click) and the next call starts. */
async function startCalling(body,count,what){
 if(!ready()){toast("No phone provider is set up yet. An admin can add one under Admin > Phone setup.");return}
 if(S.agentOn()){toast("You're signed in to the dialer. Sign out of the dialer first.");return}
 if(S.run&&!confirm("You're already calling a list. Stop it and start this one?"))return;
 const n=Math.min(count,1000),h=S.me.hours||{};
 const key=body.listKey||(body.calls?"calls:"+JSON.stringify(body.calls):"leads:"+(body.leadIds||[]).join(",")),remember=placeOn();
 const saved=loadPlace(key),doneN=saved?Object.keys(saved.done).length:0;
 const resumeBox=saved&&doneN?`<div class="box" style="border:2px solid var(--yel);margin:0 0 12px;padding:10px 12px"><b>You've already started this list.</b>
   <div class="mute" style="font-size:14px">${doneN.toLocaleString()} of ${Number(saved.total||n).toLocaleString()} called${saved.last?`, last on ${esc(new Date(saved.last).toLocaleString([], {month:"short",day:"numeric",hour:"numeric",minute:"2-digit"}))}`:""}. Resume skips the ones already called.</div></div>`:"";
 openModal(`Call ${n} ${what}`,`${resumeBox}<p>Your phone calls them one after another, in the order shown${count>1000?" (the first 1,000)":""}. You hear each call ring. You stay on this page; the lead being called is highlighted.</p>
  <p class="mute">After each call, click how it went: it's saved to the lead and the next call starts. Skip passes on one; Pause and Stop are in the bar at the bottom.</p>
  <form id="qs" class="ce-form" style="max-width:none"><label class="cb"><input type="checkbox" name="hours" checked> Skip leads outside calling hours (${esc(h.start||"08:00")}–${esc(h.end||"21:00")} in the lead's time zone)</label>
  ${body.calls?"":`<label class="cb"><input type="checkbox" name="every" ${localStorage.getItem("crm.callAllNumbers")!=="0"?"checked":""}> Call every number on each lead, in contact order. After No answer, Left voicemail, Busy, Wrong number or no connect, it calls the lead's next number.</label>`}
  <label class="cb"><input type="checkbox" name="auto" checked> Start the next call by itself after I pick a result</label>
  <label class="cb"><input type="checkbox" name="remember" ${remember?"checked":""}> Save my place in this list, so I can pick up where I left off</label>
  <div class="btns">${resumeBox?`<button class="pri" value="resume">▶ Resume where I left off</button><button value="restart">↺ Start from the beginning</button>`:`<button class="pri" value="start">📞 Start calling</button>`}<button type="button" class="ghost" data-phclose>Cancel</button></div></form>`);
 $q("#qs").onsubmit=async e=>{e.preventDefault();const f=e.target,how=(e.submitter&&e.submitter.value)||(resumeBox?"resume":"start"),bs=[...f.querySelectorAll("button[value]")];bs.forEach(x=>x.disabled=true);
  const rem=f.remember.checked;setPlaceOn(rem);const every=!!(f.every&&f.every.checked);if(f.every)localStorage.setItem("crm.callAllNumbers",every?"1":"0");
  try{if(!body.calls&&C.leadsOf)await C.leadsOf(body.leadIds||[]);const items=body.calls?await callItems(body.calls):leadItems(body.leadIds||[],every);
   if(!items.length){toast("None of these have a phone number.");bs.forEach(x=>x.disabled=false);return}
   const resume=how==="resume"&&saved;if(!resume||!rem)clearPlace(key);
   const prev=resume?{...saved.done}:{};
   closeModal();S.run={items,i:-1,res:{...prev},prev:new Set(Object.keys(prev)),key,name:body.listName||what,remember:rem,hours:f.hours.checked,auto:f.auto.checked,phase:"gap",skipped:0,fails:0};
   if(resume)toast(`Resuming: ${Object.keys(prev).length} already called`);runNext()}catch(err){bs.forEach(x=>x.disabled=false);toast(err.message)}}}
/* Saved place in a list: which leads were already called, kept in this browser for each person and list. */
const PLACE_MAX=30,placeStore=()=>"crm.callPlaces."+(C.me||"me");
const hashKey=s=>{let h=5381;for(let i=0;i<s.length;i++)h=(h*33^s.charCodeAt(i))>>>0;return h.toString(36)+"_"+s.length};
function readPlaces(){try{return JSON.parse(localStorage.getItem(placeStore())||"{}")||{}}catch(e){return{}}}
function writePlaces(p){const ks=Object.keys(p).sort((a,b)=>(p[b].last||0)-(p[a].last||0));for(const k of ks.slice(PLACE_MAX))delete p[k];try{localStorage.setItem(placeStore(),JSON.stringify(p))}catch(e){}}
const placeOn=()=>localStorage.getItem("crm.callRememberPlace")!=="0",setPlaceOn=v=>localStorage.setItem("crm.callRememberPlace",v?"1":"0");
function loadPlace(key){if(!placeOn())return null;const p=readPlaces()[hashKey(key)];return p&&p.done?p:null}
function clearPlace(key){const p=readPlaces();if(p[hashKey(key)]){delete p[hashKey(key)];writePlaces(p)}}
/* Leads skipped for calling hours aren't counted as called, so Resume tries them again. */
function savePlace(R){if(!R||!R.remember)return;const done={};for(const [k,v] of Object.entries(R.res))if(!/^Skipped: /.test(v))done[k]=v;
 const p=readPlaces(),left=R.items.some(x=>!done[x.key]);if(!Object.keys(done).length||!left){delete p[hashKey(R.key)]}else p[hashKey(R.key)]={name:R.name,done,total:R.items.length,i:R.i,last:Date.now()};writePlaces(p)}
/* Every number on a lead in contact order (as dragged in the lead window): each contact's main phone, then its other phones. */
function leadNums(l){const out=[],seen=new Set();
 for(const c of C.contactsOf(l))for(const p of [c.phone,...(c.otherPhones||[])]){const d=String(p||"").replace(/\D/g,"").slice(-10);if(!d||seen.has(d))continue;seen.add(d);out.push({to:p,contact:c.name||""})}return out}
function leadItems(ids,every){const by=new Map((C.leads||[]).map(l=>[l.id,l]));const out=[];
 for(const id of ids.slice(0,1000)){const l=by.get(id);if(!l)continue;const nums=leadNums(l);if(!nums.length)continue;
  out.push({key:id,leadId:id,leadName:l.name||"",contact:nums[0].contact,to:nums[0].to,nums:every?nums:null,ni:0})}return out}
/* Results that mean nobody was reached: with "every number" on, the same lead's next number is called. */
const NEXT_NUM=new Set(["No answer","Left voicemail","Busy","Wrong number","Didn't connect"]);
async function callItems(q){const out=[],seen=new Set();
 for(let off=0;off<5000&&out.length<1000;off+=50){const p=new URLSearchParams({offset:off,...q});[...p.keys()].forEach(k=>{if(!p.get(k))p.delete(k)});
  const d=await api("GET","/api/phone/calls?"+p);for(const r of d.rows||[]){const n=r.direction==="in"?r.from:r.to;if(!n||seen.has(n))continue;seen.add(n);out.push({key:n,leadId:r.leadId||"",leadName:r.leadName||"",contact:r.contact||"",to:n})}
  if(off+50>=d.total)break}return out}
const runCur=()=>S.run&&S.run.items[S.run.i];
async function runNext(){const R=S.run;if(!R)return;clearTimeout(R.t);
 for(;;){R.i++;const it=R.items[R.i];if(!it){R.phase="done";savePlace(R);paintRun();return}
  if(R.prev&&R.prev.has(it.key))continue;
  if(R.hours){try{const h=await api("GET","/api/phone/hours?n="+encodeURIComponent(it.to));if(!h.inHours){R.res[it.key]=`Skipped: ${h.local} there`;R.skipped++;continue}}catch(e){}}
  break}
 if(S.run!==R)return;R.phase="calling";R.placed=Date.now();paintRun();const it=runCur();
 await call({to:it.to,leadId:it.leadId,leadName:it.leadName,contact:it.contact});paintRun()}
/* Called whenever the phone panel repaints: follows the call from ringing to wrap-up to the next one. */
function runWatch(){const R=S.run;if(!R)return;
 const busy=S.call||S.callRow&&!S.callRow.endedAt&&S.callRow.status!=="logged"||S.pending;
 if(R.phase==="calling"){
  if(S.wrap){if(R.skipping){R.skipping=0;S.wrap=null;runDone("Skipped");return}R.phase="wrap";paintRun();return}
  if(!busy&&Date.now()-R.placed>1500){R.fails++;runDone("Didn't connect");return}}
 if(R.phase==="wrap"&&!S.wrap)runDone(R.label||"Called")}
function runDone(label){const R=S.run;if(!R)return;const it=runCur();
 const more=it&&it.nums&&NEXT_NUM.has(label)&&it.ni<it.nums.length-1;
 if(more){it.ni++;it.to=it.nums[it.ni].to;it.contact=it.nums[it.ni].contact;R.i--}  /* runNext steps forward again, onto this same lead's next number */
 else if(it)R.res[it.key]=label;R.label="";if(label!=="Didn't connect")R.fails=0;savePlace(R);
 if(R.fails>=3){R.phase="paused";R.why="The last 3 calls didn't connect. Check the phone, then Resume.";paintRun();return}
 if(R.stopAfter||!R.auto){R.stopAfter=0;R.phase="paused";paintRun();return}
 R.phase="gap";R.t=setTimeout(runNext,1500);paintRun()}
async function saveWrap(disp){const w=S.wrap,R=S.run;if(!w)return;const notes=($q("#qc-bar [name=notes]")||{}).value||S.wrap.notes||"";
 if(w.id){try{await api("PATCH","/api/phone/calls/"+w.id,{disposition:disp,notes,log:true,seen:true})}catch(err){toast(err.message);return}}
 if(R)R.label=disp;S.wrap=null;S.notes="";$q("#ph-panel").classList.remove("open");toast("Saved: "+disp);paintDock()}
function paintRun(){let el=$q("#qc-bar");const R=S.run;
 if(!R){if(el)el.remove();markRun();return}
 if(!el){document.body.insertAdjacentHTML("beforeend",`<div id="qc-bar" role="region" aria-label="Calling a list"></div>`);el=$q("#qc-bar");el.addEventListener("click",runClick)}
 markRun();const it=runCur(),n=R.items.length,done=R.phase==="done";
 const lbl={calling:S.startT?"On a call":"Ringing…",wrap:"How did it go?",gap:"Next call…",paused:"Paused",done:`All done ✓ ${Object.keys(R.res).length} called${R.skipped?`, ${R.skipped} skipped (outside calling hours)`:""}`}[R.phase];
 const key=JSON.stringify([R.phase,R.i,it&&it.ni,!!S.startT,R.why,R.stopAfter]);if(el.dataset.k===key)return;el.dataset.k=key;
 el.innerHTML=`<div class="qc-top"><span class="ph-dot ${R.phase==="calling"?"on":R.phase==="wrap"?"warn":""}"></span><b class="qc-st">${esc(lbl)}</b>
  ${it&&!done?`<span class="qc-who">${it.leadId?`<a href="${C.leadHref(it.leadId)}" title="Open the lead">${esc(it.leadName||it.contact||"Lead")}</a>`:esc(it.contact||it.leadName||"")}<span class="mute"> ${esc(it.contact&&it.leadName?it.contact+" · ":"")}${esc(pretty(it.to))}${it.nums&&it.nums.length>1?` · number ${it.ni+1} of ${it.nums.length}`:""}</span></span>`:`<span class="qc-who"></span>`}
  ${!done?`<span class="mute qc-n">${Math.max(R.i+1,1)} of ${n}</span>`:""}
  ${R.phase==="calling"?`<button class="sm ph-end" data-rhang>Hang up</button>`:""}
  ${!done&&R.phase!=="paused"?`<button class="ghost sm" data-rskip title="Skip to the next lead">Skip ⏭</button>`:""}
  ${R.phase==="paused"?`<button class="sm pri" data-rgo>${R.i<0?"Start":"Resume"}</button>`:R.phase==="gap"?`<button class="sm" data-rpause title="Stop dialing here. Resume carries on with the next lead.">⏸ Pause</button>`
   :R.phase==="calling"||R.phase==="wrap"?`<button class="sm ${R.stopAfter?"pri":""}" data-rpause aria-pressed="${!!R.stopAfter}" title="${R.stopAfter?"Click to keep dialing after this call":"Finish this call, then pause before the next one"}">${R.stopAfter?"⏸ Pausing after this call · undo":"⏸ Pause after this call"}</button>`:""}
  <button class="ghost sm" data-rstop>${done?"Close":"Stop"}</button>${R.why&&R.phase==="paused"?`<span class="qc-why">${esc(R.why)}</span>`:""}</div>
  ${R.phase==="wrap"?`<div class="qc-disp"><div class="qc-btns">${DISP.map(([v,nm])=>`<button type="button" class="sm ghost" data-rdisp="${esc(v)}">${esc(nm)}</button>`).join("")}</div>
   <div class="qc-row"><input name="notes" placeholder="Notes (optional, saved with the result)"><span class="mute" style="font-size:13px">Click a result: it's saved to the lead${R.auto?" and the next call starts":""}.</span></div></div>`:""}`;
}
/* Mark the lead being called, and the ones already called with how it went, in the list on screen. */
function markRun(){let st=$q("#qc-style");if(!st){st=document.createElement("style");st.id="qc-style";document.head.appendChild(st)}
 const R=S.run;if(!R){st.textContent="";return}
 const it=runCur(),k=JSON.stringify([R.i,R.phase,Object.keys(R.res).length]);if(st.dataset.k===k)return;st.dataset.k=k;
 const sel=key=>`tr.row[data-id="${CSS.escape(key)}"],.ph-list tr:has([data-redial="${CSS.escape(key)}"])`;let css="";
 const keys=Object.keys(R.res);
 if(keys.length)css+=keys.map(sel).join(",")+`{opacity:.55}`+keys.map(x=>`tr.row[data-id="${CSS.escape(x)}"] td:nth-child(2)::after{content:"  ✓ ${String(R.res[x]).replace(/["\\\n]/g,"")}";color:var(--mute);font-size:12px;white-space:nowrap}`).join("");
 if(it&&R.phase!=="done")css+=`${sel(it.key)}{opacity:1!important;outline:2px solid var(--teal);outline-offset:-2px;background:#2dd4bf1f!important}tr.row[data-id="${CSS.escape(it.key)}"] td:nth-child(2)::after{content:"  📞 ${R.phase==="wrap"?"how did it go?":R.phase==="calling"?"calling":"next"}";color:var(--teal);font-size:12px;font-weight:700}`;
 st.textContent=css;
 if(it&&R.scrolled!==R.i){R.scrolled=R.i;const r=document.querySelector(sel(it.key));if(r){const b=r.getBoundingClientRect();if(b.top<80||b.bottom>innerHeight-140)r.scrollIntoView({block:"center",behavior:"smooth"})}}}
async function runClick(e){const t=e.target,R=S.run;if(!R)return;
 const d=t.closest("[data-rdisp]");if(d){saveWrap(d.dataset.rdisp);return}
 if(t.closest("[data-rhang]")){hangup();return}
 if(t.closest("[data-rpause]")&&(R.phase==="calling"||R.phase==="wrap")){R.stopAfter=!R.stopAfter;paintRun();return}
 if(t.closest("[data-rskip]")){if(R.phase==="calling"&&(S.call||S.callRow)){R.skipping=1;hangup();return}if(R.phase==="wrap"){S.wrap=null;paintDock();runDone("Skipped");return}runDone("Skipped");return}
 if(t.closest("[data-rpause]")){clearTimeout(R.t);R.phase="paused";R.why=R.remember?"Your place in this list is saved.":"";paintRun();return}
 if(t.closest("[data-rgo]")){R.why="";R.fails=0;runNext();return}
 if(t.closest("[data-rstop]")){if(R.phase==="calling"&&(S.call||S.callRow)){if(!confirm("Hang up and stop calling this list?"))return;hangup()}clearTimeout(R.t);savePlace(R);if(R.remember&&R.phase!=="done"&&Object.keys(R.res).length)toast("Stopped. Your place is saved: Start calling on this list again to resume.");S.run=null;paintRun();return}}
async function connectAgent(){
 if(S.agent.provider==="twilio"){
  if(!S.dev||S.devState!=="on")await startDevice();
  if(S.devState!=="on"){toast("Couldn't connect the headset: "+(S.devErr||""));return}
  try{const c=await S.dev.connect({params:{mode:"agent",session:String(S.agent.session)}});S.agentCall=c;S.agentMuted=false;
   c.on("disconnect",()=>{if(S.agentCall===c)S.agentCall=null;if(S.agentOn()&&!S.held){toast("Your headset line dropped. Reconnecting…");setTimeout(reconnectAgent,1500)}})}catch(e){toast(e.message)}}
 startAgentLoop();paintDial();
}
/* ---------- Pause the dialer for an outside call ----------
   Signed in to the dialer and you call some other number: the dialer pauses ("Other call") and your headset line is
   released, so the phone is free. While S.held is set you can make (and take) as many other calls as you like.
   S.held.back: put you back in the dialer by itself once the call is done (after you save or skip its notes). */
const HOLD_REASON="Other call";
function heldLine(live){if(!S.held)return "";return `<div class="ph-held" style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:13px;padding:6px 8px;margin:0 0 8px;border:1px solid var(--yel);border-radius:8px">⏸ Dialer paused for your call${S.held.back?". You'll go back to it when this call is done.":"."}${live?"":` <button type="button" class="ghost sm" data-phback>Back to dialer</button>`}</div>`}
function holdPrompt(o){const a=S.agent||{};
 if(["reserved","on_call"].includes(a.state)){toast("You're on a dialer call. Hang it up first, then call this number.");return}
 if(a.state==="wrap"){toast("Save the result of your dialer call first, then call this number.");return}
 const back=localStorage.getItem("crm.dialerBack")!=="0";
 openModal("You're signed in to the dialer",`<p>Pause the dialer to call <b>${esc(pretty(o.to)||o.to)}</b>${o.contact||o.leadName?` (${esc(o.contact||o.leadName)})`:""}. Your headset line is released while you're on other calls, and no dialer calls come to you.</p>
  <form id="ph-holdf" class="ce-form" style="max-width:none"><label class="cb"><input type="checkbox" name="back" ${back?"checked":""}> Put me back in the dialer when I hang up</label>
  <p class="mute" style="font-size:13px;margin:0">Untick it to make several calls; then click Back to dialer (or Resume on the Dialer page) when you're done.</p>
  <div class="btns"><button class="pri" value="hold">⏸ Pause dialer and call</button><button value="leave">Sign out of the dialer and call</button><button type="button" class="ghost" data-phclose>Cancel</button></div></form>`);
 $q("#ph-holdf").onsubmit=async e=>{e.preventDefault();const f=e.target,how=(e.submitter&&e.submitter.value)||"hold",bk=f.back.checked;
  f.querySelectorAll("button").forEach(x=>x.disabled=true);localStorage.setItem("crm.dialerBack",bk?"1":"0");closeModal();
  if(how==="leave"){await astate({action:"leave"});if(S.agentOn()){toast("Couldn't sign you out of the dialer.");return}return call(o)}
  if(await holdDialer(bk))call(o)}}
async function holdDialer(back){
 try{S.agent=await api("POST","/api/dialer/agent/state",{action:"pause",reason:HOLD_REASON})}catch(e){toast(e.message);return false}
 if(S.agent.state!=="paused"){toast("The dialer couldn't pause right now. Try again in a moment.");if(C.view==="dialer")paintDial();return false}
 S.held={back};const c=S.agentCall;S.agentCall=null;
 if(c){await new Promise(r=>{let ok=0;const go=()=>{if(!ok){ok=1;r()}};try{c.on("disconnect",go);c.disconnect()}catch(e){go()}setTimeout(go,1500)})}
 if(C.view==="dialer")paintDial();return true}
/* After an outside call (its notes saved or skipped): back to the dialer if they asked for that. */
function heldDone(){if(!S.held||!S.held.back||S.wrap||S.call||S.callRow)return;resumeHeld()}
async function resumeHeld(){
 if(S.call||S.callRow&&!S.callRow.endedAt&&S.callRow.status!=="logged"){toast("Hang up your other call first.");return}
 if(S.wrap){toast("Save or skip the notes for your last call first.");return}
 S.held=null;
 /* headset line first, then ready: so a dialer call never comes in before you can hear it */
 if(S.agent&&S.agent.provider==="twilio"&&!S.agentCall){if(!S.dev||S.devState!=="on")await startDevice();await reconnectAgent();
  if(!S.agentCall){toast("Couldn't reconnect your headset, so the dialer stays paused. Try again from the Dialer page.");paintDock();if(C.view==="dialer")paintDial();return}}
 try{S.agent=await api("POST","/api/dialer/agent/state",{action:"ready"})}catch(e){toast(e.message);paintDock();return}
 if(S.agent.state==="offline"){stopAgentLoop();S.camps=null;toast("Your dialer session ended. Start dialing again from the Dialer page.");paintDock();if(C.view==="dialer")C.render();return}
 startAgentLoop();toast(S.agent.state==="ready"?"You're back in the dialer":"Dialer: "+(S.agent.stateLabel||S.agent.state));paintDock();if(C.view==="dialer")paintDial()}
async function reconnectAgent(){if(!S.agentOn()||S.agentCall||S.held||!S.dev)return;try{const c=await S.dev.connect({params:{mode:"agent",session:String(S.agent.session)}});S.agentCall=c;c.on("disconnect",()=>{if(S.agentCall===c)S.agentCall=null})}catch(e){}}
async function astate(body){if(body.action==="ready"&&S.held)return resumeHeld();if(body.action==="leave")S.held=null;try{S.agent=await api("POST","/api/dialer/agent/state",body)}catch(e){toast(e.message)}if(S.agent.state==="offline"){stopAgentLoop();if(S.agentCall){try{S.agentCall.disconnect()}catch(e){}S.agentCall=null};S.camps=null;if(C.view==="dialer")C.render();return}paintDial()}
async function dispose(){const f=$q("#dl-dispf");const fd=f?Object.fromEntries(new FormData(f)):{};
 const body={disposition:S.pick,notes:fd.notes||"",pauseAfter:!!fd.pauseAfter};if(fd.callbackAt)body.callbackAt=fd.callbackAt;
 try{S.agent=await api("POST","/api/dialer/agent/dispose",body);S.pick="";S.dnotes="";S.cbAt="";toast("Saved")}catch(e){toast(e.message)}paintDial()}
document.addEventListener("keydown",e=>{if(!S.agent||!S.agentOn())return;if(e.target.matches("input,textarea,select,[contenteditable]")||e.target.closest("#drawer")||document.querySelector(".ov.open"))return;
 if(C.view!=="dialer")return;
 if((e.key==="s"||e.key==="S")&&canSkip(S.agent)){e.preventDefault();skipLead();return}
 if(!["wrap","on_call"].includes(S.agent.state))return;
 const n=+e.key;if(n>=1&&n<=9){const d=(S.agent.campaign.dispositions||[])[n-1];if(d)pickDisp(d.k)}if(e.key==="Enter"&&S.pick){e.preventDefault();dispose()}});
const canSkip=a=>["reserved","on_call","wrap"].includes(a.state)||(a.state==="ready"&&!!a.lead);
async function skipLead(){try{S.agent=await api("POST","/api/dialer/agent/skip",{});S.pick="";S.dnotes="";S.cbAt="";toast("Skipped")}catch(e){toast(e.message)}paintDial()}
/* One click saves after the call (wrap-up). During the call it only selects, so a stray click can't hang up on someone.
   A call-back result needs a time first. */
function pickDisp(k){const f=$q("#dl-dispf");if(f){S.dnotes=f.notes.value;if(f.callbackAt)S.cbAt=f.callbackAt.value}S.pick=k;
 const d=((S.agent&&S.agent.campaign.dispositions)||[]).find(x=>x.k===k)||{};
 if(S.agent.state==="wrap"&&!d.callback){dispose();return}paintDial()}
/* The lead of the call, open in full beside the dialer (the CRM's own lead panel). */
const leadKnown=id=>C.serverLeads||(C.leads||[]).some(l=>l.id===id);
function syncLead(a){const on=C.view==="dialer"&&a.state&&a.state!=="offline";document.body.classList.toggle("dl-embed",!!on);
 if(!on){if(S.shownLead&&C.cur&&C.cur.id===S.shownLead)C.closeLead();S.shownLead="";return}
 const top=document.querySelector(".top");document.body.style.setProperty("--dl-top",Math.max(0,top?top.getBoundingClientRect().bottom:0)+"px");
 const id=a.lead&&a.lead.id;if(!id||id===S.shownLead)return;
 if(!leadKnown(id)){S.shownLead=id;return}
 if(C.leadDirty()){if(S.warnedDirty!==id){S.warnedDirty=id;toast("Save the open lead to see the next one beside the call.")}return}
 S.shownLead=id;C.openLead(id,{noFocus:true})}
window.addEventListener("hashchange",()=>setTimeout(()=>{if(C.view!=="dialer")document.body.classList.remove("dl-embed");else if(S.agent)syncLead(S.agent)},0));

/* ---------- campaigns ---------- */
async function loadCamps(){try{S.camps=await api("GET","/api/dialer/campaigns")}catch(e){S.camps={campaigns:[],error:e.message}}}
async function pCampaigns(P){
 if(!S.camps){P.innerHTML=`<p class="mute">Loading…</p>`;await loadCamps()}
 const id=+location.hash.split("/")[2];
 if(id)return pCampaign(P,id);
 const d=S.camps;
 P.innerHTML=`<section class="box"><div class="btns" style="justify-content:space-between;align-items:center;margin-bottom:10px"><h3 style="margin:0">Dialer campaigns</h3><button class="pri" data-dlcnew>+ New campaign</button></div>
 ${!d.providers.length?`<p class="warnc">No provider can dial yet. Connect Twilio (or Practice mode to try it) under <a href="#admin/phone">Admin > Phone setup</a>.</p>`:""}
 <div class="scroll"><table class="stack"><thead><tr><th>Name</th><th>Status</th><th>Mode</th><th>Leads</th><th>Today</th><th>Agents on</th><th></th></tr></thead><tbody>
 ${d.campaigns.map(c=>`<tr><td data-l="Name"><a href="#dialer/campaigns/${c.id}" class="lnk"><b>${esc(c.name)}</b></a>${(c.leadGroups&&c.leadGroups.length)?`<br><small class="mute">${esc(c.leadGroups.map(g=>g.name).join(", "))}</small>`:c.leadGroupName?`<br><small class="mute">${esc(c.leadGroupName)}</small>`:""}</td><td data-l="Status"><span class="st-pill st-${c.status}">${esc(c.status)}</span></td><td data-l="Mode">${esc(c.mode)}</td><td data-l="Leads">${c.queued}${c.stats?` <small class="mute">(${c.stats.due} ready)</small>`:""}</td>
 <td data-l="Today">${c.stats?`${c.stats.dialed} dialed · ${c.stats.connected} connected · ${c.stats.abandonRate}% abandoned`:""}</td><td data-l="Agents">${c.agentsOn}</td>
 <td>${c.status==="running"?`<button class="ghost sm" data-cact="pause" data-cid="${c.id}">Pause</button>`:`<button class="pri sm" data-cact="start" data-cid="${c.id}">Start</button>`} <a class="ebtn" href="#dialer/campaigns/${c.id}">Edit</a></td></tr>`).join("")||`<tr><td colspan="7" class="empty">No campaigns yet.</td></tr>`}</tbody></table></div></section>`;
}
async function pCampaign(P,id){
 if(!S.camp||S.camp.id!==id){P.innerHTML=`<p class="mute">Loading…</p>`;try{S.camp=await api("GET","/api/dialer/campaigns/"+id);S.queue=null;if(S.cgFor!==id){S.cgSel=new Set();S.cgq="";S.cgFor=id}}catch(e){P.innerHTML=esc(e.message);return}}
 const c=S.camp,st=c.stats,d=S.camps,tab=S.ctab;
 const T=[["general","General"],["leads",`Leads (${c.queued})`],["pacing","Pacing & abandons"],["amd","Answering machines"],["callerid","Caller ID"],["hours","Hours & retries"],["script","Script"],["disp","Dispositions"],["ai","AI agent"],["after","After the call"],["meet","Meetings"],["bcast","Voice broadcast"]];
 const numsOf=d.numbers.filter(n=>!c.provider||n.provider===c.provider);
 const users=(C.users||[]);
 const body={
 general:`<label>Name<input name="name" value="${esc(c.name)}"></label>
  <label>Dialing mode<select name="mode">${[["predictive","Predictive: dials several lines per agent, fastest"],["power","Power: one line per ready agent, never abandons"],["preview","Preview: agent sees the lead first, then clicks Call"],["ai","AI agent: the AI talks to everyone who answers (set it up in the AI agent tab)"],["broadcast","Voice broadcast: plays a recorded message, press 1 for an agent (set it up in the Voice broadcast tab)"]].map(([v,n])=>`<option value="${v}" ${c.mode===v?"selected":""}>${n}</option>`).join("")}</select></label>
  <label>Phone provider<select name="provider">${d.providers.map(p=>`<option value="${p.id}" ${c.provider===p.id?"selected":""}>${esc(p.name)}</option>`).join("")}</select></label>
  <label class="cb"><input type="checkbox" name="record" ${c.record?"checked":""}> Record calls</label>
  <label>Agents<span class="help">Nobody ticked: anyone who can use the dialer.</span><div class="chk">${users.map(u=>`<label><input type="checkbox" data-agent value="${esc(u.id)}" ${c.agents.includes(String(u.id))?"checked":""}>${esc(u.name)}</label>`).join("")}</div></label>`,
 leads:`<p class="mute">The queue is called in order. Leads already in it are skipped when you add again, so a lead in two groups is called once.</p>
  <h4 style="margin:12px 0 6px">Lead Groups in this campaign</h4>${groupsHtml(c)}
  <h4 style="margin:16px 0 6px">Add Lead Groups</h4>${groupPickHtml(c)}
  <p class="mute" style="font-size:13px">Tip: on the Leads page, select leads and use <b>📞 Add to dialer</b>.</p>
  <div class="btns" style="margin:10px 0"><button type="button" class="ghost sm" data-cact="recycle" data-cid="${c.id}">Call “out of attempts” again</button><button type="button" class="ghost sm" data-cact="reset" data-cid="${c.id}">Start the whole list over</button><button type="button" class="danger sm" data-cact="clear" data-cid="${c.id}">Empty the queue</button></div>
  <div class="btns" style="align-items:center"><select id="qst" style="width:auto"><option value="">Every status</option>${[["pending","Waiting"],["callback","Call back"],["done","Done"],["failed","Out of attempts"],["dnc","Do Not Call"],["skipped","Skipped"],["dialing","Dialing"],["connected","On a call"]].map(([v,n])=>`<option value="${v}" ${S.qst===v?"selected":""}>${n} ${st.queue[v]?"("+st.queue[v]+")":""}</option>`).join("")}</select><input type="search" id="qq" placeholder="Search queue" style="width:auto;flex:1" value="${esc(S.qq||"")}"><button type="button" class="ghost sm" data-qload>Show</button></div><div id="qbox" style="margin-top:8px">${S.queue?queueHtml():""}</div>`,
 pacing:`<label class="cb"><input type="checkbox" name="auto_ratio" ${c.auto_ratio?"checked":""}> Set lines per agent automatically from the answer rate</label>
  <label>${c.auto_ratio?"Starting lines per agent":"Lines per agent"}<input type="number" name="dial_ratio" step="0.1" min="1" max="20" value="${c.dial_ratio}"></label><label>Most lines per agent<input type="number" name="max_ratio" step="0.1" min="1" max="20" value="${c.max_ratio}"></label>
  <label>Abandon limit (%)<input type="number" name="max_abandon_pct" step="0.1" min="0" max="100" value="${c.max_abandon_pct??""}" placeholder="No limit"></label>
  <p class="help">Suggested: 3%, the US FCC limit over 30 days. Leave it empty for no limit. With a limit the dialer slows down when it gets close.</p>
  ${c.max_abandon_pct==null?`<p class="warn">No abandon limit is set. In the US the FCC limit is 3% of answered calls over 30 days, and calling cell phones with a dialer needs prior consent.</p>`:""}
  <label>Seconds an answered call waits for a free agent<input type="number" name="abandon_wait_secs" min="0" max="15" value="${c.abandon_wait_secs}"></label>
  <label>Abandon message (played when nobody is free)<textarea name="abandon_message" rows="3">${esc(c.abandon_message)}</textarea></label><p class="help">Suggested: say who is calling and give a number to call back or opt out.</p>
  <label>Wrap-up seconds<input type="number" name="wrap_secs" min="0" max="600" value="${c.wrap_secs}"></label><p class="help">0: the agent stays in wrap-up until they pick a disposition.</p>`,
 amd:`<label class="cb"><input type="checkbox" name="amd" ${c.amd?"checked":""}> Detect answering machines</label><p class="help">Adds about 2–4 seconds before a person is connected.</p>
  <label>When a machine answers<select name="amd_action">${[["hangup","Hang up (try again later)"],["voicemail","Leave a voicemail message"],["connect","Connect to an agent anyway"]].map(([v,n])=>`<option value="${v}" ${c.amd_action===v?"selected":""}>${n}</option>`).join("")}</select></label>
  <label>Voicemail message (read out)<textarea name="vm_drop_text" rows="4" placeholder="Hi, this is Adam from BillerBolt…">${esc(c.vm_drop_text)}</textarea></label><label>…or a recording link (mp3)<input name="vm_drop_url" value="${esc(c.vm_drop_url)}" placeholder="https://…/message.mp3"></label>`,
 callerid:`<label class="cb"><input type="checkbox" name="local_presence" ${c.local_presence?"checked":""}> Local presence: call from the number closest to the lead (same area code, then same state)</label>
  <label>Numbers to call from<span class="help">None ticked: every number marked for the dialer.</span><div class="chk" style="flex-direction:column">${numsOf.map(n=>`<label><input type="checkbox" data-cid-num value="${n.id}" ${c.caller_ids.includes(n.id)?"checked":""}>${esc(n.pretty)} ${esc(n.label)} <small class="mute">${esc(n.region)}${n.dialer?"":" · not marked for dialer"}</small></label>`).join("")||`<span class="mute">No numbers for this provider yet.</span>`}</div></label>`,
 hours:`<label class="cb"><input type="checkbox" name="calling_hours" ${c.calling_hours?"checked":""}> Only call inside these hours, in each lead's own time zone (suggested)</label>
  <div class="btns"><label>From<input type="time" name="hours_start" value="${esc(c.hours_start)}"></label><label>To<input type="time" name="hours_end" value="${esc(c.hours_end)}"></label></div>
  <label>Days<div class="chk">${["Mon","Tue","Wed","Thu","Fri","Sat","Sun"].map((n,i)=>`<label><input type="checkbox" data-day value="${i}" ${(c.days||[]).includes(i)?"checked":""}>${n}</label>`).join("")}</div></label><p class="help">None ticked: every day.</p>
  <label>Ring for (seconds)<input type="number" name="ring_timeout" min="10" max="60" value="${c.ring_timeout}"></label>
  <label>Most attempts per lead<input type="number" name="max_attempts" min="1" max="20" value="${c.max_attempts}"></label>
  <label>Minutes before calling again<input type="number" name="retry_minutes" min="0" max="10080" value="${c.retry_minutes}"></label>
  <label>Call again after<div class="chk">${[["no-answer","No answer"],["busy","Busy"],["machine","Answering machine"],["failed","Failed"],["abandoned","Abandoned"]].map(([v,n])=>`<label><input type="checkbox" data-retry value="${v}" ${(c.retry_on||[]).includes(v)?"checked":""}>${n}</label>`).join("")}</div></label>
  <label class="cb"><input type="checkbox" name="all_numbers" ${c.all_numbers?"checked":""}> Try every number on the lead, in contact order (each contact's main phone, then its other phones; drag contacts on the lead to change the order)</label>`,
 script:`<label>What agents see while they talk<textarea name="script" rows="14" style="font-size:15px">${esc(c.script)}</textarea></label><p class="help">Fill-ins: {{contact.first_name}} {{contact.name}} {{lead.name}} {{agent.first_name}} {{lead.phone}} and any custom field as {{lead.field_key}}. Add a fallback with a bar: {{contact.first_name|there}}.</p>`,
 ai:aiTab(c),
 after:afterTab(c),
 meet:meetTab(c),
 bcast:bcTab(c),
 disp:`<p class="mute">Shown as buttons after each call (keys 1–9). Pick what each one does to the lead.</p><div id="drows">${c.dispositions.map(dRow).join("")}</div><button type="button" class="ghost sm" data-dadd>+ Add disposition</button>`};
 P.innerHTML=`<section class="box"><div class="btns" style="align-items:center;margin-bottom:10px"><a href="#dialer/campaigns" class="ebtn">‹ Campaigns</a><h3 style="margin:0;flex:1">${esc(c.name)} <span class="st-pill st-${c.status}">${esc(c.status)}</span></h3>
 ${c.status==="running"?`<button class="ghost" data-cact="pause" data-cid="${c.id}">Pause</button>`:`<button class="pri" data-cact="start" data-cid="${c.id}">Start</button>`}${c.status!=="done"?`<button class="ghost" data-cact="finish" data-cid="${c.id}">Finish</button>`:""}<a class="ebtn" href="#dialer/monitor">Live monitor</a><button class="danger sm" data-dlcdel="${c.id}">Delete</button></div>
 <div class="dl-tiles"><div class="box"><b>${c.queued}</b><small>in queue</small></div><div class="box"><b>${st.due}</b><small>ready to call now</small></div><div class="box"><b>${st.dialed}</b><small>dialed today</small></div><div class="box"><b>${st.connected}</b><small>connected today</small></div><div class="box ${c.max_abandon_pct!=null&&st.abandonRate30>c.max_abandon_pct?"bad":""}"><b>${st.abandonRate30}%</b><small>abandoned (30 days)</small></div></div>
 <div class="ce-tabs">${T.map(([k,n])=>`<button type="button" data-ctab="${k}" aria-pressed="${tab===k}">${n}</button>`).join("")}</div>
 <form id="ce" class="ce-form">${body[tab]}${tab!=="leads"?`<div class="btns"><button class="pri">Save</button></div>`:""}</form></section>`;
}
/* AI agent settings. Voices and samples come from Admin > AI calling (Mistral or ElevenLabs, whichever is chosen there). */
function aiTab(c){
 if(!S.aiv){S.aiv={loading:true};api("GET","/api/ai/voices").then(x=>{S.aiv=x}).catch(e=>{S.aiv={voices:[],error:e.message}}).finally(()=>{if(S.ctab==="ai")C.render()})}
 const v=S.aiv,vs=v.voices||[],dv=v.defaultVoice||{},owner=C.meInfo&&C.meInfo.role==="owner";
 const has=vs.some(x=>x.id===c.ai_voice_id);
 const on=c.mode==="ai",ph=esc(localStorage.getItem("crm.aiSetupPhone")||"");
 return `<div class="pcard ai-switch ${on?"on":""}"><label class="cb" style="font-size:18px;font-weight:800;color:var(--ink);gap:12px"><input type="checkbox" data-aion ${on?"checked":""} style="width:26px;height:26px"> AI agent makes the calls on this campaign</label>
  <p class="help" style="margin:6px 0 0">${on?`<span class="okc">On.</span> When the campaign runs, the AI calls the leads, talks to whoever answers, and hands the call to a person when needed. No agents need to be signed in.`:`Off. People make the calls (${esc(({predictive:"predictive",power:"power",preview:"preview"})[c.mode]||c.mode)} mode). Tick the box to let the AI make them instead.`} Saved as soon as you click. Keys and the voice library are in <a href="#admin/ai" class="lnk">Admin > AI calling</a>.</p></div>
  <div class="pcard" style="margin:12px 0"><h4 style="margin:0 0 4px">Test this campaign on your phone</h4><p class="help" style="margin:0 0 8px">The AI calls your number exactly like a lead would hear it: the disclosure line, the opening line, your instructions, the voice, and the transfer rules. Your changes below are saved first.</p>
   <div class="btns" style="align-items:center"><input type="tel" data-setupto placeholder="Your phone, e.g. 858-583-6130" value="${ph}" style="flex:1 1 200px;width:auto" aria-label="Your phone number for test calls"><button type="button" class="pri" data-aitestc>📞 Call me as a lead</button><button type="button" class="ghost" data-aipractice-c>🎙 Try it in the browser</button></div></div>
  <details class="pcard" style="margin:0 0 12px"><summary style="font-weight:800;cursor:pointer">Set it up by talking</summary><p class="help" style="margin:8px 0">The AI asks you about this campaign (goal, opening, what to say, transfers, results, hours, voice) and fills in these settings as you go. You check them, then click Apply. Uses the phone number above.</p>
   <div class="btns"><button type="button" class="ghost sm" data-aisetup="call">📞 Call me to set it up</button><button type="button" class="ghost sm" data-aisetup="browser">🎙 Set it up in the browser</button></div></details>
  <label>Voice<div class="btns" style="align-items:center"><select name="ai_voice_id" style="flex:1 1 220px;width:auto">${v.loading?`<option value="${esc(c.ai_voice_id)}">Loading voices…</option>`:`<option value="">Default voice${dv.id?" ("+esc(dv.name||dv.id)+")":""}</option>${!has&&c.ai_voice_id?`<option value="${esc(c.ai_voice_id)}" selected>${esc(c.ai_voice_name||c.ai_voice_id)}</option>`:""}${vs.map(x=>`<option value="${esc(x.id)}" ${c.ai_voice_id===x.id?"selected":""}>${esc(x.name)}${(x.languages||[]).length?" · "+esc(x.languages.join(", ")):""}${x.gender?" · "+esc(x.gender):""}</option>`).join("")}`}</select><button type="button" class="ghost sm" data-aiplay>▶ Play</button></div></label>
  ${v.error?`<p class="help">${esc(v.error)}</p>`:v.source==="presets"?`<p class="help">Showing the built-in voice list. ${esc(v.error||"")}</p>`:""}
  <label>Opening line<textarea name="ai_opening_line" rows="2" placeholder="I'm calling about your fuel card account. Is now a good time?">${esc(c.ai_opening_line)}</textarea></label><p class="help">Said right after the AI disclosure line from Admin > AI calling.</p>
  <label>Instructions for the AI<textarea name="ai_script" rows="10" style="font-size:15px" placeholder="You are calling for BillerBolt. Be brief and friendly. Ask if they… Never promise prices.">${esc(c.ai_script)}</textarea></label><p class="help">Fill-ins: {{contact.first_name}} {{contact.name}} {{lead.name}} {{lead.phone}} and any custom field as {{lead.field_key}}.</p>
  <label>Goal<input name="ai_goal" value="${esc(c.ai_goal)}" placeholder="Book a callback with a sales rep"></label>
  <label>Hand the call to a person<select name="ai_transfer_to">${[["agents","The next free agent on this campaign"],["number","A phone number"],["none","Don't transfer"]].map(([k,n])=>`<option value="${k}" ${c.ai_transfer_to===k?"selected":""}>${n}</option>`).join("")}</select></label>
  <label>Transfer phone number<input name="ai_transfer_number" type="tel" value="${esc(c.ai_transfer_number)}" placeholder="Used when the choice above is a phone number"></label>
  <label>Longest AI call (minutes)<input type="number" name="ai_max_minutes" min="1" max="60" value="${c.ai_max_minutes}"></label>
  <label>Concurrent AI calls<input type="number" name="ai_concurrent" min="1" max="50" value="${c.ai_concurrent||3}"></label><p class="help">How many calls the AI has going at once (ringing or talking). Still limited by the provider's calls per second, calling hours, Do Not Call and retries.</p>
  ${consentBox(c)}
  <p class="help" style="margin-top:12px">What the AI finds out and the follow-up email it writes are set in the <button type="button" class="ghost sm" data-ctab="after">After the call</button> tab.</p>`}
/* Who AI and broadcast calls may go to. Consent, or a landline (looked up), and where everyone else goes. */
function consentBox(c){const owner=C.meInfo&&C.meInfo.role==="owner",others=((S.camps&&S.camps.campaigns)||[]).filter(x=>x.id!==c.id&&!["ai","broadcast"].includes(x.mode));
 return `<div class="pcard" style="margin-top:14px"><h4 style="margin:0 0 4px">Who these calls may go to</h4>
  <label class="cb"><input type="checkbox" name="ai_consent_only" ${c.ai_consent_only?"checked":""}> Only call contacts with consent (suggested)</label>
  <label class="cb"><input type="checkbox" name="consent_landlines" ${c.consent_landlines!==false?"checked":""} ${c.ai_consent_only?"":"disabled"}> Landlines checked by Twilio OK</label>
  <label style="margin-top:18px">Leads these calls can't go to<select name="nonconsent_campaign_id"><option value="">Skip them</option>${others.map(x=>`<option value="${x.id}" ${+c.nonconsent_campaign_id===x.id?"selected":""}>Move to “${esc(x.name)}” for people to call</option>`).join("")}</select></label>
  <div class="help" style="margin-top:22px;line-height:1.6">
   <p style="margin:0 0 10px">Each number is looked up once with Twilio to see if it's a landline, cell or internet phone (about $0.008 each).</p>
   <p style="margin:0 0 10px">Cell phones and internet (VoIP) numbers still need consent: tick “Agreed to AI calls” on the contact.</p>
   <p style="margin:0">In the US, AI-voice and recorded calls to cell phones need prior express consent (written consent for sales calls).${owner?"":" Only the Owner can turn consent off."}</p></div></div>`}
/* Voice broadcast: a recorded message, press 1 for an agent, press 9 to opt out, voicemail drop on machines. */
function bcTab(c){const on=c.mode==="broadcast";
 return `${on?"":`<p class="warn">This campaign isn't a voice broadcast. Set Dialing mode to “Voice broadcast” in the General tab to use these settings.</p>`}
  <label class="cb"><input type="checkbox" name="bc_voicemail_only" ${c.bc_voicemail_only?"checked":""}> Voicemail only: leave the message on answering machines; people who answer hear the short line below and the call ends</label>
  <label>Message people hear (read out)<textarea name="bc_message_text" rows="5" placeholder="Hi, this is Adam from BillerBolt with a quick update on fuel card pricing…">${esc(c.bc_message_text)}</textarea></label>
  <label>…or a recording link (mp3)<input name="bc_message_url" value="${esc(c.bc_message_url)}" placeholder="https://…/broadcast.mp3"></label>
  <p class="help">Start by saying who is calling (the law requires it for recorded calls). After the message they hear “Press 1 to speak with someone now. To stop receiving these calls, press 9.” Pressing 9 adds them to Do Not Call.</p>
  <label class="cb"><input type="checkbox" name="bc_press1" ${c.bc_press1!==false?"checked":""}> Press 1 to talk to an agent signed in to this campaign</label>
  <label>If nobody is free when they press 1<input name="bc_no_agent_text" value="${esc(c.bc_no_agent_text)}"></label><p class="help">A call-back task is made for the campaign owner.</p>
  <label>Voicemail message (read out)<textarea name="vm_drop_text" rows="4" placeholder="Hi, this is Adam from BillerBolt…">${esc(c.vm_drop_text)}</textarea></label><label>…or a recording link (mp3)<input name="vm_drop_url" value="${esc(c.vm_drop_url)}" placeholder="https://…/voicemail.mp3"></label>
  <p class="help">Left after the beep when a machine answers. Empty: hang up on machines.</p>
  <label>People answering (short line, voicemail-only mode)<textarea name="abandon_message" rows="2">${esc(c.abandon_message)}</textarea></label>
  <label>Calls at once<input type="number" name="ai_concurrent" min="1" max="100" value="${c.ai_concurrent||3}"></label><p class="help">How many broadcast calls ring or play at the same time. Agents aren't needed unless you use press 1.</p>
  ${consentBox(c)}`}
/* "After the call" tab: what the AI finds out on each call, and the follow-up email it drafts or sends. */
function colRow(x){return `<div class="drow"><input data-coln value="${esc(x.n||"")}" placeholder="e.g. Monthly fuel spend" aria-label="What to find out"><label class="cb" style="flex:0 0 auto;margin:0"><input type="checkbox" data-cola ${x.ask?"checked":""}> AI asks for it</label><button type="button" class="ghost sm" data-coldel aria-label="Remove">✕</button></div>`}
/* "Meetings" tab: the AI books video meetings on a calendar, and can put its callbacks on the calendar. */
function meetTab(c){const days=c.ai_book_days||[0,1,2,3,4],people=(C.users||[]);
 return `<div class="pcard"><h4 style="margin:0 0 4px">Book meetings during the call</h4>
  <label class="cb"><input type="checkbox" name="ai_book" ${c.ai_book?"checked":""}> When someone wants a meeting, the AI checks the calendar, offers times and books it</label>
  <p class="help">The AI offers two open times in the caller's own time zone, gets their email, and books it. The meeting shows on the Calendar, as a task, and on the lead's timeline. If the host connected Google or Outlook in Calendar, it goes on their calendar with a Google Meet or Teams link and the contact gets the invitation by email. Callbacks stay tasks, as before.</p>
  <label>Whose calendar<select name="ai_book_user_id"><option value="">The lead's owner (or the campaign owner)</option>${people.map(u=>`<option value="${esc(u.id)}" ${String(c.ai_book_user_id||"")===String(u.id)?"selected":""}>${esc(u.name)}</option>`).join("")}</select></label>
  <label>Meeting length (minutes)<input type="number" name="ai_book_minutes" min="10" max="240" step="5" value="${c.ai_book_minutes||30}"></label>
  <label>Earliest booking (hours from now)<input type="number" name="ai_book_notice" min="0" max="168" value="${c.ai_book_notice??2}"></label>
  <label>Meetings from<input type="time" name="ai_book_start" value="${esc(c.ai_book_start||"09:00")}"></label>
  <label>Meetings end by<input type="time" name="ai_book_end" value="${esc(c.ai_book_end||"17:00")}"></label>
  <p class="help" style="margin-top:0">Hours are in the CRM's time zone. The AI never offers a time before 8 AM or after 8 PM where the caller is.</p>
  <label>Days<div class="chk">${["Mon","Tue","Wed","Thu","Fri","Sat","Sun"].map((n,i)=>`<label><input type="checkbox" data-bday value="${i}" ${days.includes(i)?"checked":""}>${n}</label>`).join("")}</div></label>
  <label>Meeting title<input name="ai_book_title" maxlength="200" value="${esc(c.ai_book_title??"Intro call: {{lead.name}}")}"></label>
  <label>Meeting link when the host has no Google or Outlook calendar connected (optional)<input name="ai_book_link" placeholder="https://zoom.us/j/..." value="${esc(c.ai_book_link||"")}"></label>
 </div>
 <div class="pcard" style="margin-top:14px"><h4 style="margin:0 0 4px">Callbacks</h4>
  <label class="cb"><input type="checkbox" name="ai_callback_calendar" ${c.ai_callback_calendar?"checked":""}> Also put the AI's callbacks on the calendar</label>
  <p class="help">When someone asks the AI to call back later, it's a task as always and the AI makes the call. With this on, it also shows on the host's calendar as a 15-minute entry, marked done when the call happens.</p></div>`}
function afterTab(c){
 if(!S.mailOpts){S.mailOpts={loading:true};Promise.all([api("GET","/api/mail/templates").catch(()=>[]),api("GET","/api/mail/meta").catch(()=>({accounts:[]}))]).then(([t,m])=>{S.mailOpts={tpls:t||[],accts:(m.accounts||[])}}).finally(()=>{if(S.ctab==="after")C.render()})}
 const o=S.mailOpts,outs=c.ai_email_outcomes||[],mode=c.ai_email_mode||"off",style=c.ai_email_style||"adapt";
 return `<div class="pcard"><h4 style="margin:0 0 4px">What the AI finds out on each call</h4>
  <p class="help" style="margin:0 0 8px">After every answered call the AI reads the conversation and saves these on the lead: an email address goes on the contact, everything else on the lead's timeline (and as fields you can use in templates, like <code>{{lead.ai_best_time_to_call_back}}</code>). Tick <b>AI asks for it</b> to have the AI bring it up on the call; otherwise it's only saved when they mention it.</p>
  <div id="colrows">${(c.ai_collect||[]).map(colRow).join("")}</div><button type="button" class="ghost sm" data-coladd>+ Add something to find out</button></div>
 <div class="pcard" style="margin-top:14px"><h4 style="margin:0 0 4px">Follow-up email after the call</h4>
  <label>After each answered call<select name="ai_email_mode">${[["off","Don't write an email"],["review","Write a draft and keep it for review (suggested)"],["auto","Write it and send it automatically"]].map(([k,n])=>`<option value="${k}" ${mode===k?"selected":""}>${n}</option>`).join("")}</select></label>
  <p class="help">Drafts wait in <a class="lnk" href="#email/review">Email → To review</a>, where you can edit, send or discard them. Test calls to your own phone always make a draft (marked [Test]) so you can see what it would send.</p>
  <p style="margin:10px 0 4px;font-weight:600">How the AI writes it</p><div class="chk" style="flex-direction:column">${[["fill","Use the template as it is","only fills in names and details from the call"],["adapt","Follow the template, adjust a little","rewords a sentence or two to fit the call (suggested)"],["free","Write freely","its own words, guided by the template and your notes; a template is optional"]].map(([k,n,h])=>`<label><input type="radio" name="ai_email_style" value="${k}" ${style===k?"checked":""}> <b>${n}</b> <small class="mute">${h}</small></label>`).join("")}</div>
  <label>Email template<select name="ai_email_tpl" data-search><option value="">No template</option>${o.loading?(c.ai_email_tpl?`<option value="${c.ai_email_tpl}" selected>Loading…</option>`:""):(o.tpls||[]).map(t=>`<option value="${t.id}" ${+c.ai_email_tpl===t.id?"selected":""}>${esc((t.category?t.category+" · ":"")+t.name)}</option>`).join("")}</select></label>
  <label>Notes for the AI<textarea name="ai_email_brief" rows="3" placeholder="e.g. Thank them for their time, recap what they asked for, link the pricing page, offer a 10-minute call this week.">${esc(c.ai_email_brief||"")}</textarea></label>
  <label>Send from<select name="ai_email_from"><option value="">The lead owner's mailbox</option>${o.loading?(c.ai_email_from?`<option value="${c.ai_email_from}" selected>Loading…</option>`:""):(o.accts||[]).map(a=>`<option value="${a.id}" ${+c.ai_email_from===a.id?"selected":""}>${esc(a.label||a.email)}${a.label?" ("+esc(a.email)+")":""}</option>`).join("")}</select></label>
  <p style="margin:10px 0 4px;font-weight:600">Only when the call ends as</p><div class="chk">${(c.dispositions||[]).filter(d=>!d.dnc).map(d=>`<label><input type="checkbox" data-aiout value="${esc(d.k)}" ${outs.includes(d.k)?"checked":""}>${esc(d.n)}</label>`).join("")}</div><p class="help">Tick none for every answered call (never after Do Not Call). The AI never mentions it's an AI and never promises anything that wasn't said on the call.</p></div>`}
const ACTS=[["done","Lead is finished"],["retry","Call again later"],["callback","Schedule a call back"],["next_number","Try the next number"],["dnc","Add to Do Not Call"]];
function dRow(d){const act=d.dnc?"dnc":d.callback?"callback":d.next_number?"next_number":d.retry?"retry":"done";
 return `<div class="drow"><input data-dn value="${esc(d.n)}" aria-label="Name"><select data-da aria-label="Then">${ACTS.map(([v,n])=>`<option value="${v}" ${act===v?"selected":""}>${n}</option>`).join("")}</select><select data-ds aria-label="Move lead to stage"><option value="">Stage: no change</option>${(C.stages()||[]).map(s=>`<option value="${esc(s.k)}" ${d.stage===s.k?"selected":""}>Stage: ${esc(s.n)}</option>`).join("")}</select><button type="button" class="ghost sm" data-ddel aria-label="Remove">✕</button></div>`}
function groupsHtml(c){const gs=c.leadGroups||[];if(!gs.length)return `<p class="mute" style="font-size:14px">None yet. Tick one or more Lead Groups below and add them.</p>`;
 return `<div class="scroll"><table class="stack" id="cgl"><thead><tr><th>Lead Group</th><th>In the queue</th><th>Still to call</th><th>Added</th><th></th></tr></thead><tbody>${gs.map(g=>`<tr><td data-l="Lead Group"><b>${esc(g.name)}</b>${g.legacy?` <small class="mute">(before groups were tracked)</small>`:""}</td><td data-l="In the queue">${g.inQueue}</td><td data-l="Still to call">${g.waiting}</td><td data-l="Added">${g.at?dt(g.at):""}</td><td>${g.legacy?"":`<button type="button" class="ghost sm" data-cgdel="${esc(g.id)}" data-name="${esc(g.name)}" data-n="${g.inQueue}" data-wait="${g.waiting}" title="Take this group's leads out of the queue" aria-label="Remove ${esc(g.name)}">✕</button>`}</td></tr>`).join("")}</tbody></table></div>`}
function groupPickHtml(c){const on=new Set((c.leadGroups||[]).map(g=>g.id));const sel=S.cgSel||(S.cgSel=new Set());
 const opts=[{id:"all",name:"All leads I can see"},...C.orderedViews().map(v=>({id:v.id,name:v.name}))];
 return `<input type="search" id="cgq" placeholder="Find a Lead Group" value="${esc(S.cgq||"")}" style="margin-bottom:6px">
  <div id="cgbox" class="chk" style="flex-direction:column;flex-wrap:nowrap;max-height:240px;overflow:auto;border:1px solid var(--line);border-radius:8px;padding:8px 12px;gap:6px">${opts.map(o=>`<label data-cgrow="${esc(o.name.toLowerCase())}" ${S.cgq&&!o.name.toLowerCase().includes(S.cgq.toLowerCase())?'style="display:none"':""}><input type="checkbox" data-cg="${esc(o.id)}" ${sel.has(o.id)?"checked":""}>${esc(o.name)}${on.has(o.id)?` <small class="mute">· in this campaign</small>`:""}</label>`).join("")}</div>
  <div class="btns" style="align-items:center;margin-top:8px"><span class="mute" id="cgn" style="flex:1">${sel.size?`${sel.size} selected · <a href="#" class="lnk" data-cgclear>clear</a>`:"Tick the groups to add"}</span><label class="cb" style="flex:0 0 auto"><input type="checkbox" id="crep"> Replace the queue</label><button type="button" class="pri" data-dlcadd>Add leads</button></div>`}
function cgCount(){const n=(S.cgSel||new Set()).size,el=$q("#cgn");if(el)el.innerHTML=n?`${n} selected · <a href="#" class="lnk" data-cgclear>clear</a>`:"Tick the groups to add"}
function queueHtml(){const q=S.queue;return `<div class="scroll" style="max-height:420px;overflow:auto"><table class="stack"><thead><tr><th>Lead</th><th>Number</th><th>Status</th><th>Tries</th><th>Next</th><th>Last result</th><th></th></tr></thead><tbody>${q.rows.map(x=>`<tr><td data-l="Lead">${leadLink(x.leadId,x.leadName)}<br><small class="mute">${esc(x.contact)}</small></td><td data-l="Number">${esc(x.pretty)}</td><td data-l="Status">${esc(x.statusLabel)}</td><td data-l="Tries">${x.attempts}</td><td data-l="Next">${x.nextAt?dt(x.nextAt):""}</td><td data-l="Last">${esc(x.lastDisposition||x.lastResult)}</td><td><button type="button" class="ghost sm" data-qnow="${x.id}" title="Call next">⇧</button> <button type="button" class="ghost sm" data-qdel="${x.id}" aria-label="Remove">✕</button></td></tr>`).join("")||`<tr><td colspan="7" class="empty">Nothing here.</td></tr>`}</tbody></table></div>${q.total>q.rows.length?`<p class="mute" style="font-size:13px">Showing ${q.rows.length} of ${q.total}.</p>`:""}`}
async function loadQueue(){const p=new URLSearchParams();if(S.qst)p.set("status",S.qst);if(S.qq)p.set("q",S.qq);try{S.queue=await api("GET",`/api/dialer/campaigns/${S.camp.id}/queue?`+p)}catch(e){S.queue={rows:[],total:0}}const b=$q("#qbox");if(b)b.innerHTML=queueHtml()}
function readCampaign(f){const fd=new FormData(f),o={};const tab=S.ctab;
 const bools={general:["record"],pacing:["auto_ratio"],amd:["amd"],callerid:["local_presence"],hours:["calling_hours","all_numbers"],ai:["ai_consent_only","consent_landlines"],meet:["ai_book","ai_callback_calendar"],bcast:["ai_consent_only","consent_landlines","bc_press1","bc_voicemail_only"]}[tab]||[];
 for(const [k,v] of fd.entries())o[k]=v;bools.forEach(k=>o[k]=!!fd.get(k));
 if(tab==="general"){o.agents=$$("[data-agent]:checked",f).map(x=>x.value);o.provider=+o.provider||null}
 if(tab==="callerid")o.caller_ids=$$("[data-cid-num]:checked",f).map(x=>+x.value);
 if(tab==="hours"){o.days=$$("[data-day]:checked",f).map(x=>+x.value);o.retry_on=$$("[data-retry]:checked",f).map(x=>x.value)}
 if(tab==="pacing"&&o.max_abandon_pct==="")o.max_abandon_pct=null;
 if(tab==="meet"){o.ai_book_days=$$("[data-bday]:checked",f).map(x=>+x.value);o.ai_book_user_id=+o.ai_book_user_id||null;o.ai_book_minutes=+o.ai_book_minutes||30;o.ai_book_notice=o.ai_book_notice===""?2:+o.ai_book_notice}
 if(tab==="bcast")o.ai_concurrent=+o.ai_concurrent||3;
 if("nonconsent_campaign_id" in o)o.nonconsent_campaign_id=+o.nonconsent_campaign_id||null;
 if(tab==="ai"&&S.aiv&&S.aiv.loading){delete o.ai_voice_id}
 else if(tab==="ai"){const sel=$q('[name="ai_voice_id"]',f);o.ai_voice_name=sel&&sel.value?sel.selectedOptions[0].textContent.split(" · ")[0]:"";o.ai_max_minutes=+o.ai_max_minutes||5;o.ai_concurrent=+o.ai_concurrent||3}
 if(tab==="after"){if(S.mailOpts&&S.mailOpts.loading){delete o.ai_email_tpl;delete o.ai_email_from}else{o.ai_email_tpl=+o.ai_email_tpl||null;o.ai_email_from=+o.ai_email_from||null}o.ai_email_outcomes=$$("[data-aiout]:checked",f).map(x=>x.value);
  o.ai_collect=$$("#colrows .drow",f).map(r=>({n:$q("[data-coln]",r).value.trim(),ask:$q("[data-cola]",r).checked})).filter(x=>x.n)}
 if(tab==="disp"){o.dispositions=$$(".drow",f).map((r,i)=>{const n=$q("[data-dn]",r).value.trim(),a=$q("[data-da]",r).value,st=$q("[data-ds]",r).value;if(!n)return null;const d={k:(n.toLowerCase().replace(/[^a-z0-9]+/g,"_")||"d"+i).slice(0,40),n};d[a]=true;if(a!=="done"&&a!=="retry"&&a!=="callback"&&a!=="next_number"&&a!=="dnc")d.done=true;if(a==="dnc")d.done=true;if(st)d.stage=st;return d}).filter(Boolean)}
 return o}

/* ---------- transfers and conference calls ---------- */
const XF={open:false,data:null,t:0};
async function xferOpen(){XF.open=true;await xferLoad();XF.t=setInterval(()=>{if(!XF.open){clearInterval(XF.t);return}xferLoad()},2000)}
async function xferLoad(){try{XF.data=await api("GET","/api/phone/live-call")}catch(e){XF.data={error:e.message}}xferDraw()}
function xferClose(){XF.open=false;clearInterval(XF.t);const el=document.getElementById("ph-xfer");if(el)el.remove()}
function xferDraw(){if(!XF.open)return;let el=document.getElementById("ph-xfer");
 if(!el){document.body.insertAdjacentHTML("beforeend",`<section id="ph-xfer" role="dialog" aria-label="Transfer or add people"></section>`);el=document.getElementById("ph-xfer")}
 const d=XF.data||{},c=d.call;if(document.activeElement&&el.contains(document.activeElement)&&document.activeElement.matches("input,select"))return;
 const old=el.querySelector("#ph-xform"),keep=old?Object.fromEntries(new FormData(old)):null;
 const st={ringing:"Ringing…","in-call":"On the call",left:"Left","no-answer":"No answer",missed:"Missed"};
 el.innerHTML=`<div class="btns" style="align-items:center"><b style="flex:1">⇄ ${c?esc(c.lead||c.contact||c.number):"Transfer"}</b><button class="ghost sm" data-xclose aria-label="Close">✕</button></div>
 ${d.error?`<p class="help">${esc(d.error)}</p>`:!c?`<p class="help">You're not on a call right now.</p>`:`
 ${c.parts.length?`<div style="margin:8px 0">${c.parts.map(p=>`<div class="btns" style="align-items:center;margin:4px 0"><span style="flex:1">${p.kind==="number"?"📞":"👤"} ${esc(p.label)} <small class="mute">${esc(st[p.status]||p.status)}${p.transfer?" · transfer":""}</small></span>${["ringing","in-call"].includes(p.status)?`<button class="ghost sm" data-xremove="${esc(p.key)}">${p.status==="ringing"?"Cancel":"Remove"}</button>`:""}</div>`).join("")}</div>`:""}
 <form id="ph-xform"><label>Who<select name="kind"><option value="user">A teammate</option><option value="team">A team (rings everyone, first to answer gets it)</option><option value="number">A phone number</option></select></label>
 <label data-xk="user">Teammate<select name="user">${(d.people||[]).map(p=>`<option value="${p.id}">${esc(p.name)}</option>`).join("")}</select></label>
 <label data-xk="team" style="display:none">Team<select name="team">${(d.teams||[]).map(t=>`<option value="${t.id}">${esc(t.name)}</option>`).join("")||`<option value="">No teams yet (Admin → Users)</option>`}</select></label>
 <label data-xk="number" style="display:none">Phone number<input name="number" type="tel" placeholder="e.g. 858-555-0100"></label>
 <div class="btns" style="margin-top:8px"><button class="pri" name="go" value="transfer" title="They ring; you drop off as soon as they answer">Transfer</button>${c.kind==="dialer"?"":`<button name="go" value="add" title="They join and you stay on: a three-way call">Add to call</button>`}</div></form>
 <p class="help" style="margin:6px 0 0">${c.kind==="dialer"?"The customer hears hold music until they answer. You go to wrap-up.":"To talk to them first, use Add to call, then Leave the call when you're ready."}</p>
 ${c.kind==="dialer"?"":`<div class="btns" style="margin-top:10px">${c.room?`<button class="ghost sm" data-xhold="${c.held?"unhold":"hold"}">${c.held?"▶ Take off hold":"⏸ Hold the customer"}</button>`:`<button class="ghost sm" data-xhold="hold">⏸ Hold the customer</button>`}${c.room&&c.parts.some(p=>p.status==="in-call")?`<button class="ghost sm" data-xleave>Leave the call</button>`:""}</div>`}`}`;
 const f=el.querySelector("#ph-xform");if(f){if(keep)for(const[k,v]of Object.entries(keep))if(f[k])f[k].value=v;const sync=()=>el.querySelectorAll("[data-xk]").forEach(x=>x.style.display=x.dataset.xk===f.kind.value?"":"none");f.kind.onchange=sync;sync()}}
async function xferAct(body){const c=XF.data&&XF.data.call;if(!c)return;try{await api("POST",`/api/phone/calls/${c.id}/room`,body);await xferLoad()}catch(e){toast(e.message)}}
document.addEventListener("click",e=>{const t=e.target;
 if(t.closest("[data-xfer]")){e.preventDefault();xferOpen();return}
 if(!t.closest("#ph-xfer"))return;
 if(t.closest("[data-xclose]")){xferClose();return}
 const r=t.closest("[data-xremove]");if(r){xferAct({action:"remove",key:r.dataset.xremove});return}
 const h=t.closest("[data-xhold]");if(h){xferAct({action:h.dataset.xhold});return}
 if(t.closest("[data-xleave]")){if(confirm("Leave the call? Everyone else stays on.")){xferAct({action:"leave"}).then(xferClose)}return}});
document.addEventListener("submit",async e=>{if(e.target.id!=="ph-xform")return;e.preventDefault();const f=e.target,go=(e.submitter&&e.submitter.value)||"transfer",k=f.kind.value;
 const to=k==="user"?"user:"+f.user.value:k==="team"?"team:"+f.team.value:f.number.value.trim();if(!to||to==="team:"){toast("Pick who to call");return}
 const b=f.querySelector("button[name=go]");if(b)b.disabled=true;await xferAct({action:go,to});toast(go==="transfer"?"Ringing… you'll drop off when they answer":"Ringing…");if(b)b.disabled=false});

/* ---------- listen in on a live AI call, barge in, coach the AI ---------- */
const LI_WORKLET=`class Cap extends AudioWorkletProcessor{constructor(){super();this.b=new Int16Array(640);this.n=0}process(i){const c=i[0]&&i[0][0];if(c){for(let k=0;k<c.length;k++){const v=Math.max(-1,Math.min(1,c[k]));this.b[this.n++]=v<0?v*32768:v*32767;if(this.n===640){this.port.postMessage(this.b.buffer.slice(0));this.n=0}}}return true}}registerProcessor("cap",Cap)`;
const MULAW=(()=>{const t=new Float32Array(256);for(let i=0;i<256;i++){const u=~i&255,sg=u&128,e=(u>>4)&7,m=u&15;let s=(((m<<3)+132)<<e)-132;t[i]=(sg?-s:s)/32768}return t})();
const LI={ws:null,ctx:null,id:0,play:{},held:false,me:false,mic:null,node:null,lines:[],name:""};
async function listenAI(id,name){
 if(LI.ws)listenStop();
 let base="";try{base=(await api("GET","/api/ai/calls?kind=practice")).wsBase}catch(e){}
 if(!base){toast("The AI calling service address isn't set (Admin > AI calling).");return}
 try{LI.ctx=new AudioContext({sampleRate:16000});const u=URL.createObjectURL(new Blob([LI_WORKLET],{type:"text/javascript"}));await LI.ctx.audioWorklet.addModule(u);URL.revokeObjectURL(u)}catch(e){toast("This browser can't play live audio");return}
 Object.assign(LI,{id,name:name||"AI call",play:{},held:false,me:false,err:""});listenDraw();
 const ws=LI.ws=new WebSocket(base.replace(/\/$/,"")+"/voice-ai/listen?ai="+id);ws.binaryType="arraybuffer";
 ws.onmessage=e=>{if(LI.ws!==ws)return;if(typeof e.data!=="string"){listenPlay(e.data);return}let m;try{m=JSON.parse(e.data)}catch(x){return}
  if(m.type==="ready"){LI.held=m.held}else if(m.type==="held"){LI.held=m.held;LI.by=m.by||"";if(!m.held&&LI.me){LI.me=false;listenMic(false)}}
  else if(m.type==="error"){LI.err=m.message;toast(m.message)}else if(m.type==="ended"){LI.err="The call has ended."}listenDraw()};
 ws.onclose=()=>{if(LI.ws!==ws)return;LI.err=LI.err||"Stopped listening.";listenMic(false);LI.ws=null;listenDraw()}}
function listenPlay(buf){if(!LI.ctx)return;const a=new Uint8Array(buf),tag=a[0],n=a.length-1;if(n<=0)return;
 const f=new Float32Array(n);for(let i=0;i<n;i++)f[i]=MULAW[a[i+1]];const b=LI.ctx.createBuffer(1,n,8000);b.copyToChannel(f,0);
 const s=LI.ctx.createBufferSource();s.buffer=b;s.connect(LI.ctx.destination);const now=LI.ctx.currentTime,p=LI.play[tag]||0,t=p>now+0.02?p:now+0.2;s.start(t);LI.play[tag]=t+b.duration}
async function listenMic(on){
 if(!on){if(LI.mic){LI.mic.getTracks().forEach(t=>t.stop());LI.mic=null}if(LI.node){LI.node.disconnect();LI.node=null}return true}
 try{LI.mic=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true,channelCount:1}})}catch(e){toast("No microphone");return false}
 const src=LI.ctx.createMediaStreamSource(LI.mic);LI.node=new AudioWorkletNode(LI.ctx,"cap");LI.node.port.onmessage=e=>{if(LI.ws&&LI.ws.readyState===1&&LI.me)LI.ws.send(e.data)};src.connect(LI.node);return true}
async function listenBarge(){if(!LI.ws)return;if(LI.me){LI.ws.send(JSON.stringify({type:"release"}));LI.me=false;listenMic(false);listenDraw();return}
 if(!await listenMic(true))return;LI.me=true;LI.ws.send(JSON.stringify({type:"barge"}));listenDraw()}
function listenStop(){const w=LI.ws;LI.ws=null;if(w&&w.readyState<2)w.close();listenMic(false);LI.me=false;if(LI.ctx){const c=LI.ctx;LI.ctx=null;c.close().catch(()=>{})}const el=document.getElementById("ai-listen");if(el)el.remove()}
function listenDraw(){let el=document.getElementById("ai-listen");if(!el){document.body.insertAdjacentHTML("beforeend",`<section id="ai-listen" role="dialog" aria-label="Listening to an AI call"></section>`);el=document.getElementById("ai-listen")}
 const live=!!LI.ws&&!LI.err;
 el.innerHTML=`<div class="btns" style="align-items:center"><b style="flex:1">🎧 ${esc(LI.name)}</b><button class="ghost sm" data-listop aria-label="Stop listening">✕</button></div>
 <p class="help" style="margin:6px 0">${LI.err?esc(LI.err):LI.me?"<b style=\"color:var(--grn,#3fb950)\">You're talking to the caller.</b> The AI is waiting.":LI.held?`${esc(LI.by||"A manager")} is talking to the caller.`:"Listening. The caller and the AI can't hear you."}</p>
 ${live?`<div class="btns"><button class="${LI.me?"pri":""}" data-libarge>${LI.me?"↩ Hand back to the AI":"📢 Barge in"}</button><button class="ghost" data-litake title="Send the call to your browser phone; the AI leaves">Take over</button><button class="ghost" data-lihang>Hang up</button></div>
 <form data-licoach class="btns" style="margin-top:8px"><input name="t" placeholder="Coach the AI (the caller can't hear this)" style="flex:1" aria-label="Advice for the AI"><button class="ghost sm">Send</button></form>`:""}`}

document.addEventListener("click",async e=>{const t=e.target;if(!t.closest("#ai-listen"))return;
 if(t.closest("[data-listop]")){listenStop();return}
 if(t.closest("[data-libarge]")){listenBarge();return}
 if(t.closest("[data-litake]")){try{await api("POST",`/api/ai/calls/${LI.id}/takeover`);toast("The call is coming to your browser phone");listenStop()}catch(err){toast(err.message)}return}
 if(t.closest("[data-lihang]")){if(!confirm("Hang up this AI call?"))return;try{await api("POST",`/api/ai/calls/${LI.id}/hangup`);listenStop()}catch(err){toast(err.message)}return}});
document.addEventListener("submit",e=>{const f=e.target.closest("[data-licoach]");if(!f)return;e.preventDefault();const v=f.t.value.trim();if(!v||!LI.ws)return;LI.ws.send(JSON.stringify({type:"coach",text:v}));f.t.value="";toast("Sent to the AI")});

/* ---------- live monitor ---------- */
function stopMon(){clearInterval(S.monT);S.monT=0}
async function pMonitor(P){P.innerHTML=`<div id="dl-mon"><p class="mute">Loading…</p></div>`;const go=async()=>{if(C.view!=="dialer"||sub()!=="monitor"){stopMon();return}try{S.mon=await api("GET","/api/dialer/monitor")}catch(e){S.mon={error:e.message}}paintMon()};await go();S.monT=setInterval(go,2000)}
function paintMon(){const el=$q("#dl-mon");if(!el)return;const m=S.mon;if(m.error){el.textContent=m.error;return}
 el.innerHTML=(m.campaigns.length?m.campaigns.map(x=>{const c=x.campaign,s=x.stats,lim=null;return `<section class="box" style="margin-bottom:14px"><div class="btns" style="align-items:center;margin-bottom:10px"><h3 style="margin:0;flex:1">${esc(c.name)} <span class="st-pill st-${c.status}">${esc(c.status)}</span></h3><a class="ebtn" href="#dialer/campaigns/${c.id}">Settings</a></div>
 <div class="dl-tiles"><div class="box"><b>${s.dialed}</b><small>dialed today</small></div><div class="box ok"><b>${s.connected}</b><small>connected</small></div><div class="box"><b>${s.answerRate}%</b><small>answer rate</small></div><div class="box ${s.abandonRate>3?"bad":""}"><b>${s.abandonRate}%</b><small>abandoned today</small></div><div class="box ${s.abandonRate30>3?"bad":""}"><b>${s.abandonRate30}%</b><small>abandoned 30 days</small></div><div class="box"><b>${s.ratio||"–"}</b><small>lines per agent now</small></div><div class="box"><b>${s.inFlight}</b><small>ringing now</small></div><div class="box"><b>${dur(s.avgTalk)}</b><small>average talk</small></div><div class="box"><b>${s.due}</b><small>leads ready</small></div><div class="box"><b>${s.machines}</b><small>machines</small></div></div>
 <div class="scroll"><table class="stack"><thead><tr><th>Agent</th><th>State</th><th>Time</th><th>Lead</th><th>Calls</th><th>Talk</th><th></th></tr></thead><tbody>${x.agents.map(a=>`<tr><td data-l="Agent"><b>${esc(a.user)}</b></td><td data-l="State"><span class="st-pill st-${a.state}">${esc(a.stateLabel)}</span>${a.pauseReason?` <small class="mute">${esc(a.pauseReason)}</small>`:""}</td><td data-l="Time" data-since="${esc(a.since)}">${dur(since(a.since))}</td><td data-l="Lead">${esc(a.lead)} <small class="mute">${esc(a.phone)}</small></td><td data-l="Calls">${a.calls}</td><td data-l="Talk">${dur(a.talk)}</td>
 <td>${a.canListen&&S.me.browserKind==="twilio"?(S.monitoring&&S.monitoring.session===a.id?`<span class="pill">${esc(S.monitoring.how)}ing</span> <button class="ph-end sm" data-mstop>Stop</button>`:`<button class="ghost sm" data-mon="listen" data-s="${a.id}" title="Listen without being heard">🎧 Listen</button><button class="ghost sm" data-mon="whisper" data-s="${a.id}" title="Only the agent hears you">🗣 Whisper</button><button class="ghost sm" data-mon="barge" data-s="${a.id}" title="Join the call">📢 Barge</button>`):""}
 <button class="ghost sm" data-force="pause" data-s="${a.id}">Pause</button><button class="ghost sm" data-force="logout" data-s="${a.id}">Sign out</button></td></tr>`).join("")||`<tr><td colspan="7" class="empty">No agents dialing.</td></tr>`}</tbody></table></div>
 ${x.live.length?`<h3 style="margin-top:12px">Calls right now</h3><div class="scroll"><table><tbody>${x.live.map(l=>`<tr><td>${esc(l.statusLabel)}${l.ai?` <span class="pill">AI</span>`:""}</td><td>${esc(l.leadName)}</td><td>${esc(l.toPretty)}</td><td>${esc(l.user||"")}</td><td data-since="${esc(l.answeredAt||l.at)}">${dur(since(l.answeredAt||l.at))}</td>
 <td>${l.ai&&l.ai.status!=="ended"?`<button class="ghost sm" data-ailisten="${l.ai.id}" data-name="${esc(l.leadName||"AI call")}" title="Hear the call live; barge in or coach the AI">🎧 Listen</button><button class="ghost sm" data-aitake="${l.ai.id}" title="Send this call to your browser phone">Take over</button><button class="ghost sm" data-aihang="${l.ai.id}">Hang up</button>`:""}</td></tr>
 ${l.ai&&l.ai.transcript&&l.ai.transcript.length?`<tr><td colspan="6" style="padding-top:0"><div class="mute" style="font-size:13px;max-height:110px;overflow:auto">${l.ai.transcript.slice(-6).map(t=>`<div><b>${t.who==="ai"?"AI":t.who==="caller"?"Caller":"Note"}:</b> ${esc(t.text)}</div>`).join("")}</div></td></tr>`:""}`).join("")}</tbody></table></div>`:""}</section>`}).join(""):`<section class="box"><p class="empty">No campaign is running or paused.</p></section>`)
 +((m.aiTests||[]).length?`<section class="box" style="margin-bottom:14px"><h3>AI test calls right now</h3>${m.aiTests.map(a=>`<div class="pcard"><b>${esc(a.phone)}</b> <span class="mute">by ${esc(a.user)}</span> <button class="ghost sm" data-aitake="${a.id}">Take over</button><button class="ghost sm" data-aihang="${a.id}">Hang up</button><div class="mute" style="font-size:13px;margin-top:4px">${a.transcript.map(t=>`<div><b>${t.who==="ai"?"AI":t.who==="caller"?"Caller":"Note"}:</b> ${esc(t.text)}</div>`).join("")}</div></div>`).join("")}</section>`:"")
 +(m.recent.length?`<section class="box"><h3>Latest dialer calls</h3><div class="scroll"><table class="ph-list stack"><tbody>${m.recent.map(r=>`<tr><td data-l="When">${dt(r.endedAt||r.at)}</td><td data-l="Lead">${leadLink(r.leadId,r.leadName)}</td><td data-l="Number">${esc(r.toPretty)}</td><td data-l="Agent">${esc(r.user)}</td><td data-l="Result">${esc(r.disposition||r.statusLabel)}${r.ai?` <span class="pill">AI</span>${r.ai.transferred?" · transferred":""}${r.ai.summary?`<br><small class="mute">${esc(r.ai.summary)}</small>`:""}`:""}</td><td data-l="Length">${r.duration?dur(r.duration):""}</td><td>${r.recording?`<audio controls preload="none" src="/api/phone/recordings/${r.id}"></audio>`:""}</td></tr>`).join("")}</tbody></table></div></section>`:"");
}
async function monitorStart(sid,how){
 if(S.monitoring)monitorStop();
 if(!S.dev||S.devState!=="on")await startDevice();
 if(S.devState!=="on"){toast("Your browser phone isn't connected");return}
 try{const c=await S.dev.connect({params:{mode:"monitor",session:String(sid),how}});S.monitoring={session:sid,how,call:c};c.on("disconnect",()=>{S.monitoring=null;paintMon()});paintMon()}catch(e){toast(e.message)}}
function monitorStop(){if(S.monitoring){try{S.monitoring.call.disconnect()}catch(e){}S.monitoring=null}paintMon()}

/* ---------- bulk from the Leads page ---------- */
async function bulkDialer(ids){
 if(!can("dialer")){toast("Ask a manager to give you dialer access to add leads.");return}
 await loadCamps();const cs=S.camps.campaigns.filter(c=>c.status!=="done");
 openModal(`Add ${ids.length} lead${ids.length===1?"":"s"} to the dialer`,`<form id="bd" class="ce-form" style="max-width:none"><label>Campaign<select name="cid">${cs.map(c=>`<option value="${c.id}">${esc(c.name)} (${esc(c.status)})</option>`).join("")}<option value="new">+ New campaign…</option></select></label><label>New campaign name (if new)<input name="name" placeholder="e.g. Fuel stations — December"></label><label class="cb"><input type="checkbox" name="replace"> Replace what's in the queue</label><div class="btns"><button class="pri">Add leads</button></div></form>`);
 $q("#bd").onsubmit=async e=>{e.preventDefault();const fd=Object.fromEntries(new FormData(e.target));let cid=fd.cid;
  try{if(cid==="new"){const c=await api("POST","/api/dialer/campaigns",{name:fd.name||"New dialer campaign"});cid=c.id}
   const r=await api("POST",`/api/dialer/campaigns/${cid}/leads`,{leadIds:ids,replace:!!fd.replace});
   toast(`Added ${r.added} lead${r.added===1?"":"s"}${r.noPhone?`, ${r.noPhone} had no phone number`:""}${r.already?`, ${r.already} already there`:""}`);closeModal();S.camps=null;S.camp=null;location.hash="#dialer/campaigns/"+cid}catch(err){toast(err.message)}}}
/* opt.allNumbers: start with "Text every number on file" ticked (the lead window's "Text all numbers"). */
const allNumCount=ids=>{const by=new Map((C.leads||[]).map(l=>[l.id,l]));let n=0;for(const id of ids){const l=by.get(id);if(l)n+=leadNums(l).length}return n};
async function bulkText(ids,opt){
 if(!S.me.sms){toast("No phone number can send texts yet.");return}
 opt=opt||{};const every0=opt.allNumbers??localStorage.getItem("crm.textAllNumbers")==="1",nAll=allNumCount(ids);
 openModal(`Text ${ids.length} lead${ids.length===1?"":"s"}`,`<form id="bt" class="ce-form" style="max-width:none"><p class="mute" id="btwho"></p>
 <label class="cb"><input type="checkbox" name="allnums" ${every0?"checked":""}> Text every number on file (every contact, main and other phones${nAll?`: ${nAll.toLocaleString()} number${nAll===1?"":"s"}`:""})</label>
 <label class="cb" id="btland"><input type="checkbox" name="land" checked> Skip numbers we already know are landlines</label>
 <p class="mute" style="font-size:13px">Numbers on the Do Not Call list are always skipped. Texts go out at the rate set under Admin > Phone setup.</p>
 ${(S.me.numbers||[]).filter(n=>n.sms).length>1?`<label>Send from<select name="from"><option value="">My number (or the last one used)</option>${S.me.numbers.filter(n=>n.sms).map(n=>`<option value="${esc(n.number)}">${esc(pretty(n.number))} ${esc(n.label)}</option>`).join("")}</select></label>`:""}
 <label>Message<textarea name="body" rows="5" required placeholder="Hi {{first_name}}, this is Adam with BillerBolt…"></textarea></label><p class="help">Fill-ins: {{first_name}} {{name}} {{company}}. The first text to a number gets the opt-out line added.</p><p class="mute" id="btc"></p>
 <div class="btns"><button class="pri" id="btgo"></button></div></form>`);
 const ta=$q("#bt textarea");ta.oninput=()=>{const n=ta.value.length;$q("#btc").textContent=`${n} characters · ${Math.max(1,Math.ceil(n/153))} text segment${n>160?"s":""} each`};
 const many=()=>$q("#bt").allnums.checked&&nAll?nAll:ids.length,L=ids.length===1?"this lead":`${ids.length} leads`;
 const paint=()=>{const all=$q("#bt").allnums.checked;$q("#btland").style.display=all?"":"none";
  $q("#btwho").textContent=all?`One text to each number on ${L}, so it reaches every phone.`:`One text per lead, to the first contact with a phone number.`;
  $q("#btgo").textContent=`Send ${many().toLocaleString()} text${many()===1?"":"s"}`};
 $q("#bt").allnums.onchange=()=>{localStorage.setItem("crm.textAllNumbers",$q("#bt").allnums.checked?"1":"0");paint()};paint();
 $q("#bt").onsubmit=async e=>{e.preventDefault();const f=e.target,fd=Object.fromEntries(new FormData(f)),all=f.allnums.checked;
  if(!confirm(all?`Send this text to every number on ${L} (${many().toLocaleString()} numbers)?`:`Send this text to ${L}?`))return;
  try{const r=await api("POST","/api/phone/sms/bulk",{leadIds:ids,body:fd.body,from:fd.from||"",allNumbers:all,skipLandlines:all&&f.land.checked});toast(`${r.queued} text${r.queued===1?"":"s"} on the way${r.skipped.length?`, ${r.skipped.length} skipped`:""}`);closeModal()}catch(err){toast(err.message)}}}

/* ---------- modal ---------- */
document.body.insertAdjacentHTML("beforeend",`<div class="ov" id="ph-ov" aria-hidden="true"><div class="shade" data-phclose></div><div class="modal" role="dialog" aria-modal="true" aria-labelledby="phmTitle" style="width:min(640px,96vw)"><div class="dhead"><h2 id="phmTitle"></h2><button class="ghost" data-phclose>Close</button></div><div id="phmBody"></div></div></div>`);
const mov=$q("#ph-ov");
function openModal(t,h){$q("#phmTitle").innerHTML=t;$q("#phmBody").innerHTML=h;mov.classList.add("open");mov.setAttribute("aria-hidden","false");setTimeout(()=>{const f=$q("#phmBody textarea,#phmBody input,#phmBody select");if(f)f.focus()},30)}
function closeModal(){mov.classList.remove("open");mov.setAttribute("aria-hidden","true");$$("#phmBody audio").forEach(a=>a.pause())}
mov.addEventListener("click",e=>{if(e.target.closest("[data-phclose]"))closeModal();redialClick(e)});
document.addEventListener("keydown",e=>{if(e.key==="Escape"&&mov.classList.contains("open"))closeModal()});
function redialClick(e){const r=e.target.closest("[data-redial]");if(r){closeModal();call({to:r.dataset.redial,leadId:r.dataset.lead||"",leadName:r.dataset.lname||"",contact:r.dataset.contact||""});return true}
 const tt=e.target.closest("[data-textto]");if(tt){closeModal();text({to:tt.dataset.textto,leadId:tt.dataset.lead||""});return true}return false}

/* ---------- page events ---------- */
function bindPage(r){if(r._b)return;r._b=1;
 r.addEventListener("click",async e=>{const t=e.target;
  if(redialClick(e))return;
  if(t.closest("[data-newcall]")){$q("#ph-panel").classList.add("open");paintDock();$q("#ph-to")&&$q("#ph-to").focus();return}
  if(t.closest("[data-newtext]")){const n=prompt("Text which number?");if(n)text({to:n});return}
  const cp=t.closest("[data-cpg]");if(cp){loadCalls(+cp.dataset.cpg);return}
  const th=t.closest("[data-thread]");if(th){openThread(th.dataset.thread);$$(".ph-th").forEach(x=>x.setAttribute("aria-selected",x===th));return}
  if(t.closest("[data-phtback]")){S.tnum="";S.thread=null;paintConv();return}
  const jn=t.closest("[data-join]");if(jn){jn.disabled=true;await join(+jn.dataset.join);return}
  const as=t.closest("[data-astate]");if(as){astate({action:as.dataset.astate});return}
  if(t.closest("[data-aleave]")){if(S.agent&&S.agent.state==="on_call"&&!confirm("You're on a call. Sign out anyway?"))return;astate({action:"leave"});return}
  if(t.closest("[data-ahang]")){try{S.agent=await api("POST","/api/dialer/agent/hangup")}catch(err){toast(err.message)}paintDial();return}
  if(t.closest("[data-amute]")){S.agentMuted=!S.agentMuted;if(S.agentCall)S.agentCall.mute(S.agentMuted);paintDial();return}
  if(t.closest("[data-areconnect]")){reconnectAgent();return}
  const dp=t.closest("[data-disp]");if(dp){pickDisp(dp.dataset.disp);return}
  if(t.closest("[data-askip]")){skipLead();return}
  const dls=t.closest("[data-dlshow]");if(dls){C.openLead(dls.dataset.dlshow,{noFocus:true});S.shownLead=dls.dataset.dlshow;return}
  if(t.closest("[data-qcalls]")){startCalling({calls:{...S.cq}},(S.calls&&S.calls.total)||0,"numbers from these calls");return}
  if(t.closest("[data-pdial]")){const n=$q("#dl-pnum");try{S.agent=await api("POST","/api/dialer/agent/preview",{phone:n?n.value:""})}catch(err){toast(err.message)}paintDial();return}
  if(t.closest("[data-pskip]")){try{S.agent=await api("POST","/api/dialer/agent/preview",{action:"skip"})}catch(err){toast(err.message)}paintDial();return}
  if(t.closest("[data-dlcnew]")){const n=prompt("Name the campaign","Fuel stations — "+new Date().toLocaleDateString([],{month:"long"}));if(!n)return;try{const c=await api("POST","/api/dialer/campaigns",{name:n});S.camps=null;S.camp=null;S.ctab="leads";location.hash="#dialer/campaigns/"+c.id}catch(err){toast(err.message)}return}
  const ca=t.closest("[data-cact]");if(ca){const a=ca.dataset.cact;if(a==="clear"&&!confirm("Remove every lead from this campaign's queue?"))return;if(a==="reset"&&!confirm("Put every lead back to the start (attempts reset)?"))return;
   try{const r=await api("POST",`/api/dialer/campaigns/${ca.dataset.cid}/action`,{action:a});toast({start:"Campaign running. Agents can start dialing.",pause:"Paused",finish:"Finished",recycle:`${r.recycled} leads back in the queue`,reset:`${r.reset} leads reset`,clear:`${r.cleared} leads removed`}[a]||"Done")}catch(err){toast(err.message)}
   S.camps=null;if(S.camp&&S.camp.id===+ca.dataset.cid){S.camp=null;S.queue=null}C.render();return}
  const cd=t.closest("[data-dlcdel]");if(cd){if(!confirm("Delete this campaign and its queue? Call history is kept."))return;try{await api("DELETE","/api/dialer/campaigns/"+cd.dataset.cdel);toast("Deleted");S.camps=null;S.camp=null;location.hash="#dialer/campaigns"}catch(err){toast(err.message)}return}
  const aip=t.closest("[data-aiplay]");if(aip&&S.ctab==="ai"){const sel=$q('#ce [name="ai_voice_id"]'),id=(sel&&sel.value)||((S.aiv||{}).defaultVoice||{}).id;if(!id){toast("Pick a voice, or set a default voice in Admin > AI calling.");return}if(window.AIVoice)AIVoice.play(id,aip);else toast("Voice samples need the full version.");return}
  const ct=t.closest("[data-ctab]");if(ct){S.ctab=ct.dataset.ctab;C.render();if(S.ctab==="leads"&&!S.queue)loadQueue();return}
  if(t.closest("[data-cgclear]")){e.preventDefault();S.cgSel=new Set();$$("[data-cg]").forEach(x=>x.checked=false);cgCount();return}
  if(t.closest("[data-dlcadd]")){const picked=$$("[data-cg]").filter(x=>S.cgSel&&S.cgSel.has(x.dataset.cg)).map(x=>x.dataset.cg);
   if(!picked.length){toast("Tick at least one Lead Group");return}
   const seen=new Set();let total=0;
   let groups;try{groups=await Promise.all(picked.map(async g=>{const v=C.views.find(x=>x.id===g);const ids=g==="all"||v?await C.idsWhere(g==="all"?{}:v.filter||{}):[];return {id:g,name:v?v.name:"All leads",leadIds:ids}}))}catch(err){toast("Couldn't load those Lead Groups: "+err.message);return}
   groups.forEach(G=>G.leadIds.forEach(i=>{if(!seen.has(i)){seen.add(i);total++}}));
   if(!total){toast(picked.length>1?"Those Lead Groups have no leads":"That Lead Group has no leads");return}
   const rep=$q("#crep").checked;
   if(!confirm(`Add ${total} lead${total===1?"":"s"} from ${groups.length} Lead Group${groups.length===1?"":"s"}${rep?" and replace the queue":""}?\n\n${groups.map(g=>"• "+g.name).join("\n")}`))return;
   try{const r=await api("POST",`/api/dialer/campaigns/${S.camp.id}/leads`,{groups,replace:rep});toast(`Added ${r.added}${r.noPhone?`, ${r.noPhone} without a phone number`:""}${r.already?`, ${r.already} already there`:""}`);S.cgSel=new Set();S.cgq="";S.camp=null;S.queue=null;S.camps=null;C.render();setTimeout(loadQueue,400)}catch(err){toast(err.message)}return}
  const cgd=t.closest("[data-cgdel]");if(cgd){const n=+cgd.dataset.n||0,w=+cgd.dataset.wait||0;if(!confirm(`Remove the ${n.toLocaleString()} lead${n===1?"":"s"} added from ${cgd.dataset.name}?${w!==n?`\n\n${w.toLocaleString()} of them still to call.`:""}\n\nCalls in progress aren't touched, and call history is kept.`))return;
   try{const r=await api("POST",`/api/dialer/campaigns/${S.camp.id}/action`,{action:"removegroup",group:cgd.dataset.cgdel});toast(`Removed ${r.removed} lead${r.removed===1?"":"s"}`);S.camp=null;S.queue=null;S.camps=null;C.render();setTimeout(loadQueue,400)}catch(err){toast(err.message)}return}
  if(t.closest("[data-qload]")){S.qst=$q("#qst").value;S.qq=$q("#qq").value;loadQueue();return}
  const qn=t.closest("[data-qnow]");if(qn){await api("PATCH","/api/dialer/queue/"+qn.dataset.qnow,{status:"pending",nextAt:"",priority:100});toast("Moved to the front");loadQueue();return}
  const qd=t.closest("[data-qdel]");if(qd){await api("DELETE","/api/dialer/queue/"+qd.dataset.qdel);loadQueue();return}
  if(t.closest("[data-coladd]")){$q("#colrows").insertAdjacentHTML("beforeend",colRow({n:"",ask:true}));$q("#colrows .drow:last-child [data-coln]").focus();return}
  const cdl=t.closest("[data-coldel]");if(cdl){cdl.closest(".drow").remove();return}
  if(t.closest("[data-dadd]")){$q("#drows").insertAdjacentHTML("beforeend",dRow({k:"",n:""}));return}
  const dd=t.closest("[data-ddel]");if(dd){dd.closest(".drow").remove();return}
  const mo=t.closest("[data-mon]");if(mo){monitorStart(+mo.dataset.s,mo.dataset.mon);return}
  if(t.closest("[data-mstop]")){monitorStop();return}
  if(t.closest("[data-aitestc]")&&S.camp){if(!window.AIPractice){toast("Still loading, try again");return}const to=(($q("[data-setupto]")||{}).value||"").trim();if(!to){toast("Enter your phone number first");$q("[data-setupto]").focus();return}
   localStorage.setItem("crm.aiSetupPhone",to);const f=$q("#ce");if(f){try{S.camp=await api("PATCH","/api/dialer/campaigns/"+S.camp.id,readCampaign(f))}catch(err){toast(err.message);return}}const c=S.camp;AIPractice.call({to,campaign:c.id,voiceId:c.ai_voice_id||"",voiceName:c.ai_voice_name||""},{title:"Test call: "+c.name});return}
  const su=t.closest("[data-aisetup]");if(su&&S.camp){if(!window.AIPractice){toast("Still loading, try again");return}const camp=S.camp,again=()=>{if(S.camp&&S.camp.id===camp.id){S.camp=null;C.render()}};
   if(su.dataset.aisetup==="browser"){AIPractice.open({campaign:camp.id,setup:true,title:"Set up: "+camp.name,onApply:again});return}
   const to=($q("[data-setupto]")||{}).value||"";if(!to.trim()){toast("Enter your phone number");return}localStorage.setItem("crm.aiSetupPhone",to.trim());
   AIPractice.call({to:to.trim(),campaign:camp.id,setup:true,voiceId:camp.ai_voice_id||"",voiceName:camp.ai_voice_name||""},{title:"Set-up call: "+camp.name,onApply:again});return}
  if(t.closest("[data-aipractice-c]")&&S.camp){const f=$q("#ce");if(f){try{S.camp=await api("PATCH","/api/dialer/campaigns/"+S.camp.id,readCampaign(f))}catch(err){toast(err.message);return}}if(window.AIPractice)AIPractice.open({campaign:S.camp.id,voice:S.camp.ai_voice_id,voiceName:S.camp.ai_voice_name,title:"Practice: "+S.camp.name});return}
  const li=t.closest("[data-ailisten]");if(li){listenAI(+li.dataset.ailisten,li.dataset.name);return}
  const ai2=t.closest("[data-aitake],[data-aihang]");if(ai2){const take=ai2.hasAttribute("data-aitake"),id=ai2.dataset.aitake||ai2.dataset.aihang;if(!take&&!confirm("Hang up this AI call?"))return;
   try{await api("POST",`/api/ai/calls/${id}/${take?"takeover":"hangup"}`);toast(take?"The call is coming to your browser phone":"Hanging up")}catch(err){toast(err.message)}return}
  const fo=t.closest("[data-force]");if(fo){if(fo.dataset.force==="logout"&&!confirm("Sign this agent out of the dialer?"))return;try{await api("POST","/api/dialer/monitor/"+fo.dataset.s,{action:fo.dataset.force});toast("Done")}catch(err){toast(err.message)}return}
 });
 r.addEventListener("change",e=>{const t=e.target;
  if(t.matches("[data-aion]")&&S.camp){const c=S.camp,on=t.checked;
   if(on&&c.status==="running"&&!confirm("This campaign is running. From now on the AI makes its calls instead of your agents. Continue?")){t.checked=false;return}
   if(on&&c.mode!=="ai")localStorage.setItem("crm.prevMode."+c.id,c.mode);
   const mode=on?"ai":(localStorage.getItem("crm.prevMode."+c.id)||"predictive");
   api("PATCH","/api/dialer/campaigns/"+c.id,{mode}).then(x=>{S.camp=x;S.camps=null;toast(on?"AI agent turned on for this campaign":"AI agent turned off: people make the calls");C.render()}).catch(err=>{t.checked=!on;toast(err.message)});return}
  if(t.matches("[data-apause]")&&t.value){astate({action:"pause",reason:t.value});return}
  if(t.id==="tq"){S.tq=t.value;loadThreads();return}
  if(t.matches("[data-cg]")){const s=S.cgSel||(S.cgSel=new Set());t.checked?s.add(t.dataset.cg):s.delete(t.dataset.cg);cgCount();return}
 });
 r.addEventListener("input",e=>{if(e.target.id==="cgq"){const q=S.cgq=e.target.value.trim().toLowerCase();$$("[data-cgrow]").forEach(l=>l.style.display=q&&!l.dataset.cgrow.includes(q)?"none":"");return}if(e.target.name==="notes"&&e.target.closest("#dl-dispf"))S.dnotes=e.target.value;if(e.target.name==="callbackAt")S.cbAt=e.target.value});
 r.addEventListener("submit",async e=>{const f=e.target;e.preventDefault();
  if(f.id==="cF"){S.cq=Object.fromEntries(new FormData(f));loadCalls();return}
  if(f.id==="rF"){S.rq=Object.fromEntries(new FormData(f));S.report=null;C.render();return}
  if(f.id==="dl-dispf"){if(S.pick)dispose();return}
  if(f.id==="ce"&&S.ctab==="leads")return; // the Leads tab has no settings to save (Enter in a search box)
  if(f.id==="ce"){try{S.camp=await api("PATCH","/api/dialer/campaigns/"+S.camp.id,readCampaign(f));toast("Saved");S.camps=null}catch(err){toast(err.message)}C.render();return}
 });
}

window.PhoneUI={mount,ready,call,text,openCall,bulkDialer,bulkText,leadNums,refresh,startCalling,get agentOn(){return S.agentOn()}};
window.addEventListener("hashchange",()=>{if(!location.hash.startsWith("#dialer"))stopMon()});
window.addEventListener("beforeunload",e=>{if(S.agentOn()&&S.agent.state==="on_call"){e.preventDefault();e.returnValue=""}});
init();
})();
