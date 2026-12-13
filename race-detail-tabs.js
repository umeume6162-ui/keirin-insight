(() => {
  "use strict";
  const tabs=document.getElementById("v2-race-tabs");
  const buttons=[...tabs.querySelectorAll("[data-race-tab]")];
  const panels=[...document.querySelectorAll("[data-race-panel]")];
  const names=buttons.map(b=>b.dataset.raceTab);
  let key="", active="overview", seenSelection=false, verifiedKey="", loadedKey=null, generation=0;
  const valid=value=>names.includes(value)?value:"overview";
  function show(name,write){
    active=valid(name);
    for(const button of buttons)button.setAttribute("aria-pressed",String(button.dataset.raceTab===active));
    for(const panel of panels)panel.hidden=panel.dataset.racePanel!==active;
    if(active==="result")loadVerified();
    if(write){
      const url=new URL(location.href);
      if(active==="overview")url.searchParams.delete("tab");else url.searchParams.set("tab",active);
      history.replaceState(history.state,"",url);
    }
  }
  function update(next){
    const changed=key!==next;
    key=next;tabs.hidden=!key;
    if(!key){show("overview",seenSelection);return;}
    if(!seenSelection){seenSelection=true;show(new URLSearchParams(location.search).get("tab"),false);}
    else if(changed)show("overview",true);
    else show(active,false);
  }
  buttons.forEach(button=>button.addEventListener("click",()=>{if(key)show(button.dataset.raceTab,true);}));
  // Read existing daily feed only. This is a display guard, not formal verification.
  function renderDailyResults(race,status,root){
    root.replaceChildren();
    if(!race){status.textContent="";return;}
    const entries=race.entries, results=race.results, n=race.expectedCount;
    if(!Array.isArray(results)){status.textContent="日次結果の形式を確認できないため表示保留。";return;}
    if(!results.length){status.textContent="日次結果は未収録または未取得です。";return;}
    const norm=v=>typeof v==="string"?v.normalize("NFKC").replace(/\s/g,""):"";
    const field=rows=>Array.isArray(rows)&&rows.length===n&&rows.every(x=>x&&Number.isInteger(x.number)&&x.number>=1&&x.number<=n)&&new Set(rows.map(x=>x.number)).size===n;
    const identity=x=>[norm(x.name),norm(x.prefecture),norm(String(x.period??"")).replace(/期$/,"")];
    const validSource=x=>{
      try{
        const u=new URL(x.sourceUrl);
        return u.protocol==="https:"&&!u.username&&!u.password&&/^\d{4}-\d{2}-\d{2} \d{2}:\d{2} JST$/.test(x.capturedAt)&&Number.isFinite(Date.parse(x.capturedAt.replace(" JST","+09:00").replace(" ","T")));
      }catch{return false;}
    };
    if(![7,9].includes(n)||!field(entries)||!field(results)){
      status.textContent="日次結果の全車構成を確認できないため表示保留（保存行 "+results.length+"件）。";return;
    }
    const byCar=new Map(entries.map(x=>[x.number,x]));
    if(results.some(x=>{const a=identity(x),b=identity(byCar.get(x.number));return !a.every((v,i)=>v&&v===b[i])||!norm(x.finish)||!validSource(x);})){
      status.textContent="日次結果の本人・着順・出典情報に未確認項目があるため表示保留。";return;
    }
    const make=(tag,value)=>{const el=document.createElement(tag);if(value!==undefined)el.textContent=String(value);return el;};
    status.textContent="日次結果 "+n+"車の表示条件を確認（正式照合済み結果ではありません）。";
    root.append(make("p","車番順・着順原文。欠場・失格等は原文のまま表示します。"));
    const wrap=make("div");wrap.className="v2-result-scroll";wrap.tabIndex=0;wrap.setAttribute("role","region");wrap.setAttribute("aria-label","日次結果の全車表");
    const table=make("table"), head=make("thead"), header=make("tr"), body=make("tbody");
    for(const label of ["車番","選手名","着順","決まり手","例外"]){const th=make("th",label);th.scope="col";header.append(th);}
    head.append(header);table.append(head);
    for(const row of results.slice().sort((a,b)=>a.number-b.number)){
      const tr=make("tr");
      for(const value of [row.number,row.name,row.finish,row.method||"未収録",row.exception||"—"])tr.append(make("td",value));
      body.append(tr);
    }
    table.append(body);wrap.append(table);root.append(wrap);
    const evidence=make("details"), summary=make("summary","日次結果の出典・取得時刻");
    evidence.append(summary);
    const seen=new Set();
    for(const row of results){
      const key=JSON.stringify([row.sourceUrl,row.capturedAt]);
      if(seen.has(key))continue;seen.add(key);
      const p=make("p"), link=make("a","結果原典");link.href=row.sourceUrl;link.target="_blank";link.rel="noopener noreferrer";
      p.append(link,document.createTextNode(" ／ "+row.capturedAt));evidence.append(p);
    }
    root.append(evidence);
  }
  // Read formal feeds only on the result tab; discard late replies for other races.
  function setVerifiedKey(next){
    if(next===verifiedKey)return;
    verifiedKey=next;loadedKey=null;++generation;
    const root=document.getElementById("v2-verified-table"),status=document.getElementById("v2-verified-status");
    if(root)root.replaceChildren();if(status)status.textContent="";
  }
  async function loadVerified(){
    const root=document.getElementById("v2-verified-table"),status=document.getElementById("v2-verified-status");
    if(!root||!status)return;
    if(!verifiedKey){status.textContent="正式レースID未確認。表示保留。";return;}
    if(loadedKey===verifiedKey)return;
    const requested=verifiedKey,ticket=++generation;loadedKey=requested;
    root.replaceChildren();status.textContent="正式公開フィード照合中…";
    try{
      const selected=await window.RIVerifiedRace.select(requested);
      if(ticket!==generation||requested!==verifiedKey)return;
      if(!selected){status.textContent="このレースの正式公開結果は未収録です。";return;}
      const {race,rows}=selected;
      const make=(tag,value)=>{const node=document.createElement(tag);if(value!==undefined)node.textContent=String(value);return node;};
      const wrap=make("div");wrap.className="v2-result-scroll";wrap.tabIndex=0;wrap.setAttribute("role","region");wrap.setAttribute("aria-label","正式結果の全車表");
      const table=make("table"),head=make("thead"),header=make("tr"),body=make("tbody");
      for(const name of ["車番","選手名","着順","決まり手","上がり","着差","例外"]){const th=make("th",name);th.scope="col";header.append(th);}
      head.append(header);table.append(head);
      for(const row of rows.slice().sort((a,b)=>Number(a.number)-Number(b.number))){
        const tr=make("tr");
        for(const value of [row.number,row.name,row.finishRaw,row.winningMethod,row.lastLapRaw,row.marginRaw,row.exceptionRaw])tr.append(make("td",value==null||value===""?"—":value));
        body.append(tr);
      }
      table.append(body);wrap.append(table);root.append(wrap);
      status.textContent=window.RIVerifiedRace.label(race)+"（日次結果とは別管理）";
    }catch{
      if(ticket!==generation||requested!==verifiedKey)return;
      loadedKey=null;root.replaceChildren();status.textContent="正式公開フィードの照合に失敗したため表示保留。タブを再選択して再取得できます。";
    }
  }
  window.RIRaceTabs=Object.freeze({update,renderDailyResults,setVerifiedKey});
  show("overview",false);
})();
