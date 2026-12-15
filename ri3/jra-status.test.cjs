const {test}=require('node:test');
const assert=require('node:assert/strict');
const {validate}=require('./jra-status.js');
const now=Date.parse('2026-12-16T01:05:18+09:00');
const sample=()=>({schema:'ri3.jra.audit-status.v1',scope:'RI3_VERIFIED_LEDGER_COUNTS_ONLY',scheduled_acquisition_proven:false,audited_at:'2026-12-16T00:42:48+09:00',results:{verified_races:1,verified_runners:8},prerace:{verified_races:0,verified_runners:0}});
test('verified counts and source time',()=>{
  assert.deepEqual(validate(sample(),now),{races:1,runners:8,cards:0,cardRunners:0,time:sample().audited_at,stale:false});
});
test('stale evidence',()=>{
  assert.equal(validate(sample(),now+37*3600000).stale,true);
});
test('reject misleading and invalid feed',()=>{
  for(const patch of [{schema:'legacy'},{scope:'ALL_DATA'},{scheduled_acquisition_proven:true},{audited_at:'2026-12-17T01:00:00+09:00'},{audited_at:'invalid'},{results:{verified_races:0,verified_runners:8}},{results:{verified_races:1,verified_runners:19}},{results:{verified_races:-1,verified_runners:0}},{prerace:{verified_races:1.5,verified_runners:2}}]){
    assert.throws(()=>validate({...sample(),...patch},now));
  }
});
