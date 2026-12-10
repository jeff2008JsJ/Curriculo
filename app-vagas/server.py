#!/usr/bin/env python3
"""Servidor de produção do painel, com Gemini exclusivamente no backend."""
import argparse
import base64
import hmac
import json
import os
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from resume import MAX_BODY, base_result, generate_resume, load_profile, make_pdf, validate_job
from jobfeeds import discover_jobs
from cloudsync import MAX_SYNC_BYTES, Conflict, read_state, write_state

ROOT = Path(__file__).resolve().parent
PUBLIC = ROOT / "public"
FILES = {
    "/": (PUBLIC / "index.html", "text/html; charset=utf-8"),
    "/index.html": (PUBLIC / "index.html", "text/html; charset=utf-8"),
    "/styles.css": (PUBLIC / "styles.css", "text/css; charset=utf-8"),
    "/ios.css": (PUBLIC / "ios.css", "text/css; charset=utf-8"),
    "/manifest.webmanifest": (PUBLIC / "manifest.webmanifest", "application/manifest+json; charset=utf-8"),
    "/apple-touch-icon.png": (PUBLIC / "apple-touch-icon.png", "image/png"),
    "/icon-192.png": (PUBLIC / "icon-192.png", "image/png"),
    "/icon-512.png": (PUBLIC / "icon-512.png", "image/png"),
    "/app.js": (PUBLIC / "app.js", "text/javascript; charset=utf-8"),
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


class Handler(BaseHTTPRequestHandler):
    require_password = False  # Local loopback or the authenticated Devin proxy.

    def setup(self):
        super().setup()
        self.connection.settimeout(45)

    def authorized(self):
        """On Vercel, replace Devin's proxy login with a private app password."""
        password = os.environ.get("APP_PASSWORD", "")
        if not password:
            if self.require_password or os.environ.get("VERCEL") == "1":
                self.json_reply(503, {"error": "Configure APP_PASSWORD na Vercel e publique novamente."})
                return False
            return True  # Local loopback or the authenticated Devin App proxy.
        expected = b"Basic " + base64.b64encode(("jefferson:" + password).encode("utf-8"))
        if hmac.compare_digest(self.headers.get("Authorization", "").encode("utf-8"), expected):
            return True
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="Proximo passo", charset="UTF-8"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def reply(self, status, data, mime="application/json; charset=utf-8", filename=None):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        try:
            if self.command != "HEAD":
                self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def json_reply(self, status, value):
        self.reply(status, json.dumps(value, ensure_ascii=False).encode("utf-8"))

    def do_POST(self):
        if not self.authorized():
            return
        route = urlsplit(self.path).path
        if route not in {"/api/resume", "/api/resume/base", "/api/resume/pdf", "/api/sync"}:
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
            if self.headers.get("Transfer-Encoding"):
                raise ValueError("Formato de requisição não permitido.")
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= (MAX_SYNC_BYTES if route == "/api/sync" else MAX_BODY):
                self.json_reply(413, {"error": "O conteúdo excede o limite permitido."})
                return
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise ValueError("Requisição incompleta.")
            payload = json.loads(raw)
            if route == "/api/sync":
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
        if not self.authorized():
            return
        route = urlsplit(self.path).path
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
        elif route in FILES:
            file, mime = FILES[route]
            try:
                data = file.read_bytes()
            except OSError:
                self.send_error(503, "Arquivo indisponivel")
                return
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'")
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
