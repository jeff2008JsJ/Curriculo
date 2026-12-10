"""Member accounts in private Blob; salted scrypt, revocable opaque sessions and CAS.

Owner Basic Auth is deliberately separate. Client input never selects a Blob path.
"""
import hashlib
import hmac
from http.cookies import SimpleCookie, CookieError
import re
import secrets
import threading
import time

from cloudsync import Conflict, read_state, write_state

COOKIE = "pp_session"
SESSION_SECONDS = 7 * 24 * 60 * 60
SLOTS = threading.BoundedSemaphore(2)
USERNAME = re.compile(r"[a-z][a-z0-9_-]{2,29}")
RESERVED = {"jefferson", "admin", "administrator", "root", "suporte"}


class AccountError(Exception):
    def __init__(self, message, status=400):
        self.status = status
        super().__init__(message)


def account_path(username):
    if not isinstance(username, str) or not USERNAME.fullmatch(username) or username in RESERVED:
        raise AccountError("Use um usuário de 3 a 30 letras, números, _ ou -, começando por letra.")
    return f"proximo-passo/accounts/{username}.json"


def validate_account(value):
    if not isinstance(value, dict) or set(value) != {"version", "username", "name", "salt", "passwordHash", "sessions", "failures", "lockedUntil"} or value.get("version") != 1:
        raise ValueError("Conta inválida")
    account_path(value["username"])
    if not isinstance(value["name"], str) or not 1 <= len(value["name"]) <= 80 or not re.fullmatch(r"[0-9a-f]{32}", value["salt"]) or not re.fullmatch(r"[0-9a-f]{128}", value["passwordHash"]):
        raise ValueError("Conta inválida")
    if not isinstance(value["sessions"], dict) or len(value["sessions"]) > 10 or any(not re.fullmatch(r"[0-9a-f]{64}", k) or type(v) is not int for k, v in value["sessions"].items()):
        raise ValueError("Sessão inválida")
    if type(value["failures"]) is not int or type(value["lockedUntil"]) is not int:
        raise ValueError("Limite inválido")
    return value


def credentials(payload, *, registering=False):
    if not isinstance(payload, dict):
        raise AccountError("Informe usuário e senha.")
    username = payload.get("username")
    password = payload.get("password")
    if not isinstance(username, str):
        raise AccountError("Informe o usuário.")
    username = username.strip().lower()
    account_path(username)
    if not isinstance(password, str) or not (12 if registering else 1) <= len(password) <= 128:
        raise AccountError("Use uma senha entre 12 e 128 caracteres." if registering else "Usuário ou senha inválidos.")
    return username, password


def password_hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1, dklen=64).hex()


def public_account(account):
    return {"username": account["username"], "name": account["name"]}


def load_account(username):
    result = read_state(path=account_path(username), validator=validate_account)
    if not result.get("configured"):
        raise AccountError("Cadastro e login indisponíveis. Continue sem conta e guarde seu backup.", 503)
    if result["state"] and result["state"]["username"] != username:
        raise ValueError("Identidade inválida")
    return result


def new_session(account):
    secret = secrets.token_urlsafe(32)
    token = f"{account['username']}.{secret}"
    digest = hashlib.sha256(token.encode()).hexdigest()
    now = int(time.time())
    active = sorted(((k, v) for k, v in account["sessions"].items() if v > now), key=lambda kv: kv[1])[-9:]
    account["sessions"] = {**dict(active), digest: now + SESSION_SECONDS}
    account["failures"] = account["lockedUntil"] = 0
    return token


def register(payload):
    username, password = credentials(payload, registering=True)
    name = payload.get("name")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80 or any(ord(c) < 32 for c in name):
        raise AccountError("Informe seu nome, com até 80 caracteres.")
    if not SLOTS.acquire(blocking=False):
        raise AccountError("Muitas tentativas. Aguarde um instante.", 429)
    try:
        if load_account(username)["state"] is not None:
            raise AccountError("Este usuário já existe. Escolha outro ou entre na conta.", 409)
        salt = secrets.token_hex(16)
        account = {"version": 1, "username": username, "name": name.strip(), "salt": salt,
                   "passwordHash": password_hash(password, salt), "sessions": {}, "failures": 0, "lockedUntil": 0}
        token = new_session(account)
        try:
            write_state({"revision": None, "state": account}, path=account_path(username), validator=validate_account)
        except Conflict:
            raise AccountError("Este usuário já existe. Escolha outro ou entre na conta.", 409) from None
        return public_account(account), token
    finally:
        SLOTS.release()


def login(payload):
    username, password = credentials(payload)
    if not SLOTS.acquire(blocking=False):
        raise AccountError("Muitas tentativas. Aguarde um instante.", 429)
    try:
        for _ in range(3):
            remote = load_account(username)
            account = remote["state"]
            if account is None:
                password_hash(password, "0" * 32)
                raise AccountError("Usuário ou senha inválidos.", 401)
            now = int(time.time())
            if account["lockedUntil"] > now:
                raise AccountError("Muitas tentativas. Tente novamente em um minuto.", 429)
            valid = hmac.compare_digest(password_hash(password, account["salt"]), account["passwordHash"])
            if valid:
                token = new_session(account)
            else:
                account["failures"] = (account["failures"] if account["lockedUntil"] == 0 else 0) + 1
                account["lockedUntil"] = now + 60 if account["failures"] >= 5 else 0
            try:
                write_state({"revision": remote["revision"], "state": account}, path=account_path(username), validator=validate_account)
            except Conflict:
                continue
            if not valid:
                raise AccountError("Usuário ou senha inválidos.", 401)
            return public_account(account), token
        raise AccountError("Conta em atualização. Tente novamente.", 409)
    finally:
        SLOTS.release()


def session(cookie_header):
    try:
        cookie = SimpleCookie()
        cookie.load(cookie_header or "")
        token = cookie[COOKIE].value
        username, secret = token.split(".")
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", secret):
            return None
        remote = load_account(username)
        account = remote["state"]
        digest = hashlib.sha256(token.encode()).hexdigest()
        if not account or account["sessions"].get(digest, 0) <= time.time():
            return None
        return {"account": public_account(account), "digest": digest}
    except AccountError as error:
        if error.status >= 500:
            raise
        return None
    except (CookieError, KeyError, ValueError):
        return None


def logout(cookie_header):
    current = session(cookie_header)
    if current:
        username = current["account"]["username"]
        for _ in range(3):
            remote = load_account(username)
            remote["state"]["sessions"].pop(current["digest"], None)
            try:
                write_state({"revision": remote["revision"], "state": remote["state"]}, path=account_path(username), validator=validate_account)
                return
            except Conflict:
                continue
        raise AccountError("Não foi possível encerrar a sessão. Tente novamente.", 409)


def member_path(username):
    account_path(username)
    return f"proximo-passo/members/{username}/state-v1.json"
