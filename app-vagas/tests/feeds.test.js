import test from 'node:test';
import assert from 'node:assert/strict';
import {DAILY_JOBS,SEED_JOBS} from '../public/seed.js';
import {PROFILE_AREAS,loadState,saveJobs,serializeJobs,parseBackupState,validateJobs} from '../public/store.js';
import {feedKeys,mergeCuratedJobs,mergeFeedJobs,requestFeeds,FEED_CACHE_KEY} from '../public/feeds.js';

const feed={...SEED_JOBS[0],id:'feed-remotive-1',company:'Nova empresa',title:'Junior Data Analyst',url:'https://remotive.com/remote-jobs/1',source:'Remotive',message:'',notes:'',status:'Nova',appliedAt:''};
const payload={jobs:[feed],sources:[{name:'Remotive',ok:true},{name:'Jobicy',ok:true}],checkedAt:'2026-12-09T12:00:00Z'};
function storage(){const m=new Map();return {getItem:k=>m.get(k)??null,setItem:(k,v)=>m.set(k,v)};}

test('um navegador novo carrega a seleção inicial e só acrescenta vagas diárias dentro do prazo',()=>{
  const initial=loadState(storage(),SEED_JOBS);
  assert.ok(initial.jobs.every(job=>!DAILY_JOBS.some(daily=>daily.id===job.id)));
  const onVerificationDay=mergeCuratedJobs(initial.jobs,DAILY_JOBS,initial.dismissedFeedKeys,'2026-12-11');
  const added=onVerificationDay.jobs.slice(initial.jobs.length);
  assert.equal(added.length,DAILY_JOBS.length);
  assert.deepEqual([...new Set(added.map(job=>job.area))].sort(),[...PROFILE_AREAS].sort());
  assert.ok(added.every(job=>job.status==='Nova' && !job.appliedAt && job.message.length>200));
  const later=mergeCuratedJobs(initial.jobs,DAILY_JOBS,initial.dismissedFeedKeys,'2027-02-26');
  assert.deepEqual(later.jobs,[...initial.jobs,...validateJobs(DAILY_JOBS.filter(job=>!job.deadline))]);
});

test('a seleção diária acrescenta vagas ao histórico sem alterar inscrições, notas ou dispensas',()=>{
  const [first,dismissed,...remaining]=DAILY_JOBS;
  const existing=validateJobs([{...first,id:'manual-1',url:first.url+'?utm_source=manual',status:'Aplicada',notes:'Acompanhar',appliedAt:'2026-12-10T12:00:00Z'}]);
  const blocked=feedKeys(dismissed);
  const merged=mergeCuratedJobs(existing,DAILY_JOBS,blocked,'2026-12-11');
  assert.deepEqual(merged.jobs,[...existing,...validateJobs(remaining)]);
  assert.equal(merged.added,remaining.length);
  assert.deepEqual(mergeCuratedJobs(merged.jobs,DAILY_JOBS,blocked,'2026-12-11'),{jobs:merged.jobs,added:0,limited:false});
});

test('uma seleção diária vazia, inválida, vencida ou da Metalfrio não muda as vagas salvas',()=>{
  const existing=validateJobs([SEED_JOBS[0]]);
  const dated=DAILY_JOBS.find(job=>job.deadline);
  const candidates=[null,{...dated,url:'javascript:alert(1)'},{...dated,deadline:'2026-12-09'},{...dated,company:'Metalfrío'}];
  for(const incoming of [[],candidates]){
    assert.deepEqual(mergeCuratedJobs(existing,incoming,[],'2026-12-10'),{jobs:existing,added:0,limited:false});
  }
});

test('merge only appends: original applications, edits, dates, manual jobs stay byte-for-byte intact',()=>{
  const existing=validateJobs([{...SEED_JOBS[0],status:'Entrevista',notes:'Minha nota',message:'Editada',appliedAt:'2026-12-09T12:00:00Z'},feed]);
  existing[1].title='Título editado';existing[1].notes='Não sobrescrever';
  const before=JSON.stringify(existing);
  const merged=mergeFeedJobs(existing,[{...feed,notes:'Não usar',status:'Recusada'},{...feed,id:'feed-remotive-2',company:'Outra',url:'https://remotive.com/remote-jobs/2'}]);
  assert.equal(merged.added,1);
  assert.equal(JSON.stringify(merged.jobs.slice(0,2)),before);
  assert.equal(merged.jobs.at(-1).status,'Nova');
  assert.equal(merged.jobs.at(-1).notes,'');
});

test('repeat refresh and cross-provider duplicates never multiply the same company/role',()=>{
  const duplicates=[feed,{...feed,id:'feed-jobicy-9',source:'Jobicy',url:'https://jobicy.com/jobs/9'},{...feed,id:'feed-remotive-10',url:feed.url+'?utm_source=x'}];
  const once=mergeFeedJobs([],duplicates);
  assert.equal(once.added,1);
  assert.equal(mergeFeedJobs(once.jobs,duplicates).added,0);
  assert.equal(mergeFeedJobs([{...feed,id:'manual-1',source:''}],duplicates).added,0);
});

test('editing an application link preserves the original provider listing through storage and backup',()=>{
  for(const original of [feed,{...feed,id:'feed-jobicy-2',source:'Jobicy',url:'https://jobicy.com/jobs/2'}]) {
    const disk=storage();
    const [job]=mergeFeedJobs([], [original]).jobs;
    const edited={...job,url:'https://company.example/apply',notes:'Portal direto'};
    saveJobs(disk,[edited]);
    const restored=parseBackupState(serializeJobs(loadState(disk,[]).jobs)).jobs[0];
    assert.equal(restored.url,edited.url);
    assert.equal(restored.sourceUrl,original.url);
    assert.equal(restored.notes,edited.notes);
    const [invalid]=validateJobs([{...edited,sourceUrl:'https://evil.example/fake-source'}]);
    assert.equal(invalid.sourceUrl,'');
  }
});

test('deleted items do not return after reload or backup restore; old backups remain compatible',()=>{
  const disk=storage();
  saveJobs(disk,SEED_JOBS,{dismissedFeedKeys:feedKeys(feed)});
  const state=loadState(disk,[]);
  assert.equal(mergeFeedJobs(state.jobs,[feed],state.dismissedFeedKeys).added,0);
  assert.deepEqual(parseBackupState(serializeJobs(state.jobs,state)),state);
  const legacy=parseBackupState(JSON.stringify({version:1,jobs:SEED_JOBS}));
  assert.deepEqual(legacy.dismissedFeedKeys,[]);
});

test('an accepted 2,000-character link can be dismissed, persisted and matched again',()=>{
  const url=feed.url.padEnd(2000,'a');
  const [job]=validateJobs([{...feed,url}]);
  const disk=storage();
  const remembered=feedKeys(job);
  saveJobs(disk,[],{dismissedFeedKeys:remembered});
  const state=loadState(disk,[]);
  assert.deepEqual(state.jobs,[]);
  assert.deepEqual(state.dismissedFeedKeys,remembered);
  const renamed={...job,id:'feed-remotive-renamed',company:'Another company',title:'Another title',url:url+'?utm_source=test#apply'};
  assert.equal(mergeFeedJobs([], [renamed],state.dismissedFeedKeys).added,0);
  assert.equal(mergeFeedJobs([], [{...renamed,url:url.slice(0,-1)+'b'}],state.dismissedFeedKeys).added,1);
});

test('Metalfrio, malformed rows and missing attribution are excluded without losing valid jobs',()=>{
  const merged=mergeFeedJobs(SEED_JOBS,[null,{}, {...feed,company:'Metalfrío'}, {...feed,source:''}, {...feed,url:'javascript:alert(1)'},feed]);
  assert.equal(merged.added,1);
  assert.equal(merged.jobs.length,10);
});

test('storage capacity and empty results never truncate saved jobs',()=>{
  const jobs=Array.from({length:2000},(_,i)=>({...feed,id:`manual-${i}`,company:`Empresa ${i}`,url:`https://example.com/${i}`}));
  const merged=mergeFeedJobs(jobs,[feed]);
  assert.equal(merged.limited,true);assert.deepEqual(merged.jobs,jobs);
  assert.deepEqual(mergeFeedJobs(jobs,[]).jobs,jobs);
});

test('cache reuses successful responses for six hours, then fetches again',async()=>{
  const disk=storage();let calls=0;
  const fetcher=async()=>{calls++;return {ok:true,json:async()=>payload};};
  await requestFeeds(disk,fetcher,1000);
  assert.equal((await requestFeeds(disk,fetcher,2000)).localCache,true);
  assert.equal(calls,1);
  await requestFeeds(disk,fetcher,1000+6*60*60*1000);
  assert.equal(calls,2);
});

test('a warm server response does not extend the browser cache beyond six hours from the source check',async()=>{
  const disk=storage();let calls=0;
  const checkedAt=Date.parse(payload.checkedAt),hour=60*60*1000;
  const fetcher=async()=>{calls++;return {ok:true,json:async()=>payload};};
  await requestFeeds(disk,fetcher,checkedAt+5*hour);
  assert.equal((await requestFeeds(disk,fetcher,checkedAt+5.5*hour)).localCache,true);
  await requestFeeds(disk,fetcher,checkedAt+6*hour);
  assert.equal(calls,2);
});

test('network errors, invalid JSON and total provider failure leave persisted applications untouched',async()=>{
  const disk=storage();saveJobs(disk,SEED_JOBS);
  const before=JSON.stringify(loadState(disk,[]));
  for(const fetcher of [async()=>{throw new Error('offline');},async()=>({ok:true,json:async()=>{throw new Error('bad JSON');}}),async()=>({ok:false,json:async()=>({jobs:[],sources:[{ok:false}]})})])await assert.rejects(requestFeeds(disk,fetcher));
  assert.equal(JSON.stringify(loadState(disk,[])),before);
});

test('partial success is usable and not cached as a full success',async()=>{
  const disk=storage();const partial={...payload,sources:[{name:'Remotive',ok:true},{name:'Jobicy',ok:false}]};
  const result=await requestFeeds(disk,async()=>({ok:true,json:async()=>partial}));
  assert.equal(result.jobs.length,1);assert.equal(disk.getItem(FEED_CACHE_KEY),null);
});

test('an invalid exclusion history never overwrites the original backup',()=>{
  const disk=storage();saveJobs(disk,SEED_JOBS);
  const before=loadState(disk,[]);
  assert.throws(()=>saveJobs(disk,SEED_JOBS,{dismissedFeedKeys:'invalid'}));
  assert.deepEqual(loadState(disk,[]),before);
});
