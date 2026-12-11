import test from 'node:test';
import assert from 'node:assert/strict';
import {coverLetterJob} from '../public/cover-letter.js';

test('cover letter payload carries only job details, not workspace notes or applicant data',()=>{
  const job={title:'Analista',company:'Empresa',area:'Dados',fit:'SQL',notes:'Anotações pessoais',
    id:'posting-1',message:'Mensagem pessoal',text:'Currículo colado',description:'Anúncio anterior'};
  assert.deepEqual(coverLetterJob(job,'Criar relatórios'),{job:{
    title:'Analista',company:'Empresa',area:'Dados',fit:'SQL',description:'Criar relatórios',
  }});
});
