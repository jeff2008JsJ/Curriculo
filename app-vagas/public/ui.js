// One in-app Portuguese confirmation, shared by destructive and replacement actions.
const confirmation=document.createElement('dialog');
confirmation.id='confirm-dialog';confirmation.className='modal confirm-modal';
confirmation.setAttribute('aria-labelledby','confirm-title');
confirmation.innerHTML='<form method="dialog"><h2 id="confirm-title"></h2><p id="confirm-message" class="modal-intro"></p><div class="modal-actions"><button class="button secondary" value="cancel" autofocus>Cancelar</button><button id="confirm-accept" class="button primary" value="confirm">Confirmar</button></div></form>';
document.body.append(confirmation);
export function confirmAction({title, message, action='Confirmar'}) {
  const dialog=document.querySelector('#confirm-dialog');
  if(dialog.open)return Promise.resolve(false);
  document.querySelector('#confirm-title').textContent=title;
  document.querySelector('#confirm-message').textContent=message;
  document.querySelector('#confirm-accept').textContent=action;
  dialog.returnValue='cancel';
  return new Promise(resolve=>{
    dialog.addEventListener('close',()=>resolve(dialog.returnValue==='confirm'),{once:true});
    dialog.showModal();
  });
}

export function dismissOnBackdrop(dialog, dismiss=()=>dialog.close()) {
  dialog.addEventListener('click',event=>{
    if(event.target!==dialog)return;
    const {left,right,top,bottom}=dialog.getBoundingClientRect();
    if(event.clientX<left||event.clientX>right||event.clientY<top||event.clientY>bottom)dismiss();
  });
}

export function bindJobSearch(form, apply, onDraft) {
  const input=form.querySelector('input[type="search"]');
  if(onDraft)input.addEventListener('input',()=>onDraft(input.value));
  form.addEventListener('submit',event=>{
    event.preventDefault();
    apply(input.value,{searchSubmitted:true});
  });
  form.addEventListener('reset',event=>{
    event.preventDefault();
    input.value='';
    apply('',{searchSubmitted:false});
  });
}
