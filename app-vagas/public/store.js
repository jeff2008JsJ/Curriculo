export const STORAGE_KEY = 'jefferson.vagas.v1';
export const STATUSES = ['Nova', 'Aplicada', 'Entrevista', 'Recusada'];
export const MODALITIES = ['Remoto', 'Híbrido', 'Presencial'];
export const PROFILE_AREAS = ['Dados e BI', 'Automação e Processos', 'Desenvolvimento', 'Logística/Operações'];
export const AREAS = [...PROFILE_AREAS, 'Marketing e Comunicação', 'Vendas e Comercial', 'Atendimento e Suporte', 'Design', 'Finanças e Administração', 'Recursos Humanos', 'Outras áreas'];
const MAX_JOBS = 2000;
export const MAX_DISMISSAL_KEY_LENGTH = 2000;
const SOURCE_HOSTS = {
  Remotive: host => host==='remotive.com',
  Jobicy: host => host==='jobicy.com',
  Gupy: host => host.endsWith('.gupy.io'),
  SmartRecruiters: host => host==='jobs.smartrecruiters.com',
  'Pandapé': host => host==='metalfriosolutions.pandape.infojobs.com.br',
};
export const JOB_FIELDS = ['id','company','title','url','modalities','status','location','message','fit','notes','skills','publishedOn','deadline','verifiedOn','publicationNote','area','featured','appliedAt','updatedAt','source','sourceUrl'];
export const safeKey = key => typeof key==='string' && key.length>0 && key.length<=100 && !['__proto__','prototype','constructor'].includes(key);

export function validateSync(sync) {
  if(!sync || sync.version!==1 || !sync.clocks || !sync.deleted || Array.isArray(sync.clocks) || Array.isArray(sync.deleted) || typeof sync.clocks!=='object' || typeof sync.deleted!=='object')throw new Error('Histórico de sincronização inválido.');
  const stamp = value => {
    if(!Array.isArray(value) || value.length!==2 || !Number.isSafeInteger(value[0]) || value[0]<0 || value[0]>8640000000000000 || typeof value[1]!=='string' || !/^[a-zA-Z0-9-]{1,100}$/.test(value[1]))throw new Error('Revisão de sincronização inválida.');
    return [...value];
  };
  const entries=(map,limit,convert)=>{
    if(Object.keys(map).length>limit)throw new Error('Histórico de sincronização excede o limite. Exporte um backup.');
    return Object.fromEntries(Object.entries(map).map(([id,value])=>{if(!safeKey(id))throw new Error('Identificador inválido.');return [id,convert(value)];}));
  };
  return {version:1,clocks:entries(sync.clocks,2000,fields=>{
    if(!fields || typeof fields!=='object' || Array.isArray(fields) || Object.keys(fields).some(key=>!JOB_FIELDS.includes(key)))throw new Error('Campos de sincronização inválidos.');
    return Object.fromEntries(Object.entries(fields).map(([key,value])=>[key,stamp(value)]));
  }),deleted:entries(sync.deleted,10000,stamp)};
}

export function localDateFromTimestamp(value) {
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return '';
  return `${date.getFullYear()}-${String(date.getMonth()+1).padStart(2,'0')}-${String(date.getDate()).padStart(2,'0')}`;
}

export function safeUrl(value) {
  try {
    const url = new URL(value);
    return ['https:', 'http:'].includes(url.protocol) && !url.username && !url.password ? url.href : '';
  } catch { return ''; }
}

export function applicationDateForStatus(status, previous='', now=new Date().toISOString()) {
  if(status==='Nova')return '';
  return status==='Aplicada' ? (previous || now) : previous;
}

export function updateJobStatus(job, status, now=new Date().toISOString()) {
  if(job.status===status)return job;
  return {...job,status,appliedAt:applicationDateForStatus(status,job.appliedAt,now),updatedAt:now};
}

export function deadlineDays(deadline, currentDay) {
  if(!deadline)return null;
  return Math.round((Date.parse(deadline+'T00:00:00Z')-Date.parse(currentDay+'T00:00:00Z'))/86400000);
}

export function canApplyToJob(job, currentDay) {
  const days=deadlineDays(job.deadline,currentDay);
  return job.status==='Nova' && (days===null || days>=0);
}

function field(value, max = 10000) {
  return typeof value === 'string' ? value.trim().slice(0, max) : '';
}

export function validateJobs(input) {
  if (!Array.isArray(input) || input.length > MAX_JOBS) throw new Error('Lista de vagas inválida.');
  const ids = new Set();
  return input.map(job => {
    if (!job || typeof job !== 'object') throw new Error('Vaga inválida.');
    const id = field(job.id, 100);
    const company = field(job.company, 150);
    const title = field(job.title, 200);
    const url = safeUrl(job.url);
    const modalities = Array.isArray(job.modalities) ? [...new Set(job.modalities.filter(m => MODALITIES.includes(m)))] : [];
    if (!safeKey(id) || ids.has(id) || !company || !title || !url || !modalities.length || !STATUSES.includes(job.status)) {
      throw new Error('Confira empresa, cargo, link, modalidade e status das vagas.');
    }
    ids.add(id);
    const date = value => /^\d{4}-\d{2}-\d{2}$/.test(value || '') && !Number.isNaN(Date.parse(value)) ? value : '';
    const appliedAt = field(job.appliedAt, 50);
    if (appliedAt && (!/^\d{4}-\d{2}-\d{2}T/.test(appliedAt) || !Number.isFinite(Date.parse(appliedAt)))) {
      throw new Error('Data de candidatura inválida no backup.');
    }
    if (Array.isArray(job.skills) && (job.skills.length > 12 || job.skills.some(s => typeof s !== 'string' || s.trim().length > 50))) {
      throw new Error('Use até 12 habilidades, com até 50 caracteres cada.');
    }
    const source=typeof job.source==='string' && Object.hasOwn(SOURCE_HOSTS,job.source) ? job.source : '';
    // Preserve the original listing when the editable application URL changes.
    const candidate=safeUrl(job.sourceUrl || url);
    const listing=candidate && new URL(candidate);
    const sourceUrl=source && listing && listing.protocol==='https:' && SOURCE_HOSTS[source](listing.hostname) ? candidate : '';
    return {
      id, company, title, url, modalities, status: job.status,
      location: field(job.location, 300), message: field(job.message), fit: field(job.fit).replace(', sem atribuir essa experiência ao candidato.', '.'), notes: field(job.notes),
      skills: Array.isArray(job.skills) ? job.skills.slice(0, 12).map(s => field(s, 50)).filter(Boolean) : [],
      publishedOn: date(job.publishedOn), deadline: date(job.deadline), verifiedOn: date(job.verifiedOn),
      publicationNote: field(job.publicationNote, 500), area: AREAS.includes(job.area) ? job.area : 'Dados e BI', featured: job.featured === true,
      appliedAt, updatedAt: field(job.updatedAt, 50),
      source, sourceUrl
    };
  });
}

export function parseBackupState(raw, {allowEmpty=false}={}) {
  const data = JSON.parse(raw);
  if (!data || data.version !== 1) throw new Error('Formato de backup não reconhecido.');
  const jobs=validateJobs(data.jobs);
  if(!allowEmpty && !jobs.length)throw new Error('O backup está vazio (0 vagas). Suas vagas não foram alteradas.');
  const dismissedFeedKeys=data.dismissedFeedKeys ?? [];
  if(!Array.isArray(dismissedFeedKeys) || dismissedFeedKeys.length>10000 || dismissedFeedKeys.some(key=>typeof key!=='string' || key.length>MAX_DISMISSAL_KEY_LENGTH))throw new Error('Histórico de exclusões inválido.');
  const result={jobs,dismissedFeedKeys:[...new Set(dismissedFeedKeys)]};
  if(data.sync!==undefined)result.sync=validateSync(data.sync);
  return result;
}

export function parseBackup(raw, options={}) {
  return parseBackupState(raw,options).jobs;
}

export function loadState(storage, seed) {
  const raw=storage.getItem(STORAGE_KEY);
  return raw===null ? {jobs:validateJobs(seed),dismissedFeedKeys:[]} : parseBackupState(raw,{allowEmpty:true});
}

export function loadJobs(storage, seed) {
  return loadState(storage,seed).jobs;
}

export function serializeJobs(jobs, {dismissedFeedKeys=[],sync}={}) {
  const state={version:1,exportedAt:new Date().toISOString(),jobs:validateJobs(jobs),dismissedFeedKeys};
  if(sync!==undefined)state.sync=validateSync(sync);
  parseBackupState(JSON.stringify(state),{allowEmpty:true});
  return JSON.stringify(state,null,2);
}

export function saveJobs(storage, jobs, metadata={}) {
  const checked = validateJobs(jobs);
  storage.setItem(STORAGE_KEY, serializeJobs(checked,metadata));
  return checked;
}

export function filterJobs(jobs, {query = '', modality = 'Todas', status = 'Todos', area = 'Todas', view = 'all'} = {}) {
  const normalize = value => value.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
  const terms = normalize(query).split(/\s+/).filter(Boolean);
  return jobs.filter(job => {
    const haystack = normalize([job.company, job.title, job.location, job.fit, ...job.skills].join(' '));
    return terms.every(term => haystack.includes(term)) &&
      (modality === 'Todas' || job.modalities.includes(modality)) &&
      (status === 'Todos' || job.status === status) &&
      (area === 'Todas' || job.area === area) &&
      (view !== 'new' || job.status === 'Nova') &&
      (view !== 'applications' || job.status !== 'Nova') &&
      (view !== 'interviews' || job.status === 'Entrevista');
  });
}
