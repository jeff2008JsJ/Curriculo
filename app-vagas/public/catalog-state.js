import {validateJobs, parseBackupState, serializeJobs, updateJobStatus} from './store.js';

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
