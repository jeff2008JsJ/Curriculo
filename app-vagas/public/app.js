import {DAILY_JOBS, SEED_JOBS} from './seed.js';
import {openResume} from './resume-ui.js';
import {confirmAction} from './ui.js';
import {STORAGE_KEY, STATUSES, AREAS, loadState, saveJobs, serializeJobs, parseBackupState, filterJobs, safeUrl, localDateFromTimestamp, applicationDateForStatus, updateJobStatus, deadlineDays, canApplyToJob} from './store.js';
import {feedKeys, mergeCuratedJobs, mergeFeedJobs, requestFeeds} from './feeds.js';
import {canonical, bootstrap, recordChanges, createSync} from './sync.js';

const $ = selector => document.querySelector(selector);
const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const statusClass = status => ({Nova:'nova',Aplicada:'aplicada',Entrevista:'entrevista',Recusada:'recusada'}[status]);
const dateLabel = value => value ? new Intl.DateTimeFormat('pt-BR', {day:'2-digit',month:'short'}).format(new Date(value+'T12:00:00')).replace('.', '') : '';
const today = () => {const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;};
let jobs = [], editId = null, messageId = null, storageError = false, toastTimer;
let dismissedFeedKeys=[], refreshing=false, storageRevision=0, cloud;
const filters = {query:'', modality:'Todas', status:'Todos', area:'Todas', view:'all'};
$('#area-filter').innerHTML='<option value="Todas">Todas as áreas</option>'+AREAS.map(area=>`<option>${escape(area)}</option>`).join('');
$('#job-form [name="area"]').innerHTML=AREAS.map(area=>`<option>${escape(area)}</option>`).join('');
$('#job-form').noValidate=true;
document.querySelectorAll('a[href="/curriculo.pdf"]').forEach(link=>link.download='Curriculo_Jerfferson_de_Carvalho_Santos.pdf');
const mobileHelp=$('#help-button').cloneNode(true);mobileHelp.id='mobile-help';mobileHelp.textContent='Como usar o painel';$('.topbar').append(mobileHelp);

function notify(message, {undo}={}) {
  clearTimeout(toastTimer);
  // Um diálogo nativo fica na top layer: a confirmação precisa estar dentro dele.
  ($('dialog[open]') || document.body).append($('#toast'));
  $('#toast').textContent = message;
  if(undo){
    const button=document.createElement('button');
    button.type='button';button.className='text-button';button.textContent='Desfazer';
    button.addEventListener('click',undo,{once:true});$('#toast').append(button);
  }
  $('#toast').hidden = false;
  toastTimer = setTimeout(() => {$('#toast').hidden = true;}, undo?12000:4500);
}

function warnStorage(message) {
  storageError = true;
  $('#storage-warning').textContent = message;
  $('#storage-warning').hidden = false;
  $('#save-indicator').textContent = 'Atenção: alterações não salvas';
}

try { ({jobs,dismissedFeedKeys} = loadState(localStorage, SEED_JOBS)); }
catch {
  jobs = structuredClone(SEED_JOBS);
  warnStorage('Não foi possível ler seus dados salvos. Eles não foram sobrescritos. Exporte o backup para recuperá-los e importe uma cópia válida. Se o navegador bloquear o armazenamento, permita-o para salvar alterações.');
}

function commit(nextJobs, {recover = false, dismissed = dismissedFeedKeys, discovery = false} = {}) {
  if (storageError && !recover) {
    notify('Armazenamento indisponível. Exporte seus dados antes de importar um backup válido.');
    render();
    return false;
  }
  try {
    let previous;
    try{previous=loadState(localStorage,SEED_JOBS);}catch(error){if(!recover)throw error;previous={jobs,dismissedFeedKeys};}
    const next=recordChanges(previous,{jobs:nextJobs,dismissedFeedKeys:dismissed},SEED_JOBS,undefined,undefined,{discovery});
    jobs = saveJobs(localStorage, next.jobs,next);
    dismissedFeedKeys=next.dismissedFeedKeys;
    storageError = false;
    $('#storage-warning').hidden = true;
    $('#save-indicator').innerHTML = '<span class="status-dot entrevista"></span> Salvo neste navegador';
    render();
    cloud?.schedule();
    return true;
  } catch {
    notify('Não foi possível salvar. Verifique o espaço ou a permissão do navegador. Seus dados anteriores foram mantidos.');
    render();
    return false;
  }
}

function card(job) {
  const initials = job.company === 'B3' ? 'B3' : job.company === 'C6 Bank' ? 'C6' : job.company.split(/\s+/).slice(0,2).map(s=>s[0]).join('');
  const days = deadlineDays(job.deadline,today());
  const expired = days!==null && days<0;
  const canApply=canApplyToJob(job,today());
  const soon = days!==null && days>=0 && days<=5;
  const deadlineText=expired?'Prazo encerrado em':days===0?'Último dia ·':days===1?'Encerra amanhã ·':soon?`Faltam ${days} dias ·`:'Até';
  const deadline = job.deadline ? `<span class="deadline ${expired?'expired':soon?'soon':''}">${deadlineText} ${dateLabel(job.deadline)}</span>` : '';
  const attribution=job.sourceUrl?`<a href="${escape(safeUrl(job.sourceUrl))}" target="_blank" rel="noopener noreferrer">${escape(job.source)}</a>`:escape(job.source);
  return `<article class="job-card" data-job="${escape(job.id)}" aria-labelledby="title-${escape(job.id)}">
    <div class="card-main"><div class="company-line"><span class="company-mark" aria-hidden="true">${escape(initials)}</span><span class="company-name">${escape(job.company)}</span><div class="card-options">${job.featured?'<span class="recommendation">Boa conexão com seu perfil</span>':''}<button class="icon-button edit-button" data-action="edit" title="Editar vaga" aria-label="Editar vaga de ${escape(job.company)}">✎</button></div></div>
    <h3 id="title-${escape(job.id)}">${escape(job.title)}</h3>
    <div class="job-location">${escape(job.location || job.modalities.join(' / '))}</div>
    <div class="job-tags">${job.modalities.map(m=>`<span class="tag modality">${escape(m)}</span>`).join('')}${job.skills.slice(0,4).map(s=>`<span class="tag">${escape(s)}</span>`).join('')}</div>
    <p class="area-label">${escape(job.area)}${job.source?` · Fonte: ${attribution}`:''}</p><p class="fit-text">${escape(job.fit || 'Uma nova oportunidade para explorar. Edite a vaga para incluir seus pontos de conexão.')}</p>
    ${job.notes?`<details class="inline-note"><summary>Suas anotações</summary><p>${escape(job.notes)}</p></details>`:''}
    <div class="card-dates">${job.publishedOn?`<span title="${escape(job.publicationNote || '')}">Publicada em ${dateLabel(job.publishedOn)} ${escape(job.publishedOn.slice(0,4))}</span>`:`<span>${job.source?'Encontrada automaticamente':'Adicionada por você'}</span>`}${deadline}${job.appliedAt?`<span>Candidatura registrada em ${dateLabel(localDateFromTimestamp(job.appliedAt))}</span>`:''}</div></div>
    <div class="card-message-actions">${job.message?'<button class="text-button" data-action="message">Ver mensagem de apresentação</button><button class="text-button copy-button" data-action="copy"><span aria-hidden="true">▣</span> Copiar mensagem</button>':'<span class="no-message">Adicione uma mensagem personalizada.</span><button class="text-button" data-action="edit">Escrever mensagem</button>'}</div>
    <div class="card-ai-action"><button class="button secondary" data-action="resume">Preparar currículo com IA <span aria-hidden="true">↗</span></button></div>
    <div class="card-actions"><label class="status-wrap"><span class="status-dot ${statusClass(job.status)}"></span><span class="sr-only">Status da vaga de ${escape(job.company)}</span><select class="status-select" data-action="status" aria-label="Status da vaga de ${escape(job.company)}">${STATUSES.map(s=>`<option${s===job.status?' selected':''}>${s}</option>`).join('')}</select></label><button class="text-button delete-job" data-action="delete" aria-label="Excluir vaga de ${escape(job.company)}">Excluir</button><a class="button ${expired?'secondary expired-apply':'primary'} apply-button" data-action="${canApply?'apply':'view'}" href="${escape(safeUrl(job.url))}" target="_blank" rel="noopener noreferrer" title="${canApply?'Marcar como Aplicada e abrir o portal. Conclua o envio no site da empresa.':expired?'Prazo informado encerrado. Confira a disponibilidade no portal.':'Abrir o anúncio sem alterar seu status'}" aria-label="${canApply?'Candidatar a':'Ver vaga de'} ${escape(job.title)} na ${escape(job.company)} (abre outra aba)">${canApply?'Candidatar':'Ver vaga'} <span aria-hidden="true">↗</span></a></div>
    </article>`;
}

function render() {
  $('#stat-total').textContent = jobs.length;
  $('#nav-all').textContent = jobs.length;
  $('#total-badge').textContent=filterJobs(jobs,{view:filters.view}).length;
  const availableStatuses=filters.view==='new'?['Nova']:filters.view==='interviews'?['Entrevista']:filters.view==='applications'?STATUSES.filter(s=>s!=='Nova'):STATUSES;
  if(filters.view==='interviews' || (filters.status!=='Todos' && !availableStatuses.includes(filters.status)))filters.status='Todos';
  $('#status-filter').innerHTML=`<option value="Todos">${filters.view==='new'?'Novas vagas':filters.view==='interviews'?'Em entrevista':'Todos os status'}</option>${availableStatuses.map(s=>`<option>${s}</option>`).join('')}`;
  $('#status-filter').value=filters.status;$('#status-filter').disabled=availableStatuses.length===1;
  $('#nav-applications').textContent = jobs.filter(j=>j.status!=='Nova').length;
  $('#nav-interviews').textContent = $('#stat-interviews').textContent = jobs.filter(j=>j.status==='Entrevista').length;
  $('#stat-new').textContent = jobs.filter(j=>j.status==='Nova').length;
  $('#stat-applied').textContent = jobs.filter(j=>j.status==='Aplicada').length;
  let visible = filterJobs(jobs, filters);
  const sort = $('#sort').value;
  visible.sort((a,b) => sort === 'deadline' ? (a.deadline||'9999').localeCompare(b.deadline||'9999') : sort === 'recent' ? (b.publishedOn||'').localeCompare(a.publishedOn||'') : sort === 'company' ? a.company.localeCompare(b.company,'pt-BR') : Number(b.featured)-Number(a.featured));
  $('#job-list').innerHTML = visible.map(card).join('');
  $('#empty-state').hidden = visible.length > 0;
  $('#result-count').textContent = `${visible.length} ${visible.length===1?'vaga encontrada':'vagas encontradas'}`;
  $('#list-heading').firstChild.textContent = filters.view === 'applications' ? 'Suas candidaturas ' : filters.view === 'interviews' ? 'Suas entrevistas ' : filters.view==='new'?'Novas vagas ':'Minhas vagas ';
  $('#list-subtitle').textContent = filters.view === 'applications' ? 'Acompanhe as oportunidades em que você já deu o primeiro passo.' : filters.view === 'interviews' ? 'Prepare-se para as conversas que podem abrir novas portas.' : filters.view==='new'?'Ao candidatar, a vaga vai para Candidaturas sem perder seu histórico.':'Todas as oportunidades salvas, em qualquer etapa.';
  $('#clear-filters').hidden = !(filters.query || filters.modality!=='Todas' || filters.status!=='Todos' || filters.area!=='Todas');
  document.querySelectorAll('[data-view]').forEach(b => { b.classList.toggle('active',b.dataset.view===filters.view); if(b.dataset.view===filters.view)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current'); });
  document.querySelectorAll('[data-modality]').forEach(b=>{b.classList.toggle('selected',b.dataset.modality===filters.modality);b.setAttribute('aria-pressed',String(b.dataset.modality===filters.modality));});
}

function clearFilters() {
  Object.assign(filters,{query:'',modality:'Todas',status:'Todos',area:'Todas'});
  $('#search').value='';$('#status-filter').value='Todos';$('#area-filter').value='Todas';
  render();
}

function openForm(job = null) {
  editId = job?.id || null;
  const form = $('#job-form'); form.reset();
  form.dataset.revision = job?.updatedAt || '';
  $('#form-title').textContent = job ? 'Editar vaga' : 'Adicionar vaga';
  $('#form-error').textContent = '';
  clearFormErrors();
  if (job) {
    for (const key of ['company','title','url','area','status','location','publishedOn','deadline','fit','message','notes']) form.elements.namedItem(key).value = job[key] || '';
    form.elements.namedItem('skills').value = job.skills.join(', ');
    form.querySelectorAll('[name=modalities]').forEach(input => {input.checked=job.modalities.includes(input.value);});
  }
  $('#job-dialog').showModal();
}

async function copyMessage(job) {
  try {
    await navigator.clipboard.writeText(job.message);
    notify('Mensagem copiada. Agora é só colar na candidatura.');
  } catch {
    // Seleção visível para navegadores sem permissão de área de transferência.
    if (!$('#message-dialog').open) openMessage(job);
    const range = document.createRange(); range.selectNodeContents($('#message-body'));
    const selection = window.getSelection(); selection.removeAllRanges(); selection.addRange(range);
    try {if(document.execCommand('copy')){notify('Mensagem copiada.');return;}}catch{}
    notify('Mensagem selecionada. Use Copiar no menu do seu navegador.');
  }
}

function openMessage(job) {
  messageId = job.id;
  $('#message-company').textContent = `${job.company} · ${job.title}`;
  $('#message-body').textContent = job.message;
  $('#message-dialog').showModal();
}

$('#job-list').addEventListener('click', async event => {
  const button = event.target.closest('button[data-action]'); if (!button) return;
  const job = jobs.find(j=>j.id===button.closest('[data-job]').dataset.job); if(!job)return;
  if(button.dataset.action==='edit')openForm(job);
  if(button.dataset.action==='copy')copyMessage(job);
  if(button.dataset.action==='message')openMessage(job);
  if(button.dataset.action==='resume')openResume(job);
  if(button.dataset.action==='delete'){
    if(!await confirmAction({title:'Excluir esta vaga?',message:`A vaga “${job.title}” da ${job.company} e seu histórico serão removidos deste aparelho e dos outros quando a nuvem estiver ativa. Exporte um backup antes se quiser guardar uma cópia.`,action:'Excluir vaga'}))return;
    const current=jobs.find(j=>j.id===job.id);
    if(!current || current.updatedAt!==job.updatedAt){notify('Esta vaga mudou em outra aba. Confira a versão atual antes de excluir.');return;}
    const dismissed=[...new Set([...dismissedFeedKeys,...feedKeys(job)])];
    if(commit(jobs.filter(j=>j.id!==job.id),{dismissed}))notify('Vaga excluída.');
  }
});
function changeJobStatus(id,status) {
  const before=jobs.find(job=>job.id===id);if(!before)return false;
  const updated=updateJobStatus(before,status);if(updated===before)return true;
  if(!commit(jobs.map(job=>job.id===id?updated:job)))return false;
  const undo=()=>{
    const current=jobs.find(job=>job.id===id);
    if(!current || current.updatedAt!==updated.updatedAt){notify('A vaga mudou. Use o seletor de status para voltar a Nova, sem perder as alterações.');return;}
    if(commit(jobs.map(job=>job.id===id?{...job,status:before.status,appliedAt:before.appliedAt,updatedAt:new Date().toISOString()}:job)))notify('Alteração desfeita. Seu histórico foi mantido.');
  };
  notify(status==='Aplicada'?'Vaga movida para Candidaturas.':`Status atualizado para ${status}.`,{undo});
  return true;
}

function applyToJob(event) {
  if(event.type==='auxclick' && event.button!==1)return;
  const link=event.target.closest('a[data-action="apply"]');if(!link)return;
  const job=jobs.find(job=>job.id===link.closest('[data-job]').dataset.job);if(!job)return;
  event.preventDefault();
  // Opening a portal is not proof of submission; tracking can be undone.
  // Open before saving/rendering so Safari retains the direct user gesture.
  window.open(safeUrl(job.url),'_blank','noopener,noreferrer');
  if(canApplyToJob(job,today()))changeJobStatus(job.id,'Aplicada');
  else if(job.status==='Nova'){
    render();notify('O prazo informado terminou. Confira a disponibilidade no portal; a vaga não foi marcada como Aplicada.');
  }
}
$('#job-list').addEventListener('click',applyToJob);
$('#job-list').addEventListener('auxclick',applyToJob);
$('#job-list').addEventListener('change', event=>{
  if(event.target.dataset.action!=='status')return;
  const id=event.target.closest('[data-job]').dataset.job;
  const status=event.target.value;
  changeJobStatus(id,status);
  const select = [...document.querySelectorAll('[data-job]')].find(el=>el.dataset.job===id)?.querySelector('select');
  select?.focus({preventScroll:true});
});

function clearFormErrors(){
  $('#job-form').querySelectorAll('.field-error').forEach(el=>el.remove());
  $('#job-form').querySelectorAll('[aria-invalid]').forEach(el=>{el.removeAttribute('aria-invalid');el.removeAttribute('aria-describedby');});
}
function fieldError(name,message){
  const inputs=[...$('#job-form').querySelectorAll(`[name="${name}"]`)];
  const error=document.createElement('small');error.id=`error-${name}`;error.className='field-error';error.textContent=message;
  (inputs[0].closest('fieldset') || inputs[0].closest('label')).append(error);
  inputs.forEach(input=>{input.setAttribute('aria-invalid','true');input.setAttribute('aria-describedby',error.id);});
}
$('#job-form').addEventListener('submit',event=>{
  event.preventDefault();
  clearFormErrors();$('#form-error').textContent='';
  const form = new FormData(event.target);
  const modalities = form.getAll('modalities');
  if(!form.get('company').trim())fieldError('company','Informe o nome da empresa.');
  if(!form.get('title').trim())fieldError('title','Informe o cargo da vaga.');
  if(!modalities.length)fieldError('modalities','Selecione pelo menos uma modalidade.');
  if(!safeUrl(form.get('url')))fieldError('url','Informe um link válido que comece com https:// ou http://.');
  const skills = form.get('skills').split(',').map(s=>s.trim()).filter(Boolean);
  if(skills.length>12 || skills.some(s=>s.length>50))fieldError('skills','Use até 12 habilidades, com até 50 caracteres cada. Nenhuma alteração foi salva.');
  for(const input of event.target.querySelectorAll('input[maxlength],textarea[maxlength]')){
    if(input.value.length>input.maxLength && !input.hasAttribute('aria-invalid'))fieldError(input.name,`Use até ${input.maxLength} caracteres neste campo.`);
  }
  for(const input of event.target.querySelectorAll('input[type=date]'))if(input.validity.badInput)fieldError(input.name,'Informe uma data válida.');
  if(event.target.querySelector('[aria-invalid]')){$('#form-error').textContent='Confira os campos destacados abaixo.';event.target.querySelector('[aria-invalid]').focus();return;}
  const previous = jobs.find(j=>j.id===editId);
  if (editId && (!previous || previous.updatedAt !== event.target.dataset.revision)) {
    $('#form-error').textContent='Esta vaga foi alterada em outra aba. Feche e reabra o cadastro para editar a versão atual, sem perder as alterações já salvas.';
    return;
  }
  const job = {...previous,id:editId||crypto.randomUUID(),modalities,updatedAt:new Date().toISOString(),skills};
  for(const key of ['company','title','url','area','status','location','publishedOn','deadline','fit','message','notes'])job[key]=form.get(key).trim();
  job.appliedAt=applicationDateForStatus(job.status,previous?.appliedAt || '');
  if(commit(editId?jobs.map(j=>j.id===editId?job:j):[job,...jobs])){
    $('#job-dialog').close();
    if(!editId){filters.view=job.status==='Nova'?'new':'applications';clearFilters();}
    notify(editId?'Vaga atualizada. Tudo salvo.':'Nova oportunidade adicionada. Boa sorte!');
  }else{$('#form-error').textContent='Não foi possível salvar. Confira o aviso de armazenamento.';}
});

$('#add-job').addEventListener('click',()=>openForm());
$('#search').addEventListener('input',event=>{filters.query=event.target.value;render();});
$('#area-filter').addEventListener('change',event=>{filters.area=event.target.value;render();});
$('#status-filter').addEventListener('change',event=>{filters.status=event.target.value;render();});
$('#sort').addEventListener('change',render);
document.querySelectorAll('[data-modality]').forEach(b=>b.addEventListener('click',()=>{filters.modality=b.dataset.modality;render();}));
document.querySelectorAll('[data-view]').forEach(b=>b.addEventListener('click',()=>{filters.view=b.dataset.view;clearFilters();}));
document.querySelectorAll('[data-stat]').forEach(b=>b.addEventListener('click',()=>{const status=b.dataset.stat;filters.view=status==='Todos'?'all':status==='Nova'?'new':status==='Entrevista'?'interviews':'applications';clearFilters();filters.status=status==='Aplicada'?status:'Todos';render();}));
$('#clear-filters').addEventListener('click',clearFilters);$('#empty-clear').addEventListener('click',clearFilters);
document.querySelectorAll('[data-close]').forEach(b=>b.addEventListener('click',()=>b.closest('dialog').close()));
document.querySelectorAll('dialog').forEach(dialog=>dialog.addEventListener('click',event=>{if(event.target===dialog){const r=dialog.getBoundingClientRect();if(event.clientX<r.left||event.clientX>r.right||event.clientY<r.top||event.clientY>r.bottom)dialog.close();}}));
$('#copy-message-modal').addEventListener('click',()=>{const job=jobs.find(j=>j.id===messageId);if(job)copyMessage(job);});
$('#help-button').addEventListener('click',()=>$('#help-dialog').showModal());
$('#mobile-help').addEventListener('click',()=>$('#help-dialog').showModal());

function download(content, name, type='application/json') {
  const url=URL.createObjectURL(new Blob([content],{type}));
  const link=document.createElement('a');link.href=url;link.download=name;document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),10000);
}
$('#export-button').addEventListener('click',()=>{
  try {
    const raw = storageError ? localStorage.getItem(STORAGE_KEY) : null;
    download(raw||serializeJobs(jobs,{dismissedFeedKeys,sync:loadState(localStorage,SEED_JOBS).sync}),`minhas-vagas-${today()}${raw?'-recuperacao':''}.json`);
    notify('Backup exportado. Guarde este arquivo em um lugar seguro.');
  }catch{download(serializeJobs(jobs,{dismissedFeedKeys}),`minhas-vagas-${today()}.json`);notify('Cópia das vagas exibidas exportada.');}
});
$('#import-button').addEventListener('click',()=>$('#import-file').click());
$('#import-file').addEventListener('change',async event=>{
  const file=event.target.files[0];if(!file)return;
  try {
    if(file.size>10000000)throw new Error('O arquivo deve ter até 10 MB.');
    const importedState=parseBackupState(await file.text());
    const imported=importedState.jobs;
    if(!await confirmAction({title:`Importar ${imported.length} vagas?`,message:'Isso substituirá as vagas e os status deste navegador e será sincronizado com os outros aparelhos quando a nuvem estiver ativa. Exporte um backup antes.',action:'Substituir pelas vagas do backup'}))return;
    if(commit(imported,{recover:true,dismissed:importedState.dismissedFeedKeys})){storageRevision++;clearFilters();notify('Backup importado com sucesso.');}
  }catch(error){notify(`Não foi possível importar. ${error.message}`);}
  finally{event.target.value='';}
});
window.addEventListener('storage',event=>{
  if(event.key!==STORAGE_KEY && event.key!==null)return;
  storageRevision++;
  try{({jobs,dismissedFeedKeys}=loadState(localStorage,SEED_JOBS));storageError=false;$('#storage-warning').hidden=true;$('#save-indicator').innerHTML='<span class="status-dot entrevista"></span> Salvo neste navegador';render();notify('Vagas atualizadas por outra aba.');}
  catch{warnStorage('Os dados de outra aba não puderam ser lidos. Exporte um backup antes de continuar.');}
  cloud?.schedule();
});
render();

cloud=createSync({seed:SEED_JOBS,
  read:()=>{if(storageError)throw new Error('Armazenamento indisponível');return loadState(localStorage,SEED_JOBS);},
  write:state=>{
    const changed=canonical({jobs,dismissedFeedKeys})!==canonical({jobs:state.jobs,dismissedFeedKeys:state.dismissedFeedKeys});
    const saved=saveJobs(localStorage,state.jobs,state);
    jobs=saved;dismissedFeedKeys=state.dismissedFeedKeys;
    if(changed){storageRevision++;render();}
  },
  status:message=>{$('#sync-state').textContent=storageError?'Sincronização pausada: recupere o armazenamento deste aparelho.':message;}
});
$('#sync-now').addEventListener('click',()=>cloud.run());
window.addEventListener('online',()=>cloud.run());
document.addEventListener('visibilitychange',()=>{if(!document.hidden)cloud.run();});
window.addEventListener('focus',()=>cloud.run());
setInterval(()=>{if(!document.hidden)cloud.poll();},120000);
cloud.run().finally(()=>{
  if(storageError || !jobs.length)return;
  const curated=mergeCuratedJobs(jobs,DAILY_JOBS,dismissedFeedKeys,today());
  if(curated.added)commit(curated.jobs,{discovery:true});
});

async function refreshJobs({manual=false}={}) {
  if(refreshing)return;
  const button=$('#refresh-jobs'),state=$('#feed-state');
  const report=message=>{state.textContent=message;if(manual)notify(message);};
  if(storageError){report('A busca está pausada até recuperar o armazenamento. Seus dados não serão sobrescritos.');return;}
  refreshing=true;button.disabled=true;button.textContent='Consultando fontes…';state.textContent='Buscando oportunidades nas fontes públicas…';
  const revision=storageRevision;
  try {
    const result=await requestFeeds(localStorage);
    if(revision!==storageRevision || storageError){report('Sua lista mudou durante a consulta. Atualize novamente para usar a versão atual.');return;}
    // Read again at completion: edits/status changes made while waiting win.
    const current=loadState(localStorage,SEED_JOBS);
    const merged=mergeFeedJobs(current.jobs,result.jobs,current.dismissedFeedKeys,{deleted:current.sync?.deleted});
    if(merged.added && !commit(merged.jobs,{dismissed:current.dismissedFeedKeys,discovery:true}))throw new Error('Não foi possível salvar as novas vagas. Seus dados anteriores foram mantidos.');
    const failed=result.sources.filter(source=>!source.ok).map(source=>source.name);
    const checked=new Date(result.checkedAt);
    const when=Number.isFinite(checked.getTime())?checked.toLocaleString('pt-BR'):'';
    const summary=merged.added?`${merged.added===1?'1 nova vaga adicionada':merged.added+' novas vagas adicionadas'}. Veja a aba Novas vagas.`:'Nenhuma vaga nova encontrada. Suas vagas salvas foram mantidas.';
    const cached=result.localCache || result.sources.some(source=>source.cached);
    const consultation=cached?`Consulta${when?' de '+when:''} reaproveitada: os resultados ficam em cache por até 6 horas.`:`Fontes consultadas${when?' em '+when:''}.`;
    report(`${manual?'Verificação concluída. ':''}${summary} ${consultation}${failed.length?' Fonte indisponível: '+failed.join(', ')+'.':''}${merged.limited?' Limite de 2.000 vagas atingido; exporte um backup e libere espaço.':''}`);
  }catch{report('Não foi possível atualizar as vagas. Seus dados anteriores foram mantidos. Confira a conexão e tente novamente.');}
  finally{refreshing=false;button.disabled=false;button.textContent='Atualizar vagas';}
}
$('#refresh-jobs').addEventListener('click',()=>refreshJobs({manual:true}));
refreshJobs();
