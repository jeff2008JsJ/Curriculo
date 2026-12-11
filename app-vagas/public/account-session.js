import {memberKey} from './catalog-state.js';

export const ACCOUNT_EVENT='proximo-passo.account.changed';
export const accountKey=account=>account?.key??account?.username;
const themeKey=key=>`${memberKey(key)}.theme`;

export function setMemberTheme(account){
  const key=accountKey(account);
  window.dispatchEvent(new CustomEvent('proximo-passo:theme-scope',{detail:key?themeKey(key):null}));
}

export function clearMemberCache(key){
  for(const storageKey of [memberKey(key),themeKey(key)]){
    try{localStorage.removeItem(storageKey);}catch{}
  }
}

export function signalAccountChange(deletedKey){
  try{localStorage.setItem(ACCOUNT_EVENT,JSON.stringify({deletedKey,at:Date.now()}));}catch{}
}
