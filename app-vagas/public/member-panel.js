import {accountRequest} from './account-form.js';
import {ACCOUNT_EVENT, accountKey, clearMemberCache, setMemberTheme, signalAccountChange} from './account-session.js';
import {memberKey, loadVisitorState, saveVisitorJobs} from './catalog-state.js';
import {createMemberResume} from './member-resume.js';
import {startWorkspace} from './workspace.js';

const $=selector=>document.querySelector(selector);
const loading=$('#member-loading');

async function initialize(){
  let account;
  try{
    ({account}=await accountRequest('/api/account'));
  }catch(error){
    loading.textContent=error.message;
    return;
  }
  if(!account){location.replace('/?entrar=1');return;}
  const owner=accountKey(account), storageKey=memberKey(owner);
  const resume=createMemberResume($('#member-resume-dialog'));
  let active=true, cloud, checking;
  function leave(destination){
    if(!active)return;
    active=false;
    cloud?.stop();
    resume.setAccount(null);
    document.body.hidden=true;
    if(destination)location.replace(destination);else location.reload();
  }
  function sessionCheck(){
    if(!active)return false;
    checking??=accountRequest('/api/account')
      .then(({account:current})=>{
        if(accountKey(current)!==owner)leave(current?null:'/?entrar=1');
        return active;
      })
      .catch(()=>false)
      .finally(()=>{checking=null;});
    return checking;
  }
  function guard(){
    if(!active)throw new Error('A sessão mudou.');
  }
  window.addEventListener('storage',event=>{if(event.key===ACCOUNT_EVENT)leave();});
  window.addEventListener('pageshow',event=>{if(event.persisted)leave();});

  setMemberTheme(account);
  resume.setAccount(account);
  $('#member-name').textContent=account.name;
  $('#member-username').textContent='@'+account.username;
  $('#member-avatar').textContent=account.name.split(/\s+/u).slice(0,2).map(word=>[...word][0]).join('').toLocaleUpperCase('pt-BR');
  $('#member-greeting').textContent=`Olá, ${account.name}. Organize suas oportunidades e acompanhe cada conquista.`;
  $('#open-member-resume').addEventListener('click',()=>resume.open());

  cloud=startWorkspace({
    seed:[],storageKey,sessionCheck,allowEmptyBackup:true,
    read:()=>{guard();return loadVisitorState(localStorage,storageKey);},
    write:state=>{guard();return saveVisitorJobs(localStorage,state.jobs,state,storageKey);},
    openResume:job=>resume.open(job),
    syncOptions:{endpoint:'/api/member/sync',account:owner,onSessionRejected:()=>leave()},
  });
  loading.hidden=true;
  document.documentElement.dataset.memberReady='true';

  const dialog=$('#delete-account-dialog'), form=$('#delete-account-form');
  const error=$('#delete-account-error'), confirm=$('#submit-delete-account'), cancel=$('#cancel-delete-account');
  $('#open-delete-account').addEventListener('click',()=>{form.reset();error.hidden=true;dialog.showModal();});
  cancel.addEventListener('click',()=>dialog.close());
  dialog.addEventListener('cancel',event=>{if(confirm.disabled)event.preventDefault();});
  dialog.addEventListener('close',()=>form.reset());
  form.addEventListener('submit',async event=>{
    event.preventDefault();
    if(!active||confirm.disabled)return;
    const password=new FormData(form).get('password');
    confirm.disabled=cancel.disabled=true;
    error.hidden=true;
    try{
      await accountRequest('/api/account/delete',{password},{account:owner,timeout:65000});
      cloud.stop();
      clearMemberCache(owner);
      signalAccountChange(storageKey);
      leave('/');
    }catch(failure){
      error.textContent=failure.message;
      error.hidden=false;
    }finally{
      confirm.disabled=cancel.disabled=false;
    }
  });
}

initialize();
