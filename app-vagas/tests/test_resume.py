import base64
import io
import json
import os
import re
import threading
import unittest
import urllib.error
import zlib
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from unittest.mock import patch

import resume
from server import Handler

JOB = {"company": "Empresa exemplo", "title": "Analista de Dados Jr.", "area": "Dados e BI", "fit": "SQL e Power BI", "description": "Criar relatórios e indicadores."}
VALID = {"summary": "Profissional de dados com experiência comprovada em automação com Excel e VBA.", "skills": ["SQL", "Power BI"], "notes": ["Confira os requisitos de inglês."]}


def provider_response(value=VALID, finish="STOP"):
    return io.BytesIO(json.dumps({"candidates": [{"finishReason": finish, "content": {"parts": [{"text": json.dumps(value)}]}}]}).encode())


class ResumeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = resume.load_profile()

    def test_original_is_single_source_and_history_remains(self):
        result = resume.base_result(self.profile, JOB)
        self.assertIn(self.profile["name"], result["text"])
        for title in ["EXPERIÊNCIA PROFISSIONAL", "PROJETOS", "FORMAÇÃO", "CURSOS"]:
            self.assertIn(title, result["text"])
        self.assertIn("10/2023 – atual", result["text"])
        self.assertIn("SQL", self.profile["skills"])
        for skill in self.profile["skills"]:
            self.assertIn(skill, result["text"])

    def test_missing_key_fills_without_calling_provider(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}), patch("resume.urllib.request.urlopen") as provider:
            result = resume.generate_resume(self.profile, JOB)
        self.assertEqual(result["mode"], "fallback")
        self.assertIn("Analista de Dados Jr.", result["text"])
        provider.assert_not_called()

    def test_valid_provider_and_contact_minimization(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "unit-test-key"}), patch("resume.urllib.request.urlopen", return_value=provider_response()) as provider:
            result = resume.generate_resume(self.profile, JOB)
        self.assertEqual(result["mode"], "ai")
        self.assertIn(VALID["summary"], result["text"])
        request = provider.call_args.args[0]
        self.assertEqual(request.get_header("X-goog-api-key"), "unit-test-key")
        prompt = request.data.decode()
        self.assertNotIn("unit-test-key", prompt)
        self.assertNotIn(self.profile["name"], prompt)
        for contact in self.profile["contacts"][:3]:
            self.assertNotIn(contact, prompt)
        for contact in self.profile["contacts"][3:]:
            self.assertNotIn(contact, prompt)
        for lines in self.profile["sections"].values():
            for line in lines:
                if line.startswith("https://"):
                    self.assertNotIn(line, prompt)
        self.assertIn(self.profile["contacts"][2], result["text"])

    def test_unavailable_provider_never_returns_upstream_error(self):
        error = urllib.error.HTTPError("https://provider.invalid", 429, "private-provider-details", {}, None)
        with patch.dict(os.environ, {"GEMINI_API_KEY": "unit-test-key"}), patch("resume.urllib.request.urlopen", side_effect=error):
            result = resume.generate_resume(self.profile, JOB)
        self.assertEqual(result["mode"], "fallback")
        self.assertNotIn("private-provider-details", json.dumps(result))

    def test_invalid_json_incomplete_response_and_invented_skills_fall_back(self):
        values = [io.BytesIO(b"not json"), provider_response(finish="MAX_TOKENS"), provider_response({**VALID, "skills": ["FERRAMENTA INVENTADA"]}), provider_response({**VALID, "summary": "x" * 1601})]
        for response in values:
            with self.subTest(response=response), patch.dict(os.environ, {"GEMINI_API_KEY": "unit-test-key"}), patch("resume.urllib.request.urlopen", return_value=response):
                self.assertEqual(resume.generate_resume(self.profile, JOB)["mode"], "fallback")

    def test_job_limits_and_types(self):
        invalid = [[], {}, {"job": []}, {"job": {**JOB, "title": ""}}, {"job": {**JOB, "description": "x" * 12001}}, {"job": {**JOB, "company": {"attack": True}}}, {"job": {**JOB, "fit": "bad\x00"}}]
        for value in invalid:
            with self.subTest(value=str(value)[:50]), self.assertRaises(ValueError):
                resume.validate_job(value)

    def test_only_expected_job_fields_reach_provider(self):
        job = resume.validate_job({"job": {**JOB, "notes": "private note", "message": "cover message"}})
        self.assertEqual(job, JOB)

    def test_owner_has_no_attempt_cap(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "unit-test-key"}), patch("resume.urllib.request.urlopen", side_effect=lambda *args, **kwargs: provider_response()) as provider:
            for _ in range(31):
                self.assertEqual(resume.generate_resume(self.profile, JOB)["mode"], "ai")
        self.assertEqual(provider.call_count, 31)

    def test_cover_letter_evidence_retains_short_skills_and_long_experience(self):
        experience = ("Automatizei a consolidação dos relatórios mensais de vendas para a equipe comercial "
                      "e documentei as validações do processo em conjunto com as filiais de todas as regiões "
                      "para assegurar a qualidade das informações e padronizar as entregas em cada fechamento "
                      "com acompanhamento dos indicadores durante as reuniões da diretoria e revisão das "
                      "divergências de faturamento com a equipe financeira.")
        profile = {"name": "Pessoa Exemplo", "sections": {
            "Conhecimentos Técnicos": ["SQL • Python • Power BI"],
            "Experiência Profissional": [experience, "contato@example.test"],
        }}
        self.assertGreater(len(experience), 320)
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}), patch("resume.gemini_json", return_value={"evidence": [1, 2, 3]}) as provider:
            letter = resume.generate_cover_letter(profile, JOB)["text"]
        evidence = list(provider.call_args.args[2]["curriculo"].values())
        self.assertEqual(evidence[:3], ["SQL", "Python", "Power BI"])
        self.assertEqual(" ".join(evidence[3:]), experience)
        self.assertIn("• SQL\n• Python\n• Power BI", letter)

    def test_cover_letter_does_not_detach_skills_from_learning_goals(self):
        profile = {"name": "Pessoa Exemplo", "sections": {
            "Resumo": [
                "Quero aprender: • Python • Docker",
                "Em curso: Kubernetes",
                "Pretendo aprender: • Terraform",
                "Meta: • AWS",
            ],
            "Conhecimentos Técnicos": ["SQL • Power BI"],
        }}
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}), patch("resume.gemini_json", return_value={"evidence": [1, 2]}) as provider:
            letter = resume.generate_cover_letter(profile, JOB)["text"]
        self.assertEqual(list(provider.call_args.args[2]["curriculo"].values()), ["SQL", "Power BI"])
        self.assertIn("• SQL\n• Power BI", letter)
        for technology in ("Python", "Docker", "Kubernetes", "Terraform", "AWS"):
            self.assertNotIn(technology, letter)

    def test_cover_letter_evidence_keeps_completed_machine_learning_work(self):
        experience = "Implantei modelos de aprendizado de máquina."
        self.assertEqual(resume.cover_letter_facts([experience]), [experience])

    def test_cover_letter_evidence_skips_only_the_in_progress_course(self):
        self.assertEqual(resume.cover_letter_facts([
            "CURSOS E IDIOMAS",
            "• Docker (em andamento)",
            "• SQL concluído em 2024",
            "• Inglês avançado",
        ]), ["SQL concluído em 2024", "Inglês avançado"])

    def test_busy_slot_fills_without_provider(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "unit-test-key"}), patch("resume.urllib.request.urlopen") as provider:
            with patch("resume.AI_SLOTS.acquire", return_value=False):
                self.assertEqual(resume.generate_resume(self.profile, JOB)["reason"], "busy")
        provider.assert_not_called()

    def test_pdf_contains_reviewed_text_not_original(self):
        pdf = resume.make_pdf("TEXTO REVISADO EXATO\n\nResumo revisto por mim com SQL e Power BI.\n<script>nao executar</script>")
        self.assertTrue(pdf.startswith(b"%PDF-"))
        self.assertTrue(pdf.rstrip().endswith(b"%%EOF"))
        streams = re.findall(rb"stream\r?\n(.*?)endstream", pdf, re.S)
        page_content = b"".join(zlib.decompress(base64.a85decode(s.strip(), adobe=True)) for s in streams)
        self.assertIn(b"TEXTO REVISADO EXATO", page_content)
        rendered_text = b"".join(re.findall(rb"\(([^()]*)\) Tj", page_content))
        self.assertIn(b"<script>nao executar</script>", rendered_text)

    def test_pdf_limits(self):
        for text in [None, "short", "x" * 24001, "x\n" * 401, "a" * 2501 + "\nresto", "bad\x00" + "x" * 40]:
            with self.subTest(length=len(text) if isinstance(text, str) else None), self.assertRaises(ValueError):
                resume.make_pdf(text)


class QuietHandler(Handler):
    def log_message(self, *args):
        pass


class HTTPTest(unittest.TestCase):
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

    def request(self, path, payload, headers=None):
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        connection.request("POST", path, payload if isinstance(payload, bytes) else json.dumps(payload), headers if headers is not None else {"Content-Type": "application/json", "X-Requested-With": "ProximoPasso"})
        response = connection.getresponse()
        result = response.status, dict(response.getheaders()), response.read()
        connection.close()
        return result

    def test_vercel_requires_app_password_before_serving_any_route(self):
        with patch.dict(os.environ, {"VERCEL": "1", "APP_PASSWORD": ""}):
            status, _, data = self.request("/api/resume", {"job": JOB})
            self.assertEqual(status, 503)
            self.assertIn("APP_PASSWORD", json.loads(data)["error"])
            connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
            connection.request("GET", "/painel")
            response = connection.getresponse()
            self.assertEqual(response.status, 503)
            response.read()
            connection.close()

    def test_password_protects_page_and_provider_without_affecting_local_mode(self):
        password = "test-only-password-acentuação"
        authorization = "Basic " + base64.b64encode(("jefferson:" + password).encode()).decode()
        headers = {"Content-Type": "application/json", "X-Requested-With": "ProximoPasso", "Authorization": authorization}
        with patch.dict(os.environ, {"VERCEL": "1", "APP_PASSWORD": password, "GEMINI_API_KEY": ""}), patch("resume.urllib.request.urlopen") as provider:
            for supplied in (None, "Basic wrong", "Basic não-ascii"):
                request_headers = dict(headers)
                if supplied is None:
                    request_headers.pop("Authorization")
                else:
                    request_headers["Authorization"] = supplied
                status, response_headers, _ = self.request("/api/resume", {"job": JOB}, request_headers)
                self.assertEqual(status, 401)
                self.assertIn("Basic", response_headers["WWW-Authenticate"])
                self.assertEqual(response_headers["Cache-Control"], "no-store")
            provider.assert_not_called()
            self.assertEqual(self.request("/api/resume/base", {"job": JOB}, headers)[0], 200)
            for method, auth, expected in (("GET", None, 401), ("GET", authorization, 200), ("HEAD", authorization, 200)):
                connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
                connection.request(method, "/painel", headers={"Authorization": auth} if auth else {})
                response = connection.getresponse()
                self.assertEqual(response.status, expected)
                data = response.read()
                if method == "HEAD":
                    self.assertEqual(data, b"")
                connection.close()

    def test_base_and_missing_key_api(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            for path, mode in [("/api/resume/base", "base"), ("/api/resume", "fallback")]:
                status, headers, raw = self.request(path, {"job": JOB})
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(raw)["mode"], mode)
                self.assertEqual(headers["Cache-Control"], "no-store")

    def test_bad_request_and_csrf_boundaries(self):
        self.assertEqual(self.request("/api/resume", {"job": JOB}, {"Content-Type": "application/json"})[0], 403)
        self.assertEqual(self.request("/api/resume", {"job": JOB}, {"Content-Type": "text/plain", "X-Requested-With": "ProximoPasso"})[0], 415)
        self.assertEqual(self.request("/api/resume", b"{")[0], 400)
        self.assertEqual(self.request("/api/resume", b"x" * 100001)[0], 413)
        self.assertEqual(self.request("/api/resume", {"job": {**JOB, "description": "x" * 12001}})[0], 400)
        self.assertEqual(self.request("/api/unknown", {})[0], 404)

    def test_pdf_download_api(self):
        status, headers, data = self.request("/api/resume/pdf", {"text": "Meu texto revisado do currículo para uma vaga de dados."})
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/pdf")
        self.assertIn("attachment", headers["Content-Disposition"])
        self.assertTrue(data.startswith(b"%PDF-"))


if __name__ == "__main__":
    unittest.main()
