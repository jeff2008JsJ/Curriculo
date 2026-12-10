import test from 'node:test';
import assert from 'node:assert/strict';
import {SEED_JOBS} from '../public/seed.js';
import {STORAGE_KEY,validateJobs} from '../public/store.js';
import {CATALOG_CACHE_KEY,FEED_CACHE_KEY,mergeFeedJobs,requestFeeds} from '../public/feeds.js';
import {VISITOR_KEY,REMOTE_LOCATION,catalogLocationOptions,filterCatalogJobs,memberKey,loadVisitorJobs,saveVisitorJobs,trackVisitorJob} from '../public/catalog-state.js';
import {createSync,recordChanges,mergeStates} from '../public/sync.js';
const storage=()=>{const values=new Map();return {getItem:key=>values.get(key)??null,setItem:(key,value)=>values.set(key,value)};};
const jobAt=(location,fields={})=>({...SEED_JOBS[0],location,modalities:['Presencial'],title:'Auxiliar de Logística',area:'Logística/Operações',...fields});

test('PCD only combines with catalog filters and ignores non-boolean markers',()=>{
  const location='São Paulo, SP, Brasil';
  const match=jobAt(location,{pcd:true});
  const jobs=[match,jobAt(location,{pcd:false}),jobAt(location,{pcd:'true'}),jobAt(location),
    jobAt('Campinas, SP, Brasil',{pcd:true}),jobAt('São Paulo, AL, Brasil',{pcd:true}),
    jobAt(location,{pcd:true,title:'Conferente'}),jobAt(location,{pcd:true,modalities:['Híbrido']}),
    jobAt(location,{pcd:true,area:'Finanças e Administração'})];
  const fields={query:'auxiliar',area:'Logística/Operações',modality:'Presencial',uf:'SP',city:'sao paulo'};
  assert.deepEqual(filterCatalogJobs(jobs,{...fields,pcdOnly:true}),[match]);
  assert.deepEqual(filterCatalogJobs(jobs,fields),jobs.slice(0,4));
});

test('catalog feed merge normalizes PCD without changing personal job records',()=>{
  const raw=[true,'true',undefined].map((pcd,index)=>({...SEED_JOBS[0],pcd,
    id:`feed-remotive-${index}`,title:`Analista ${index}`,source:'Remotive',url:`https://remotive.com/jobs/${index}`}));
  assert.deepEqual(mergeFeedJobs([],raw,[],{catalog:true}).jobs.map(job=>job.pcd),[true,false,false]);
  assert.ok(mergeFeedJobs([],raw).jobs.every(job=>!Object.hasOwn(job,'pcd')));
});

test('state and city options use normalized Brazilian names and include remote separately',()=>{
  const jobs=[
    jobAt('Sao Paulo, SP, Brazil'),
    jobAt('São Paulo, São Paulo, Brasil'),
    jobAt('Híbrido · Campinas/SP, região central'),
    jobAt('São Paulo, AL, Brasil'),
    jobAt('Distrito Federal, Brasil'),
    jobAt('Remoto · Brasil, Espanha, Portugal',{modalities:['Remoto']}),
    jobAt(''),jobAt('Washington, DC, United States'),
  ];
  assert.deepEqual(catalogLocationOptions(jobs,'SP'),{
    ufs:[{value:'AL',label:'AL — Alagoas'},{value:'DF',label:'DF — Distrito Federal'},
      {value:'SP',label:'SP — São Paulo'},{value:REMOTE_LOCATION,label:'Remoto'}],
    cities:[{value:'campinas',label:'Campinas'},{value:'sao paulo',label:'São Paulo'}],
  });
  assert.deepEqual(catalogLocationOptions(jobs,REMOTE_LOCATION).cities,[]);
  assert.deepEqual(catalogLocationOptions(jobs,'DF').cities,[]);
  assert.deepEqual(filterCatalogJobs(jobs,{uf:'DF'}),[jobs[4]]);
});

test('Gupy location slugs match state and city filters and produce readable city options',()=>{
  const sp=jobAt('sao-paulo, sao-paulo, Brasil');
  const other=jobAt('sao-bernardo-do-campo, sao-paulo, Brasil');
  const natural=jobAt('São Bernardo do Campo, SP, Brasil');
  assert.deepEqual(catalogLocationOptions([sp,other],'SP'),{
    ufs:[{value:'SP',label:'SP — São Paulo'}],
    cities:[{value:'sao bernardo do campo',label:'Sao Bernardo do Campo'},{value:'sao paulo',label:'São Paulo'}],
  });
  const jobs=[sp,other,natural];
  assert.equal(catalogLocationOptions(jobs,'SP').cities[0].label,'São Bernardo do Campo');
  assert.deepEqual(filterCatalogJobs(jobs,{uf:'SP',city:'sao paulo'}),[sp]);
  assert.deepEqual(filterCatalogJobs(jobs,{uf:'SP',city:'sao bernardo do campo'}),[other,natural]);
});

test('location combines with search, area and modality; remote does not need a city',()=>{
  const sp=jobAt('São Paulo, São Paulo, Brasil');
  const jobs=[sp,jobAt('São Paulo, AL, Brasil'),jobAt('Campinas, SP, Brasil'),
    jobAt(sp.location,{title:'Assistente de Logística'}),jobAt(sp.location,{modalities:['Híbrido']}),
    jobAt(sp.location,{area:'Finanças e Administração'}),jobAt('',{modalities:['Remoto']}),
    jobAt(sp.location,{modalities:['Remoto','Híbrido']})];
  assert.deepEqual(filterCatalogJobs(jobs,{uf:'SP',city:'sao paulo',query:'auxiliar logística',
    area:'Logística/Operações',modality:'Presencial'}),[sp]);
  assert.deepEqual(filterCatalogJobs(jobs,{uf:REMOTE_LOCATION,query:'auxiliar',area:'Logística/Operações'}),
    [jobs[6],jobs[7]]);
  assert.deepEqual(filterCatalogJobs(jobs,{uf:REMOTE_LOCATION,modality:'Presencial'}),[]);
  assert.deepEqual(filterCatalogJobs(jobs),jobs);
});

test('same-company catalog roles in different cities remain visible without repeating a listing',()=>{
  const rows=['Belém, PA, Brasil','Salvador, BA, Brasil','Rio de Janeiro, RJ, Brasil'].map((location,i)=>({
    ...SEED_JOBS[0],id:`feed-gupy-${i}`,company:'Assaí',title:'Operador de Loja',
    source:'Gupy',url:`https://empresa.gupy.io/jobs/${i}`,location,modalities:['Presencial'],
  }));
  const repeated={...rows[0],id:'feed-gupy-99',url:rows[0].url+'?utm_source=portal'};
  const {jobs}=mergeFeedJobs([], [...rows,repeated],[],{catalog:true});
  assert.deepEqual(jobs.map(job=>job.location),rows.map(job=>job.location));
});

test('catalog filters can reach jobs past the saved-list limit',()=>{
  const rows=Array.from({length:2001},(_,i)=>jobAt(i===2000?'Santo André, SP, Brasil':'Campinas, SP, Brasil',{
    id:`feed-gupy-${i}`,title:`Operador de Loja ${i}`,url:`https://empresa.gupy.io/jobs/${i}`,source:'Gupy',
  }));
  const catalog=mergeFeedJobs([],rows,[],{catalog:true});
  assert.equal(catalog.jobs.length,2001);
  assert.deepEqual(filterCatalogJobs(catalog.jobs,{uf:'SP',city:'santo andre'}).map(job=>job.id),['feed-gupy-2000']);
  const personal=mergeFeedJobs([],rows);
  assert.equal(personal.jobs.length,2000);
  assert.equal(personal.limited,true);
});

test('Brazilian feed listings survive catalog import and visitor storage with their source and original link',()=>{
  const disk=storage();
  const rows=[
    {...SEED_JOBS[0],id:'feed-gupy-17',company:'Empresa',title:'Assistente de Logística',source:'Gupy',url:'https://empresa.gupy.io/job/abc',modalities:['Presencial'],area:'Logística/Operações'},
    {...SEED_JOBS[0],id:'feed-smartrecruiters-23',company:'Expeditors',title:'Auxiliar de Logística',source:'SmartRecruiters',url:'https://jobs.smartrecruiters.com/Expeditors/23',modalities:['Híbrido'],area:'Logística/Operações'},
  ];
  const {jobs}=mergeFeedJobs([], [...rows, {...rows[0],id:'feed-gupy-18',company:'Metalfrío'}]);
  saveVisitorJobs(disk,jobs);
  assert.deepEqual(loadVisitorJobs(disk).map(job=>[job.source,job.sourceUrl]),rows.map(row=>[row.source,row.url]));
  assert.equal(validateJobs([{...rows[0],sourceUrl:'https://gupy.io.example/job/abc'}])[0].sourceUrl,'');
});

test('Metalfrio listings remain searchable and keep their Pandapé attribution only in the public feed',()=>{
  const url='https://metalfriosolutions.pandape.infojobs.com.br/Detail/123';
  const row=jobAt('São Paulo, SP, Brasil',{id:'feed-pandapé-123',company:'Metalfrio Solutions',source:'Pandapé',url});
  assert.deepEqual(mergeFeedJobs([],[row]).jobs,[]);
  const {jobs}=mergeFeedJobs([],[row],[],{catalog:true});
  const visible=filterCatalogJobs(jobs,{query:'metalfrio',uf:'SP',city:'sao paulo'});
  const disk=storage();
  saveVisitorJobs(disk,visible);
  assert.deepEqual(loadVisitorJobs(disk).map(job=>[job.source,job.sourceUrl]),[['Pandapé',url]]);
  assert.equal(validateJobs([{...row,sourceUrl:'https://example.com/Detail/123'}])[0].sourceUrl,'');
});

test('late bookmark on a fresh/offline device preserves an earlier cloud application and explicit resets still work',()=>{
  const empty={jobs:[],dismissedFeedKeys:[]},job=SEED_JOBS[0],when='2026-12-10T12:00:00.000Z';
  const phone=recordChanges(empty,{...empty,jobs:[{...trackVisitorJob([],job,'Aplicada',when)[0],notes:'A entrevista está combinada'}]},[],100,'phone');
  const laptop=recordChanges(empty,{...empty,jobs:trackVisitorJob([],job)},[],200,'laptop',{bookmark:true});
  const merged=mergeStates(phone,laptop);
  assert.equal(merged.jobs[0].status,'Aplicada');assert.equal(merged.jobs[0].appliedAt,when);
  assert.equal(merged.jobs[0].notes,'A entrevista está combinada');
  const reset=recordChanges(merged,{...merged,jobs:trackVisitorJob(merged.jobs,job,'Nova')},[],300,'laptop');
  assert.equal(mergeStates(phone,reset).jobs[0].status,'Nova');
  const removed=recordChanges(merged,{...empty,jobs:[]},[],300,'phone');
  const restored=recordChanges(empty,{...empty,jobs:trackVisitorJob([],job)},[],400,'laptop',{bookmark:true});
  assert.equal(mergeStates(removed,restored).jobs.length,1);
  for(const merged of [mergeStates(mergeStates(removed,restored),phone),mergeStates(phone,mergeStates(restored,removed))]){
    assert.equal(merged.jobs[0].status,'Nova');assert.equal(merged.jobs[0].appliedAt,'');assert.equal(merged.jobs[0].notes,'');
  }
});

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
  disk.setItem('proximo-passo.catalog.feeds.v2',JSON.stringify({savedAt:now,data:{jobs:SEED_JOBS,sources:[{ok:true}]}}));
  disk.setItem('proximo-passo.catalog.feeds.v3',JSON.stringify({savedAt:now,data:{jobs:SEED_JOBS,sources:[{ok:true}]}}));
  disk.setItem('proximo-passo.catalog.feeds.v4',JSON.stringify({savedAt:now,data:{jobs:SEED_JOBS,sources:[{ok:true}]}}));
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
test('stopping member sync drops pending work without issuing another member request',async()=>{
  let release;
  const requests=[];
  const engine=createSync({seed:[],account:'alice.old',endpoint:'/api/member/sync',
    read:()=>assert.fail('Stopped sync accessed local account state'),
    write:()=>assert.fail('Stopped sync restored local account state'),status:()=>{},
    fetcher:(url,options)=>{
      requests.push([url,options.method,options.headers['X-Account']]);
      return new Promise(resolve=>{release=resolve;});
    }});
  const started=engine.run();
  await engine.run();
  engine.schedule();
  engine.stop();
  release({ok:true,json:async()=>({configured:true,state:null,revision:null})});
  await started;
  await engine.run();
  assert.deepEqual(requests,[['/api/member/sync','GET','alice.old']]);
});
