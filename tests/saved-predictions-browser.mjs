import { chromium } from 'playwright';
import { readFile, realpath } from 'node:fs/promises';
import { createServer } from 'node:http';
import { resolve, extname } from 'node:path';
import assert from 'node:assert/strict';

const root=await realpath(process.cwd());
const deployedCandidate=JSON.parse(await readFile(resolve(root,'saved-predictions-v1.json'),'utf8'));
const original=structuredClone(deployedCandidate);
original.records=original.records.filter(r=>r.predictionId==='JRA-PRED-20261212-CHUKYO11-120647'||r.predictionId==='JRA-PRED-20261212-CHUKYO11-121234');
assert.equal(original.records.length,2,'historic fixtures missing');
const fixtures=structuredClone(original);
const legacy=fixtures.records.find(r=>r.ticketText.includes('3連複BOX'));
assert.ok(legacy,'legacy record missing');
const next={...structuredClone(legacy),predictionId:legacy.predictionId+'-TEST-ONLY',predictedAt:'2026-12-12T12:13:00+09:00',ticketText:legacy.ticketText.split('／')[0]+'／3連複2頭軸流し6・17 相手7・12・11・5・2・8・3',pointsText:'18点＋7点＝25点'};
fixtures.records.push(next);
let response=original, status=200;
// Synthetic home observations: no original ledgers or live race sources.
const homeDay='2026-12-12', kiTrack='静岡', jraKey=homeDay+'-CHUKYO-11';
const homeBoard={schema:'ki-daily-board-v1',verification:'source_sheet_unverified_do_not_treat_as_formal_PASS',windowStart:homeDay,windowEnd:homeDay,races:[{date:homeDay,track:kiTrack,trackCode:'38',race:8,className:'A3',expectedCount:7,entries:[],results:[]}]};
const homeCoverage={schema:'jra-public-prediction-coverage-v1',reports:{[jraKey]:{state:'HOLD_UNKNOWN_IDENTITY',asOf:homeDay+'T12:00:00+09:00',expectedCount:14,missingIdCount:14,missingFormCount:0,heldFormCount:0}}};
const files=new Set(['saved-predictions.html','saved-predictions.js','site-ui.css','index.html','jra-coverage.html','verified-publication-guard-v138.js','daily-line-groups.js','prediction-log.html','prediction-log.js','prediction-workbench.js','race-detail-tabs.js','verified-race-selection.js','race-result-detail.html']);
const verifiedFiles=['verified-results-feed-v1.json','verified-rider-results-feed-v1.json','verified-rider-ids-feed-v1.json','verified-line-snapshots-feed-v1.json'];
const verifiedBytes=new Map(await Promise.all(verifiedFiles.map(async name=>[name,await readFile(resolve(root,name))])));
const formalIndex=JSON.parse(verifiedBytes.get(verifiedFiles[0]));
const formalRace=formalIndex.races.find(r=>r.size===7&&r.officialVerification?.method==='kdreams_single_source_verified');
assert.ok(formalRace,'existing formal fixture missing');
let formalRequests=0, failFormal=false;
const server=createServer(async(req,res)=>{
 try{
  const name=new URL(req.url,'http://127.0.0.1').pathname.slice(1);
  if(verifiedBytes.has(name)){
    formalRequests++;res.writeHead(failFormal?503:200,{'Content-Type':'application/json','Cache-Control':'no-store'});return res.end(failFormal?'{}':verifiedBytes.get(name));
   }
   if(name==='daily-board-feed-v1.json'){
   res.writeHead(200,{'Content-Type':'application/json','Cache-Control':'no-store'});return res.end(JSON.stringify(homeBoard));
  }
  if(name==='saved-predictions-v1.json'){
   res.writeHead(status,{'Content-Type':'application/json','Cache-Control':'no-store'});return res.end(JSON.stringify(response));
  }
  if(!files.has(name)){res.writeHead(404);return res.end();}
  const types={'.html':'text/html; charset=utf-8','.js':'text/javascript; charset=utf-8','.css':'text/css; charset=utf-8'};
  res.writeHead(200,{'Content-Type':types[extname(name)]});res.end(await readFile(resolve(root,name)));
 }catch{res.writeHead(500);res.end();}
});
await new Promise(r=>server.listen(0,'127.0.0.1',r));
const url='http://127.0.0.1:'+server.address().port+'/saved-predictions.html';
let browser;
let count=0;
const check=async(name,fn)=>{await fn();console.log('PASS '+name);count++;};
const waitText=(page,selector,text)=>page.waitForFunction(({selector,text})=>document.querySelector(selector)?.textContent.includes(text),{selector,text});
const refresh=async(page,text)=>{await page.locator('#pv-refresh').click();await page.waitForFunction(()=>!document.querySelector('#pv-refresh').disabled);await waitText(page,'#pv-status',text);};
try{
 browser=await chromium.launch({headless:true});
 const page=await browser.newPage({viewport:{width:375,height:812}});
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto(url+'?sport=jra');
 await waitText(page,'#pv-status','取得成功');
 await check('latest saved BOX and marks',async()=>{assert.equal(await page.locator('#pv-version').inputValue(),legacy.predictionId);await waitText(page,'#pv-output','28点（組み合わせ検算済み）');assert.equal(await page.locator('#pv-output li').count(),legacy.marks.length);});
 await check('older record does not invent tickets',async()=>{await page.locator('#pv-version').selectOption(original.records[0].predictionId);await waitText(page,'#pv-output','この版には買い目の保存がありません');});
 await check('older selection survives refresh',async()=>{response=fixtures;await refresh(page,'取得成功');assert.equal(await page.locator('#pv-version').inputValue(),original.records[0].predictionId);});
 await check('new method renders test fixture only',async()=>{await page.locator('#pv-version').selectOption(next.predictionId);await waitText(page,'#pv-output','25点（組み合わせ検算済み）');});
 await check('HTTP failure preserves last good display',async()=>{const before=await page.locator('#pv-output').innerText();status=503;await refresh(page,'更新失敗');assert.equal(await page.locator('#pv-output').innerText(),before);status=200;});
 await check('invalid count rejects update',async()=>{const before=await page.locator('#pv-output').innerText();response=structuredClone(fixtures);response.records.at(-1).pointsText='18点＋7点＝26点';await refresh(page,'更新失敗');assert.equal(await page.locator('#pv-output').innerText(),before);});
 await check('history deletion rejects update',async()=>{response=original;await refresh(page,'更新失敗');assert.equal(await page.locator('#pv-version').inputValue(),next.predictionId);});
 await check('switch to empty keirin and back',async()=>{response=fixtures;await page.locator('#pv-sport').selectOption('ki');await waitText(page,'#pv-output',original.coverage.ki);await page.locator('#pv-sport').selectOption('jra');await waitText(page,'#pv-output','25点');});
 for(const width of [320,375,1280])await check('no horizontal overflow '+width,async()=>{await page.setViewportSize({width,height:812});assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));});
 await check('unknown race remains unknown after refresh',async()=>{await page.goto(url+'?sport=jra&raceId=2026-12-12-CHUKYO-10');await waitText(page,'#pv-output','指定レースの予想は未登録');await refresh(page,'取得成功');assert.equal(await page.locator('#pv-race').inputValue(),'2026-12-12-CHUKYO-10');await waitText(page,'#pv-output','指定レースの予想は未登録');});
 await check('actual candidate feed latest version',async()=>{response=deployedCandidate;await page.goto(url+'?sport=jra');await waitText(page,'#pv-status','取得成功');const latest=deployedCandidate.records.filter(r=>r.sport==='jra').sort((a,b)=>Date.parse(b.predictedAt)-Date.parse(a.predictedAt))[0];assert.equal(await page.locator('#pv-version').inputValue(),latest.predictionId);await waitText(page,'#pv-output',latest.pointsText);assert.equal(await page.locator('#pv-version option').count(),deployedCandidate.records.filter(r=>r.raceId===latest.raceId).length);});
 const homeOrigin=new URL(url).origin;
 const home=await browser.newPage({viewport:{width:375,height:812}});
 const homeErrors=[];home.on('pageerror',e=>homeErrors.push(e.message));
 await home.route('**/*',async route=>{
   const target=new URL(route.request().url());
   if(target.origin===homeOrigin)return route.continue();
   if(target.href==='https://raw.githubusercontent.com/umeume6162-ui/jra-insight/main/public-prediction-audits.json')return route.fulfill({json:homeCoverage});
   return route.abort();
 });
 const kiUrl=homeOrigin+'/index.html?'+new URLSearchParams({day:homeDay,track:kiTrack,race:'8'});
 const jraUrl=homeOrigin+'/jra-coverage.html?'+new URLSearchParams({day:homeDay,venue:'CHUKYO',race:jraKey});
 const menu=home.locator('.v2-section-nav a');
 for(const width of [375,390])for(const sport of ['ki','jra']){
   await check('V2 home '+sport+' viewport '+width,async()=>{
     await home.setViewportSize({width,height:812});
     await home.goto(sport==='ki'?kiUrl:jraUrl);
     const selected=sport==='ki'?JSON.stringify([kiTrack,8]):jraKey;
     await home.waitForFunction(value=>document.querySelector('#one-race').value===value,selected);
     assert.deepEqual(await menu.allTextContents(),['開催・レース','予想','検証','研究','データ']);
     assert.equal(await home.locator('.v2-sport-switch a[aria-current=page]').innerText(),sport==='ki'?'競輪':'競馬');
     assert.ok(await home.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'home horizontal overflow');
     for(const link of await home.locator('.v2-sport-switch a,.v2-section-nav a').all()){
       const rect=await link.boundingBox();assert.ok(rect&&rect.height>=44,'minimum touch height');
     }
     assert.equal(new URL(await menu.nth(1).getAttribute('href'),home.url()).searchParams.get('sport'),sport);
     assert.equal(new URL(await menu.nth(2).getAttribute('href'),home.url()).searchParams.get('sport'),sport);
     assert.equal(new URL(await menu.nth(4).getAttribute('href'),home.url()).searchParams.get('sport'),sport);
     const detail=home.locator('#v2-race-tabs button');
     assert.deepEqual(await detail.allTextContents(),['概要・出走表','分析・予想','確定結果','事後検証']);
     for(const name of ['prediction','result','review','overview']){
       await home.locator('[data-race-tab='+name+']').click();
       assert.equal(await home.locator('[data-race-panel]:visible').count(),1);
       assert.equal(await home.locator('#v2-'+name).isVisible(),true);
       assert.equal(await home.locator('#one-race').inputValue(),selected);
       assert.ok(await home.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
     }
     const exactKey=sport==='ki'?homeDay+'|38|8':jraKey;
     assert.equal(new URL(await menu.nth(1).getAttribute('href'),home.url()).searchParams.get('raceId'),exactKey);
     await menu.nth(1).click();
     await home.waitForURL(u=>u.pathname.endsWith('/saved-predictions.html')&&u.searchParams.get('sport')===sport&&u.searchParams.get('raceId')===exactKey);
     await waitText(home,'#pv-status','取得成功');
     assert.equal(await home.locator('#pv-sport').inputValue(),sport);
     assert.equal(await home.locator('#pv-race').inputValue(),exactKey);
     if(sport==='ki')await waitText(home,'#pv-output','指定レースの予想は未登録');
     await home.goBack();
     await home.waitForFunction(value=>document.querySelector('#one-race')?.value===value,selected);
     await menu.nth(2).click();
     await home.waitForURL(u=>u.pathname.endsWith('/prediction-log.html')&&u.searchParams.get('sport')===sport);
     for(const [id,value] of Object.entries({sport,day:homeDay,venue:sport==='ki'?kiTrack:'中京',race:sport==='ki'?'8':'11'})){
       assert.equal(await home.locator('#'+id).inputValue(),value);
       assert.equal(await home.locator('#filter'+(id==='sport'?'':'-'+id)).inputValue(),value);
     }
     await home.locator('#nav-other').click();
     assert.equal(await home.locator('#venue').inputValue(),'');
     assert.equal(await home.locator('#race').inputValue(),'');
     assert.equal(await home.locator('#filter-venue').inputValue(),'');
     assert.equal(new URL(home.url()).searchParams.has('race'),false);
     await home.goBack();
     await home.waitForFunction(value=>document.querySelector('#one-race')?.value===value,selected);
   });
 }
 await check('V2 sport switch drops foreign race key',async()=>{
   await home.goto(kiUrl);
   await home.locator('.v2-sport-switch a').nth(1).click();
   await home.waitForURL('**/jra-coverage.html');
   assert.equal(new URL(home.url()).search,'');
   await home.locator('.v2-sport-switch a').first().click();
   await home.waitForURL('**/index.html');
   assert.equal(new URL(home.url()).search,'');
 });
 await check('V2 JRA unavailable individual data not fabricated',async()=>{
   await home.goto(jraUrl);
   await home.waitForFunction(key=>document.querySelector('#one-race').value===key,jraKey);
   await home.locator('#horse-preview summary').click();
   await waitText(home,'#horse-preview','個別馬データ接続待ち');
   assert.equal(await home.locator('#horse-preview tbody tr').count(),1);
 });
 await check('V2 unresolved keirin ID remains unavailable',async()=>{
   await home.goto(url+'?sport=ki&raceId='+encodeURIComponent(homeDay+'|??|8'));
   await waitText(home,'#pv-output','レースID未確認');
   assert.equal(await home.locator('#pv-race').inputValue(),homeDay+'|??|8');
 });
 await check('V2 direct detail tab retains race and separates unavailable result',async()=>{
   await home.goto(jraUrl+'&tab=result');
   await home.waitForFunction(()=>!document.querySelector('#v2-result').hidden);
   assert.equal(await home.locator('#race').inputValue(),jraKey);
   await waitText(home,'#v2-result','正式結果公開フィードは未接続');
   assert.equal(await home.locator('#request-panel').isVisible(),false);
   await home.reload();
   await home.waitForFunction(()=>!document.querySelector('#v2-result').hidden);
   assert.equal(await home.locator('#race').inputValue(),jraKey);
   await home.locator('#today').click();
   assert.equal(await home.locator('#v2-race-tabs').isVisible(),false);
   assert.equal(new URL(home.url()).searchParams.has('tab'),false);
 });
 await check('V2 inline daily result exact field and hold cases',async()=>{
   const r=homeBoard.races[0], original=structuredClone(r);
   try{
     for(const n of [7,9]){
       r.expectedCount=n;
       r.entries=Array.from({length:n},(_,i)=>({number:i+1,name:'合成選手'+(i+1),prefecture:'静岡',period:'115'}));
       r.results=r.entries.map(e=>({...e,finish:String(n-e.number+1),method:'差',exception:null,sourceUrl:'https://example.org/result',capturedAt:homeDay+' 18:00 JST'})).reverse();
       await home.goto(kiUrl+'&tab=result');
       await waitText(home,'#v2-daily-result-status','日次結果 '+n+'車の表示条件を確認');
       assert.equal(await home.locator('#v2-daily-result-table tbody tr').count(),n);
       assert.deepEqual(await home.locator('#v2-daily-result-table tbody tr').first().locator('td').allTextContents(),['1','合成選手1',String(n),'差','—']);
       assert.equal(await home.locator('#request-panel').isVisible(),false);
       assert.ok(await home.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
       await home.locator('[data-race-tab=prediction]').click();
       assert.equal(await home.locator('#v2-daily-result-table').isVisible(),false);
     }
     const complete=structuredClone(r.results);
     for(const bad of [complete.slice(1),[...complete.slice(1),complete[1]],complete.map((x,i)=>i?x:{...x,name:'別選手'}),complete.map((x,i)=>i?x:{...x,sourceUrl:'javascript:alert(1)'})]){
       r.results=bad;await home.goto(kiUrl+'&tab=result');
       await waitText(home,'#v2-daily-result-status','表示保留');
       assert.equal(await home.locator('#v2-daily-result-table tbody tr').count(),0);
     }
     r.results=[];await home.goto(kiUrl+'&tab=result');
     await waitText(home,'#v2-daily-result-status','未収録または未取得');
     assert.equal(await home.locator('#v2-daily-result-table tbody tr').count(),0);
   }finally{Object.assign(r,original);}
 });
 await check('V2 formal result real published fixture and fail closed',async()=>{
   const originalStart=homeBoard.windowStart, originalEnd=homeBoard.windowEnd, savedRaces=homeBoard.races.slice();
   try{
     const r=formalRace, day=r.date, code=r.key.split('|')[1];
     homeBoard.windowStart=[homeDay,day].sort()[0];homeBoard.windowEnd=[homeDay,day].sort().at(-1);
     const dailyRace={key:[day,r.track,Number(r.race)].join('|'),date:day,track:r.track,trackCode:code,race:Number(r.race),className:'',expectedCount:r.size,entries:[],results:[]};
     homeBoard.races.push(dailyRace);
     const exact=homeOrigin+'/index.html?'+new URLSearchParams({day,track:r.track,race:r.race});
     const before=formalRequests;
     await home.goto(exact);
     await home.waitForFunction(v=>document.querySelector('#one-race').value===v,JSON.stringify([r.track,Number(r.race)]));
     assert.equal(formalRequests,before,'formal result requested before opening result tab');
     await home.locator('[data-race-tab=result]').click();
     await waitText(home,'#v2-verified-status','Kドリームス単一原本確認済み');
     assert.equal(await home.locator('#v2-verified-table tbody tr').count(),r.size);
     assert.equal(await home.locator('#v2-daily-result-table tbody tr').count(),0);
     // Both existing key formats must resolve to the same canonical result and prediction links.
     for(const key of [[day,r.track,Number(r.race)].join('|'),r.key]){
       dailyRace.key=key;
       await home.goto(exact+'&tab=result');
       await waitText(home,'#v2-verified-status','Kドリームス単一原本確認済み');
       assert.equal(await home.locator('#v2-verified-table tbody tr').count(),r.size);
       assert.equal(new URL(await home.locator('#v2-formal-result-link').getAttribute('href'),home.url()).searchParams.get('key'),r.key);
       assert.equal(new URL(await home.locator('#v2-detail-saved').getAttribute('href'),home.url()).searchParams.get('raceId'),r.key);
       assert.equal(await home.locator('#v2-daily-result-table tbody tr').count(),0);
     }
     await home.goto(homeOrigin+'/race-result-detail.html?'+new URLSearchParams({key:r.key}));
     await waitText(home,'#status','Kドリームス単一原本確認済み');
     assert.equal(await home.locator('#content table').first().locator('tbody tr').count(),r.size);
     const missing=homeBoard.races[0];const oldCode=missing.trackCode;
     try{
       missing.trackCode='98';
       assert.ok(!formalIndex.races.some(x=>x.key===homeDay+'|98|8'));
       await home.goto(kiUrl+'&tab=result');
       await waitText(home,'#v2-verified-status','正式公開結果は未収録');
       assert.equal(await home.locator('#v2-verified-table tbody tr').count(),0);
     }finally{missing.trackCode=oldCode;}
     failFormal=true;
     await home.goto(exact+'&tab=result');
     await waitText(home,'#v2-verified-status','照合に失敗');
     assert.equal(await home.locator('#v2-verified-table tbody tr').count(),0);
   }finally{failFormal=false;homeBoard.windowStart=originalStart;homeBoard.windowEnd=originalEnd;homeBoard.races=savedRaces;}
 });
 await check('V2 homes no uncaught browser exceptions',async()=>assert.deepEqual(homeErrors,[]));
 await home.close();
 await check('no uncaught browser exceptions',async()=>assert.deepEqual(errors,[]));
 console.log('SAVED_PREDICTIONS_BROWSER_PASS '+count);
}finally{if(browser)await browser.close();await new Promise(r=>server.close(r));}
