import test from 'node:test';
import assert from 'node:assert/strict';
import {SEED_JOBS} from '../public/seed.js';
import {STORAGE_KEY,validateJobs} from '../public/store.js';
import {CATALOG_CACHE_KEY,FEED_CACHE_KEY,requestFeeds} from '../public/feeds.js';
import {VISITOR_KEY,memberKey,loadVisitorJobs,saveVisitorJobs,trackVisitorJob} from '../public/catalog-state.js';
import {createSync} from '../public/sync.js';
const storage=()=>{const values=new Map();return {getItem:key=>values.get(key)??null,setItem:(key,value)=>values.set(key,value)};};

test('guest and each member use separate keys and never read or overwrite the owner history',()=>{
  const disk=storage();disk.setItem(STORAGE_KEY,'PRIVATE OWNER BYTES');
  assert.deepEqual(loadVisitorJobs(disk),[]);
  const jobs=trackVisitorJob([],SEED_JOBS[0],'Aplicada','2026-12-10T12:00:00.000Z');
  saveVisitorJobs(disk,jobs);
  saveVisitorJobs(disk,[{...jobs[0],status:'Entrevista'}],{},memberKey('alice'));
  assert.equal(loadVisitorJobs(disk)[0].status,'Aplicada');
  assert.equal(loadVisitorJobs(disk,memberKey('alice'))[0].status,'Entrevista');
  assert.deepEqual(loadVisitorJobs(disk,memberKey('bruno')),[]);
  assert.equal(disk.getItem(STORAGE_KEY),'PRIVATE OWNER BYTES');
  const corrupt='not JSON';disk.setItem(VISITOR_KEY,corrupt);
  assert.throws(()=>loadVisitorJobs(disk));assert.equal(disk.getItem(VISITOR_KEY),corrupt);
});
test('visitor status tracking preserves dates, avoids duplicates, and saved jobs outlive catalog disappearance',()=>{
  const disk=storage(),now='2026-12-10T12:00:00.000Z';
  const once=trackVisitorJob([],SEED_JOBS[0],'Aplicada',now);
  const twice=trackVisitorJob(once,SEED_JOBS[0],'Entrevista');
  assert.equal(twice.length,1);assert.equal(twice[0].appliedAt,now);
  saveVisitorJobs(disk,twice);assert.equal(loadVisitorJobs(disk)[0].status,'Entrevista');
  const reset=trackVisitorJob(twice,SEED_JOBS[0],'Nova');assert.equal(reset[0].appliedAt,'');
});
test('general catalogue cache and endpoint never reuse profile data or send owner credentials',async()=>{
  const disk=storage(),now=Date.now();disk.setItem(FEED_CACHE_KEY,JSON.stringify({savedAt:now,data:{jobs:SEED_JOBS,sources:[{ok:true}]}}));
  let calls=0;
  const general={jobs:[],sources:[{name:'Remotive',ok:true}],checkedAt:new Date(now).toISOString()};
  const fetcher=async(url,options)=>{calls++;assert.equal(url,'/api/catalog');assert.equal(options.credentials,'omit');return {ok:true,json:async()=>general};};
  assert.deepEqual((await requestFeeds(disk,fetcher,now,{catalog:true})).jobs,[]);
  await requestFeeds(disk,fetcher,now+1000,{catalog:true});assert.equal(calls,1);
  assert.ok(disk.getItem(CATALOG_CACHE_KEY));assert.ok(disk.getItem(FEED_CACHE_KEY).includes(SEED_JOBS[0].message));
});
test('member sync carries the account guard and never calls the owners sync endpoint',async()=>{
  let state={jobs:validateJobs([]),dismissedFeedKeys:[]};
  const engine=createSync({seed:[],account:'alice',endpoint:'/api/member/sync',read:()=>state,write:next=>{state=next;},status:()=>{},fetcher:async(url,options)=>{
    assert.equal(url,'/api/member/sync');assert.equal(options.headers['X-Account'],'alice');
    return {ok:true,json:async()=>options.method==='GET'?{configured:true,state:null,revision:null}:{configured:true,revision:'new'}};
  }});
  await engine.run();assert.equal(state.jobs.length,0);
});
