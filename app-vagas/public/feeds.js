import {MAX_DISMISSAL_KEY_LENGTH, safeUrl, validateJobs} from './store.js';

export const FEED_CACHE_KEY='jefferson.vagas.feeds.v2';
export const CATALOG_CACHE_KEY='proximo-passo.catalog.feeds.v6';
const SIX_HOURS=6*60*60*1000;
const normalize=value=>String(value||'').normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase().replace(/\s+/g,' ').trim();

function urlFeedKey(href) {
  const key=`url:${href}`;
  if(key.length<=MAX_DISMISSAL_KEY_LENGTH)return key;
  let hash=0xcbf29ce484222325n;
  for(const char of href)hash=BigInt.asUintN(64,(hash^BigInt(char.charCodeAt(0)))*0x100000001b3n);
  return `url:fnv64:${hash.toString(16)}`;
}

function gupyFeedKey(value) {
  const href=safeUrl(value);
  if(!href)return null;
  const url=new URL(href);
  if(!url.hostname.endsWith('.gupy.io'))return null;
  const match=url.pathname.match(/^\/(?:jobs?\/(\d{1,30})|candidates\/jobs\/(\d{1,30})\/apply)\/?$/);
  return match?`feed-gupy-${match[1]||match[2]}`:null;
}

export function feedKeys(job, byLocation=false) {
  const url=new URL(safeUrl(job.url));
  for(const key of [...url.searchParams.keys()])if(/^(utm_|ref$|source$|gh_src$|jobBoardSource$)/i.test(key))url.searchParams.delete(key);
  url.hash='';url.searchParams.sort();
  const role=`role:${normalize(job.company)}|${normalize(job.title)}`;
  const keys=[job.id,urlFeedKey(url.href),byLocation?`${role}|${normalize(job.location)}`:role];
  if(!byLocation)for(const link of [job.url,job.sourceUrl]){
    const key=gupyFeedKey(link);
    if(key && !keys.includes(key))keys.push(key);
  }
  return keys;
}

function mergeDiscoveredJobs(current, incoming, dismissedFeedKeys, prepare, catalog=false) {
  // Never update or remove existing records, even if the provider changes them.
  const blocked=new Set(dismissedFeedKeys);
  if(!catalog)for(const key of dismissedFeedKeys){
    if(!key.startsWith('url:'))continue;
    const alias=gupyFeedKey(key.slice(4));
    if(alias)blocked.add(alias);
  }
  const known=new Set(current.flatMap(job=>feedKeys(job,catalog)));
  const added=[];
  let limited=false;
  for(const raw of incoming) {
    try {
      const job=prepare(raw);
      if(!job)continue;
      if(!catalog && normalize(`${job.company} ${job.title} ${job.url}`).includes('metalfrio'))continue;
      const keys=feedKeys(job,catalog);
      if(keys.some(key=>blocked.has(key) || known.has(key)))continue;
      if(!catalog && current.length+added.length>=2000){limited=true;break;}
      keys.forEach(key=>known.add(key));added.push(job);
    }catch{/* A malformed upstream row must not touch valid saved records. */}
  }
  return {jobs:[...current,...added],added:added.length,limited};
}

export function mergeFeedJobs(current, incoming, dismissedFeedKeys=[], {catalog=false,deleted={}}={}) {
  const blocked=catalog?dismissedFeedKeys:[...dismissedFeedKeys,...Object.keys(deleted)];
  return mergeDiscoveredJobs(current,incoming,blocked,raw=>{
    const [job]=validateJobs([{...raw,status:'Nova',notes:'',message:'',appliedAt:'',updatedAt:''}]);
    if(!job.source || !job.id.startsWith(`feed-${job.source.toLowerCase()}-`))return null;
    if(catalog){
      job.pcd=raw.pcd===true;
      if(Number.isFinite(Date.parse(raw.publishedAt)))job.publishedAt=raw.publishedAt;
    }
    return job;
  },catalog);
}

export function mergeCuratedJobs(current, incoming, dismissedFeedKeys, today) {
  return mergeDiscoveredJobs(current,incoming,dismissedFeedKeys,raw=>{
    const [job]=validateJobs([raw]);
    return !job.deadline || job.deadline>=today ? job : null;
  });
}

export async function requestFeeds(storage, fetcher=fetch, now=Date.now(), {catalog=false}={}) {
  const cacheKey=catalog?CATALOG_CACHE_KEY:FEED_CACHE_KEY;
  try {
    const cached=JSON.parse(storage.getItem(cacheKey));
    if(cached && cached.savedAt<=now && now-cached.savedAt<SIX_HOURS && Array.isArray(cached.data?.jobs) && Array.isArray(cached.data?.sources) && cached.data.sources.length && cached.data.sources.every(s=>s.ok))return {...cached.data,localCache:true};
  }catch{/* Discovery cache is disposable, unlike the user's saved applications. */}
  const response=await fetcher(catalog?'/api/catalog':'/api/jobs',{headers:{'X-Requested-With':'ProximoPasso'},signal:AbortSignal.timeout(25000),...(catalog?{credentials:'omit'}:{})});
  const data=await response.json();
  if(!response.ok || !Array.isArray(data.jobs) || !Array.isArray(data.sources) || !data.sources.some(s=>s.ok))throw new Error('Não foi possível consultar as fontes. Suas vagas foram mantidas.');
  if(data.sources.every(s=>s.ok)) {
    const checkedAt=Date.parse(data.checkedAt);
    const savedAt=Math.min(now,Number.isFinite(checkedAt)?checkedAt:now);
    try{storage.setItem(cacheKey,JSON.stringify({savedAt,data}));}catch{/* Cache quota must not block discovery. */}
  }
  return data;
}
