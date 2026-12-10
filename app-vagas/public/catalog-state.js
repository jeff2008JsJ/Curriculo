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

const HOUR=60*60*1000;
const publicationWindows={hour:HOUR,day:24*HOUR,week:7*24*HOUR};
const brazilianDate=new Intl.DateTimeFormat('sv-SE',{timeZone:'America/Sao_Paulo',year:'numeric',month:'2-digit',day:'2-digit'});

function publicationCutoff(period,now) {
  if(period!=='month')return Object.hasOwn(publicationWindows,period)?now-publicationWindows[period]:null;
  const date=new Date(now),day=date.getUTCDate();
  date.setUTCDate(1);
  date.setUTCMonth(date.getUTCMonth()-1);
  const lastDay=new Date(Date.UTC(date.getUTCFullYear(),date.getUTCMonth()+1,0)).getUTCDate();
  date.setUTCDate(Math.min(day,lastDay));
  return date.getTime();
}

export function filterCatalogJobs(jobs,{uf='',city='',period='',...filters}={},now=Date.now()) {
  const cutoff=publicationCutoff(period,now);
  const cutoffDate=cutoff===null?'':brazilianDate.format(cutoff);
  const today=cutoff===null?'':brazilianDate.format(now);
  return filterJobs(jobs,filters).filter(job=>{
    if(cutoff!==null){
      const timestamp=Date.parse(job.publishedAt);
      if(Number.isFinite(timestamp)){
        if(timestamp<cutoff || timestamp>now)return false;
      }else if(period==='hour' || !job.publishedOn || job.publishedOn<cutoffDate || job.publishedOn>today){
        return false;
      }
    }
    if(!uf)return true;
    if(uf===REMOTE_LOCATION)return job.modalities.includes('Remoto');
    const location=brazilianLocation(job.location);
    return location.uf===uf && (!city || normalizeLocation(location.city)===city);
  });
}

const slug=value=>normalizeLocation(value).replace(/[^a-z0-9]+/g,'-').replace(/^-|-$/g,'');
const keywords=(...parts)=>parts.filter(Boolean).join(' ').trim();

export function externalJobSearchLinks({query='',area='Todas',modality='Todas',uf='',cityLabel='',period=''}={}) {
  const terms=query.trim() || (area==='Todas'?'':area);
  const state=STATES[uf]||'';
  const mode=uf===REMOTE_LOCATION?'Remoto':modality;
  const modeKeyword={Remoto:'home office',Híbrido:'híbrido',Presencial:'presencial'}[mode]||'';
  const cathoTerms=slug(keywords(terms,modeKeyword));
  const cathoPlace=slug(cityLabel || (state?uf:''));
  const cathoPath=[cathoTerms,cathoPlace].filter(Boolean).join('/');

  const infoJobsTerms=slug(terms).replace(/-/g,'+');
  const infoJobsPlace=cityLabel && state?`${slug(cityLabel.replace(/\bde\s+/gi,'')).replace(/-+/g,'-')},-${uf.toLowerCase()}`:slug(state);
  const infoJobsPath=infoJobsTerms?`vagas-de-emprego-${infoJobsTerms}`:'empregos';
  const infoJobs=new URL(`https://www.infojobs.com.br/${infoJobsPath}${infoJobsPlace?`-em-${infoJobsPlace}`:''}.aspx`);
  const infoJobsMode={Presencial:'1',Remoto:'2',Híbrido:'3'}[mode];
  if(infoJobsMode)infoJobs.searchParams.set('idw',infoJobsMode);
  const infoJobsPeriod={day:'1',week:'3',month:'5'}[period];
  if(infoJobsPeriod)infoJobs.searchParams.set('Antiguedad',infoJobsPeriod);

  const indeed=new URL('https://br.indeed.com/jobs');
  const indeedMode={Remoto:'DSQF7',Híbrido:'PAXZC'}[mode];
  const indeedTerms=keywords(terms,mode==='Presencial'?modeKeyword:'');
  if(indeedTerms)indeed.searchParams.set('q',indeedTerms);
  if(state)indeed.searchParams.set('l',cityLabel?`${cityLabel}, ${uf}`:state);
  if(indeedMode)indeed.searchParams.set('sc',`0kf:attr(${indeedMode});`);
  const indeedPeriod={day:'1',week:'7'}[period];
  if(indeedPeriod)indeed.searchParams.set('fromage',indeedPeriod);

  return {
    catho:`https://www.catho.com.br/vagas/${cathoPath?cathoPath+'/':''}`,
    infojobs:infoJobs.href,
    indeed:indeed.href,
  };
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
