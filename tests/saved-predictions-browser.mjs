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
const files=new Set(['saved-predictions.html','saved-predictions.js','site-ui.css']);
const server=createServer(async(req,res)=>{
 try{
  const name=new URL(req.url,'http://127.0.0.1').pathname.slice(1);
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
 await check('no uncaught browser exceptions',async()=>assert.deepEqual(errors,[]));
 console.log('SAVED_PREDICTIONS_BROWSER_PASS '+count);
}finally{if(browser)await browser.close();await new Promise(r=>server.close(r));}
