#!/usr/bin/env python3
"""Servidor de produção do painel, com Gemini exclusivamente no backend."""
import argparse
import base64
import hmac
import json
import os
import re
import secrets
import socket
import time
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from resume import MAX_BODY, base_result, cover_letter_pdf, generate_cover_letter, generate_resume, load_profile, make_pdf, validate_job
from jobfeeds import discover_jobs
from cloudsync import MAX_SYNC_BYTES, Conflict, read_state, write_state
import accounts
import member_resume
import payments

ROOT = Path(__file__).resolve().parent
PUBLIC = ROOT / "public"
FILES = {
    "/": (PUBLIC / "catalog.html", "text/html; charset=utf-8"),
    "/index.html": (PUBLIC / "catalog.html", "text/html; charset=utf-8"),
    "/termos": (PUBLIC / "termos.html", "text/html; charset=utf-8"),
    "/privacidade": (PUBLIC / "privacidade.html", "text/html; charset=utf-8"),
    "/legal.css": (PUBLIC / "legal.css", "text/css; charset=utf-8"),
    "/social-preview.png": (PUBLIC / "social-preview.png", "image/png"),
    "/painel": (PUBLIC / "index.html", "text/html; charset=utf-8"),
    "/painel/": (PUBLIC / "index.html", "text/html; charset=utf-8"),
    "/catalog.js": (PUBLIC / "catalog.js", "text/javascript; charset=utf-8"),
    "/pix.js": (PUBLIC / "pix.js", "text/javascript; charset=utf-8"),
    "/account-form.js": (PUBLIC / "account-form.js", "text/javascript; charset=utf-8"),
    "/member-resume.js": (PUBLIC / "member-resume.js", "text/javascript; charset=utf-8"),
    "/cover-letter.js": (PUBLIC / "cover-letter.js", "text/javascript; charset=utf-8"),
    "/member-panel.js": (PUBLIC / "member-panel.js", "text/javascript; charset=utf-8"),
    "/member-panel.css": (PUBLIC / "member-panel.css", "text/css; charset=utf-8"),
    "/account-session.js": (PUBLIC / "account-session.js", "text/javascript; charset=utf-8"),
    "/catalog-state.js": (PUBLIC / "catalog-state.js", "text/javascript; charset=utf-8"),
    "/catalog.css": (PUBLIC / "catalog.css", "text/css; charset=utf-8"),
    "/theme.css": (PUBLIC / "theme.css", "text/css; charset=utf-8"),
    "/theme.js": (PUBLIC / "theme.js", "text/javascript; charset=utf-8"),
    "/cookie-notice.js": (PUBLIC / "cookie-notice.js", "text/javascript; charset=utf-8"),
    "/styles.css": (PUBLIC / "styles.css", "text/css; charset=utf-8"),
    "/ios.css": (PUBLIC / "ios.css", "text/css; charset=utf-8"),
    "/manifest.webmanifest": (PUBLIC / "manifest.webmanifest", "application/manifest+json; charset=utf-8"),
    "/apple-touch-icon.png": (PUBLIC / "apple-touch-icon.png", "image/png"),
    "/icon-192.png": (PUBLIC / "icon-192.png", "image/png"),
    "/icon-512.png": (PUBLIC / "icon-512.png", "image/png"),
    "/app.js": (PUBLIC / "app.js", "text/javascript; charset=utf-8"),
    "/workspace.js": (PUBLIC / "workspace.js", "text/javascript; charset=utf-8"),
    "/store.js": (PUBLIC / "store.js", "text/javascript; charset=utf-8"),
    "/feeds.js": (PUBLIC / "feeds.js", "text/javascript; charset=utf-8"),
    "/sync.js": (PUBLIC / "sync.js", "text/javascript; charset=utf-8"),
    "/seed.js": (PUBLIC / "seed.js", "text/javascript; charset=utf-8"),
    "/resume-ui.js": (PUBLIC / "resume-ui.js", "text/javascript; charset=utf-8"),
    "/ui.js": (PUBLIC / "ui.js", "text/javascript; charset=utf-8"),
    "/icon.svg": (PUBLIC / "icon.svg", "image/svg+xml"),
    # Mesmo PDF do link raw do repositório, com cabeçalho para baixar em vez de abrir.
    "/curriculo.pdf": (ROOT.parent / "curriculo.pdf", "application/pdf"),
}

# An explicit public allowlist: no owner seed, resume, AI, sync or private UI.
PUBLIC_ROUTES = frozenset({
    "/", "/index.html", "/catalog.js", "/pix.js", "/catalog-state.js", "/catalog.css", "/account-form.js", "/member-resume.js",
    "/theme.css", "/theme.js", "/cookie-notice.js", "/cover-letter.js",
    "/styles.css", "/ios.css", "/workspace.js", "/member-panel.js", "/member-panel.css", "/account-session.js",
    "/store.js", "/feeds.js", "/ui.js", "/icon.svg", "/apple-touch-icon.png",
    "/icon-192.png", "/icon-512.png", "/manifest.webmanifest", "/api/catalog",
    "/sync.js", "/api/account", "/api/member/sync", "/api/member/resume", "/api/member/resume/pdf", "/api/pix",
    "/termos", "/privacidade", "/legal.css", "/social-preview.png",
})
MEMBER_PANELS = {"/meu-painel", "/meu-painel/"}
OWNER_USERNAME = "jefferson"
OWNER_SESSION = re.compile(r"jefferson\.([0-9]{1,12})\.([0-9a-f]{32})\.([0-9a-f]{64})")
PANEL_SLOT = re.compile(rb"<!-- owner:([\w-]+) -->(.*?)<!-- /owner:\1 -->", re.DOTALL)
MEMBER_LETTER = "/api/member/resume/letter"
OWNER_LETTER = "/api/resume/letter"
LETTER_PDF_ROUTES = {MEMBER_LETTER + "/pdf", OWNER_LETTER + "/pdf"}
MEMBER_RESUME_POST_ROUTES = {"/api/member/resume", "/api/member/resume/adapt", "/api/member/resume/draft", MEMBER_LETTER, MEMBER_LETTER + "/pdf"}
MEMBER_PIX_ROUTES = {"/api/member/pix", "/api/member/pix/status"}
MEMBER_POST_ROUTES = {"/api/account/register", "/api/account/login", "/api/account/logout", "/api/account/delete", "/api/member/sync"} | MEMBER_RESUME_POST_ROUTES | MEMBER_PIX_ROUTES


def sign_owner_session(session, password):
    return hmac.digest(password.encode("utf-8"), b"proximo-passo:owner-session:v1:" + session.encode("ascii"), "sha256").hex()


def valid_owner_session(cookie_header, password):
    cookie = SimpleCookie()
    try:
        cookie.load(cookie_header or "")
        token = cookie[accounts.COOKIE].value
    except (CookieError, KeyError):
        return False
    match = OWNER_SESSION.fullmatch(token)
    if not match or int(match[1]) <= time.time():
        return False
    return hmac.compare_digest(match[3], sign_owner_session(token.rsplit(".", 1)[0], password))


def page_content(route, file, owner_session=False):
    data = file.read_bytes()
    if route in MEMBER_PANELS:
        slots = dict(PANEL_SLOT.findall((PUBLIC / "member-panel.html").read_bytes()))
        data = PANEL_SLOT.sub(lambda slot: slots.get(slot[1], b""), data)
        data = data.replace(b'<html lang="pt-BR">', b'<html lang="pt-BR" data-theme-scope="member">')
    elif route in {"/painel", "/painel/"}:
        data = PANEL_SLOT.sub(lambda slot: b"" if slot[1] == b"session-logout" and not owner_session else slot[2], data)
    if route in MEMBER_PANELS | {"/", "/index.html"}:
        data = data.replace(b"  <!-- member-dialogs -->", (PUBLIC / "member-dialogs.html").read_bytes().rstrip())
    return data


class Handler(BaseHTTPRequestHandler):
    require_password = False  # Local loopback or the authenticated Devin proxy.

    def setup(self):
        super().setup()
        self.connection.settimeout(45)

    def has_owner_session(self):
        password = os.environ.get("APP_PASSWORD", "")
        return bool(password) and valid_owner_session(self.headers.get("Cookie"), password)

    def authorized(self):
        """On Vercel, replace Devin's proxy login with a private app password."""
        password = os.environ.get("APP_PASSWORD", "")
        if not password:
            if self.require_password or os.environ.get("VERCEL") == "1":
                self.json_reply(503, {"error": "Configure APP_PASSWORD na Vercel e publique novamente."})
                return False
            return True  # Local loopback or the authenticated Devin App proxy.
        expected = b"Basic " + base64.b64encode((OWNER_USERNAME + ":" + password).encode("utf-8"))
        if (hmac.compare_digest(self.headers.get("Authorization", "").encode("utf-8"), expected)
                or valid_owner_session(self.headers.get("Cookie"), password)):
            return True
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="Proximo passo", charset="UTF-8"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def reply(self, status, data, mime="application/json; charset=utf-8", filename=None, cookie=None, secure_cookie=False):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if cookie is not None:
            secure = "; Secure" if secure_cookie or self.require_password or os.environ.get("VERCEL") == "1" else ""
            self.send_header("Set-Cookie", f"{accounts.COOKIE}={cookie}; Path=/; HttpOnly; SameSite=Lax; Max-Age={accounts.SESSION_SECONDS if cookie else 0}{secure}")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        try:
            if self.command != "HEAD":
                self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def json_reply(self, status, value, cookie=None, secure_cookie=False):
        self.reply(status, json.dumps(value, ensure_ascii=False).encode("utf-8"), cookie=cookie, secure_cookie=secure_cookie)

    def sign_in_owner(self, payload):
        password = os.environ.get("APP_PASSWORD", "")
        supplied = payload.get("password")
        if not password or not isinstance(supplied, str) or not hmac.compare_digest(supplied.encode("utf-8"), password.encode("utf-8")):
            raise accounts.AccountError("Usuário ou senha inválidos.", 401)
        session = f"{OWNER_USERNAME}.{int(time.time()) + accounts.SESSION_SECONDS}.{secrets.token_hex(16)}"
        self.json_reply(200, {"redirect": "/painel"}, cookie=f"{session}.{sign_owner_session(session, password)}", secure_cookie=True)

    def member(self):
        current = accounts.session(self.headers.get("Cookie"))
        if not current:
            raise accounts.AccountError("Entre na sua conta para continuar.", 401)
        # A cookie can change in another tab while a sync is in flight. Never
        # let an old tab's state land in a different, newly signed-in account.
        account = current["account"]
        if self.headers.get("X-Account") != account.get("key", account["username"]):
            raise accounts.AccountError("Sua conta mudou. Recarregue a página.", 403)
        return current

    def do_POST(self):
        url = urlsplit(self.path)
        route = url.path
        if route == "/api/pix/webhook":
            try:
                payments.webhook(parse_qs(url.query, max_num_fields=20), self.headers)
                self.json_reply(200, {})
            except accounts.AccountError as error:
                self.json_reply(error.status, {"error": str(error)})
            except (Conflict, OSError, KeyError, TypeError):
                self.json_reply(503, {"error": "Não foi possível confirmar a notificação Pix."})
            except ValueError:
                self.json_reply(400, {"error": "Notificação Pix inválida."})
            return
        if route not in MEMBER_POST_ROUTES and not self.authorized():
            return
        if route not in MEMBER_POST_ROUTES | {"/api/resume", "/api/resume/base", "/api/resume/pdf", "/api/sync", OWNER_LETTER, OWNER_LETTER + "/pdf"}:
            self.json_reply(404, {"error": "Rota não encontrada."})
            return
        # A custom header + JSON require a preflight from foreign origins. No CORS is enabled.
        if self.headers.get("X-Requested-With") != "ProximoPasso" or self.headers.get("Sec-Fetch-Site") == "cross-site":
            self.json_reply(403, {"error": "Abra esta ação pelo painel de vagas."})
            return
        if self.headers.get_content_type() != "application/json":
            self.json_reply(415, {"error": "Envie JSON."})
            return
        try:
            if route in MEMBER_RESUME_POST_ROUTES | MEMBER_PIX_ROUTES:
                current = self.member()
            if self.headers.get("Transfer-Encoding"):
                raise ValueError("Formato de requisição não permitido.")
            length = int(self.headers.get("Content-Length", "0"))
            limit = MAX_BODY
            if route in {"/api/sync", "/api/member/sync"}:
                limit = MAX_SYNC_BYTES
            elif route == "/api/member/resume":
                limit = member_resume.MAX_UPLOAD_BODY
            if not 0 < length <= limit:
                self.json_reply(413, {"error": "O conteúdo excede o limite permitido."})
                return
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise ValueError("Requisição incompleta.")
            payload = json.loads(raw)
            if route in {"/api/account/register", "/api/account/login"}:
                registering = route.endswith("register")
                if (not registering and isinstance(payload, dict) and isinstance(payload.get("username"), str)
                        and payload["username"].strip().lower() == OWNER_USERNAME):
                    self.sign_in_owner(payload)
                else:
                    account, token = (accounts.register if registering else accounts.login)(payload)
                    self.json_reply(200, {"account": account, "redirect": "/meu-painel"}, cookie=token)
            elif route == "/api/account/logout":
                owner_session = self.has_owner_session()
                if not owner_session:
                    accounts.logout(self.headers.get("Cookie"))
                self.json_reply(200, {"account": None}, cookie="", secure_cookie=owner_session)
            elif route == "/api/account/delete":
                accounts.delete_account(self.member(), payload, before_delete=payments.require_no_pending_pix)
                self.json_reply(200, {"account": None}, cookie="")
            elif route == "/api/member/sync":
                with accounts.member_write(self.member()) as username:
                    result = write_state(payload, path=accounts.member_path(username))
                self.json_reply(200, result)
            elif route == "/api/member/pix":
                self.json_reply(200, payments.create(current, payload))
            elif route == "/api/member/pix/status":
                self.json_reply(200, payments.status(current))
            elif route == "/api/member/resume":
                with accounts.member_write(current) as username:
                    result = member_resume.save_resume(username, payload)
                self.json_reply(200, result)
            elif route == "/api/member/resume/adapt":
                result = member_resume.adapt_resume(current["account"]["username"], validate_job(payload), accounts.member_write(current))
                self.json_reply(502 if "error" in result else 200, result)
            elif route == "/api/member/resume/draft":
                result = member_resume.draft_resume(payload, accounts.member_write(current))
                self.json_reply(502 if "error" in result else 200, result)
            elif route == MEMBER_LETTER:
                result = member_resume.generate_cover_letter(current["account"], validate_job(payload), accounts.member_write(current))
                self.json_reply(502 if "error" in result else 200, result)
            elif route == OWNER_LETTER:
                job = validate_job(payload)
                result = generate_cover_letter(load_profile(), job)
                self.json_reply(502 if "error" in result else 200, result)
            elif route in LETTER_PDF_ROUTES:
                self.reply(200, cover_letter_pdf(payload), "application/pdf", "Carta_de_apresentacao.pdf")
            elif route == "/api/sync":
                self.json_reply(200, write_state(payload))
            elif route == "/api/resume/pdf":
                if not isinstance(payload, dict):
                    raise ValueError("Informe o currículo revisado.")
                self.reply(200, make_pdf(payload.get("text")), "application/pdf", "Curriculo_Jerfferson_de_Carvalho_Santos_Adaptado.pdf")
            else:
                job = validate_job(payload)
                profile = load_profile()
                result = base_result(profile, job) if route.endswith("/base") else generate_resume(profile, job)
                self.json_reply(200, result)
        except accounts.AccountError as error:
            self.json_reply(error.status, {"error": str(error)})
        except Conflict:
            self.json_reply(409, {"error": "Há alterações em outro aparelho. Consulte a nuvem e tente novamente."})
        except (ValueError, UnicodeError):
            self.json_reply(400, {"error": "Confira os campos e os limites de tamanho antes de continuar."})
        except (TimeoutError, socket.timeout):
            self.json_reply(408, {"error": "A requisição demorou demais. Tente novamente."})
        except (OSError, ImportError, KeyError, TypeError):
            self.json_reply(503, {"error": "Este recurso está indisponível. Seus dados locais foram mantidos."})

    def do_GET(self):
        self.serve(head=False)

    def do_HEAD(self):
        self.serve(head=True)

    def serve(self, head):
        route = urlsplit(self.path).path
        if route in MEMBER_PANELS:
            try:
                current = accounts.session(self.headers.get("Cookie"))
            except (accounts.AccountError, OSError, ValueError, KeyError, TypeError):
                self.send_error(503, "Contas temporariamente indisponiveis")
                return
            if not current:
                self.send_response(302)
                self.send_header("Location", "/?entrar=1")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
        elif route not in PUBLIC_ROUTES and not self.authorized():
            return
        if route == "/api/pix":
            self.json_reply(200, {"available": payments.available()})
            return
        if route in {"/api/account", "/api/member/sync", "/api/member/resume", "/api/member/resume/pdf"}:
            if self.headers.get("Sec-Fetch-Site") == "cross-site" or self.headers.get("X-Requested-With") != "ProximoPasso":
                self.json_reply(403, {"error": "Abra esta ação pelo catálogo."})
                return
            try:
                if route == "/api/account":
                    if self.has_owner_session():
                        self.json_reply(200, {"account": None, "ownerPanel": "/painel"})
                    else:
                        current = accounts.session(self.headers.get("Cookie"))
                        self.json_reply(200, {"account": current["account"] if current else None})
                elif route == "/api/member/resume":
                    self.json_reply(200, member_resume.get_resume(self.member()["account"]["username"]))
                elif route == "/api/member/resume/pdf":
                    pdf = member_resume.download_resume(self.member()["account"]["username"])
                    self.reply(200, pdf, "application/pdf", "Meu_curriculo.pdf")
                else:
                    member = self.member()["account"]
                    self.json_reply(200, read_state(path=accounts.member_path(member["username"])))
            except accounts.AccountError as error:
                self.json_reply(error.status, {"error": str(error)})
            except (OSError, ValueError, KeyError, TypeError, ImportError):
                self.json_reply(503, {"error": "Conta indisponível. Seus dados locais foram mantidos."})
            return
        if route == "/api/catalog":
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                self.json_reply(403, {"error": "Abra esta ação pelo catálogo de vagas."})
                return
            if head:
                self.reply(200, b"")
                return
            result = discover_jobs(catalog=True)
            self.json_reply(200 if any(s["ok"] for s in result["sources"]) else 503, result)
            return
        if route == "/api/sync":
            if self.headers.get("X-Requested-With") != "ProximoPasso" or self.headers.get("Sec-Fetch-Site") == "cross-site":
                self.json_reply(403, {"error": "Abra esta ação pelo painel de vagas."})
                return
            if head:
                self.reply(200, b"")
                return
            try:
                self.json_reply(200, read_state())
            except (OSError, ValueError, KeyError, TypeError):
                self.json_reply(503, {"error": "Nuvem indisponível. Seus dados locais foram mantidos."})
            return
        if route == "/api/jobs":
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                self.json_reply(403, {"error": "Abra esta ação pelo painel de vagas."})
                return
            if head:
                self.reply(200, b"")
                return
            result = discover_jobs()
            self.json_reply(200 if any(s["ok"] for s in result["sources"]) else 503, result)
            return
        if route == "/healthz":
            data, mime = b"ok\n", "text/plain"
        elif route in FILES or route in MEMBER_PANELS:
            file, mime = FILES["/painel" if route in MEMBER_PANELS else route]
            try:
                data = page_content(route, file, route in {"/painel", "/painel/"} and self.has_owner_session())
            except OSError:
                self.send_error(503, "Arquivo indisponivel")
                return
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache" if route in PUBLIC_ROUTES else "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        images = "'self' blob:" if route in {"/", "/index.html"} else "'self'"
        self.send_header("Content-Security-Policy", f"default-src 'self'; script-src 'self'; style-src 'self'; img-src {images}; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'")
        if route == "/curriculo.pdf":
            self.send_header("Content-Disposition", 'attachment; filename="Curriculo_Jerfferson_de_Carvalho_Santos.pdf"')
        self.end_headers()
        if not head:
            self.wfile.write(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Painel de vagas pronto na porta {args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
