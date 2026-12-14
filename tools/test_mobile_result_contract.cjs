#!/usr/bin/env node
'use strict';
// UI-only static regression check. Published data integrity is checked by check_publication_completeness.cjs.
// Passing does not verify rendered iPhone Safari UI.
const fs=require('node:fs');
const assert=require('node:assert/strict');
const html=fs.readFileSync('race-result-detail.html','utf8');
const selection=fs.readFileSync('verified-race-selection.js','utf8');
const tabs=fs.readFileSync('race-detail-tabs.js','utf8');
assert.ok(html.includes('src="./verified-race-selection.js"')&&html.includes('window.RIVerifiedRace.select(key)')&&html.includes('window.RIVerifiedRace.lineup'),'standalone result must use shared selector');
assert.ok(tabs.includes('window.RIVerifiedRace.select(requested)'),'V2 result must use shared selector');
assert.ok(selection.includes('window.KIVerified.bundle()'),'selector must use existing formal bundle guard');
new Function(selection);
const researchHtml=fs.readFileSync('reconstruction-status.html','utf8');
const requiredLabels=['選手コメントに基づく事前ライン構成','事前の並び予想','確定上位3車','着順','車番','選手名','上がり','着差','決まり手','S/B','府県','期別','展開未検証'];
for(const label of requiredLabels)assert.ok(html.includes(label),'mobile UI missing label: '+label);
for(const label of ['確定上位3車','着順','車番','選手名','上がり','着差・決まり手・S/B・府県・期別・例外','コメントで部分確認','正式PASS・公開フィードに接続'])assert.ok(researchHtml.includes(label),'research mobile UI missing label: '+label);
assert.ok(researchHtml.includes("d.audit?.publicationPass===true"),'research status must not claim PASS without matching evidence');
assert.ok(researchHtml.includes("d.preRaceFormation?.partialSupportedPair&&!groups.length"),'partial pre-race comments cannot auto-create a whole formation');
assert.ok(selection.includes('Array.isArray(x.forecastGroups)'),'must preserve verified forecast group order; result-row order is not lineup order');
assert.ok(html.includes('top.map(x=>x.number).join("－")'),'top 3 must be printed in finish order');
assert.ok(selection.includes('lineup(line,r.size)'),'must validate complete lineup before display');
assert.ok(selection.includes('pref(y.prefecture)!==pref(x.prefecture)'),'must validate matching rider identity');
const colors=['#f4f4f4','#242424','#d84242','#2d5fbb','#efd849','#278850','#ed9337','#dfa1c9','#8254ae'];
for(const color of colors)assert.ok(html.includes(color),'missing keirin car color '+color);
const forecast=fs.readFileSync('line-forecast.html','utf8');
const home=fs.readFileSync('index.html','utf8');
const hub=fs.readFileSync('research-hub.html','utf8');
const oldHub=fs.readFileSync('research-hub 2.html','utf8');
assert.ok(hub.includes('window.KIVerified.bundle()'),'data management must use the shared publication guard');
assert.ok(!hub.includes('function verifyPublication('),'data management must not retain the old validator');
assert.match(oldHub,/content="0; url=\.\/research-hub\.html"/,'old research URL must open the active page');
assert.ok(!oldHub.includes('<script'),'old research URL must not load another set of feeds');
assert.ok(home.includes('href="./line-forecast.html"'),'home must link independent line forecast view');
assert.ok(home.includes('window.KIVerified.bundle()'),'home must use shared publication guard');
assert.ok(home.includes('src="./verified-race-selection.js"')&&home.includes('src="./race-detail-tabs.js"'),'V2 home must load both shared modules');
assert.ok(home.indexOf('src="./verified-race-selection.js"')<home.indexOf('src="./race-detail-tabs.js"'),'selector must initialize first');
assert.ok(!home.includes('function verifyPublication(a,b,i,l){'),'home must not retain old two-source forecast validator');
for(const label of ['媒体の並び予想','脚見せ','他媒体との一致も要求しません','forecastGroups'])assert.ok(forecast.includes(label),'forecast page missing '+label);
assert.ok(forecast.includes('results.has(r.id)'),'orphan forecast must be visible without result');
assert.ok(forecast.includes('sorted.filter(isKd)'),'default line view must show K-Dreams only');
assert.ok(forecast.includes("toggle.addEventListener('click'"),'other publishers must require explicit toggle');
assert.ok(forecast.includes("other=sorted.filter(r=>!isKd(r))"),'other publisher forecasts must stay separate');
assert.ok(forecast.includes('Kドリームスの研究母数には含めません'),'other source reference must warn about cohort exclusion');
const policyStart=forecast.indexOf('function isKd('),policyEnd=forecast.indexOf('function show(',policyStart);
assert.ok(policyStart>=0&&policyEnd>policyStart,'must have independently testable K-Dreams source predicate');
const policy={URL};
require('node:vm').runInNewContext(forecast.slice(policyStart,policyEnd)+';this.check=isKd;',policy);
for(const source of ['https://keirin.kdreams.jp/matsudo/racedetail/3120261030030003/?pageType=showResult']){
 assert.equal(policy.check({officialVerification:{source}}),true,'K-Dreams source must be included');
}
for(const source of ['https://keirin.netkeiba.com/race/yoso/?race_id=202611013103','https://evil.example/x','http://keirin.kdreams.jp/x','https://keirin.kdreams.jp.evil.example/x',null]){
 assert.equal(policy.check({officialVerification:{source}}),false,'non-K-Dreams forecasts cannot enter default cohort');
}
assert.equal(policy.check({}),false,'missing source must not enter K-Dreams cohort');

console.log('OK: mobile UI labels, numbered car colors, pre-race forecast rendering guards (static HTML checks only; published feed validation is handled by check_publication_completeness.cjs).');

// Exercise the actual inline classification function without browser/network dependencies.
const audit=fs.readFileSync('line-result-audit.html','utf8');
const vm=require('node:vm');
const from=audit.indexOf('function classifyRace('),to=audit.indexOf('const $=id=>',from);
assert.ok(from>=0&&to>from);
const context={};vm.runInNewContext(audit.slice(from,to)+';this.classify=classifyRace;this.derive=derive;',context);
const race={key:'test',date:'2026-11-24',track:'test',race:1,className:'A3'};
const line={forecastGroups:[[1,2,3],[4,5],[6],[7]]};
const ranks=nums=>nums.map((number,i)=>({number,finishRaw:String(i+1)}));
assert.equal(context.classify(race,{lineMode:'contested',originalFormation:'①（②③）④／⑤⑥／⑦'},ranks([1,2,3])).kind,'競り・直付け（別集計）');
assert.equal(context.classify(race,line,ranks([1,2,3])).kind,'ライン独占');
assert.equal(context.classify(race,line,ranks([1,4,2])).pair,'1-3');
assert.equal(context.classify(race,line,ranks([4,1,2])).pair,'2-3');
assert.equal(context.classify(race,line,ranks([1,2,6])).pair,'1-2');
assert.equal(context.classify(race,line,ranks([1,4,6])).kind,'上位3車全別線');
assert.equal(context.classify(race,line,ranks([1,2])).kind,'判定保留');
assert.equal(context.classify(race,{...line,lineMode:'no_line'},ranks([1,2,3])).kind,'個人戦（対象外）');
assert.equal(context.classify({...race,className:'ガールズ'},line,ranks([1,2,3])).kind,'個人戦（対象外）');
assert.equal(context.classify(race,line,[...ranks([1,2,3]),{number:4,finishRaw:'2'}]).kind,'判定保留');
const docs=['verified-results-feed-v1.json','verified-rider-results-feed-v1.json','verified-line-snapshots-feed-v1.json'].map(f=>JSON.parse(fs.readFileSync(f)));
const derived=context.derive(...docs);assert.equal(derived.length,docs[2].races.filter(l=>docs[0].races.some(r=>r.key===l.id)).length);
assert.ok(audit.includes('window.KIVerified.bundle()'),'audit must use verified data');
console.log('OK: verified line settlement categories, solo, individual exclusion, ambiguous places and live-key intersection');
 // Additional one-source orphan-forecast runtime test; still the same UI CI step.
require('./test_single_source_forecast.cjs');

const resultIndex=fs.readFileSync('race-index-live.html','utf8');
const orderStart=resultIndex.indexOf('function compareRaceOrder(');
const orderEnd=resultIndex.indexOf('function filtered()',orderStart);
assert.ok(orderStart>=0&&orderEnd>orderStart,'race index must define date order');
const order=new Function(resultIndex.slice(orderStart,orderEnd)+'\nreturn compareRaceOrder;')();
const racesInFeedOrder=[{date:'2026-10-01',track:'奈良',race:1},{date:'2026-11-05',track:'大宮',race:10},{date:'2026-11-05',track:'大宮',race:2}];
assert.deepEqual(racesInFeedOrder.sort(order).map(r=>r.race),[2,10,1]);
assert.ok(resultIndex.includes('records=checked.sort(compareRaceOrder);'),'newest records must precede page slicing');

// P0 migration: the default audit must not fetch legacy GAS-derived snapshots.
const legacyAuditHtml=fs.readFileSync('publication-audit.html','utf8');
const auditScript=[...legacyAuditHtml.matchAll(/<script(?:\s[^>]*)?>([\s\S]*?)<\/script>/g)].map(x=>x[1]).filter(x=>x.trim()).at(-1);
new Function(auditScript);
const modeStart=auditScript.indexOf('function acceptedLegacyMode('),modeEnd=auditScript.indexOf('let ledgerBusy',modeStart);
assert.ok(modeStart>=0&&modeEnd>modeStart);
const legacyMode={};vm.runInNewContext(auditScript.slice(modeStart,modeEnd)+';this.accept=acceptedLegacyMode;',legacyMode);
for(const file of ['ledger-status-snapshot-v1.json','collection-status-snapshot-v1.json']){
 const snapshot=JSON.parse(fs.readFileSync(file,'utf8'));
 assert.equal(legacyMode.accept(snapshot.mode),true,file);
}
for(const mode of ['manual-read-only-snapshot','automated-read-only-snapshot'])assert.equal(legacyMode.accept(mode),true);
for(const mode of [null,'','unverified','live','automated'])assert.equal(legacyMode.accept(mode),false);
const defaultStart=auditScript.indexOf('async function refreshAll()'),defaultEnd=auditScript.indexOf('async function refreshLegacy()',defaultStart);
assert.ok(defaultStart>=0&&defaultEnd>defaultStart);
const defaultCode=auditScript.slice(defaultStart,defaultEnd);
assert.ok(defaultCode.includes('refresh(),loadHold(),loadEvidence()'));
assert.ok(!/loadLedger|loadCollection/.test(defaultCode));
assert.ok(auditScript.includes("$('legacyRefresh').onclick=refreshLegacy"));
assert.ok(auditScript.includes('await Promise.all([loadLedger(),loadCollection()])'));
assert.ok(legacyAuditHtml.includes('未読取（0件ではありません）'));
const oldData=fs.readFileSync('data-feed.html','utf8');
assert.ok(oldData.includes('旧V96～V99由来'));
assert.ok(oldData.includes('上流の収集は旧GASに依存'));
assert.ok(!oldData.includes('自動更新ではありません'));
for(const page of ['daily-board.html','race-index-live.html','data-volume.html','publication-audit.html'])assert.ok(oldData.includes('href="./'+page+'"'));
console.log('P0_LEGACY_AUDIT_ISOLATION_OK: default audit independent; legacy snapshots explicit and mode-compatible');

(async()=>{
 const script=[...oldData.matchAll(/<script(?:\s[^>]*)?>([\s\S]*?)<\/script>/g)].map(x=>x[1]).filter(x=>x.trim()).at(-1);
 const els=new Map(),calls=[];
 const el=id=>{if(!els.has(id))els.set(id,{value:'',disabled:false,innerHTML:'',textContent:'',addEventListener(type,fn){this[type]=fn}});return els.get(id)};
 const archive={schema:'ki-public-results-index-v1',source_snapshot_date:'2026-12-14',latest_race_date:'2026-12-13',
  races:[{key:'2026-12-13|81|1',date:'2026-12-13',track:'小倉',race:1,grade:'A3',size:7,non_numeric:0},
         {key:'2026-12-13|81|2',date:'2026-12-13',track:'小倉',race:2,grade:'S級',size:9,non_numeric:0}],
  summary:{races:2,rider_rows:16,by_grade:{'S級':1,'A3':1}}};
 let mode='ok';
 const ctx={document:{getElementById:el},location:{href:'https://example.test/data-feed.html'},URL,fetch:async url=>{calls.push(String(url));if(mode==='http')return {ok:false,status:503};const body=structuredClone(archive);if(mode==='mismatch')body.summary.rider_rows++;return {ok:true,json:async()=>body}}};
 await vm.runInNewContext(script,ctx);
 assert.equal(calls.length,1);
 assert.ok(calls[0].startsWith('https://example.test/results-feed-v1.json?'));
 assert.equal(el('races').textContent,2);
 assert.ok(el('list').innerHTML.includes('小倉'));
 assert.equal(el('q').disabled,false);
 for(const failure of ['http','mismatch']){
  mode=failure;
  await el('reload').click();
  assert.equal(el('races').textContent,'―');
  assert.equal(el('snap').textContent,'―');
  assert.equal(el('q').disabled,true);
  assert.equal(el('grade').disabled,true);
  assert.equal(el('list').innerHTML,'');
  assert.ok(el('count').textContent.includes('0件ではありません'));
  el('q').input();el('grade').change();
  assert.equal(el('list').innerHTML,'');
  assert.ok(el('count').textContent.includes('0件ではありません'));
  mode='ok';
  await el('reload').click();
  assert.equal(el('races').textContent,2);
  assert.equal(el('q').disabled,false);
  assert.ok(el('list').innerHTML.includes('小倉'));
 }
 assert.equal(calls.length,5);
 console.log('P0_LEGACY_ARCHIVE_READ_GUARD_OK: order-independent grade counts; failed refresh clears stale data; retry restores archive');
})().catch(e=>{console.error(e);process.exitCode=1});


 // P0: legacy recent form stays available but cannot fetch on page entry.
const recentLegacy=fs.readFileSync('rider-recent-form.html','utf8');
const recentScript=[...recentLegacy.matchAll(/<script(?:\s[^>]*)?>([\s\S]*?)<\/script>/g)].map(x=>x[1]).filter(x=>x.trim()).at(-1);
assert.ok(recentLegacy.includes('href="./rider-records-live.html"'));
assert.ok(recentLegacy.includes('旧結果は未読取（0件ではありません）'));
assert.ok(recentLegacy.includes('id="legacyControls" hidden'));
assert.ok(recentLegacy.includes('両者の母数は合算しません'));
(async()=>{
 const els=new Map(),calls=[];
 const el=id=>{if(!els.has(id))els.set(id,{value:id==='window'?'5':id==='min'?'1':'',hidden:id==='legacyControls',disabled:false,innerHTML:'',textContent:'',addEventListener(type,fn){this[type]=fn}});return els.get(id)};
 let fail=true;
 const fixtures={
  'rider-results-feed-v1.json':{schema:'ki-rider-results-v1',columns:['name','prefecture','period','date','track','trackCode','race','finishRaw','number','riderClass'],rows:[['合成選手','福岡','100','2026-12-12','小倉','81','1','1','1','A3']],summary:{riders:1},snapshotDate:'2026-12-13'},
  'results-feed-v1.json':{schema:'ki-public-results-index-v1',races:[]}
 };
 const sandbox={document:{getElementById:el},fetch:async url=>{const name=url.split('?')[0].replace('./','');calls.push(name);if(fail)return {ok:false,status:503};return {ok:true,json:async()=>fixtures[name]}}};
 vm.runInNewContext(recentScript,sandbox);
 assert.equal(calls.length,0);
 assert.equal(el('legacyControls').hidden,true);
 await el('legacyLoad').click();
 assert.equal(calls.length,2);assert.equal(el('legacyLoad').disabled,false);assert.equal(el('legacyControls').hidden,true);
 fail=false;
 await el('legacyLoad').click();
 assert.equal(calls.length,4);assert.equal(el('legacyControls').hidden,false);assert.equal(el('legacyLoad').hidden,true);
 assert.ok(el('metrics').innerHTML.includes('収録出走'));
 el('query').value='合成選手';el('query').input();assert.ok(el('results').innerHTML.includes('合成選手'));
 console.log('P0_LEGACY_RECENT_FORM_OK: no initial fetch, explicit retrieval, failure retry, existing cohort render');
})().catch(e=>{console.error(e);process.exitCode=1});

 // P0: retain timeline and grade-transition cohorts without initial legacy fetch.
(async()=>{
 for(const page of ['rider-history-timeline.html','grade-transition-observer.html']){
  const html=fs.readFileSync(page,'utf8');
  assert.ok(html.includes('href="./rider-records-live.html"'));
  assert.ok(html.includes('旧結果は未読取（0件ではありません）'));
  assert.ok(html.includes('id="legacyControls" hidden'));
  assert.ok(html.includes('正式収録と母数を合算しません'));
  const script=[...html.matchAll(/<script(?:\s[^>]*)?>([\s\S]*?)<\/script>/g)].map(x=>x[1]).filter(x=>x.trim()).at(-1);
  const els=new Map(),calls=[];
  const el=id=>{if(!els.has(id))els.set(id,{value:id==='min'?'2':'',hidden:id==='legacyControls',disabled:false,innerHTML:'',textContent:'',addEventListener(type,fn){this[type]=fn}});return els.get(id)};
  let fail=true;
  const fixtures={
   'rider-results-feed-v1.json':{schema:'ki-rider-results-v1',columns:['name','prefecture','period','date','track','trackCode','race','finishRaw','number','riderClass'],rows:[['合成選手','福岡','100','2026-12-12','小倉','81','1','1','1','A3'],['合成選手','福岡','100','2026-12-11','小倉','81','1','2','1','A1']],summary:{riders:1},snapshotDate:'2026-12-13'},
   'results-feed-v1.json':{schema:'ki-public-results-index-v1',races:[],source_snapshot_date:'2026-12-13'}
  };
  vm.runInNewContext(script,{document:{getElementById:el},fetch:async url=>{const name=url.split('?')[0].replace('./','');calls.push(name);if(fail)return {ok:false,status:503};return {ok:true,json:async()=>fixtures[name]}}});
  assert.equal(calls.length,0,page);
  await el('legacyLoad').click();
  assert.equal(calls.length,2);assert.equal(el('legacyLoad').disabled,false);assert.equal(el('legacyControls').hidden,true);
  fail=false;
  await el('legacyLoad').click();
  assert.equal(calls.length,4);assert.equal(el('legacyControls').hidden,false);assert.equal(el('legacyLoad').hidden,true);
  if(page==='rider-history-timeline.html'){
   el('rider').value='合成選手｜福岡｜100期';el('rider').change();
   assert.ok(el('summary').innerHTML.includes('合成選手'));
   assert.ok(el('rows').innerHTML.includes('2026-12-12'));
  }else{
   assert.ok(el('results').innerHTML.includes('合成選手'));
   assert.ok(el('results').innerHTML.includes('A1/A2 → A3'));
  }
  console.log('P0_LEGACY_HISTORY_OK',page,'no initial fetch, explicit retry, existing cohort render');
 }
})().catch(e=>{console.error(e);process.exitCode=1});
