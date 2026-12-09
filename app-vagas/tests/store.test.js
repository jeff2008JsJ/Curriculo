import test from 'node:test';
import assert from 'node:assert/strict';
import {SEED_JOBS} from '../public/seed.js';
import {STORAGE_KEY, AREAS, loadJobs, saveJobs, parseBackup, serializeJobs, validateJobs, filterJobs, safeUrl, localDateFromTimestamp} from '../public/store.js';

function storage() {
  const values = new Map();
  return {getItem:key=>values.get(key)??null,setItem:(key,value)=>values.set(key,value)};
}

test('a seleção contém nove vagas completas e classificadas, sem candidatura automática',()=>{
  const jobs = validateJobs(SEED_JOBS);
  assert.equal(jobs.length,9);
  assert.equal(new Set(jobs.map(j=>j.company)).size,9);
  for(const job of jobs){assert.equal(job.status,'Nova');assert.ok(job.message.length>200);assert.ok(AREAS.includes(job.area));assert.ok(job.url.startsWith('https://'));}
  assert.deepEqual(jobs.find(j=>j.company==='HR Path').modalities,['Remoto','Híbrido']);
});

test('status, notas, novas vagas e edições sobrevivem ao recarregamento sem duplicar a seleção',()=>{
  const disk=storage(); const jobs=loadJobs(disk,SEED_JOBS);
  jobs[0].status='Entrevista';jobs[0].notes='Conversar na segunda';jobs[0].title='Cargo editado';
  jobs.push({...jobs[0],id:'nova',company:'Nova empresa',area:'Desenvolvimento'});
  saveJobs(disk,jobs);
  const reloaded=loadJobs(disk,SEED_JOBS);
  assert.equal(reloaded.length,10);assert.equal(reloaded[0].status,'Entrevista');assert.equal(reloaded[0].title,'Cargo editado');assert.equal(reloaded[0].notes,'Conversar na segunda');assert.equal(reloaded[9].area,'Desenvolvimento');
  assert.deepEqual(parseBackup(serializeJobs(reloaded)),reloaded);
});

test('uma lista vazia importada não é substituída pelas vagas iniciais',()=>{
  const disk=storage();saveJobs(disk,[]);assert.deepEqual(loadJobs(disk,SEED_JOBS),[]);
});

test('dados corrompidos e versões desconhecidas não são sobrescritos',()=>{
  const disk=storage();disk.setItem(STORAGE_KEY,'{quebrado');
  assert.throws(()=>loadJobs(disk,SEED_JOBS));assert.equal(disk.getItem(STORAGE_KEY),'{quebrado');
  assert.throws(()=>parseBackup('{"version":999,"jobs":[]}'));
});

test('falha de armazenamento é sinalizada, sem simular sucesso',()=>{
  assert.throws(()=>saveJobs({setItem:()=>{throw new Error('QuotaExceededError');}},SEED_JOBS));
});

test('backup com data de candidatura inválida é rejeitado antes de substituir os dados',()=>{
  const disk=storage();saveJobs(disk,SEED_JOBS);const original=disk.getItem(STORAGE_KEY);
  for(const appliedAt of ['nao-e-data','2026-99-99T00:00:00Z','2026-12-09Tinválido']) {
    assert.throws(()=>saveJobs(disk,[{...SEED_JOBS[0],appliedAt}]));
    assert.equal(disk.getItem(STORAGE_KEY),original);
  }
});

test('busca ignora acentos, combina filtros e inclui vaga com modalidades múltiplas',()=>{
  assert.equal(filterJobs(SEED_JOBS,{query:'automacao',modality:'Remoto',area:'Automação e Processos'})[0].company,'Caju');
  assert.equal(filterJobs(SEED_JOBS,{modality:'Remoto'}).length,3);
  assert.equal(filterJobs(SEED_JOBS,{modality:'Híbrido'}).length,5);
  assert.equal(filterJobs(SEED_JOBS,{modality:'Presencial'}).length,2);
  assert.equal(filterJobs(SEED_JOBS,{area:'Desenvolvimento'}).length,0);
  assert.equal(filterJobs(SEED_JOBS,{area:'Logística/Operações'})[0].company,'Nitro');
  assert.equal(filterJobs(SEED_JOBS,{view:'applications'}).length,0);
  assert.equal(filterJobs(SEED_JOBS,{query:'B3',status:'Nova'}).length,1);
});

test('backup rejeita URLs ativas, dados incompletos e IDs repetidos',()=>{
  assert.equal(safeUrl('javascript:alert(1)'),'');assert.equal(safeUrl('data:text/html,x'),'');
  assert.equal(safeUrl('https://user:password@example.com'),'');
  assert.throws(()=>validateJobs([{...SEED_JOBS[0],url:'javascript:alert(1)'}]));
  assert.throws(()=>validateJobs([{...SEED_JOBS[0],modalities:[]}]));
  assert.throws(()=>validateJobs([SEED_JOBS[0],SEED_JOBS[0]]));
});

test('habilidades acima dos limites são rejeitadas sem descartar conteúdo silenciosamente',()=>{
  assert.throws(()=>validateJobs([{...SEED_JOBS[0],skills:Array(13).fill('SQL')}]));
  assert.throws(()=>validateJobs([{...SEED_JOBS[0],skills:['x'.repeat(51)]}]));
  const skills=Array(12).fill('x'.repeat(50));
  assert.deepEqual(validateJobs([{...SEED_JOBS[0],skills}])[0].skills,skills);
});

test('data de candidatura usa o dia de São Paulo, inclusive depois das 21h',()=>{
  const oldTZ=process.env.TZ;
  try {
    process.env.TZ='America/Sao_Paulo';
    assert.equal(localDateFromTimestamp('2026-12-10T00:30:00.000Z'),'2026-12-09');
    assert.equal(localDateFromTimestamp('2026-12-10T03:30:00.000Z'),'2026-12-10');
  } finally {if(oldTZ===undefined)delete process.env.TZ;else process.env.TZ=oldTZ;}
});
