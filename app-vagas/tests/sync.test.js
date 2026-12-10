import test from 'node:test';
import assert from 'node:assert/strict';
import {SEED_JOBS} from '../public/seed.js';
import {validateJobs,saveJobs,loadState,parseBackupState,serializeJobs} from '../public/store.js';
import {bootstrap,recordChanges,mergeStates,canonical,createSync} from '../public/sync.js';

const seed=validateJobs(SEED_JOBS),plain=()=>({jobs:structuredClone(seed),dismissedFeedKeys:[]});
const base=()=>bootstrap(plain(),seed,100);
const edit=(state,patch,time=200,actor='device-a')=>recordChanges(state,{...state,jobs:state.jobs.map((j,i)=>i===0?{...j,...patch}:j)},seed,time,actor);
const find=(state,id=seed[0].id)=>state.jobs.find(j=>j.id===id);
const cloud=state=>({version:1,...state});

test('first sync unions legacy phone applications and notes with empty cloud, and ignores fresh-device defaults',()=>{
  const phone=plain();Object.assign(phone.jobs[0],{status:'Aplicada',appliedAt:'2026-12-09T18:00:00Z',updatedAt:'2026-12-09T18:00:00Z',notes:'Contato no celular'});
  const migrated=bootstrap(phone,seed,1000);
  const empty=bootstrap({jobs:[],dismissedFeedKeys:[]},seed);
  assert.equal(canonical(mergeStates(migrated,empty).jobs),canonical(migrated.jobs.toSorted((a,b)=>a.id.localeCompare(b.id))));
  const result=mergeStates(migrated,base());
  assert.equal(find(result).status,'Aplicada');assert.equal(find(result).notes,'Contato no celular');
});

test('concurrent edits merge by field, converge in either order, and keep status/date together',()=>{
  const a=edit(base(),{status:'Aplicada',appliedAt:'2026-12-09T18:00:00Z'},200,'phone');
  const b=edit(base(),{notes:'Anotação no computador',message:'Mensagem personalizada'},201,'desktop');
  const merged=mergeStates(a,b);
  assert.equal(find(merged).status,'Aplicada');assert.equal(find(merged).appliedAt,'2026-12-09T18:00:00Z');
  assert.equal(find(merged).notes,'Anotação no computador');assert.equal(find(merged).message,'Mensagem personalizada');
  assert.equal(canonical(merged),canonical(mergeStates(b,a)));
  assert.equal(canonical(mergeStates(merged,a)),canonical(merged));
  const reset=edit(a,{status:'Nova',appliedAt:''},300,'phone');
  assert.equal(find(mergeStates(reset,b)).appliedAt,'');
});

test('legacy feed note edited later cannot turn an earlier application back into Nova',()=>{
  const feed={...seed[0],id:'feed-jobicy-legacy',source:'Jobicy',sourceUrl:'https://jobicy.com/jobs/legacy',message:'',notes:''};
  const phone=bootstrap({jobs:[{...feed,status:'Aplicada',appliedAt:'2026-12-09T10:00:00Z',updatedAt:'2026-12-09T10:00:00Z',message:'Mensagem no celular'}],dismissedFeedKeys:[]},seed);
  const desktop=bootstrap({jobs:[{...feed,status:'Nova',appliedAt:'',notes:'Anotação posterior',updatedAt:'2026-12-09T12:00:00Z'}],dismissedFeedKeys:[]},seed);
  const merged=mergeStates(phone,desktop),job=find(merged,feed.id);
  assert.equal(job.status,'Aplicada');assert.equal(job.appliedAt,'2026-12-09T10:00:00Z');
  assert.equal(job.notes,'Anotação posterior');assert.equal(job.message,'Mensagem no celular');
});

test('same-field conflicts have a deterministic latest-edit winner, even with a backwards local clock',()=>{
  const a=edit(base(),{notes:'Mais antiga'},200,'a');
  const b=edit(a,{notes:'Mais recente'},1,'b');
  assert.equal(find(mergeStates(a,b)).notes,'Mais recente');
  const c=edit(base(),{notes:'Conflito empatado'},200,'z');
  assert.equal(canonical(mergeStates(a,c)),canonical(mergeStates(c,a)));
});

test('later automatic discovery is not a user edit and cannot reset an application or revive deletion',()=>{
  const job={...seed[0],id:'feed-remotive-test',source:'Remotive',sourceUrl:'https://remotive.com/test'};
  const fresh=()=>bootstrap({jobs:[],dismissedFeedKeys:[]},seed);
  const first=recordChanges(fresh(),{jobs:[job],dismissedFeedKeys:[]},seed,100,'a',{discovery:true});
  const applied=edit(first,{status:'Aplicada',appliedAt:'2026-12-09T10:00:00Z',notes:'Contato feito'},200,'a');
  const rediscovered=recordChanges(fresh(),{jobs:[job],dismissedFeedKeys:[]},seed,300,'b',{discovery:true});
  const merged=mergeStates(applied,rediscovered);
  assert.equal(find(merged,job.id).status,'Aplicada');assert.equal(find(merged,job.id).notes,'Contato feito');
  const deleted=recordChanges(applied,{jobs:[],dismissedFeedKeys:[job.id]},seed,250,'a');
  assert.equal(mergeStates(deleted,rediscovered).jobs.length,0);
});

test('deletions survive stale/offline devices and reload; explicit restore remains possible',()=>{
  const a=base(),id=a.jobs[0].id;
  const deleted=recordChanges(a,{jobs:a.jobs.slice(1),dismissedFeedKeys:[id]},seed,300,'phone');
  const result=mergeStates(deleted,a);assert.equal(find(result,id),undefined);
  const staleEdit=edit(a,{notes:'Edição offline sem saber da exclusão'},500,'offline');
  assert.equal(find(mergeStates(deleted,staleEdit),id),undefined);
  const restored=recordChanges(result,{...result,jobs:[seed[0],...result.jobs]},seed,400,'desktop');
  assert.ok(find(mergeStates(restored,deleted),id));
  const legacy=bootstrap({jobs:seed.slice(1),dismissedFeedKeys:[id]},seed,400);
  assert.equal(find(mergeStates(legacy,a),id),undefined);
  const disk={getItem(){return this.raw??null;},setItem(_,raw){this.raw=raw;}};
  saveJobs(disk,result.jobs,result);
  assert.equal(find(mergeStates(loadState(disk,seed),a),id),undefined);
  assert.equal(canonical(parseBackupState(serializeJobs(result.jobs,result))),canonical(result));
});

test('manual jobs union without dropping either device; malformed metadata and oversize unions fail closed',()=>{
  const a=base(),b=base();a.jobs.push({...seed[0],id:'manual-a',company:'Manual A'});b.jobs.push({...seed[0],id:'manual-b',company:'Manual B'});
  delete a.sync;delete b.sync;
  const result=mergeStates(bootstrap(a,seed),bootstrap(b,seed));
  assert.ok(find(result,'manual-a'));assert.ok(find(result,'manual-b'));
  const corrupted=base();corrupted.sync.clocks[seed[0].id].notes=[-1,'x'];
  assert.throws(()=>mergeStates(corrupted,base()));
  assert.throws(()=>bootstrap({...plain(),sync:{version:1,clocks:{},deleted:{}}},seed));
  const many=prefix=>bootstrap({jobs:Array.from({length:1001},(_,i)=>({...seed[0],id:prefix+i})),dismissedFeedKeys:[]});
  assert.throws(()=>mergeStates(many('a'),many('b')),/2.000/);
});

test('joining legacy device cannot date an old deletion after an explicit cloud restore',()=>{
  const original=base(),id=original.jobs[0].id;
  const deleted=recordChanges(original,{jobs:original.jobs.slice(1),dismissedFeedKeys:[id]},seed,200,'phone');
  const restored=recordChanges(deleted,{jobs:original.jobs,dismissedFeedKeys:[id]},seed,300,'phone');
  const legacy=bootstrap({jobs:original.jobs.slice(1),dismissedFeedKeys:[id]},seed,999999);
  assert.ok(find(mergeStates(restored,legacy),id));
  assert.equal(find(mergeStates(original,legacy),id),undefined);
});

test('distinct provider ids retain separate histories even when company and role match',()=>{
  const a={...seed[0],id:'feed-jobicy-alias',source:'Jobicy',sourceUrl:'https://jobicy.com/a',url:'https://jobicy.com/a'};
  const b={...a,id:'feed-remotive-alias',source:'Remotive',sourceUrl:'https://remotive.com/b',url:'https://remotive.com/b'};
  const first=bootstrap({jobs:[a],dismissedFeedKeys:[]}),second=bootstrap({jobs:[b],dismissedFeedKeys:[]});
  const phone=edit(first,{status:'Aplicada',appliedAt:'2026-12-09T12:00:00Z'},200,'phone');
  const desktop=edit(second,{notes:'Entrevistador no computador'},250,'desktop');
  const merged=mergeStates(phone,desktop);
  assert.equal(merged.jobs.length,2);assert.equal(find(merged,a.id).status,'Aplicada');assert.equal(find(merged,b.id).notes,'Entrevistador no computador');
  assert.equal(canonical(merged),canonical(mergeStates(desktop,phone)));
  assert.equal(canonical(merged),canonical(mergeStates(merged,desktop)));
  const deleted=recordChanges(merged,{jobs:[find(merged,b.id)],dismissedFeedKeys:[]},seed,300,'phone');
  assert.equal(mergeStates(deleted,phone).jobs.length,1);
  const renamed=edit(deleted,{title:'Outro título',url:'https://example.com/novo'},350,'desktop');
  assert.equal(find(mergeStates(renamed,phone),a.id),undefined);
  const restored=recordChanges(deleted,{jobs:merged.jobs,dismissedFeedKeys:[]},seed,400,'phone');
  assert.equal(mergeStates(restored,deleted).jobs.length,2);
});

test('URLs/titles are mutable attributes, not shared identities for destructive sync',()=>{
  const a={...seed[0],id:'feed-jobicy-url',source:'Jobicy',url:'https://example.com/job?ref=one'},b={...a,id:'feed-remotive-url',source:'Remotive',company:'Outro nome',title:'Outro título',url:'https://example.com/job?utm_source=two'};
  const state=job=>bootstrap({jobs:[job],dismissedFeedKeys:[]});
  assert.equal(mergeStates(state(a),state(b)).jobs.length,2);
  assert.equal(mergeStates(state({...seed[0],id:'manual-1'}),state({...seed[0],id:'manual-2'})).jobs.length,2);
});

test('importing a replacement listing with another id does not delete the replacement on next sync',()=>{
  const a={...seed[0],id:'feed-jobicy-old',source:'Jobicy',url:'https://jobicy.com/a'};
  const original=bootstrap({jobs:[a],dismissedFeedKeys:[]});
  const b={...a,id:'feed-remotive-new',source:'Remotive',notes:'Restaurada do backup'};
  const imported=recordChanges(original,{jobs:[b],dismissedFeedKeys:[]},seed,300,'phone');
  const result=mergeStates(imported,original);
  assert.equal(result.jobs.length,1);assert.equal(result.jobs[0].id,b.id);assert.equal(result.jobs[0].notes,b.notes);
});

test('unconfigured/error/invalid remote never replace local data or claim cloud success',async()=>{
  for(const fetcher of [async()=>({ok:true,json:async()=>({configured:false})}),async()=>{throw Error('offline');},async()=>({ok:true,json:async()=>({configured:true,state:{},revision:'x'})})]){
    let writes=0;const statuses=[];
    const sync=createSync({seed,read:plain,write:()=>writes++,status:s=>statuses.push(s),fetcher});
    await sync.run();assert.equal(writes,0);assert.ok(!statuses.at(-1).startsWith('Sincronizado'));
  }
});

test('CAS conflict re-reads cloud and merges, while preserving edits made during the request',async()=>{
  let local=edit(base(),{notes:'Local'},200,'phone'),remote=edit(base(),{status:'Aplicada',appliedAt:'2026-12-09T18:00:00Z'},201,'desktop');
  let gets=0,puts=0;const statuses=[];
  const fetcher=async(_,options)=>{
    if(options.method==='GET'){
      gets++;
      if(gets===1)local=edit(local,{message:'Editado durante a consulta'},250,'phone');
      return {ok:true,json:async()=>({configured:true,state:cloud(remote),revision:'r'+gets})};
    }
    puts++;
    if(puts===1)return {status:409};
    const payload=JSON.parse(options.body);assert.equal(payload.revision,'r2');remote=payload.state;
    return {ok:true,json:async()=>({configured:true,revision:'r3'})};
  };
  await createSync({seed,read:()=>structuredClone(local),write:s=>{local=s;},status:s=>statuses.push(s),fetcher}).run();
  assert.equal(puts,2);assert.equal(find(remote).status,'Aplicada');assert.equal(find(remote).notes,'Local');assert.equal(find(remote).message,'Editado durante a consulta');
  assert.equal(statuses.at(-1),'Sincronizado entre seus aparelhos.');
});

test('local write failure aborts upload and preserves the original cloud copy',async()=>{
  let puts=0;const statuses=[];
  await createSync({seed,read:plain,write:()=>{throw Error('quota');},status:s=>statuses.push(s),fetcher:async(_,o)=>{
    if(o.method==='POST')puts++;
    return {ok:true,json:async()=>({configured:true,state:null,revision:null})};
  }}).run();
  assert.equal(puts,0);assert.ok(statuses.at(-1).includes('pendente'));
});
