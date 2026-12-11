import test from 'node:test';
import assert from 'node:assert/strict';

const confirmation=new EventTarget();
confirmation.setAttribute=()=>{};
confirmation.showModal=()=>{confirmation.open=true;};
const labels={};
globalThis.document={createElement:()=>confirmation,body:{append(){}},querySelector:selector=>
  selector==='#confirm-dialog'?confirmation:(labels[selector]??={})};
const {coverLetterJob,createCoverLetter}=await import('../public/cover-letter.js');

test('cover letter payload carries only job details, not workspace notes or applicant data',()=>{
  const job={title:'Analista',company:'Empresa',area:'Dados',fit:'SQL',notes:'Anotações pessoais',
    id:'posting-1',message:'Mensagem pessoal',text:'Currículo colado',description:'Anúncio anterior'};
  assert.deepEqual(coverLetterJob(job,'Criar relatórios'),{job:{
    title:'Analista',company:'Empresa',area:'Dados',fit:'SQL',description:'Criar relatórios',
  }});
});

test('regeneration preserves manual edits unless replacement is confirmed',async()=>{
  const controls={};
  const field=Object.assign(new EventTarget(),{value:''});
  const root={querySelector:selector=>controls[selector]??=Object.assign(new EventTarget(),{querySelector:()=>field})};
  let generated=0;
  const letter=createCoverLetter(root,{generate:()=>generated++});
  const generate=controls['[data-letter-generate]'];
  letter.setDisabled(false,false);
  generate.dispatchEvent(new Event('click'));
  assert.equal(generated,1);
  letter.show('Carta original.');
  assert.equal(letter.edited(),false);
  field.value='';
  assert.equal(letter.edited(),true);
  generate.dispatchEvent(new Event('click'));
  assert.equal(confirmation.open,true);
  confirmation.open=false;
  confirmation.dispatchEvent(new Event('close'));
  await Promise.resolve();
  assert.equal(generated,1);
  assert.equal(field.value,'');
  generate.dispatchEvent(new Event('click'));
  confirmation.returnValue='confirm';
  confirmation.open=false;
  confirmation.dispatchEvent(new Event('close'));
  await Promise.resolve();
  assert.equal(generated,2);
  letter.reset();
  assert.equal(letter.edited(),false);
});
