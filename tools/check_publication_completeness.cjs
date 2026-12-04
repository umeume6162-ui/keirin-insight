#!/usr/bin/env node
'use strict';
// Offline integrity check. This does not claim external source agreement;
// the evidence records must be checked against their original sites separately.
const fs=require('node:fs');
const assert=require('node:assert/strict');
const load=name=>JSON.parse(fs.readFileSync(name,'utf8'));
// Execute the same official-direct rule used by browsers.
const vm=require('node:vm');
const sandbox={window:{fetch:async()=>{throw Error('offline check')}},URL};
vm.runInNewContext(fs.readFileSync(require('node:path').join(__dirname,'../verified-publication-guard-v138.js'),'utf8'),sandbox);
const siteGuard=sandbox.window.KIVerified;
const directRiderEvidence=siteGuard.directRiderEvidence;
const testSource='https://www.keirin.jp/pc/racerprofile?snum=000001';
const testRider={id:'000001',name:'試験',prefecture:'東京',period:'99',verifiedDate:'2026-12-04',source:testSource,officialVerification:{status:'verified',source:testSource,method:'keirin_jp_direct_verified',fields:['name','prefecture','period','id'],matchingSources:[testSource],sourceProof:{kind:'direct_official_profile_html',evidenceRef:'OFFICIAL-ID-20261204-000001',profileSha256:'0'.repeat(64),retrievedAt:'2026-12-04T21:00:00+09:00'}}};
assert.ok(directRiderEvidence(testRider),'official direct synthetic acceptance');
for(const bad of [
 x=>{x.id='1'},x=>{x.id='000002'},x=>{x.officialVerification.source='https://example.com/pc/racerprofile?snum=000001'},
 x=>{x.officialVerification.source+='&other=1'},x=>{x.officialVerification.matchingSources.push('https://example.com/')},
 x=>{delete x.officialVerification.sourceProof},x=>{x.officialVerification.sourceProof.evidenceRef='OFFICIAL-ID-20261204-000002'},
 x=>{x.officialVerification.sourceProof.profileSha256='missing'},
 x=>{x.officialVerification.sourceProof.retrievedAt='2026-12-04T13:00:00Z'}
]){const candidate=structuredClone(testRider);bad(candidate);assert.ok(!directRiderEvidence(candidate),'strict official direct rejection');}
const ids=load('verified-rider-ids-feed-v1.json');
const races=load('comparison-races-v1.json');
const official=load('verified-results-feed-v1.json');
const full=load('verified-rider-results-feed-v1.json');
const lines=load('verified-line-snapshots-feed-v1.json');
const domain=u=>{try{return new URL(u).hostname.replace(/^www\./,'')}catch{return ''}};
const requireUrl=u=>{assert.match(u,/^https:\/\//);assert.ok(domain(u),'invalid site URL')};
const kdSource=u=>/^https:\/\/keirin\.kdreams\.jp\//.test(String(u||''));
const kdEvidence=r=>{const e=r.officialVerification,p=e?.sourceProof;return e?.status==='verified'&&e?.method==='kdreams_single_source_verified'&&kdSource(e.source)&&Array.isArray(e.matchingSources)&&e.matchingSources.length===1&&e.matchingSources[0]===e.source&&p&&['live_html','preserved_original_html'].includes(p.kind)&&/^\d{4}-\d\d-\d\d$/.test(p.retrievedDate)&&typeof p.evidenceRef==='string'&&p.evidenceRef.trim().length>8};
const fallbackEvidence=r=>{const e=r.officialVerification,p=e?.sourceProof;return e?.status==='verified'&&e?.method==='fallback_source_verified'&&/^https:\/\/(?:www\.chariloto\.com\/keirin\/results\/|keirin\.netkeiba\.com\/race\/result\/)/.test(String(e.source||''))&&Array.isArray(e.matchingSources)&&e.matchingSources.length===1&&e.matchingSources[0]===e.source&&p?.kind==='live_html'&&p?.sourceTier==='other_media'&&/^\d{4}-\d\d-\d\d$/.test(p.retrievedDate)&&typeof p.evidenceRef==='string'&&p.evidenceRef.length>8&&/^https:\/\/github\.com\/.+\/actions\/runs\/\d+$/.test(String(p.runUrl||''))};
assert.equal(ids.summary.rows,ids.riders.length);
const idset=new Set(),personset=new Set();
const trial=structuredClone(ids);trial.riders.push(testRider);trial.summary.rows++;
assert.doesNotThrow(()=>siteGuard.validate(official,full,trial,lines),'official direct and legacy IDs coexist in browser bundle');
trial.riders.push(structuredClone(testRider));trial.summary.rows++;
assert.throws(()=>siteGuard.validate(official,full,trial,lines),/選手ID・照合根拠・重複/);
for(const x of ids.riders){
 assert.match(x.id,/^\d{6}$/);assert.ok(x.name.trim()&&x.prefecture.trim());assert.match(x.period,/^\d+$/);
 assert.equal(x.officialVerification?.status,'verified');
 assert.deepEqual(new Set(x.officialVerification.fields),new Set(['name','prefecture','period','id']));
 if(x.officialVerification.method==='keirin_jp_direct_verified'){
   assert.ok(directRiderEvidence(x),'direct rider ID evidence mismatch');
 }else{
   assert.equal(x.officialVerification.method,'two_distinct_sites_agree');
   const sources=x.officialVerification.matchingSources;
   assert.ok(Array.isArray(sources)&&sources.length>=2);
   for(const u of sources)requireUrl(u);
   assert.ok(new Set(sources.map(domain)).size>=2,'same source domain');
   assert.ok(sources.some(s=>s.includes(x.id)),'missing identity-linked evidence URL');
 }
 assert.ok(!idset.has(x.id),'duplicate id');idset.add(x.id);
 const pk=[x.name.replace(/\s/g,''),x.prefecture.replace(/県|府|都$/g,''),x.period].join('|');
 assert.ok(!personset.has(pk),'duplicate identity');personset.add(pk);
}
assert.equal(races.summary.races,races.races.length);
assert.equal(races.summary.finishers,races.races.reduce((sum,r)=>sum+r.finishers.length,0));
const racekeys=new Set();
for(const r of races.races){
 assert.ok(!racekeys.has(r.key),'duplicate race');racekeys.add(r.key);
 assert.equal(r.key,[r.date,r.trackCode,r.race].join('|'));
 assert.ok([7,9].includes(r.finishers.length));
 assert.equal(r.resultAgreement,'all_required_comparison_fields_two_sites_agree');
 assert.equal(r.formation?.state,'two_site_agreement_recorded');
 assert.equal(r.formation?.type,'pre_race_published_prediction');
 assert.ok(Array.isArray(r.formation.sources)&&r.formation.sources.length>=2);
 r.formation.sources.forEach(requireUrl);
 assert.ok(new Set(r.formation.sources.map(domain)).size>=2,'not two source domains');
 const nums=r.finishers.map(x=>x.number),formed=r.formation.groups.flat();
 assert.equal(new Set(nums).size,nums.length);
 assert.equal(new Set(formed).size,formed.length);
 assert.deepEqual(nums.slice().sort((a,b)=>a-b),formed.slice().sort((a,b)=>a-b));
 // Numeric places and non-finishing statuses are different data types. Never fill in
 // a missing placing simply to make the expected rider count match.
 const ranks=r.finishers.filter(x=>/^\d+$/.test(String(x.finish||''))).map(x=>Number(x.finish));
 assert.equal(new Set(ranks).size,ranks.length,'duplicate numeric finish');
 assert.ok(ranks.every(n=>n>=1&&n<=r.finishers.length),'finish outside field');
 const statusValues=new Set(['欠車','取消','失格','落車棄権','途中棄権','棄権']);
 for(const x of r.finishers){
   assert.ok(x.name&&x.prefecture&&x.period&&x.riderClass,'missing rider identity');
   assert.ok('margin' in x&&'winningMethod' in x&&'startBack' in x&&'exception' in x,'missing comparison column');
   if(/^\d+$/.test(String(x.finish||''))){assert.ok(x.lastLap,'missing numeric finisher lap')}
   else{
     assert.ok(statusValues.has(String(x.finish)),'unverified or ambiguous finish status');
     assert.equal(x.exception,x.finish,'exception status mismatch');
     assert.ok(Array.isArray(x.exceptionSourceUrls)&&new Set(x.exceptionSourceUrls.map(domain)).size>=2,'exception requires two distinct source domains');
   }
 }
}
assert.equal(official.summary.races,official.races.length);
assert.equal(full.summary.rows,full.rows.length);
assert.equal(official.summary.rider_rows,full.rows.length);
assert.equal(lines.summary.races,lines.races.length);
assert.equal(lines.summary.rider_rows,lines.races.reduce((n,r)=>n+r.riders.length,0));
assert.equal(full.summary.races,official.summary.races);
assert.equal(official.summary.rider_rows,full.rows.length);
const contestedGroups=x=>{
 if(x.lineMode!=='contested')return null;
 if(typeof x.originalFormation!=='string'||!Array.isArray(x.forecastSlots)||!x.forecastSlots.length||!/^https:\/\//.test(String(x.formatEvidenceUrl||''))||!x.officialVerification?.matchingSources?.includes(x.formatEvidenceUrl))throw Error('競り原文・出典不備');
 const groups=x.forecastSlots;
 if(groups.some(g=>!Array.isArray(g)||!g.length||Array.isArray(g[0])||g.some(v=>Array.isArray(v)?v.length<2||v.some(n=>!Number.isInteger(n)||n<1||n>x.size):!Number.isInteger(v)||v<1||v>x.size))||!groups.some(g=>g.some(Array.isArray)))throw Error('競り位置不備');
 const raw=x.originalFormation.replace(/[①②③④⑤⑥⑦⑧⑨]/g,c=>String('①②③④⑤⑥⑦⑧⑨'.indexOf(c)+1)).normalize('NFKC').replace(/\s/g,'');
 const canonical=groups.map(g=>g.map(v=>Array.isArray(v)?'('+v.join('')+')':String(v)).join('')).join('/');
 if(raw!==canonical)throw Error('競り元表記不一致');
 if(x.forecastGroups!==undefined||x.riders.some(r=>r.line!==undefined&&r.line!==null))throw Error('競りを通常ラインに変換不可');
 return groups.map(g=>g.flat());
};
const groupsAreValid=groups=>Array.isArray(groups)&&groups.every(g=>Array.isArray(g)&&g.length&&g.every(n=>Number.isInteger(Number(n))));
const guest=(race,n,name)=>{const list=race?.invitedRiders;if(!Array.isArray(list))return false;const p=list.find(x=>Number(x.number)===Number(n));const norm=v=>String(v??'').replace(/[\s\u3000]/g,'');return !!p&&p.kind==='foreign_invited'&&!!norm(name)&&norm(p.name)===norm(name)&&norm(p.entryName)===norm(name)&&/^https:\/\//.test(String(p.entryUrl||''))&&/^https:\/\//.test(String(p.statusSourceUrl||''))&&typeof p.evidenceRef==='string'&&p.evidenceRef.trim().length>8};
const fieldIndex=Object.fromEntries(full.columns.map((k,i)=>[k,i]));
// Match rider-records-live.html: distinct name (without whitespace), prefecture and period.
const uniqueResultRiders=new Set(full.rows.map(row=>[String(row[fieldIndex.name]??'').replace(/[\s\u3000]/g,''),row[fieldIndex.prefecture],row[fieldIndex.period]].join('|')));
assert.equal(full.summary.riders,uniqueResultRiders.size,'published unique rider count mismatch');
const raceByKey=new Map(official.races.map(r=>[r.key,r]));
const verifiedRaceKeys=new Set();
for(const race of official.races){
 const key=[race.date,String(race.track_code),Number(race.race)].join('|');
 assert.equal(race.key,key,'published race key mismatch');
 assert.ok(!verifiedRaceKeys.has(key),'duplicate published race');verifiedRaceKeys.add(key);
 assert.ok([7,9].includes(race.size),'verified result size must be 7 or 9');
 // Publication-facing provenance is checked here, not repeated by the mobile UI test.
 const isKD=kdEvidence(race),isFallback=fallbackEvidence(race),isSingle=isKD||isFallback;
 if(!isSingle)assert.ok(['rider_comments_and_published_forecast','published_forecast'].includes(race.preRaceFormation?.basis),'missing forecast heading provenance');
 assert.equal(race.officialVerification?.status,'verified');
 assert.ok(isSingle||race.officialVerification?.method==='two_distinct_sites_agree','unknown verification method');
 const rs=race.officialVerification.matchingSources||[];
 if(isSingle)assert.deepEqual(rs,[race.officialVerification.source],'single-source proof must have one source');
 else assert.ok(new Set(rs.map(domain)).size>=2,'legacy result needs two sources');
 rs.forEach(requireUrl);
 const riderRows=full.rows.filter(row=>[row[fieldIndex.date],String(row[fieldIndex.trackCode]),Number(row[fieldIndex.race])].join('|')===key);
 assert.equal(riderRows.length,race.size,'published result must contain entire field');
 const cars=riderRows.map(row=>Number(row[fieldIndex.number]));
 assert.equal(new Set(cars).size,race.size,'duplicate result car');
 for(const row of riderRows){
  assert.equal(row.length,full.columns.length,'result row width');
  assert.ok(rs.includes(row[fieldIndex.sourceUrl]),'rider result URL not in verified result sources');
  if(isKD)assert.ok(kdSource(row[fieldIndex.sourceUrl]),'K-Dreams result has foreign source');
  if(isFallback)assert.equal(row[fieldIndex.sourceUrl],race.officialVerification.source,'fallback result URL must be observed source');
  for(const mandatory of (isSingle?['name','prefecture','period','finishRaw','riderClass']:['name','prefecture','period','finishRaw','riderClass','lastLapRaw'])){
   if(guest(race,row[fieldIndex.number],row[fieldIndex.name])&&['prefecture','period','riderClass'].includes(mandatory))continue;
   assert.ok(String(row[fieldIndex[mandatory]]??'').trim(),'missing verified rider field: '+mandatory);
  }
 }
}
// Result verification and lineup forecasts are independent publications.
// Legacy complete two-site lines are preserved; a future single-site forecast
// may publish without a verified result, but must include source proof and
// all 7/9 car identities. Do not pretend the medium predicts the actual lineup.
const forecastSource=x=>{const e=x.officialVerification,p=e?.sourceProof;return e?.status==='verified'&&e?.method==='published_single_source_forecast'&&e?.forecastType==='media_prediction'&&e.matchingSources?.length===1&&e.matchingSources[0]===e.source&&p?.kind==='published_pre_race_forecast'&&/^\d{4}-\d\d-\d\d$/.test(String(p.retrievedDate))&&typeof p.evidenceRef==='string'&&p.evidenceRef.trim().length>8&&typeof p.provider==='string'&&p.provider.trim().length>0};
const seenLineKeys=new Set();
for(const line of lines.races){
 const e=line.officialVerification,key=[line.date,String(line.trackCode),Number(line.race)].join('|');
 assert.equal(line.id,key,'line forecast must have race identity key');
 assert.equal(line.key||key,key,'line key mismatch');
 assert.ok(!seenLineKeys.has(key),'duplicate forecast race');seenLineKeys.add(key);
 assert.match(line.date,/^\d{4}-\d\d-\d\d$/);
 assert.ok(line.track&&/^\d{2}$/.test(String(line.trackCode)));
 assert.ok(Number.isInteger(Number(line.race))&&Number(line.race)>=1&&Number(line.race)<=12);
 assert.ok([7,9].includes(line.size)&&line.riders.length===line.size);
 assert.ok(/^\d{4}-\d\d-\d\d$/.test(line.verifiedDate));
 assert.equal(e?.status,'verified');
 const legacy=e.method==='two_distinct_sites_agree',single=forecastSource(line);
 assert.ok(legacy||single||(e.method==='kdreams_single_source_verified'&&kdEvidence(line)),'line forecast provenance');
 const sourceList=e.matchingSources||[];
 if(legacy)assert.ok(new Set(sourceList.map(domain)).size>=2,'legacy line sources');
 if(single)assert.deepEqual(sourceList,[e.source],'single forecast source');
 if(e.method==='kdreams_single_source_verified')assert.ok(kdSource(e.source),'legacy K-Dreams source');
 sourceList.forEach(requireUrl);
 const groups=contestedGroups(line)||line.forecastGroups;
 assert.ok(groupsAreValid(groups),'line groups incomplete');
 assert.ok(line.lineMode===undefined||['no_line','line','contested'].includes(line.lineMode),'unknown line mode');
 if(line.lineMode==='no_line'){const x=line;assert.ok(x.lineMode==='no_line'&&['girls','advance','other_individual'].includes(x.raceFormat)&&typeof x.originalFormation==='string'&&x.originalFormation.trim().length>0&&typeof x.formatEvidenceUrl==='string'&&/^https:\/\//.test(x.formatEvidenceUrl),'no-line race format proof missing');assert.ok(line.forecastGroups.every(g=>g.length===1),'individual race must use singleton groups');}
 const cars=groups.flat().map(Number),expected=Array.from({length:line.size},(_,i)=>i+1);
 assert.equal(cars.length,line.size,'forecast must cover all cars');
 assert.deepEqual(cars.slice().sort((a,b)=>a-b),expected,'missing/duplicate forecast cars');
 assert.deepEqual(line.riders.map(x=>Number(x.number)).sort((a,b)=>a-b),expected,'missing/duplicate riders');
 for(const rider of line.riders){
  assert.ok(String(rider.name||'').trim()&&(guest(line,rider.number,rider.name)||(String(rider.prefecture||'').trim()&&/^\d+$/.test(String(rider.period)))));
  const grp=groups.find(g=>g.map(Number).includes(Number(rider.number)));
  assert.ok(grp,'rider group missing');
  if(line.lineMode!=='contested'){assert.ok(Array.isArray(rider.line));assert.deepEqual(rider.line.map(Number),grp.map(Number),'rider forecast order differs');}
 }
 const race=raceByKey.get(key);
 if(race){
  assert.equal(race.track,line.track,'linked track mismatch');
  assert.equal(race.size,line.size,'linked race car count mismatch');
  const linkedRows=full.rows.filter(row=>[row[fieldIndex.date],String(row[fieldIndex.trackCode]),Number(row[fieldIndex.race])].join('|')===key);
  for(const rider of line.riders){
   const row=linkedRows.find(row=>Number(row[fieldIndex.number])===Number(rider.number));
   assert.ok(row,'linked rider missing');
   assert.equal(String(row[fieldIndex.name]).replace(/\s/g,''),String(rider.name).replace(/\s/g,''));
   if(!(guest(race,rider.number,row[fieldIndex.name])&&guest(line,rider.number,rider.name)))assert.equal(String(row[fieldIndex.period]),String(rider.period));
  }
 }
}
console.log('OK: '+ids.riders.length+' rider IDs, '+races.races.length+' research races, '+races.summary.finishers+' finishers; verified official race stream '+official.races.length);
