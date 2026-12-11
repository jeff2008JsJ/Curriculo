import {DAILY_JOBS, SEED_JOBS} from './seed.js';
import {openResume} from './resume-ui.js';
import {STORAGE_KEY, loadState, saveJobs} from './store.js';
import {startWorkspace} from './workspace.js';

document.querySelectorAll('a[href="/curriculo.pdf"]').forEach(link=>link.download='Curriculo_Jerfferson_de_Carvalho_Santos.pdf');
startWorkspace({
  seed:SEED_JOBS,
  read:()=>loadState(localStorage,SEED_JOBS),
  write:state=>saveJobs(localStorage,state.jobs,state),
  storageKey:STORAGE_KEY,
  openResume,
  dailyJobs:DAILY_JOBS,
});
