import {AREAS, MODALITIES, STATUSES, safeUrl, serializeJobs, canApplyToJob} from './store.js';
import {mergeFeedJobs, requestFeeds} from './feeds.js';
import {VISITOR_KEY, REMOTE_LOCATION, catalogLocationOptions, filterCatalogJobs, externalJobSearchLinks, memberKey, loadVisitorState, saveVisitorJobs, trackVisitorJob} from './catalog-state.js';
import {recordChanges, createSync} from './sync.js';
import {bindJobSearch, confirmAction} from './ui.js';
import {validateAccountFields, suggestUsername, accountRequest} from './account-form.js';
import {createMemberResume} from './member-resume.js';
import {createPixCheckout} from './pix.js';
import {ACCOUNT_EVENT, accountKey, clearMemberCache, setMemberTheme, signalAccountChange} from './account-session.js';

const $=selector=>document.querySelector(selector);
const memberResume=createMemberResume($('#member-resume-dialog'));
const pixCheckout=createPixCheckout($('#pix-dialog'),$('#open-pix'),$('#pix-badge'),()=>$('#open-account').click());
const escape=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const deleteDialog=$('#delete-account-dialog');
const defaultFilters={query:'',area:'Todas',modality:'Todas',uf:'',city:'',period:'',status:'Todos',pcdOnly:false};
const filters={...defaultFilters};
let catalog=[], state={jobs:[],dismissedFeedKeys:[]}, account=null, key=VISITOR_KEY, writable=true;
let view='explore', refreshing=false, cloud=null, epoch=0, timer, accountBusy=false, ownerPanel=null;
const today=()=>{const date=new Date();return `${date.getFullYear()}-${String(date.getMonth()+1).padStart(2,'0')}-${String(date.getDate()).padStart(2,'0')}`;};
const notify=message=>{clearTimeout(timer);$('#toast').textContent=message;$('#toast').hidden=false;timer=setTimeout(()=>$('#toast').hidden=true,6000);};
const read=()=>loadVisitorState(localStorage,key);

function loadLocal() {
  try{state=read();writable=true;$('#storage-warning').hidden=true;}
  catch{state={jobs:[],dismissedFeedKeys:[]};writable=false;$('#storage-warning').hidden=false;$('#storage-warning').textContent='Não foi possível ler suas vagas salvas. Os dados não foram sobrescritos. Verifique o armazenamento antes de continuar.';}
}
function commit(update,{bookmark=false}={}) {
  if(!writable){notify('Armazenamento indisponível. Seus dados anteriores não foram alterados.');return false;}
  try{
    const latest=read();
    const changed=recordChanges(latest,{jobs:update(latest.jobs),dismissedFeedKeys:latest.dismissedFeedKeys},[],Date.now(),crypto.randomUUID(),{bookmark});
    saveVisitorJobs(localStorage,changed.jobs,changed,key);state=changed;render();cloud?.schedule();return true;
  }catch{notify('Não foi possível salvar. Suas vagas anteriores foram mantidas. Baixe um backup e confira o espaço do navegador.');return false;}
}
function card(job) {
  const saved=state.jobs.find(item=>item.id===job.id);
  const item=saved||job;
  const initials=item.company.split(/\s+/).slice(0,2).map(word=>word[0]).join('');
  const source=item.sourceUrl||item.url;
  return `<article class="job-card" data-job="${escape(item.id)}"><div class="card-content"><div class="company-line"><span class="company-mark" aria-hidden="true">${escape(initials)}</span><span>${escape(item.company)}</span></div><h3>${escape(item.title)}</h3><p class="location">${escape(item.location)}</p><div class="tags"><span class="tag">${escape(item.modalities.join(' / '))}</span><span class="tag area">${escape(item.area)}</span>${job.pcd===true?'<span class="tag tag-pcd">PCD</span>':''}${saved?`<span class="tag">${escape(saved.status)}</span>`:''}</div><p class="source">Fonte: <a href="${escape(safeUrl(source))}" target="_blank" rel="noopener noreferrer">${escape(item.source||'Anúncio original')} ↗</a>${item.publishedOn?` · ${escape(item.publishedOn.split('-').reverse().join('/'))}`:''}</p>${item.appliedAt?`<p class="source">Candidatura registrada em ${escape(new Date(item.appliedAt).toLocaleDateString('pt-BR'))}</p>`:''}${item.deadline?`<p class="source">Prazo informado: ${escape(item.deadline.split('-').reverse().join('/'))}</p>`:''}</div><div class="card-actions">${view==='saved'?`<label class="sr-only" for="status-${escape(item.id)}">Status de ${escape(item.title)}</label><select id="status-${escape(item.id)}" class="status-select" data-action="status">${STATUSES.map(status=>`<option${status===item.status?' selected':''}>${status}</option>`).join('')}</select>`:`<button type="button" class="button ${saved?'secondary':'primary'}" data-action="save"${saved?' disabled':''}>${saved?'Salva em Minhas vagas':'Salvar vaga'}</button>`}<a class="button secondary" href="${escape(safeUrl(item.url))}" target="_blank" rel="noopener noreferrer" data-action="apply">${canApplyToJob(item,today())?'Candidatar ↗':'Ver anúncio ↗'}</a>${view==='saved'?'<button class="text-button remove" type="button" data-action="remove">Remover</button>':''}<button type="button" class="text-button" data-action="resume">Currículo e carta com IA</button></div></article>`;
}
function renderLocationFilters(jobs) {
  const {ufs,cities}=catalogLocationOptions(jobs,filters.uf);
  const uf=$('#uf-filter'),city=$('#city-filter');
  if(!ufs.some(option=>option.value===filters.uf))filters.uf='';
  if(!cities.some(option=>option.value===filters.city))filters.city='';
  uf.replaceChildren(new Option('Todos os estados',''),...ufs.map(({value,label})=>new Option(label,value)));
  uf.value=filters.uf;
  city.disabled=cities.length===0;
  const placeholder=filters.uf===REMOTE_LOCATION?'Não se aplica':!filters.uf?'Selecione um estado':cities.length?'Todas as cidades':'Sem cidades informadas';
  city.replaceChildren(new Option(placeholder,''),...cities.map(({value,label})=>new Option(label,value)));
  city.value=filters.city;
}
function renderExternalSearch(query=$('#search').value) {
  const nav=$('#external-search');
  nav.hidden=view==='saved';
  if(nav.hidden)return;
  const cityLabel=filters.city?$('#city-filter').selectedOptions[0].text:'';
  const links=externalJobSearchLinks({...filters,query,cityLabel});
  for(const link of nav.querySelectorAll('[data-portal]'))link.href=links[link.dataset.portal];
}
function render({searchSubmitted=false}={}) {
  $('#catalog-count').textContent=catalog.length;$('#saved-count').textContent=state.jobs.length;
  const jobs=view==='saved'?state.jobs:catalog;
  renderLocationFilters(jobs);
  renderExternalSearch();
  const visible=filterCatalogJobs(jobs,{...filters,status:view==='saved'?filters.status:'Todos'});
  visible.sort((a,b)=>$('#sort').value==='company'?a.company.localeCompare(b.company,'pt-BR'):(b.publishedOn||'').localeCompare(a.publishedOn||''));
  $('#catalog-list').innerHTML=visible.map(card).join('');
  $('#list-heading').textContent=view==='saved'?'Minhas vagas':'Explore oportunidades';
  $('#list-eyebrow').textContent=view==='saved'?(account?`ESPAÇO DE ${account.name.toLocaleUpperCase('pt-BR')}`:'SEU ACOMPANHAMENTO NESTE NAVEGADOR'):'UM MUNDO DE POSSIBILIDADES';
  $('#status-field').hidden=view!=='saved';$('#export-saved').hidden=view!=='saved';
  $('#publication-field').hidden=view==='saved';
  $('#pcd-filter').hidden=view==='saved';
  $('#pcd-filter').setAttribute('aria-pressed',String(filters.pcdOnly));
  $('#result-count').textContent=`${searchSubmitted?'Busca concluída: ':''}${visible.length} ${visible.length===1?'vaga encontrada':'vagas encontradas'}`;
  $('#clear-filters').hidden=Object.keys(filters).every(key=>filters[key]===defaultFilters[key]);
  $('#empty-state').hidden=visible.length>0;
  $('#empty-title').textContent=view==='saved'&&!state.jobs.length?'Seu próximo passo começa com uma vaga.':'Nenhuma vaga com esses filtros.';
  $('#empty-description').textContent=view==='saved'&&!state.jobs.length?'Abra Explorar vagas e salve as oportunidades que interessarem.':'Tente outra busca ou atualize as fontes públicas.';
  document.querySelectorAll('[data-view]').forEach(button=>{button.classList.toggle('active',button.dataset.view===view);if(button.dataset.view===view)button.setAttribute('aria-current','page');else button.removeAttribute('aria-current');});
}
$('#area-filter').innerHTML+=AREAS.map(area=>`<option>${escape(area)}</option>`).join('');
$('#modality-filter').append(...MODALITIES.map(modality=>new Option(modality)));
bindJobSearch($('#job-search'),(query,feedback)=>{filters.query=query;render(feedback);},renderExternalSearch);
$('#pcd-filter').addEventListener('click',()=>{filters.pcdOnly=!filters.pcdOnly;render();});
$('#area-filter').addEventListener('change',event=>{filters.area=event.target.value;render();});
$('#modality-filter').addEventListener('change',event=>{filters.modality=event.target.value;render();});
$('#uf-filter').addEventListener('change',event=>{filters.uf=event.target.value;filters.city='';render();});
$('#city-filter').addEventListener('change',event=>{filters.city=event.target.value;render();});
$('#publication-filter').addEventListener('change',event=>{filters.period=event.target.value;render();});
$('#status-filter').addEventListener('change',event=>{filters.status=event.target.value;render();});
$('#sort').addEventListener('change',render);
function clearFilters(){
  Object.assign(filters,defaultFilters);
  $('#search').value=filters.query;
  $('#area-filter').value=filters.area;
  $('#modality-filter').value=filters.modality;
  $('#publication-filter').value=filters.period;
  $('#status-filter').value=filters.status;
  render();
}
$('#clear-filters').addEventListener('click',clearFilters);
document.querySelectorAll('[data-view]').forEach(button=>button.addEventListener('click',()=>{view=button.dataset.view;clearFilters();}));
document.querySelectorAll('[data-explore]').forEach(link=>link.addEventListener('click',event=>{
  if(event.defaultPrevented||event.button!==0||event.ctrlKey||event.metaKey||event.shiftKey||event.altKey)return;
  if(view!=='explore'){view='explore';clearFilters();}
}));
$('#catalog-list').addEventListener('click',async event=>{
  const button=event.target.closest('button[data-action]');if(!button)return;
  const id=button.closest('[data-job]').dataset.job;
  const job=state.jobs.find(item=>item.id===id)||catalog.find(item=>item.id===id);if(!job)return;
  if(button.dataset.action==='resume'){
    if(account)memberResume.open(job);
    else $('#open-account').click();
  }
  if(button.dataset.action==='save'&&commit(jobs=>jobs.some(item=>item.id===job.id)?jobs:trackVisitorJob(jobs,job),{bookmark:true}))notify('Vaga salva. Você pode acompanhá-la em Minhas vagas.');
  if(button.dataset.action==='remove'){
    const version=epoch;
    if(!await confirmAction({title:'Remover das minhas vagas?',message:'Seu acompanhamento desta vaga será removido da sua lista e da sua conta, se estiver conectado. O anúncio continua no catálogo público.',action:'Remover vaga'}))return;
    if(version!==epoch){notify('A conta mudou. Confira sua lista antes de remover.');return;}
    if(commit(jobs=>jobs.filter(item=>item.id!==id)))notify('Vaga removida do seu acompanhamento.');
  }
});
$('#catalog-list').addEventListener('change',event=>{
  if(event.target.dataset.action!=='status')return;
  const job=state.jobs.find(item=>item.id===event.target.closest('[data-job]').dataset.job);if(!job)return;
  if(commit(jobs=>trackVisitorJob(jobs,job,event.target.value)))notify('Status atualizado.');else render();
});
function apply(event){
  if(event.type==='auxclick'&&event.button!==1)return;
  const link=event.target.closest('a[data-action="apply"]');if(!link)return;
  const id=link.closest('[data-job]').dataset.job;
  const job=state.jobs.find(item=>item.id===id)||catalog.find(item=>item.id===id);if(!job)return;
  event.preventDefault();window.open(safeUrl(job.url),'_blank','noopener,noreferrer');
  if(canApplyToJob(job,today())&&commit(jobs=>trackVisitorJob(jobs,job,'Aplicada')))notify('Registrada em Minhas vagas. Conclua o envio no site da empresa; o painel não envia candidaturas.');
}
$('#catalog-list').addEventListener('click',apply);$('#catalog-list').addEventListener('auxclick',apply);
$('#export-saved').addEventListener('click',()=>{
  const content=writable?serializeJobs(state.jobs,state):localStorage.getItem(key);if(!content){notify('Nenhum dado disponível para exportar.');return;}
  const url=URL.createObjectURL(new Blob([content],{type:'application/json'})),link=document.createElement('a');
  link.href=url;link.download=`minhas-vagas-${account?.username||'visitante'}.json`;link.click();setTimeout(()=>URL.revokeObjectURL(url),10000);
  notify('Backup baixado. Guarde sua cópia em um lugar seguro.');
});
$('#share-catalog').addEventListener('click',async()=>{
  try{await navigator.clipboard.writeText(location.origin+'/');notify('Link copiado. Compartilhe o catálogo público; seu acompanhamento não acompanha o link.');}
  catch{notify('Copie o endereço deste site na barra do navegador para compartilhar.');}
});
async function refresh({manual=false}={}){
  if(refreshing)return;refreshing=true;$('#refresh-catalog').disabled=true;$('#catalog-state').textContent='Consultando fontes públicas…';
  try{
    const result=await requestFeeds(localStorage,fetch,Date.now(),{catalog:true});
    catalog=mergeFeedJobs([],result.jobs,[],{catalog:true}).jobs;render();
    const failed=result.sources.filter(source=>!source.ok).map(source=>source.name);
    const cached=result.localCache||result.sources.some(source=>source.cached);
    const date=new Date(result.checkedAt);
    const message=`${catalog.length} oportunidades no catálogo.${cached?' Consulta recente reutilizada (cache de até 6 horas).':''}${Number.isFinite(date.getTime())?' Fontes consultadas em '+date.toLocaleString('pt-BR')+'.':''}${failed.length?' Fonte indisponível: '+failed.join(', ')+'.':''} Confira a disponibilidade no anúncio.`;
    $('#catalog-state').textContent=message;if(manual)notify('Atualização concluída. '+message);
  }catch{$('#catalog-state').textContent='Fontes indisponíveis. Tente novamente mais tarde; suas vagas salvas foram mantidas.';if(manual)notify($('#catalog-state').textContent);}
  finally{refreshing=false;$('#refresh-catalog').disabled=false;}
}
$('#refresh-catalog').addEventListener('click',()=>refresh({manual:true}));
$('#open-member-resume').addEventListener('click',()=>memberResume.open());
function switchAccount(next,nextOwnerPanel=null){
  cloud?.stop();
  if(deleteDialog.open&&accountKey(next)!==accountKey(account))deleteDialog.close();
  account=next;ownerPanel=nextOwnerPanel;epoch++;const currentEpoch=epoch;
  pixCheckout.setAccount(accountKey(account));
  memberResume.setAccount(account);$('#open-member-resume').hidden=!account;
  cloud=null;key=account?memberKey(accountKey(account)):VISITOR_KEY;loadLocal();render();
  $('#open-account').textContent=account?`${account.name} · Minha conta`:'Entrar / Criar conta';
  $('#open-account').hidden=Boolean(ownerPanel);
  $('#my-panel').href=ownerPanel||'/meu-painel';
  $('#panel-label').textContent=ownerPanel?'Painel':'Meu painel';
  $('#my-panel').hidden=!account&&!ownerPanel;
  $('#logout').hidden=!account&&!ownerPanel;$('#sync-member').hidden=!account;$('#open-delete-account').hidden=!account;
  setMemberTheme(account);
  $('#member-sync-state').textContent=account?'Verificando suas vagas na nuvem…':'Você está navegando sem conta. Suas vagas ficam apenas neste navegador.';
  if(!account)return;
  const guard=()=>{if(epoch!==currentEpoch||!writable)throw new Error('Conta alterada ou armazenamento indisponível');};
  cloud=createSync({seed:[],endpoint:'/api/member/sync',account:accountKey(account),
    read:()=>{guard();return read();},
    write:next=>{guard();saveVisitorJobs(localStorage,next.jobs,next,key);state=next;render();},
    status:message=>{if(epoch===currentEpoch)$('#member-sync-state').textContent=message;}
  });
  cloud.run();
}
async function checkAccount(){
  if(accountBusy)return;
  const currentEpoch=epoch;
  try{
    const result=await accountRequest('/api/account');
    if(accountBusy||currentEpoch!==epoch)return;
    const nextOwnerPanel=result.ownerPanel??null;
    if(accountKey(result.account)!==accountKey(account)||nextOwnerPanel!==ownerPanel)switchAccount(result.account,nextOwnerPanel);
    else cloud?.run();
  }catch{if(!account&&!accountBusy&&currentEpoch===epoch)$('#member-sync-state').textContent='Login temporariamente indisponível. Você pode explorar e salvar vagas neste navegador.';}
}
$('#sync-member').addEventListener('click',()=>cloud?.run());
const accountFields=['name','username','password'];
let usernameEdited=false;
const accountInput=field=>$('#account-form').elements.namedItem(field);
function updateUsernameSuggestion(){
  const mode=$('#account-mode').value,register=mode==='register';
  if(register&&!usernameEdited)accountInput('username').value=suggestUsername(accountInput('name').value);
  const username=accountInput('username').value.trim().toLowerCase();
  const valid=username&&!validateAccountFields({username,password:'valid!'},mode).username;
  $('#account-username-preview').hidden=!register||!valid;
  $('#account-username-preview').textContent=valid?'Seu login será: '+username:'';
}
function fieldError(field,message=''){
  const error=$('#account-'+field+'-error');error.textContent=message;error.hidden=!message;
  if(message)accountInput(field).setAttribute('aria-invalid','true');else accountInput(field).removeAttribute('aria-invalid');
}
function clearAccountErrors(){accountFields.forEach(field=>fieldError(field));$('#account-error').hidden=true;}
$('#open-account').addEventListener('click',()=>{clearAccountErrors();$('#account-dialog').showModal();});
$('#close-account').addEventListener('click',()=>$('#account-dialog').close());
$('#account-dialog').addEventListener('close',()=>{accountInput('password').value='';clearAccountErrors();});
$('#account-mode').addEventListener('change',()=>{
  clearAccountErrors();
  const register=$('#account-mode').value==='register';
  $('#name-field').hidden=!register;$('#registration-note').hidden=!register;
  $('#account-form [name="name"]').required=register;
  const password=$('#account-form [name="password"]');password.autocomplete=register?'new-password':'current-password';
  password.minLength=register?6:1;
  if(register)password.maxLength=128;else password.removeAttribute('maxlength');
  updateUsernameSuggestion();
  $('#submit-account').textContent=register?'Criar minha conta':'Entrar';
});
$('#account-form').noValidate=true;
$('#account-form').addEventListener('input',event=>{
  const field=event.target.name;
  if(field==='username')usernameEdited=true;
  if(field==='name'||field==='username')updateUsernameSuggestion();
  if(field==='name'&&!usernameEdited&&accountInput('username').getAttribute('aria-invalid')==='true'){
    const errors=validateAccountFields(Object.fromEntries(new FormData(event.currentTarget)),$('#account-mode').value);
    fieldError('username',errors.username);
  }
  if(accountFields.includes(field)&&event.target.getAttribute('aria-invalid')==='true'){
    const errors=validateAccountFields(Object.fromEntries(new FormData(event.currentTarget)),$('#account-mode').value);
    fieldError(field,errors[field]);
    if(!$('#account-form [aria-invalid="true"]'))$('#account-error').hidden=true;
  }
});
$('#account-form').addEventListener('submit',async event=>{
  event.preventDefault();if(accountBusy)return;updateUsernameSuggestion();clearAccountErrors();
  const values=Object.fromEntries(new FormData(event.target)),mode=$('#account-mode').value;
  const errors=validateAccountFields(values,mode);
  if(Object.keys(errors).length){
    for(const [field,message] of Object.entries(errors))fieldError(field,message);
    $('#account-error').textContent='Confira os campos indicados. Seus dados foram mantidos.';$('#account-error').hidden=false;
    accountInput(Object.keys(errors)[0]).focus();return;
  }
  accountBusy=true;$('#submit-account').disabled=true;
  try{
    const result=await accountRequest('/api/account/'+mode,values);
    event.target.reset();usernameEdited=false;$('#account-mode').dispatchEvent(new Event('change'));$('#account-dialog').close();
    signalAccountChange();
    location.replace(result.redirect);
  }catch(error){
    $('#account-error').textContent=error.message;$('#account-error').hidden=false;
    if(mode==='register'&&error.status===409){fieldError('username',error.message);accountInput('username').focus();}
  }
  finally{accountBusy=false;$('#submit-account').disabled=false;}
});
$('#logout').addEventListener('click',async()=>{
  if(accountBusy)return;accountBusy=true;
  try{await accountRequest('/api/account/logout',{});switchAccount(null);signalAccountChange();notify('Sessão encerrada. Nenhuma vaga da conta aparece no modo sem conta.');}
  catch(error){notify(error.message);}finally{accountBusy=false;}
});
const deleteForm=$('#delete-account-form');
const deleteError=$('#delete-account-error');
$('#open-delete-account').addEventListener('click',()=>{
  if(!account||accountBusy)return;
  deleteForm.reset();deleteError.hidden=true;deleteDialog.showModal();
});
const cancelDelete=$('#cancel-delete-account'), submitDelete=$('#submit-delete-account');
cancelDelete.addEventListener('click',()=>deleteDialog.close());
deleteDialog.addEventListener('cancel',event=>{if(submitDelete.disabled)event.preventDefault();});
deleteDialog.addEventListener('close',()=>deleteForm.reset());
deleteForm.addEventListener('submit',async event=>{
  event.preventDefault();
  if(!account||accountBusy)return;
  const deletedKey=key, owner=accountKey(account);
  const password=new FormData(deleteForm).get('password');
  deleteError.hidden=true;accountBusy=true;submitDelete.disabled=cancelDelete.disabled=true;
  cloud?.stop();
  try{
    await accountRequest('/api/account/delete',{password},{account:owner,timeout:65000});
    switchAccount(null);
    clearMemberCache(owner);
    signalAccountChange(deletedKey);
    $('#open-account').focus();
    notify('Sua conta foi excluída. Você pode continuar explorando vagas e se candidatando sem conta.');
  }catch(error){
    if(accountKey(account)===owner)switchAccount(account);
    deleteError.textContent=error.message;deleteError.hidden=false;
  }finally{accountBusy=false;submitDelete.disabled=cancelDelete.disabled=false;}
});
window.addEventListener('storage',event=>{
  if(event.key===ACCOUNT_EVENT){
    let deletedKey;
    try{deletedKey=JSON.parse(event.newValue)?.deletedKey;}catch{}
    if(deletedKey===key)switchAccount(null);
    checkAccount();return;
  }
  if(event.key===key){loadLocal();render();if(event.newValue!==null)cloud?.schedule();}
});
window.addEventListener('online',()=>{checkAccount();});
window.addEventListener('focus',()=>{checkAccount();});
document.addEventListener('visibilitychange',()=>{if(!document.hidden)checkAccount();});
setInterval(()=>{if(!document.hidden)checkAccount();},120000);
loadLocal();render();checkAccount();refresh();
if(new URLSearchParams(location.search).get('entrar')==='1')$('#open-account').click();
