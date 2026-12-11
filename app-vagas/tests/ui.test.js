import assert from 'node:assert/strict';
import test from 'node:test';

globalThis.document={createElement:()=>({setAttribute(){}}),body:{append(){}}};
const {bindJobSearch,dismissOnBackdrop}=await import('../public/ui.js');
delete globalThis.document;

test('job search only applies on submission or an explicit field reset',()=>{
  const input=new EventTarget(),form=new EventTarget(),calls=[];
  form.querySelector=()=>input;
  bindJobSearch(form,(query,feedback)=>calls.push([query,feedback.searchSubmitted]));
  input.value='engenharia';
  input.dispatchEvent(new Event('input'));
  assert.deepEqual(calls,[]);
  input.value='dados';
  const submit=new Event('submit',{cancelable:true});
  form.dispatchEvent(submit);
  assert.equal(submit.defaultPrevented,true);
  assert.deepEqual(calls,[['dados',true]]);
  input.value='';
  input.dispatchEvent(new Event('input'));
  assert.deepEqual(calls,[['dados',true]]);
  input.value='rascunho';
  const reset=new Event('reset',{cancelable:true});
  form.dispatchEvent(reset);
  assert.equal(reset.defaultPrevented,true);
  assert.equal(input.value,'');
  assert.deepEqual(calls,[['dados',true],['',false]]);
});

test('job search sends draft edits to shortcuts without applying the list filter',()=>{
  const input=new EventTarget(),form=new EventTarget(),drafts=[],applied=[];
  form.querySelector=()=>input;
  bindJobSearch(form,query=>applied.push(query),query=>drafts.push(query));
  input.value='engenharia';
  form.dispatchEvent(new Event('submit',{cancelable:true}));
  input.value='estoque';
  input.dispatchEvent(new Event('input'));
  assert.deepEqual(drafts,['estoque']);
  assert.deepEqual(applied,['engenharia']);
});

test('backdrop clicks use the supplied dismissal policy rather than closing directly',()=>{
  let click, requested=0, closed=0;
  const dialog={
    addEventListener(_type, listener){click=listener;},
    getBoundingClientRect:()=>({left:20,right:80,top:20,bottom:80}),
    close(){closed++;},
  };
  dismissOnBackdrop(dialog,()=>requested++);
  click({target:{},clientX:5,clientY:5});
  click({target:dialog,clientX:50,clientY:50});
  assert.deepEqual([requested,closed],[0,0]);
  click({target:dialog,clientX:5,clientY:50});
  assert.deepEqual([requested,closed],[1,0]);
  dismissOnBackdrop(dialog);
  click({target:dialog,clientX:5,clientY:50});
  assert.equal(closed,1);
});
