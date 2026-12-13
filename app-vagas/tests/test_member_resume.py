import base64
from decimal import Decimal
import hmac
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
from pypdf import PdfReader

import accounts
import member_resume
import payments
from resume import make_pdf
from server import Handler
from test_accounts import MemoryBlob, PASSWORD, TOKEN

RESUME = "Alice Exemplo\nAnalista com experiência em planilhas e SQL."
BRUNO = "Bruno Exemplo\nContador com experiência em conciliações."
ADAPTED = "Alice Exemplo\nAnalista de dados com experiência em SQL e planilhas."
JOB = {"job": {"title": "Analista de dados", "company": "Empresa exemplo", "description": "Criar relatórios em SQL."}}
ENDPOINT = "/api/member/resume"
PROFILE = {"name": "Alice Exemplo", "role": "Analista de Dados", "city": "Recife",
           "contact": "alice@example.test", "skills": "SQL e planilhas",
           "experience": "Assistente na Empresa Exemplo"}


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
            if response.getheader("Content-Type") == "application/pdf":
                self.assertEqual(response.getheader("Cache-Control"), "no-store")
                self.assertIn("attachment", response.getheader("Content-Disposition"))
                return response.status, raw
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

    def test_pix_is_disabled_without_token_and_does_not_touch_existing_documents(self):
        alice = self.register("alice")
        stored = dict(self.blob.docs)
        with patch.dict(os.environ, {"MERCADO_PAGO_ACCESS_TOKEN": ""}), patch("payments.provider") as mp:
            self.assertEqual(self.request("/api/pix"), (200, {"available": False}))
            self.assertEqual(self.request("/api/member/pix", {}, token=alice)[0], 503)
            self.assertEqual(self.request(ENDPOINT, token=alice)[1]["credits"], 0)
            mp.assert_not_called()
        self.assertEqual(self.blob.docs, stored)

    def test_pix_checkout_and_verified_settlement_preserve_the_free_quota(self):
        alice = self.register("alice")
        bruno = self.register("bruno")
        self.assertEqual(self.request(ENDPOINT, {"text": RESUME, "revision": None}, token=alice)[0], 200)
        payer = {"email": "alice@example.test", "cpf": "529.982.247-25"}
        pix_code = "000201-test-pix"
        qr = base64.b64encode(b"\x89PNG\r\n\x1a\n").decode()
        upstream = {"id": 12345, "status": "pending", "payment_method_id": "pix",
                    "currency_id": "BRL", "transaction_amount": Decimal("9.90")}
        requests = []

        def provider(payment_id=None, *, payload=None, key=None):
            if payment_id is not None:
                self.assertEqual(payment_id, "12345")
                return dict(upstream)
            requests.append(key)
            self.assertRegex(key, r"^[0-9a-f]{32}$")
            self.assertEqual(payload["payer"], {"email": payer["email"], "identification": {"type": "CPF", "number": "52998224725"}})
            self.assertEqual(payload["transaction_amount"], 9.90)
            self.assertEqual(payload["payment_method_id"], "pix")
            self.assertRegex(payload["external_reference"], r"^pp-carreira-plus:alice:")
            upstream["external_reference"] = payload["external_reference"]
            if len(requests) == 1:
                raise accounts.AccountError("Falha temporária no provedor.", 502)
            return {**upstream, "point_of_interaction": {"transaction_data": {"qr_code": pix_code, "qr_code_base64": qr}}}

        checkout = "/api/member/pix"
        status_route = checkout + "/status"
        env = {"MERCADO_PAGO_ACCESS_TOKEN": "test-pix", "MERCADO_PAGO_WEBHOOK_SECRET": "test-signature"}
        with patch.dict(os.environ, env), patch("payments.provider", side_effect=provider) as mp:
            self.assertEqual(self.request("/api/pix"), (200, {"available": True}))
            self.assertEqual(self.request(checkout, payer)[0], 401)
            self.assertEqual(self.request(checkout, payer, token=bruno)[0], 403)
            self.assertEqual(self.request(checkout, payer, token=alice, headers={"Sec-Fetch-Site": "cross-site"})[0], 403)
            self.assertEqual(self.request(checkout, {**payer, "amount": 0.01}, token=alice)[0], 400)
            mp.assert_not_called()
            self.assertEqual(self.request(checkout, payer, token=alice)[0], 502)
            pending = {"status": "pending", "balance": 0, "qr": qr, "code": pix_code}
            self.assertEqual(self.request(checkout, payer, token=alice), (200, pending))
            self.assertEqual(len(requests), 2)
            self.assertEqual(requests[0], requests[1])
            self.assertEqual(self.request(status_route, {}, token=alice), (200, pending))
            self.assertEqual(self.request(status_route, {}, token=bruno, username="bruno"), (200, {"status": "none", "balance": 0}))
            self.assertFalse(any(payer["email"].encode() in raw or b"52998224725" in raw for raw, _ in self.blob.docs.values()))

            webhook = "/api/pix/webhook?data.id=12345&type=payment"
            signed = b"id:12345;request-id:request-test;ts:1704908010;"
            signature = hmac.digest(b"test-signature", signed, "sha256").hex()
            headers = {"x-request-id": "request-test", "x-signature": f"ts=1704908010,v1={signature}"}
            calls = mp.call_count
            self.assertEqual(self.request(webhook, {"data": {"id": "12345"}})[0], 403)
            self.assertEqual(mp.call_count, calls)
            self.assertEqual(self.request(webhook, {}, headers=headers)[0], 200)
            self.assertEqual(payments.balance("alice"), 0)
            upstream.update(status="approved", transaction_amount=Decimal("0.01"))
            self.assertEqual(self.request(webhook, {}, headers=headers)[0], 200)
            self.assertEqual(self.request(status_route, {}, token=alice)[0], 502)
            self.assertEqual(payments.balance("alice"), 0)
            upstream["transaction_amount"] = Decimal("9.90")

            approved = {"status": "approved", "balance": 20}
            read = payments.read_ledger
            barrier = threading.Barrier(2)
            entered = set()

            def read_with_conflict(username):
                snapshot = read(username)
                if snapshot["state"]["balance"] == 0 and threading.get_ident() not in entered:
                    entered.add(threading.get_ident())
                    barrier.wait(timeout=2)
                return snapshot

            with patch("payments.read_ledger", side_effect=read_with_conflict), ThreadPoolExecutor(max_workers=2) as workers:
                results = list(workers.map(lambda _: payments.checked_status("alice", "12345"), range(2)))
            self.assertEqual(results, [approved, approved])
            self.assertEqual(self.request(webhook, {}, headers=headers)[0], 200)
            self.assertEqual(self.request(status_route, {}, token=alice), (200, approved))

            self.assertEqual(self.request(ENDPOINT, token=alice)[1]["remaining"], 5)
            quota_path = member_resume.quota_path("alice")
            with patch("member_resume.gemini_json", return_value={"text": ADAPTED}):
                for remaining in reversed(range(5)):
                    self.assertEqual(self.request(ENDPOINT + "/adapt", JOB, token=alice)[1]["remaining"], remaining)
                    self.assertEqual(payments.balance("alice"), 20)
                old_quota = self.blob.docs[quota_path]
                self.assertEqual(self.request(ENDPOINT + "/adapt", JOB, token=alice), (200, {"text": ADAPTED, "remaining": 0, "credits": 19}))
            self.assertEqual(self.blob.docs[quota_path], old_quota)
            self.assertEqual(self.request(webhook, {}, headers=headers)[0], 200)
            self.assertEqual(self.request(ENDPOINT, token=alice)[1]["credits"], 19)
            self.assertEqual(self.request(ENDPOINT, token=bruno, username="bruno")[1]["credits"], 0)
            self.assertEqual(self.request("/api/account/delete", {"password": PASSWORD}, token=alice)[0], 200)
            self.assertEqual(self.request(webhook, {}, headers=headers)[0], 200)
            self.assertNotIn(payments.ledger_path("alice"), self.blob.docs)

    def test_pix_webhook_can_settle_without_a_status_poll(self):
        alice = self.register("alice")
        reference = "pp-carreira-plus:alice:" + "b" * 32
        remote = payments.read_ledger("alice")
        remote["state"]["active"] = {"reference": reference, "id": None}
        payments.save_ledger("alice", remote)
        signature = hmac.digest(b"test-signature", b"id:12345;ts:1704908010;", "sha256").hex()
        result = {"id": 12345, "external_reference": reference, "status": "approved",
                  "transaction_amount": Decimal("9.90"), "currency_id": "BRL", "payment_method_id": "pix"}
        with patch.dict(os.environ, {"MERCADO_PAGO_ACCESS_TOKEN": "test-pix", "MERCADO_PAGO_WEBHOOK_SECRET": "test-signature"}):
            with patch("payments.build_opener") as opener:
                opener.return_value.open.return_value = io.BytesIO(json.dumps({**result, "transaction_amount": 9.9}).encode())
                self.assertEqual(self.request("/api/pix/webhook?data.id=12345", {"data": {"id": 42}},
                                              headers={"x-signature": f"ts=1704908010,v1={signature}"})[0], 200)
                req = opener.return_value.open.call_args.args[0]
                self.assertEqual((req.get_method(), req.full_url), ("GET", "https://api.mercadopago.com/v1/payments/12345"))
                self.assertEqual(req.headers["Authorization"], "Bearer test-pix")
            self.assertEqual(self.request(ENDPOINT, token=alice)[1]["credits"], 20)

    def test_account_deletion_waits_for_an_open_pix_even_without_webhook(self):
        alice = self.register("alice")
        reference = "pp-carreira-plus:alice:" + "b" * 32
        remote = payments.read_ledger("alice")
        remote["state"]["active"] = {"reference": reference, "id": "12345"}
        payments.save_ledger("alice", remote)
        path = "/api/account/delete"
        password = {"password": PASSWORD}
        payment = {"id": 12345, "external_reference": reference, "status": "pending",
                   "transaction_amount": Decimal("9.90"), "currency_id": "BRL", "payment_method_id": "pix"}
        with patch("payments.provider", return_value=payment) as provider:
            with patch.dict(os.environ, {"MERCADO_PAGO_ACCESS_TOKEN": ""}):
                self.assertEqual(self.request(path, password, token=alice)[0], 409)
                provider.assert_not_called()
            with patch.dict(os.environ, {"MERCADO_PAGO_ACCESS_TOKEN": "test-pix"}):
                status, body = self.request(path, password, token=alice)
                self.assertEqual(status, 409)
                self.assertIn("Há um Pix em andamento.", body["error"])
                provider.assert_called_once_with("12345")
                self.assertEqual(self.request(ENDPOINT, token=alice)[0], 200)
                self.assertIn(payments.ledger_path("alice"), self.blob.docs)
                payment["status"] = "cancelled"
                self.assertEqual(self.request(path, password, token=alice)[0], 200)
                self.assertNotIn(payments.ledger_path("alice"), self.blob.docs)

    def test_account_can_be_deleted_after_pix_creation_fails_before_returning_an_id(self):
        alice = self.register("alice")
        payer = {"email": "alice@example.test", "cpf": "529.982.247-25"}
        with patch.dict(os.environ, {"MERCADO_PAGO_ACCESS_TOKEN": "test-pix"}):
            with patch("payments.provider", side_effect=accounts.AccountError("Falha temporária no provedor.", 502)) as provider:
                self.assertEqual(self.request("/api/member/pix", payer, token=alice)[0], 502)
                self.assertIsNone(payments.read_ledger("alice")["state"]["active"]["id"])
                self.assertEqual(self.request("/api/account/delete", {"password": PASSWORD}, token=alice)[0], 200)
                self.assertEqual(provider.call_count, 1)
        self.assertNotIn(payments.ledger_path("alice"), self.blob.docs)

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

    def test_profile_draft_has_only_supplied_facts_and_is_not_saved(self):
        alice = self.register("alice")
        bruno = self.register("bruno")
        endpoint = ENDPOINT + "/draft"
        self.assertEqual(self.request(endpoint, PROFILE)[0], 401)
        self.assertEqual(self.request(endpoint, PROFILE, token=bruno)[0], 403)
        self.assertEqual(self.request(endpoint, PROFILE, token=alice, headers={"Sec-Fetch-Site": "cross-site"})[0], 403)
        with patch("member_resume.gemini_json", return_value={"order": ["skills", "experience"]}) as provider:
            for invalid in ({}, {**PROFILE, "username": "bruno"}, {**PROFILE, "role": "x" * 151}, {**PROFILE, "experience": "\x00"}):
                self.assertEqual(self.request(endpoint, invalid, token=alice)[0], 400)
            provider.assert_not_called()
            self.assertEqual(self.request(ENDPOINT, token=alice)[1]["remaining"], 5)
            status, draft = self.request(endpoint, PROFILE, token=alice)
            self.assertEqual((status, draft["remaining"]), (200, 4))
            self.assertEqual(draft["text"], "Alice Exemplo\nRecife\nalice@example.test\n\nOBJETIVO\nAnalista de Dados\n\nHABILIDADES\nSQL e planilhas\n\nEXPERIÊNCIA PROFISSIONAL\nAssistente na Empresa Exemplo")
            prompt = provider.call_args.args[2]
            self.assertEqual(prompt, {"objetivo": PROFILE["role"], "secoes": {
                "experience": PROFILE["experience"], "skills": PROFILE["skills"]}})
        self.assertEqual(self.request(ENDPOINT, token=alice)[1]["text"], "")

        with patch("member_resume.gemini_json", return_value={"order": ["skills", "diploma inventado"]}):
            status, invalid_draft = self.request(endpoint, PROFILE, token=alice)
            self.assertEqual((status, invalid_draft["remaining"]), (502, 3))
            self.assertNotIn("diploma", json.dumps(invalid_draft))
        self.assertEqual(self.request(ENDPOINT, {"text": draft["text"], "revision": None}, token=alice)[0], 200)
        with patch("member_resume.gemini_json", return_value={"text": ADAPTED}) as provider:
            for remaining in (2, 1, 0):
                self.assertEqual(self.request(ENDPOINT + "/adapt", JOB, token=alice)[1]["remaining"], remaining)
            self.assertEqual(self.request(endpoint, PROFILE, token=alice)[0], 429)
            self.assertEqual(provider.call_count, 3)
        self.assertEqual(self.request(ENDPOINT, token=bruno, username="bruno")[1]["remaining"], 5)

    def test_draft_respects_member_write_lock_and_deletion_removes_its_quota(self):
        alice = self.register("alice")
        current = accounts.session(f"{accounts.COOKIE}={alice}")
        endpoint = ENDPOINT + "/draft"
        with patch("member_resume.gemini_json", return_value={"order": ["skills", "experience"]}) as provider:
            with accounts.member_write(current):
                self.assertEqual(self.request(endpoint, PROFILE, token=alice)[0], 409)
            provider.assert_not_called()
            status, draft = self.request(endpoint, PROFILE, token=alice)
            self.assertEqual((status, draft["remaining"]), (200, 4))
        quota_path = member_resume.quota_path("alice")
        self.assertIn(quota_path, self.blob.docs)
        self.assertEqual(self.request(ENDPOINT, {"text": draft["text"], "revision": None}, token=alice)[0], 200)
        self.assertEqual(self.request(ENDPOINT + "/pdf", token=alice)[0], 200)
        self.assertEqual(self.request("/api/account/delete", {"password": PASSWORD}, token=alice)[0], 200)
        self.assertNotIn(quota_path, self.blob.docs)
        self.assertNotIn(member_resume.path_for("alice", "resume-v1.json"), self.blob.docs)
        self.assertEqual(self.request(ENDPOINT + "/pdf", token=alice)[0], 401)

    def test_pdf_download_uses_only_the_authenticated_accounts_saved_resume(self):
        alice = self.register("alice")
        bruno = self.register("bruno")
        endpoint = ENDPOINT + "/pdf"
        self.assertEqual(self.request(endpoint)[0], 401)
        self.assertEqual(self.request(endpoint, token=alice)[0], 422)
        self.assertEqual(self.request(ENDPOINT, {"text": RESUME, "revision": None}, token=alice)[0], 200)
        self.assertEqual(self.request(ENDPOINT, {"text": BRUNO, "revision": None}, token=bruno, username="bruno")[0], 200)
        self.assertEqual(self.request(endpoint, token=bruno)[0], 403)
        for user, token, expected, forbidden in (("alice", alice, "Alice Exemplo", "Bruno Exemplo"),
                                                 ("bruno", bruno, "Bruno Exemplo", "Alice Exemplo")):
            status, pdf = self.request(endpoint + "?username=bruno", token=token, username=user)
            self.assertEqual(status, 200)
            text = PdfReader(io.BytesIO(pdf)).pages[0].extract_text()
            self.assertIn(expected, text)
            self.assertNotIn(forbidden, text)
        self.assertEqual(self.request(ENDPOINT, token=alice)[1]["remaining"], 5)

    def test_cover_letter_uses_own_resume_and_shares_the_account_quota(self):
        alice = self.register("alice")
        bruno = self.register("bruno")
        endpoint = ENDPOINT + "/letter"
        self.assertEqual(self.request(endpoint, JOB)[0], 401)
        self.assertEqual(self.request(endpoint, JOB, token=bruno)[0], 403)
        self.assertEqual(self.request(endpoint, JOB, token=alice, headers={"Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(self.request(endpoint, JOB, token=alice)[0], 422)
        self.assertEqual(self.request(ENDPOINT, {"text": RESUME + "\nalice@example.test", "revision": None}, token=alice)[0], 200)
        self.assertEqual(self.request(ENDPOINT, {"text": BRUNO, "revision": None}, token=bruno, username="bruno")[0], 200)
        with patch("resume.gemini_json", return_value={"evidence": [1]}) as provider:
            status, letter = self.request(endpoint, {**JOB, "text": BRUNO, "username": "bruno"}, token=alice)
            self.assertEqual((status, letter["remaining"]), (200, 4))
            self.assertIn(JOB["job"]["title"], letter["text"])
            self.assertIn(JOB["job"]["company"], letter["text"])
            self.assertIn(RESUME.splitlines()[1], letter["text"])
            context = provider.call_args.args[2]
            self.assertNotIn("alice@example.test", str(context))
            self.assertNotIn("contabilidade", letter["text"].lower())
            self.assertNotIn("Bruno", str(context))
            self.assertEqual(context["vaga"]["description"], JOB["job"]["description"])
        with patch("resume.gemini_json", return_value={"evidence": [500], "text": "Emprego inventado"}):
            status, failed = self.request(endpoint, JOB, token=alice)
            self.assertEqual((status, failed["remaining"]), (502, 3))
            self.assertNotIn("inventado", failed["error"])
        with patch("member_resume.gemini_json", return_value={"text": ADAPTED}):
            for remaining in (2, 1, 0):
                self.assertEqual(self.request(ENDPOINT + "/adapt", JOB, token=alice)[1]["remaining"], remaining)
        with patch("resume.gemini_json") as provider:
            self.assertEqual(self.request(endpoint, JOB, token=alice)[0], 429)
            provider.assert_not_called()
        self.assertEqual(self.request(ENDPOINT, token=bruno, username="bruno")[1]["remaining"], 5)
        self.assertEqual(self.request(ENDPOINT, token=alice)[1]["text"], RESUME + "\nalice@example.test")

        reviewed = {"text": letter["text"] + "\n\nCarta revisada por Alice."}
        self.assertEqual(self.request(endpoint + "/pdf", reviewed)[0], 401)
        self.assertEqual(self.request(endpoint + "/pdf", reviewed, token=bruno)[0], 403)
        status, pdf = self.request(endpoint + "/pdf", reviewed, token=alice)
        self.assertEqual(status, 200)
        self.assertIn("Carta revisada por Alice.", PdfReader(io.BytesIO(pdf)).pages[0].extract_text())
        self.assertEqual(self.request(ENDPOINT, token=alice)[1]["remaining"], 0)

    def test_cover_letter_signature_prefers_resume_name_with_account_fallback(self):
        alice = self.register("alice")
        revision = None
        for header, signature in (("Nome: Ana Júlia D’Ávila", "Ana Júlia D’Ávila"),
                                  ("MARIA da Silva", "MARIA da Silva"),
                                  ("Analista de Dados", "alice"),
                                  ("CURRÍCULO PROFISSIONAL", "alice")):
            with self.subTest(header=header):
                status, saved = self.request(ENDPOINT, {
                    "text": header + "\nExperiência com relatórios e planilhas.",
                    "revision": revision,
                }, token=alice)
                self.assertEqual(status, 200)
                revision = saved["revision"]
                with patch("resume.gemini_json", return_value={"evidence": []}) as provider:
                    status, letter = self.request(ENDPOINT + "/letter", JOB, token=alice)
                self.assertEqual(status, 200)
                self.assertTrue(letter["text"].endswith("\nAtenciosamente,\n" + signature))
                self.assertNotIn(signature, str(provider.call_args.args[2]["curriculo"]))

    def test_owner_cover_letter_is_private_and_not_limited_by_the_member_quota(self):
        endpoint = "/api/resume/letter"
        alice = self.register("alice")
        headers = {"Authorization": "Basic " + base64.b64encode(b"jefferson:test-owner").decode()}
        self.assertEqual(self.request(endpoint, JOB, token=alice)[0], 401)
        with patch("resume.gemini_json", return_value={"evidence": [1]}) as provider, patch("member_resume.quota") as quota:
            for _ in range(6):
                status, letter = self.request(endpoint, JOB, headers=headers)
                self.assertEqual(status, 200)
                self.assertNotIn("remaining", letter)
            self.assertEqual(provider.call_count, 6)
            self.assertIn("Jerfferson", letter["text"])
            self.assertNotIn("Jerfferson", str(provider.call_args.args[2]))
            payload = {"text": letter["text"]}
            self.assertEqual(self.request(endpoint + "/pdf", payload, token=alice)[0], 401)
            self.assertEqual(self.request(endpoint + "/pdf", payload, headers=headers)[0], 200)
            quota.assert_not_called()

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

    def test_saved_pdf_wraps_long_lines_and_paginates_without_dropping_content(self):
        alice = self.register("alice")
        resume = "Alice Exemplo\n" + "Longa experiência em operações. " * 110 + "FIM DA LINHA LONGA\n"
        resume += "\n".join(f"Atividade {index}" for index in range(410))
        self.assertEqual(self.request(ENDPOINT, {"text": resume, "revision": None}, token=alice)[0], 200)
        status, pdf = self.request(ENDPOINT + "/pdf", token=alice)
        self.assertEqual(status, 200)
        pages = PdfReader(io.BytesIO(pdf)).pages
        self.assertGreater(len(pages), 1)
        text = " ".join(" ".join(page.extract_text().split()) for page in pages)
        self.assertIn("FIM DA LINHA LONGA", text)
        self.assertIn("Atividade 409", text)
        self.assertEqual(text.count("Longa experiência em operações."), 110)
