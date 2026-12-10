import {filterJobs, validateJobs, parseBackupState, serializeJobs, updateJobStatus} from './store.js';

const STATES = {
  AC:'Acre', AL:'Alagoas', AP:'Amapá', AM:'Amazonas', BA:'Bahia', CE:'Ceará',
  DF:'Distrito Federal', ES:'Espírito Santo', GO:'Goiás', MA:'Maranhão', MT:'Mato Grosso',
  MS:'Mato Grosso do Sul', MG:'Minas Gerais', PA:'Pará', PB:'Paraíba', PR:'Paraná',
  PE:'Pernambuco', PI:'Piauí', RJ:'Rio de Janeiro', RN:'Rio Grande do Norte',
  RS:'Rio Grande do Sul', RO:'Rondônia', RR:'Roraima', SC:'Santa Catarina', SP:'São Paulo',
  SE:'Sergipe', TO:'Tocantins',
};
const normalizeLocation=value=>value.normalize('NFD').replace(/\p{M}/gu,'').replace(/-/g,' ').trim().replace(/\s+/g,' ').toLowerCase();
const statesByName=new Map(Object.entries(STATES).flatMap(([uf,name])=>[[normalizeLocation(uf),uf],[normalizeLocation(name),uf]]));
export const REMOTE_LOCATION='remoto';

function cityLabel(city,uf,key) {
  if(!/^[a-z]+(?:-[a-z]+)+$/.test(city))return city;
  if(key===normalizeLocation(STATES[uf]))return STATES[uf];
  return city.split('-').map((word,index)=>index && /^(d[aeo]s?|e)$/.test(word)?word:word[0].toUpperCase()+word.slice(1)).join(' ');
}

function brazilianLocation(location='') {
  const slash=location.split('·').at(-1).match(/^\s*([^/,]+)\/\s*([a-z]{2})(?:\s*,|\s*$)/i);
  if(slash) return {uf:statesByName.get(normalizeLocation(slash[2])),city:slash[1].trim()};
  const parts=location.split(',').map(part=>part.trim());
  if((parts.length===2||parts.length===3)&&/^(brasil|brazil)$/i.test(parts.at(-1))){
    return {uf:statesByName.get(normalizeLocation(parts.at(-2))),city:parts.length===3?parts[0]:''};
  }
  return {};
}

export function catalogLocationOptions(jobs, selectedUF='') {
  const states=new Set(), cities=new Map();
  let remote=false;
  for(const job of jobs){
    const {uf,city}=brazilianLocation(job.location);
    if(uf)states.add(uf);
    if(job.modalities.includes('Remoto'))remote=true;
    if(uf && uf===selectedUF && city){
      const key=normalizeLocation(city);
      const label=cityLabel(city,uf,key);
      const existing=cities.get(key);
      if(!existing || (!/\p{M}/u.test(existing.normalize('NFD')) && /\p{M}/u.test(label.normalize('NFD'))))cities.set(key,label);
    }
  }
  const ufs=[...states].sort().map(value=>({value,label:`${value} — ${STATES[value]}`}));
  if(remote)ufs.push({value:REMOTE_LOCATION,label:'Remoto'});
  return {ufs,cities:[...cities].map(([value,label])=>({value,label})).sort((a,b)=>a.label.localeCompare(b.label,'pt-BR'))};
}

export function filterCatalogJobs(jobs,{uf='',city='',pcdOnly=false,...filters}={}) {
  return filterJobs(jobs,filters).filter(job=>{
    if(pcdOnly && job.pcd!==true)return false;
    if(!uf)return true;
    if(uf===REMOTE_LOCATION)return job.modalities.includes('Remoto');
    const location=brazilianLocation(job.location);
    return location.uf===uf && (!city || normalizeLocation(location.city)===city);
  });
}

// Never read the owner's localStorage key or call the private cloud API here.
export const VISITOR_KEY='proximo-passo.visitante.v1';
export const memberKey=username=>`proximo-passo.member.${username}.v1`;
export function loadVisitorState(storage,key=VISITOR_KEY) {
  const raw=storage.getItem(key);
  return raw===null?{jobs:[],dismissedFeedKeys:[]}:parseBackupState(raw,{allowEmpty:true});
}
export function loadVisitorJobs(storage,key=VISITOR_KEY) {return loadVisitorState(storage,key).jobs;}
export function saveVisitorJobs(storage, jobs, metadata={}, key=VISITOR_KEY) {
  const checked=validateJobs(jobs);
  storage.setItem(key,serializeJobs(checked,metadata));
  return checked;
}
export function trackVisitorJob(jobs, job, status='Nova', now=new Date().toISOString()) {
  const prior=jobs.find(item=>item.id===job.id);
  const saved=prior||validateJobs([{...job,status:'Nova',notes:'',message:'',appliedAt:'',updatedAt:now}])[0];
  const next=updateJobStatus(saved,status,now);
  return prior?jobs.map(item=>item.id===job.id?next:item):[next,...jobs];
}
