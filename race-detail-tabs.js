(() => {
  "use strict";
  const tabs=document.getElementById("v2-race-tabs");
  const buttons=[...tabs.querySelectorAll("[data-race-tab]")];
  const panels=[...document.querySelectorAll("[data-race-panel]")];
  const names=buttons.map(b=>b.dataset.raceTab);
  let key="", active="overview", seenSelection=false;
  const valid=value=>names.includes(value)?value:"overview";
  function show(name,write){
    active=valid(name);
    for(const button of buttons)button.setAttribute("aria-pressed",String(button.dataset.raceTab===active));
    for(const panel of panels)panel.hidden=panel.dataset.racePanel!==active;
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
  window.RIRaceTabs=Object.freeze({update});
  show("overview",false);
})();
