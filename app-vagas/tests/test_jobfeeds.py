import base64
import io
import json
import os
import threading
import unittest
from datetime import date, datetime
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlsplit

import jobfeeds
from server import Handler

RAW = {"id": 123, "url": "https://remotive.com/remote-jobs/data/123", "company_name": "Exemplo",
       "title": "Junior Data Analyst", "candidate_required_location": "Worldwide", "publication_date": "2026-12-09T10:00:00"}
GUPY_SOURCE = "Gupy · logística"
SMART_SOURCE = "SmartRecruiters · Expeditors"
GUPY_ROW = {"id": 17, "name": "Assistente de Logística", "careerPageName": "Empresa teste",
            "jobUrl": "https://empresa.gupy.io/job/abc", "city": "Curitiba", "state": "Paraná",
            "workplaceType": "on-site", "publishedDate": "2026-12-09T10:00:00Z",
            "applicationDeadline": "2099-12-31T00:00:00Z"}
SMART_ROW = {"id": "744000166429984", "name": "Estágio | DBO", "releasedDate": "2026-12-10T12:01:59.918Z",
             "company": {"identifier": "Expeditors", "name": "Expeditors"},
             "location": {"city": "Porto Alegre", "region": "RS", "country": "br", "remote": False, "hybrid": True},
             "function": {"id": "supply_chain"}}


class FeedTest(unittest.TestCase):
    def setUp(self):
        jobfeeds._cache.clear()

    def test_brazil_global_and_latam_not_us_only_or_unknown(self):
        for location in ("Brazil", "Brasil", "LATAM, Europe", "Latin America", "Worldwide", "Anywhere", "South America"):
            self.assertIsNotNone(jobfeeds.normalize_job("Remotive", {**RAW, "candidate_required_location": location}))
        for location in ("USA", "Canada, USA timezones", "Europe", "", "Mexico", "EMEA"):
            self.assertIsNone(jobfeeds.normalize_job("Remotive", {**RAW, "candidate_required_location": location}))

    def test_blocks_metalfrio_and_senior_but_not_employment_mentions(self):
        for changed in ({"company_name": "Metalfrío Solutions"}, {"title": "Senior Data Analyst"}, {"url": "https://remotive.com/metalfrio/jobs/123"}):
            self.assertIsNone(jobfeeds.normalize_job("Remotive", {**RAW, **changed}))
        self.assertIsNotNone(jobfeeds.normalize_job("Remotive", {**RAW, "description": "Experience at Metalfrio"}))

    def test_maps_areas_without_marking_as_manually_verified(self):
        for title, area in (("Junior Data Analyst", "Dados e BI"), ("RPA Automation Analyst", "Automação e Processos"), ("Backend Developer", "Desenvolvimento"), ("SDK Engineer - Python", "Desenvolvimento"), ("Logistics Analyst", "Logística/Operações")):
            job = jobfeeds.normalize_job("Remotive", {**RAW, "title": title})
            self.assertEqual(job["area"], area)
            self.assertEqual(job["verifiedOn"], "")
            self.assertEqual(job["status"], "Nova")
            self.assertEqual(job["source"], "Remotive")
        self.assertIsNone(jobfeeds.normalize_job("Remotive", {**RAW, "title": "Accountant"}))

    def test_jobicy_mapping_expiry_and_explicit_seniority(self):
        row = {"id": 3, "url": "https://jobicy.com/jobs/3-example", "companyName": "Exemplo", "jobTitle": "Junior QA Engineer", "jobGeo": "Brazil", "pubDate": "2026-12-09 12:00:00", "jobLevelSlugs": ["junior"]}
        self.assertEqual(jobfeeds.normalize_job("Jobicy", row)["source"], "Jobicy")
        self.assertIsNone(jobfeeds.normalize_job("Jobicy", {**row, "expiryDate": "2000-01-01"}))
        self.assertIsNone(jobfeeds.normalize_job("Jobicy", {**row, "jobLevelSlugs": ["senior"]}))

    def test_general_catalogue_accepts_other_areas_and_levels_without_broadening_personal_selection(self):
        row = {**RAW, "title": "Platform Engineer", "category": "Software Development"}
        self.assertEqual(jobfeeds.normalize_job("Remotive", row, catalog=True)["area"], "Desenvolvimento")

        self.assertIsNone(jobfeeds.normalize_job("Remotive", row))
        self.assertEqual(jobfeeds.catalog_area_for("UX Designer", "Software Development"), "Design")
        for title, area in (("Senior Marketing Manager", "Marketing e Comunicação"), ("Account Executive", "Vendas e Comercial"), ("Customer Support", "Atendimento e Suporte"), ("UX Designer", "Design"), ("Accountant", "Finanças e Administração"), ("Talent Recruiter", "Recursos Humanos"), ("Research Scientist", "Outras áreas")):
            row = {**RAW, "title": title}
            self.assertIsNone(jobfeeds.normalize_job("Remotive", row))
            self.assertEqual(jobfeeds.normalize_job("Remotive", row, catalog=True)["area"], area)
        for change in ({"candidate_required_location": "USA"}, {"expiryDate": "2000-01-01", "url": "javascript:alert(1)"}):
            self.assertIsNone(jobfeeds.normalize_job("Remotive", {**RAW, **change}, catalog=True))

    def test_catalog_keeps_timestamp_without_changing_publication_day(self):
        gupy = jobfeeds.normalize_brazilian_job(GUPY_SOURCE, {**GUPY_ROW, "publishedDate": "2026-12-09T23:50:00-03:00"})
        self.assertEqual(gupy["publishedOn"], "2026-12-09")
        self.assertEqual(gupy["publishedAt"], "2026-12-10T02:50:00.000+00:00")
        smart = jobfeeds.normalize_brazilian_job(SMART_SOURCE, SMART_ROW)
        self.assertEqual(smart["publishedAt"], "2026-12-10T12:01:59.918+00:00")
        self.assertNotIn("publishedAt", jobfeeds.normalize_brazilian_job(GUPY_SOURCE, {**GUPY_ROW, "publishedDate": "2026-12-09"}))
        self.assertNotIn("publishedAt", jobfeeds.normalize_job("Remotive", RAW))
        self.assertEqual(jobfeeds.normalize_job("Remotive", RAW, catalog=True)["publishedAt"], "2026-12-09T10:00:00.000+00:00")

    @patch("jobfeeds.CATALOG_SOURCES", {})
    def test_profile_and_catalogue_share_one_upstream_cache_and_hide_internal_classification(self):
        rows = {"jobs": [RAW, {**RAW, "id": 456, "title": "Senior Marketing Manager", "url": "https://remotive.com/remote-jobs/456"},
                         {**RAW, "id": 789, "company_name": "Metalfrío", "url": "https://remotive.com/remote-jobs/789"}]}
        def upstream(request, **kwargs):
            return io.BytesIO(json.dumps(rows if "remotive" in request.full_url else {"jobs": []}).encode())
        with patch("jobfeeds.urlopen", side_effect=upstream) as provider:
            profile = jobfeeds.discover_jobs()
            catalog = jobfeeds.discover_jobs(catalog=True)
        self.assertEqual(provider.call_count, 2)
        self.assertEqual([job["id"] for job in profile["jobs"]], ["feed-remotive-123"])
        self.assertEqual([job["id"] for job in catalog["jobs"]], ["feed-remotive-123", "feed-remotive-456", "feed-remotive-789"])
        self.assertNotIn("_profileEligible", json.dumps(catalog))

    @patch("jobfeeds.CATALOG_SOURCES", {})
    def test_bad_level_row_does_not_discard_valid_jobicy_rows_in_either_view(self):
        row = {"id": 71, "url": "https://jobicy.com/jobs/71", "jobTitle": "Data Analyst", "companyName": "Example", "jobGeo": "Anywhere", "jobLevelSlugs": ["junior"]}
        rows = {"jobs": [row, {**row, "id": 72, "jobLevelSlugs": 123}]}
        def upstream(request, **kwargs):
            return io.BytesIO(json.dumps(rows if "jobicy" in request.full_url else {"jobs": []}).encode())
        with patch("jobfeeds.urlopen", side_effect=upstream):
            for catalog in (False, True):
                result = jobfeeds.discover_jobs(catalog=catalog)
                self.assertTrue(all(source["ok"] for source in result["sources"]))
                self.assertEqual([job["id"] for job in result["jobs"]], ["feed-jobicy-71"])

    def test_unsafe_urls_missing_fields_and_html_are_not_trusted(self):
        for url in ("javascript:alert(1)", "https://user:pass@remotive.com/123", "https://evil.example/123", "http://remotive.com/123"):
            self.assertIsNone(jobfeeds.normalize_job("Remotive", {**RAW, "url": url}))
        self.assertIsNone(jobfeeds.normalize_job("Remotive", {**RAW, "company_name": ""}))
        self.assertEqual(jobfeeds.normalize_job("Remotive", {**RAW, "company_name": "<b>Empresa &amp; Cia</b>"})["company"], "Empresa & Cia")

    def test_request_is_bounded_fixed_and_does_not_send_user_data(self):
        with patch("jobfeeds.urlopen", return_value=io.BytesIO(json.dumps({"jobs": [None, {}, RAW]}).encode())) as upstream:
            self.assertEqual(len(jobfeeds.fetch_source("Remotive")), 1)
        request = upstream.call_args.args[0]
        self.assertEqual(request.full_url, jobfeeds.SOURCES["Remotive"])
        self.assertIsNone(request.data)
        self.assertNotIn("Authorization", request.headers)
        self.assertEqual(upstream.call_args.kwargs["timeout"], 10)
        with patch("jobfeeds.MAX_BYTES", 10), patch("jobfeeds.urlopen", return_value=io.BytesIO(b"x"*11)):
            with self.assertRaises(ValueError):
                jobfeeds.fetch_source("Jobicy")

    @patch("jobfeeds.CATALOG_SOURCES", {})
    def test_cache_six_hours_and_partial_failure_keep_successful_source(self):
        def fetched(name):
            if name == "Jobicy":
                raise OSError("upstream private details")
            return [jobfeeds.normalize_job("Remotive", RAW)]
        with patch("jobfeeds.fetch_source", side_effect=fetched) as upstream:
            first = jobfeeds.discover_jobs()
            second = jobfeeds.discover_jobs()
        self.assertEqual(len(first["jobs"]), 1)
        self.assertEqual(len(second["jobs"]), 1)
        self.assertEqual(upstream.call_count, 2)
        self.assertTrue(second["sources"][0]["cached"])
        self.assertFalse(second["sources"][1]["ok"])
        self.assertNotIn("private details", json.dumps(second))
        self.assertEqual(second["refreshAfterSeconds"], 21600)

    @patch("jobfeeds.CATALOG_SOURCES", {})
    def test_total_failure_is_distinct_from_success_with_zero_matches(self):
        with patch("jobfeeds.fetch_source", side_effect=OSError("offline")):
            self.assertFalse(any(s["ok"] for s in jobfeeds.discover_jobs()["sources"]))
        jobfeeds._cache.clear()
        with patch("jobfeeds.fetch_source", return_value=[]):
            result = jobfeeds.discover_jobs()
            self.assertTrue(all(s["ok"] for s in result["sources"]))
            self.assertEqual(result["jobs"], [])

    def test_concurrent_requests_share_success_and_expire_after_six_hours(self):
        with patch("jobfeeds.time.time", return_value=1000), patch("jobfeeds.fetch_source", return_value=[]) as upstream:
            with ThreadPoolExecutor(max_workers=4) as callers:
                results = list(callers.map(lambda _: jobfeeds.source_result("Remotive"), range(4)))
            upstream.assert_called_once_with("Remotive")
            self.assertEqual(sum(not result["cached"] for result in results), 1)
            self.assertEqual(len({result["checkedAt"] for result in results}), 1)
        with patch("jobfeeds.time.time", return_value=1000 + jobfeeds.CACHE_SECONDS), patch("jobfeeds.fetch_source", return_value=[]) as upstream:
            self.assertFalse(jobfeeds.source_result("Remotive")["cached"])
            upstream.assert_called_once()

    def test_failed_source_can_retry_after_short_cooldown(self):
        with patch("jobfeeds.time.time", return_value=1000), patch("jobfeeds.fetch_source", side_effect=OSError("offline")):
            self.assertFalse(jobfeeds.source_result("Jobicy")["ok"])
        with patch("jobfeeds.time.time", return_value=1060), patch("jobfeeds.fetch_source", return_value=[]) as upstream:
            self.assertTrue(jobfeeds.source_result("Jobicy")["ok"])
            upstream.assert_called_once()


class BrazilianCatalogTest(unittest.TestCase):
    def setUp(self):
        jobfeeds._cache.clear()

    def test_gupy_epoch_deadline_placeholders_do_not_hide_listings(self):
        for placeholder in ("1969-12-31T21:00:00.000Z", "1970-01-01T00:00:00.000Z"):
            row = {**GUPY_ROW, "applicationDeadline": placeholder}
            job = jobfeeds.normalize_brazilian_job(GUPY_SOURCE, row)
            self.assertEqual(job["deadline"], "")
            self.assertEqual(job["publishedOn"], "2026-12-09")

    def test_gupy_expansion_retains_national_search_and_targets_sp_state_and_cities(self):
        def query(source):
            return parse_qs(urlsplit(jobfeeds.CATALOG_SOURCES[source]).query)

        self.assertEqual(query(GUPY_SOURCE), {"jobName": ["logística"], "limit": ["90"]})
        self.assertEqual(query("Gupy · São Paulo (capital) · design"), {
            "jobName": ["design"], "city": ["São Paulo"], "state": ["São Paulo"], "limit": ["35"],
        })
        self.assertEqual(query("Gupy · Estado de SP"), {"state": ["São Paulo"], "limit": ["100"]})
        self.assertEqual(query("Gupy · Guarulhos (SP)"), {
            "city": ["Guarulhos"], "state": ["São Paulo"], "limit": ["40"],
        })

    def test_gupy_fetch_keeps_rows_beyond_previous_50_result_cap(self):
        rows = [{**GUPY_ROW, "id": i} for i in range(1, 121)]
        with patch("jobfeeds.urlopen", return_value=io.BytesIO(json.dumps({"data": rows}).encode())) as fetch:
            jobs = jobfeeds.fetch_source("Gupy · Estado de SP")
        self.assertEqual(len(jobs), 100)
        self.assertEqual(jobs[-1]["id"], "feed-gupy-100")
        self.assertEqual(fetch.call_args.kwargs["timeout"], jobfeeds.CATALOG_SOURCE_TIMEOUT)

    def test_catalog_count_and_byte_caps_keep_rows_from_trailing_sources(self):
        def result(source):
            return {"name": source, "ok": True, "checkedAt": "2026-12-10T12:00:00Z", "jobs": [
                {"id": f"{source}-{i}", "location": "São Paulo", "_profileEligible": True} for i in range(3)
            ]}

        def size(payload):
            return len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))

        with patch("jobfeeds.CATALOG_SOURCES", {SMART_SOURCE: ""}), patch("jobfeeds.source_result", side_effect=result):
            with patch("jobfeeds.CATALOG_MAX_JOBS", 3):
                by_count = jobfeeds.discover_jobs(catalog=True)
            byte_cap = size(by_count) + 2
            with patch("jobfeeds.CATALOG_MAX_RESPONSE_BYTES", byte_cap):
                by_size = jobfeeds.discover_jobs(catalog=True)
        self.assertEqual([job["id"] for job in by_count["jobs"]], ["Remotive-0", "Jobicy-0", f"{SMART_SOURCE}-0"])
        self.assertEqual(by_size["jobs"], by_count["jobs"])
        self.assertLessEqual(size(by_size), byte_cap)

    def test_public_only_partial_outage_and_duplicate_search_results(self):
        sources = (GUPY_SOURCE, "Gupy · operações", SMART_SOURCE, "SmartRecruiters · BoschGroup")
        payloads = {
            jobfeeds.CATALOG_SOURCES[sources[0]]: ("data", [None, {**GUPY_ROW, "id": 18, "jobUrl": "https://evil.example"}, GUPY_ROW]),
            jobfeeds.CATALOG_SOURCES[sources[1]]: ("data", [GUPY_ROW]),
            jobfeeds.CATALOG_SOURCES[sources[2]]: ("content", [SMART_ROW]),
        }
        def upstream(request, **kwargs):
            url = request.full_url
            if url in jobfeeds.SOURCES.values():
                return io.BytesIO(b'{"jobs":[]}')
            if url not in payloads:
                raise OSError("offline")
            key, rows = payloads[url]
            return io.BytesIO(json.dumps({key: rows}).encode())
        endpoints = {key: jobfeeds.CATALOG_SOURCES[key] for key in sources}
        with patch("jobfeeds.CATALOG_SOURCES", endpoints), patch("jobfeeds.urlopen", side_effect=upstream) as fetch:
            self.assertEqual(jobfeeds.discover_jobs()["jobs"], [])
            self.assertEqual(fetch.call_count, 6)
            catalog = jobfeeds.discover_jobs(catalog=True)
            self.assertEqual(fetch.call_count, 6)
            self.assertEqual(jobfeeds.discover_jobs()["jobs"], [])
        self.assertEqual([source["name"] for source in catalog["sources"] if not source["ok"]], [sources[-1]])
        self.assertEqual([job["id"] for job in catalog["jobs"]], ["feed-gupy-17", "feed-smartrecruiters-744000166429984"])
        self.assertEqual([job["area"] for job in catalog["jobs"]], ["Logística/Operações"] * 2)
        self.assertEqual([job["modalities"] for job in catalog["jobs"]], [["Presencial"], ["Híbrido"]])
        self.assertEqual(catalog["jobs"][0]["deadline"], "2099-12-31")
        self.assertEqual(catalog["jobs"][0]["location"], "Curitiba, Paraná, Brasil")
        self.assertEqual(catalog["jobs"][1]["url"], "https://jobs.smartrecruiters.com/Expeditors/744000166429984")
        self.assertTrue(all(job["verifiedOn"] == "" for job in catalog["jobs"]))

    def test_profile_uses_brazilian_providers_filters_area_and_location_and_shares_catalog_cache(self):
        capital = {"city": "sao-paulo", "state": "sao-paulo"}
        gupy = [
            {**GUPY_ROW, **capital},
            {**GUPY_ROW, "id": 18, "name": "Analista de Dados", "workplaceType": "remote"},
            {**GUPY_ROW, "id": 19, "city": "Campinas", "state": "SP"},
            {**GUPY_ROW, "id": 20, "city": "São Paulo", "state": "PR"},
            {**GUPY_ROW, **capital, "id": 21, "name": "Analista Financeiro"},
            {**GUPY_ROW, **capital, "id": 22, "careerPageName": "Metalfrío"},
            {**GUPY_ROW, **capital, "id": 23, "name": "Analista de Dados Sênior"},
            {**GUPY_ROW, **capital, "id": 24, "jobUrl": "https://metalfrio.gupy.io/jobs/24"},
            {**GUPY_ROW, **capital, "id": 25, "name": "Diretora de Logística"},
            {**GUPY_ROW, **capital, "id": 26, "name": "Diretor de Logística"},
        ]
        smart = [{**SMART_ROW, "name": "Analista de Automação",
                  "location": {**SMART_ROW["location"], "city": "São Paulo", "region": "SP"}}]
        jobicy = [{"id": 71, "url": "https://jobicy.com/jobs/71", "jobTitle": "Software Developer",
                   "companyName": "Example", "jobGeo": "Anywhere"}]
        endpoints = {name: jobfeeds.CATALOG_SOURCES[name] for name in
                     (GUPY_SOURCE, "Gupy · São Paulo (capital) · logística", SMART_SOURCE, jobfeeds.PANDAPE_SOURCE)}
        responses = {**{url: {"data": gupy} for name, url in endpoints.items() if name.startswith("Gupy")},
                     endpoints[SMART_SOURCE]: {"content": smart},
                     jobfeeds.SOURCES["Remotive"]: {"jobs": [RAW]}, jobfeeds.SOURCES["Jobicy"]: {"jobs": jobicy}}

        def upstream(request, **kwargs):
            data = responses.get(request.full_url)
            return io.BytesIO(json.dumps(data).encode() if data else b'<div id="VacancyList"></div>')

        with patch("jobfeeds.CATALOG_SOURCES", endpoints), patch("jobfeeds.urlopen", side_effect=upstream) as fetch:
            profile = jobfeeds.discover_jobs()
            self.assertEqual(fetch.call_count, 5)
            catalog = jobfeeds.discover_jobs(catalog=True)
            self.assertEqual(fetch.call_count, 6)
        self.assertTrue(all(source["ok"] for source in profile["sources"]))
        self.assertNotIn(jobfeeds.PANDAPE_SOURCE, {source["name"] for source in profile["sources"]})
        self.assertCountEqual([job["id"] for job in profile["jobs"]],
                              ["feed-remotive-123", "feed-jobicy-71", "feed-gupy-17",
                               "feed-gupy-18", "feed-smartrecruiters-744000166429984"])
        self.assertEqual({job["area"] for job in profile["jobs"]}, jobfeeds.PROFILE_AREAS)
        self.assertEqual({job["modalities"][0] for job in profile["jobs"]}, {"Remoto", "Híbrido", "Presencial"})
        self.assertTrue(all(not ({"_profileEligible", "pcd", "publishedAt"} & job.keys()) for job in profile["jobs"]))
        self.assertEqual(sum(job["source"] == "Gupy" for job in catalog["jobs"]), len(gupy))

    def test_filters_non_brazilian_expired_and_talent_pool_rows(self):
        for change in ({"state": "Lisboa"}, {"state": ""},
                       {"type": "vacancy_type_talent_pool"},
                       {"jobUrl": "https://novostalentos_confidencial.gupy.io/jobs/17"}):
            self.assertIsNone(jobfeeds.normalize_brazilian_job(GUPY_SOURCE, {**GUPY_ROW, **change}))
        with self.assertRaises(ValueError):
            jobfeeds.normalize_brazilian_job(GUPY_SOURCE, {**GUPY_ROW, "applicationDeadline": "2000-01-01"})
        for change in ({"location": {**SMART_ROW["location"], "country": "us"}},
                       {"name": "Banco de Talentos"}):
            self.assertIsNone(jobfeeds.normalize_brazilian_job(SMART_SOURCE, {**SMART_ROW, **change}))

    def test_public_brazilian_sources_accept_metalfrio(self):
        gupy = {**GUPY_ROW, "careerPageName": "Metalfrío", "jobUrl": "https://metalfrio.gupy.io/jobs/17"}
        smart = {**SMART_ROW, "company": {**SMART_ROW["company"], "name": "Metalfrío"}}
        for source, row in ((GUPY_SOURCE, gupy), (SMART_SOURCE, smart)):
            self.assertEqual(jobfeeds.normalize_brazilian_job(source, row)["company"], "Metalfrío")

    def test_pandape_board_is_catalog_only_and_skips_talent_pools(self):
        def card(job_id, title, marker=""):
            return f'''<a class="card card-vacancy" href="/Detail/{job_id}">
              <h3>{title}</h3>{marker}<div><i class="icon icon-location-pin-1"></i></div>
              S&#xE3;o Paulo - SP <div><i class="icon icon-building-house"></i></div>H&#xED;brido
              <div class="vacancy-date font-sm">07 dez</div>
            </a>'''

        marker = '<div><i class="icon icon-sign-disable"></i></div>Pessoa com deficiência'
        html = ('<div id="VacancyList">' + card(123, "Analista de Estoque", marker)
                + card(124, "Banco de Talentos - PcD", marker) + card(125, "Auxiliar de Produção") + "</div>")
        sources = {jobfeeds.PANDAPE_SOURCE: jobfeeds.CATALOG_SOURCES[jobfeeds.PANDAPE_SOURCE]}

        def upstream(request, **kwargs):
            if request.full_url in sources.values():
                self.assertEqual(request.get_header("Accept"), "text/html")
                return io.BytesIO(html.encode())
            return io.BytesIO(b'{"jobs":[]}')

        with (patch("jobfeeds.CATALOG_SOURCES", sources), patch("jobfeeds.urlopen", side_effect=upstream) as fetch,
              patch("jobfeeds.datetime", wraps=datetime) as clock):
            clock.now.return_value = datetime(2026, 12, 10)
            self.assertEqual(jobfeeds.discover_jobs()["jobs"], [])
            self.assertEqual(fetch.call_count, 2)
            jobs = jobfeeds.discover_jobs(catalog=True)["jobs"]
            self.assertEqual(fetch.call_count, 3)
        self.assertEqual([j["pcd"] for j in jobs], [True, False])
        self.assertEqual(jobs[0]["location"], "São Paulo, SP, Brasil")
        self.assertEqual(jobs[0]["modalities"], ["Híbrido"])
        self.assertEqual(jobs[0]["url"], f"{jobfeeds.PANDAPE_BOARD}/Detail/123")
        self.assertEqual(jobs[0]["publishedOn"], "2026-12-07")

    def test_pcd_prefers_the_provider_flag_and_detects_explicit_vacancy_signals(self):
        for change in (
            {"disabilities": True}, {"name": "Auxiliar de Logística (PcD)"},
            {"name": "Auxiliar para Pessoas com Deficiência"},
            {"description": "<strong>Vaga afirmativa</strong> para pessoas com defici&ecirc;ncia."},
            {"description": "Esta oportunidade é também aberta a PCDs."},
            {"description": "As vagas estão abertas para pessoas com deficiência."},
            {"description": "Oportunidades exclusivas para PCD."},
        ):
            with self.subTest(change=change):
                self.assertIs(jobfeeds.normalize_brazilian_job(GUPY_SOURCE, {**GUPY_ROW, **change})["pcd"], True)
        for change in (
            {"disabilities": "false"}, {"name": "Técnico de PCP/PCD123"},
            {"name": "Auxiliar (não destinado a PcD)"},
            {"description": "Nossos valores incluem a inclusão de pessoas com deficiência."},
            {"description": "Acompanhar atendimentos a pessoas com deficiência."},
            {"description": "A vaga não é destinada a PCD."},
            {"description": "Estas vagas não estão abertas para pessoas com deficiência."},
        ):
            with self.subTest(change=change):
                self.assertIs(jobfeeds.normalize_brazilian_job(GUPY_SOURCE, {**GUPY_ROW, **change})["pcd"], False)
        self.assertIs(jobfeeds.normalize_brazilian_job(SMART_SOURCE, {**SMART_ROW, "name": "Conferente - PCD"})["pcd"], True)

    def test_pcd_title_distinguishes_candidates_from_service_recipients(self):
        for title in (
            "Cuidador de Pessoas com Deficiência",
            "Professor de educação especial para pessoas com deficiência",
            "Acompanhante de pessoa com deficiência",
            "Auxiliar para atendimento a pessoas com deficiência",
        ):
            with self.subTest(title=title):
                self.assertFalse(jobfeeds.pcd_listing(title))
        for title in (
            "Cuidador de Pessoas com Deficiência (PcD)",
            "Professor de educação especial - vaga exclusiva para pessoas com deficiência",
            "Vaga afirmativa para pessoas com deficiência: Professor de educação especial",
            "Auxiliar para pessoas com deficiência",
        ):
            with self.subTest(title=title):
                self.assertTrue(jobfeeds.pcd_listing(title))
        self.assertTrue(jobfeeds.pcd_listing("Cuidador de Pessoas com Deficiência",
                                             "Esta vaga é aberta para pessoas com deficiência."))

    def test_pcd_title_service_does_not_cross_separators(self):
        for separator in ("-", "–", "—", "|", ":", "/", ","):
            title = f"Professor de Matemática {separator} Exclusivo para Pessoas com Deficiência"
            with self.subTest(separator=separator):
                self.assertTrue(jobfeeds.pcd_listing(title))
                self.assertTrue(jobfeeds.pcd_listing(f"Professor de Matemática {separator} Para Pessoas com Deficiência"))
        for marker in ("Exclusivo", "Exclusiva", "Afirmativa", "Reservada"):
            with self.subTest(marker=marker):
                self.assertTrue(jobfeeds.pcd_listing(f"Professor de Matemática {marker} para Pessoas com Deficiência"))
        self.assertFalse(jobfeeds.pcd_listing("Cuidador de idosos e/ou de pessoas com deficiência"))

    def test_pcd_negation_applies_only_to_nearby_eligibility(self):
        for description in (
            "Não há vagas abertas para pessoas com deficiência nesta seleção.",
            "Nao temos neste momento vagas abertas para PCD.",
        ):
            with self.subTest(description=description):
                self.assertFalse(jobfeeds.pcd_listing("Auxiliar", description))
        self.assertFalse(jobfeeds.pcd_listing("Não há vagas abertas para pessoas com deficiência"))
        for description in (
            "Sem experiência, vaga aberta para PCD.",
            "Sem experiência vaga aberta para PCD.",
        ):
            with self.subTest(description=description):
                self.assertTrue(jobfeeds.pcd_listing("Auxiliar", description))
        for separator in ",;.:-|":
            with self.subTest(separator=separator):
                self.assertTrue(jobfeeds.pcd_listing(
                    "Auxiliar", f"Não exigimos experiência{separator} vaga aberta para PCD."
                ))
        self.assertTrue(jobfeeds.pcd_listing(
            "Auxiliar", "Não exigimos experiência. Vagas abertas para PCD."
        ))
        self.assertTrue(jobfeeds.pcd_listing(
            "Auxiliar", "Não há vagas abertas para PCD neste setor. Vagas abertas para PCD na filial."
        ))

    def test_pandape_day_and_month_dates_follow_the_board_across_years(self):
        latest = date(2027, 1, 8)
        parsed = []
        for label in ("5 jan", "30 dez", "30 jan", "13 out"):
            latest = jobfeeds.pandape_posted_on(label, latest)
            parsed.append(latest.isoformat())
        self.assertEqual(parsed, ["2027-01-05", "2026-12-30", "2026-01-30", "2025-10-13"])
        for label in ("", "31 fev", "05 xyz"):
            self.assertIsNone(jobfeeds.pandape_posted_on(label, latest))

    def test_classifies_dho_as_hr_without_matching_substrings(self):
        for title in ("Coordenador(a) Corporativo de DHO", "Analista de Desenvolvimento Humano e Organizacional"):
            self.assertEqual(jobfeeds.brazilian_area_for(title), "Recursos Humanos")
        self.assertEqual(jobfeeds.brazilian_area_for("Técnico DHOP"), "Outras áreas")

    def test_classifies_requested_areas(self):
        for title, area in (("Auxiliar de Expedição", "Logística/Operações"),
                            ("Assistente Administrativo", "Finanças e Administração"),
                            ("Analista Financeiro", "Finanças e Administração"),
                            ("Analista de Cobrança", "Finanças e Administração"),
                            ("Consultor Comercial", "Vendas e Comercial"),
                            ("Assistente de RH", "Recursos Humanos"),
                            ("Agente de Atendimento", "Atendimento e Suporte"),
                            ("Analista de Dados", "Dados e BI"), ("Analista de TI", "Desenvolvimento"),
                            ("Analista de Dados de TI", "Dados e BI"),
                            ("Operações Financeiras", "Finanças e Administração"),
                            ("Desenvolvedor de Sistemas Financeiros", "Desenvolvimento"),
                            ("Desenvolvedor Power BI", "Dados e BI"),
                            ("Programadora de Operações", "Logística/Operações"),
                            ("Programador de Transportes", "Logística/Operações"),
                            ("Programador(a) de Produção", "Logística/Operações"),
                            ("Programador de Manutenção", "Logística/Operações"),
                            ("Programador PCP", "Logística/Operações"),
                            ("Programador de Sistemas Financeiros", "Desenvolvimento"),
                            ("Programador Java", "Desenvolvimento"),
                            ("Programador C#", "Desenvolvimento"),
                            ("Programador .NET", "Desenvolvimento"),
                            ("Programador C++", "Desenvolvimento"),
                            ("Programador Node.js", "Desenvolvimento"),
                            ("Programador", "Outras áreas"),
                            ("Engenheira de Software Financeiro", "Desenvolvimento"),
                            ("Técnico de TI para Data Center", "Desenvolvimento"),
                            ("Operador de Data Center", "Outras áreas"),
                            ("Analista de Dados em Data Center", "Dados e BI")):
            self.assertEqual(jobfeeds.normalize_brazilian_job(GUPY_SOURCE, {**GUPY_ROW, "name": title})["area"], area)


class FeedApiTest(unittest.TestCase):
    def test_authentication_partial_success_total_failure_head_and_cross_site(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        auth = "Basic " + base64.b64encode(b"jefferson:test-password").decode()
        def request(headers=None, method="GET"):
            connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            connection.request(method, "/api/jobs?url=https://evil.example", headers=headers or {})
            response = connection.getresponse()
            result = response.status, dict(response.getheaders()), response.read()
            connection.close()
            return result
        try:
            with patch.dict(os.environ, {"APP_PASSWORD": "test-password"}), patch("server.discover_jobs") as provider:
                self.assertEqual(request()[0], 401)
                self.assertEqual(request({"Authorization": auth}, "HEAD")[0], 200)
                self.assertEqual(request({"Authorization": auth, "Sec-Fetch-Site": "cross-site"})[0], 403)
                provider.assert_not_called()
                provider.return_value = {"jobs": [], "sources": [{"name": "Remotive", "ok": True}, {"name": "Jobicy", "ok": False}]}
                status, headers, _ = request({"Authorization": auth})
                self.assertEqual(status, 200)
                self.assertEqual(headers["Cache-Control"], "no-store")
                provider.assert_called_once_with()
                provider.return_value = {"jobs": [], "sources": [{"name": "Remotive", "ok": False}]}
                self.assertEqual(request({"Authorization": auth})[0], 503)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
