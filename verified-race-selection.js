(()=>{"use strict";
const norm=x=>String(x??"").replace(/[\s\u3000]/g,""),pref=x=>{const p=norm(x);return({"神奈川":"神奈","北海道":"北海","和歌山":"和歌"})[p]||p};
function lineup(x,n){if(!x||!Array.isArray(x.riders)||x.riders.length!==n)return null;if(x.lineMode==='contested')return window.KIVerified.contestedGroups(x);const groups=Array.isArray(x.forecastGroups)?x.forecastGroups.map(g=>g.map(Number)):[];if(!groups.length||groups.some(g=>!g.length))return null;const all=groups.flat();if(all.length!==n||new Set(all).size!==n||all.some(v=>!Number.isInteger(v)||v<1||v>n))return null;for(const rider of x.riders){const group=groups.find(g=>g.includes(Number(rider.number)));if(!group||!Array.isArray(rider.line)||rider.line.map(Number).join("-")!==group.join("-"))return null}return groups}

async function select(key){
 if(!window.KIVerified||window.KIVerified.version!=="13.8")throw Error("掲載検査機構を確認できません");
 if(!key||!/^\d{4}-\d\d-\d\d\|\d{1,3}\|\d{1,2}$/.test(key))throw Error("結果検索から対象レースを選択してください");
 const [a,b,i,l]=await window.KIVerified.bundle();
 const r=a.races.find(x=>x.key===key);if(!r)return null;const rows=b.rows.map(row=>Object.fromEntries(b.columns.map((x,i)=>[x,row[i]]))).filter(x=>[x.date,String(x.trackCode),Number(x.race)].join("|")===key);const line=l.races.find(x=>x.date===r.date&&x.track===r.track&&Number(x.race)===Number(r.race));if(rows.length!==r.size||(!["kdreams_single_source_verified","fallback_source_verified"].includes(r.officialVerification?.method)&&!lineup(line,r.size)))throw Error("全車結果または並びの接続が未完成");const nums=new Set(rows.map(x=>Number(x.number)));if(nums.size!==r.size)throw Error("結果の車番が重複");for(const x of (line?.riders||[])){const y=rows.find(z=>Number(z.number)===Number(x.number));if(!y||norm(y.name)!==norm(x.name)||(!(window.KIVerified.guest(r,x.number,y.name)&&window.KIVerified.guest(line,x.number,x.name))&&(pref(y.prefecture)!==pref(x.prefecture)||String(y.period)!==String(x.period))))throw Error("出走選手・並びの本人照合不一致")}
 return {race:r,rows,line};
}
function label(r){return (["kdreams_single_source_verified","fallback_source_verified"].includes(r.officialVerification?.method)?(r.officialVerification?.method==="kdreams_single_source_verified"?"Kドリームス単一原本確認済み・":"代替媒体の全車原文確認済み・"):"正式2媒体確認済み・")+r.size+"車";}
window.RIVerifiedRace=Object.freeze({select,lineup,label});
})();
