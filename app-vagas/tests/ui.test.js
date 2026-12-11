import assert from 'node:assert/strict';
import test from 'node:test';

globalThis.document={createElement:()=>({setAttribute(){}}),body:{append(){}}};
const {bindJobSearch,dismissOnBackdrop}=await import('../public/ui.js');
delete globalThis.document;

test('job search filters on input and applies the current value on form submission without navigating',()=>{
  const input=new EventTarget(),form=new EventTarget(),calls=[];
  form.querySelector=()=>input;
  bindJobSearch(form,(query,feedback)=>calls.push([query,feedback.searchSubmitted]));
  input.value='engenharia';
  input.dispatchEvent(new Event('input'));
  input.value='dados';
  const submit=new Event('submit',{cancelable:true});
  form.dispatchEvent(submit);
  assert.equal(submit.defaultPrevented,true);
  assert.deepEqual(calls,[['engenharia',false],['dados',true]]);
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
