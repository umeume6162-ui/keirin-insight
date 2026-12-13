#!/usr/bin/env node
"use strict";
// Offline regression: use exactly the helper functions shipped in daily-board.html.
// No browser, remote feed, or Google credentials required.
const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const html=fs.readFileSync("daily-board.html","utf8");
const start=html.indexOf("function badge(number){");
const end=html.indexOf("function buildRace(r){",start);
assert(start>=0&&end>start,"Expected daily-board visual helper functions");
const context={};
vm.runInNewContext(fs.readFileSync("daily-line-groups.js","utf8")+html.slice(start,end)+
  "\nthis.checkLines=allLines;this.checkTopThree=topThree;",context);
const make=(groups)=>groups.flatMap(g=>g.map(n=>({number:n,preRaceLine:g.length===1?"単騎":g.join("-")})));
const groups=make([[4,1],[2,7,5],[6,3]]);
assert.deepEqual(Array.from(context.checkLines(groups),g=>Array.from(g)).map(g=>g.join("-")),
  ["4-1","2-7-5","6-3"]);
assert.equal(context.checkLines(groups.slice(0,6)),null,"Incomplete field must not imply singleton");
const conflicting=make([[4,1],[2,7,5],[6,3]]);
conflicting[0].preRaceLine="4-2";
assert.equal(context.checkLines(conflicting),null,"Conflicting lineup must be withheld");
const unknown=make([[4,1],[2,7,5],[6,3]]);
unknown[3].preRaceLine="";
assert.equal(context.checkLines(unknown),null,"Unknown line must be withheld");
assert.equal(context.checkLines(make([[1,2,3],[4,5,6],[7,8,9]])).length,3);
const finishes=[{number:2,finish:"1"},{number:7,finish:"2"},
  {number:3,finish:"3"},{number:1,finish:"4"},
  {number:4,finish:"5"},{number:5,finish:"6"},{number:6,finish:"7"}];
assert.deepEqual(Array.from(context.checkTopThree(finishes)),[2,7,3]);
assert.equal(context.checkTopThree(finishes.slice(0,6)),null);
const deadheat=finishes.map(x=>({...x}));
deadheat[3].finish="1";
assert.equal(context.checkTopThree(deadheat),null,"Non-unique first must not render ranking");
assert.ok(html.includes('body.append(riderEntryList(entries,r));'),'racecard must show rider table immediately');
assert.ok(!html.includes('extra.append(riderEntryList(entries,r));'),'rider table must not be nested in closed details');
for(const label of ['出走表｜選手・競走データ','2連対率','3連対率','勝率','S','B'])assert.ok(html.includes(label),'rider metrics must be labeled: '+label);
assert.ok(html.includes('entry-stats-wrap')&&html.includes('position:sticky'),'mobile table must be horizontally scrollable with frozen identities');
assert.ok(html.includes('hasStats&&e.riderStats'),'do not fabricate missing statistics');
console.log("DAILY_BOARD_UI_TEST_OK: 7/9-car groups, singleton, unknown, conflict, ranked result");

// V2 phase 1: both existing home URLs share ordered, sport-specific routes.
for (const [sport,home,research] of [["ki","index.html","keirin-research.html"],["jra","jra-coverage.html","jra-research.html"]]) {
  const page=fs.readFileSync(home,"utf8");
  const menu=page.match(/<nav class="main-nav v2-section-nav"[^>]*>(.*?)<\/nav>/)?.[1];
  assert.ok(menu,"V2 primary navigation missing: "+home);
  const links=[...menu.matchAll(/<a href="([^"]+)"[^>]*>([^<]+)<\/a>/g)].map(m=>[m[1],m[2]]);
  assert.deepEqual(links,[["./"+home,"開催・レース"],["./saved-predictions.html?sport="+sport,"予想"],["./prediction-log.html?sport="+sport,"検証"],["./"+research,"研究"],["./data-volume.html?sport="+sport,"データ"]]);
  for(const [url] of links) assert.ok(fs.existsSync(url.split("?")[0]),"missing route: "+url);
  assert.ok(page.includes('class="main-nav v2-sport-switch"')&&page.includes('href="./research-hub.html"'));
  assert.ok(page.includes('id="one-race"')&&page.includes('id="prediction-log-link"'));
}
assert.ok(fs.readFileSync("site-ui.css","utf8").includes(".sport-home .v2-section-nav"));
console.log("V2_HOME_NAV_ROUTE_CONTRACT_OK: both sports, five ordered routes, legacy management preserved");
