import {DAILY_JOBS, SEED_JOBS} from './seed.js';
import {openResume} from './resume-ui.js';
import {STORAGE_KEY, loadState, saveJobs} from './store.js';
import {startWorkspace} from './workspace.js';
import {accountRequest} from './account-form.js';
import {ACCOUNT_EVENT, signalAccountChange} from './account-session.js';

document.querySelectorAll('a[href="/curriculo.pdf"]').forEach(link=>link.download='Curriculo_Jerfferson_de_Carvalho_Santos.pdf');
const logout=document.querySelector('#owner-logout');
if(logout){
  logout.addEventListener('click',async()=>{
    logout.disabled=true;
    try{
      await accountRequest('/api/account/logout',{});
      signalAccountChange();
      location.replace('/');
    }catch(error){
      const toast=document.querySelector('#toast');
      toast.textContent=error.message;toast.hidden=false;
      logout.disabled=false;
    }
  });
  window.addEventListener('storage',event=>{if(event.key===ACCOUNT_EVENT)location.reload();});
  window.addEventListener('pageshow',event=>{if(event.persisted)location.reload();});
}
startWorkspace({
  seed:SEED_JOBS,
  read:()=>loadState(localStorage,SEED_JOBS),
  write:state=>saveJobs(localStorage,state.jobs,state),
  storageKey:STORAGE_KEY,
  openResume,
  dailyJobs:DAILY_JOBS,
});
