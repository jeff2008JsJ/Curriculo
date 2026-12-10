import test from 'node:test';
import assert from 'node:assert/strict';
import {DAILY_JOBS, SEED_JOBS} from '../public/seed.js';
import {STORAGE_KEY, AREAS, loadJobs, saveJobs, parseBackup, serializeJobs, validateJobs, filterJobs, safeUrl, localDateFromTimestamp, applicationDateForStatus, updateJobStatus, deadlineDays, canApplyToJob} from '../public/store.js';

function storage() {
  const values = new Map();
  return {getItem:key=>values.get(key)??null,setItem:(key,value)=>values.set(key,value)};
}

test('a seleção contém vagas completas e classificadas, sem candidatura automática',()=>{
  const jobs = validateJobs(SEED_JOBS);
  assert.equal(jobs.length,9+DAILY_JOBS.length);
  assert.equal(new Set(jobs.map(j=>j.company)).size,jobs.length);
  assert.deepEqual([...new Set(DAILY_JOBS.map(j=>j.area))].sort(),[...AREAS].sort());
  for(const job of jobs){assert.equal(job.status,'Nova');assert.ok(job.message.length>200);assert.ok(AREAS.includes(job.area));assert.ok(job.url.startsWith('https://'));}
  assert.deepEqual(jobs.find(j=>j.company==='HR Path').modalities,['Remoto','Híbrido']);
});

test('status, notas, novas vagas e edições sobrevivem ao recarregamento sem duplicar a seleção',()=>{
  const disk=storage(); const jobs=loadJobs(disk,SEED_JOBS);
  jobs[0].status='Entrevista';jobs[0].notes='Conversar na segunda';jobs[0].title='Cargo editado';
  jobs.push({...jobs[0],id:'nova',company:'Nova empresa',area:'Desenvolvimento'});
  saveJobs(disk,jobs);
  const reloaded=loadJobs(disk,SEED_JOBS);
  assert.equal(reloaded.length,SEED_JOBS.length+1);assert.equal(reloaded[0].status,'Entrevista');assert.equal(reloaded[0].title,'Cargo editado');assert.equal(reloaded[0].notes,'Conversar na segunda');assert.equal(reloaded.at(-1).area,'Desenvolvimento');
  assert.deepEqual(parseBackup(serializeJobs(reloaded)),reloaded);
});

test('uma lista vazia importada não é substituída pelas vagas iniciais',()=>{
  const disk=storage();saveJobs(disk,[]);assert.deepEqual(loadJobs(disk,SEED_JOBS),[]);
  assert.throws(()=>parseBackup(serializeJobs([])),/backup está vazio/);
});

test('recusa ou entrevista direta não inventa data de candidatura e preserva histórico real',()=>{
  const now='2026-12-09T12:00:00.000Z';
  assert.equal(applicationDateForStatus('Recusada','',now),'');
  assert.equal(applicationDateForStatus('Entrevista','',now),'');
  assert.equal(applicationDateForStatus('Aplicada','',now),now);
  assert.equal(applicationDateForStatus('Recusada',now),now);
  assert.equal(applicationDateForStatus('Nova',now),'');
});

test('registrar Aplicada move de Novas vagas para Candidaturas e preserva tudo após recarregar',()=>{
  const disk=storage(),now='2026-12-09T17:50:00.000Z';
  const jobs=loadJobs(disk,SEED_JOBS);
  jobs[0].notes='Contato combinado';jobs[0].message='Minha apresentação';
  const original=structuredClone(jobs[0]);
  jobs[0]=updateJobStatus(jobs[0],'Aplicada',now);
  saveJobs(disk,jobs);
  const restored=loadJobs(disk,SEED_JOBS);
  assert.equal(restored.length,jobs.length);
  assert.equal(filterJobs(restored,{view:'new'}).length,SEED_JOBS.length-1);
  assert.equal(filterJobs(restored,{view:'applications'})[0].id,original.id);
  assert.deepEqual(restored[0],{...original,status:'Aplicada',appliedAt:now,updatedAt:now});
  assert.equal(updateJobStatus(restored[0],'Aplicada'),restored[0]);
  restored[0]=updateJobStatus(restored[0],'Nova','2026-12-09T17:51:00.000Z');
  saveJobs(disk,restored);
  assert.equal(filterJobs(loadJobs(disk,SEED_JOBS),{view:'new'}).length,SEED_JOBS.length);
  assert.equal(loadJobs(disk,SEED_JOBS)[0].appliedAt,'');
  assert.equal(loadJobs(disk,SEED_JOBS)[0].notes,original.notes);
});

test('abas separam vagas novas, candidaturas e entrevistas sem esconder o histórico da visão completa',()=>{
  const jobs=loadJobs(storage(),SEED_JOBS).slice(0,4).map((job,i)=>({...job,status:['Nova','Aplicada','Entrevista','Recusada'][i]}));
  assert.deepEqual(filterJobs(jobs,{view:'new'}).map(j=>j.status),['Nova']);
  assert.deepEqual(filterJobs(jobs,{view:'applications'}).map(j=>j.status),['Aplicada','Entrevista','Recusada']);
  assert.deepEqual(filterJobs(jobs,{view:'interviews'}).map(j=>j.status),['Entrevista']);
  assert.equal(filterJobs(jobs,{view:'all'}).length,4);
  assert.equal(filterJobs(jobs,{view:'new',status:'Aplicada'}).length,0);
  const now='2026-12-09T17:52:00.000Z',applied='2026-12-08T12:00:00.000Z';
  assert.equal(updateJobStatus({...jobs[1],appliedAt:applied},'Entrevista',now).appliedAt,applied);
});

test('prazos próximos incluem hoje e cinco dias, respeitando virada de ano',()=>{
  assert.equal(deadlineDays('2026-12-12','2026-12-09'),3);
  assert.equal(deadlineDays('2026-12-14','2026-12-09'),5);
  assert.equal(deadlineDays('2026-12-09','2026-12-09'),0);
  assert.equal(deadlineDays('2026-12-08','2026-12-09'),-1);
  assert.equal(deadlineDays('2027-01-02','2026-12-31'),2);
  assert.equal(deadlineDays('','2026-12-09'),null);
});

test('clique após a virada do dia revalida o prazo; anúncios salvos não alteram etapas existentes',()=>{
  const job={...SEED_JOBS[0],status:'Nova',deadline:'2026-12-09'};
  assert.equal(canApplyToJob(job,'2026-12-09'),true);
  assert.equal(canApplyToJob(job,'2026-12-10'),false);
  assert.equal(canApplyToJob({...job,deadline:''},'2026-12-10'),true);
  for(const status of ['Aplicada','Entrevista','Recusada'])assert.equal(canApplyToJob({...job,status},'2026-12-09'),false);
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
  assert.equal(filterJobs(SEED_JOBS,{modality:'Remoto'}).length,5);
  assert.equal(filterJobs(SEED_JOBS,{modality:'Híbrido'}).length,10);
  assert.equal(filterJobs(SEED_JOBS,{modality:'Presencial'}).length,2);
  assert.deepEqual(filterJobs(SEED_JOBS,{area:'Desenvolvimento'}).map(j=>j.company),['SoftExpert','BIP Brasil']);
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
