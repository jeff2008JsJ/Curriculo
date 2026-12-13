import test from 'node:test';
import assert from 'node:assert/strict';
import {suggestUsername, validateAccountFields, accountRequest} from '../public/account-form.js';

test('name plus password provides a visible, editable valid login suggestion', () => {
  for (const name of ['João da Conceição', '1 Ana', 'Li', 'A', 'Jefferson', '管理员', 'x'.repeat(80)]) {
    const username = suggestUsername(name);
    assert.deepEqual(validateAccountFields({name, username, password:'abcdef'}, 'register'), {}, name);
  }
  assert.equal(suggestUsername('João da Conceição'), 'joao_da_conceicao');
  assert.equal(suggestUsername('Jefferson'), 'jefferson_1');
  assert.equal(suggestUsername(' '), '');
});

test('registration identifies the exact invalid fields in Portuguese', () => {
  const valid = {name:'João Luís', username:'joao_luis', password:'abcdef'};
  assert.deepEqual(validateAccountFields(valid, 'register'), {});
  assert.deepEqual(Object.keys(validateAccountFields({}, 'register')), ['name', 'username', 'password']);
  for (const name of ['', ' ', 'x'.repeat(81), 'João\nLuís']) {
    assert.deepEqual(Object.keys(validateAccountFields({...valid, name}, 'register')), ['name']);
  }
  for (const username of ['', 'álice', 'ana silva', '1ana', 'ab', 'x'.repeat(31), 'jefferson']) {
    assert.deepEqual(Object.keys(validateAccountFields({...valid, username}, 'register')), ['username']);
  }
  for (const password of ['', '12345', 'x'.repeat(129)]) {
    assert.match(validateAccountFields({...valid, password}, 'register').password, /6 a 128/);
  }
  assert.deepEqual(validateAccountFields({...valid, username:' ANA_SILVA ', password:'😀'.repeat(6)}, 'register'), {});
  assert.deepEqual(validateAccountFields({...valid, password:'x'.repeat(128)}, 'register'), {});
});

test('login does not apply registration name and minimum-length requirements', () => {
  assert.deepEqual(validateAccountFields({username:'ana_silva', password:'a'}, 'login'), {});
  assert.match(validateAccountFields({username:'ana_silva', password:''}, 'login').password, /Informe sua senha/);
});

test('the same form accepts the private username only for sign-in', () => {
  const values = {name:'Jefferson', username:' Jefferson ', password:'valid!'};
  assert.deepEqual(validateAccountFields(values, 'login'), {});
  assert.deepEqual(validateAccountFields({...values, password:'x'.repeat(129)}, 'login'), {});
  assert.match(validateAccountFields({...values, password:''}, 'login').password, /Informe sua senha/);
  assert.match(validateAccountFields(values, 'register').username, /reservado/);
  assert.match(validateAccountFields({...values, username:'admin'}, 'login').username, /reservado/);
});

test('account request preserves backend Portuguese errors and status for field feedback', async () => {
  const fetcher = async (_path, options) => {
    assert.equal(options.method, 'POST');
    assert.equal(options.headers['X-Requested-With'], 'ProximoPasso');
    assert.equal(JSON.parse(options.body).username, 'ana_silva');
    return {ok:false, status:409, json:async () => ({error:'Este usuário já existe. Escolha outro ou entre na conta.'})};
  };
  await assert.rejects(accountRequest('/api/account/register', {username:'ana_silva'}, {fetcher}), error => error.status === 409 && /usuário já existe/.test(error.message));
});

test('AI errors keep the charged credit balance available to the résumé dialog', async () => {
  const fetcher = async () => ({ok:false, status:502, json:async () => ({error:'IA indisponível.', remaining:0, credits:19})});
  await assert.rejects(accountRequest('/api/member/resume/adapt', {}, {fetcher}),
    error => error.status === 502 && error.remaining === 0 && error.credits === 19);
});

test('network errors, non-JSON responses, and timeout have Portuguese retry guidance', async () => {
  await assert.rejects(accountRequest('/api/account', undefined, {fetcher:async () => {throw new TypeError('Failed to fetch');}}), /Confira sua conexão/);
  await assert.rejects(accountRequest('/api/account', undefined, {fetcher:async () => ({ok:false, json:async () => {throw new SyntaxError('Unexpected token');}})}), /Tente novamente/);
  const fetcher = (_path, {signal}) => new Promise((_resolve, reject) => signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError'))));
  await assert.rejects(accountRequest('/api/account', undefined, {fetcher, timeout:5}), /campos foram mantidos/);
});

test('resume requests bind to the account and preserve a failed attempt’s remaining quota', async () => {
  const fetcher = async (path, options) => {
    assert.equal(path, '/api/member/resume/adapt');
    assert.equal(options.headers['X-Account'], 'ana_silva');
    assert.equal(options.cache, 'no-store');
    return {ok:false, status:502, json:async () => ({error:'Gemini indisponível', remaining:4})};
  };
  await assert.rejects(accountRequest('/api/member/resume/adapt', {job:{}}, {fetcher, account:'ana_silva'}),
    error => error.status === 502 && error.remaining === 4);
});

test('saved resume PDF requests return binary content and keep JSON error messages', async () => {
  const pdf = new Blob(['%PDF-test'], {type:'application/pdf'});
  const fetcher = async (path, options) => {
    assert.equal(path, '/api/member/resume/pdf');
    assert.equal(options.method, 'GET');
    assert.equal(options.headers['X-Account'], 'ana_silva');
    return new Response(pdf);
  };
  assert.equal(await (await accountRequest('/api/member/resume/pdf', undefined, {fetcher, account:'ana_silva', pdf:true})).text(), '%PDF-test');
  await assert.rejects(accountRequest('/api/member/resume/pdf', undefined, {pdf:true,
    fetcher:async () => Response.json({error:'Salve seu currículo antes de continuar.'}, {status:422})}), /Salve seu currículo/);
});
