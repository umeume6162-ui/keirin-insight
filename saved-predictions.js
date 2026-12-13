"use strict";
function validateTickets(r){
 if(!r.ticketText&&!r.pointsText)return 0;
 if(r.sport!=="jra")throw Error("未対応の券種形式");
 const common=/^研究上の候補：3連単2頭軸マルチ(\d{1,2})・(\d{1,2}) 相手(\d{1,2}(?:・\d{1,2})*)／(.+)$/.exec(r.ticketText);
 if(!common)throw Error("未対応の買い目形式");
 const a=[Number(common[1]),Number(common[2])],b=common[3].split("・").map(Number),allowed=new Set(r.marks.map(x=>x.number));
 if(new Set([...a,...b]).size!==a.length+b.length||[...a,...b].some(n=>!allowed.has(n)))throw Error("買い目番号の重複・不一致");
 const ordered=new Set(),unordered=new Set();
 for(const n of b){const [x,y,z]=[...a,n];for(const p of [[x,y,z],[x,z,y],[y,x,z],[y,z,x],[z,x,y],[z,y,x]])ordered.add(p.join("-"));}
 const legacy=/^3連複BOX (\d{1,2}(?:・\d{1,2})*)$/.exec(common[4]);
 const flow=/^3連複2頭軸流し(\d{1,2})・(\d{1,2}) 相手(\d{1,2}(?:・\d{1,2})*)$/.exec(common[4]);
 if(legacy){
  const c=legacy[1].split("・").map(Number);
  if(new Set(c).size!==c.length||c.length<3||c.some(n=>!allowed.has(n)))throw Error("BOX番号の重複・不一致");
  for(let i=0;i<c.length;i++)for(let j=i+1;j<c.length;j++)for(let k=j+1;k<c.length;k++)unordered.add([c[i],c[j],c[k]].sort((x,y)=>x-y).join("-"));
 }else if(flow){
  const axes=[Number(flow[1]),Number(flow[2])],c=flow[3].split("・").map(Number);
  const expected=[...allowed].filter(n=>!axes.includes(n));
  if(b.length!==3||new Set(axes).size!==2||axes.some(n=>!a.includes(n))||new Set([...axes,...c]).size!==axes.length+c.length||c.length!==expected.length||c.some(n=>!expected.includes(n)))throw Error("新方式の軸・全印・重複検査に失敗しました");
  for(const n of c)unordered.add([...axes,n].sort((x,y)=>x-y).join("-"));
 }else throw Error("未対応の買い目形式");
 const p=/^(\d+)点＋(\d+)点＝(\d+)点$/.exec(r.pointsText);
 const total=ordered.size+unordered.size;
 if(!p||Number(p[1])!==ordered.size||Number(p[2])!==unordered.size||Number(p[3])!==total)throw Error("買い目点数不一致");
 return total;
}
function validateFeed(d){
 if(!d||d.schema!=="ri-saved-predictions-v1"||d.mode!=="manual-source-snapshot"||!Array.isArray(d.records)||!d.coverage||typeof d.coverage.ki!=="string"||typeof d.coverage.jra!=="string")throw Error("予想データ形式が不正です");
 const seen=new Set();
 for(const r of d.records){
  const max=r.sport==="ki"?9:18;
  if(!["ki","jra"].includes(r.sport)||!["provisional","final"].includes(r.state)||typeof r.predictionId!=="string"||!r.predictionId||seen.has(r.predictionId)||!Number.isInteger(r.race)||r.race<1||r.race>12||!["raceId","day","venue","title","predictedAt","scheduledStart","sourceRows","sourceUrl","ticketText","pointsText","note"].every(k=>typeof r[k]==="string")||!/^\d{4}-\d{2}-\d{2}$/.test(r.day)||!r.predictedAt.startsWith(r.day+"T")||!r.scheduledStart.startsWith(r.day+"T")||!r.predictedAt.endsWith("+09:00")||!r.scheduledStart.endsWith("+09:00")||!Number.isFinite(Date.parse(r.predictedAt))||!Number.isFinite(Date.parse(r.scheduledStart))||Date.parse(r.predictedAt)>=Date.parse(r.scheduledStart)||!Array.isArray(r.marks)||!r.marks.length||new Set(r.marks.map(m=>m.number)).size!==r.marks.length||r.marks.some(m=>!Number.isInteger(m.number)||m.number<1||m.number>max||typeof m.name!=="string"||!m.name||!["◎","○","▲","☆","△","穴","注","×"].includes(m.mark))||Boolean(r.ticketText)!==Boolean(r.pointsText))throw Error("予想記録の検査に失敗しました");
  if(r.sport==="jra"&&!new RegExp("^"+r.day+"-[A-Z]+-"+String(r.race).padStart(2,"0")+"$").test(r.raceId))throw Error("レースID不一致");
  if(r.sport==="ki"&&!new RegExp("^"+r.day+"\\|\\d{2}\\|"+r.race+"$").test(r.raceId))throw Error("レースID不一致");
  if(!/^https:\/\/(?:www\.jra\.go\.jp|www\.keirin\.jp|keirin\.kdreams\.jp)\/[^\s\\]*$/.test(r.sourceUrl))throw Error("出典URL不正");
  validateTickets(r);
  seen.add(r.predictionId);
 }
 return d;
}
(function(){
const $=id=>document.getElementById(id), el=(tag,t)=>{const n=document.createElement(tag);if(t!==undefined)n.textContent=t;return n;};
const q=new URLSearchParams(location.search);let feed=null,busy=false,lastSuccess=null;const sport=$("pv-sport"), race=$("pv-race"), version=$("pv-version");sport.value=q.get("sport")==="ki"?"ki":"jra";
function options(select,values){select.replaceChildren(...values.map(([v,t])=>{const o=el("option",t);o.value=v;return o;}));}
function list(){return feed?feed.records.filter(r=>r.sport===sport.value).sort((a,b)=>Date.parse(b.predictedAt)-Date.parse(a.predictedAt)):[];}
function render(){const out=$("pv-output");out.replaceChildren();if(!feed)return;const r=list().find(r=>r.predictionId===version.value);if(!r){out.append(el("p",race.value?(race.value.includes("|??|")?"レースID未確認。指定レースの予想を特定できません。":"指定レースの予想は未登録です。"):feed.coverage[sport.value]));return;}out.append(el("h2",r.day+" "+r.venue+" "+r.race+"R "+r.title),el("p","予想日時："+r.predictedAt.replace("T"," ").replace("+09:00"," JST")+" ／ "+(r.state==="provisional"?"暫定":"最終")));out.append(el("p",Date.now()>=Date.parse(r.scheduledStart)?"発走予定時刻経過・過去予想（結果未照合）":"発走前保存記録・結果未照合"));const box=el("section");box.className="surface";box.append(el("h3","予想買い目"),el("p",r.ticketText||"この版には買い目の保存がありません。"),el("p",r.pointsText ? r.pointsText+"（組み合わせ検算済み）" : ""));out.append(box);const marks=el("ul");for(const m of r.marks)marks.append(el("li",m.mark+" "+m.number+"番 "+m.name));out.append(el("h3","予想印"),marks,el("p",r.note),el("p","予想ID："+r.predictionId+" ／ 原本行："+r.sourceRows));const link=el("a","公式出馬表");link.href=r.sourceUrl;link.rel="noopener noreferrer";out.append(link);}
function versions(prefer){const rs=list().filter(r=>r.raceId===race.value);options(version,rs.map(r=>[r.predictionId,r.predictedAt.replace("T"," ").replace("+09:00"," JST")]));if(rs.some(r=>r.predictionId===prefer))version.value=prefer;version.disabled=!rs.length;render();}
function races(prefer,oldVersion){const rs=list();const unique=[...new Map(rs.map(r=>[r.raceId,r])).values()];options(race,unique.map(r=>[r.raceId,r.day+" "+r.venue+" "+r.race+"R "+r.title]));if(prefer){if(!unique.some(r=>r.raceId===prefer)){const unavailable=el("option","指定レース：予想未登録");unavailable.value=prefer;race.prepend(unavailable);}race.value=prefer;}race.disabled=!unique.length;versions(oldVersion);}
async function refresh(){if(busy)return;busy=true;$("pv-refresh").disabled=true;try{const res=await fetch("./saved-predictions-v1.json",{cache:"no-store",signal:AbortSignal.timeout(15000)});if(!res.ok)throw Error("HTTP "+res.status);const next=validateFeed(await res.json());if(feed&&feed.records.some(r=>!next.records.some(n=>n.predictionId===r.predictionId&&JSON.stringify(n)===JSON.stringify(r))))throw Error("過去予想の欠落または変更");const oldRace=race.value,oldVersion=version.value;const wasLatest=!feed||!oldVersion||list().find(r=>r.raceId===oldRace)?.predictionId===oldVersion;const first=!feed;feed=next;races(oldRace||(first?q.get("raceId"):""),wasLatest?"":oldVersion);lastSuccess=new Date();$("pv-status").textContent="取得成功 "+lastSuccess.toLocaleString("ja-JP",{timeZone:"Asia/Tokyo"})+" JST ／ 原本の手動スナップショット（自動連携未実装）";}catch(e){$("pv-status").textContent="更新失敗："+e.message+(lastSuccess?" ／ 前回取得 "+lastSuccess.toLocaleString("ja-JP",{timeZone:"Asia/Tokyo"})+" JST の表示を維持":" ／ 未取得");}finally{busy=false;$("pv-refresh").disabled=false;}}
sport.addEventListener("change",()=>races("",""));race.addEventListener("change",()=>versions(""));version.addEventListener("change",render);$("pv-refresh").addEventListener("click",refresh);document.addEventListener("visibilitychange",()=>{if(!document.hidden)refresh()});setInterval(()=>{if(!document.hidden)refresh()},60000);refresh();
})();
