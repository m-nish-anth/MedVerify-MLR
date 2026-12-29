"use strict";
const $ = (s, p=document) => p.querySelector(s);
let preview, timer;
function notify(text, error=false) {
  const n = $("#notice");
  ($("dialog[open]") || document.body).append(n);
  n.textContent = text;
  n.classList.toggle("error", error);
  n.hidden=false;
  clearTimeout(timer);
  timer=setTimeout(()=>n.hidden=true, error ? 9000 : 3200);
}
async function api(path, data, etag, extra={}) {
  const headers={...extra};
  if(data) {
    headers["Content-Type"]="application/json";
    headers["Idempotency-Key"]=crypto.randomUUID();
    headers["X-CSRF-Token"]=$("meta[name=csrf]").content;
    if(etag) headers["If-Match"]=etag;
  }
  const res=await fetch("/v1/"+path, {method:data?"POST":"GET",headers,body:JSON.stringify(data)});
  const result=await res.json();
  if(!res.ok) throw Error(res.status===412 ? "This preview is stale. Cancel and reopen the latest draft." : result.detail || "Request failed");
  return result;
}
function openRun(r) { location.assign("/?run="+encodeURIComponent(r.run_id)); }
async function start(doc,revision,target,kind){
  openRun(await api("runs",{document_id:doc,revision,blocks:[target],kind}));
}
function diff(oldText,newText){
  let start=0, end=0;
  const a=Array.from(oldText), b=Array.from(newText);
  while(start<Math.min(a.length,b.length) && a[start]===b[start]) start++;
  while(end<Math.min(a.length,b.length)-start && a.at(-end-1)===b.at(-end-1)) end++;
  for(const [node,words] of [[$(".old"),a],[$(".new"),b]]){
    const hi=document.createElement("mark");
    hi.textContent=words.slice(start,words.length-end).join("");
    node.replaceChildren(words.slice(0,start).join(""),hi,words.slice(words.length-end).join(""));
  }
}
async function makePreview(change) {
  const w=$("#workspace").dataset;
  preview=await api("patches",{run_id:w.run,target:w.block,revision:+w.revision,...change});
  diff(preview.old_text,preview.new_text);
  $("#impact").textContent=preview.unchanged+" unchanged paragraphs · "+(preview.dependents.length ? "Recheck "+preview.dependents.join(", ") : "No linked paragraphs");
  $("#hashes").textContent=Object.entries(preview.hashes).map(([k,v])=>k+"  "+v).join("\n");
  $("#edit").close();
  $("#preview").showModal();
}
async function action(e) {
  const btn=e.target.closest("button");
  if(!btn || btn.type==="submit" && btn.form) return;
  const w=$("#workspace")?.dataset;
  if(btn.dataset.open) return $("#"+btn.dataset.open).showModal();
  if(btn.hasAttribute("data-close")) return btn.closest("dialog").close();
  btn.disabled=true;
  try{
    if(btn.dataset.atom!==undefined){
      const atom=btn.dataset.atom;
      document.querySelectorAll("[data-atom]").forEach(b=>b.setAttribute("aria-pressed",b===btn));
      document.querySelectorAll("[data-detail]").forEach(d=>d.hidden=d.dataset.detail!==atom);
      const r=await api("runs/"+w.run);
      document.querySelectorAll("[data-evidence]").forEach(d=>d.hidden=!r.atoms[+atom].evidence_ids.includes(d.dataset.evidence));
    }
    switch(btn.id){
      case "resetDemo": await api("session/reset",{}); location.assign("/"); break;
      case "run": await start(w.doc,+w.revision,w.block,w.kind); break;
      case "claim": await api("reviews/"+w.review+"/claim",{}); location.reload(); break;
      case "propose": await makePreview({new_text:(await api("runs/"+w.run)).proposal}); break;
      case "undo": await makePreview({undo_revision:+w.revision-1}); break;
      case "apply": openRun(await api("patches/"+preview.id+"/apply",{confirm:true,old_hash:preview.old_hash},preview.etag));break;
      case "copy": {
        const r=await api("runs/"+w.run);
        const entries=r.evidence.filter(el=>document.querySelector('[data-evidence="'+el.id+'"]:not([hidden])'));
        await navigator.clipboard.writeText(entries.map(el=>[el.quote,el.heading,"["+el.start+", "+el.end+")",r.product+" v"+r.source.version,r.source.url,el.digest].join(" · ")).join("\n"));
        notify("Citation copied");break;
      }
    }
  }finally{btn.disabled=false;}
}
async function submit(form){
  const d=Object.fromEntries(new FormData(form));
  const w=$("#workspace")?.dataset;
  if(form.id==="manual") return makePreview({new_text:d.text});
  if(form.id==="signin") {
    await api("session",undefined,null,{Authorization:"Bearer "+d.token});location.reload();
  }
  if(form.id==="decide"){
    await api("reviews/"+w.review+"/decision",d,w.etag);location.reload();
  }
  if(form.classList.contains("refresh")){
    const result=await api("sources/refresh",d);
    location.assign("/?view=library&stale="+result.stale_count);
  }
  if(form.id==="create"){
    const {body,question,...scope}=d;
    const snapshot=scope.market==="US"&&scope.audience==="HCP"?form.elements.product.selectedOptions[0].dataset.snapshot:undefined;
    const doc=await api("documents",{...scope,synthetic:true,snapshot,blocks:[{id:"p01",text:scope.purpose==="PROMO"?body:question}]});
    if(doc.restricted){form.reset();$("#intake").close();notify("Routed to safety desk · "+doc.reference);return;}
    await start(doc.id,doc.revision,"p01",scope.purpose);
  }
  if(form.id==="events"){
    const r=await api("events?refresh=true&"+new URLSearchParams(d));
    $("#results").textContent=[r.filter,r.status==="empty"?"No matching reports":r.status==="unavailable"?"Unavailable · "+(r.detail||"Retry later"):r.results.map(b=>b.term+"  "+b.count).join("\n"),"Last success "+(r.last_success||"none"),"Data update "+(r.meta?.last_updated||"unknown")].join("\n");
  }
}
const handleError=err=>notify(err.message,true);
document.addEventListener("click",e=>action(e).catch(handleError));
document.addEventListener("submit",e=>{
  e.preventDefault();
  const button=e.submitter;
  if(button)button.disabled=true;
  submit(e.target).catch(handleError).finally(()=>{if(button)button.disabled=false;});
});
document.addEventListener("change",e=>{
  const el=e.target;
  if(el.id==="role") api("session/role",{role:el.value}).then(()=>{
    const w=$("#workspace")?.dataset;
    if(w?.run && ((el.value==="reviewer" && w.kind==="PROMO") || (el.value==="medical" && w.kind==="INQUIRY") || ["author","auditor"].includes(el.value))) return openRun({run_id:w.run});
    location.assign(el.value==="curator"?"/?view=library":"/");
  }).catch(handleError);
  if(el.name==="purpose"){
    $("#draftArea").hidden=el.value==="INQUIRY";$("#questionArea").hidden=!$("#draftArea").hidden;
    $("textarea",el.form).required=!$("#draftArea").hidden;
  }
  if(el.id==="selectDoc") location.assign("/?doc="+encodeURIComponent(el.value)+($("#workspace")?"":"&view=history"));
  if(el.id==="status") document.querySelectorAll("[data-status]").forEach(r=>r.hidden=el.value!=="All"&&r.dataset.status!==el.value.toLowerCase());
});
const stale=new URLSearchParams(location.search).get("stale");
if(stale!==null)notify("Source updated · "+stale+" reviews marked stale");
let polls=0;
document.addEventListener("htmx:beforeRequest",e=>{if(++polls>160){e.preventDefault();$("#poll")?.remove();notify("Still processing. Refresh for the latest status.");}});
