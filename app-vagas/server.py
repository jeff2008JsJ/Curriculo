#!/usr/bin/env python3
"""Servidor estático do painel, sem dependências nem modo de desenvolvimento."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
PUBLIC = ROOT / "public"
FILES = {
    "/": (PUBLIC / "index.html", "text/html; charset=utf-8"),
    "/index.html": (PUBLIC / "index.html", "text/html; charset=utf-8"),
    "/styles.css": (PUBLIC / "styles.css", "text/css; charset=utf-8"),
    "/app.js": (PUBLIC / "app.js", "text/javascript; charset=utf-8"),
    "/store.js": (PUBLIC / "store.js", "text/javascript; charset=utf-8"),
    "/seed.js": (PUBLIC / "seed.js", "text/javascript; charset=utf-8"),
    "/icon.svg": (PUBLIC / "icon.svg", "image/svg+xml"),
    # Mesmo PDF do link raw do repositório, com cabeçalho para baixar em vez de abrir.
    "/curriculo.pdf": (ROOT.parent / "curriculo.pdf", "application/pdf"),
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.serve(head=False)

    def do_HEAD(self):
        self.serve(head=True)

    def serve(self, head):
        route = urlsplit(self.path).path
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
            self.send_header("Content-Disposition", 'attachment; filename="Curriculo_Jefferson.pdf"')
        self.end_headers()
        if not head:
            self.wfile.write(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", default="0.0.0.0")
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Painel de vagas pronto na porta {args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
