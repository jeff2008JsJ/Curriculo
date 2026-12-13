import base64
import io
import json
import os
import threading
import time
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import accounts
import cloudsync
import member_resume
from resume import make_pdf
from server import Handler, PUBLIC_ROUTES

TOKEN = "vercel_blob_rw_TestStore_test-only-token"
PASSWORD = "test-only-long-passphrase"
EMPTY = {"version": 1, "jobs": [], "dismissedFeedKeys": [], "sync": {"version": 1, "clocks": {}, "deleted": {}}}


class Response(io.BytesIO):
    def __init__(self, data, etag=None):
        super().__init__(data)
        self.headers = {"ETag": etag} if etag else {}


class MemoryBlob:
    """Conditional-write transport: real account/state validation runs above it."""
    def __init__(self):
        self.docs = {}
        self.lock = threading.Lock()
        self.counter = 0

    def open(self, request):
        url = urlsplit(request.full_url)
        query = parse_qs(url.query)
        method = request.get_method()
        path = query["pathname"][0] if method == "PUT" else url.path.lstrip("/")
        with self.lock:
            if url.hostname == "blob.vercel-storage.com" and method == "GET":
                prefix = query["prefix"][0]
                limit = int(query["limit"][0])
                cursor = int(query.get("cursor", ["0"])[0])
                paths = sorted(path for path in self.docs if path.startswith(prefix))
                end = cursor + limit
                return Response(json.dumps({"blobs": [{"pathname": path} for path in paths[cursor:end]],
                                            "hasMore": end < len(paths), "cursor": str(end)}).encode())
            if url.hostname == "blob.vercel-storage.com" and method == "POST":
                assert url.path == "/delete"
                paths = json.loads(request.data)["urls"]
                revision = request.get_header("X-if-match")
                if revision and (len(paths) != 1 or self.docs.get(paths[0], (None, None))[1] != revision):
                    raise HTTPError(request.full_url, 412, "conflict", {}, io.BytesIO(b""))
                for target in paths:
                    self.docs.pop(target, None)
                return Response(b"")
            prior = self.docs.get(path)
            if method == "GET":
                if prior is None:
                    raise HTTPError(request.full_url, 404, "missing", {}, io.BytesIO(b""))
                return Response(prior[0], prior[1])
            revision = request.get_header("X-if-match")
            if (revision and (not prior or prior[1] != revision)) or (not revision and prior):
                raise HTTPError(request.full_url, 412, "conflict", {}, io.BytesIO(b""))
            self.counter += 1
            revision = f"etag-{self.counter}"
            self.docs[path] = request.data, revision
            return Response(json.dumps({"etag": revision}).encode())


class AccountTest(unittest.TestCase):
    def setUp(self):
        self.blob = MemoryBlob()
        self.env = patch.dict(os.environ, {"BLOB_READ_WRITE_TOKEN": TOKEN, "APP_PASSWORD": "owner-test-password", "VERCEL": "1"})
        self.transport = patch("cloudsync.open_blob", side_effect=self.blob.open)
        self.env.start()
        self.transport.start()

    def tearDown(self):
        self.transport.stop()
        self.env.stop()

    def register(self, username="alice"):
        return accounts.register({"username": username, "name": username.title(), "password": PASSWORD})

    def test_passwords_salts_sessions_are_not_plaintext_and_logout_revokes_only_this_device(self):
        public, token = self.register()
        self.register("bruno")
        alice = json.loads(self.blob.docs[accounts.account_path("alice")][0])
        bruno = json.loads(self.blob.docs[accounts.account_path("bruno")][0])
        self.assertEqual(public, {"username": "alice", "name": "Alice", "key": f"alice.{alice['incarnation']}"})
        self.assertNotEqual(alice["salt"], bruno["salt"])
        self.assertNotEqual(alice["passwordHash"], bruno["passwordHash"])
        self.assertNotIn(PASSWORD, str(self.blob.docs))
        self.assertNotIn(token, str(self.blob.docs))
        _, second = accounts.login({"username": "ALICE", "password": PASSWORD})
        self.assertEqual(accounts.session(f"{accounts.COOKIE}={token}")["account"], public)
        accounts.logout(f"{accounts.COOKIE}={token}")
        self.assertIsNone(accounts.session(f"{accounts.COOKIE}={token}"))
        self.assertIsNotNone(accounts.session(f"{accounts.COOKIE}={second}"))
        self.assertIsNone(accounts.session(f"{accounts.COOKIE}=bruno.{second.split('.')[1]}"))

    def test_invalid_reserved_usernames_weak_password_and_duplicate_never_overwrite(self):
        self.register()
        before = dict(self.blob.docs)
        for username in ("jefferson", "admin", "../alice", "a/b", "a.b", "álice", "a", "x" * 31):
            with self.subTest(username=username), self.assertRaises(accounts.AccountError):
                self.register(username)
        for changed in ({"password": "short"}, {"name": ""}, {"name": "x\r\ny"}):
            with self.assertRaises(accounts.AccountError):
                accounts.register({"username": "validuser", "password": PASSWORD, "name": "Nome", **changed})
        with self.assertRaises(accounts.AccountError) as error:
            self.register("ALICE")
        self.assertEqual(error.exception.status, 409)
        self.assertEqual(self.blob.docs, before)

    def test_six_character_password_registers_and_logs_in_without_changing_hashing(self):
        for length in (0, 5, 129):
            with self.subTest(length=length), self.assertRaises(accounts.AccountError):
                accounts.register({"username": "shortpass", "name": "João Luís", "password": "a" * length})
        public, _ = accounts.register({"username": "shortpass", "name": "João Luís", "password": "a" * 6})
        logged, token = accounts.login({"username": "shortpass", "password": "a" * 6})
        self.assertEqual(logged, public)
        self.assertEqual(public["name"], "João Luís")
        stored = accounts.load_account("shortpass")["state"]
        self.assertEqual(len(stored["passwordHash"]), 128)
        self.assertNotEqual(stored["passwordHash"], "a" * 6)
        self.assertEqual(accounts.session(f"{accounts.COOKIE}={token}")["account"], public)

    def test_wrong_password_lockout_is_persistent_and_expired_tokens_are_rejected(self):
        with patch("accounts.time.time", return_value=1000):
            _, token = self.register()
            for _ in range(5):
                with self.assertRaises(accounts.AccountError) as error:
                    accounts.login({"username": "alice", "password": "wrong"})
                self.assertEqual(error.exception.status, 401)
            with self.assertRaises(accounts.AccountError) as error:
                accounts.login({"username": "alice", "password": PASSWORD})
            self.assertEqual(error.exception.status, 429)
        with patch("accounts.time.time", return_value=1061):
            accounts.login({"username": "alice", "password": PASSWORD})
        with patch("accounts.time.time", return_value=1001 + accounts.SESSION_SECONDS):
            self.assertIsNone(accounts.session(f"{accounts.COOKIE}={token}"))

    def test_register_unconfigured_and_conflicting_create_never_claim_success(self):
        with patch.dict(os.environ, {"BLOB_READ_WRITE_TOKEN": ""}):
            with self.assertRaises(accounts.AccountError) as error:
                self.register()
            self.assertEqual(error.exception.status, 503)
        with patch("accounts.write_state", side_effect=cloudsync.Conflict):
            with self.assertRaises(accounts.AccountError) as error:
                self.register()
            self.assertEqual(error.exception.status, 409)

    def test_account_cas_retries_retain_other_sessions_and_failed_logout_is_not_success(self):
        _, token = self.register()
        original = accounts.write_state
        count = 0
        def race(*args, **kwargs):
            nonlocal count
            count += 1
            if count == 1:
                raise cloudsync.Conflict
            return original(*args, **kwargs)
        with patch("accounts.write_state", side_effect=race):
            _, second = accounts.login({"username": "alice", "password": PASSWORD})
        self.assertEqual(count, 2)
        self.assertIsNotNone(accounts.session(f"{accounts.COOKIE}={token}"))
        self.assertIsNotNone(accounts.session(f"{accounts.COOKIE}={second}"))
        with patch("accounts.write_state", side_effect=cloudsync.Conflict):
            with self.assertRaises(accounts.AccountError) as error:
                accounts.logout(f"{accounts.COOKIE}={token}")
            self.assertEqual(error.exception.status, 409)
        with patch.dict(os.environ, {"BLOB_READ_WRITE_TOKEN": ""}):
            with self.assertRaises(accounts.AccountError) as error:
                accounts.logout(f"{accounts.COOKIE}={token}")
            self.assertEqual(error.exception.status, 503)

    def test_public_and_member_http_routes_do_not_authorize_owner_data(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        keys = {}
        def request(path, payload=None, cookie=None, account=None, headers=None, method=None):
            hdr = {"X-Requested-With": "ProximoPasso", "Content-Type": "application/json", **(headers or {})}
            if cookie: hdr["Cookie"] = f"{accounts.COOKIE}={cookie}"
            if account: hdr["X-Account"] = keys.get(account, account)
            connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            connection.request(method or ("POST" if payload is not None else "GET"), path, json.dumps(payload) if payload is not None else None, hdr)
            response = connection.getresponse()
            result = response.status, dict(response.getheaders()), response.read()
            connection.close()
            return result
        try:
            with patch.dict(os.environ, {"APP_PASSWORD": ""}):
                for path in ("/", "/catalog.js", "/catalog-state.js", "/catalog.css", "/store.js", "/feeds.js", "/sync.js", "/account-form.js"):
                    self.assertEqual(request(path)[0], 200, path)
                self.assertEqual(request("/painel")[0], 503)
                self.assertNotIn(b"seed.js", request("/")[2])
                self.assertNotIn(b"curriculo.pdf", request("/")[2])
                self.assertEqual(request("/api/account/login", {"username": "jefferson", "password": ""})[0], 401)
            owner_login = {"username": " Jefferson ", "password": "owner-test-password"}
            with patch("cloudsync.open_blob") as owner_blob:
                self.assertNotIn(b'href="/painel"', request("/")[2])
                self.assertEqual(request("/api/account/login", {**owner_login, "password": "wrong"})[0], 401)
                self.assertEqual(request("/api/account/login", owner_login, headers={"Sec-Fetch-Site": "cross-site"})[0], 403)
                self.assertEqual(request("/api/account/register", {**owner_login, "name": "Jefferson"})[0], 400)
                status, headers, raw = request("/api/account/login", owner_login)
                self.assertEqual((status, json.loads(raw)), (200, {"redirect": "/painel"}))
                cookie = headers["Set-Cookie"]
                for attribute in ("HttpOnly", "SameSite=Lax", "Secure", "Path=/"):
                    self.assertIn(attribute, cookie)
                owner_token = cookie.split(";", 1)[0].split("=", 1)[1]
                for path in ("/painel", "/painel/", "/app.js", "/curriculo.pdf"):
                    status, headers, _ = request(path, cookie=owner_token)
                    self.assertEqual((status, headers["Cache-Control"]), (200, "no-store"))
                    self.assertNotIn("WWW-Authenticate", headers)
                with patch("server.write_state", return_value={"configured": False}) as owner_write:
                    self.assertEqual(request("/api/sync", {"state": EMPTY}, cookie=owner_token)[0], 200)
                    owner_write.assert_called_once_with({"state": EMPTY})
                self.assertEqual(request("/api/member/sync", cookie=owner_token, account="jefferson")[0], 401)
                self.assertEqual(request("/meu-painel", cookie=owner_token)[0], 302)
                self.assertEqual(json.loads(request("/api/account", cookie=owner_token)[2]), {"account": None, "ownerPanel": "/painel"})
                self.assertIn(b'id="owner-logout">Sair', request("/painel", cookie=owner_token)[2])
                replacement = ("a" if owner_token[-1] != "a" else "b")
                self.assertEqual(request("/painel", cookie=owner_token[:-1] + replacement)[0], 401)
                with patch.dict(os.environ, {"APP_PASSWORD": "rotated"}):
                    self.assertEqual(request("/painel", cookie=owner_token)[0], 401)
                with patch("server.time.time", return_value=time.time() + accounts.SESSION_SECONDS + 1):
                    self.assertEqual(request("/painel", cookie=owner_token)[0], 401)
                self.assertEqual(request("/api/account/logout", {}, cookie=owner_token, headers={"Sec-Fetch-Site": "cross-site"})[0], 403)
                status, headers, raw = request("/api/account/logout", {}, cookie=owner_token)
                self.assertEqual((status, json.loads(raw)), (200, {"account": None}))
                for attribute in ("pp_session=;", "Path=/", "HttpOnly", "SameSite=Lax", "Max-Age=0", "Secure"):
                    self.assertIn(attribute, headers["Set-Cookie"])
                self.assertEqual(request("/painel")[0], 401)
                self.assertEqual(json.loads(request("/api/account")[2]), {"account": None})
                owner_blob.assert_not_called()
            payload = {"name": "Alice", "username": "alice", "password": PASSWORD}
            status, headers, raw = request("/api/account/register", payload)
            self.assertEqual(status, 200)
            self.assertNotIn("passwordHash", raw.decode())
            self.assertEqual(json.loads(raw)["redirect"], "/meu-painel")
            keys["alice"] = json.loads(raw)["account"]["key"]
            cookie = headers["Set-Cookie"]
            for attribute in ("HttpOnly", "SameSite=Lax", "Secure", "Path=/"):
                self.assertIn(attribute, cookie)
            alice = cookie.split(";", 1)[0].split("=", 1)[1]
            self.assertEqual(json.loads(request("/api/account", cookie=alice)[2]), {"account": json.loads(raw)["account"]})
            bruno_account, bruno = self.register("bruno")
            keys["bruno"] = bruno_account["key"]
            status, headers, raw = request("/meu-painel")
            self.assertEqual((status, headers["Location"], raw), (302, "/?entrar=1", b""))
            self.assertNotIn("WWW-Authenticate", headers)
            for path, token in (("/meu-painel", alice), ("/meu-painel/?username=alice", bruno)):
                status, headers, page = request(path, cookie=token)
                self.assertEqual((status, headers["Cache-Control"]), (200, "no-store"))
                for marker in (b'Minhas vagas', b'/member-panel.js', b'id="member-resume-dialog"', b'id="delete-account-dialog"'):
                    self.assertIn(marker, page)
                for private in (b'Jefferson', b'/curriculo.pdf', b'/seed.js', b'/app.js', b'/manifest.webmanifest', b'id="resume-dialog"', b'id="owner-logout"'):
                    self.assertNotIn(private, page)
                self.assertEqual(request(path, cookie=token, method="HEAD")[2], b"")
            for asset in ("/member-panel.js", "/workspace.js", "/member-panel.css", "/styles.css"):
                self.assertEqual(request(asset)[0], 200)
            for path in ("/painel", "/painel/", "/seed.js", "/app.js", "/resume-ui.js", "/curriculo.pdf", "/api/sync", "/api/jobs"):
                self.assertNotIn(path, PUBLIC_ROUTES)
                self.assertEqual(request(path, cookie=alice, account="alice")[0], 401, path)
            with patch("server.generate_resume") as ai, patch("server.write_state") as write:
                for path in ("/api/resume", "/api/resume/base", "/api/resume/pdf", "/api/sync"):
                    self.assertEqual(request(path, {}, cookie=alice)[0], 401)
                ai.assert_not_called()
                write.assert_not_called()
            self.assertEqual(request("/api/member/sync")[0], 401)
            self.assertEqual(request("/api/member/sync", cookie=alice, account="bruno")[0], 403)
            self.assertEqual(request("/api/member/sync", {"state": EMPTY, "revision": None}, cookie=bruno, account="alice")[0], 403)
            self.assertEqual(request("/api/member/sync?username=bruno", {"state": EMPTY, "revision": None, "path": cloudsync.PATH}, cookie=alice, account="alice")[0], 200)
            self.assertIn(accounts.member_path("alice"), self.blob.docs)
            self.assertNotIn(accounts.member_path("bruno"), self.blob.docs)
            self.assertNotIn(cloudsync.PATH, self.blob.docs)
            self.assertIsNone(json.loads(request("/api/member/sync?username=alice", cookie=bruno, account="bruno")[2])["state"])
            job = dict.fromkeys(cloudsync.FIELDS, "")
            job.update(id="alice-vaga", company="Empresa de Alice", title="Analista",
                       notes="Nota particular de Alice", url="https://example.com/vaga",
                       status="Entrevista", modalities=["Remoto"], skills=[], featured=False)
            state = {**EMPTY, "jobs": [job], "sync": {"version": 1, "deleted": {},
                     "clocks": {job["id"]: dict.fromkeys(cloudsync.FIELDS, [1, "test"])}}}
            revision = json.loads(request("/api/member/sync", cookie=alice, account="alice")[2])["revision"]
            self.assertEqual(request("/api/member/sync", {"state": state, "revision": revision}, cookie=alice, account="alice")[0], 200)
            self.assertEqual(json.loads(request("/api/member/sync", cookie=alice, account="alice")[2])["state"]["jobs"], [job])
            self.assertIsNone(json.loads(request("/api/member/sync", cookie=bruno, account="bruno")[2])["state"])
            self.assertNotIn(b"Nota particular de Alice", request("/meu-painel", cookie=bruno)[2])
            self.assertEqual(request("/api/member/sync", {"state": EMPTY, "revision": None}, cookie=alice, account="alice")[0], 409)
            self.assertEqual(request("/api/account/login", payload, headers={"Sec-Fetch-Site": "cross-site"})[0], 403)
            self.assertEqual(request("/api/account", cookie=alice, headers={"Sec-Fetch-Site": "cross-site"})[0], 403)
            self.assertEqual(request("/api/account/logout", {}, cookie=alice)[0], 200)
            self.assertEqual(request("/api/member/sync", cookie=alice, account="alice")[0], 401)
            status, headers, raw = request("/api/account/login", payload)
            self.assertEqual((status, json.loads(raw)["redirect"]), (200, "/meu-painel"))
            alice = headers["Set-Cookie"].split(";", 1)[0].split("=", 1)[1]
            self.assertEqual(request("/meu-painel", cookie=alice)[0], 200)
            auth = "Basic " + base64.b64encode(b"jefferson:owner-test-password").decode()
            self.assertEqual(request("/painel/", headers={"Authorization": auth})[0], 200)
            self.assertEqual(request("/meu-painel", headers={"Authorization": auth})[0], 302)
            self.assertNotIn(b"member-panel.js", request("/painel/", headers={"Authorization": auth})[2])
            self.assertNotIn(b'id="owner-logout"', request("/painel/", headers={"Authorization": auth})[2])
            delete = "/api/account/delete"
            password = {"password": PASSWORD}
            self.assertEqual(request(delete, password, headers={"Authorization": auth})[0], 401)
            _, alice = accounts.login(payload)
            _, second = accounts.login(payload)
            self.assertEqual(request(delete, password, cookie=alice, account="bruno")[0], 403)
            self.assertEqual(request(delete, password, cookie=alice, account="alice", headers={"Sec-Fetch-Site": "cross-site"})[0], 403)
            self.assertEqual(request(delete, {}, cookie=alice, account="alice")[0], 400)
            self.assertEqual(request(delete, {"password": "wrong"}, cookie=alice, account="alice")[0], 401)
            self.assertIn(accounts.member_path("alice"), self.blob.docs)
            encoded = base64.b64encode(make_pdf("Alice Exemplo\nExperiência profissional com relatórios e planilhas.")).decode()
            self.assertEqual(request("/api/member/resume", {"pdf": encoded, "revision": None}, cookie=alice, account="alice")[0], 200)
            for day in range(101):
                quota_path = member_resume.path_for("alice", f"resume-quota/{day:03}.json")
                cloudsync.write_state({"revision": None, "state": {"used": 1}}, path=quota_path, validator=member_resume.validate_usage)
            cloudsync.write_state({"revision": None, "state": EMPTY})
            owner = self.blob.docs[cloudsync.PATH]
            status, headers, raw = request(delete, {**password, "username": "bruno"}, cookie=alice, account="alice")
            self.assertEqual((status, json.loads(raw)), (200, {"account": None}))
            self.assertIn("pp_session=;", headers["Set-Cookie"])
            self.assertIn("Max-Age=0", headers["Set-Cookie"])
            self.assertFalse(any(path.startswith("proximo-passo/members/alice/") for path in self.blob.docs))
            self.assertNotIn(accounts.account_path("alice"), self.blob.docs)
            self.assertEqual(self.blob.docs[cloudsync.PATH], owner)
            for token in (alice, second):
                self.assertEqual(json.loads(request("/api/account", cookie=token)[2]), {"account": None})
                self.assertEqual(request("/api/member/sync", cookie=token, account="alice")[0], 401)
            self.assertIsNotNone(accounts.session(f"{accounts.COOKIE}={bruno}"))
            status, headers, raw = request("/api/account/register", payload)
            self.assertEqual(status, 200)
            alice = headers["Set-Cookie"].split(";", 1)[0].split("=", 1)[1]
            self.assertEqual(request("/api/member/sync", cookie=alice, account="alice")[0], 403)
            keys["alice"] = json.loads(raw)["account"]["key"]
            self.assertIsNone(json.loads(request("/api/member/sync", cookie=alice, account="alice")[2])["state"])
            self.assertIsNone(json.loads(request("/api/member/resume", cookie=alice, account="alice")[2])["source"])
            self.assertEqual(request("/painel/", headers={"Authorization": auth})[0], 200)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_delete_conflicts_with_inflight_write_and_retries_storage_failure(self):
        _, token = self.register()
        current = accounts.session(f"{accounts.COOKIE}={token}")
        payload = {"password": PASSWORD}
        with accounts.member_write(current):
            with self.assertRaises(accounts.AccountError) as error:
                accounts.delete_account(current, payload)
            self.assertEqual(error.exception.status, 409)
        with patch("accounts.delete_paths", side_effect=OSError("storage unavailable")):
            with self.assertRaises(OSError):
                accounts.delete_account(current, payload)
        self.assertEqual(accounts.session(f"{accounts.COOKIE}={token}"), current)
        accounts.delete_account(current, payload)
        self.assertIsNone(accounts.session(f"{accounts.COOKIE}={token}"))
