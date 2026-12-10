import base64
import io
import json
import os
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from unittest.mock import patch

import accounts
import member_resume
from resume import make_pdf
from server import Handler
from test_accounts import MemoryBlob, PASSWORD, TOKEN

RESUME = "Alice Exemplo\nAnalista com experiência em planilhas e SQL."
BRUNO = "Bruno Exemplo\nContador com experiência em conciliações."
ADAPTED = "Alice Exemplo\nAnalista de dados com experiência em SQL e planilhas."
JOB = {"job": {"title": "Analista de dados", "company": "Empresa exemplo", "description": "Criar relatórios em SQL."}}
ENDPOINT = "/api/member/resume"


class QuietHandler(Handler):
    def log_message(self, *_args):
        pass


class MemberResumeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self):
        self.blob = MemoryBlob()
        self.keys = {}
        env = patch.dict(os.environ, {"BLOB_READ_WRITE_TOKEN": TOKEN, "APP_PASSWORD": "test-owner", "VERCEL": "1", "GEMINI_API_KEY": "test-gemini"})
        transport = patch("cloudsync.open_blob", side_effect=self.blob.open)
        for patcher in (env, transport):
            patcher.start()
            self.addCleanup(patcher.stop)

    def register(self, username):
        account, token = accounts.register({"username": username, "name": username, "password": PASSWORD})
        self.keys[username] = account["key"]
        return token

    def request(self, path, payload=None, *, token=None, username="alice", headers=None):
        http = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        request_headers = {"Content-Type": "application/json", "X-Requested-With": "ProximoPasso", "X-Account": self.keys.get(username, username)}
        if token:
            request_headers["Cookie"] = f"{accounts.COOKIE}={token}"
        http.request("GET" if payload is None else "POST", path, None if payload is None else json.dumps(payload), {**request_headers, **(headers or {})})
        try:
            response = http.getresponse()
            raw = response.read()
            return response.status, json.loads(raw) if raw else None
        finally:
            http.close()

    def test_auth_resume_isolation_and_pdf_upload(self):
        alice = self.register("alice")
        bruno = self.register("bruno")
        for path, payload in ((ENDPOINT, None), (ENDPOINT, {"text": RESUME, "revision": None}), (ENDPOINT + "/adapt", JOB)):
            self.assertEqual(self.request(path, payload)[0], 401)
            self.assertEqual(self.request(path, payload, token=bruno)[0], 403)
            self.assertEqual(self.request(path, payload, token=alice, headers={"Sec-Fetch-Site": "cross-site"})[0], 403)
        for path in ("/painel", "/curriculo.pdf", "/seed.js"):
            self.assertEqual(self.request(path, token=alice)[0], 401)
        self.assertEqual(self.request("/api/resume", JOB, token=alice)[0], 401)

        self.assertEqual(self.request(ENDPOINT, {"text": RESUME, "revision": None, "username": "bruno"}, token=alice)[0], 400)
        self.assertEqual(self.request(ENDPOINT + "/adapt", JOB, token=alice)[0], 422)
        status, saved = self.request(ENDPOINT, {"text": RESUME, "revision": None}, token=alice)
        self.assertEqual((status, saved["source"]), (200, "text"))
        self.assertEqual(self.request(ENDPOINT, {"text": BRUNO, "revision": None}, token=alice)[0], 409)
        self.assertEqual(self.request(ENDPOINT, token=bruno, username="bruno")[1]["text"], "")
        self.assertEqual(self.request(ENDPOINT, {"pdf": "not a PDF", "revision": saved["revision"]}, token=alice)[0], 400)

        encoded = base64.b64encode(make_pdf(BRUNO)).decode()
        status, saved_pdf = self.request(ENDPOINT, {"pdf": encoded, "revision": None}, token=bruno, username="bruno")
        self.assertEqual((status, saved_pdf["source"]), (200, "pdf"))
        stored, _ = self.blob.docs["proximo-passo/members/bruno/resume-v1.json"]
        self.assertEqual(json.loads(stored)["pdf"], encoded)
        self.assertNotIn("pdf", self.request(ENDPOINT, token=bruno, username="bruno")[1])
        self.assertIn(BRUNO.splitlines()[1], saved_pdf["text"])
        self.assertEqual(self.request(ENDPOINT, token=alice)[1]["text"], RESUME)

    def test_provider_sees_only_own_resume_and_quota_is_independent(self):
        alice = self.register("alice")
        bruno = self.register("bruno")
        for username, token, text in (("alice", alice, RESUME), ("bruno", bruno, BRUNO)):
            self.assertEqual(self.request(ENDPOINT, {"text": text, "revision": None}, token=token, username=username)[0], 200)
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}), patch("resume.urllib.request.urlopen") as provider:
            self.assertEqual(self.request(ENDPOINT + "/adapt", JOB, token=alice)[0], 503)
            provider.assert_not_called()
        self.assertEqual(self.request(ENDPOINT, token=alice)[1]["remaining"], 5)
        upstream = {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps({"text": ADAPTED})}]}}]}
        with patch("resume.urllib.request.urlopen", side_effect=lambda *_args, **_kwargs: io.BytesIO(json.dumps(upstream).encode())) as provider:
            for remaining in range(4, -1, -1):
                self.assertEqual(self.request(ENDPOINT + "/adapt", JOB, token=alice), (200, {"remaining": remaining, "text": ADAPTED}))
            self.assertEqual(self.request(ENDPOINT + "/adapt", JOB, token=alice)[0], 429)
            self.assertEqual(provider.call_count, 5)
            body = json.loads(provider.call_args.args[0].data)
            context = json.loads(body["contents"][0]["parts"][0]["text"])
            self.assertEqual(context["curriculo"], RESUME)
            self.assertEqual(context["vaga"]["description"], JOB["job"]["description"])
        self.assertEqual(self.request(ENDPOINT, token=alice)[1]["text"], RESUME)
        self.assertEqual(self.request(ENDPOINT, token=bruno, username="bruno")[1]["remaining"], 5)
        with patch("resume.urllib.request.urlopen", side_effect=OSError("private upstream error")):
            status, result = self.request(ENDPOINT + "/adapt", JOB, token=bruno, username="bruno")
        self.assertEqual((status, result["remaining"]), (502, 4))
        self.assertNotIn("private upstream error", result["error"])
        self.assertEqual(self.request(ENDPOINT, token=bruno, username="bruno")[1]["remaining"], 4)

    def test_concurrent_reservations_and_brasilia_midnight(self):
        with patch("member_resume.datetime") as clock:
            clock.now.side_effect = lambda zone: datetime(2026, 11, 12, 2, 59, tzinfo=timezone.utc).astimezone(zone)
            self.assertTrue(member_resume.quota_path("alice").endswith("/2026-11-11.json"))
            barrier = threading.Barrier(2)
            reserve_read = member_resume.read_state
            raced = set()

            def read_with_race(**kwargs):
                snapshot = reserve_read(**kwargs)
                ident = threading.get_ident()
                if ident not in raced:
                    raced.add(ident)
                    barrier.wait(timeout=2)
                return snapshot

            for _ in range(4):
                member_resume.quota("alice", reserve=True)
            def reserve():
                try:
                    return member_resume.quota("alice", reserve=True)
                except accounts.AccountError as error:
                    return error.status
            with patch("member_resume.read_state", side_effect=read_with_race), ThreadPoolExecutor(max_workers=2) as executor:
                self.assertEqual(sorted(executor.map(lambda _: reserve(), range(2))), [0, 429])
            clock.now.side_effect = lambda zone: datetime(2026, 11, 12, 3, tzinfo=timezone.utc).astimezone(zone)
            self.assertTrue(member_resume.quota_path("alice").endswith("/2026-11-12.json"))
            self.assertEqual(member_resume.quota("alice"), 5)
