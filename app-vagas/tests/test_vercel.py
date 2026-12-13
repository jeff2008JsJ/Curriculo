"""Exercise the deployment entrypoint with only the packaged runtime files."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


class VercelBundleTest(unittest.TestCase):
    def test_isolated_function_serves_app_profile_pdf_and_mocked_ai(self):
        config = json.loads((ROOT / "vercel.json").read_text())
        entrypoint = next(iter(config["functions"]))
        # Expand the declared include glob, then copy exactly that bundle.
        def expand(pattern):
            if "{" not in pattern:
                yield pattern
                return
            before, options = pattern.split("{", 1)
            choices, after = options.split("}", 1)
            for choice in choices.split(","):
                yield from expand(before + choice + after)

        with tempfile.TemporaryDirectory() as folder:
            bundle = Path(folder)
            included = {ROOT / entrypoint}
            for pattern in expand(config["functions"][entrypoint]["includeFiles"]):
                included.update(path for path in ROOT.glob(pattern) if path.is_file())
            # pathlib's ** pattern enumerates directories, unlike Vercel's glob.
            for pattern in expand(config["functions"][entrypoint]["includeFiles"]):
                if pattern.endswith("/**"):
                    included.update(path for path in (ROOT / pattern[:-3]).rglob("*") if path.is_file())
            for path in included:
                target = bundle / path.relative_to(ROOT)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, target)
            self.assertIn(entrypoint, config["routes"][0]["dest"])
            self.assertTrue((bundle / "index.html").exists())
            self.assertTrue((bundle / "curriculo.pdf").exists())
            env = {**os.environ, "VERCEL": "1", "APP_PASSWORD": "isolated-test-password", "GEMINI_API_KEY": "unit-test-key"}
            env.pop("VERCEL")  # Vercel lets users hide its system environment variables.
            check = subprocess.run([sys.executable, "-c", r'''
import base64, importlib.util, io, json, os, threading
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("vercel_entry", "api/index.py")
entry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entry)
server = ThreadingHTTPServer(("127.0.0.1", 0), entry.handler)
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()
auth = "Basic " + base64.b64encode(b"jefferson:isolated-test-password").decode()
def request(method, path, payload=None):
    connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    headers = {"Authorization": auth, "Content-Type": "application/json", "X-Requested-With": "ProximoPasso"}
    connection.request(method, path, json.dumps(payload) if payload is not None else None, headers)
    response = connection.getresponse()
    result = response.status, dict(response.getheaders()), response.read()
    connection.close()
    return result
try:
    password = os.environ.pop("APP_PASSWORD")
    try:
        for path in ("/theme.js", "/theme.css", "/cover-letter.js", "/termos", "/privacidade", "/legal.css", "/social-preview.png"):
            assert request("GET", path)[0] == 200
        assert request("GET", "/cookie-notice.js")[0] == 200
        status, headers, preview = request("GET", "/social-preview.png")
        assert headers["Content-Type"] == "image/png"
        assert preview[:8] == b'\x89PNG\r\n\x1a\n'
        assert int.from_bytes(preview[16:20], 'big') == 1200
        assert int.from_bytes(preview[20:24], 'big') == 630
        assert preview == Path("app-vagas/public/social-preview.png").read_bytes()
        catalog = request("GET", "/")[2].decode()
        assert 'href="/painel"' not in catalog and 'Jefferson' not in catalog
        assert 'property="og:image" content="https://proximo-passo-one.vercel.app/social-preview.png"' in catalog
        assert 'name="twitter:card" content="summary_large_image"' in catalog
        for legal in ("/termos", "/privacidade"):
            page = request("GET", legal)[2].decode()
            assert 'mailto:jeff2008jl@gmail.com' in page
            assert 'href="/"' in page
        with patch("resume.urllib.request.urlopen") as provider:
            for method, path, payload in (("GET", "/painel", None), ("HEAD", "/seed.js", None), ("POST", "/api/resume", {"job": {"company": "Exemplo", "title": "Analista de Dados"}})):
                assert request(method, path, payload)[0] == 503
            provider.assert_not_called()
    finally:
        os.environ["APP_PASSWORD"] = password
    for path in ("/", "/index.html", "/account-form.js", "/app.js", "/feeds.js", "/resume-ui.js", "/styles.css", "/ios.css", "/manifest.webmanifest", "/apple-touch-icon.png", "/icon-192.png", "/icon-512.png", "/healthz"):
        status, headers, data = request("GET", path)
        assert status == 200, (path, status)
        assert "Content-Security-Policy" in headers
    assert "Explore oportunidades" in request("GET", "/")[2].decode()
    assert "Minhas vagas" in request("GET", "/painel")[2].decode()
    for path in ("/", "/index.html", "/painel", "/painel/"):
        status, _, page = request("GET", path)
        assert status == 200
        assert b'/cookie-notice.js' in page and b'id="cookie-notice-title"' in page
    assert request("GET", "/curriculo.pdf")[2] == Path("curriculo.pdf").read_bytes()
    for private in ("/server.py", "/resume.py", "/jobfeeds.py", "/requirements.txt", "/.env", "/api/index.py"):
        assert request("GET", private)[0] == 404
    job = {"company": "Exemplo", "title": "Analista de Dados", "area": "Dados e BI"}
    with patch("server.discover_jobs", return_value={"jobs": [], "sources": [{"name": "Remotive", "ok": True}]}):
        assert request("GET", "/api/jobs")[0] == 200
    status, _, raw = request("POST", "/api/resume/base", {"job": job})
    filled = json.loads(raw)
    assert status == 200 and filled["mode"] == "base"
    assert "FORMAÇÃO" in filled["text"] and "SQL" in filled["text"]
    suggestion = {"summary": "Profissional de dados com experiência em automação e análise de indicadores.", "skills": ["SQL"], "notes": []}
    upstream = {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(suggestion)}]}}]}
    with patch("resume.urllib.request.urlopen", return_value=io.BytesIO(json.dumps(upstream).encode())):
        status, _, raw = request("POST", "/api/resume", {"job": job})
        assert status == 200 and json.loads(raw)["mode"] == "ai"
    status, headers, pdf = request("POST", "/api/resume/pdf", {"text": filled["text"]})
    assert status == 200 and headers["Content-Type"] == "application/pdf" and pdf.startswith(b"%PDF-")
finally:
    server.shutdown()
    server.server_close()
    thread.join()
print("Isolated Vercel entrypoint passed")
'''], cwd=bundle, env=env, text=True, capture_output=True, timeout=20)
            self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
