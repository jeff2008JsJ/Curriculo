// Only our same-origin server talks to Gemini. No key or provider SDK ships here.
import {confirmAction, dismissOnBackdrop} from './ui.js';
import {coverLetterJob, createCoverLetter} from './cover-letter.js';
const $ = selector => document.querySelector(selector);
const drafts = new Map();
let activeJob = null;
let controller = null;
let requestVersion = 0;
// An edited target is a different resume version, not a cache hit by vacancy ID.
const draftKey = job => job ? JSON.stringify([job.id, job.company, job.title]) : '';
const letter=createCoverLetter($('#resume-dialog .cover-letter'),{
  async generate(){
    if(!activeJob)return;
    const body=coverLetterJob(activeJob,$('#resume-description').value);
    controller?.abort();controller=new AbortController();
    const version=++requestVersion, current=controller;
    const timer=setTimeout(()=>current.abort(),45000);
    busy(true,true);letter.message('Gerando carta de apresentação…');
    try {
      const response=await request('/api/resume/letter',body,current.signal);
      const result=await response.json();
      if(version===requestVersion&&$('#resume-dialog').open)letter.show(result.text);
    }catch(error){
      if(version===requestVersion&&$('#resume-dialog').open){
        letter.message(error.name==='AbortError'?'A IA demorou para responder. Tente novamente.':error.message);
      }
    }finally{
      clearTimeout(timer);
      if(version===requestVersion&&$('#resume-dialog').open)busy(false);
    }
  },
  download:async text=>(await request('/api/resume/letter/pdf',{text})).blob(),
});

async function request(path, body, signal) {
  const response = await fetch(path, {method:'POST', headers:{'Content-Type':'application/json','X-Requested-With':'ProximoPasso'},body:JSON.stringify(body),signal});
  if(!response.ok) {
    const error = await response.json().catch(()=>({}));
    throw new Error(error.error || 'Não foi possível concluir. Tente novamente.');
  }
  return response;
}

function paint(result) {
  $('#resume-text').value = result.text;
  const messages = {base:'Currículo preenchido com seus dados atuais. Use a IA para destacar o que combina com esta vaga.',ai:'Adaptado com Gemini. Revise o resumo, os dados e as habilidades antes de usar.',fallback:'A IA está indisponível no momento. Nenhuma adaptação por IA foi feita; seu texto e suas edições continuam disponíveis para revisar e baixar.'};
  $('#resume-state').textContent = messages[result.mode] || messages.fallback;
  $('#resume-state').classList.toggle('warning',result.mode==='fallback');
  $('#resume-notes').replaceChildren();
  for(const note of result.notes || []) {
    const item = document.createElement('li');item.textContent = note;$('#resume-notes').append(item);
  }
  $('#resume-review').hidden = !(result.notes?.length);
}

function remember() {
  if(!activeJob)return;
  const previous = drafts.get(draftKey(activeJob));
  if(previous)drafts.set(draftKey(activeJob),{...previous,text:$('#resume-text').value,description:$('#resume-description').value});
}

function busy(loading,letterOnly=false) {
  $('#generate-resume').disabled = loading;
  $('#generate-resume').textContent = loading && !letterOnly ? 'Adaptando com IA…' : 'Adaptar com IA';
  letter.setDisabled(loading,loading);
  $('#resume-text').readOnly = loading;
  $('#resume-description').disabled = loading;
  $('#resume-dialog').setAttribute('aria-busy',String(loading));
  $('#copy-resume').disabled = loading || !$('#resume-text').value;
  $('#download-resume-pdf').disabled = loading || !$('#resume-text').value;
  $('#download-resume-text').disabled = loading || !$('#resume-text').value;
}

export async function openResume(job) {
  controller?.abort();
  const version=++requestVersion;
  activeJob = {...job};
  letter.reset();
  $('#resume-target').textContent = `${job.title} · ${job.company}`;
  $('#resume-error').textContent = '';
  $('#resume-action-status').textContent = '';
  $('#resume-description').value = drafts.get(draftKey(job))?.description || '';
  $('#resume-text').value = '';
  $('#resume-state').textContent = 'Preenchendo com seu currículo atual…';
  $('#resume-review').hidden = true;
  $('#resume-dialog').showModal();
  const saved = drafts.get(draftKey(job));
  if(saved){paint(saved);busy(false);return;}
  controller = new AbortController();
  busy(true);
  // Base prefilling is local to this server: opening the dialog does not call AI.
  try {
    const response = await request('/api/resume/base',{job:activeJob},controller.signal);
    const result = await response.json();
    if(version!==requestVersion)return;
    drafts.set(draftKey(job),result);paint(result);
  } catch(error) {
    if(version===requestVersion && error.name!=='AbortError'){
      $('#resume-state').textContent = 'Não foi possível preencher agora. O currículo original continua disponível.';
      $('#resume-error').textContent = error.message;
    }
  } finally {if(version===requestVersion && $('#resume-dialog').open)busy(false);}
}

$('#generate-resume').addEventListener('click',async()=>{
  const description = $('#resume-description').value;
  if(description.length>12000){$('#resume-error').textContent='Use até 12.000 caracteres na descrição.';return;}
  if(drafts.get(draftKey(activeJob))?.edited && !await confirmAction({title:'Adaptar o currículo novamente?',message:'Uma nova adaptação com IA substituirá suas edições. Se a IA falhar, seu texto será mantido.',action:'Adaptar novamente'}))return;
  controller?.abort();controller = new AbortController();
  const version=++requestVersion;
  const generationController=controller;
  const signal = controller.signal;
  const timer = setTimeout(()=>generationController.abort(),45000);
  $('#resume-error').textContent='';$('#resume-action-status').textContent='';
  busy(true);
  try {
    const response = await request('/api/resume',{job:{...activeJob,description}},signal);
    const result = await response.json();
    if(version!==requestVersion)return;
    // A provider failure is not permission to erase an existing reviewed draft.
    if(result.mode!=='ai' && $('#resume-text').value){
      result.text=$('#resume-text').value;
      result.edited=drafts.get(draftKey(activeJob))?.edited || false;
    }
    drafts.set(draftKey(activeJob),{...result,description});paint(result);
  } catch(error) {
    if(version===requestVersion && $('#resume-dialog').open)$('#resume-error').textContent=error.name==='AbortError'?'A IA demorou para responder. Seu currículo preenchido continua disponível; tente novamente.':`${error.message} Seu texto foi mantido.`;
  } finally {clearTimeout(timer);if(version===requestVersion && $('#resume-dialog').open)busy(false);}
});

function saveFile(blob, name) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');link.href=url;link.download=name;document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),10000);
}

$('#copy-resume').addEventListener('click',async()=>{
  try {await navigator.clipboard.writeText($('#resume-text').value);$('#resume-action-status').textContent='Currículo copiado. Cole onde precisar.';}
  catch {$('#resume-text').focus();$('#resume-text').select();$('#resume-action-status').textContent='Texto selecionado. Use Copiar no menu do navegador.';}
});
$('#download-resume-text').addEventListener('click',()=>{
  saveFile(new Blob([$('#resume-text').value],{type:'text/plain;charset=utf-8'}),'Curriculo_Jerfferson_de_Carvalho_Santos_Adaptado.txt');
  $('#resume-action-status').textContent='Texto baixado com as suas edições.';
});
$('#download-resume-pdf').addEventListener('click',async()=>{
  const button=$('#download-resume-pdf');button.disabled=true;$('#resume-error').textContent='';
  try {
    const response=await request('/api/resume/pdf',{text:$('#resume-text').value});
    saveFile(await response.blob(),'Curriculo_Jerfferson_de_Carvalho_Santos_Adaptado.pdf');
    $('#resume-action-status').textContent='PDF baixado com o texto revisado.';
  } catch(error) {$('#resume-error').textContent=`${error.message} Você também pode baixar o texto.`;}
  finally {button.disabled=false;}
});
$('#resume-description').addEventListener('input',remember);
$('#resume-text').addEventListener('input',()=>{
  // Keep edits in this tab while allowing regeneration to detect manual changes.
  const previous=drafts.get(draftKey(activeJob));if(previous){previous.edited=true;previous.text=$('#resume-text').value;}
});
const dialog=$('#resume-dialog');
async function closeResume(){
  const version=requestVersion;
  if(letter.edited()&&!await confirmAction({
    title:'Fechar sem salvar?',
    message:'As edições da carta de apresentação serão descartadas.',
    action:'Descartar e fechar',
  }))return;
  if(version===requestVersion&&dialog.open)dialog.close();
}
$('#close-resume').addEventListener('click',closeResume);
dialog.addEventListener('cancel',event=>{event.preventDefault();closeResume();});
dismissOnBackdrop(dialog,closeResume);
dialog.addEventListener('close',()=>{++requestVersion;controller?.abort();remember();activeJob=null;letter.reset();});
