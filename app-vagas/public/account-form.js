const RESERVED = new Set(['jefferson', 'admin', 'administrator', 'root', 'suporte']);

export function suggestUsername(name) {
  if (!name.trim()) return '';
  let value = name.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9_-]+/g, '_').replace(/^[_-]+|[_-]+$/g, '');
  if (!/^[a-z]/.test(value)) value = 'usuario_' + value;
  value = value.slice(0, 30);
  if (value.length < 3 || RESERVED.has(value)) value += '_1';
  return value;
}

export function validateAccountFields(values, mode) {
  const errors = {};
  const username = typeof values.username === 'string' ? values.username.trim().toLowerCase() : '';
  const password = typeof values.password === 'string' ? values.password : '';
  if (mode === 'register' && (typeof values.name !== 'string' || !values.name.trim() || [...values.name.trim()].length > 80 || /[\x00-\x1f]/.test(values.name))) {
    errors.name = 'Informe seu nome, com até 80 caracteres. Pode usar espaços e acentos.';
  }
  if (!username) {
    errors.username = 'Escolha um nome de usuário para entrar na conta, como ana_silva.';
  } else if (!/^[a-z][a-z0-9_-]{2,29}$/.test(username)) {
    errors.username = 'Use de 3 a 30 letras sem acento, números, _ ou -. Comece por uma letra e não use espaços.';
  } else if (RESERVED.has(username)) {
    errors.username = username === 'jefferson' ? 'O usuário jefferson é do painel privado. Use o link do painel ou escolha outro usuário.' : 'Este nome de usuário é reservado. Escolha outro.';
  }
  const length = [...password].length;
  if (mode === 'register' && (length < 6 || length > 128)) {
    errors.password = 'Use uma senha de 6 a 128 caracteres. Uma frase com espaços também vale.';
  } else if (mode !== 'register' && (!length || length > 128)) {
    errors.password = !length ? 'Informe sua senha.' : 'A senha deve ter até 128 caracteres.';
  }
  return errors;
}

export async function accountRequest(path, body, {fetcher = fetch, timeout = 25000, account, pdf = false} = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  try {
    const response = await fetcher(path, {method:body ? 'POST' : 'GET', headers:{'X-Requested-With':'ProximoPasso', ...(body ? {'Content-Type':'application/json'} : {}), ...(account ? {'X-Account':account} : {})}, cache:'no-store', signal:controller.signal, ...(body ? {body:JSON.stringify(body)} : {})});
    if (pdf && response.ok) {
      if (response.headers.get('Content-Type') !== 'application/pdf') throw new Error('O servidor não retornou um PDF.');
      return await response.blob();
    }
    let data;
    try { data = await response.json(); }
    catch { throw new Error('O serviço de contas não respondeu como esperado. Tente novamente em instantes.'); }
    if (!response.ok) {
      const error = new Error(typeof data?.error === 'string' ? data.error : 'Não foi possível acessar a conta. Tente novamente em instantes.');
      error.status = response.status;
      if (Number.isInteger(data?.remaining)) error.remaining = data.remaining;
      if (Number.isInteger(data?.credits)) error.credits = data.credits;
      throw error;
    }
    return data;
  } catch (error) {
    if (controller.signal.aborted) throw new Error('A conexão demorou demais. Tente novamente; os campos foram mantidos.');
    if (error instanceof TypeError) throw new Error('Não foi possível conectar ao serviço de contas. Confira sua conexão e tente novamente.');
    throw error;
  } finally { clearTimeout(timer); }
}
