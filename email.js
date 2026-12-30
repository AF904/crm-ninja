/* CRM Ninja Email: inbox, compose, HTML template builder, drip campaigns and blasts, accounts.
   Loaded by index.html in the full (server) version. Uses window.CRM, which index.html sets up. */
(()=>{
const C=window.CRM, esc=C.esc, toast=C.toast, api=C.api;
const $q=(s,r=document)=>r.querySelector(s), $$=(s,r=document)=>[...r.querySelectorAll(s)];
const LAY_DEF={pane:"right",side:220,list:400,listH:300,height:0,hideSide:false};
const LAY=(()=>{try{return {...LAY_DEF,...JSON.parse(localStorage.getItem("crmninja.emLayout")||"{}")}}catch(e){return {...LAY_DEF}}})();
const saveLay=()=>{try{localStorage.setItem("crmninja.emLayout",JSON.stringify(LAY))}catch(e){}};
const S={pops:{},popZ:40,meta:null,tab:"inbox",folder:"inbox",account:"all",q:"",threads:[],total:0,key:null,thread:[],tpls:null,camps:null,camp:null,tpl:null,loadingList:false,listSig:"",poll:0,offset:0,accEdit:null,supp:null};
const FOLDERS=[["inbox","Inbox","📥"],["review","To review","🤖"],["starred","Starred","★"],["snoozed","Snoozed","⏰"],["draft","Drafts","📝"],["scheduled","Scheduled","🕓"],["outbox","Outbox","📤"],["sent","Sent","✉"],["archive","Archive","🗄"],["trash","Trash","🗑"],["failed","Failed","⚠"]];
const MERGE=[["contact.first_name","Contact first name"],["contact.name","Contact full name"],["contact.email","Contact email"],["contact.title","Contact title"],["lead.name","Company (lead) name"],["lead.url","Lead website"],["user.name","My name"],["user.first_name","My first name"],["user.email","My email"],["user.signature","My signature"],["company.name","Our company name"],["today","Today's date"],["unsubscribe_url","Unsubscribe link"]];
const sub=()=>{const h=location.hash.slice(1).split("/");return["inbox","templates","campaigns","ai","accounts"].includes(h[1])?h[1]:"inbox"};
const fmt=d=>{if(!d)return"";const t=new Date(d),n=new Date();if(t.toDateString()===n.toDateString())return t.toLocaleTimeString([],{hour:"numeric",minute:"2-digit"});
 if(Math.abs(n-t)<300*864e5)return t.toLocaleDateString([],{month:"short",day:"numeric"});return t.toLocaleDateString()};
const full=d=>d?new Date(d).toLocaleString([],{weekday:"short",month:"short",day:"numeric",hour:"numeric",minute:"2-digit"}):"";
const who=s=>{s=String(s||"");const m=s.match(/^\s*"?([^"<]*?)"?\s*<([^>]+)>/);return m?(m[1].trim()||m[2]):s};
const addrOf=s=>{s=String(s||"");const m=s.match(/<([^>]+)>/);return(m?m[1]:s).trim().toLowerCase()};
const leadName=id=>{if(C.leadName)return C.leadName(id);const l=C.leads.find(x=>x.id===id);return l?l.name:""};
const acctById=id=>(S.meta&&S.meta.accounts||[]).find(a=>a.id===id);
const stName=s=>s==="done"?"finished":s;
const isoLocal=d=>{const z=new Date(d.getTime()-d.getTimezoneOffset()*6e4);return z.toISOString().slice(0,16)};
const allEmails=(L)=>{const out=new Map();for(const l of L||C.leads||[])for(const c of C.contactsOf(l))if(c.email)out.set(c.email.toLowerCase(),`${c.name?c.name+" ":""}<${c.email}> · ${l.name}`);return out};

/* ---------- styles ---------- */
document.head.insertAdjacentHTML("beforeend",`<style id="em-css">
body.v-email .stats{display:none}
#em-root{max-width:none}
.em-tabs{display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin-bottom:12px}
.em-tabs a{color:var(--mute);text-decoration:none;font-weight:700;padding:8px 14px;border-radius:10px;min-height:40px;display:flex;align-items:center;gap:6px}
.em-tabs a[aria-current=page]{background:var(--panel2);color:var(--ink)}
.em-tabs .sp{flex:1}
.em-inbox{display:grid;grid-template-columns:var(--sw,220px) 6px minmax(0,1fr);gap:0;height:var(--ih,calc(100vh - 215px));min-height:360px;border:1px solid var(--line);border-radius:14px 14px 0 0;overflow:hidden;background:var(--panel)}
.em-inbox.noside{grid-template-columns:0 0 minmax(0,1fr)}.em-inbox.noside .em-side,.em-inbox.noside [data-split=side]{display:none}
.em-main{display:flex;min-width:0;min-height:0}
.em-inbox.pane-right .em-main{flex-direction:row}.em-inbox.pane-right .em-list{flex:0 0 var(--lw,400px);max-width:calc(100% - 300px);border-right:0}
.em-inbox.pane-bottom .em-main{flex-direction:column}.em-inbox.pane-bottom .em-list{flex:0 0 var(--lh,300px);max-height:calc(100% - 140px);border-right:0}
.em-inbox.pane-off .em-list{flex:1;border-right:0}.em-inbox.pane-off [data-split=list],.em-inbox.pane-off .em-read{display:none}
.em-read{flex:1}
.em-split{background:var(--line);position:relative;z-index:2;touch-action:none;transition:background .15s}
.em-split:hover,.em-split.drag{background:var(--teal)}
.em-split[data-split=side],.pane-right [data-split=list]{cursor:col-resize;width:6px;flex:0 0 6px}
.pane-bottom [data-split=list]{cursor:row-resize;height:6px;flex:0 0 6px}
.em-hgrip{height:10px;cursor:row-resize;border:1px solid var(--line);border-top:0;border-radius:0 0 14px 14px;background:var(--panel);display:grid;place-items:center;touch-action:none;margin-bottom:6px}
.em-hgrip::after{content:"";width:46px;height:4px;border-radius:4px;background:var(--line)}.em-hgrip:hover::after,.em-hgrip.drag::after{background:var(--teal)}
body.em-dragging,body.em-dragging *{user-select:none!important}body.em-dragging iframe{pointer-events:none}
.em-pop{position:fixed;width:min(760px,94vw);height:min(640px,86vh);background:var(--bg);border:1px solid var(--line);border-radius:14px;box-shadow:0 18px 60px #000c;display:flex;flex-direction:column;min-width:360px;min-height:240px}
.em-pop.min{height:auto!important;min-height:0}.em-pop.min .em-rhead,.em-pop.min .em-rbody,.em-pop.min .rz{display:none}
.em-pop.max{inset:8px!important;width:auto!important;height:auto!important}
.em-pop .chead{display:flex;align-items:center;gap:6px;padding:8px 12px;background:var(--panel);border-bottom:1px solid var(--line);border-radius:14px 14px 0 0;cursor:move;user-select:none;touch-action:none}
.em-pop .chead b{flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.em-pop .chead button{min-height:32px;padding:0 10px;font-size:13px}
.em-pop .rz,#em-comp .rz{position:absolute;z-index:6;touch-action:none}
.em-win .rz[data-rz=n],.em-win .rz[data-rz=s]{left:14px;right:14px;height:7px;cursor:ns-resize}.em-win .rz[data-rz=n]{top:0}.em-win .rz[data-rz=s]{bottom:0}
.em-win .rz[data-rz=e],.em-win .rz[data-rz=w]{top:14px;bottom:14px;width:7px;cursor:ew-resize}.em-win .rz[data-rz=e]{right:0}.em-win .rz[data-rz=w]{left:0}
.em-win .rz[data-rz=nw],.em-win .rz[data-rz=ne],.em-win .rz[data-rz=sw],.em-win .rz[data-rz=se]{width:16px;height:16px}.em-win .rz[data-rz=nw]{top:0;left:0;cursor:nwse-resize}.em-win .rz[data-rz=se]{bottom:0;right:0;cursor:nwse-resize}.em-win .rz[data-rz=ne]{top:0;right:0;cursor:nesw-resize}.em-win .rz[data-rz=sw]{bottom:0;left:0;cursor:nesw-resize}
.em-laymenu{width:290px}.em-laymenu input{width:16px!important;height:16px;min-height:0!important;margin:0;padding:0;flex:0 0 16px}.em-laymenu label{display:flex;gap:8px;align-items:center;padding:6px 10px;font-size:14px;cursor:pointer;border-radius:8px}.em-laymenu label:hover{background:var(--panel2)}.em-laymenu h5{margin:6px 10px 2px;font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--mute)}
.em-side{border-right:1px solid var(--line);overflow-y:auto;padding:10px;background:var(--bg)}
.em-side button.f{display:flex;width:100%;justify-content:space-between;align-items:center;background:transparent;min-height:38px;padding:0 10px;font-weight:600;color:var(--mute);font-size:15px}
.em-side button.f[aria-current=true]{background:var(--blue);color:#fff}
.em-side .n{font-size:12px;background:var(--yel);color:#0b1433;border-radius:99px;padding:0 7px;font-weight:800}
.em-tabs a .n{font-size:12px;background:var(--yel);color:#0b1433;border-radius:99px;padding:0 7px;font-weight:800}
.em-side h4{margin:14px 6px 6px;font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--mute)}
.em-list{border-right:1px solid var(--line);display:flex;flex-direction:column;min-height:0;background:var(--bg)}
.em-revbar{display:flex;gap:10px;align-items:center;justify-content:space-between;padding:10px 12px;border-bottom:1px solid var(--line);background:rgba(120,140,255,.08);font-size:14px}.em-lhead{padding:10px;border-bottom:1px solid var(--line);display:flex;gap:6px}
.em-lhead input{min-height:38px;font-size:14px}
.em-rows{overflow-y:auto;flex:1}
.em-row{display:grid;grid-template-columns:18px minmax(0,1fr) auto;gap:2px 8px;padding:10px 12px;border-bottom:1px solid var(--line);cursor:pointer;position:relative}
.em-row:hover{background:var(--panel)}.em-row[aria-selected=true]{background:var(--panel2)}
.em-row .dot{width:9px;height:9px;border-radius:50%;margin-top:7px}.em-row.unread .dot{background:var(--teal)}
.em-row .w{font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.em-row.unread .w,.em-row.unread .s{font-weight:800}
.em-row .d{font-size:12px;color:var(--mute);white-space:nowrap}
.em-row .s,.em-row .p{grid-column:2/4;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-size:14px}.em-row .p{color:var(--mute);font-size:13px}
.em-row .tags{grid-column:2/4;display:flex;gap:4px;flex-wrap:wrap}
.chipx{font-size:11px;border-radius:99px;padding:1px 8px;background:var(--panel2);color:var(--ink);font-weight:700;white-space:nowrap}
.chipx .gx{border:0;background:none;color:inherit;font:inherit;cursor:pointer;padding:0 0 0 6px;margin:0;line-height:1;opacity:0;transition:opacity .12s}
.chipx:hover .gx,.chipx .gx:focus-visible{opacity:1}.chipx .gx:focus-visible{outline:2px solid currentColor;outline-offset:1px;border-radius:4px}.chipx .gx:hover{color:#ff8c78}
@media (hover:none){.chipx .gx{opacity:1}}
.chipx.lead{background:#4fc1c633;color:var(--teal)}.chipx.camp{background:#f7e46333;color:var(--yel)}.chipx.open{background:#7ee08a33;color:#7ee08a}.chipx.red{background:#e8452c33;color:#ff8c78}
.em-read{display:flex;flex-direction:column;min-height:0;min-width:0}
.em-rhead{padding:12px 16px;border-bottom:1px solid var(--line);display:flex;gap:6px;flex-wrap:wrap;align-items:center;background:var(--bg)}
.em-rhead button{min-height:34px;padding:0 10px;font-size:13px}
.em-rbody{overflow-y:auto;flex:1;padding:14px 16px}
.em-rbody h2{font-size:22px;margin:0 0 10px}
.em-msg{border:1px solid var(--line);border-radius:12px;margin-bottom:10px;background:var(--bg)}
.em-mh{display:flex;gap:10px;padding:10px 12px;cursor:pointer;align-items:baseline;flex-wrap:wrap}
.em-mh b{font-size:15px}.em-mh small{color:var(--mute);font-size:13px}.em-mh .r{margin-left:auto;font-size:12px;color:var(--mute)}
.em-msg iframe{width:100%;border:0;background:#fff;border-radius:0 0 12px 12px;display:block;min-height:60px}
.em-msg .snip{padding:0 12px 10px;color:var(--mute);font-size:14px}
.em-empty{display:grid;place-items:center;height:100%;color:var(--mute);text-align:center;padding:20px}
.em-att{display:flex;gap:6px;flex-wrap:wrap;padding:0 12px 10px}
.menu{position:absolute;z-index:9000;background:var(--bg);border:1px solid var(--line);border-radius:12px;box-shadow:0 14px 40px #000a;padding:6px;min-width:200px}
.menu button{display:block;width:100%;text-align:left;background:transparent;min-height:36px;font-size:14px;font-weight:500}
.menu button:hover{background:var(--panel2)}
/* compose window */
#em-comp{position:fixed;right:24px;bottom:16px;width:min(720px,96vw);height:min(620px,88vh);z-index:30;background:var(--bg);border:1px solid var(--line);border-radius:14px;box-shadow:0 18px 60px #000c;display:flex;flex-direction:column;min-width:380px;min-height:300px}
#em-comp.min{height:auto!important;min-height:0}#em-comp.min .cbody,#em-comp.min .cfoot,#em-comp.min .rz{display:none}
#em-comp.max{inset:8px!important;width:auto!important;height:auto!important}
#em-comp .chead{display:flex;align-items:center;gap:8px;padding:8px 12px;background:var(--panel);border-bottom:1px solid var(--line);border-radius:14px 14px 0 0;cursor:move;user-select:none;touch-action:none}
#em-comp .chead b{flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#em-comp .chead button{min-height:32px;padding:0 10px;font-size:13px}
#em-comp .cbody{flex:1;display:flex;flex-direction:column;min-height:0;padding:8px 12px;gap:6px}
#em-comp .fld{display:grid;grid-template-columns:60px 1fr auto;align-items:center;gap:6px;font-size:14px;color:var(--mute)}
#em-comp .fld input,#em-comp .fld select{min-height:36px;font-size:14px;padding:4px 10px}
.tbar2{display:flex;gap:4px;flex-wrap:wrap;align-items:center;border:1px solid var(--line);border-radius:10px;padding:4px;background:var(--panel)}
.tbar2 button,.tbar2 select{min-height:30px;padding:0 9px;font-size:13px;background:transparent;width:auto}
.tbar2 button:hover{background:var(--panel2)}
.ed{flex:1;min-height:120px;overflow-y:auto;background:#fff;color:#1f2433;border-radius:10px;padding:12px 14px;font:15px/1.55 Arial,sans-serif;outline:none}
.ed a{color:#3b4fd8}.ed:focus{box-shadow:0 0 0 3px var(--yel)}
#em-comp .cfoot{display:flex;gap:8px;align-items:center;padding:8px 12px;border-top:1px solid var(--line);flex-wrap:wrap}
#em-comp .cfoot .sp{flex:1}
#em-comp .rz{position:absolute;z-index:6;touch-action:none}
/* templates */
.tpl-list td{vertical-align:top}.tpl-list .tsort{border:0;padding:0 4px;min-height:28px;font-weight:800;font-size:13px}.tpl-list .tbtns{white-space:nowrap;text-align:right}.tpl-list .tbtns button{min-height:32px;padding:0 10px;font-size:13px}.tpl-list tr.open>td{border-bottom:0}.tpl-list .tpvrow td{padding-top:0}
.tpl-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:12px}
.tpl-card{border:1px solid var(--line);border-radius:14px;overflow:hidden;background:var(--panel);display:flex;flex-direction:column}
.tpl-card .th{height:170px;overflow:hidden;background:#fff;position:relative;cursor:pointer}
.tpl-card .th iframe{width:600px;height:680px;border:0;transform:scale(.42);transform-origin:0 0;pointer-events:none}
.tpl-card .inf{padding:10px 12px;display:grid;gap:4px}.tpl-card .inf small{color:var(--mute)}
.tpl-card .btns{display:flex;gap:6px;padding:0 12px 12px;flex-wrap:wrap}.tpl-card .btns button{min-height:32px;font-size:13px;padding:0 10px}
.bld{display:grid;grid-template-columns:200px minmax(0,1fr) 300px;gap:12px;height:calc(100vh - 250px);min-height:520px}
.bld>div{border:1px solid var(--line);border-radius:14px;background:var(--panel);overflow-y:auto;min-height:0}
.pal{padding:10px;display:grid;gap:6px;align-content:start}
.pal button{justify-content:flex-start;display:flex;gap:8px;align-items:center;text-align:left;min-height:40px;font-size:14px;cursor:grab}
.canvas{background:#e9ecf5!important;padding:18px}
.canvas .page{margin:auto;box-shadow:0 6px 24px #0b143322}
.blk{position:relative;outline:1px dashed transparent;cursor:pointer}
.blk:hover{outline-color:#3b4fd880}.blk.sel{outline:2px solid #3b4fd8}
.blk .bt{position:absolute;right:4px;top:-14px;display:none;gap:3px;z-index:3}
.blk.sel .bt,.blk:hover .bt{display:flex}
.blk .bt button{min-height:24px;padding:0 7px;font-size:12px;background:#3b4fd8;color:#fff;border-radius:6px}
.blk.drop-before{box-shadow:0 -3px 0 #f7a823}.blk.drop-after{box-shadow:0 3px 0 #f7a823}
.canvas .emptyc{padding:40px;text-align:center;color:#6b7390;border:2px dashed #b9c0dc;border-radius:12px;background:#fff}
.props{padding:12px;display:grid;gap:10px;align-content:start}
.props h3{font-size:16px}
.props .row2{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.props textarea{min-height:110px;font:13px/1.4 ui-monospace,Menlo,monospace}
.code{width:100%;height:calc(100vh - 250px);min-height:520px;font:13px/1.5 ui-monospace,Menlo,monospace;white-space:pre;tab-size:2}
.pv{display:grid;place-items:start center;background:#e9ecf5;border-radius:14px;padding:16px;height:calc(100vh - 250px);min-height:520px;overflow:auto}
.pv iframe{background:#fff;border:0;border-radius:8px;box-shadow:0 6px 24px #0b143322;height:100%;min-height:500px}
.seg{display:inline-flex;background:var(--panel);border-radius:10px;padding:3px;gap:3px}.seg button{min-height:34px;font-size:14px;background:transparent}.seg button[aria-pressed=true]{background:var(--blue);color:#fff}
/* campaigns */
.ctab td,.ctab th{padding:10px 8px;border-bottom:1px solid var(--line);text-align:left;font-size:14px;vertical-align:middle}
.ctab{width:100%;border-collapse:collapse}
.st{font-size:12px;font-weight:800;border-radius:99px;padding:2px 9px;text-transform:uppercase;letter-spacing:.04em}
.st.draft{background:var(--panel2)}.st.running{background:#7ee08a33;color:#7ee08a}.st.scheduled{background:#6f86ff33;color:#9fb0ff}.st.paused{background:#f7e46333;color:var(--yel)}.st.done{background:#4fc1c633;color:var(--teal)}.st.cancelled{background:#e8452c33;color:#ff8c78}.st.ended{background:#e8452c22;color:#ffb3a6}
.cmode{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin:0 0 12px}.cmode .seg button{min-height:38px;padding:0 14px;font-weight:700}
.copyband{display:flex;gap:8px;align-items:center;flex-wrap:wrap;color:var(--ink)}.copyband>span:first-child{flex:1 1 300px}.copyband .sp{display:none}
.cpv{border:1px solid var(--line);border-radius:12px;overflow:hidden;background:#fff}.cpv .cpvh{background:var(--panel2);color:var(--ink);padding:8px 12px;font-size:14px;display:flex;gap:8px;flex-wrap:wrap;align-items:baseline}.cpv iframe{width:100%;border:0;display:block;height:360px;background:#fff}
.tpick{position:relative;display:inline-block}.tpick-btn{min-height:36px;max-width:320px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.tpick-pop{position:absolute;z-index:60;top:calc(100% + 4px);left:0;width:min(520px,80vw);background:var(--panel);border:1px solid var(--line);border-radius:12px;box-shadow:0 12px 32px #0008;padding:8px;display:grid;gap:6px}
.tpick-pop[hidden]{display:none}.tpick-pop input{min-height:38px}.tpick-list{max-height:360px;overflow:auto;display:grid;gap:2px}
.tpick-it{display:grid;gap:1px;text-align:left;padding:7px 10px;border-radius:8px;cursor:pointer;border:0;background:none;color:var(--ink);min-height:0;font-weight:400}.tpick-it b{font-weight:700;font-size:14px}.tpick-it small{color:var(--mute);font-size:12px}
.tpick-it:hover,.tpick-it.act{background:var(--panel2)}.tpick-it.act{outline:2px solid var(--acc,#6f86ff)}
.sigrow{display:grid;grid-template-columns:minmax(180px,260px) 1fr auto;gap:10px;align-items:start;padding:10px 0;border-top:1px solid var(--line)}.sigrow:first-child{border-top:0}.sigrow .ed{min-height:70px;max-height:220px;overflow:auto}
@media(max-width:700px){.sigrow{grid-template-columns:1fr}}
.step{border:1px solid var(--line);border-radius:14px;padding:12px;background:var(--panel);margin-bottom:10px;display:grid;gap:8px}
.step .sh{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.step .sh b{flex:1}
.wait{display:flex;gap:6px;align-items:center;font-size:14px;color:var(--mute);flex-wrap:wrap}.wait input{width:80px;min-height:36px}
tr.hsend{cursor:pointer}tr.hsend:hover td,tr.hsend.open td{background:var(--panel2)}tr.hpeople>td{background:var(--bg);padding:10px 12px 14px}.hgrp{border:0;cursor:pointer;min-height:0;font:inherit;font-size:12px;margin:2px 0}.hgrp:hover{text-decoration:underline}
.kp{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:10px;margin:12px 0}
.kp div{background:var(--panel);border-radius:12px;padding:10px 12px}.kp b{display:block;font-size:24px;font-weight:800}.kp small{color:var(--mute)}
.acct{border:1px solid var(--line);border-radius:14px;padding:14px;background:var(--panel);display:grid;gap:6px;margin-bottom:10px}
.acct .ah{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.acct .ah b{font-size:17px}
.prov{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:8px}
.prov button{min-height:64px;text-align:left;display:grid;align-content:center;font-size:15px}.prov button small{color:var(--mute);font-weight:500}
.prov button[aria-pressed=true]{outline:3px solid var(--blue)}
.help{background:var(--panel2);border-radius:12px;padding:10px 12px;font-size:14px;color:var(--mute)}
.help a{color:var(--teal)}
@media(max-width:1000px){.em-inbox,.em-inbox.noside{grid-template-columns:1fr;height:auto}.em-split,.em-hgrip{display:none}.em-inbox .em-main{flex-direction:column!important}.em-inbox .em-list{flex:none!important;max-height:45vh}.em-inbox.pane-off .em-list{max-height:none}.em-pop{inset:6px!important;width:auto!important;height:auto!important}.em-side{display:flex;flex-wrap:wrap;gap:4px;border-right:0;border-bottom:1px solid var(--line)}.em-side button.f{width:auto}.em-side h4{display:none}.em-list{max-height:45vh}.bld{grid-template-columns:1fr;height:auto}.bld>div{max-height:none}}
</style>`);

/* ---------- data ---------- */
async function loadMeta(){try{S.meta=await api("GET","/api/mail/meta")}catch(e){S.meta=S.meta||{accounts:[],unread:{},settings:{},presets:{}}}return S.meta}
async function loadThreads(keep){
 const p=new URLSearchParams({folder:S.folder,account:S.account,q:S.q,offset:S.offset});
 S.loadingList=true;
 try{const j=await api("GET","/api/mail/threads?"+p);const sig=JSON.stringify(j.threads.map(t=>[t.key,t.unread,t.starred,t.count,t.folder,t.opens,t.lead_id]));
  const changed=sig!==S.listSig;S.listSig=sig;S.threads=j.threads;S.total=j.total;S.loadingList=false;return changed}
 catch(e){S.loadingList=false;S.threads=[];return true}}
async function openThread(key){S.key=key;S.thread=[];drawReader();
 try{S.thread=await api("GET","/api/mail/thread?key="+encodeURIComponent(key))}catch(e){S.thread=[]}
 const t=S.threads.find(x=>x.key===key);if(t&&t.unread){t.unread=false;drawList();loadMeta().then(drawSide)}
 drawReader()}

/* ---------- mount / tabs ---------- */
function mount(M){
 document.body.classList.add("v-email");
 const tab=sub();
 if(M.querySelector("#em-root")&&S.tab===tab)return;
 S.tab=tab;
 M.innerHTML=`<div id="em-root"><div class="em-tabs">${[["inbox","Inbox"],["templates","Templates"],["campaigns","Drips & blasts"],["ai","AI writer"],["accounts","Accounts & settings"]].map(([k,n])=>`<a href="#email${k==="inbox"?"":"/"+k}" ${S.tab===k?'aria-current="page"':""}>${n}${k==="ai"?`<span class="n" data-aicount ${S.meta&&S.meta.ai_approvals?"":"hidden"}>${S.meta&&S.meta.ai_approvals||""}</span>`:""}</a>`).join("")}<span class="sp"></span><button class="pri" data-ecompose>✏ Compose</button></div><div id="em-body"></div></div>`;
 if(!S.meta)loadMeta().then(()=>showTab());else showTab();
 clearInterval(S.poll);S.poll=setInterval(()=>{if(C.view!=="email"||document.hidden)return;if(S.tab==="inbox")refreshList();if(S.tab==="campaigns"&&S.camp&&S.camp.id&&!histId())loadCamp(S.camp.id,true)},20000);
}
function unmount(){document.body.classList.remove("v-email")}
function showTab(){const B=$q("#em-body");if(!B)return;
 if(S.tab==="inbox")return drawInbox(B);if(S.tab==="templates")return drawTemplates(B);if(S.tab==="campaigns")return drawCampaigns(B);if(S.tab==="ai")return drawAI(B);return drawAccounts(B)}
/* AI writer: its own file (aiwriter.js), loaded the first time the tab opens */
function drawAI(B){if(window.AIWriter)return AIWriter.draw(B);B.innerHTML=`<p class="mute">Loading AI writer…</p>`;if(!$q("#aiw-js")){const es=document.createElement("script");es.id="aiw-js";es.src="/app/aiwriter.js";es.onload=()=>{if(S.tab==="ai"&&window.AIWriter)AIWriter.draw($q("#em-body"))};es.onerror=()=>{B.innerHTML=`<p class="mute">Couldn't load the AI writer. Reload the page.</p>`};document.head.appendChild(es)}}
/* Open a design (an AI draft) in the template builder as a new, unsaved template */
function openInEditor(t){S.tpls=null;const T={name:"",category:"",subject:"",shared:true,...t,design:JSON.parse(JSON.stringify(t.design))};if(sub()==="templates"){editTemplate(T);S.tpl.dirty=true;return}S.tpl={...T,mode:"design",sel:null,pv:"desktop",dirty:true};location.hash="#email/templates"}

/* ---------- inbox ---------- */
function drawInbox(B){
 if(location.hash==="#email/review"&&S.folder!=="review"){S.folder="review";S.key=null;S.offset=0;S.listSig=""}
 if(S.meta&&!S.meta.accounts.length){B.innerHTML=`<div class="box" style="padding:28px;text-align:center"><h2 style="margin-bottom:8px">Connect your email</h2><p class="mute">Add your Gmail, Microsoft 365 or any IMAP/SMTP mailbox. Your mail shows up here and on each lead's timeline.</p><a class="ebtn" href="#email/accounts" style="display:inline-flex">Add an email account</a></div>`;return}
 B.innerHTML=`<div class="em-inbox" id="em-inbox"><nav class="em-side" aria-label="Mail folders" id="em-side"></nav><div class="em-split" data-split="side" role="separator" aria-orientation="vertical" aria-label="Resize folders" title="Drag to resize. Double-click to reset."></div><div class="em-main"><section class="em-list"><div class="em-lhead"><input type="search" id="em-q" placeholder="Search mail…" aria-label="Search mail" value="${esc(S.q)}"><button class="ghost sm" data-esync title="Check for new mail now">↻</button><button class="ghost sm" data-elayout title="Layout: reading pane right, bottom or off" aria-label="Layout">▥</button></div><div class="em-rows" id="em-rows" role="listbox" aria-label="Conversations"></div></section><div class="em-split" data-split="list" role="separator" aria-label="Resize reading pane" title="Drag to resize. Double-click to reset."></div><section class="em-read" id="em-read" aria-label="Reading pane"></section></div></div><div class="em-hgrip" data-split="height" role="separator" aria-orientation="horizontal" aria-label="Resize mail height" title="Drag to make the mail area taller or shorter. Double-click to reset."></div>`;
 applyLayout();
 drawSide();drawList();drawReader();refreshList(true);
}
function drawSide(){const el=$q("#em-side");if(!el||!S.meta)return;
 const unread=Object.values(S.meta.unread||{}).reduce((a,b)=>a+b,0),readable=S.meta.accounts.filter(a=>a.readable);
 el.innerHTML=FOLDERS.map(([k,n,i])=>`<button class="f" data-efolder="${k}" aria-current="${S.folder===k}"><span>${i} ${n}</span>${k==="inbox"&&unread?`<span class="n">${unread}</span>`:k==="review"&&S.meta.review?`<span class="n">${S.meta.review}</span>`:""}</button>`).join("")+
 (readable.length>1?`<h4>Mailboxes</h4><button class="f" data-eacct="all" aria-current="${S.account==="all"}"><span>All mailboxes</span></button>`+readable.map(a=>`<button class="f" data-eacct="${a.id}" aria-current="${String(S.account)===String(a.id)}" title="${esc(a.email)}"><span style="overflow:hidden;text-overflow:ellipsis">${esc(a.label||a.email)}</span>${S.meta.unread[a.id]?`<span class="n">${S.meta.unread[a.id]}</span>`:""}</button>`).join(""):"")+
 `<h4>Keys</h4><p class="mute" style="font-size:12px;margin:0 6px">c compose · r reply · a reply all · f forward · e archive · # trash · s star · u unread · j/k next/previous · / search</p>`}
async function refreshList(first){const ch=await loadThreads();if(first||ch)drawList();
 if(first&&!S.key&&S.threads[0]&&window.innerWidth>1000){}}
function drawList(){const el=$q("#em-rows");if(!el)return;
 if(!S.threads.length){el.innerHTML=`<div class="em-empty">${S.loadingList?"Loading…":S.q?"No mail matches.":S.folder==="review"?"Nothing to review. Follow-up emails the AI writes after its calls wait here (turn them on in Dialer → campaign → AI agent).":`Nothing in ${FOLDERS.find(f=>f[0]===S.folder)[1]}.`}</div>`;return}
 el.innerHTML=(S.folder==="review"?`<div class="em-revbar"><span>${S.threads.length} email${S.threads.length===1?"":"s"} written by AI after calls. Check them, then send.</span><button class="pri sm" data-erevall>✓ Approve and send all</button></div>`:"")+S.threads.map(t=>{const out=t.direction==="out",ppl=out||["sent","draft","scheduled","outbox","failed","review"].includes(S.folder)?"To: "+(t.to||[]).map(who).join(", "):who(t.from);
  const ln=t.lead_id&&leadName(t.lead_id);
  return `<div class="em-row ${t.unread?"unread":""}" role="option" tabindex="-1" aria-selected="${S.key===t.key}" data-ekey="${esc(t.key)}"><span class="dot"></span><span class="w">${esc(ppl)}${t.count>1?` <span class="mute">(${t.count})</span>`:""}</span><span class="d">${t.folder==="scheduled"?"🕓 "+esc(fmt(t.scheduled_at)):esc(fmt(t.date))} <button class="ghost" data-estar="${esc(t.key)}" aria-label="${t.starred?"Unstar":"Star"}" style="min-height:22px;padding:0 4px;border:0;color:${t.starred?"var(--yel)":"var(--mute)"}">${t.starred?"★":"☆"}</button></span><span class="s">${esc(t.subject||"(no subject)")}</span><span class="p">${esc(t.snippet)}</span>${ln||t.campaign||t.opens||t.error?`<span class="tags">${ln?`<span class="chipx lead">● ${esc(ln)}</span>`:""}${t.campaign?`<span class="chipx camp">${esc(t.campaign)}</span>`:""}${out&&t.opens?`<span class="chipx open">Opened ${t.opens}×${t.clicks?` · ${t.clicks} click${t.clicks>1?"s":""}`:""}</span>`:""}${t.error?`<span class="chipx red" title="${esc(t.error)}">Problem</span>`:""}</span>`:""}</div>`}).join("")+
 (S.total>S.offset+100?`<div style="padding:10px;text-align:center"><button class="ghost sm" data-emore>Show more</button></div>`:"")}
function drawReader(){const el=$q("#em-read");if(!el)return;
 if(!S.key){el.innerHTML=`<div class="em-empty"><div><div style="font-size:42px">✉</div>Pick a conversation to read it.<br><span style="font-size:14px">Mail to and from your leads also shows on each lead's timeline.</span></div></div>`;return}
 const T=S.thread;if(!T.length){el.innerHTML=`<div class="em-empty">Loading…</div>`;return}
 const last=T[T.length-1],st=T.some(m=>m.starred),lead=T.map(m=>m.lead_id).find(Boolean),mine=S.meta.accounts.some(a=>a.id===last.account);
 const draftish=["draft","scheduled","failed","outbox"].includes(last.folder),rev=last.folder==="review",busy=rev&&["writing","busy"].includes(last.ai_state);
 el.innerHTML=`<div class="em-rhead">${rev?(busy?`<span class="chipx">✍ The AI is writing this email…</span>`:`<button class="pri" data-erevok="${last.id}">✓ Approve and send</button>`)+`<button data-eedit="${last.id}">Edit</button><button class="ghost" data-erevdel="${last.id}">Discard</button>${last.ai_call?`<span class="chipx" title="Written from AI call ${last.ai_call}">🤖 From an AI call</span>`:""}`:draftish?`${last.folder==="scheduled"?`<span class="chipx">🕓 Sends ${esc(full(last.scheduled_at))}</span><button class="pri" data-esendnow="${last.id}">Send now</button>`:""}<button data-eedit="${last.id}">Edit</button><button class="ghost" data-edel="${last.id}">${last.folder==="draft"?"Discard draft":"Cancel send"}</button>`:
  `<button data-ereply="r">↩ Reply</button><button data-ereply="a">↩↩ Reply all</button><button data-ereply="f">→ Forward</button><button class="ghost" data-emove="archive" title="Archive (e)">🗄 Archive</button><button class="ghost" data-emove="trash" title="Trash (#)">🗑</button><button class="ghost" data-estarthread>${st?"★ Starred":"☆ Star"}</button><button class="ghost" data-eunread>Mark unread</button><button class="ghost" data-esnooze>⏰ Snooze</button>${S.folder!=="inbox"&&last.folder!=="inbox"&&last.direction==="in"?`<button class="ghost" data-emove="inbox">Move to Inbox</button>`:""}`}
  <span style="flex:1"></span>${lead?`<a class="chipx lead" style="padding:6px 10px;text-decoration:none;font-size:13px" href="${C.leadHref(lead)}">● ${esc(leadName(lead)||"Lead")}</a>`:""}<button class="ghost" data-elink>${lead?"Change lead":"🔗 Link to lead"}</button><button class="ghost" data-epop="${esc(S.key)}" title="Open in its own window you can move and resize">⧉ Pop out</button></div>
 <div class="em-rbody"><h2>${esc(last.subject||"(no subject)")}</h2>${T.map((m,i)=>msgHTML(m,i===T.length-1||!m.read)).join("")}</div>`;
 T.forEach((m,i)=>{if(i===T.length-1||!m.read)fillFrame(m)});
}
function msgHTML(m,open){const out=m.direction==="out";
 return `<article class="em-msg" data-emsg="${m.id}"><div class="em-mh" data-etoggle="${m.id}"><b>${esc(who(m.from))}</b><small>${esc(addrOf(m.from))}</small><small>to ${esc((m.to||[]).map(who).join(", "))}${m.cc&&m.cc.length?", cc "+esc(m.cc.map(who).join(", ")):""}</small>
 <span class="r">${m.campaign?`<span class="chipx camp">${esc(m.campaign)}</span> `:""}${out?`<span class="chipx ${m.opens?"open":""}" title="${m.first_open_at?"First opened "+esc(full(m.first_open_at)):"Not opened yet (or images are blocked)"}">${m.opens?`Opened ${m.opens}×`:"Not opened"}${m.clicks?` · ${m.clicks} click${m.clicks>1?"s":""}`:""}</span> `:""}${esc(full(m.date))}</span></div>
 ${m.error?`<div class="snip" style="color:#ff8c78">⚠ ${esc(m.error)}</div>`:""}
 ${open?`<iframe sandbox="allow-same-origin allow-popups allow-popups-to-escape-sandbox" title="Email from ${esc(who(m.from))}" data-eframe="${m.id}"></iframe>${(m.attachments||[]).length?`<div class="em-att">${m.attachments.map(a=>`<span class="chipx">📎 ${esc(a.name)} <span class="mute">${Math.max(1,Math.round(a.size/1024))} KB</span></span>`).join("")}<span class="mute" style="font-size:12px">Open attachments in your mail app.</span></div>`:""}`:`<div class="snip">${esc(m.snippet)}</div>`}</article>`}
function fillFrame(m,root){const f=$q(`[data-eframe="${m.id}"]`,root||$q("#em-read")||document);if(!f)return;
 const body=m.html||`<pre style="white-space:pre-wrap;font:15px/1.5 Arial,sans-serif;margin:0">${esc(m.text)}</pre>`;
 f.srcdoc=`<!doctype html><html><head><base target="_blank"><meta charset="utf-8"><style>body{margin:12px 14px;font:15px/1.5 Arial,sans-serif;color:#1f2433;word-wrap:break-word}img{max-width:100%;height:auto}blockquote{margin:0 0 0 8px;padding-left:10px;border-left:3px solid #ccd}</style></head><body>${body}</body></html>`;
 f.onload=()=>{try{const h=f.contentDocument.documentElement.scrollHeight;f.style.height=Math.min(Math.max(h+8,60),6000)+"px"}catch(e){f.style.height="500px"}}}

/* ---------- compose ---------- */
const sigBlock=a=>a&&(a.signature||"").trim()?`<br><br>${a.signature}`:"";
let CP=null;
function compose(o={}){
 if(!S.meta)return loadMeta().then(()=>compose(o));
 const accts=(S.meta.accounts||[]);
 if(!accts.length){toast("Connect an email account first");location.hash="#email/accounts";return}
 if(CP&&!confirm("Replace the email you're writing?"))return;
 closeCompose();
 const acc=accts.find(a=>a.id===o.account)||accts.find(a=>a.mine&&a.provider!=="mailgun")||accts[0];
 CP={id:o.draftId||null,reply:o.replyTo||null,lead:o.leadId||"",acc:acc.id,files:(o.files||[]).slice()};
 const sig=o.html!==undefined?"":`<div data-sig>${sigBlock(acc)}</div>`;
 document.body.insertAdjacentHTML("beforeend",`<section id="em-comp" role="dialog" aria-label="New email"><div class="chead" data-cdrag><b id="cTitle">${esc(o.subject||"New email")}</b><button class="ghost" data-cmin title="Minimize">_</button><button class="ghost" data-cmax title="Full screen">⤢</button><button class="ghost" data-cclose title="Close">✕</button></div>
 <div class="cbody"><div class="fld">From<select id="cFrom">${accts.map(a=>`<option value="${a.id}" ${a.id===acc.id?"selected":""}>${esc((a.from_name?a.from_name+" ":"")+"<"+a.email+">")}${a.provider==="mailgun"?" · Mailgun":""}${a.mine?"":" · shared"}</option>`).join("")}</select><span></span></div>
 <div class="fld">To<input id="cTo" list="emAddr" value="${esc((o.to||[]).join(", "))}" placeholder="name@company.com, …" autocomplete="off"><button class="ghost sm" data-ccc>Cc/Bcc</button></div>
 <div class="fld" id="cCcRow" style="display:${(o.cc||[]).length?"grid":"none"}">Cc<input id="cCc" list="emAddr" value="${esc((o.cc||[]).join(", "))}"><span></span></div>
 <div class="fld" id="cBccRow" style="display:none">Bcc<input id="cBcc" list="emAddr"><span></span></div>
 <div class="fld">Subject<input id="cSubj" value="${esc(o.subject||"")}"><span></span></div>
 ${toolbar("c")}
 <div class="ed" id="cEd" contenteditable="true" role="textbox" aria-multiline="true" aria-label="Message">${o.html!==undefined?o.html:""}${sig}${o.quote||""}</div>
 ${CP.lead?`<div class="mute" style="font-size:13px">Logged on lead: <b>${esc(leadName(CP.lead))}</b> · merge fields like {{contact.first_name}} fill in for this lead</div>`:`<div class="mute" style="font-size:13px">Tip: merge fields like {{contact.first_name}} fill in automatically when the address belongs to a lead.</div>`}</div>
 <div id="cFiles" class="em-att" style="margin:0 12px"></div>
 <div class="cfoot"><button class="pri" data-csend>Send</button><label class="ghost sm" style="display:inline-flex;align-items:center;gap:4px;cursor:pointer;border:1px solid var(--line);border-radius:9px;padding:0 10px;min-height:36px;font-size:14px" title="Attach files (up to 20 MB each)">📎 Attach<input type="file" multiple data-cattach style="display:none"></label><button class="ghost" data-csched>🕓 Schedule…</button><label style="display:flex;gap:6px;align-items:center;font-size:13px"><input type="checkbox" id="cTrack" checked> Track opens & clicks</label><span class="sp"></span><span class="mute" id="cStat" style="font-size:13px"></span><button class="ghost sm" data-cdraft>Save draft</button></div>
 ${["n","s","e","w","nw","ne","sw","se"].map(d=>`<span class="rz" data-rz="${d}"></span>`).join("")}</section><datalist id="emAddr">${[...allEmails()].slice(0,3000).map(([e,l])=>`<option value="${esc(e)}">${esc(l)}</option>`).join("")}</datalist>`);
 const W=$q("#em-comp");winify(W,$q("[data-cdrag]",W));drawFiles();
 setTimeout(()=>{(o.to&&o.to.length?(o.subject?$q("#cEd"):$q("#cSubj")):$q("#cTo")).focus();if(o.to&&o.to.length&&o.subject){const r=document.createRange();r.setStart($q("#cEd"),0);r.collapse(true);const s=getSelection();s.removeAllRanges();s.addRange(r)}},30);
 $q("#cSubj").addEventListener("input",e=>{$q("#cTitle").textContent=e.target.value||"New email"});
 // The signature follows the address it sends from (each address has its own, in Accounts & settings).
 $q("#cFrom").addEventListener("change",e=>{const a=acctById(+e.target.value),sg=$q("#cEd [data-sig]");CP.acc=+e.target.value;if(sg)sg.innerHTML=sigBlock(a)});
}
/* attachments (Compose and templates): uploaded first, then sent with the email as {name,path,size,type} */
const kb=n=>n>1048576?(n/1048576).toFixed(1)+" MB":Math.max(1,Math.round(n/1024))+" KB";
async function uploadFile(f){const fd=new FormData();fd.append("file",f);const tok=(document.cookie.match(/csrftoken=([^;]+)/)||[])[1]||"";
 const r=await fetch("/api/mail/files",{method:"POST",credentials:"same-origin",headers:{"X-CSRFToken":tok},body:fd});let j=null;try{j=await r.json()}catch(e){}if(!r.ok)throw new Error((j&&j.detail)||"Couldn't upload "+f.name);return j}
const fileChips=(files,attr)=>(files||[]).map((f,i)=>`<span class="chipx">📎 <a href="/api/mail/files/${f.path.split("/").map(encodeURIComponent).join("/")}" target="_blank" rel="noopener">${esc(f.name)}</a> <span class="mute">${kb(f.size||0)}</span> <button type="button" class="ghost sm" ${attr}="${i}" aria-label="Remove ${esc(f.name)}" style="min-height:24px;padding:0 6px">✕</button></span>`).join("");
function drawFiles(){const el=$q("#cFiles");if(el&&CP)el.innerHTML=fileChips(CP.files,"data-cfdel")}
async function addFiles(list,to,redraw){for(const f of list){if(f.size>20*1048576){toast(f.name+" is over 20 MB");continue}try{to.push(await uploadFile(f));redraw()}catch(e){toast(e.message)}}}
document.addEventListener("change",e=>{const t=e.target;if(t.matches&&t.matches("[data-cattach]")&&CP){addFiles([...t.files],CP.files,drawFiles);t.value=""}
 if(t.matches&&t.matches("[data-tattach]")&&S.tpl){S.tpl.files=S.tpl.files||[];S.tpl.dirty=true;addFiles([...t.files],S.tpl.files,drawTplFiles);t.value=""}});
document.addEventListener("click",e=>{const d=e.target.closest&&e.target.closest("[data-cfdel],[data-tfdel]");if(!d)return;
 if(d.dataset.cfdel!==undefined&&CP){CP.files.splice(+d.dataset.cfdel,1);drawFiles()}else if(d.dataset.tfdel!==undefined&&S.tpl){S.tpl.files.splice(+d.dataset.tfdel,1);S.tpl.dirty=true;drawTplFiles()}});
function drawTplFiles(){const el=$q("#tFiles");if(el&&S.tpl)el.innerHTML=fileChips(S.tpl.files,"data-tfdel")||`<span class="mute" style="font-size:13px">No attachments. Files added here go out with every email that uses this template.</span>`}
/* full version: the page holds only some leads, so typing in To / Cc / Bcc also searches the server and adds those
   leads' addresses to the suggestions */
let _adT=0,_adSeq=0;
document.addEventListener("input",e=>{const t=e.target;if(!C.serverLeads||!t||!["cTo","cCc","cBcc"].includes(t.id))return;
 const q=t.value.split(/[,;]/).pop().trim();if(q.length<2)return;clearTimeout(_adT);const n=++_adSeq;
 _adT=setTimeout(()=>C.findLeads(q,30).then(L=>{const d=$q("#emAddr");if(!d||n!==_adSeq)return;const have=new Set([...d.options].map(o=>o.value.toLowerCase()));
  for(const [em,lab] of allEmails(L))if(!have.has(em)){const o=document.createElement("option");o.value=em;o.textContent=lab;d.prepend(o)}}).catch(()=>{}),250)});
function closeCompose(){const w=$q("#em-comp");if(w)w.remove();const d=$q("#emAddr");if(d)d.remove();CP=null}
function toolbar(p){return `<div class="tbar2" role="toolbar" aria-label="Formatting"><button data-cmd="bold" title="Bold"><b>B</b></button><button data-cmd="italic" title="Italic"><i>I</i></button><button data-cmd="underline" title="Underline"><u>U</u></button><button data-cmd="insertUnorderedList" title="Bullets">• List</button><button data-cmd="insertOrderedList" title="Numbers">1. List</button><button data-cmd="createLink" title="Link">🔗 Link</button><button data-cmd="insertImage" title="Image from a web address">🖼 Image</button><button data-cmd="removeFormat" title="Clear formatting">Clear</button><select data-cmerge aria-label="Insert merge field"><option value="">{{ }} Merge field…</option>${MERGE.map(([k,n])=>`<option value="${k}">${esc(n)}</option>`).join("")}</select>${p==="s"?INS_BTN:""}${p==="c"?`<div class="tpick"><button type="button" class="ghost tpick-btn" data-ctplbtn aria-haspopup="listbox" aria-expanded="false" title="Insert a template">📄 Template… ▾</button><div class="tpick-pop" hidden><input type="search" data-ctplq placeholder="Search templates by name or subject…" aria-label="Search templates" autocomplete="off"><div class="tpick-list" role="listbox" aria-label="Templates, newest first" data-ctpllist></div></div></div>`:""}</div>`}
// Template picker in Compose: searchable, newest first.
async function openTplPick(btn){const pop=btn.nextElementSibling;if(!pop)return;
 const ed=$q("#cEd"),sel=getSelection();if(CP&&ed&&sel.rangeCount&&ed.contains(sel.getRangeAt(0).startContainer))CP.range=sel.getRangeAt(0).cloneRange();
 pop.hidden=false;btn.setAttribute("aria-expanded","true");const q=$q("[data-ctplq]",pop);q.value="";S.tpIdx=0;
 $q("[data-ctpllist]",pop).innerHTML=`<div class="mute" style="padding:8px">Loading…</div>`;q.focus();
 if(!S.tpls){try{S.tpls=await api("GET","/api/mail/templates")}catch(e){S.tpls=[]}}drawTplPick()}
function closeTplPick(){const pop=$q(".tpick-pop:not([hidden])");if(!pop)return;pop.hidden=true;const b=pop.previousElementSibling;if(b)b.setAttribute("aria-expanded","false")}
function tplPickList(){const q=(($q("[data-ctplq]")||{}).value||"").trim().toLowerCase();
 return tplSorted((S.tpls||[]).filter(t=>!q||[t.name,t.subject,t.category].some(x=>(x||"").toLowerCase().includes(q))),"created_at",-1)}
function drawTplPick(){const el=$q("[data-ctpllist]");if(!el)return;const L=tplPickList();S.tpIdx=Math.max(0,Math.min(S.tpIdx||0,L.length-1));
 el.innerHTML=L.length?L.map((t,i)=>`<button type="button" role="option" class="tpick-it${i===S.tpIdx?" act":""}" aria-selected="${i===S.tpIdx}" data-ctplpick="${t.id}"><b>${esc(t.name)}</b><small>${esc(t.subject||"No subject")}${t.category?" · "+esc(t.category):""} · ${t.shared?"Team":"Only me"} · created ${esc(fmt(t.created_at))}</small></button>`).join(""):`<div class="mute" style="padding:8px">${(S.tpls||[]).length?"No templates match.":"No templates yet."}</div>`;
 const a=$q(".tpick-it.act",el);if(a)a.scrollIntoView({block:"nearest"})}
function applyTpl(T){closeTplPick();if(!T||!$q("#cEd"))return;if(!$q("#cSubj").value){$q("#cSubj").value=T.subject||"";$q("#cTitle").textContent=T.subject||"New email"}
 const ed=$q("#cEd");ed.focus();const sel=getSelection();sel.removeAllRanges();
 if(CP&&CP.range&&ed.contains(CP.range.startContainer))sel.addRange(CP.range);else{const r=document.createRange();r.setStart(ed,0);r.collapse(true);sel.addRange(r)}
 document.execCommand("insertHTML",false,T.html||"");if(CP)CP.range=null;
 if(CP&&(T.files||[]).length){for(const f of T.files)if(!CP.files.some(x=>x.path===f.path))CP.files.push(f);drawFiles()}}
document.addEventListener("click",e=>{const t=e.target;if(!t.closest)return;const b=t.closest("[data-ctplbtn]");
 if(b){const pop=b.nextElementSibling;if(pop&&!pop.hidden)closeTplPick();else openTplPick(b);return}
 const p=t.closest("[data-ctplpick]");if(p){applyTpl((S.tpls||[]).find(z=>z.id===+p.dataset.ctplpick));return}
 if(!t.closest(".tpick"))closeTplPick()});
document.addEventListener("pointerdown",e=>{const b=e.target.closest&&e.target.closest("[data-ctplbtn]");if(!b||!CP)return;const ed=$q("#cEd"),sel=getSelection();if(ed&&sel.rangeCount&&ed.contains(sel.getRangeAt(0).startContainer))CP.range=sel.getRangeAt(0).cloneRange()});
document.addEventListener("input",e=>{if(e.target.matches&&e.target.matches("[data-ctplq]")){S.tpIdx=0;drawTplPick()}});
document.addEventListener("keydown",e=>{const t=e.target;if(!(t.matches&&t.closest&&t.closest(".tpick")))return;
 if(e.key==="Escape"){e.preventDefault();e.stopPropagation();closeTplPick();const b=$q("[data-ctplbtn]");if(b)b.focus();return}
 if(!t.matches("[data-ctplq]"))return;const L=tplPickList();
 if(e.key==="ArrowDown"||e.key==="ArrowUp"){e.preventDefault();S.tpIdx=Math.max(0,Math.min(L.length-1,(S.tpIdx||0)+(e.key==="ArrowDown"?1:-1)));drawTplPick();return}
 if(e.key==="Enter"){e.preventDefault();if(L[S.tpIdx||0])applyTpl(L[S.tpIdx||0])}},true);
function readList(id){return($q(id)?.value||"").split(/[,;]+/).map(s=>s.trim()).filter(Boolean)}
async function sendCompose(mode,schedule){if(!CP)return;
 const body={account:+$q("#cFrom").value,to:readList("#cTo"),cc:readList("#cCc"),bcc:readList("#cBcc"),subject:$q("#cSubj").value,html:$q("#cEd").innerHTML,lead_id:CP.lead,reply_to:CP.reply,draft_id:CP.id,track:$q("#cTrack").checked,files:CP.files};
 if(mode==="draft")body.draft=true;if(schedule)body.schedule_at=schedule;
 if(mode!=="draft"&&!body.to.length&&!body.cc.length&&!body.bcc.length){toast("Add who it's going to");$q("#cTo").focus();return}
 if(mode!=="draft"&&!body.subject.trim()&&!confirm("Send without a subject?"))return;
 $q("#cStat").textContent=mode==="draft"?"Saving…":schedule?"Scheduling…":"Sending…";$$("#em-comp .cfoot button").forEach(b=>b.disabled=true);
 try{const r=await api("POST","/api/mail/send",body);
  if(mode==="draft"){CP.id=r.id;$q("#cStat").textContent="Draft saved "+new Date().toLocaleTimeString([],{hour:"numeric",minute:"2-digit"});$$("#em-comp .cfoot button").forEach(b=>b.disabled=false);return}
  closeCompose();toast(r.status==="scheduled"?"Scheduled for "+full(r.scheduled_at):r.status==="queued"?"Couldn't send yet. It's in the Outbox and will retry. "+(r.detail||""):"Sent");
  if(S.tab==="inbox"&&C.view==="email"){loadMeta().then(drawSide);refreshList(true);if(S.key)openThread(S.key)}
 }catch(e){$q("#cStat").textContent="";$$("#em-comp .cfoot button").forEach(b=>b.disabled=false);toast(e.message||"Couldn't send")}}
function quoteOf(m){return `<br><br><blockquote style="margin:0 0 0 8px;padding-left:10px;border-left:3px solid #ccd;color:#555">On ${esc(full(m.date))}, ${esc(who(m.from))} wrote:<br>${m.html||esc(m.text).replace(/\n/g,"<br>")}</blockquote>`}
function reply(kind,T=S.thread){if(!T||!T.length)return;const m=[...T].reverse().find(x=>x.folder!=="draft")||T[T.length-1];
 const mineAddrs=new Set(S.meta.accounts.map(a=>a.email.toLowerCase()));
 const subj=m.subject||"",re=kind==="f"?(/^fwd?:/i.test(subj)?subj:"Fwd: "+subj):(/^re:/i.test(subj)?subj:"Re: "+subj);
 let to=[],cc=[];if(kind!=="f"){const from=addrOf(m.from);to=mineAddrs.has(from)?(m.to||[]):[m.from];
  if(kind==="a")cc=[...(m.to||[]),...(m.cc||[])].filter(x=>!mineAddrs.has(addrOf(x))&&!to.map(addrOf).includes(addrOf(x)))}
 compose({to,cc,subject:re,replyTo:kind==="f"?null:m.id,leadId:m.lead_id,account:mineAddrs.size?S.meta.accounts.find(a=>(m.to||[]).concat(m.from).map(addrOf).includes(a.email))?.id||m.account:m.account,quote:quoteOf(m)})}

/* ---------- layout: reading pane right / bottom / off, drag bars ---------- */
function applyLayout(){const I=$q("#em-inbox");if(!I)return;
 I.classList.remove("pane-right","pane-bottom","pane-off");I.classList.add("pane-"+LAY.pane);I.classList.toggle("noside",!!LAY.hideSide);
 I.style.setProperty("--sw",LAY.side+"px");I.style.setProperty("--lw",LAY.list+"px");I.style.setProperty("--lh",LAY.listH+"px");
 if(LAY.height)I.style.setProperty("--ih",LAY.height+"px");else I.style.removeProperty("--ih")}
function layoutMenu(anchor){
 const opt=(name,v,cur,label)=>`<label><input type="radio" name="${name}" value="${v}" ${cur===v?"checked":""}> ${label}</label>`;
 const m=menu(anchor,[{html:`<div class="em-laymenu"><h5>Reading pane</h5>${opt("pane","right",LAY.pane,"▥ On the right")}${opt("pane","bottom",LAY.pane,"▤ At the bottom")}${opt("pane","off",LAY.pane,"☐ Off: open mail in pop-out windows")}
 <h5>Folders</h5><label><input type="checkbox" name="side" ${LAY.hideSide?"":"checked"}> Show the folder list</label>
 <h5>Sizes</h5><button data-lreset style="margin:2px 0">Reset sizes</button><p class="mute" style="font-size:12px;margin:4px 10px">Drag the bars between the panes, or the handle under the mail, to resize. Double-click a bar to reset it.</p></div>`}]);
 m.addEventListener("change",e=>{const t=e.target;if(t.name==="pane")LAY.pane=t.value;if(t.name==="side")LAY.hideSide=!t.checked;saveLay();applyLayout();if(LAY.pane!=="off"&&S.key&&!S.thread.length)openThread(S.key)});
 m.addEventListener("click",e=>{if(e.target.closest("[data-lreset]")){Object.assign(LAY,{side:LAY_DEF.side,list:LAY_DEF.list,listH:LAY_DEF.listH,height:0});saveLay();applyLayout();closeMenu()}})}
document.addEventListener("pointerdown",e=>{const sp=e.target.closest(".em-split,.em-hgrip");if(!sp||!$q("#em-inbox"))return;
 const kind=sp.dataset.split,I=$q("#em-inbox"),r=I.getBoundingClientRect(),start={x:e.clientX,y:e.clientY,side:LAY.side,list:LAY.list,listH:LAY.listH,h:r.height};
 e.preventDefault();sp.setPointerCapture(e.pointerId);sp.classList.add("drag");document.body.classList.add("em-dragging");
 const mv=ev=>{const dx=ev.clientX-start.x,dy=ev.clientY-start.y,w=r.width-(LAY.hideSide?0:LAY.side);
  if(kind==="side")LAY.side=Math.round(Math.min(Math.max(140,start.side+dx),Math.min(420,r.width-500)));
  else if(kind==="height")LAY.height=Math.round(Math.min(Math.max(360,start.h+dy),4000));
  else if(LAY.pane==="bottom")LAY.listH=Math.round(Math.min(Math.max(120,start.listH+dy),r.height-140));
  else LAY.list=Math.round(Math.min(Math.max(240,start.list+dx),w-300));
  applyLayout()};
 const up=()=>{sp.removeEventListener("pointermove",mv);sp.removeEventListener("pointerup",up);sp.removeEventListener("pointercancel",up);sp.classList.remove("drag");document.body.classList.remove("em-dragging");saveLay()};
 sp.addEventListener("pointermove",mv);sp.addEventListener("pointerup",up);sp.addEventListener("pointercancel",up)});
document.addEventListener("dblclick",e=>{const sp=e.target.closest(".em-split,.em-hgrip");if(sp){const k=sp.dataset.split;if(k==="side")LAY.side=LAY_DEF.side;else if(k==="height")LAY.height=0;else if(LAY.pane==="bottom")LAY.listH=LAY_DEF.listH;else LAY.list=LAY_DEF.list;saveLay();applyLayout();return}
 const row=e.target.closest("[data-ekey]");if(row&&!e.target.closest("button")){const T=S.threads.find(z=>z.key===row.dataset.ekey);if(T&&T.folder==="draft"&&T.count===1)return;popOut(row.dataset.ekey)}});
document.addEventListener("keydown",e=>{if(C.view!=="email"||S.tab!=="inbox"||!S.key)return;const t=e.target;if(t.matches("input,textarea,select,[contenteditable]")||e.metaKey||e.ctrlKey||e.altKey)return;if(e.key==="o"){e.preventDefault();popOut(S.key)}});

/* ---------- pop-out windows: one per conversation, move, resize, minimize, maximize ---------- */
async function popOut(key){
 const have=S.pops[key];if(have){have.el.classList.remove("min");have.el.style.zIndex=++S.popZ;return}
 const n=Object.keys(S.pops).length,P={key,thread:[]};S.pops[key]=P;
 const t=S.threads.find(z=>z.key===key);
 document.body.insertAdjacentHTML("beforeend",`<section class="em-pop" data-pop="${esc(key)}" role="dialog" aria-label="Email" style="left:${Math.max(8,Math.min(innerWidth-780,140+n*32))}px;top:${Math.max(8,70+n*32)}px;z-index:${++S.popZ}"><div class="chead"><b>${esc(t&&t.subject||"Email")}</b><button class="ghost" data-pwin title="Open in a separate browser window (e.g. on a second screen)">⧉</button><button class="ghost" data-pmin title="Minimize">_</button><button class="ghost" data-pmax title="Full screen">⤢</button><button class="ghost" data-pclose title="Close">✕</button></div><div class="em-rhead"></div><div class="em-rbody"><div class="em-empty">Loading…</div></div>${["n","s","e","w","nw","ne","sw","se"].map(d=>`<span class="rz" data-rz="${d}"></span>`).join("")}</section>`);
 P.el=$q(`.em-pop[data-pop="${CSS.escape(key)}"]`);winify(P.el,$q(".chead",P.el));P.el.addEventListener("click",e=>popClick(e,P));
 await popLoad(P);
 if(t&&t.unread){t.unread=false;drawList();loadMeta().then(drawSide)}
}
async function popLoad(P){try{P.thread=await api("GET","/api/mail/thread?key="+encodeURIComponent(P.key))}catch(e){P.thread=[]}popDraw(P)}
function popDraw(P){const T=P.thread,W=P.el;if(!W)return;
 if(!T.length){$q(".em-rbody",W).innerHTML=`<div class="em-empty">This conversation isn't available.</div>`;return}
 const last=T[T.length-1],st=T.some(m=>m.starred),lead=T.map(m=>m.lead_id).find(Boolean);
 $q(".chead b",W).textContent=last.subject||"(no subject)";
 $q(".em-rhead",W).innerHTML=`<button data-pact="r">↩ Reply</button><button data-pact="a">↩↩ Reply all</button><button data-pact="f">→ Forward</button><button class="ghost" data-pact="archive" title="Archive">🗄</button><button class="ghost" data-pact="trash" title="Trash">🗑</button><button class="ghost" data-pact="star">${st?"★":"☆"}</button><button class="ghost" data-pact="unread">Unread</button><button class="ghost" data-pact="print">🖨 Print</button><span style="flex:1"></span>${lead?`<a class="chipx lead" style="padding:6px 10px;text-decoration:none;font-size:13px" href="${C.leadHref(lead)}">● ${esc(leadName(lead)||"Lead")}</a>`:""}<button class="ghost" data-pact="link">${lead?"Change lead":"🔗 Link"}</button>`;
 $q(".em-rbody",W).innerHTML=`<h2>${esc(last.subject||"(no subject)")}</h2>${T.map((m,i)=>msgHTML(m,i===T.length-1||!m.read).replace("data-etoggle=","data-ptoggle=")).join("")}`;
 T.forEach((m,i)=>{if(i===T.length-1||!m.read)fillFrame(m,W)})}
function popClose(P){if(P.el)P.el.remove();delete S.pops[P.key];if(P.win&&!P.win.closed)P.win.close()}
async function popAct(P,patch,msg,close){try{await api("PATCH","/api/mail/thread?key="+encodeURIComponent(P.key),{key:P.key,...patch});toast(msg)}catch(e){toast(e.message||"Couldn't do that");return}
 if(close)popClose(P);else popLoad(P);
 if(S.key===P.key){if(close){S.key=null;drawReader()}else openThread(P.key)}
 refreshList(true);loadMeta().then(drawSide)}
function popClick(e,P){const t=e.target,g=s=>t.closest(s);let x;
 if(g("[data-pclose]")){popClose(P);return}
 if(g("[data-pmin]")){P.el.classList.toggle("min");return}
 if(g("[data-pmax]")){P.el.classList.toggle("max");return}
 if(g("[data-pwin]")){popWindow(P);return}
 if(x=g("[data-ptoggle]")){const id=+x.dataset.ptoggle,m=P.thread.find(z=>z.id===id),art=x.closest(".em-msg");if(!m)return;if($q("iframe",art)){$q("iframe",art).remove();art.insertAdjacentHTML("beforeend",`<div class="snip">${esc(m.snippet)}</div>`)}else{art.outerHTML=msgHTML(m,true).replace("data-etoggle=","data-ptoggle=");fillFrame(m,P.el)}return}
 if(!(x=g("[data-pact]")))return;const a=x.dataset.pact;
 if("raf".includes(a)&&a.length===1){reply(a,P.thread);return}
 if(a==="archive"||a==="trash"){popAct(P,{folder:a},a==="archive"?"Archived":"Moved to Trash",true);return}
 if(a==="star"){const st=P.thread.some(m=>m.starred);popAct(P,{starred:!st},st?"Unstarred":"Starred");return}
 if(a==="unread"){popAct(P,{read:false},"Marked unread",true);return}
 if(a==="link"){pickLead(x,id=>popAct(P,{lead_id:id},id?"Linked to "+leadName(id):"Unlinked"));return}
 if(a==="print"){const w=popWindow(P,true);return}
}
function popWindow(P,print){
 const T=P.thread;if(!T.length)return;const last=T[T.length-1];
 const w=window.open("","_blank","width=900,height=800");if(!w){toast("Your browser blocked the new window. Allow pop-ups for this site.");return}
 P.win=w;
 const doc=`<!doctype html><html><head><meta charset="utf-8"><title>${esc(last.subject||"Email")}</title><style>body{font:15px/1.5 Arial,sans-serif;margin:0;background:#eef1f7;color:#1f2433}header{padding:14px 20px;background:#fff;border-bottom:1px solid #dde}h1{font-size:20px;margin:0}article{background:#fff;margin:14px 20px;border:1px solid #dde;border-radius:10px;overflow:hidden}.h{padding:10px 14px;border-bottom:1px solid #eef;font-size:14px}.h small{color:#667}iframe{width:100%;border:0;display:block;min-height:80px}@media print{body{background:#fff}article{margin:10px 0;border:0}}</style></head><body><header><h1>${esc(last.subject||"(no subject)")}</h1></header>
 ${T.map(m=>`<article><div class="h"><b>${esc(who(m.from))}</b> <small>&lt;${esc(addrOf(m.from))}&gt; to ${esc((m.to||[]).map(who).join(", "))} · ${esc(full(m.date))}</small></div><iframe sandbox="allow-same-origin allow-popups" data-m="${m.id}"></iframe></article>`).join("")}</body></html>`;
 w.document.open();w.document.write(doc);w.document.close();
 let left=T.length;
 T.forEach(m=>{const f=w.document.querySelector(`[data-m="${m.id}"]`);const body=m.html||`<pre style="white-space:pre-wrap;font:15px/1.5 Arial,sans-serif;margin:0">${esc(m.text)}</pre>`;
  f.onload=()=>{try{f.style.height=(f.contentDocument.documentElement.scrollHeight+10)+"px"}catch(e){f.style.height="600px"}if(--left===0&&print)setTimeout(()=>w.print(),200)};
  f.srcdoc=`<!doctype html><html><head><base target="_blank"><meta charset="utf-8"><style>body{margin:12px 14px;font:15px/1.5 Arial,sans-serif;color:#1f2433;word-wrap:break-word}img{max-width:100%;height:auto}</style></head><body>${body}</body></html>`});
 return w}

/* ---------- small helpers: window drag/resize, menus, lead picker ---------- */
function winify(W,handle){let st=null;
 const place=()=>{const r=W.getBoundingClientRect();W.style.left=r.left+"px";W.style.top=r.top+"px";W.style.right="auto";W.style.bottom="auto";W.style.width=r.width+"px";W.style.height=r.height+"px"};
 handle.addEventListener("pointerdown",e=>{if(e.target.closest("button")||W.classList.contains("max"))return;place();st={k:"m",x:e.clientX,y:e.clientY,l:W.offsetLeft,t:W.offsetTop};handle.setPointerCapture(e.pointerId)});
 handle.addEventListener("pointermove",e=>{if(!st)return;W.style.left=Math.min(innerWidth-80,Math.max(-W.offsetWidth+120,st.l+e.clientX-st.x))+"px";W.style.top=Math.min(innerHeight-40,Math.max(0,st.t+e.clientY-st.y))+"px"});
 handle.addEventListener("pointerup",()=>st=null);
 $$(".rz",W).forEach(h=>{h.addEventListener("pointerdown",e=>{if(W.classList.contains("max"))return;place();const r=W.getBoundingClientRect();st={k:h.dataset.rz,x:e.clientX,y:e.clientY,r};h.setPointerCapture(e.pointerId);e.preventDefault()});
  h.addEventListener("pointermove",e=>{if(!st||st.k==="m")return;const d=st.k,r=st.r,dx=e.clientX-st.x,dy=e.clientY-st.y;
   if(d.includes("e"))W.style.width=Math.max(380,r.width+dx)+"px";if(d.includes("s"))W.style.height=Math.max(300,r.height+dy)+"px";
   if(d.includes("w")){const w=Math.max(380,r.width-dx);W.style.width=w+"px";W.style.left=(r.right-w)+"px"}
   if(d.includes("n")){const hh=Math.max(300,r.height-dy);W.style.height=hh+"px";W.style.top=(r.bottom-hh)+"px"}});
  h.addEventListener("pointerup",()=>st=null)});
 W.classList.add("em-win");W.addEventListener("pointerdown",()=>{if(W.classList.contains("em-pop")||W.id==="em-comp")W.style.zIndex=++S.popZ},true)}
function menu(anchor,items){closeMenu();const r=anchor.getBoundingClientRect();
 document.body.insertAdjacentHTML("beforeend",`<div class="menu" id="em-menu" role="menu" style="left:${Math.min(r.left,innerWidth-230)+scrollX}px;top:${r.bottom+4+scrollY}px">${items.map((it,i)=>it.html?it.html:`<button role="menuitem" data-mi="${i}">${esc(it.label)}</button>`).join("")}</div>`);
 const m=$q("#em-menu");m.addEventListener("click",e=>{const b=e.target.closest("[data-mi]");if(b){const it=items[+b.dataset.mi];closeMenu();it.run()}});
 setTimeout(()=>{const f=$q("button,input",m);if(f)f.focus()},10);return m}
function closeMenu(){const m=$q("#em-menu");if(m)m.remove()}
function laterTimes(){const n=new Date(),at=(d,h)=>{const x=new Date(n);x.setDate(x.getDate()+d);x.setHours(h,0,0,0);return x};
 const mon=new Date(n);mon.setDate(n.getDate()+((8-n.getDay())%7||7));mon.setHours(8,0,0,0);
 const out=[];if(n.getHours()<16)out.push(["Later today (6 PM)",at(0,18)]);out.push(["Tomorrow morning (8 AM)",at(1,8)],["Tomorrow afternoon (1 PM)",at(1,13)],["Monday morning (8 AM)",mon]);return out}
function pickTime(anchor,title,run){const items=laterTimes().map(([l,d])=>({label:l,run:()=>run(d)}));
 items.push({html:`<div style="padding:6px;display:grid;gap:6px;border-top:1px solid var(--line);margin-top:4px"><label>${esc(title)}<input type="datetime-local" id="emDT" value="${isoLocal(new Date(Date.now()+36e5))}"></label><button class="pri sm" id="emDTgo">Set</button></div>`});
 const m=menu(anchor,items);$q("#emDTgo",m).addEventListener("click",()=>{const v=$q("#emDT",m).value;if(!v)return;closeMenu();run(new Date(v))})}
function pickLead(anchor,run){const items=[{html:`<div style="padding:6px;display:grid;gap:6px;width:300px"><input type="search" id="emLq" placeholder="Search leads…" aria-label="Search leads"><div id="emLr" style="max-height:260px;overflow:auto"></div><button class="ghost sm" id="emLnone">Unlink</button></div>`}];
 let seq=0,dt=0;const m=menu(anchor,items),show=L=>{$q("#emLr",m).innerHTML=L.map(l=>`<button role="menuitem" data-lid="${esc(l.id)}">${esc(l.name)}</button>`).join("")||`<p class="mute" style="padding:6px">No leads match.</p>`},
  draw=q=>{const n=++seq;clearTimeout(dt);dt=setTimeout(()=>C.findLeads(q.trim(),30).then(L=>{if(n===seq)show(L)}).catch(()=>{}),C.serverLeads?200:0)};
 draw("");$q("#emLq",m).addEventListener("input",e=>draw(e.target.value));$q("#emLr",m).addEventListener("click",e=>{const b=e.target.closest("[data-lid]");if(b){closeMenu();run(b.dataset.lid)}});$q("#emLnone",m).addEventListener("click",()=>{closeMenu();run("")})}

/* ---------- thread actions ---------- */
async function threadAct(patch,msg){if(!S.key)return;const key=S.key;
 try{await api("PATCH","/api/mail/thread?key="+encodeURIComponent(key),{key,...patch});toast(msg)}catch(e){toast(e.message||"Couldn't do that");return}
 if(patch.folder||patch.snoozed_until||patch.read===false){const i=S.threads.findIndex(t=>t.key===key);const nx=S.threads[i+1]||S.threads[i-1];S.key=null;await refreshList(true);if(nx&&S.threads.find(t=>t.key===nx.key))openThread(nx.key);else drawReader()}
 else{await refreshList(true);openThread(key)}
 loadMeta().then(drawSide)}

/* ---------- templates ---------- */
const DEF_STYLE={bg:"#eef1f7",card:"#ffffff",width:600,font:"Arial, Helvetica, sans-serif",color:"#1f2433",link:"#3b4fd8",pad:28};
const BLOCKS={heading:{n:"Heading",i:"H",d:{text:"Your headline here",size:28,align:"left",color:""}},
 text:{n:"Text",i:"¶",d:{html:"Hi {{contact.first_name|there}},<br><br>Write your message here. Click to edit.",size:16,align:"left",color:""}},
 button:{n:"Button",i:"▭",d:{label:"Book a call",url:"https://",bg:"#3b4fd8",fg:"#ffffff",align:"left",radius:8}},
 image:{n:"Image",i:"🖼",d:{src:"https://placehold.co/600x240/3b4fd8/ffffff?text=Your+image",alt:"",url:"",width:100,align:"center"}},
 columns:{n:"Two columns",i:"▥",d:{left:"<b>Left column</b><br>Text here.",right:"<b>Right column</b><br>Text here.",size:15}},
 divider:{n:"Divider",i:"—",d:{color:"#e3e5ee",thick:1}},
 spacer:{n:"Spacer",i:"↕",d:{h:24}},
 social:{n:"Social links",i:"@",d:{links:"Website|https://\nLinkedIn|https://linkedin.com/",align:"center"}},
 html:{n:"Custom HTML",i:"</>",d:{code:"<p>Your HTML</p>"}},
 sig:{n:"Signature",i:"✍",d:{}}};
function blockHTML(b,st,edit){const d=b.d,al=d.align||"left",ce=edit?` contenteditable="true" data-bedit="${b.id}"`:"";
 switch(b.t){
 case"heading":return `<h1 style="margin:0;font:700 ${+d.size||28}px/1.2 ${st.font};color:${d.color||st.color};text-align:${al}"${ce} data-bf="text">${d.text}</h1>`;
 case"text":return `<div style="font:${+d.size||16}px/1.6 ${st.font};color:${d.color||st.color};text-align:${al}"${ce} data-bf="html">${d.html}</div>`;
 case"button":return `<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%"><tr><td align="${al}"><a href="${esc(d.url)}" style="display:inline-block;background:${d.bg};color:${d.fg};font:700 16px/1 ${st.font};text-decoration:none;padding:14px 26px;border-radius:${+d.radius||0}px">${esc(d.label)}</a></td></tr></table>`;
 case"image":{const img=`<img${d.embed?" data-embed":""} src="${esc(d.src)}" alt="${esc(d.alt)}" width="${Math.round((st.width-2*st.pad)*(+d.width||100)/100)}" style="display:inline-block;max-width:100%;width:${+d.width||100}%;height:auto;border:0">`;return `<div style="text-align:${al}">${d.url?`<a href="${esc(d.url)}">${img}</a>`:img}</div>`}
 case"columns":return `<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr><td valign="top" width="50%" style="padding-right:10px;font:${+d.size||15}px/1.6 ${st.font};color:${st.color}"${edit?` contenteditable="true" data-bedit="${b.id}" data-bf="left"`:""}>${d.left}</td><td valign="top" width="50%" style="padding-left:10px;font:${+d.size||15}px/1.6 ${st.font};color:${st.color}"${edit?` contenteditable="true" data-bedit="${b.id}" data-bf="right"`:""}>${d.right}</td></tr></table>`;
 case"divider":return `<div style="border-top:${+d.thick||1}px solid ${d.color};font-size:0;line-height:0">&nbsp;</div>`;
 case"spacer":return `<div style="height:${+d.h||24}px;font-size:0;line-height:0">&nbsp;</div>`;
 case"social":return `<div style="text-align:${al};font:14px ${st.font}">${String(d.links||"").split("\n").map(l=>l.split("|")).filter(x=>x[0]).map(([n,u])=>`<a href="${esc((u||"").trim())}" style="color:${st.link};text-decoration:none;margin:0 8px;font-weight:700">${esc(n.trim())}</a>`).join("")}</div>`;
 case"html":return d.code||"";
 case"sig":return `<div style="font:15px/1.6 ${st.font};color:${st.color}">{{user.signature}}</div>`;}return""}
function designHTML(ds){const st={...DEF_STYLE,...(ds.style||{})};
 return `<div style="margin:0;padding:24px 0;background:${st.bg}"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:${st.bg}"><tr><td align="center"><table role="presentation" width="${st.width}" cellpadding="0" cellspacing="0" border="0" style="width:100%;max-width:${st.width}px;background:${st.card};border-radius:10px"><tr><td style="padding:${st.pad}px;font-family:${st.font};color:${st.color}">`+
 (ds.blocks||[]).map(b=>`<div style="padding:${b.t==="spacer"||b.t==="divider"?"0":"8px"} 0">${blockHTML(b,st,false)}</div>`).join("")+
 `<!--crm-footer--></td></tr></table></td></tr></table></div><style>a{color:${st.link}}@media(max-width:620px){table[width="${st.width}"]{width:100%!important}}</style>`}
const tplViewKey=()=>"crmninja.tplView."+(C.me||"");
const tplView=()=>{try{return localStorage.getItem(tplViewKey())==="cards"?"cards":"list"}catch(e){return"list"}};
// Sort for both views: name, date created or date last edited, either way. Remembered per person.
const TPL_SORTS=[["name:1","Name A–Z"],["name:-1","Name Z–A"],["created_at:-1","Newest created"],["created_at:1","Oldest created"],["updated_at:-1","Recently edited"],["updated_at:1","Least recently edited"],["subject:1","Subject A–Z"],["owner:1","Owner A–Z"]];
const tplSortKey=()=>"crmninja.tplSort."+(C.me||"");
function tplSortGet(){if(!S.tplSort){let k="name",dir=1;try{const v=(localStorage.getItem(tplSortKey())||"").split(":");if(v[0]&&v[1]){k=v[0];dir=+v[1]||1}}catch(e){}S.tplSort={k,dir}}return S.tplSort}
function tplSortSet(k,dir){S.tplSort={k,dir};try{localStorage.setItem(tplSortKey(),k+":"+dir)}catch(e){}}
function tplSortOpts(){const so=tplSortGet(),cur=so.k+":"+so.dir,nm={name:"Name",subject:"Subject",owner:"Owner"};
 return TPL_SORTS.map(([val,n])=>`<option value="${val}" ${cur===val?"selected":""}>${n}</option>`).join("")+(TPL_SORTS.some(([val])=>val===cur)?"":`<option value="${cur}" selected>${esc((nm[so.k]||so.k)+(so.dir>0?" A–Z":" Z–A"))}</option>`)}
function syncTplSortSel(){const el=$q("#tplSort");if(el)el.innerHTML=tplSortOpts()}
const tplTime=v=>new Date(v||0).getTime()||0;
function tplSorted(L,k,dir){const val=t=>k==="updated_at"||k==="created_at"?tplTime(t[k]):(t[k]||"").toString().toLowerCase();
 return L.slice().sort((a,b)=>{const x=val(a),y=val(b);return((x<y?-1:x>y?1:0)*dir)||(tplTime(b.created_at)-tplTime(a.created_at))||(b.id-a.id)})}
async function drawTemplates(B){
 if(S.tpl)return drawBuilder(B);
 const so=tplSortGet();S.tplOpen=S.tplOpen||new Set();const v=tplView();
 B.innerHTML=`<div class="em-tabs" style="margin:0 0 10px"><h2 style="font-size:22px">Email templates</h2><input id="tplQ" type="search" value="${esc(S.tplQ||"")}" placeholder="Search subjects…" aria-label="Search template subjects and names" title="Searches subjects and template names" style="width:260px;min-height:38px"><label style="display:flex;gap:6px;align-items:center;font-size:14px" class="mute">Sort<select id="tplSort" aria-label="Sort templates" style="width:auto;min-height:38px">${tplSortOpts()}</select></label><div class="seg" role="group" aria-label="Show templates as">${[["list","☰ Links"],["cards","▦ Thumbnails"]].map(([k,n])=>`<button data-tview="${k}" aria-pressed="${v===k}">${n}</button>`).join("")}</div><span class="sp"></span><button class="pri" data-tnew>+ New template</button><button class="ghost" data-tnewcode>+ New from HTML code</button></div><div id="tplList" class="mute">Loading…</div>`;
 try{S.tpls=await api("GET","/api/mail/templates")}catch(e){S.tpls=[]}
 drawTplList()}
function drawTplList(){const el=$q("#tplList");if(!el||!S.tpls)return;el.classList.remove("mute");
 if(!S.tpls.length){el.innerHTML=`<div class="box" style="padding:24px;text-align:center"><p>No templates yet. Make one with the drag-and-drop builder, or paste your own HTML.</p><button class="pri" data-tstarter>Start with 3 ready-made templates</button></div>`;return}
 const q=(S.tplQ||"").toLowerCase(),L=S.tpls.filter(t=>!q||[t.name,t.subject,t.category].some(x=>(x||"").toLowerCase().includes(q)));
 if(!L.length){el.innerHTML=`<p class="mute">No templates match "${esc(S.tplQ)}".</p>`;return}
 const btns=t=>`<button ${t.can_edit?"":"disabled"} data-tedit="${t.id}">Edit</button><button class="ghost" data-tdup="${t.id}">Duplicate</button><button class="ghost" data-tuse="${t.id}">✉ Use</button>${t.can_edit?`<button class="ghost" data-emtdel="${t.id}">Delete</button>`:""}`;
 const {k,dir}=tplSortGet(),SL=tplSorted(L,k,dir),dateLine=t=>k==="created_at"?"Created "+fmt(t.created_at):"Edited "+fmt(t.updated_at);
 if(tplView()==="cards"){const card=t=>`<div class="tpl-card"><div class="th" data-tedit="${t.id}" title="Edit"><iframe tabindex="-1" sandbox data-tthumb="${t.id}"></iframe></div><div class="inf"><b>${esc(t.name)}</b><small>${esc(t.subject||"No subject")}</small><small>${t.shared?"Team":"Only me"} · ${esc(t.owner)} · ${esc(dateLine(t))}</small>${k!=="name"&&t.category?`<small class="mute">${esc(t.category)}</small>`:""}</div><div class="btns">${btns(t)}</div></div>`;
  // Sorted by name: grouped under each category, as before. Any other sort: one grid in that order.
  if(k==="name"){const cats=[...new Set(SL.map(t=>t.category||"General"))].sort((a,b)=>a.localeCompare(b)*dir);
   el.innerHTML=cats.map(c=>`<h3 style="margin:14px 0 8px;font-size:16px" class="mute">${esc(c)}</h3><div class="tpl-grid">${SL.filter(t=>(t.category||"General")===c).map(card).join("")}</div>`).join("")}
  else el.innerHTML=`<div class="tpl-grid" style="margin-top:14px">${SL.map(card).join("")}</div>`;
  L.forEach(t=>{const f=$q(`[data-tthumb="${t.id}"]`);if(f)f.srcdoc=`<!doctype html><html><body style="margin:0">${t.html||"<p style='font:14px Arial;padding:20px;color:#888'>Empty</p>"}</body></html>`});return}
  const th=(key,n)=>`<th><button class="ghost sm tsort" data-tsort="${key}" aria-label="Sort by ${n}">${n}${k===key?(dir>0?" ▲":" ▼"):""}</button></th>`;
 el.innerHTML=`<div class="scroll"><table class="ctab tpl-list"><thead><tr><th style="width:34px"></th>${th("name","Name")}${th("subject","Subject")}<th>Sharing</th>${th("owner","Owner")}${th("created_at","Created")}${th("updated_at","Last edited")}<th></th></tr></thead><tbody>${SL.map(t=>{const open=S.tplOpen.has(t.id);return `<tr class="${open?"open":""}"><td><button class="ghost sm" data-tlpv="${t.id}" aria-expanded="${open}" aria-label="${open?"Hide":"Show"} preview of ${esc(t.name)}" title="Preview">${open?"▾":"▸"}</button></td><td><a href="#email/templates" data-tlpv="${t.id}" style="color:var(--ink);font-weight:700">${esc(t.name)}</a>${t.category?`<br><small class="mute">${esc(t.category)}</small>`:""}${(t.files||[]).length?` <small class="mute">📎${t.files.length}</small>`:""}</td><td>${esc(t.subject||"")||'<span class="mute">No subject</span>'}</td><td>${t.shared?"Team":"Only me"}</td><td>${esc(t.owner)}</td><td style="white-space:nowrap">${esc(fmt(t.created_at))}</td><td style="white-space:nowrap">${esc(fmt(t.updated_at))}</td><td class="tbtns">${btns(t)}</td></tr>${open?`<tr class="tpvrow"><td></td><td colspan="7"><div class="cpv" data-tpvbox="${t.id}"><div class="cpvh mute">Loading preview…</div></div></td></tr>`:""}`}).join("")}</tbody></table></div>`;
 $$("[data-tpvbox]",el).forEach(b=>{const t=S.tpls.find(z=>z.id===+b.dataset.tpvbox);if(t)pvInto(b,{html:t.html||"",subject:t.subject||"",lead_id:"",bulk:true},"merge fields filled for a sample lead",t.files)})}
function newDesign(kind){const id=()=>Math.random().toString(36).slice(2,9),B=(t,d)=>({id:id(),t,d:{...BLOCKS[t].d,...d}});
 if(kind==="intro")return{style:{...DEF_STYLE},blocks:[B("text",{html:"Hi {{contact.first_name|there}},<br><br>I help businesses like {{lead.name}} stop paying card processing fees. Most owners we talk to save 3–4% on every sale.<br><br>Worth a quick 10-minute call this week?"}),B("button",{label:"Pick a time",url:"https://"}),B("sig")]};
 if(kind==="news")return{style:{...DEF_STYLE},blocks:[B("image"),B("heading",{text:"This month at {{company.name}}",align:"center"}),B("text",{html:"Hi {{contact.first_name|there}}, here's what's new.",align:"center"}),B("divider"),B("columns"),B("spacer"),B("button",{label:"Read more",align:"center"}),B("social")]};
 if(kind==="follow")return{style:{...DEF_STYLE,bg:"#ffffff",pad:8},blocks:[B("text",{html:"Hi {{contact.first_name|there}},<br><br>Just bumping this up in case it got buried. Happy to answer any questions.<br><br>"}),B("sig")]};
 return{style:{...DEF_STYLE},blocks:[B("heading"),B("text"),B("button"),B("sig")]}}
async function starterTemplates(){for(const [n,c,s,k] of [["Intro: save on fees","Prospecting","Quick question, {{contact.first_name|there}}","intro"],["Follow-up bump","Prospecting","Re: quick question","follow"],["Monthly newsletter","Marketing","News from {{company.name}}","news"]]){const d=newDesign(k);await api("POST","/api/mail/templates",{name:n,category:c,subject:s,design:d,html:designHTML(d)})}S.tpls=null;drawTemplates($q("#em-body"))}
function editTemplate(t){S.tpl={...t,design:t.design&&t.design.blocks?JSON.parse(JSON.stringify(t.design)):(t.id?{code:true}:newDesign()),mode:"design",sel:null,pv:"desktop",dirty:false};drawBuilder($q("#em-body"))}
function drawBuilder(B){const T=S.tpl,code=!!T.design.code;
 B.innerHTML=`<div class="em-tabs" style="margin:0 0 10px"><button class="ghost sm" data-tback>← Templates</button><input id="tName" value="${esc(T.name||"")}" placeholder="Template name" aria-label="Template name" style="width:220px;min-height:38px"><input id="tCat" value="${esc(T.category||"")}" placeholder="Category" list="tCats" aria-label="Category" style="width:150px;min-height:38px"><datalist id="tCats">${[...new Set((S.tpls||[]).map(t=>t.category).filter(Boolean))].map(c=>`<option value="${esc(c)}">`).join("")}</datalist>
 <div class="seg" role="group" aria-label="Editor mode">${[["design","Design"],["code","HTML code"],["preview","Preview"]].map(([k,n])=>`<button data-tmode="${k}" aria-pressed="${T.mode===k}" ${k==="design"&&code?'title="Built in code. Design lets you click into the email and edit it."':""}>${n}</button>`).join("")}</div>
 <span class="sp"></span><label style="display:flex;gap:6px;align-items:center;font-size:14px" title="Only me: only you see and use it. Team: every user sees and uses it.">Who can see it<select id="tShared" aria-label="Who can see and use this template" style="width:auto;min-height:36px"><option value="me" ${T.shared===false?"selected":""}>Only me</option><option value="team" ${T.shared!==false?"selected":""}>Team (all users)</option></select></label><button class="ghost sm" data-ttest>Send me a test</button><button class="pri" data-emtsave>Save</button></div>
 <div class="fld" style="display:grid;grid-template-columns:70px 1fr auto;gap:8px;align-items:center;margin-bottom:10px"><span class="mute">Subject</span><input id="tSubj" value="${esc(T.subject||"")}" placeholder="Subject line (merge fields work here too)"><select data-tsubjmerge style="width:auto" aria-label="Insert merge field in subject"><option value="">{{ }}</option>${MERGE.slice(0,7).map(([k,n])=>`<option value="${k}">${esc(n)}</option>`).join("")}</select></div>
 <div class="fld" style="display:grid;grid-template-columns:70px 1fr auto;gap:8px;align-items:center;margin-bottom:10px"><span class="mute">Files</span><div id="tFiles" class="em-att" style="margin:0"></div><label class="ghost sm" style="display:inline-flex;align-items:center;gap:4px;cursor:pointer;border:1px solid var(--line);border-radius:9px;padding:0 10px;min-height:36px;font-size:14px">📎 Attach<input type="file" multiple data-tattach style="display:none"></label></div>
 <div id="tWork"></div>`;
 drawTplFiles();drawWork()}
function tplHTML(){const T=S.tpl;return T.design.code?(T.html||""):designHTML(T.design)}
function drawWork(){const T=S.tpl,W=$q("#tWork");if(!W)return;
 if(T.mode==="code"){W.innerHTML=`<p class="mute" style="font-size:14px;margin:0 0 6px">${T.design.code?"Paste or write your HTML. Merge fields like {{contact.first_name}} work.":"This is the HTML made by the designer. If you edit it here, the template becomes code-only (the drag-and-drop layout is replaced)."}</p><textarea class="code" id="tCode" spellcheck="false">${esc(tplHTML())}</textarea>`;return}
 if(T.mode==="preview"){W.innerHTML=`<div class="em-tabs" style="margin:0 0 8px"><div class="seg">${[["desktop","🖥 Desktop"],["mobile","📱 Phone"]].map(([k,n])=>`<button data-tpv="${k}" aria-pressed="${T.pv===k}">${n}</button>`).join("")}</div><label style="display:flex;gap:6px;align-items:center;font-size:14px">Fill merge fields for <select id="tPvLead" style="width:240px;min-height:36px"><option value="">Sample lead (Acme Towing)</option>${C.leads.filter(l=>C.contactsOf(l).some(c=>c.email)).slice(0,500).map(l=>`<option value="${esc(l.id)}" ${T.pvLead===l.id?"selected":""}>${esc(l.name)}</option>`).join("")}</select></label><b id="tPvSubj" style="font-size:15px"></b></div><div class="pv"><iframe id="tPv" sandbox="allow-same-origin" style="width:${T.pv==="mobile"?"380px":"100%"};max-width:100%" title="Preview"></iframe></div>`;
  api("POST","/api/mail/preview",{html:tplHTML(),subject:$q("#tSubj").value,lead_id:T.pvLead||"",bulk:true}).then(r=>{$q("#tPv").srcdoc=`<!doctype html><html><head><meta name="viewport" content="width=device-width"></head><body style="margin:0">${r.html}</body></html>`;$q("#tPvSubj").textContent="Subject: "+r.subject}).catch(()=>{});return}
 if(T.design.code){drawVis(W);return}
 W.innerHTML=`<div class="bld"><div class="pal" aria-label="Blocks"><b style="font-size:14px">Drag a block in, or click to add</b>${Object.entries(BLOCKS).map(([k,b])=>`<button draggable="true" data-tadd="${k}"><span style="width:22px;text-align:center">${b.i}</span>${b.n}</button>`).join("")}</div><div class="canvas" id="tCanvas"></div><div class="props" id="tProps"></div></div>`;
 drawCanvas();drawProps()}
/* Design for a template written in HTML: the real email, editable in place (click and type), like the AI writer's preview.
   Edits go straight back into the template's HTML. The page's scripts never run: the frame is sandboxed without allow-scripts. */
const VIS_FULL=/<html[\s>]|<!doctype/i;
function visDoc(h){return VIS_FULL.test(h)?h:`<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"></head><body style="margin:0">${h}</body></html>`}
function visSync(){const T=S.tpl,f=$q("#tVis"),d=f&&f.contentDocument;if(!T||!T.design.code||!d||!d.body||!f.dataset.edited)return;
 const h=VIS_FULL.test(T.visSrc||"")?"<!DOCTYPE html>\n"+d.documentElement.outerHTML:d.body.innerHTML;if(h!==T.html){T.html=h;T.dirty=true}}
function visFit(){const f=$q("#tVis"),d=f&&f.contentDocument;if(d&&d.documentElement)f.style.height=Math.max(500,d.documentElement.scrollHeight+4)+"px"}
function drawVis(W){const T=S.tpl;T.visSrc=T.html||"";
 W.innerHTML=`<div class="em-tabs" style="margin:0 0 8px;flex-wrap:wrap;gap:6px" id="tVisBar" role="toolbar" aria-label="Formatting">
  <button class="ghost sm" data-vcmd="bold" title="Bold"><b>B</b></button><button class="ghost sm" data-vcmd="italic" title="Italic"><i>I</i></button><button class="ghost sm" data-vcmd="underline" title="Underline"><u>U</u></button>
  <button class="ghost sm" data-vcmd="link" title="Make the selected words a link, or change the link you clicked">🔗 Link</button><button class="ghost sm" data-vcmd="unlink" title="Remove link">Unlink</button>
  <button class="ghost sm" data-vcmd="image" title="Change the image you clicked, or insert one">🖼 Image</button>
  <label class="ghost sm" style="display:inline-flex;align-items:center;gap:4px;font-size:14px" title="Text color">A<input type="color" data-vcolor value="#1a2340" style="width:28px;height:24px;padding:0;border:0"></label>
  <select data-vsize aria-label="Text size" style="width:auto;min-height:34px"><option value="">Size…</option>${[["1","Tiny"],["2","Small"],["3","Normal"],["4","Large"],["5","Larger"],["6","Huge"]].map(([v,n])=>`<option value="${v}">${n}</option>`).join("")}</select>
  <select data-vmerge aria-label="Insert merge field" style="width:auto;min-height:34px"><option value="">{{ }} Merge field…</option>${MERGE.map(([k,n])=>`<option value="${k}">${esc(n)}</option>`).join("")}</select>
  <button class="ghost sm" data-vcmd="undo" title="Undo">↶ Undo</button><button class="ghost sm" data-vcmd="redo" title="Redo">↷ Redo</button>
  <span class="sp"></span><button class="ghost sm" data-tredesign title="Throw away this HTML and build a new layout from blocks">Start a new drag-and-drop layout</button></div>
 <p class="mute" style="font-size:13px;margin:0 0 6px">Click anywhere in the email and type. Click a link or image, then use 🔗 Link or 🖼 Image to change where it goes. For anything else, use HTML code.</p>
 <div class="pv" style="height:auto;min-height:0"><iframe id="tVis" sandbox="allow-same-origin" title="Email, click to edit" style="width:100%;max-width:100%"></iframe></div>`;
 const f=$q("#tVis"),bar=$q("#tVisBar");let last=null;
 f.addEventListener("load",()=>{const d=f.contentDocument;if(!d)return;d.designMode="on";try{d.execCommand("styleWithCSS",false,true)}catch(e){}
  const mark=()=>{f.dataset.edited="1";visSync();visFit()};d.addEventListener("input",mark);d.addEventListener("keyup",visFit);
  d.addEventListener("click",e=>{last=e.target;if(e.target.closest&&e.target.closest("a"))e.preventDefault()});
  d.addEventListener("dblclick",e=>{if(e.target.tagName==="IMG"){last=e.target;visImg(e.target)}});
  visFit();setTimeout(visFit,400)});
 f.srcdoc=visDoc(T.visSrc);
 const ex=(c,a=null)=>{const d=f.contentDocument;if(!d)return;f.contentWindow.focus();d.execCommand(c,false,a);f.dataset.edited="1";visSync();visFit()};
 bar.addEventListener("mousedown",e=>{if(e.target.closest("button"))e.preventDefault()});
 bar.addEventListener("click",e=>{const b=e.target.closest("[data-vcmd]");if(!b)return;const c=b.dataset.vcmd,d=f.contentDocument;if(!d)return;
  if(c==="link"){const a=last&&last.closest&&last.closest("a"),sel=d.getSelection();
   if(a&&(!sel||sel.isCollapsed)){const u=prompt("Link address (https://…). Leave empty to remove the link.",a.getAttribute("href")||"https://");if(u===null)return;if(u.trim())a.setAttribute("href",u.trim());else a.replaceWith(...a.childNodes);f.dataset.edited="1";visSync();return}
   if(!sel||sel.isCollapsed){toast("Select some words first, or click a link");return}
   const u=prompt("Link address (https://…)","https://");if(u&&u.trim())ex("createLink",u.trim());return}
  if(c==="image"){if(last&&last.tagName==="IMG"){visImg(last);return}const u=prompt("Image web address (https://…) to insert where your cursor is","https://");if(u&&u.trim())ex("insertImage",u.trim());return}
  ex(c)});
 bar.addEventListener("change",e=>{const t=e.target;
  if(t.matches("[data-vcolor]"))ex("foreColor",t.value);
  if(t.matches("[data-vsize]")&&t.value){ex("fontSize",t.value);t.value=""}
  if(t.matches("[data-vmerge]")&&t.value){ex("insertText","{{"+t.value+"}}");t.value=""}})}
function visImg(img){const u=prompt("Image web address (https://…)",img.getAttribute("src")||"");if(u===null)return;if(u.trim())img.setAttribute("src",u.trim());
 if(confirm("Embed this picture in the email, so it shows even in mail apps that block pictures (Outlook)?\n\nOK: embed it (best for a small logo, PNG/JPG/GIF under 300 KB). Cancel: link to it."))img.setAttribute("data-embed","");else img.removeAttribute("data-embed");
 const a=img.closest("a"),l=prompt("When clicked, go to (https://…). Leave empty for no link.",a?a.getAttribute("href")||"":"");
 if(l!==null){if(l.trim()){if(a)a.setAttribute("href",l.trim());else{const n=img.ownerDocument.createElement("a");n.href=l.trim();img.replaceWith(n);n.appendChild(img)}}else if(a)a.replaceWith(...a.childNodes)}
 const fr=$q("#tVis");if(fr)fr.dataset.edited="1";visSync();visFit()}
function drawCanvas(){const T=S.tpl,el=$q("#tCanvas");if(!el)return;const st={...DEF_STYLE,...T.design.style},bl=T.design.blocks;
 el.style.background=st.bg;
 el.innerHTML=`<div class="page" style="width:${st.width}px;max-width:100%;background:${st.card};border-radius:10px;padding:${st.pad}px;font-family:${st.font};color:${st.color}">${bl.length?bl.map((b,i)=>`<div class="blk ${T.sel===b.id?"sel":""}" data-bid="${b.id}" draggable="true" style="padding:${b.t==="spacer"||b.t==="divider"?"0":"8px"} 0"><div class="bt"><button data-bup="${b.id}" title="Move up" ${i?"":"disabled"}>↑</button><button data-bdown="${b.id}" title="Move down" ${i<bl.length-1?"":"disabled"}>↓</button><button data-bdupe="${b.id}" title="Duplicate">⧉</button><button data-brm="${b.id}" title="Delete">✕</button></div>${blockHTML(b,st,true)}</div>`).join(""):`<div class="emptyc">Drag blocks here from the left</div>`}</div>`}
function drawProps(){const T=S.tpl,el=$q("#tProps");if(!el)return;const b=T.design.blocks.find(x=>x.id===T.sel),st={...DEF_STYLE,...T.design.style};
 const inp=(k,l,type="text",v)=>`<label>${l}<input type="${type}" data-bp="${k}" value="${esc(v??b.d[k]??"")}"></label>`,alg=`<label>Align<select data-bp="align">${["left","center","right"].map(a=>`<option ${b&&b.d.align===a?"selected":""}>${a}</option>`).join("")}</select></label>`;
 if(!b){el.innerHTML=`<h3>Email style</h3><p class="mute" style="font-size:13px;margin:0">Click a block to change it. Click text on the canvas to type.</p>
  <div class="row2"><label>Background<input type="color" data-sp="bg" value="${st.bg}"></label><label>Content box<input type="color" data-sp="card" value="${st.card}"></label></div>
  <div class="row2"><label>Text color<input type="color" data-sp="color" value="${st.color}"></label><label>Link color<input type="color" data-sp="link" value="${st.link}"></label></div>
  <div class="row2"><label>Width (px)<input type="number" min="320" max="900" data-sp="width" value="${st.width}"></label><label>Padding<input type="number" min="0" max="60" data-sp="pad" value="${st.pad}"></label></div>
  <label>Font<select data-sp="font">${["Arial, Helvetica, sans-serif","Georgia, 'Times New Roman', serif","'Trebuchet MS', Arial, sans-serif","Verdana, Geneva, sans-serif","Tahoma, Arial, sans-serif","'Courier New', monospace"].map(f=>`<option value="${esc(f)}" ${st.font===f?"selected":""}>${esc(f.split(",")[0].replace(/'/g,""))}</option>`).join("")}</select></label>
  <div class="help">Merge fields: type {{contact.first_name}}, {{lead.name}}, {{user.signature}}… Add a fallback with a bar: {{contact.first_name|there}}. Bulk emails get your address and an unsubscribe link added automatically.</div>`;return}
 const t=b.t;let h=`<h3>${esc(BLOCKS[t].n)}</h3>`;
 if(t==="heading")h+=`<p class="mute" style="font-size:13px;margin:0">Click the heading on the canvas to type.</p><div class="row2">${inp("size","Size (px)","number")}<label>Color<input type="color" data-bp="color" value="${b.d.color||st.color}"></label></div>${alg}`;
 if(t==="text")h+=`<p class="mute" style="font-size:13px;margin:0">Click the text on the canvas to type. Select words to make them bold or a link:</p>${toolbar("t")}<div class="row2">${inp("size","Size (px)","number")}<label>Color<input type="color" data-bp="color" value="${b.d.color||st.color}"></label></div>${alg}`;
 if(t==="button")h+=inp("label","Button text")+inp("url","Link (https://…)","url")+`<div class="row2"><label>Button color<input type="color" data-bp="bg" value="${b.d.bg}"></label><label>Text color<input type="color" data-bp="fg" value="${b.d.fg}"></label></div><div class="row2">${inp("radius","Rounded corners","number")}${alg}</div>`;
 if(t==="image")h+=inp("src","Image web address (https://…)","url")+`<div class="help">Use an image hosted online (your website, Google Drive public link, Imgur…).</div>`+inp("alt","Description (for screen readers)")+inp("url","Click goes to (optional)","url")+`<div class="row2">${inp("width","Width (%)","number")}${alg}</div><label style="display:flex;gap:6px;align-items:center;font-weight:400"><input type="checkbox" data-bp="embed" ${b.d.embed?"checked":""}> Embed in the email</label><div class="help">Carries the picture inside the email, so it shows even in mail apps that block pictures (Outlook). Best for a small logo: PNG, JPG or GIF under 300 KB. Larger pictures stay linked.</div>`;
 if(t==="columns")h+=`<p class="mute" style="font-size:13px;margin:0">Click either column on the canvas to type.</p>${toolbar("t")}${inp("size","Text size (px)","number")}`;
 if(t==="divider")h+=`<div class="row2"><label>Color<input type="color" data-bp="color" value="${b.d.color}"></label>${inp("thick","Thickness","number")}</div>`;
 if(t==="spacer")h+=inp("h","Height (px)","number");
 if(t==="social")h+=`<label>Links (one per line: Name|https://…)<textarea data-bp="links">${esc(b.d.links)}</textarea></label>${alg}`;
 if(t==="html")h+=`<label>HTML<textarea data-bp="code" style="min-height:220px">${esc(b.d.code)}</textarea></label>`;
 if(t==="sig")h+=`<p class="mute" style="font-size:14px">Shows the sender's signature from their email account (Accounts & settings).</p>`;
 h+=`<button class="ghost sm" data-tdesel>Done</button>`;el.innerHTML=h}
function moveBlock(id,to){const bl=S.tpl.design.blocks,i=bl.findIndex(b=>b.id===id);if(i<0)return;const [b]=bl.splice(i,1);bl.splice(Math.max(0,Math.min(to>i?to-1:to,bl.length)),0,b);S.tpl.dirty=true;drawCanvas()}
async function saveTpl(){const T=S.tpl;visSync();if(T.mode==="code"){const v=$q("#tCode").value;if(!T.design.code&&v!==designHTML(T.design)){T.design={code:true}}if(T.design.code)T.html=v}
 const body={name:$q("#tName").value.trim()||"Untitled template",category:$q("#tCat").value.trim(),subject:$q("#tSubj").value,shared:$q("#tShared").value==="team",design:T.design.code?{}:T.design,html:tplHTML(),files:T.files||[]};
 try{const r=T.id?await api("PUT","/api/mail/templates/"+T.id,body):await api("POST","/api/mail/templates",body);T.id=r.id;Object.assign(T,{name:body.name,category:body.category,subject:body.subject,shared:body.shared});T.dirty=false;S.tpls=null;toast("Template saved")}catch(e){toast(e.message||"Couldn't save")}}

/* ---------- campaigns ---------- */
async function drawCampaigns(B){
 const hid=histId();if(hid){S.wasHist=true;return drawHistory(B,hid)}
 if(S.camp)return drawCampEditor(B);
 B.innerHTML=`<div class="em-tabs" style="margin:0 0 10px"><h2 style="font-size:22px">Drips & blasts</h2><span class="sp"></span>${S.meta&&S.meta.canBlast?`<button class="pri" data-cnew="blast">+ New blast</button>`:""}<button class="${S.meta&&S.meta.canBlast?"ghost":"pri"}" data-cnew="drip">+ New drip campaign</button></div><div id="campList" class="mute">Loading…</div>`;
 try{S.camps=await api("GET","/api/mail/campaigns")}catch(e){S.camps=[]}
 const el=$q("#campList");if(!el)return;
 if(!S.camps.length){el.innerHTML=`<div class="box" style="padding:24px"><h3 style="margin-bottom:8px">Two ways to send in bulk</h3><p><b>Blast:</b> one email to a whole Lead Group, now or at a set time.<br><b>Drip campaign:</b> a series of emails sent days apart. It stops for anyone who replies, unsubscribes or bounces.</p><p class="mute">Tip: on the Leads screen, tick leads and press "Email…" to start a campaign with them.</p></div>`;return}
 const pct=(a,b)=>b?Math.round(a/b*100)+"%":"–";
 el.innerHTML=`<div class="scroll"><table class="ctab"><thead><tr><th>Name</th><th>Type</th><th>Status</th><th>Last sent</th><th>Recipients</th><th>Sent</th><th>Opened</th><th>Clicked</th><th>Replied</th><th>Unsub.</th><th>Bounced</th><th>Owner</th></tr></thead><tbody>${S.camps.map(c=>{const s=c.stats;return `<tr class="crow-c" data-copen="${c.id}" style="cursor:pointer"><td><a href="#email/campaigns" data-copen="${c.id}" style="color:var(--ink);font-weight:700">${esc(c.name)}</a>${((c.audience||{}).groups||[]).length?`<br><small class="mute">to ${esc(c.audience.groups.map(g=>g.name).join(", "))}</small>`:""}</td><td>${c.kind==="drip"?`Drip · ${c.steps.length} email${c.steps.length===1?"":"s"}`:"Blast"}</td><td><span class="st ${c.status}">${esc(stName(c.status))}</span>${c.status==="scheduled"&&c.start_at?`<br><small class="mute">${esc(full(c.start_at))}</small>`:""}${c.send_mode!=="now"&&c.stop_at&&["running","scheduled","paused"].includes(c.status)?`<br><small class="mute">stops ${esc(full(c.stop_at))}</small>`:""}${c.status==="ended"&&c.stop_at?`<br><small class="mute">stopped ${esc(full(c.stop_at))}</small>`:""}</td><td>${s.last_sent?`<a href="#email/campaigns/${c.id}/history" data-hist title="Open the send history">${esc(full(s.last_sent))}</a>`:`<span class="mute">–</span>`}</td><td>${s.recipients}</td><td>${s.sent}${s.queued?` <small class="mute">+${s.queued} queued</small>`:""}</td><td>${pct(s.opened,s.sent)}</td><td>${pct(s.clicked,s.sent)}</td><td>${s.replied}</td><td>${s.unsubscribed}</td><td>${s.bounced}</td><td>${esc(c.owner)}</td></tr>`}).join("")}</tbody></table></div><p class="mute" style="font-size:13px">Opens are estimates: many mail apps block images, and Apple Mail opens everything automatically.</p>`}
async function loadCamp(id,quiet){try{const c=await api("GET","/api/mail/campaigns/"+id);const keepDirty=S.camp&&S.camp.dirty&&quiet;if(keepDirty){S.camp.stats=c.stats;S.camp.recipients=c.recipients;S.camp.senders=c.senders;S.camp.status=c.status;S.camp.audience=c.audience;S.camp.group_counts=c.group_counts;drawCampStats();drawFromInfo();drawRecips();return}S.camp={...c,dirty:false};drawCampaigns($q("#em-body"))}catch(e){if(!quiet)toast(e.message||"Couldn't open")}}
function lockedFrom(){const id=prefs().blastFrom;return id&&id!=="own"&&(S.meta.accounts||[]).some(a=>a.id===id)?id:null}
// "Use this sender for all my new blasts and drips": ticked only when this person ticked it for this sender
// ("own" = each lead owner's own mailbox). Nobody has it ticked until they tick it themselves.
function lockOn(c){const p=prefs().blastFrom;if(p===undefined||p===null||p==="")return false;return p==="own"?!c.account:lockedFrom()!==null&&lockedFrom()===(c.account||null)}
function blankCamp(kind){return{id:null,name:kind==="blast"?"New blast":"New drip campaign",kind,status:"draft",account:lockedFrom(),steps:kind==="blast"?[{subject:"",html:"",template_id:null,signature:true}]:[{wait_days:0,wait_hours:0,subject:"",html:"",template_id:null,signature:true},{wait_days:3,wait_hours:0,subject:"",html:"",template_id:null,same_thread:true,signature:true}],start_at:null,stop_at:null,send_mode:kind==="blast"?"now":"schedule",per_hour:kind==="blast"?300:60,send_days:kind==="drip"?[0,1,2,3,4]:[],send_from_hour:kind==="drip"?8:0,send_to_hour:kind==="drip"?18:24,stop_on_reply:false,track_opens:true,track_clicks:true,stats:null,recipients:[],can_edit:true,dirty:true}}
const campNow=c=>c.kind==="blast"&&c.send_mode==="now";
function startLabel(c){if(c.kind!=="blast")return"Start campaign";return campNow(c)?"Send now":"Schedule blast"}
function drawFromInfo(){const el=$q("#cmFromInfo"),c=S.camp;if(!el||!c)return;const ro=!c.can_edit,locked=lockOn(c);
 let who="";if(!c.account){const L=c.senders;who=!c.id?'<small class="mute">Save and add recipients to see which addresses this uses.</small>':!L||!L.length?'<small class="mute">No recipients yet.</small>':`<small class="mute">This blast goes out from: ${L.map(x=>x.email?`<b>${esc(x.email)}</b> (${x.count})`:`<b style="color:var(--bad,#e5484d)">no mailbox connected</b> (${x.count}, won't send)`).join(", ")}</small>`}
 else{const a=acctById(c.account);who=`<small class="mute">Every email goes out from <b>${esc(a?a.email:"this address")}</b>.</small>`}
 el.innerHTML=`${who}<label style="display:flex;gap:6px;align-items:center;margin-top:6px;font-weight:400"><input type="checkbox" id="cmAcctLock" ${locked?"checked":""} ${ro?"disabled":""}> Use this sender for all my new blasts and drips</label>`}
function drawCampEditor(B){const c=S.camp,ro=!c.can_edit,live=["running","scheduled"].includes(c.status),accts=(S.meta.accounts||[]),now=campNow(c),hide=now?' style="display:none"':"";
 if(!S.tpls)api("GET","/api/mail/templates").then(t=>{S.tpls=t;if(S.camp===c)drawCampEditor(B)}).catch(()=>{});
 if(!S.snips)loadSnips().then(()=>{if(S.camp===c)refreshSF()});
 const DAYS=["Mon","Tue","Wed","Thu","Fri","Sat","Sun"];
 B.innerHTML=`<div class="em-tabs" style="margin:0 0 10px"><button class="ghost sm" data-cback>← All campaigns</button><input id="cmName" value="${esc(c.name)}" aria-label="Campaign name" style="width:280px;min-height:40px;font-weight:700" ${ro?"disabled":""}><span class="st ${c.status}" ${c.status==="ended"?'title="Its stop date passed. Emails not sent by then were dropped."':""}>${esc(stName(c.status))}</span><span class="sp"></span>
 ${ro?"":`${c.status==="draft"||c.status==="paused"&&false?"":""}${c.id?`<button class="ghost" data-chist title="Who it went to, which Lead Groups, and when">📜 Send history</button>`:""}<button class="ghost" data-csave>Save</button>${["draft","done","cancelled","ended"].includes(c.status)?`<button class="pri" data-cstart>${startLabel(c)}</button>`:""}${live?`<button data-caction="pause">Pause</button>`:""}${c.status==="paused"?`<button class="pri" data-caction="resume">Resume</button>`:""}${["running","scheduled","paused"].includes(c.status)?`<button class="ghost" data-caction="cancel">Cancel</button>`:""}${c.id&&!live?`<button class="ghost" data-cdel>Delete</button>`:""}`}</div>
 <div id="cmStats"></div>
 ${c.status==="ended"?`<div class="help" style="margin-bottom:12px">This campaign ended at its stop date${c.stop_at?" ("+esc(full(c.stop_at))+")":""}. Emails not sent by then were dropped. To send to the rest, move or clear the stop date and press ${esc(startLabel(c))}.</div>`:""}
 ${c.kind==="blast"?`<div class="cmode"><div class="seg" role="group" aria-label="When to send"><button data-cmode="now" aria-pressed="${now}" ${ro?"disabled":""}>Send once now</button><button data-cmode="schedule" aria-pressed="${!now}" ${ro?"disabled":""}>Schedule</button></div><small class="mute">${now?"Goes to everyone right away. Start, stop, days, hours and the hourly limit don't apply. Each mailbox's daily limit still does.":"Sends from Start until Stop, only on the days and hours below, up to the hourly limit."}</small></div>`:""}
 <div class="grid2" style="margin-bottom:14px"><label>Send from<select id="cmAcct" ${ro?"disabled":""}><option value="">Each lead owner's own mailbox</option>${accts.map(a=>`<option value="${a.id}" ${c.account===a.id?"selected":""}>${esc(a.email)}${a.provider==="mailgun"?" (Mailgun)":""}${a.mine?"":" · shared"}</option>`).join("")}</select><span id="cmFromInfo"></span></label>
 <label${hide}>Start<input type="datetime-local" id="cmStart" value="${c.start_at?isoLocal(new Date(c.start_at)):""}" ${ro?"disabled":""}><small class="mute">Leave empty to begin when you press ${esc(startLabel(c))}</small></label>
 <label${hide}>Stop<input type="datetime-local" id="cmStopAt" value="${c.stop_at?isoLocal(new Date(c.stop_at)):""}" ${ro?"disabled":""}><small class="mute">Optional. After this, nothing more is sent. Emails still waiting are dropped.</small></label>
 <label${hide}>Most emails per hour<input type="number" id="cmRate" min="1" max="5000" value="${c.per_hour}" ${ro?"disabled":""}><small class="mute">Slower looks more human. Gmail allows about 2,000 a day.</small></label>
 <label${hide}>Send only between<span style="display:flex;gap:6px;align-items:center"><select id="cmFrom" style="width:auto" ${ro?"disabled":""}>${Array.from({length:24},(_,h)=>`<option value="${h}" ${c.send_from_hour===h?"selected":""}>${h===0?"12 AM":h<12?h+" AM":h===12?"12 PM":h-12+" PM"}</option>`).join("")}</select> and <select id="cmTo" style="width:auto" ${ro?"disabled":""}>${Array.from({length:24},(_,i)=>i+1).map(h=>`<option value="${h}" ${c.send_to_hour===h?"selected":""}>${h===24?"midnight":h<12?h+" AM":h===12?"12 PM":h-12+" PM"}</option>`).join("")}</select></span></label>
 <div class="full chk" role="group" aria-label="Days to send"${hide}>${DAYS.map((d,i)=>`<label><input type="checkbox" data-cday="${i}" ${!c.send_days.length||c.send_days.includes(i)?"checked":""} ${ro?"disabled":""}> ${d}</label>`).join("")}</div><div class="full chk"><label><input type="checkbox" id="cmStop" ${c.stop_on_reply?"checked":""} ${ro?"disabled":""}> Stop for anyone who replies</label><label><input type="checkbox" id="cmOpen" ${c.track_opens?"checked":""} ${ro?"disabled":""}> Track opens</label><label><input type="checkbox" id="cmClick" ${c.track_clicks?"checked":""} ${ro?"disabled":""}> Track clicks</label></div></div>
 <h3 style="margin:8px 0">${c.kind==="blast"?"The email":"The emails"}</h3><div id="cmSteps"></div>${c.kind==="drip"&&!ro?`<button class="ghost" data-caddstep>+ Add another email</button>`:""}
 <h3 style="margin:22px 0 8px">Recipients</h3><div id="cmRecips"></div>`;
 drawFromInfo();drawSteps();drawCampStats();drawRecips()}
const stepTpl=s=>s.template_id&&(S.tpls||[]).find(t=>t.id===+s.template_id);
// Show the template's subject in the box when the step has none of its own (blasts and a drip's first email;
// a drip follow-up with no subject is sent as "Re:" the first email). Left as is, it's saved empty, so later edits
// to the template's subject still apply.
const tplSubj=(c,s,i)=>{const T=stepTpl(s);return T&&(c.kind==="blast"||i===0)?T.subject||"":null};
function drawSteps(){const c=S.camp,el=$q("#cmSteps");if(!el)return;const ro=!c.can_edit;
 el.innerHTML=c.steps.map((s,i)=>{const ts=s.copy?null:tplSubj(c,s,i);return `<div class="step" data-step="${i}"><div class="sh"><b>${c.kind==="blast"?"Email":`Email ${i+1}`}</b>${c.kind==="drip"?`<span class="wait">${i===0?"Send":"Wait"} <input type="number" min="0" step="1" data-sw="days" value="${+s.wait_days||0}" ${ro?"disabled":""} aria-label="Days"> days <input type="number" min="0" max="23" data-sw="hours" value="${+s.wait_hours||0}" ${ro?"disabled":""} aria-label="Hours"> hours ${i===0?"after someone is added":"after the previous email"}</span>`:""}${c.kind==="drip"&&i&&!ro?`<button class="ghost sm" data-emsup="${i}" ${i>1?"":"disabled"}>↑</button><button class="ghost sm" data-srm="${i}">Remove</button>`:""}</div>
 <div class="grid2"><label>Use a template<select data-stpl data-search ${ro?"disabled":""}><option value="">Write it here</option>${tplSorted(S.tpls||[],"updated_at",-1).map(t=>`<option value="${t.id}" ${+s.template_id===t.id?"selected":""}>${esc(t.name)}</option>`).join("")}</select></label><label>Subject${c.kind==="drip"&&i?` <small class="mute">(empty = "Re:" the first email, sent in the same thread)</small>`:""}<input data-ssubj value="${esc(s.subject||ts||"")}" ${ts!==null?`data-tsubj="${esc(ts)}"`:""} placeholder="${s.template_id?"Uses the template's subject":""}" ${ro?"disabled":""}>${ts!==null?`<small class="mute" data-ssubjnote>${subjNote(s.subject,ts)}</small>`:""}</label></div>
 ${s.template_id&&s.copy?copyEditor(s,i,ro):s.template_id?`<div class="mute" style="font-size:14px">Uses the template "${esc((stepTpl(s)||{}).name||"")}". ${ro?"":`<button class="sm" data-sedit="${i}">✎ Edit this email</button> `}<button class="ghost sm" data-spv="${i}">Open in a window</button> <a href="#email/templates" class="mute">Edit templates</a></div><div class="cpv" data-cpv="${i}"><div class="cpvh mute">Loading preview…</div></div>`:`${ro?"":toolbar("s")}<div class="ed" style="min-height:160px;max-height:420px" ${ro?"":'contenteditable="true"'} data-sed="${i}">${s.html||""}</div><div><button class="ghost sm" data-spv="${i}">Preview with a real lead</button></div>`}${sigFoot(c,s,i,ro)}</div>`}).join("");
 stepPreviews();copyFrames()}
// Signature and footer for each email: the sender's own signature or a saved one, the team footer or a saved one.
// Steps keep sig_id (null = the sender's account signature) and footer_id (null = team footer, "none" = no extra footer).
const INS_BTN=`<button type="button" data-sins title="Insert a saved signature or footer here. It becomes part of this email, where you can edit it.">✍ Insert signature / footer…</button>`;
async function loadSnips(force){if(S.snips&&!force)return S.snips;try{S.snips=await api("GET","/api/mail/snippets")}catch(e){S.snips=S.snips||[]}return S.snips}
const sfRaw=s=>{const T=stepTpl(s);return(s.copy||!T?s.html:T.html)||""};
const sfBody=s=>({signature:!!s.signature,sig_id:s.signature&&s.sig_id||null,footer_id:s.footer_id||null});
function sigFoot(c,s,i,ro){const a=c.account&&acctById(+c.account),raw=sfRaw(s),N=S.snips,dis=ro?"disabled":"";
 const sv=!s.signature?"off":s.sig_id?String(s.sig_id):"own",fv=s.footer_id==="none"?"none":s.footer_id?String(s.footer_id):"team";
 const group=(kind,label,v)=>{const L=(N||[]).filter(n=>n.kind===kind);let h=L.map(n=>`<option value="${n.id}" ${String(n.id)===v?"selected":""}>${esc(n.name)}${n.shared?"":" (only me)"}</option>`).join("");
  if(/^\d+$/.test(v)&&!L.some(n=>String(n.id)===v))h+=`<option value="${v}" selected>${N?"A saved "+kind+" that was deleted":"Loading…"}</option>`;
  return h?`<optgroup label="${label}">${h}</optgroup>`:`<option value="" disabled>${label.replace("…","")}: none yet</option>`};
 const own=a?`${esc(a.from_name||a.email)}'s signature`:"Each sender's own signature";
 const hasSig=raw.includes("user.signature")||raw.includes("data-crm-sig"),hasFoot=raw.includes("data-crm-footer");
 const sigNote=sv==="off"?"No signature on this email."
  :hasSig?"This email already has a signature in it, so another isn't added."
  :sv!=="own"?"Merge fields like {{user.first_name}} are filled in for whoever it sends from."
  :a?((a.signature||"").trim()?`Adds the signature for ${esc(a.email)}.`:`${esc(a.email)} has no signature yet. <a href="#email/accounts">Add one in Accounts &amp; settings</a>.`)
  :"Adds each sender's signature for the address it goes out from (each lead owner's own mailbox).";
 const footNote=fv!=="none"&&hasFoot?"This email already has a saved footer in it, so it isn't added again."
  :fv==="team"?"The extra footer set in Accounts &amp; settings, if there is one.":fv==="none"?"No extra footer.":"Used instead of the team company name and address. Make sure it has your mailing address (the law requires one on bulk email).";
 // A saved footer (picked, or inserted into the email) stands in for the team company name and address: a DBA or another brand.
 const ownAddr=/^\d+$/.test(fv)||hasFoot;
 return `<div class="sfwrap" data-sfwrap="${i}" style="display:grid;gap:6px;margin-top:12px;padding-top:10px;border-top:1px solid var(--line)"><div class="grid2">
 <label>Signature<select data-ssig="${i}" ${dis}><option value="own" ${sv==="own"?"selected":""}>${own}</option>${group("signature","Saved signatures…",sv)}<option value="off" ${sv==="off"?"selected":""}>No signature</option></select><small class="mute">${sigNote}</small></label>
 <label>Footer<select data-sfoot="${i}" ${dis}><option value="team" ${fv==="team"?"selected":""}>Team footer (Accounts &amp; settings)</option>${group("footer","Saved footers…",fv)}<option value="none" ${fv==="none"?"selected":""}>No extra footer</option></select><small class="mute">${footNote}</small></label></div>
 <small class="mute">${ownAddr?"An unsubscribe link is always added at the bottom (the law requires it on bulk email).":"Your team company name, mailing address and an unsubscribe link are added at the bottom (the law requires them on bulk email)."} <a href="#email/accounts" data-gosnip>Manage saved signatures &amp; footers</a></small></div>`}
function refreshSF(i){const c=S.camp;if(!c)return;$$("#cmSteps [data-sfwrap]").forEach(w=>{const j=+w.dataset.sfwrap;if(i!==undefined&&i!==j)return;w.outerHTML=sigFoot(c,c.steps[j],j,!c.can_edit)})}
// "✍ Insert signature / footer…": puts the saved snippet's HTML (merge fields kept) into this email at the cursor, or at
// the end (above the footer mark of built templates). Wrapped in data-crm-sig / data-crm-footer so the server doesn't add
// the picked one a second time. From then on it is part of this email: edit it freely.
function insWhere(step){const f=$q("[data-sedf]",step),ed=$q("[data-sed]",step);if(f)return f.dataset.ready?{doc:f.contentDocument,root:f.contentDocument.body,frame:f}:null;return ed?{doc:document,root:ed}:null}
function saveInsRange(step){const w=step&&insWhere(step);if(!w)return;const sel=w.doc.getSelection();S.insRange=sel&&sel.rangeCount&&w.root.contains(sel.getRangeAt(0).startContainer)?{root:w.root,range:sel.getRangeAt(0).cloneRange()}:null}
function insSnip(step,n){const w=insWhere(step);if(!w||!n)return;const {doc,root}=w,attr=n.kind==="footer"?"data-crm-footer":"data-crm-sig";
 const box=doc.createElement("div");box.setAttribute(attr,String(n.id));box.innerHTML=n.html||"";
 const old=root.querySelector(`[${attr}]`);
 if(old){old.replaceWith(box);toast(`Replaced the ${n.kind} already in this email`)}
 else{const r=S.insRange&&S.insRange.root===root?S.insRange.range:null;
  if(r&&root.contains(r.startContainer)){r.deleteContents();r.insertNode(box)}
  else{const tw=doc.createTreeWalker(root,NodeFilter.SHOW_COMMENT);let cm,mark=null;while(cm=tw.nextNode())if(cm.nodeValue.trim()==="crm-footer"){mark=cm;break}
   if(mark)mark.parentNode.insertBefore(box,mark);else root.appendChild(box)}}
 S.insRange=null;
 if(w.frame)doc.dispatchEvent(new Event("input"));else root.dispatchEvent(new Event("input",{bubbles:true}));
 readCamp();refreshSF(+step.dataset.step)}
async function insMenu(x){const step=x.closest(".step");if(!step)return;const N=await loadSnips(),sig=N.filter(n=>n.kind==="signature"),ft=N.filter(n=>n.kind==="footer");
 if(!N.length){toast("No saved signatures or footers yet. Add them in Email → Accounts & settings.");return}
 const head=t=>({html:`<div class="mute" style="padding:6px 10px 2px;font-size:12px;font-weight:700">${t}</div>`});
 menu(x,[...(sig.length?[head("Signatures"),...sig.map(n=>({label:n.name,run:()=>insSnip(step,n)}))]:[]),...(ft.length?[head("Footers"),...ft.map(n=>({label:n.name,run:()=>insSnip(step,n)}))]:[])])}
document.addEventListener("pointerdown",e=>{const b=e.target.closest&&e.target.closest("[data-sins]");if(b)saveInsRange(b.closest(".step"))},true);
// An edited copy of a template, for this campaign only: edited right in the email, merge fields kept as {{ }}.
function copyEditor(s,i,ro){const T=stepTpl(s);
 return `<div class="help copyband"><span>Uses an <b>edited copy</b> of "${esc((T||{}).name||"the template")}". Changes made to the template later don't reach this ${S.camp.kind==="blast"?"blast":"email"}.</span>${ro?"":`<span class="sp"></span><span style="display:flex;gap:6px;flex-wrap:nowrap"><button class="ghost sm" data-ssavetpl="${i}">Save to template…</button><button class="ghost sm" data-srevert="${i}">Revert to template</button></span>`}</div>
 ${ro?"":`<div class="tbar2" role="toolbar" aria-label="Formatting"><button data-fcmd="bold" title="Bold"><b>B</b></button><button data-fcmd="italic" title="Italic"><i>I</i></button><button data-fcmd="underline" title="Underline"><u>U</u></button><button data-fcmd="createLink" title="Link">🔗 Link</button><select data-fmerge aria-label="Insert merge field"><option value="">{{ }} Merge field…</option>${MERGE.map(([k,n])=>`<option value="${k}">${esc(n)}</option>`).join("")}</select>${INS_BTN}<small class="mute">Click into the email below to edit it. Merge fields like {{contact.first_name}} are filled in for each person.</small></div>`}
 <div class="cpv"><iframe data-sedf="${i}" sandbox="allow-same-origin" title="Edit the email"></iframe></div><div><button class="ghost sm" data-spv="${i}">Preview with a real lead</button></div>`}
function copyFrames(){$$("#cmSteps [data-sedf]").forEach(f=>{const i=+f.dataset.sedf,s=S.camp.steps[i],ro=!S.camp.can_edit;
 const fit=()=>{try{f.style.height=Math.min(900,Math.max(240,f.contentDocument.documentElement.scrollHeight+4))+"px"}catch(e){}};
 f.onload=()=>{const d=f.contentDocument;if(!ro){d.body.contentEditable="true";d.body.style.outline="none"}f.dataset.ready="1";fit();
  d.addEventListener("input",()=>{if(!S.camp)return;s.html=d.body.innerHTML;s.copyDirty=true;S.camp.dirty=true;fit()})};
 f.srcdoc=`<!doctype html><html><head><meta name="viewport" content="width=device-width"></head><body style="margin:0">${s.html||""}</body></html>`})}
function frameOf(x){const st=x.closest(".step");return st&&$q("[data-sedf]",st)}
// Ask what to do with edits to a template's copy. Resolves "update", {name} for a new template, "just" or null (cancel).
function askCopy(T){return new Promise(res=>{const ov=document.createElement("div");ov.className="ov open";ov.id="emCopyAsk";
 const design=T.design&&T.design.blocks;
 ov.innerHTML=`<div class="shade" data-qc="cancel"></div><div class="modal" role="dialog" aria-label="Save to the template?" style="width:min(520px,96vw)"><div class="dhead"><h2>Also save these changes to the template "${esc(T.name)}"?</h2></div>
 <div style="display:grid;gap:10px"><button class="pri" data-qc="update" ${T.can_edit?"":"disabled"}>Update the template</button>${T.can_edit?(design?`<small class="mute" style="margin-top:-6px">It was made with drag-and-drop blocks. It becomes an HTML-code template so it keeps these edits.</small>`:""):`<small class="mute" style="margin-top:-6px">Only the person who made it, or an admin, can change it.</small>`}
 <div style="display:flex;gap:8px"><input id="qcName" value="${esc(T.name+" (edited)")}" aria-label="New template name" style="flex:1;min-height:40px"><button data-qc="new">Save as a new template</button></div>
 <button class="ghost" data-qc="just">Just this ${S.camp.kind==="blast"?"blast":"campaign"}</button><button class="ghost sm" data-qc="cancel">Cancel</button></div></div>`;
 document.body.appendChild(ov);const done=v=>{ov.remove();res(v)};
 ov.addEventListener("click",e=>{const b=e.target.closest("[data-qc]");if(!b||b.disabled)return;const k=b.dataset.qc;
  if(k==="new"){const n=$q("#qcName",ov).value.trim();if(!n){toast("Give the new template a name");return}return done({name:n})}
  done(k==="cancel"?null:k)});
 ov.addEventListener("keydown",e=>{if(e.key==="Escape")done(null)});$q("[data-qc]:not([disabled])",ov).focus()})}
// Before saving: for each copy edited since the last save, ask whether the template should get the changes too.
async function settleCopies(c){for(const [i,s] of c.steps.entries()){if(!s.copy||!s.copyDirty)continue;const T=stepTpl(s);if(!T){s.copyDirty=false;continue}
 const a=await askCopy(T);if(a===null)return false;
 const subj=(s.subject||"").trim()?s.subject:T.subject;
 try{if(a==="update"){const r=await api("PUT","/api/mail/templates/"+T.id,{subject:subj,html:s.html,...(T.design&&T.design.blocks?{design:{}}:{})});Object.assign(T,r);toTemplate(c,s,i);toast(`Template "${T.name}" updated`)}
  else if(a&&a.name){const r=await api("POST","/api/mail/templates",{name:a.name,category:T.category,subject:subj,html:s.html,files:T.files||[],shared:T.shared});(S.tpls=S.tpls||[]).push(r);s.template_id=r.id;toTemplate(c,s,i);toast(`Saved as the template "${r.name}"`)}
  else s.copyDirty=false}catch(e){toast(e.message||"Couldn't save the template");return false}}
 return true}
// Back to following the template as it is.
function toTemplate(c,s,i){const T=stepTpl(s);s.copy=false;s.copyDirty=false;s.html="";if(T&&tplSubj(c,s,i)!==null&&(!(s.subject||"").trim()||s.subject.trim()===(T.subject||"").trim()))s.subject=""}
const subjNote=(own,ts)=>own&&own.trim()&&own.trim()!==ts.trim()?"Your own subject. Clear it to use the template's.":"The template's subject. Edits to it in the template apply here. Type to use your own.";
// The email as it will go out, for templated steps: merge fields filled in for the first recipient (or a sample lead).
// Render an email preview (subject bar + auto-sized frame) into box. note: text after the subject. Cached per request.
function pvInto(box,body,note,files){S.pvCache=S.pvCache||{};const key=JSON.stringify(body);
 const show=r=>{if(!box.isConnected)return;box.innerHTML=`<div class="cpvh"><b>Subject:</b> <span>${esc(r.subject||"(no subject)")}</span><small class="mute">· ${esc(note)}</small>${(files||[]).length?`<small class="mute">· 📎 ${files.map(f=>esc(f.name)).join(", ")}</small>`:""}</div><iframe sandbox="allow-same-origin" title="Email preview"></iframe>`;
  const f=$q("iframe",box);f.onload=()=>{try{f.style.height=Math.min(700,Math.max(200,f.contentDocument.documentElement.scrollHeight+4))+"px"}catch(e){}};
  f.srcdoc=`<!doctype html><html><head><meta name="viewport" content="width=device-width"></head><body style="margin:0">${r.html}</body></html>`};
 if(S.pvCache[key])return show(S.pvCache[key]);
 api("POST","/api/mail/preview",body).then(r=>{S.pvCache[key]=r;show(r)}).catch(()=>{if(box.isConnected)box.innerHTML=`<div class="cpvh mute">Couldn't load the preview.</div>`})}
function stepPreviews(only){const c=S.camp;
 $$("#cmSteps [data-cpv]").forEach(box=>{const i=+box.dataset.cpv;if(only!==undefined&&only!==i)return;const s=c.steps[i],T=stepTpl(s);
  if(!T){box.innerHTML=`<div class="cpvh mute">Loading preview…</div>`;return}
  const inp=$q(`.step[data-step="${i}"] [data-ssubj]`),subj=(inp&&inp.value.trim())||T.subject||"";
  const lid=(c.recipients||[]).map(r=>r.lead_id).find(Boolean)||"";
  pvInto(box,{html:T.html||"",subject:subj,lead_id:lid,account:c.account,bulk:true,...sfBody(s)},lid?"filled in for "+(leadName(lid)||"the first recipient"):"sample lead (add recipients to see a real one)",T.files)})}
function drawCampStats(){const c=S.camp,el=$q("#cmStats");if(!el||!c.stats)return;const s=c.stats,p=(a,b)=>b?Math.round(a/b*100)+"%":"–";
 el.innerHTML=`<div class="kp"><div><b>${s.recipients}</b><small>recipients</small></div><div><b>${s.sent}</b><small>sent${s.queued?` · ${s.queued} queued`:""}</small></div><div><b>${p(s.opened,s.sent)}</b><small>opened (${s.opened})</small></div><div><b>${p(s.clicked,s.sent)}</b><small>clicked (${s.clicked})</small></div><div><b>${s.replied}</b><small>replied</small></div><div><b>${s.unsubscribed}</b><small>unsubscribed</small></div><div><b>${s.bounced}</b><small>bounced</small></div>${s.failed?`<div><b style="color:#ff8c78">${s.failed}</b><small>failed</small></div>`:""}</div>`}
// Lead Group picker: " (120 leads, 98 emails)" after each name. Emails = leads with an email address (one email each).
const gcText=(n,m)=>` (${n.toLocaleString()} lead${n===1?"":"s"}, ${m.toLocaleString()} email${m===1?"":"s"})`;
// counted by the server in the full version: the names show first and the numbers are added when they arrive
function gCount(v){return ""}
// Asks once more if the first try fails; an open search list is redrawn so the numbers show up in it.
function fillGCounts(sel,again){if(!sel)return;const opts=[...sel.options].filter(o=>o.value&&!o.dataset.n);if(!opts.length)return;
 C.groupStats(opts.map(o=>o.value)).then(r=>{for(const o of opts){const x=r[o.value];if(x&&!o.dataset.n){o.dataset.n=1;o.textContent+=gcText(x.n,x.m)}}
  sel.dispatchEvent(new Event("ssel-refresh",{bubbles:true}))}).catch(()=>{if(!again&&sel.isConnected)setTimeout(()=>fillGCounts(sel,true),2000)})}
// Which Lead Groups this campaign goes to (recorded each time leads are added).
function audLine(c){const G=((c.audience||{}).groups||[]),n=(c.recipients||[]).length;
 if(!G.length)return n?`<div class="help" style="margin-bottom:10px"><b>Sending to:</b> ${n} recipient${n===1?"":"s"} <small class="mute">(added before the Lead Group was recorded)</small></div>`:"";
 return `<div class="help" style="margin-bottom:10px;display:flex;gap:6px 10px;flex-wrap:wrap;align-items:center"><b>Sending to:</b>${G.map(g=>`<span class="chipx camp" title="Added ${esc(full(g.at))}${g.all_contacts?", every contact with an email":""}">${esc(g.name)} · ${(+g.added||0).toLocaleString()} added${c.can_edit?`<button type="button" class="gx" data-cgx="${esc(g.id||"")}" data-name="${esc(g.name)}" aria-label="Remove ${esc(g.name)} from this campaign" title="Remove this Lead Group">×</button>`:""}</span>`).join("")}</div>`}
// Confirm text for taking a Lead Group out: how many people leave, and how many stay because they were already emailed.
function groupRmText(c,name){const k=(c.group_counts||{})[name]||{people:0,sent:0},go=k.people-k.sent,n=x=>x.toLocaleString();
 if(!k.people)return `Remove ${name} from this campaign?\n\nNo one in the campaign is marked as added from it.`;
 return `Remove the ${n(go)} ${go===1?"person":"people"} added from ${name}?`+(k.sent?`\n\n${n(k.sent)} already emailed will stay in the list so their send history is kept, but won't get anything more.`:"")+`\n\nQueued emails to them are cancelled.`}
function drawRecips(){const c=S.camp,el=$q("#cmRecips");if(!el)return;const ro=!c.can_edit;
 const groups=C.views.filter(v=>v&&v.filter);
 el.innerHTML=`${audLine(c)}${ro?"":`<div class="box" style="display:flex;gap:8px;flex-wrap:wrap;align-items:end;margin-bottom:10px"><label style="flex:1 1 240px">Add leads from<select id="cmGroup" data-search><option value="">Choose a Lead Group…</option><option value="__all">All leads I can see${gCount("__all")}</option><option value="__filter">What the Leads screen is showing now${gCount("__filter")}</option>${groups.map(g=>`<option value="${esc(g.id)}">${esc(g.name)}${gCount(g.id)}</option>`).join("")}</select></label><label style="display:flex;gap:6px;align-items:center;font-size:14px"><input type="checkbox" id="cmAllC"> Every contact with an email (not just the first)</label><button class="pri" data-cadd>Add</button><span class="mute" id="cmGcount" style="font-size:14px"></span></div>`}
 ${c.recipients&&c.recipients.length?`<div class="scroll" style="max-height:480px;overflow:auto"><table class="ctab"><thead><tr><th>Lead</th><th>Email</th><th>Status</th><th>${c.kind==="drip"?"Emails sent":""}</th><th>${c.kind==="drip"?"Next email":""}</th><th>Opens</th><th>Clicks</th><th></th></tr></thead><tbody>${c.recipients.map(r=>`<tr><td>${r.lead_id?`<a href="${C.leadHref(r.lead_id)}" style="color:var(--ink)">${esc(leadName(r.lead_id)||r.name)}</a>`:esc(r.name)}</td><td>${esc(r.email)}</td><td><span class="st ${r.status==="active"?"running":r.status==="done"||r.status==="replied"?"done":r.status==="skipped"||r.status==="stopped"?"draft":"cancelled"}">${esc(r.status)}</span>${r.note&&r.note!==r.status?`<br><small class="mute">${esc(r.note)}</small>`:""}</td><td>${c.kind==="drip"?r.step+" of "+c.steps.length:""}</td><td>${c.kind==="drip"&&r.status==="active"&&r.next_at?esc(full(r.next_at)):""}</td><td>${r.opens||""}</td><td>${r.clicks||""}</td><td>${!ro&&r.status==="active"?`<button class="ghost sm" data-emcrm="${r.id}">Remove</button>`:""}</td></tr>`).join("")}</tbody></table></div>`:`<p class="mute">No one added yet.</p>`}`;fillGCounts($q("#cmGroup"))}
function readCamp(){const c=S.camp;if(!$q("#cmName"))return c;
 c.name=$q("#cmName").value.trim()||c.name;c.account=$q("#cmAcct").value?+$q("#cmAcct").value:null;const sv=$q("#cmStart").value;c.start_at=sv?new Date(sv).toISOString():null;const pv=$q("#cmStopAt").value;c.stop_at=pv?new Date(pv).toISOString():null;
 c.per_hour=+$q("#cmRate").value||60;c.send_from_hour=+$q("#cmFrom").value;c.send_to_hour=+$q("#cmTo").value;
 const days=$$("[data-cday]").filter(x=>x.checked).map(x=>+x.dataset.cday);c.send_days=days.length===7?[]:days;
 c.stop_on_reply=$q("#cmStop").checked;c.track_opens=$q("#cmOpen").checked;c.track_clicks=$q("#cmClick").checked;
 $$("#cmSteps .step").forEach(el=>{const i=+el.dataset.step,s=c.steps[i];const ed=$q("[data-sed]",el);if(ed)s.html=ed.innerHTML;const si=$q("[data-ssubj]",el);s.subject=si.value;if(si.dataset.tsubj!==undefined&&si.value.trim()===si.dataset.tsubj.trim())s.subject="";const fr=$q("[data-sedf]",el);if(fr&&fr.dataset.ready)s.html=fr.contentDocument.body.innerHTML;
  const sg=$q("[data-ssig]",el);if(sg){const v=sg.value;s.signature=v!=="off";s.sig_id=v==="off"||v==="own"||!v?null:+v}const sf=$q("[data-sfoot]",el);if(sf){const v=sf.value;s.footer_id=v==="none"?"none":v==="team"||!v?null:+v}const tp=$q("[data-stpl]",el).value,nid=tp?+tp:null;if(nid!==(s.template_id?+s.template_id:null)){if(nid)s.html="";s.copy=false;s.copyDirty=false}s.template_id=nid;const d=$q('[data-sw="days"]',el),h=$q('[data-sw="hours"]',el);if(d){s.wait_days=+d.value||0;s.wait_hours=+h.value||0}});
 return c}
async function saveCamp(quiet){const c=readCamp();if(!(await settleCopies(c))){drawSteps();return false}const body={name:c.name,kind:c.kind,account:c.account,start_at:c.start_at,stop_at:c.stop_at,send_mode:c.send_mode||"schedule",per_hour:c.per_hour,send_days:c.send_days,send_from_hour:c.send_from_hour,send_to_hour:c.send_to_hour,stop_on_reply:c.stop_on_reply,track_opens:c.track_opens,track_clicks:c.track_clicks,steps:c.steps.map(({copyDirty,...x})=>x)};
 try{const r=c.id?await api("PUT","/api/mail/campaigns/"+c.id,body):await api("POST","/api/mail/campaigns",body);c.id=r.id;c.dirty=false;c.stats=r.stats;if(!quiet)toast("Saved");return true}catch(e){toast(e.message||"Couldn't save");return false}}
// every lead in a Lead Group ("__all", "__filter" or a group id); asks the server in the full version
async function groupLeads(v){const f=C.groupFilter(v);return f?C.leadsWhere(f):[]}
async function addRecipients(ids,allC,source){const c=S.camp;if(!c.id&&!(await saveCamp(true)))return;
 try{const r=await api("POST",`/api/mail/campaigns/${c.id}/enroll`,{lead_ids:ids,all_contacts:allC,source:source||null});toast(`Added ${r.added}${r.skipped?`, skipped ${r.skipped} (already in or on the do-not-email list)`:""}${r.no_email?`, ${r.no_email} lead${r.no_email>1?"s have":" has"} no email`:""}`);await loadCamp(c.id)}catch(e){toast(e.message||"Couldn't add")}}

/* ---------- send history (#email/campaigns/<id>/history) ---------- */
const histId=()=>{const m=location.hash.match(/^#email\/campaigns\/(\d+)\/history/);return m?+m[1]:null};
const pctOf=(a,b)=>b?Math.round(a/b*100)+"%":"–";
function timeSpan(a,b){if(!a)return"";const A=new Date(a),B=new Date(b||a),same=A.toDateString()===B.toDateString();
 const d=A.toLocaleDateString([],{weekday:"short",month:"short",day:"numeric",year:A.getFullYear()===new Date().getFullYear()?undefined:"numeric"}),t=x=>x.toLocaleTimeString([],{hour:"numeric",minute:"2-digit"});
 return B-A<60000?`${d}, ${t(A)}`:same?`${d}, ${t(A)} – ${t(B)}`:`${d}, ${t(A)} – ${full(b)}`}
const grpName=g=>g||"Lead Group not recorded";
async function drawHistory(B,id){S.hist=S.hist&&S.hist.id===id?S.hist:{id,open:null,people:{},q:"",group:null};const H=S.hist;
 if(!H.data)B.innerHTML=`<div class="mute" style="padding:20px">Loading send history…</div>`;
 try{H.data=await api("GET",`/api/mail/campaigns/${id}/history`)}catch(e){B.innerHTML=`<div class="box">Couldn't load the send history. <a href="#email/campaigns">Back to Drips &amp; blasts</a></div>`;return}
 if(histId()!==id)return;const c=H.data,s=c.stats,a=c.account&&acctById(c.account);
 B.innerHTML=`<div class="em-tabs" style="margin:0 0 10px;flex-wrap:wrap"><button class="ghost sm" data-hback="${id}">← Back to campaign</button><h2 style="font-size:22px">${esc(c.name)} <span style="font-weight:400" class="mute">· send history</span></h2><span class="st ${c.status}">${esc(stName(c.status))}</span><span class="sp"></span><button class="ghost sm" data-hrefresh>↻ Refresh</button></div>
 <p class="mute" style="margin:0 0 4px;font-size:14px">${c.kind==="drip"?`Drip · ${c.steps.length} email${c.steps.length===1?"":"s"}`:"Blast"} · sent from ${a?`<b>${esc(a.email)}</b>`:"each lead owner's own mailbox"} · made by ${esc(c.owner||"–")}</p>
 <div class="kp"><div><b>${s.sent}</b><small>sent${s.queued?` · ${s.queued} waiting`:""}</small></div><div><b>${pctOf(s.opened,s.sent)}</b><small>opened (${s.opened})</small></div><div><b>${pctOf(s.clicked,s.sent)}</b><small>clicked (${s.clicked})</small></div><div><b>${s.replied}</b><small>replied</small></div><div><b>${s.unsubscribed}</b><small>unsubscribed</small></div><div><b>${s.bounced}</b><small>bounced</small></div>${s.failed?`<div><b style="color:#ff8c78">${s.failed}</b><small>failed</small></div>`:""}</div>
 <h3 style="margin:18px 0 8px">${c.kind==="drip"?"Emails in the series":"Sends, newest first"}</h3>
 ${c.sends.length?`<div class="scroll"><table class="ctab hist"><thead><tr><th>${c.kind==="drip"?"Email":"Sent"}</th><th>To</th><th>Emails</th><th>Opened</th><th>Clicked</th><th>Replied</th><th>Bounced</th><th>Unsub.</th><th></th></tr></thead><tbody>${c.sends.map(x=>histRow(c,x)).join("")}</tbody></table></div>`:`<p class="mute">Nothing sent yet.</p>`}
 <p class="mute" style="font-size:13px">Opens are estimates: many mail apps block images, and Apple Mail opens everything automatically.${c.kind==="blast"?" A blast that sends again after a break of 2 hours or more shows as a new send.":""}</p>`;
 if(H.open)drawPeople(H.open)}
function histRow(c,x){const H=S.hist,open=H.open===x.key,warn=x.key==="failed";
 const when=x.key==="queued"?"<b>Waiting to send</b>":x.key==="failed"?`<b style="color:#ff8c78">Couldn't send</b>`:c.kind==="drip"?`<b>${esc(x.label)}</b>${x.start?`<br><small class="mute">${esc(timeSpan(x.start,x.end))}</small>`:""}`:`<b>${esc(timeSpan(x.start,x.end))}</b>`;
 const to=x.groups.map(g=>`<button class="chipx camp hgrp" data-hgroup="${esc(x.key)}" data-g="${esc(g.name)}" title="Show only the people from ${esc(grpName(g.name))}">${esc(grpName(g.name))} (${g.count})</button>`).join(" ");
 return `<tr class="hsend${open?" open":""}" data-hsend="${esc(x.key)}" aria-expanded="${open}" tabindex="0"><td>${when}${x.from.length?`<br><small class="mute">from ${esc(x.from.join(", "))}</small>`:""}</td><td>${to}</td><td>${x.count}</td><td>${warn?"":`${x.opened} <small class="mute">${pctOf(x.opened,x.count)}</small>`}</td><td>${warn?"":x.clicked}</td><td>${x.replied}</td><td>${x.bounced}</td><td>${x.unsubscribed}</td><td style="white-space:nowrap"><span class="mute">${open?"▾ Hide":"▸ People"}</span></td></tr>
 ${open?`<tr class="hpeople"><td colspan="9" id="hPeople"><div class="mute">Loading…</div></td></tr>`:""}`}
async function drawPeople(key){const H=S.hist,el=$q("#hPeople");if(!el)return;
 if(!H.people[key]){try{H.people[key]=(await api("GET",`/api/mail/campaigns/${H.id}/history?send=${encodeURIComponent(key)}`)).people}catch(e){el.innerHTML=`<div class="mute">Couldn't load the people.</div>`;return}}
 if(H.open!==key||!el.isConnected)return;
 const groups=[...new Set(H.people[key].map(p=>p.group))];
 el.innerHTML=`<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:4px 0 8px"><input type="search" id="hQ" value="${esc(H.q)}" placeholder="Search name or email…" aria-label="Search people in this send" style="max-width:320px;min-height:38px">
 ${groups.length>1||H.group!==null?`<select id="hGroup" aria-label="Lead Group" style="width:auto;min-height:38px"><option value="__all">Every Lead Group</option>${groups.map(g=>`<option value="${esc(g)}" ${H.group===g?"selected":""}>${esc(grpName(g))}</option>`).join("")}</select>`:""}
 <span class="mute" id="hCount" style="font-size:14px"></span><span class="sp" style="flex:1"></span><button class="ghost sm" data-hcsv>⬇ Export CSV</button></div><div id="hTable"></div>`;
 drawPeopleTable()}
function peopleShown(){const H=S.hist,L=H.people[H.open]||[],q=H.q.toLowerCase();
 return L.filter(p=>(H.group===null||p.group===H.group)&&(!q||(p.name+" "+p.email+" "+(leadName(p.lead_id)||"")).toLowerCase().includes(q)))}
function drawPeopleTable(){const el=$q("#hTable");if(!el)return;const L=peopleShown(),max=1000,stCls=s=>s==="active"?"running":s==="done"||s==="replied"?"done":s==="skipped"||s==="stopped"?"draft":"cancelled";
 $q("#hCount").textContent=`${L.length.toLocaleString()} ${L.length===1?"person":"people"}${L.length>max?` · showing the first ${max}, search to narrow it down`:""}`;
 el.innerHTML=L.length?`<div class="scroll" style="max-height:560px;overflow:auto"><table class="ctab"><thead><tr><th>Lead</th><th>Email</th><th>Lead Group</th><th>Sent</th><th>Opens</th><th>Clicks</th><th>Status</th></tr></thead><tbody>${L.slice(0,max).map(p=>`<tr><td>${p.lead_id?`<a href="${C.leadHref(p.lead_id)}" style="color:var(--ink)">${esc(leadName(p.lead_id)||p.name||p.email)}</a>`:esc(p.name)}</td><td>${esc(p.email)}</td><td>${p.group?esc(p.group):`<small class="mute">not recorded</small>`}</td><td>${p.sent_at?esc(full(p.sent_at)):`<small class="mute">not sent</small>`}${p.from?`<br><small class="mute">from ${esc(p.from)}</small>`:""}</td><td>${p.opens||""}</td><td>${p.clicks||""}</td><td><span class="st ${stCls(p.status)}">${esc(p.status==="done"?"finished":p.status)}</span>${p.note&&p.note!==p.status?`<br><small class="mute">${esc(p.note)}</small>`:""}</td></tr>`).join("")}</tbody></table></div>`:`<p class="mute">No one matches.</p>`}
function histCsv(){const H=S.hist,L=peopleShown(),q=v=>`"${String(v??"").replace(/"/g,'""')}"`;
 const rows=[["Lead","Email","Lead Group","Sent","From","Opens","Clicks","Status","Note"],...L.map(p=>[leadName(p.lead_id)||p.name,p.email,p.group,p.sent_at?new Date(p.sent_at).toLocaleString():"",p.from,p.opens,p.clicks,p.status,p.note])];
 const blob=new Blob([rows.map(r=>r.map(q).join(",")).join("\r\n")],{type:"text/csv"}),u=URL.createObjectURL(blob),x=document.createElement("a");
 const send=(H.data.sends||[]).find(s=>s.key===H.open)||{};x.href=u;x.download=`${H.data.name} - ${send.label||(send.start?new Date(send.start).toLocaleDateString():"send")}.csv`.replace(/[\\/:*?"<>|]/g,"-");document.body.appendChild(x);x.click();x.remove();setTimeout(()=>URL.revokeObjectURL(u),2000)}
function toggleSend(key,group){const H=S.hist;if(!H)return;
 if(group!==undefined){H.open=key;H.group=group;H.q=""}else if(H.open===key){H.open=null}else{H.open=key;H.group=null;H.q=""}
 $$("tr.hsend").forEach(r=>{const on=r.dataset.hsend===H.open;r.classList.toggle("open",on);r.setAttribute("aria-expanded",on);const t=r.lastElementChild.firstElementChild;if(t)t.textContent=on?"▾ Hide":"▸ People"});
 $$("tr.hpeople").forEach(r=>r.remove());if(!H.open)return;
 const row=$$("tr.hsend").find(r=>r.dataset.hsend===H.open);if(row){row.insertAdjacentHTML("afterend",`<tr class="hpeople"><td colspan="9" id="hPeople"><div class="mute">Loading…</div></td></tr>`);drawPeople(H.open)}}
document.addEventListener("click",e=>{const t=e.target;if(!t.closest||!histId())return;let x;
 if(x=t.closest("[data-hgroup]")){e.stopPropagation();toggleSend(x.dataset.hgroup,x.dataset.g);return}
 if(x=t.closest("[data-hsend]")){if(t.closest("a"))return;toggleSend(x.dataset.hsend);return}
 if(t.closest("[data-hcsv]")){histCsv();return}
 if(t.closest("[data-hrefresh]")){if(S.hist)S.hist.people={};drawHistory($q("#em-body"),histId());return}
 if(x=t.closest("[data-hback]")){const id=+x.dataset.hback;location.hash="#email/campaigns";if(!S.camp||S.camp.id!==id)loadCamp(id);return}},true);
document.addEventListener("keydown",e=>{const r=e.target.closest&&e.target.closest("tr[data-hsend]");if(r&&(e.key==="Enter"||e.key===" ")){e.preventDefault();toggleSend(r.dataset.hsend)}});
document.addEventListener("input",e=>{const t=e.target;if(!S.hist)return;
 if(t.id==="hQ"){S.hist.q=t.value.trim();clearTimeout(S.hqT);S.hqT=setTimeout(drawPeopleTable,150);return}
 if(t.id==="hGroup"){S.hist.group=t.value==="__all"?null:t.value;drawPeopleTable()}});
// Going to or from a history page: the Email screen stays mounted, so draw the right page here.
window.addEventListener("hashchange",()=>setTimeout(()=>{if(C.view!=="email"||sub()!=="campaigns"||!$q("#em-root"))return;const h=histId();
 if(h||S.wasHist){S.wasHist=!!h;if(!h)S.hist=null;drawCampaigns($q("#em-body"))}},0));

/* ---------- accounts & settings ---------- */
async function drawAccounts(B){await loadMeta();const M=S.meta,A=M.accounts||[];
 B.innerHTML=`<div class="em-tabs" style="margin:0 0 10px"><h2 style="font-size:22px">Email accounts</h2><span class="sp"></span><button class="pri" data-aadd>+ Add an account</button></div>
 <div id="accForm"></div>
 ${A.length?A.map(a=>`<div class="acct"><div class="ah"><b>${esc(a.label||a.email)}</b><span class="chipx">${esc((M.presets[a.provider]||{}).label||a.provider)}</span>${a.shared?`<span class="chipx camp">Everyone can send</span>`:""}${(a.share_team_names||[]).length||(a.share_users||[]).length?`<span class="chipx camp" title="Shared mailbox">Shared: ${esc([...(a.share_team_names||[]),...((a.share_users||[]).length?[(a.share_users.length)+" "+(a.share_users.length===1?"person":"people")]:[])].join(", "))}</span>`:""}${a.mine?"":`<span class="mute" style="font-size:13px">owned by ${esc(a.owner)}</span>`}<span style="flex:1"></span>${a.mine||M.isAdmin?`<button class="ghost sm" data-atest="${a.id}">Test connection</button>${a.can_receive?`<button class="ghost sm" data-async="${a.id}">Check mail now</button>`:""}<button class="ghost sm" data-aedit="${a.id}">Edit</button><button class="ghost sm" data-emadel="${a.id}">Remove</button>`:""}</div>
 <div class="mute" style="font-size:14px">${esc(a.email)} · sent ${a.sent_today} of ${a.daily_limit} today${a.can_receive?` · ${a.last_sync?"last checked "+esc(full(a.last_sync)):"not checked yet"}`:" · sending only"}</div>${a.last_error?`<div style="color:#ff8c78;font-size:14px">⚠ ${esc(a.last_error)}</div>`:""}</div>`).join(""):`<p class="mute">No accounts yet. Add one to start sending and receiving.</p>`}
 <h2 style="font-size:22px;margin:26px 0 10px" id="signatures">Signatures</h2><div class="box"><p class="mute" style="margin-top:0;font-size:14px">Each address you send from has its own signature. It goes on emails you write from that address, and on blasts and drips where the <b>Signature</b> is set to the sender's signature.${M.isAdmin?" As an admin you can set them for every user and each of their addresses.":""}</p><div id="sigList" class="mute">Loading…</div></div>
 <h2 style="font-size:22px;margin:26px 0 10px" id="snippets">Saved signatures &amp; footers</h2><div class="box"><p class="mute" style="margin-top:0;font-size:14px">Pick these for each email in blasts and drips, or insert them while editing an email, so the same template can go out for different people, DBAs or brands. Merge fields like {{user.first_name}} are filled in for whoever it sends from. Your company name, mailing address and unsubscribe link are always added below them.</p>${M.canWrite?`<div style="display:flex;gap:8px;margin-bottom:10px;flex-wrap:wrap"><button data-snnew="signature">+ New signature</button><button data-snnew="footer">+ New footer</button></div>`:""}<div id="snEdit"></div><div id="snList" class="mute">Loading…</div></div>
 ${M.isAdmin?`<h2 style="font-size:22px;margin:26px 0 10px">Team email settings</h2><div class="box grid2"><label>Company name<input id="msCo" value="${esc(M.settings.company)}"></label><label class="full">Mailing address <small class="mute">(required on bulk email by CAN-SPAM in the US and CASL in Canada)</small><textarea id="msAddr" rows="2">${esc(M.settings.mailing_address)}</textarea></label><label class="full">Extra footer for bulk email (HTML, optional)<textarea id="msFoot" rows="2">${esc(M.settings.footer_html)}</textarea></label><div><button class="pri" data-msave>Save settings</button></div></div>`:""}
 <h2 style="font-size:22px;margin:26px 0 10px">Do-not-email list</h2><div class="box"><p class="mute" style="margin-top:0;font-size:14px">People who unsubscribed or bounced. Drips and blasts skip them. One-to-one emails still go through.</p>${M.canBlast?`<div style="display:flex;gap:8px;margin-bottom:10px"><input id="spAdd" placeholder="email@company.com, another@…"><button data-spadd>Add</button></div>`:""}<div id="spList" class="mute">Loading…</div></div>`;
 drawSigs();drawSnips();
 api("GET","/api/mail/suppressions").then(L=>{const el=$q("#spList");if(el)el.innerHTML=L.length?`<div class="scroll" style="max-height:300px;overflow:auto"><table class="ctab"><tbody>${L.map(s=>`<tr><td>${esc(s.email)}</td><td>${esc(s.reason)}</td><td class="mute">${esc(fmt(s.at))}</td><td>${M.canBlast?`<button class="ghost sm" data-sprm="${esc(s.email)}">Remove</button>`:""}</td></tr>`).join("")}</tbody></table></div>`:"Nobody yet."}).catch(()=>{});
 if(S.accEdit)drawAccForm()}
async function drawSigs(){const el=$q("#sigList");if(!el)return;let L;try{L=await api("GET","/api/mail/signatures")}catch(e){el.textContent="Couldn't load signatures.";return}
 if(!el.isConnected)return;el.classList.remove("mute");if(!L.length){el.innerHTML=`<p class="mute">No email addresses yet. Add an account above first.</p>`;return}
 const admin=S.meta&&S.meta.isAdmin,owners=[...new Set(L.map(a=>a.owner))];
 el.innerHTML=owners.map(o=>`${admin&&owners.length>1?`<h3 style="margin:14px 0 4px;font-size:16px">${esc(o)}</h3>`:""}${L.filter(a=>a.owner===o).map(a=>`<div class="sigrow"><div><b>${esc(a.email)}</b>${a.label?`<br><small class="mute">${esc(a.label)}</small>`:""}${a.from_name?`<br><small class="mute">Sends as ${esc(a.from_name)}</small>`:""}${a.provider==="mailgun"?`<br><small class="mute">Mailgun (bulk)</small>`:""}</div><div class="ed" contenteditable="${S.meta&&S.meta.canWrite?"true":"false"}" role="textbox" aria-multiline="true" aria-label="Signature for ${esc(a.email)}" data-siged="${a.id}">${a.signature||""}</div><div style="display:grid;gap:6px"><button class="pri sm" data-sigsave="${a.id}">Save</button><button class="ghost sm" data-sigcopy="${a.id}" title="Use this signature on another of ${esc(o)}'s addresses">Copy to…</button></div></div>`).join("")}`).join("");
 S.sigs=L;
 // Opened from Admin > Signatures: jump straight to this section.
 try{if(sessionStorage.getItem("crmninja.goSig")){sessionStorage.removeItem("crmninja.goSig");$q("#signatures").scrollIntoView({behavior:"smooth",block:"start"})}}catch(e){}}
async function drawSnips(force){const el=$q("#snList");if(!el)return;const L=await loadSnips(force);if(!el.isConnected)return;el.classList.remove("mute");
 const row=n=>`<div class="sigrow"><div><b>${esc(n.name)}</b><br><small class="mute">${n.kind==="footer"?"Footer":"Signature"} · ${n.shared?"Team":"Only me"}${n.owner&&!n.mine?" · "+esc(n.owner):""}</small></div><div class="ed" style="max-height:160px;overflow:auto;pointer-events:none" aria-label="${esc(n.name)}">${n.html||'<span class="mute">Empty</span>'}</div><div style="display:grid;gap:6px">${n.can_edit?`<button class="ghost sm" data-snedit="${n.id}">Edit</button><button class="ghost sm" data-sndel="${n.id}">Delete</button>`:""}</div></div>`;
 const sig=L.filter(n=>n.kind==="signature"),ft=L.filter(n=>n.kind==="footer");
 el.innerHTML=L.length?`${sig.length?`<h3 style="margin:10px 0 4px;font-size:16px">Signatures</h3>${sig.map(row).join("")}`:""}${ft.length?`<h3 style="margin:14px 0 4px;font-size:16px">Footers</h3>${ft.map(row).join("")}`:""}`:`<p class="mute">None yet.</p>`;
 try{if(sessionStorage.getItem("crmninja.goSnip")){sessionStorage.removeItem("crmninja.goSnip");$q("#snippets").scrollIntoView({behavior:"smooth",block:"start"})}}catch(e){}}
function readSn(){const e=S.snEdit;if(!e)return;const n=$q("#snName");if(n)e.name=n.value;const sh=$q("#snShared");if(sh)e.shared=sh.value==="team";
 if(e.code){const c=$q("#snCode");if(c)e.html=c.value}else{const d=$q("#snEd");if(d)e.html=d.innerHTML}}
function drawSnEdit(){const el=$q("#snEdit");if(!el)return;const e=S.snEdit;if(!e){el.innerHTML="";return}const what=e.kind==="footer"?"footer":"signature";
 el.innerHTML=`<div class="box" style="margin-bottom:14px;display:grid;gap:10px;background:var(--bg)"><h3>${e.id?"Edit "+what:"New "+what}</h3>
 <div class="grid2"><label>Name<input id="snName" value="${esc(e.name||"")}" placeholder="${e.kind==="footer"?"e.g. Biller Bolt footer":"e.g. Biller Bolt signature"}"></label><label>Who can use it<select id="snShared"><option value="team" ${e.shared!==false?"selected":""}>Team</option><option value="me" ${e.shared===false?"selected":""}>Only me</option></select></label></div>
 <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">${e.code?"":toolbar("n")}<span class="sp" style="flex:1"></span><div class="seg" role="group" aria-label="Editor mode"><button data-sncode="0" aria-pressed="${!e.code}">Editor</button><button data-sncode="1" aria-pressed="${!!e.code}">HTML code</button></div></div>
 ${e.code?`<textarea id="snCode" rows="10" style="font-family:ui-monospace,Consolas,monospace;font-size:13px" aria-label="HTML code">${esc(e.html||"")}</textarea>`:`<div class="ed" id="snEd" contenteditable="true" role="textbox" aria-multiline="true" aria-label="${what}" style="min-height:120px;max-height:360px">${e.html||""}</div>`}
 <div style="display:flex;gap:8px"><button class="pri" data-snsave>Save</button><button class="ghost" data-sncancel>Cancel</button>${e.id?`<span style="flex:1"></span><button class="ghost" data-sndel="${e.id}">Delete</button>`:""}</div></div>`}
function drawAccForm(){const el=$q("#accForm");if(!el)return;const a=S.accEdit;if(!a){el.innerHTML="";return}
 if(S.meta.isAdmin&&!S.teams){S.teams=[];api("GET","/api/admin/users").then(r=>{S.teams=(r&&r.teams)||[];drawAccForm()}).catch(()=>{})}const P=S.meta.presets,p=a.provider,isMg=p==="mailgun",isNew=!a.id;
 const help={gmail:`<b>Gmail / Google Workspace:</b> turn on 2-Step Verification, then make an <a href="https://myaccount.google.com/apppasswords" target="_blank" rel="noopener">app password</a> and paste it below (not your normal password). In Google Workspace, your admin may need to allow it.`,
  microsoft:`<b>Microsoft 365 / Outlook:</b> make an <a href="https://account.microsoft.com/security" target="_blank" rel="noopener">app password</a> (Security → Advanced security options). Your Microsoft 365 admin must turn on "Authenticated SMTP" and IMAP for your mailbox. Some company tenants block this. If so, tell me and I'll add Microsoft sign-in.`,
  other:`<b>Other mail hosts</b> (GoDaddy, Zoho, cPanel, Namecheap…): find the IMAP and SMTP server names in your host's help pages. Usually IMAP port 993 (SSL) and SMTP port 465 (SSL) or 587 (STARTTLS).`,
  mailgun:`<b>Mailgun</b> is for sending blasts and drips at volume. Find your API key in Mailgun → Settings → API Keys, and use a domain you've verified in Mailgun. Replies go to the "Reply-to" address you set here, so use your real mailbox.`}[p];
 el.innerHTML=`<div class="box" style="margin-bottom:14px;display:grid;gap:12px"><h3>${isNew?"Add an email account":"Edit "+esc(a.email)}</h3>
 ${isNew?`<div class="prov">${Object.entries(P).map(([k,v])=>`<button data-aprov="${k}" aria-pressed="${p===k}">${esc(v.label)}<small>${k==="mailgun"?"Bulk sending":k==="other"?"Any host":"Send + receive"}</small></button>`).join("")}</div>`:""}
 <div class="help">${help}</div>
 <div class="grid2"><label>Email address<input id="aEmail" type="email" value="${esc(a.email||"")}" autocomplete="off"></label><label>Your name (shown to recipients)<input id="aName" value="${esc(a.from_name||C.meInfo&&C.meInfo.name||"")}"></label>
 ${isMg?`<label>Mailgun sending domain<input id="aMgDom" value="${esc(a.mailgun_domain||"")}" placeholder="mg.yourcompany.com"></label><label>Region<select id="aMgReg"><option value="us" ${a.mailgun_region!=="eu"?"selected":""}>US</option><option value="eu" ${a.mailgun_region==="eu"?"selected":""}>EU</option></select></label><label>Mailgun API key<input id="aSecret" type="password" autocomplete="new-password" placeholder="${a.has_secret?"Saved. Type to replace.":""}"></label><label>Reply-to address<input id="aReply" type="email" value="${esc(a.reply_to||"")}" placeholder="you@yourcompany.com"></label>`:
 `<label>${p==="gmail"||p==="microsoft"?"App password":"Password"}<input id="aSecret" type="password" autocomplete="new-password" placeholder="${a.has_secret?"Saved. Type to replace.":""}"></label><label>Username <small class="mute">(usually your email)</small><input id="aUser" value="${esc(a.username||"")}" placeholder="${esc(a.email||"")}"></label>
 ${p==="other"||!isNew?`<label>Incoming (IMAP) server<input id="aImap" value="${esc(a.imap_host||"")}" placeholder="imap.yourhost.com"></label><label>IMAP port<input id="aImapP" type="number" value="${a.imap_port||993}"></label><label>Outgoing (SMTP) server<input id="aSmtp" value="${esc(a.smtp_host||"")}" placeholder="smtp.yourhost.com"></label><label>SMTP port & security<span style="display:flex;gap:6px"><input id="aSmtpP" type="number" value="${a.smtp_port||465}" style="width:100px"><select id="aSec">${[["ssl","SSL"],["starttls","STARTTLS"],["none","None"]].map(([k,n])=>`<option value="${k}" ${a.smtp_security===k?"selected":""}>${n}</option>`).join("")}</select></span></label><label>Sending (SMTP) username <small class="mute">(only if different, e.g. adam@mb.billerbolt.com)</small><input id="aSUser" value="${esc(a.smtp_username||"")}" placeholder="Same as above"></label><label>Sending (SMTP) password <small class="mute">(only if different)</small><input id="aSSecret" type="password" autocomplete="new-password" placeholder="${a.has_smtp_secret?"Saved. Type to replace.":"Same as above"}"></label><label>Sent folder name<input id="aSent" value="${esc(a.sent_folder||"Sent")}"></label>`:""}<label class="full" style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="aTls" ${a.tls_skip_verify?"checked":""}> My mail server uses its own (self-signed) certificate <small class="mute">Only tick this for your own company mail server. It turns off the check that proves you're talking to the real server.</small></label>`}
 <label>Label (optional)<input id="aLabel" value="${esc(a.label||"")}" placeholder="e.g. Sales inbox"></label><label>Most emails per day<input id="aLimit" type="number" min="1" value="${a.daily_limit||(isMg?5000:400)}"><small class="mute">Gmail ~2,000 · Microsoft ~10,000 · keep new domains low</small></label>
 ${S.meta.isAdmin?`<div class="full" style="display:grid;gap:6px;border:1px solid var(--line);border-radius:12px;padding:10px 12px"><b>Who can use this mailbox</b><span class="mute" style="font-size:13px">For shared mailboxes like marketing@, accounting@ or service@. People and teams picked here see its mail in their Inbox and can send from it. "Everyone" lets the whole team send from it.</span>
  <label class="cb" style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="aShared" ${a.shared?"checked":""}> Everyone can send from it (drips, blasts and one-to-one)</label>
  ${(S.teams||[]).length?`<div><span class="mute" style="font-size:13px">Teams</span><div style="display:flex;flex-wrap:wrap;gap:4px 14px">${S.teams.map(t=>`<label class="cb" style="display:flex;gap:6px;align-items:center"><input type="checkbox" data-ateam="${t.id}" ${(a.share_teams||[]).includes(t.id)?"checked":""}> ${esc(t.name)}</label>`).join("")}</div></div>`:""}
  <div><span class="mute" style="font-size:13px">People</span><div style="display:flex;flex-wrap:wrap;gap:4px 14px">${(C.users||[]).filter(x=>String(x.id)!==String(C.me)).map(x=>`<label class="cb" style="display:flex;gap:6px;align-items:center"><input type="checkbox" data-auser="${esc(x.id)}" ${(a.share_users||[]).includes(String(x.id))?"checked":""}> ${esc(x.name)}</label>`).join("")||`<span class="mute">No other users yet.</span>`}</div></div></div>`:""}</div>
 <label>Signature<div class="ed" id="aSig" contenteditable="true" style="min-height:90px;max-height:240px">${a.signature||""}</div></label>
 <div style="display:flex;gap:8px;flex-wrap:wrap"><button class="pri" data-asave>${isNew?"Save and test":"Save"}</button><button class="ghost" data-acancel>Cancel</button></div></div>`}
async function saveAcc(){const a=S.accEdit,v=id=>{const e=$q(id);return e?e.value.trim():undefined};
 const d={provider:a.provider,email:v("#aEmail"),from_name:v("#aName"),label:v("#aLabel"),daily_limit:+v("#aLimit")||400,signature:$q("#aSig").innerHTML};
 const s=v("#aSecret");if(s)d.secret=s;
 if(a.provider==="mailgun"){d.mailgun_domain=v("#aMgDom");d.mailgun_region=v("#aMgReg");d.reply_to=v("#aReply")}
 else{d.username=v("#aUser")||d.email;if($q("#aImap")){d.imap_host=v("#aImap");d.imap_port=+v("#aImapP");d.smtp_host=v("#aSmtp");d.smtp_port=+v("#aSmtpP");d.smtp_security=v("#aSec");d.sent_folder=v("#aSent")}}
 if($q("#aShared")){d.shared=$q("#aShared").checked;d.share_users=$$("[data-auser]").filter(x=>x.checked).map(x=>x.dataset.auser);d.share_teams=$$("[data-ateam]").filter(x=>x.checked).map(x=>+x.dataset.ateam)}if($q("#aTls"))d.tls_skip_verify=$q("#aTls").checked;if($q("#aSUser")){d.smtp_username=v("#aSUser");const ss=v("#aSSecret");if(ss)d.smtp_secret=ss}
 if(!a.id&&!s){toast(a.provider==="mailgun"?"Paste the Mailgun API key":"Type the password");$q("#aSecret").focus();return}
 try{const r=a.id?await api("PUT","/api/mail/accounts/"+a.id,d):await api("POST","/api/mail/accounts",d);S.accEdit=null;toast("Saved. Testing…");
  const t=await api("POST",`/api/mail/accounts/${r.id}/test`);toast(t.ok?"✓ "+t.message:"⚠ "+t.message);
  if(t.ok&&r.can_receive)api("POST",`/api/mail/accounts/${r.id}/sync`).then(x=>{toast("Mail check: "+x.message);loadMeta()}).catch(()=>{});
  drawAccounts($q("#em-body"))}catch(e){toast(e.message||"Couldn't save")}}

/* ---------- events ---------- */
document.addEventListener("click",async e=>{const t=e.target;
 if(!t.closest("#em-menu")&&!t.closest("[data-esnooze],[data-elink],[data-csched]"))closeMenu();
 const g=s=>t.closest(s);let x;
 if(x=g("[data-sigsave]")){const id=+x.dataset.sigsave,ed=$q(`[data-siged="${id}"]`);x.disabled=true;
  try{const r=await api("PUT","/api/mail/signatures/"+id,{signature:ed.innerHTML.trim()});const a=acctById(id);if(a)a.signature=r.signature;const m=(S.sigs||[]).find(z=>z.id===id);if(m)m.signature=r.signature;toast("Signature saved for "+r.email)}catch(e){toast(e.message||"Couldn't save")}x.disabled=false;return}
 if(x=g("[data-sigcopy]")){const id=+x.dataset.sigcopy,src=(S.sigs||[]).find(z=>z.id===id);if(!src)return;const ed=$q(`[data-siged="${id}"]`),others=(S.sigs||[]).filter(z=>z.owner_id===src.owner_id&&z.id!==id);
  if(!others.length){toast("No other addresses for "+src.owner);return}
  menu(x,others.map(o=>({label:"Copy to "+o.email,run:()=>{const t2=$q(`[data-siged="${o.id}"]`);if(t2){t2.innerHTML=ed.innerHTML;t2.focus();toast("Copied. Press Save on "+o.email+" to keep it.")}}})));return}
 if(x=g("[data-sins]")){e.preventDefault();insMenu(x);return}
 if(g("[data-gosnip]")){try{sessionStorage.setItem("crmninja.goSnip","1")}catch(z){}if(location.hash==="#email/accounts")drawAccounts($q("#em-body"));return}
 if(x=g("[data-snnew]")){S.snEdit={kind:x.dataset.snnew,name:"",html:"",shared:true,code:false};drawSnEdit();$q("#snName").focus();return}
 if(x=g("[data-snedit]")){const n=(S.snips||[]).find(z=>z.id===+x.dataset.snedit);if(!n)return;S.snEdit={...n,code:false};drawSnEdit();$q("#snEdit").scrollIntoView({behavior:"smooth",block:"nearest"});return}
 if(g("[data-sncancel]")){S.snEdit=null;drawSnEdit();return}
 if(x=g("[data-sncode]")){readSn();S.snEdit.code=x.dataset.sncode==="1";drawSnEdit();return}
 if(g("[data-snsave]")){readSn();const n=S.snEdit;if(!n.name.trim()){toast("Give it a name");$q("#snName").focus();return}
  try{const body={kind:n.kind,name:n.name.trim(),html:(n.html||"").trim(),shared:n.shared!==false};const r=n.id?await api("PUT","/api/mail/snippets/"+n.id,body):await api("POST","/api/mail/snippets",body);
   S.snips=(S.snips||[]).filter(z=>z.id!==r.id).concat(r);S.pvCache={};S.snEdit=null;drawSnEdit();drawSnips(true);toast("Saved "+r.name)}catch(z){toast(z.message||"Couldn't save")}return}
 if(x=g("[data-sndel]")){const n=(S.snips||[]).find(z=>z.id===+x.dataset.sndel);if(!n||!confirm(`Delete "${n.name}"? Emails set to use it go back to the ${n.kind==="footer"?"team footer":"sender's own signature"}.`))return;
  try{await api("DELETE","/api/mail/snippets/"+n.id);S.snips=S.snips.filter(z=>z.id!==n.id);S.pvCache={};if(S.snEdit&&S.snEdit.id===n.id)S.snEdit=null;drawSnEdit();drawSnips(true);toast("Deleted")}catch(z){toast(z.message||"Couldn't delete")}return}
 if(g("[data-ecompose]")){compose();return}
 // compose window
 if(g("[data-cclose]")){const ed=$q("#cEd");if(ed&&ed.textContent.trim().length>20&&!CP.id&&!confirm("Discard this email?"))return;closeCompose();return}
 if(g("[data-cmin]")){$q("#em-comp").classList.toggle("min");return}
 if(g("[data-cmax]")){$q("#em-comp").classList.toggle("max");return}
 if(g("[data-ccc]")){$q("#cCcRow").style.display="grid";$q("#cBccRow").style.display="grid";$q("#cCc").focus();return}
 if(g("[data-csend]")){sendCompose("send");return}
 if(g("[data-cdraft]")){sendCompose("draft");return}
 if(x=g("[data-csched]")){pickTime(x,"Send at",d=>sendCompose("send",d.toISOString()));return}
 if(x=g("[data-cmd]")){e.preventDefault();const cmd=x.dataset.cmd;let arg=null;if(cmd==="createLink"){arg=prompt("Link address (https://…)","https://");if(!arg)return}if(cmd==="insertImage"){arg=prompt("Image web address (https://…)","https://");if(!arg)return}document.execCommand(cmd,false,arg);const ed=document.activeElement&&document.activeElement.closest("[data-bedit],[data-sed]");if(ed)ed.dispatchEvent(new Event("input",{bubbles:true}));return}
 // inbox
 if(x=g("[data-efolder]")){S.folder=x.dataset.efolder;S.key=null;S.offset=0;S.listSig="";drawSide();S.threads=[];drawList();drawReader();refreshList(true);return}
 if(x=g("[data-eacct]")){S.account=x.dataset.eacct;S.key=null;S.offset=0;S.listSig="";drawSide();refreshList(true);drawReader();return}
 if(x=g("[data-estar]")){e.stopPropagation();const k=x.dataset.estar,th=S.threads.find(z=>z.key===k);await api("PATCH","/api/mail/thread?key="+encodeURIComponent(k),{key:k,starred:!th.starred});th.starred=!th.starred;drawList();if(S.key===k)openThread(k);return}
 if(g("[data-emore]")){S.offset+=100;await loadThreads();drawList();return}
 if(x=g("[data-ekey]")){$$(".em-row").forEach(r=>r.setAttribute("aria-selected",r===x));const T=S.threads.find(z=>z.key===x.dataset.ekey);if(T&&T.folder==="draft"&&T.count===1){openDraft(T.id);return}if(LAY.pane==="off"){S.key=x.dataset.ekey;popOut(x.dataset.ekey);return}openThread(x.dataset.ekey);return}
 if(x=g("[data-epop]")){popOut(x.dataset.epop);return}
 if(x=g("[data-elayout]")){layoutMenu(x);return}
 if(g("[data-esync]")){const A=(S.meta.accounts||[]).filter(a=>a.readable&&a.can_receive);toast("Checking mail…");let n=0,err="";for(const a of A){try{const r=await api("POST",`/api/mail/accounts/${a.id}/sync`);n+=r.new||0;if(!r.ok)err=r.message}catch(z){}}toast(err?"⚠ "+err:n?`${n} new message${n>1?"s":""}`:"No new mail");await loadMeta();drawSide();refreshList(true);return}
 if(x=g("[data-etoggle]")){const id=+x.dataset.etoggle,m=S.thread.find(z=>z.id===id),art=x.closest(".em-msg");if(!m)return;if($q("iframe",art)){$q("iframe",art).remove();art.insertAdjacentHTML("beforeend",`<div class="snip">${esc(m.snippet)}</div>`)}else{art.outerHTML=msgHTML(m,true);fillFrame(m)}return}
 if(x=g("[data-ereply]")){reply(x.dataset.ereply);return}
 if(x=g("[data-emove]")){threadAct({folder:x.dataset.emove},x.dataset.emove==="archive"?"Archived":x.dataset.emove==="trash"?"Moved to Trash":"Moved to Inbox");return}
 if(g("[data-estarthread]")){const st=S.thread.some(m=>m.starred);threadAct({starred:!st},st?"Unstarred":"Starred");return}
 if(g("[data-eunread]")){threadAct({read:false},"Marked unread");return}
 if(x=g("[data-esnooze]")){pickTime(x,"Snooze until",d=>threadAct({snoozed_until:d.toISOString(),folder:"inbox"},"Snoozed until "+full(d)));return}
 if(x=g("[data-elink]")){pickLead(x,id=>threadAct({lead_id:id},id?"Linked to "+leadName(id):"Unlinked"));return}
 if(x=g("[data-esendnow]")){try{await api("POST","/api/mail/send",{...(await draftBody(+x.dataset.esendnow)),schedule_at:null});toast("Sent")}catch(z){toast(z.message)}S.key=null;refreshList(true);drawReader();return}
 if(x=g("[data-eedit]")){openDraft(+x.dataset.eedit);return}
 if(x=g("[data-erevok]")){try{await api("POST","/api/mail/review",{action:"approve",ids:[+x.dataset.erevok]});toast("Sending");S.key=null;await loadMeta();drawSide();refreshList(true);drawReader()}catch(e){toast(e.message)}return}
 if(x=g("[data-erevdel]")){if(!confirm("Discard this email? It goes to Trash."))return;await api("POST","/api/mail/review",{action:"discard",ids:[+x.dataset.erevdel]});toast("Discarded");S.key=null;await loadMeta();drawSide();refreshList(true);drawReader();return}
 if(x=g("[data-erevall]")){const ids=S.threads.map(t=>t.id).filter(Boolean);if(!confirm(`Send all ${S.threads.length} emails now?`))return;try{const r=await api("POST","/api/mail/review",ids.length?{action:"approve",ids}:{action:"approve",all:true});toast(`Sending ${r.count}`);S.key=null;await loadMeta();drawSide();refreshList(true);drawReader()}catch(e){toast(e.message)}return}
 if(x=g("[data-edel]")){if(!confirm("Delete this email?"))return;await api("DELETE","/api/mail/messages/"+x.dataset.edel);S.key=null;toast("Deleted");refreshList(true);drawReader();return}
 // templates
 if(g("[data-tnew]")){editTemplate({name:"",subject:"",shared:true,design:newDesign()});return}
 if(g("[data-tnewcode]")){S.tpl={name:"",subject:"",shared:true,design:{code:true},html:"",mode:"code",sel:null,pv:"desktop"};drawBuilder($q("#em-body"));return}
 if(g("[data-tstarter]")){starterTemplates();return}
 if(x=g("[data-tview]")){try{localStorage.setItem(tplViewKey(),x.dataset.tview)}catch(z){}$$("[data-tview]").forEach(b=>b.setAttribute("aria-pressed",b===x));drawTplList();return}
 if(x=g("[data-tsort]")){const k=x.dataset.tsort,o=tplSortGet();tplSortSet(k,o.k===k?-o.dir:(k==="updated_at"||k==="created_at"?-1:1));syncTplSortSel();drawTplList();return}
 if(x=g("[data-tlpv]")){e.preventDefault();const id=+x.dataset.tlpv;S.tplOpen.has(id)?S.tplOpen.delete(id):S.tplOpen.add(id);drawTplList();return}
 if(x=g("[data-tedit]")){const T=S.tpls.find(z=>z.id===+x.dataset.tedit);if(T&&T.can_edit)editTemplate(T);return}
 if(x=g("[data-tdup]")){const T=S.tpls.find(z=>z.id===+x.dataset.tdup);await api("POST","/api/mail/templates",{...T,name:T.name+" (copy)",shared:T.shared});S.tpls=null;drawTemplates($q("#em-body"));toast("Duplicated");return}
 if(x=g("[data-emtdel]")){if(!confirm("Delete this template? Campaigns using it will stop working."))return;await api("DELETE","/api/mail/templates/"+x.dataset.emtdel);S.tpls=null;drawTemplates($q("#em-body"));return}
 if(x=g("[data-tuse]")){const T=S.tpls.find(z=>z.id===+x.dataset.tuse);compose({subject:T.subject,html:T.html,files:T.files||[]});return}
 if(g("[data-tback]")){if(S.tpl.dirty&&!confirm("Leave without saving?"))return;S.tpl=null;drawTemplates($q("#em-body"));return}
 if(x=g("[data-tmode]")){const T=S.tpl,m=x.dataset.tmode;visSync();if(T.mode==="code"&&$q("#tCode")){const v=$q("#tCode").value;if(T.design.code)T.html=v;else if(v!==designHTML(T.design)){if(m==="design"){if(!confirm("Your code changes will be lost. Switch to Design?"))return}else{T.design={code:true};T.html=v}}}T.mode=m;drawBuilder($q("#em-body"));return}
 if(g("[data-tredesign]")){if(!confirm("Start a new drag-and-drop layout? The current code is replaced when you save."))return;S.tpl.design=newDesign();S.tpl.mode="design";drawBuilder($q("#em-body"));return}
 if(x=g("[data-tpv]")){S.tpl.pv=x.dataset.tpv;drawWork();return}
 if(g("[data-emtsave]")){saveTpl();return}
 if(g("[data-ttest]")){visSync();const me=(S.meta.accounts.find(a=>a.mine)||{}).email;if(!me){toast("Connect an email account first");return}if(S.tpl.mode==="code"&&$q("#tCode")&&S.tpl.design.code)S.tpl.html=$q("#tCode").value;
  try{await api("POST","/api/mail/send",{to:[me],subject:"[Test] "+($q("#tSubj").value||"Template"),html:tplHTML(),track:false});toast("Test sent to "+me)}catch(z){toast(z.message)}return}
 if(x=g("[data-tadd]")){const T=S.tpl,k=x.dataset.tadd,b={id:Math.random().toString(36).slice(2,9),t:k,d:JSON.parse(JSON.stringify(BLOCKS[k].d))};const i=T.sel?T.design.blocks.findIndex(z=>z.id===T.sel)+1:T.design.blocks.length;T.design.blocks.splice(i||T.design.blocks.length,0,b);T.sel=b.id;T.dirty=true;drawCanvas();drawProps();return}
 if(x=g("[data-brm]")){const T=S.tpl;T.design.blocks=T.design.blocks.filter(b=>b.id!==x.dataset.brm);T.sel=null;T.dirty=true;drawCanvas();drawProps();return}
 if(x=g("[data-bdupe]")){const T=S.tpl,i=T.design.blocks.findIndex(b=>b.id===x.dataset.bdupe),b=JSON.parse(JSON.stringify(T.design.blocks[i]));b.id=Math.random().toString(36).slice(2,9);T.design.blocks.splice(i+1,0,b);T.sel=b.id;T.dirty=true;drawCanvas();drawProps();return}
 if(x=g("[data-bup]")){const bl=S.tpl.design.blocks,i=bl.findIndex(b=>b.id===x.dataset.bup);moveBlock(x.dataset.bup,i-1);return}
 if(x=g("[data-bdown]")){const bl=S.tpl.design.blocks,i=bl.findIndex(b=>b.id===x.dataset.bdown);moveBlock(x.dataset.bdown,i+2);return}
 if(g("[data-tdesel]")){S.tpl.sel=null;drawCanvas();drawProps();return}
 if((x=g("#tCanvas .blk"))&&!g(".bt")){e.preventDefault&&g("a")&&e.preventDefault();if(S.tpl.sel!==x.dataset.bid){S.tpl.sel=x.dataset.bid;$$("#tCanvas .blk").forEach(b=>b.classList.toggle("sel",b===x));drawProps()}return}
 if(g("#tCanvas")&&!g(".blk")&&S.tpl){S.tpl.sel=null;$$("#tCanvas .blk").forEach(b=>b.classList.remove("sel"));drawProps();return}
 // campaigns
 if(g("a[data-hist]"))return;
 if(g("[data-chist]")){readCamp();location.hash=`#email/campaigns/${S.camp.id}/history`;return}
 if(x=g("[data-cnew]")){S.camp=blankCamp(x.dataset.cnew);drawCampaigns($q("#em-body"));return}
 if(x=g("[data-copen]")){e.preventDefault();loadCamp(+x.dataset.copen);return}
 if(g("[data-cback]")){if(S.camp.dirty&&S.camp.can_edit&&!confirm("Leave without saving?"))return;S.camp=null;drawCampaigns($q("#em-body"));return}
 if(g("[data-csave]")){if(await saveCamp())loadCamp(S.camp.id);return}
 if(x=g("[data-sedit]")){readCamp();const i=+x.dataset.sedit,c=S.camp,s=c.steps[i],T=stepTpl(s);if(!T)return;
  if(tplSubj(c,s,i)!==null&&!(s.subject||"").trim())s.subject=T.subject||"";s.copy=true;s.html=T.html||"";c.dirty=true;drawSteps();return}
 if(x=g("[data-srevert]")){if(!confirm("Drop your edits and use the template as it is?"))return;readCamp();const i=+x.dataset.srevert;toTemplate(S.camp,S.camp.steps[i],i);S.camp.dirty=true;drawSteps();return}
 if(x=g("[data-ssavetpl]")){readCamp();S.camp.steps[+x.dataset.ssavetpl].copyDirty=true;if(await saveCamp())loadCamp(S.camp.id);return}
 if(x=g("[data-fcmd]")){e.preventDefault();const f=frameOf(x);if(!f||!f.dataset.ready)return;const cmd=x.dataset.fcmd;let arg=null;if(cmd==="createLink"){arg=prompt("Link address (https://…)","https://");if(!arg)return}
  f.contentWindow.focus();f.contentDocument.execCommand(cmd,false,arg);f.contentDocument.dispatchEvent(new Event("input"));return}
 if(x=g("[data-cmode]")){readCamp();S.camp.send_mode=x.dataset.cmode;S.camp.dirty=true;drawCampEditor($q("#em-body"));return}
 if(g("[data-caddstep]")){readCamp();S.camp.steps.push({wait_days:3,wait_hours:0,subject:"",html:"",template_id:null,same_thread:true,signature:true});S.camp.dirty=true;drawSteps();return}
 if(x=g("[data-srm]")){readCamp();S.camp.steps.splice(+x.dataset.srm,1);S.camp.dirty=true;drawSteps();return}
 if(x=g("[data-emsup]")){readCamp();const i=+x.dataset.emsup,s=S.camp.steps;[s[i-1],s[i]]=[s[i],s[i-1]];S.camp.dirty=true;drawSteps();return}
 if(x=g("[data-spv]")){readCamp();const s=S.camp.steps[+x.dataset.spv],T=s.template_id&&(S.tpls||[]).find(z=>z.id===+s.template_id);const lid=(S.camp.recipients||[]).map(r=>r.lead_id).find(Boolean)||"";
  const r=await api("POST","/api/mail/preview",{html:s.html||(T&&T.html)||"",subject:s.subject||(T&&T.subject)||"",lead_id:lid,account:S.camp.account,bulk:true,...sfBody(s)});
  const w=window.open("","_blank","width=760,height=820");if(w){w.document.write(`<title>${esc(r.subject)}</title><div style="font:15px Arial;padding:10px;background:#eef;border-bottom:1px solid #ccd"><b>Subject:</b> ${esc(r.subject)}${lid?` <small>(filled in for ${esc(leadName(lid))})</small>`:" <small>(sample lead)</small>"}</div>${r.html}`);w.document.close()}else toast("Allow pop-ups to see the preview");return}
 if(g("[data-cadd]")){const v=$q("#cmGroup").value;if(!v){toast("Choose a Lead Group");return}let L;try{L=await groupLeads(v)}catch(err){toast("Couldn't load that Lead Group: "+err.message);return}if(!L.length){toast("That group has no leads");return}
  if(L.length>200&&!confirm(`Add ${L.length} leads?`))return;const sel=$q("#cmGroup"),nm=v==="__all"?"All leads I can see":v==="__filter"?"What the Leads screen was showing":((C.views.find(z=>z.id===v)||{}).name||sel.options[sel.selectedIndex].text);
  await addRecipients(L.map(l=>l.id),$q("#cmAllC").checked,{id:v,name:nm});return}
 if(x=g("[data-cgx]")){const nm=x.dataset.name;if(!confirm(groupRmText(S.camp,nm)))return;
  try{const r=await api("POST",`/api/mail/campaigns/${S.camp.id}/action`,{action:"removegroup",group:x.dataset.cgx,name:nm});
   toast(`Removed ${r.removed.toLocaleString()} from ${nm}${r.kept?` · ${r.kept.toLocaleString()} already emailed kept`:""}`);await loadCamp(S.camp.id,true)}catch(err){toast(err.message||"Couldn't remove")}return}
 if(x=g("[data-emcrm]")){await api("POST",`/api/mail/campaigns/${S.camp.id}/action`,{action:"remove",ids:[+x.dataset.emcrm]});loadCamp(S.camp.id);return}
 if(g("[data-cstart]")){const c=S.camp;if(!(await saveCamp(true)))return;
  const tot=c.stats?c.stats.recipients:0;if(!tot){toast("Add recipients first");return}
  // Only the people who'll actually get it: not anyone who replied, bounced, unsubscribed or was removed.
  const n=c.stats.will_get??tot;if(!n){toast("Nobody on this list can be emailed: they replied, bounced, unsubscribed or were removed.");return}
  const now=campNow(c),later=!now&&c.start_at&&new Date(c.start_at)>new Date();
  if(!now&&c.stop_at&&new Date(c.stop_at)<=new Date()){toast("The stop date has already passed. Change or clear it first.");return}
  if(!now&&c.stop_at&&c.start_at&&new Date(c.stop_at)<=new Date(c.start_at)){toast("The stop date must be after the start.");return}
  const who=`${n} recipient${n>1?"s":""}`+(n<tot?` (${tot-n} left out: ${c.kind==="blast"&&!["running","scheduled","paused"].includes(c.status)?"they bounced, unsubscribed or were removed":"already emailed, or they replied, bounced, unsubscribed or were removed"})`:""),until=!now&&c.stop_at?`, stopping ${full(c.stop_at)}`:"";
  if(!confirm(now?`Send this blast to ${who} now? It goes out right away, without the schedule.`:`${c.kind==="blast"?"Schedule this blast":"Start this drip campaign"} for ${who}${later?", starting "+full(c.start_at):", starting now"}${until}?`))return;
  try{await api("POST",`/api/mail/campaigns/${c.id}/action`,{action:"start"});toast(now?"Blast is sending now.":later?"Scheduled for "+full(c.start_at)+".":c.kind==="blast"?"Blast is sending, up to "+c.per_hour+" an hour in your send hours.":"Campaign started");loadCamp(c.id)}catch(z){toast(z.message)}return}
 if(x=g("[data-caction]")){const a=x.dataset.caction;if(a==="cancel"&&!confirm("Cancel this campaign? Emails not sent yet won't go out."))return;try{await api("POST",`/api/mail/campaigns/${S.camp.id}/action`,{action:a});loadCamp(S.camp.id)}catch(z){toast(z.message)}return}
 if(g("[data-cdel]")){if(!confirm("Delete this campaign and its history?"))return;await api("DELETE","/api/mail/campaigns/"+S.camp.id);S.camp=null;drawCampaigns($q("#em-body"));return}
 // accounts
 if(g("[data-aadd]")){S.accEdit={provider:"gmail",email:"",daily_limit:400};drawAccForm();$q("#accForm").scrollIntoView({behavior:"smooth"});return}
 if(x=g("[data-aprov]")){const em=$q("#aEmail")?.value||"";S.accEdit={provider:x.dataset.aprov,email:em,daily_limit:x.dataset.aprov==="mailgun"?5000:400,...(x.dataset.aprov==="other"?{smtp_port:465,imap_port:993,smtp_security:"ssl"}:{})};drawAccForm();return}
 if(g("[data-acancel]")){S.accEdit=null;drawAccForm();return}
 if(g("[data-asave]")){saveAcc();return}
 if(x=g("[data-aedit]")){S.accEdit={...S.meta.accounts.find(a=>a.id===+x.dataset.aedit)};drawAccForm();$q("#accForm").scrollIntoView({behavior:"smooth"});return}
 if(x=g("[data-emadel]")){if(!confirm("Remove this account? Mail already pulled in stays on your leads."))return;await api("DELETE","/api/mail/accounts/"+x.dataset.emadel);toast("Removed");drawAccounts($q("#em-body"));return}
 if(x=g("[data-atest]")){toast("Testing…");const r=await api("POST",`/api/mail/accounts/${x.dataset.atest}/test`);toast(r.ok?"✓ "+r.message:"⚠ "+r.message);return}
 if(x=g("[data-async]")){toast("Checking mail…");const r=await api("POST",`/api/mail/accounts/${x.dataset.async}/sync`);toast(r.ok?r.message:"⚠ "+r.message);drawAccounts($q("#em-body"));return}
 if(g("[data-msave]")){try{await api("PUT","/api/mail/settings",{company:$q("#msCo").value,mailing_address:$q("#msAddr").value,footer_html:$q("#msFoot").value});toast("Saved");loadMeta()}catch(z){toast(z.message)}return}
 if(g("[data-spadd]")){const L=$q("#spAdd").value.split(/[,;\s]+/).filter(s=>s.includes("@"));if(!L.length)return;await api("POST","/api/mail/suppressions",{emails:L});toast("Added");drawAccounts($q("#em-body"));return}
 if(x=g("[data-sprm]")){await api("DELETE","/api/mail/suppressions",{emails:[x.dataset.sprm]});toast("Removed");drawAccounts($q("#em-body"));return}
});
document.addEventListener("change",async e=>{const t=e.target;
 if(t.matches("[data-cmerge]")&&t.closest("#snEdit")){if(!t.value)return;const tok=`{{${t.value}}}`;t.value="";const c=$q("#snCode"),d=$q("#snEd");
  if(c){const a=c.selectionStart??c.value.length;c.setRangeText(tok,a,c.selectionEnd??a,"end");c.focus()}else if(d){d.focus();document.execCommand("insertText",false,tok)}return}
 if(t.matches("[data-cmerge]")){if(!t.value)return;const tok=`{{${t.value}}}`;const ed=t.closest("#em-comp")?$q("#cEd"):(S.lastEd||null);t.value="";if(ed){ed.focus();document.execCommand("insertText",false,tok);ed.dispatchEvent(new Event("input",{bubbles:true}))}return}
 if(t.matches("[data-tsubjmerge]")){if(!t.value)return;const s=$q("#tSubj");s.value+=`{{${t.value}}}`;S.tpl.subject=s.value;t.value="";S.tpl.dirty=true;return}
 if(t.id==="tShared"&&S.tpl){S.tpl.shared=t.value==="team";S.tpl.dirty=true;return}
 if(t.id==="tPvLead"){S.tpl.pvLead=t.value;drawWork();return}
 if(t.matches("[data-fmerge]")){if(!t.value)return;const f=frameOf(t),tok=`{{${t.value}}}`;t.value="";if(f&&f.dataset.ready){f.contentWindow.focus();f.contentDocument.execCommand("insertText",false,tok);f.contentDocument.dispatchEvent(new Event("input"))}return}
 if(t.matches("[data-stpl]")){readCamp();S.camp.dirty=true;drawSteps();return}
 if(t.matches("[data-ssig],[data-sfoot]")&&S.camp){const i=+(t.dataset.ssig??t.dataset.sfoot),k=t.matches("[data-ssig]")?"ssig":"sfoot";readCamp();S.camp.dirty=true;refreshSF(i);const n=$q(`[data-${k}="${i}"]`);if(n)n.focus();stepPreviews(i);return}
 if(t.id==="cmAcct"&&S.camp){readCamp();S.camp.dirty=true;drawFromInfo();drawSteps();return}
 if(t.id==="cmAcctLock"&&S.camp){readCamp();setPref("blastFrom",t.checked?(S.camp.account||"own"):null);drawFromInfo();toast(t.checked?(S.camp.account?"New blasts will send from "+((acctById(S.camp.account)||{}).email||"this address"):"New blasts will send from each lead owner's own mailbox"):"New blasts go back to each lead owner's own mailbox");return}
 if(t.id==="cmGroup"){const v=t.value;if(!v){$q("#cmGcount").textContent="";return}$q("#cmGcount").textContent="Counting…";let r;for(let k=0;k<2&&!r;k++){if(k)await new Promise(z=>setTimeout(z,1500));r=(await C.groupStats([v]).catch(()=>({})))[v]}if($q("#cmGroup")&&$q("#cmGroup").value===v)$q("#cmGcount").textContent=r?`${r.n.toLocaleString()} lead${r.n===1?"":"s"}, ${r.m.toLocaleString()} with an email`:"Couldn't count this group right now";return}
 if(t.closest("#cmSteps,.grid2")&&S.camp)S.camp.dirty=true;
});
document.addEventListener("input",e=>{const t=e.target;
 if(t.id==="tplQ"){S.tplQ=t.value.trim();drawTplList();return}
 if(t.id==="tplSort"){const [k,d]=t.value.split(":");tplSortSet(k,+d||1);syncTplSortSel();drawTplList();return}
 if(t.id==="em-q"){clearTimeout(S.qt);S.qt=setTimeout(()=>{S.q=t.value.trim();S.key=null;S.offset=0;refreshList(true);drawReader()},250);return}
 if(t.matches("[data-bedit]")){const b=S.tpl.design.blocks.find(z=>z.id===t.dataset.bedit);if(b){const f=t.dataset.bf;b.d[f]=f==="text"?t.innerHTML.replace(/<br>$/,""):t.innerHTML;S.tpl.dirty=true}S.lastEd=t;return}
 if(t.matches("[data-bp]")&&S.tpl){const b=S.tpl.design.blocks.find(z=>z.id===S.tpl.sel);if(b){b.d[t.dataset.bp]=t.type==="checkbox"?t.checked:t.type==="number"?+t.value:t.value;S.tpl.dirty=true;drawCanvas()}return}
 if(t.matches("[data-sp]")&&S.tpl){S.tpl.design.style={...DEF_STYLE,...S.tpl.design.style,[t.dataset.sp]:t.type==="number"?+t.value:t.value};S.tpl.dirty=true;drawCanvas();return}
 if(t.id==="tCode"||t.id==="tSubj"||t.id==="tName"||t.id==="tCat"){if(S.tpl){S.tpl.dirty=true;if(t.id==="tSubj")S.tpl.subject=t.value;if(t.id==="tName")S.tpl.name=t.value;if(t.id==="tCat")S.tpl.category=t.value}return}
 if(t.matches("[data-sed]")){S.lastEd=t;if(S.camp)S.camp.dirty=true;return}
 if(t.matches("[data-ssubj]")&&S.camp){S.camp.dirty=true;const st=t.closest(".step"),i=st?+st.dataset.step:-1;if(st&&S.camp.steps[i].copy)S.camp.steps[i].copyDirty=true;const n=st&&$q("[data-ssubjnote]",st);
  if(n&&t.dataset.tsubj!==undefined)n.textContent=subjNote(t.value,t.dataset.tsubj);
  if(st&&$q("[data-cpv]",st)){clearTimeout(S.spvT);S.spvT=setTimeout(()=>stepPreviews(i),500)}return}
 if(t.closest&&t.closest("#cmSteps,.grid2")&&S.camp&&C.view==="email")S.camp.dirty=true;
});
document.addEventListener("focusin",e=>{const t=e.target;if(t.matches&&t.matches("[data-bedit],[data-sed]"))S.lastEd=t;
 if(t.matches&&t.matches("[data-bedit]")&&S.tpl&&S.tpl.sel!==t.dataset.bedit){S.tpl.sel=t.dataset.bedit;$$("#tCanvas .blk").forEach(b=>b.classList.toggle("sel",b.dataset.bid===t.dataset.bedit));drawProps()}});
// drag and drop in the template builder
let dragB=null;
document.addEventListener("dragstart",e=>{const t=e.target;if(!t.closest)return;const p=t.closest("[data-tadd]"),b=t.closest("#tCanvas .blk");
 if(p){dragB={add:p.dataset.tadd};e.dataTransfer.effectAllowed="copy";e.dataTransfer.setData("text/plain","b")}
 else if(b&&!e.target.closest("[contenteditable]")){dragB={move:b.dataset.bid};e.dataTransfer.effectAllowed="move";e.dataTransfer.setData("text/plain","b")}});
document.addEventListener("dragover",e=>{if(!dragB)return;const cv=e.target.closest&&e.target.closest("#tCanvas");if(!cv)return;e.preventDefault();$$("#tCanvas .blk").forEach(b=>b.classList.remove("drop-before","drop-after"));const b=e.target.closest(".blk");if(b){const r=b.getBoundingClientRect();b.classList.add(e.clientY<r.top+r.height/2?"drop-before":"drop-after")}});
document.addEventListener("drop",e=>{if(!dragB)return;const cv=e.target.closest&&e.target.closest("#tCanvas");if(!cv){dragB=null;return}e.preventDefault();const T=S.tpl,bl=T.design.blocks,b=e.target.closest(".blk");
 let at=bl.length;if(b){const r=b.getBoundingClientRect(),i=bl.findIndex(z=>z.id===b.dataset.bid);at=e.clientY<r.top+r.height/2?i:i+1}
 if(dragB.add){const nb={id:Math.random().toString(36).slice(2,9),t:dragB.add,d:JSON.parse(JSON.stringify(BLOCKS[dragB.add].d))};bl.splice(at,0,nb);T.sel=nb.id;T.dirty=true;drawCanvas();drawProps()}
 else if(dragB.move)moveBlock(dragB.move,at);dragB=null});
document.addEventListener("dragend",()=>{dragB=null;$$("#tCanvas .blk").forEach(b=>b.classList.remove("drop-before","drop-after"))});
// keyboard shortcuts in the inbox
document.addEventListener("keydown",e=>{if(C.view!=="email"||S.tab!=="inbox")return;const t=e.target;if(t.matches("input,textarea,select,[contenteditable],iframe")||e.metaKey||e.ctrlKey||e.altKey||$q("#em-comp:not(.min)")&&t.closest("#em-comp"))return;
 const k=e.key,i=S.threads.findIndex(z=>z.key===S.key);
 if(k==="j"||k==="ArrowDown"&&t.closest(".em-rows")){const n=S.threads[i+1];if(n){openThread(n.key);drawList()}e.preventDefault()}
 else if(k==="k"||k==="ArrowUp"&&t.closest(".em-rows")){const n=S.threads[i-1];if(n){openThread(n.key);drawList()}e.preventDefault()}
 else if(k==="c"){compose();e.preventDefault()}else if(k==="/"){$q("#em-q")?.focus();e.preventDefault()}
 else if(!S.key)return;else if(k==="r")reply("r");else if(k==="a")reply("a");else if(k==="f")reply("f");else if(k==="e")threadAct({folder:"archive"},"Archived");else if(k==="#")threadAct({folder:"trash"},"Moved to Trash");else if(k==="s"){const st=S.thread.some(m=>m.starred);threadAct({starred:!st},st?"Unstarred":"Starred")}else if(k==="u")threadAct({read:false},"Marked unread")});
window.addEventListener("hashchange",()=>setTimeout(()=>{if(C.view!=="email")unmount()},0));

async function draftBody(id){const m=await api("GET","/api/mail/messages/"+id);return{account:m.account,to:m.to,cc:m.cc,bcc:m.bcc,subject:m.subject,html:m.html,lead_id:m.lead_id,draft_id:m.id,track:true}}
async function openDraft(id){const m=await api("GET","/api/mail/messages/"+id);compose({draftId:m.id,account:m.account,to:m.to,cc:m.cc,subject:m.subject,html:m.html,leadId:m.lead_id,files:m.files||[]})}
async function openEmail(id){try{const m=await api("GET","/api/mail/messages/"+id);location.hash="#email";S.tab="inbox";setTimeout(()=>{S.key=m.thread||("m"+m.id);openThread(S.key)},60)}catch(e){toast("Couldn't open that email")}}

/* bulk: from the Leads screen selection */
async function bulk(ids){if(!S.meta)await loadMeta();let camps=[];try{camps=(await api("GET","/api/mail/campaigns")).filter(c=>c.can_edit&&!["cancelled"].includes(c.status))}catch(e){}
 const ov=document.createElement("div");ov.className="ov open";ov.id="emBulk";ov.innerHTML=`<div class="shade" data-bclose></div><div class="modal" role="dialog" aria-label="Email these leads" style="width:min(520px,96vw)"><div class="dhead"><h2>Email ${ids.length} lead${ids.length>1?"s":""}</h2><button class="ghost" data-bclose>Close</button></div>
 <div style="display:grid;gap:10px">${S.meta.canBlast?`<button class="pri" data-bnew="blast">New blast to them</button>`:""}<button ${S.meta.canBlast?'class="ghost"':'class="pri"'} data-bnew="drip">New drip campaign for them</button>${camps.length?`<label>Or add them to<select id="bCamp">${camps.map(c=>`<option value="${c.id}">${esc(c.name)} (${c.kind}, ${c.status})</option>`).join("")}</select></label><button data-badd>Add to that campaign</button>`:""}
 <label style="display:flex;gap:6px;align-items:center"><input type="checkbox" id="bAllC"> Every contact with an email (not just the first)</label>${ids.length<=10?`<button class="ghost" data-bone>Write one email to all of them (Bcc)</button>`:""}</div></div>`;
 document.body.appendChild(ov);
 ov.addEventListener("click",async e=>{const t=e.target,allC=$q("#bAllC",ov).checked;
  if(t.closest("[data-bclose]")){ov.remove();return}
  if(t.closest("[data-bnew]")){ov.remove();S.camp=blankCamp(t.closest("[data-bnew]").dataset.bnew);location.hash="#email/campaigns";setTimeout(async()=>{if(await saveCamp(true))await addRecipients(ids,allC,{id:"__picked",name:"Leads picked on the Leads screen"})},80);return}
  if(t.closest("[data-badd]")){const id=+$q("#bCamp",ov).value;ov.remove();location.hash="#email/campaigns";setTimeout(async()=>{await loadCamp(id);await addRecipients(ids,allC,{id:"__picked",name:"Leads picked on the Leads screen"})},80);return}
  if(t.closest("[data-bone]")){ov.remove();const em=[];for(const l of C.leads.filter(x=>ids.includes(x.id))){const cs=C.contactsOf(l).filter(c=>c.email);(allC?cs:cs.slice(0,1)).forEach(c=>em.push(c.email))}compose({bcc:em,to:[]});setTimeout(()=>{$q("#cBccRow").style.display="grid";$q("#cBcc").value=em.join(", ")},50)}});
}

window.EmailUI={mount,unmount,compose:o=>compose(o),openEmail,bulk,designHTML,openInEditor,groupLeads,get meta(){return S.meta},loadMeta};
})();
