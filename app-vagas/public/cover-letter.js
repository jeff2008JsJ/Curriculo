import {confirmAction} from './ui.js';

export function coverLetterJob({title, company, area, fit}, description) {
  return {job:{title,company,area,fit,description}};
}

export function createCoverLetter(root, {generate, download}) {
  root.innerHTML=`
    <button class="button secondary" type="button" data-letter-generate disabled>Gerar carta de apresentação com IA</button>
    <p role="status" data-letter-status></p>
    <div data-letter-result hidden>
      <label>Carta de apresentação · revise antes de usar<textarea rows="9" maxlength="4000"></textarea></label>
      <div class="cover-letter-actions">
        <button class="button secondary" type="button" data-letter-copy>Copiar carta</button>
        <button class="button secondary" type="button" data-letter-download>Baixar carta em PDF</button>
      </div>
    </div>`;
  const button=selector=>root.querySelector(`[data-letter-${selector}]`);
  const generateButton=button('generate'), status=button('status'), result=button('result');
  const copy=button('copy'), pdf=button('download'), text=result.querySelector('textarea');
  let version=0, exporting=false, blocked=false, original='';
  const edited=()=>text.value!==original;
  function render(){
    const length=text.value.trim().length;
    copy.disabled=blocked||!length;
    pdf.disabled=blocked||exporting||length<30;
    text.readOnly=blocked;
  }
  text.addEventListener('input',render);
  generateButton.addEventListener('click',async()=>{
    const current=version;
    if(generateButton.disabled)return;
    if(edited()&&!await confirmAction({
      title:'Gerar outra carta?',
      message:'Uma nova carta substituirá suas edições. Se a IA falhar, seu texto será mantido.',
      action:'Gerar outra carta',
    }))return;
    if(current===version&&!generateButton.disabled)generate();
  });
  copy.addEventListener('click',async()=>{
    const current=version;
    try {
      await navigator.clipboard.writeText(text.value);
      if(current===version)status.textContent='Carta copiada.';
    }catch{
      if(current!==version)return;
      text.focus();text.select();status.textContent='Texto selecionado. Use Copiar no menu do navegador.';
    }
  });
  pdf.addEventListener('click',async()=>{
    const current=version;
    exporting=true;render();
    try {
      const blob=await download(text.value);
      if(current!==version)return;
      const url=URL.createObjectURL(blob), link=document.createElement('a');
      link.href=url;link.download='Carta_de_apresentacao.pdf';
      document.body.append(link);link.click();link.remove();
      setTimeout(()=>URL.revokeObjectURL(url),10000);
      status.textContent='PDF pronto para baixar.';
    }catch(error){
      if(current===version)status.textContent=error.message;
    }finally{
      if(current===version){exporting=false;render();}
    }
  });
  return {
    reset(){
      version++;exporting=false;result.hidden=true;original='';text.value='';status.textContent='';render();
    },
    setDisabled(disabled, locked){
      blocked=locked;generateButton.disabled=disabled;render();
    },
    hasText:()=>Boolean(text.value.trim()),
    edited,
    message:value=>{status.textContent=value;},
    show(value){
      text.value=value;original=text.value;result.hidden=false;
      status.textContent='Carta pronta. Revise, copie ou baixe o PDF.';
      render();
    },
  };
}
