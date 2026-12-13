import {accountRequest} from './account-form.js';

export function createPixCheckout(root, button, badge, onSignIn) {
  const find=selector=>root.querySelector(selector);
  const form=find('#pix-form'), submit=form.querySelector('[type=submit]');
  const payment=find('#pix-payment'), image=find('#pix-qr'), code=find('#pix-code');
  const balance=find('#pix-balance'), status=find('#pix-status');
  const refresh=find('#refresh-pix'), another=find('#another-pix');
  let account=null, version=0, timer, imageUrl, lastQr, busy=false;
  function message(text) {
    if(status.textContent!==text)status.textContent=text;
  }
  function clearQr() {
    if(imageUrl)URL.revokeObjectURL(imageUrl);
    imageUrl=lastQr=null;
    image.removeAttribute('src');
    code.value='';
  }
  function reset() {
    version++;clearTimeout(timer);clearQr();form.reset();busy=false;
    form.hidden=balance.hidden=payment.hidden=refresh.hidden=another.hidden=true;
    balance.textContent='';message('');
  }
  async function update(payload) {
    if(busy||!root.open)return;
    clearTimeout(timer);
    const opened=version, creating=Boolean(payload);
    busy=submit.disabled=refresh.disabled=true;
    if(creating)message('Gerando Pix no Mercado Pago…');
    try {
      const result=await accountRequest('/api/member/pix'+(creating?'':'/status'),payload??{},{account,timeout:65000});
      if(opened!==version||!root.open)return;
      balance.hidden=false;
      balance.textContent=`Créditos extras de IA: ${result.balance}`;
      const pending=result.status==='pending';
      payment.hidden=!pending||!result.qr;
      form.hidden=!['none','closed'].includes(result.status);
      refresh.hidden=!pending;
      another.hidden=result.status!=='approved';
      if(pending) {
        if(result.qr&&lastQr!==result.qr) {
          clearQr();
          const bytes=Uint8Array.from(atob(result.qr),character=>character.charCodeAt(0));
          imageUrl=URL.createObjectURL(new Blob([bytes],{type:'image/png'}));
          image.src=imageUrl;lastQr=result.qr;
        }
        code.value=result.code??'';
        form.reset();
        message(result.qr?'Aguardando a confirmação do Mercado Pago.':'Aguardando o código Pix do Mercado Pago.');
        const poll=()=>{
          if(opened!==version||!root.open)return;
          if(document.hidden)timer=setTimeout(poll,10000);
          else update();
        };
        timer=setTimeout(poll,10000);
      } else {
        clearQr();
        if(!form.hidden&&creating)form.reset();
        message({approved:'Pagamento confirmado. Os créditos já estão na sua conta.',
          closed:'Este Pix não está mais disponível. Você pode gerar outro.',
          unavailable:'A consulta do Pix está temporariamente indisponível.'}[result.status]??'');
      }
    } catch(error) {
      if(opened!==version||!root.open)return;
      if(!creating&&payment.hidden&&error.status!==401&&error.status!==403)form.hidden=false;
      refresh.hidden=false;
      message(error.message);
    } finally {
      if(opened===version)busy=submit.disabled=refresh.disabled=false;
    }
  }
  button.addEventListener('click',()=>{
    if(!account){onSignIn();return;}
    reset();root.showModal();message('Consultando seus créditos…');update();
  });
  find('#close-pix').addEventListener('click',()=>root.close());
  root.addEventListener('close',()=>{if(!root.open)reset();});
  form.addEventListener('submit',event=>{
    event.preventDefault();
    update(Object.fromEntries(new FormData(form)));
  });
  refresh.addEventListener('click',()=>update());
  another.addEventListener('click',()=>{
    another.hidden=true;form.hidden=false;form.elements.email.focus();message('');
  });
  find('#copy-pix').addEventListener('click',async()=>{
    const opened=version;
    try {
      await navigator.clipboard.writeText(code.value);
      if(opened===version&&root.open&&!payment.hidden)message('Código Pix copiado. Aguardando pagamento.');
    } catch {
      if(opened!==version||!root.open||payment.hidden)return;
      code.select();message('Selecione e copie o código Pix.');
    }
  });
  accountRequest('/api/pix').then(({available})=>{
    if(available===true) {
      button.disabled=false;button.textContent='Comprar com Pix';
      badge.textContent='Pix via Mercado Pago';
    }
  }).catch(()=>{});
  return {
    setAccount(next){
      if(next===account)return;
      if(root.open)root.close();
      reset();account=next;
    },
  };
}
