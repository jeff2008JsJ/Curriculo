import {JOB_FIELDS, safeKey, validateSync, validateJobs, parseBackupState} from './store.js';

const BASE=[0,'seed'];
export const canonical=value=>JSON.stringify(value,(_,v)=>v && !Array.isArray(v) && typeof v==='object'?Object.fromEntries(Object.keys(v).sort().map(k=>[k,v[k]])):v);
const compare=(a=BASE,b=BASE)=>a[0]-b[0] || (a[1]<b[1]?-1:a[1]>b[1]?1:0);
const newest=(a,b)=>!a?b:!b?a:compare(a,b)>=0?a:b;
const maxClock=state=>Math.max(0,...Object.values(state.sync.deleted).map(s=>s[0]),...Object.values(state.sync.clocks).flatMap(fields=>Object.values(fields).map(s=>s[0])));

export function bootstrap(state,seed=[],now=Date.now()) {
  const checked=parseBackupState(JSON.stringify({version:1,...state}),{allowEmpty:true});
  if(checked.sync){
    for(const job of checked.jobs)if(JOB_FIELDS.some(field=>!checked.sync.clocks[job.id]?.[field]))throw new Error('Histórico incompleto. Exporte um backup antes de recuperar os dados.');
    return checked;
  }
  const seeds=new Map(seed.map(job=>[job.id,job]));
  const clocks=Object.fromEntries(checked.jobs.map(job=>{
    const original=seeds.get(job.id),time=Math.max(1,Date.parse(job.updatedAt)||Date.parse(job.appliedAt)||1);
    const fields=Object.fromEntries(JOB_FIELDS.map(field=>[field,original && canonical(job[field])===canonical(original[field])?BASE:[time,'legacy']]));
    // Status and application date are one logical change, never split a transition.
    if(!original || job.status!==original.status || job.appliedAt!==original.appliedAt)fields.status=fields.appliedAt=[time,'legacy'];
    // An untouched legacy Nova/empty note is a default, not an explicit reset.
    if(job.status==='Nova' && !job.appliedAt)fields.status=fields.appliedAt=BASE;
    for(const field of ['notes','message'])if(!job[field])fields[field]=BASE;
    fields.id=BASE;
    return [job.id,fields];
  }));
  // Old backups have no deletion date: never pretend an old exclusion happened now.
  const deleted=Object.fromEntries(checked.dismissedFeedKeys.filter(key=>!key.startsWith('url:') && !key.startsWith('role:') && safeKey(key)).map(id=>[id,[1,'legacy']]));
  return {...checked,sync:{version:1,clocks,deleted}};
}

export function recordChanges(previous,next,seed=[],now=Date.now(),actor=crypto.randomUUID(),{discovery=false,bookmark=false}={}) {
  const before=bootstrap(previous,seed,now),jobs=validateJobs(next.jobs);
  const sync=structuredClone(before.sync),stamp=[Math.max(now,maxClock(before)+1),actor];
  const old=new Map(before.jobs.map(job=>[job.id,job])),ids=new Set(jobs.map(job=>job.id));
  for(const job of jobs){
    const prior=old.get(job.id),fields={...sync.clocks[job.id]};
    const change=(discovery || bookmark) && !prior?BASE:stamp;
    for(const field of JOB_FIELDS)if(!prior || canonical(prior[field])!==canonical(job[field]))fields[field]=change;
    if(!prior || prior.status!==job.status || prior.appliedAt!==job.appliedAt)fields.status=fields.appliedAt=change;
    // Saving an ad is not an explicit reset of its status/content on another
    // device. Only identity is a new edit, so a deliberate re-save can restore it.
    if(bookmark && !prior)fields.id=stamp;
    sync.clocks[job.id]=fields;
  }
  for(const id of old.keys())if(!ids.has(id)){sync.deleted[id]=stamp;delete sync.clocks[id];}
  return {jobs,dismissedFeedKeys:[...new Set([...before.dismissedFeedKeys,...next.dismissedFeedKeys])],sync:validateSync(sync)};
}

function mergeRecords(entries) {
  const job={},fields={},winners={};
  for(const field of JOB_FIELDS){
    const winner=entries.reduce((a,b)=>{
      const order=compare(a.fields[field],b.fields[field]);
      const value=entry=>canonical(field==='status'?[entry.job.status,entry.job.appliedAt]:entry.job[field]);
      return order>0 || (order===0 && value(a)>=value(b))?a:b;
    });
    job[field]=winner.job[field];fields[field]=winner.fields[field];
    winners[field]=winner;
  }
  // All entries refer to the same stable id; never infer identity from a title/link.
  job.id=entries[0].job.id;
  fields.id=entries.map(entry=>entry.fields.id).reduce(newest);
  job.appliedAt=winners.status.job.appliedAt;fields.appliedAt=fields.status;
  return {job,fields};
}

export function mergeStates(left,right) {
  const a=bootstrap(left),b=bootstrap(right);
  const deleted=Object.fromEntries([...new Set([...Object.keys(a.sync.deleted),...Object.keys(b.sync.deleted)])].sort().map(id=>[id,newest(a.sync.deleted[id],b.sync.deleted[id])]));
  const entries=[...a.jobs.map(job=>({job,fields:a.sync.clocks[job.id]})),...b.jobs.map(job=>({job,fields:b.sync.clocks[job.id]}))];
  // Discovery can skip similar incoming ads, but sync must not destructively fuse
  // two independently saved applications just because company/title/URL match.
  const groups=new Map();
  entries.forEach(entry=>{const id=entry.job.id;if(!groups.has(id))groups.set(id,[]);groups.get(id).push(entry);});
  const jobs=[],clocks=Object.create(null);
  for(const group of groups.values()){
    const removal=deleted[group[0].job.id];
    // Deletion wins discovery/stale edits, but a later explicit restore can revive it.
    // Discard the deleted incarnation before merging fields, otherwise a stale
    // device can resurrect its application/notes into a fresh bookmark.
    const live=group.filter(entry=>!removal || compare(entry.fields.id,removal)>0);
    if(!live.length)continue;
    const {job,fields}=mergeRecords(live);
    jobs.push(job);clocks[job.id]=fields;
  }
  jobs.sort((a,b)=>a.id<b.id?-1:a.id>b.id?1:0);
  if(jobs.length>2000)throw new Error('A união excede 2.000 vagas. Exporte um backup e libere espaço antes de sincronizar.');
  return bootstrap({jobs,dismissedFeedKeys:[...new Set([...a.dismissedFeedKeys,...b.dismissedFeedKeys])].sort(),sync:{version:1,clocks,deleted}});
}

export function createSync({read,write,status,seed,fetcher=fetch,endpoint='/api/sync',account,onSessionRejected}) {
  let busy=false,pending=false,timer,configured=true,stopped=false;
  const headers={'X-Requested-With':'ProximoPasso','Content-Type':'application/json',...(account?{'X-Account':account}:{})};
  async function request(method,body){
    const response=await fetcher(endpoint,{method,headers,cache:'no-store',signal:AbortSignal.timeout(25000),...(body?{body:JSON.stringify(body)}:{})});
    if(response.status===409)return {conflict:true};
    if(response.status===401||response.status===403)onSessionRejected?.();
    if(!response.ok)throw new Error('Nuvem indisponível');
    return response.json();
  }
  async function run(){
    if(stopped)return;
    clearTimeout(timer);
    if(busy){pending=true;return;}
    busy=true;pending=false;status('Sincronizando… Seus dados continuam salvos neste aparelho.');
    try{
      for(let attempt=0;attempt<3;attempt++){
        const remote=await request('GET');
        if(stopped)return;
        if(remote.configured!==true){configured=false;status('Salvo neste aparelho. A sincronização em nuvem ainda não está configurada.');return;}
        configured=true;
        const local=bootstrap(read(),seed),merged=remote.state?mergeStates(local,remote.state):local;
        // Persist before uploading. Re-read after every await, so edits during IO win.
        if(canonical(read())!==canonical(merged))write(merged);
        if(remote.state && canonical(merged)===canonical(bootstrap(remote.state))){status('Sincronizado entre seus aparelhos.');return;}
        const result=await request('POST',{revision:remote.revision,state:{version:1,...merged}});
        if(stopped)return;
        if(result.conflict)continue;
        if(result.configured!==true)throw new Error('Nuvem não configurada');
        if(canonical(bootstrap(read(),seed))!==canonical(merged)){pending=true;status('Salvo neste aparelho. Enviando as alterações mais recentes…');return;}
        status('Sincronizado entre seus aparelhos.');return;
      }
      throw new Error('Conflito temporário');
    }catch{
      if(!stopped)status('Salvo neste aparelho. Sincronização pendente; tentaremos novamente ao reconectar.');
    }finally{busy=false;if(pending&&!stopped)timer=setTimeout(run,1000);}
  }
  const schedule=()=>{if(!stopped){clearTimeout(timer);timer=setTimeout(run,1000);}};
  const stop=()=>{stopped=true;clearTimeout(timer);};
  return {run,schedule,stop,poll:()=>{if(configured)return run();}};
}
