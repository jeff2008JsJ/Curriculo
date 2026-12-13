import {accountRequest} from './account-form.js';
import {confirmAction, dismissOnBackdrop} from './ui.js';
import {coverLetterJob, createCoverLetter} from './cover-letter.js';

const endpoint='/api/member/resume';
const maxPdf=2*1024*1024;

function encodePdf(file) {
  if(file.size>maxPdf)throw new Error('Selecione um PDF de até 2 MB.');
  return new Promise((resolve,reject)=>{
    const reader=new FileReader();
    reader.onload=()=>resolve(reader.result.split(',')[1]);
    reader.onerror=()=>reject(new Error('Não foi possível ler o arquivo selecionado.'));
    reader.readAsDataURL(file);
  });
}

export function createMemberResume(root) {
  const find=selector=>root.querySelector(selector);
  const form=find('#member-resume-form'), fields=form.elements, save=form.querySelector('[type=submit]');
  const profile=find('#member-profile-form'), profileFields=find('#member-profile-fields');
  const builder=find('#member-resume-builder'), draft=find('#draft-member-resume');
  const download=find('#download-member-resume');
  const close=find('#close-member-resume'), adapt=find('#adapt-member-resume');
  const quota=find('#member-resume-quota'), status=find('#member-resume-status');
  const description=find('#member-resume-description'), result=find('#member-resume-result');
  const output=result.querySelector('textarea');
  let username=null, job=null, saved=null, remaining=null, credits=0, limit=null, busy=false, version=0;
  const request=(path,body,owner)=>accountRequest(path,body,{account:owner,timeout:65000});
  const dirty=()=>Boolean(fields.pdf.files.length)||fields.text.value.trim()!==(saved?.text??'');
  const exhausted=()=>remaining===0&&credits===0;
  const letter=createCoverLetter(find('.cover-letter'),{
    generate(){
      if(busy||!saved?.text||dirty()||exhausted()||!job)return;
      const body=coverLetterJob(job,description.value);
      run('Gerando carta de apresentação…',owner=>request(endpoint+'/letter',body,owner),response=>{
        remaining=response.remaining;letter.show(response.text);status.textContent='';
      },message=>{status.textContent='';letter.message(message);});
      letter.message('Gerando carta de apresentação…');
    },
    download:text=>accountRequest(endpoint+'/letter/pdf',{text},{account:username,pdf:true}),
  });
  function render(){
    const locked=busy||!saved;
    close.disabled=busy;fields.text.disabled=locked;fields.pdf.disabled=locked;
    save.disabled=locked||!dirty();
    download.disabled=locked||!saved.text||dirty();
    profileFields.disabled=locked;
    draft.disabled=exhausted();
    description.disabled=busy;
    adapt.disabled=locked||!saved.text||dirty()||exhausted();
    letter.setDisabled(adapt.disabled,locked);
    quota.textContent=remaining===null?'':`${remaining} de ${limit} tentativas grátis de IA restantes hoje (horário de Brasília), compartilhadas entre montar, adaptar e gerar cartas. Créditos extras: ${credits}.`;
  }
  function reset(){
    version++;busy=false;saved=null;remaining=null;credits=0;limit=null;job=null;
    form.reset();profile.reset();builder.open=false;description.value='';output.value='';result.hidden=true;status.textContent='';
    letter.reset();
    render();
  }
  async function run(message,action,onSuccess,onError=message=>{status.textContent=message;}){
    const current=version, owner=username;
    busy=true;status.textContent=message;render();
    try{
      const response=await action(owner,()=>current===version);
      if(current===version){
        if(Number.isInteger(response?.credits))credits=response.credits;
        onSuccess(response);
      }
    }catch(error){
      if(current!==version)return;
      if(error.status===429){remaining=0;credits=0;}
      else if(Number.isInteger(error.remaining))remaining=error.remaining;
      if(Number.isInteger(error.credits))credits=error.credits;
      onError(error.message);
    }finally{
      if(current===version){busy=false;render();}
    }
  }
  async function closeResume(){
    if(busy)return;
    const current=version;
    const filledProfile=[...new FormData(profile).values()].some(value=>value.trim());
    if((dirty()||filledProfile||letter.hasText()||letter.edited())&&!await confirmAction({
      title:'Fechar sem salvar?',
      message:'O conteúdo não salvo (incluindo a carta) será descartado. Uma tentativa de IA já usada não será devolvida.',
      action:'Descartar e fechar',
    }))return;
    if(current===version&&root.open)root.close();
  }
  close.addEventListener('click',closeResume);
  root.addEventListener('cancel',event=>{event.preventDefault();closeResume();});
  dismissOnBackdrop(root,closeResume);
  form.addEventListener('input',render);
  profile.addEventListener('submit',async event=>{
    event.preventDefault();
    if(busy||!saved||draft.disabled)return;
    const data=Object.fromEntries(new FormData(profile));
    const current=version;
    if(dirty()&&!await confirmAction({title:'Substituir edição não salva?',message:'O rascunho vai substituir a edição no campo de revisão, sem alterar o currículo já salvo.',action:'Gerar rascunho'}))return;
    if(current!==version||busy)return;
    let ready=false;
    await run('Montando seu currículo com IA…',owner=>request(endpoint+'/draft',data,owner),response=>{
      remaining=response.remaining;fields.pdf.value='';fields.text.value=response.text;
      output.value='';result.hidden=true;builder.open=false;
      status.textContent='Rascunho pronto. Revise o texto abaixo e salve para baixar o PDF.';
      ready=true;
    });
    if(ready&&current===version)fields.text.focus();
  });
  download.addEventListener('click',()=>{
    if(download.disabled)return;
    run('Preparando o PDF…',owner=>accountRequest(endpoint+'/pdf',undefined,{account:owner,pdf:true}),blob=>{
      const url=URL.createObjectURL(blob), link=document.createElement('a');
      link.href=url;link.download='Meu_curriculo.pdf';link.click();
      setTimeout(()=>URL.revokeObjectURL(url),10000);
      status.textContent='PDF pronto para baixar.';
    });
  });
  form.addEventListener('submit',event=>{
    event.preventDefault();
    if(save.disabled)return;
    const file=fields.pdf.files[0], text=fields.text.value, {revision}=saved;
    run('Salvando seu currículo…',async(owner,current)=>{
      const data=file?{pdf:await encodePdf(file)}:{text};
      if(current())return request(endpoint,{...data,revision},owner);
    },response=>{
      saved=response;fields.pdf.value='';fields.text.value=saved.text;output.value='';result.hidden=true;
      status.textContent=saved.source==='pdf'?'PDF salvo na sua conta.':'Texto salvo na sua conta.';
    });
  });
  adapt.addEventListener('click',()=>{
    if(adapt.disabled||!job)return;
    const {title,company,area}=job;
    const details=description.value;
    output.value='';result.hidden=true;
    run('Adaptando seu currículo com IA…',owner=>request(endpoint+'/adapt',{job:{title,company,area,description:details}},owner),response=>{
      remaining=response.remaining;output.value=response.text;result.hidden=false;
      status.textContent='Adaptação pronta. Seu currículo original não foi alterado.';
    });
  });
  return {
    setAccount(account){
      if(root.open)root.close();
      username=account?.key??account?.username??null;
      reset();
    },
    open(target=null){
      if(!username||root.open)return;
      reset();job=target;
      find('#member-resume-job').hidden=!job;
      find('#member-resume-target').textContent=job?`Preparar candidatura: ${job.title} · ${job.company}`:'';
      root.showModal();
      run('Carregando seu currículo…',owner=>request(endpoint,undefined,owner),response=>{
        saved=response;remaining=response.remaining;limit=response.limit;fields.text.value=saved.text;
        status.textContent=saved.source===null?'Salve seu currículo para começar.':saved.source==='pdf'?'Seu PDF está salvo.':'Seu texto está salvo.';
      });
    },
  };
}
