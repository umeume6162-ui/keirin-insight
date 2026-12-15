/* RI3-only verified count feed; never infer acquisition success from totals. */
(function(){
"use strict";
const URL="https://raw.githubusercontent.com/umeume6162-ui/jra-insight/main/ri3/public-status.json";
function validate(o,now){
  if(!o || o.schema!=="ri3.jra.audit-status.v1" || o.scope!=="RI3_VERIFIED_LEDGER_COUNTS_ONLY" || o.scheduled_acquisition_proven!==false) throw Error("schema");
  if(typeof o.audited_at!=="string" || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+09:00$/.test(o.audited_at)) throw Error("timestamp");
  const time=Date.parse(o.audited_at);
  if(!Number.isFinite(time) || time>now+300000) throw Error("timestamp");
  for(const group of [o.results,o.prerace]){
    if(!group || !Number.isSafeInteger(group.verified_races) || !Number.isSafeInteger(group.verified_runners) || group.verified_races<0 || group.verified_runners<group.verified_races || group.verified_runners>18*group.verified_races) throw Error("counts");
  }
  return {races:o.results.verified_races,runners:o.results.verified_runners,cards:o.prerace.verified_races,cardRunners:o.prerace.verified_runners,time:o.audited_at,stale:now-time>36*3600000};
}
if(typeof module!=="undefined" && module.exports){module.exports={validate};return;}
function set(id,value){document.getElementById(id).textContent=value;}
async function refresh(){
 const controller=new AbortController();
 const timeout=setTimeout(()=>controller.abort(),10000);
 try{
  const res=await fetch(URL,{cache:"no-store",credentials:"omit",signal:controller.signal});
  if(!res.ok) throw Error("HTTP");
  const body=await res.text();
  if(body.length>4096) throw Error("size");
  const v=validate(JSON.parse(body),Date.now());
  set("jra-results-races",v.races+" R");set("jra-results-runners",v.runners+" 頭");set("jra-prerace-races",v.cards+" R");set("jra-prerace-runners",v.cardRunners+" 頭");
  set("jra-feed-time",v.time.replace("T"," ").replace("+09:00"," JST"));
  set("jra-feed-status",v.stale?"前回監査から36時間超・更新遅延":"公開済み監査集計を取得");
  document.getElementById("jra-feed-status").className=v.stale?"hold":"ok";
 }catch(_){
  set("jra-feed-status","最新集計を取得できません。表示は最後の確認済み値です。");
  document.getElementById("jra-feed-status").className="hold";
 }finally{clearTimeout(timeout);}
}
document.getElementById("jra-refresh").addEventListener("click",refresh);
refresh();
})();
