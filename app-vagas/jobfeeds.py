"""Bounded, read-only discovery from public job feeds and career pages."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from html import unescape
from itertools import zip_longest
import json
import re
import threading
import time
import unicodedata
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

SOURCES = {
    "Remotive": "https://remotive.com/api/remote-jobs?limit=250",
    "Jobicy": "https://jobicy.com/api/jobs?count=100&geo=brazil,latam,anywhere",
}
GUPY_TERMS = ("logística", "operações", "administrativo", "comercial", "financeiro",
              "recursos humanos", "atendimento", "dados", "desenvolvedor", "marketing", "design", "automação")
SP_CITIES = ("Guarulhos", "Osasco", "Barueri", "Santo André", "São Bernardo do Campo", "Campinas", "Jundiaí")
GUPY_ENDPOINT = "https://portal.gupy.io/api/job-search/jobs?"
SP_STATE = {"state": "São Paulo"}
PANDAPE_SOURCE = "Pandapé · Metalfrio"
PANDAPE_BOARD = "https://metalfriosolutions.pandape.infojobs.com.br"
PANDAPE_MONTHS = {name: i for i, name in enumerate("jan fev mar abr mai jun jul ago set out nov dez".split(), 1)}
CATALOG_SOURCES = {
    **{
        f"Gupy · {term}": GUPY_ENDPOINT + urlencode({"jobName": term, "limit": 90})
        for term in GUPY_TERMS
    },
    **{
        f"Gupy · São Paulo (capital) · {term}": GUPY_ENDPOINT + urlencode({
            **SP_STATE, "city": "São Paulo", "jobName": term, "limit": 35,
        })
        for term in GUPY_TERMS
    },
    **{
        f"Gupy · {city} (SP)": GUPY_ENDPOINT + urlencode({**SP_STATE, "city": city, "limit": 40})
        for city in SP_CITIES
    },
    "Gupy · Estado de SP": GUPY_ENDPOINT + urlencode({**SP_STATE, "limit": 100}),
    "Gupy · Estado de SP · logística": GUPY_ENDPOINT + urlencode({**SP_STATE, "jobName": "logística", "limit": 35}),
    **{
        f"SmartRecruiters · {board}": f"https://api.smartrecruiters.com/v1/companies/{board}/postings?country=br&limit=100"
        for board in ("LouisDreyfusCompany", "BoschGroup", "Expeditors", "SyngentaGroup", "Eurofins",
                      "SGS", "Coface", "SikaAG", "QIMA", "Continental")
    },
    PANDAPE_SOURCE: PANDAPE_BOARD + "/",
    PANDAPE_SOURCE + " · 2": PANDAPE_BOARD + "/?pageNumber=2",
}
BRAZILIAN_STATES = set((
    "ac acre al alagoas ap amapa am amazonas ba bahia ce ceara df distrito-federal "
    "es espirito-santo go goias ma maranhao mt mato-grosso ms mato-grosso-do-sul mg minas-gerais "
    "pa para pb paraiba pr parana pe pernambuco pi piaui rj rio-de-janeiro rn rio-grande-do-norte "
    "rs rio-grande-do-sul ro rondonia rr roraima sc santa-catarina sp sao-paulo se sergipe to tocantins"
).split())
PROFILE_AREAS = {"Dados e BI", "Automação e Processos", "Desenvolvimento", "Logística/Operações"}
SENIOR_TITLE = re.compile(r"\b(senior|sr|lead|staff|principal|director|diretora?|manager|gerente|head)\b")
CACHE_SECONDS = 6 * 60 * 60  # Remotive recommends at most four requests/day.
MAX_BYTES = 5_000_000
CATALOG_WORKERS = 16
CATALOG_SOURCE_TIMEOUT = 6
CATALOG_MAX_JOBS = 5_000
CATALOG_MAX_RESPONSE_BYTES = 4_000_000
_cache = {}
_locks = {source: threading.Lock() for source in (*SOURCES, *CATALOG_SOURCES)}


def normalized(value):
    return "".join(c for c in unicodedata.normalize("NFKD", str(value or "")) if not unicodedata.combining(c)).lower()


def text(value, limit=200):
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]*>", " ", str(value or "")))).strip()[:limit]


def eligible_location(location):
    # A remote job is not necessarily open to residents of Brazil.
    return bool(re.search(r"\b(brazil|brasil|worldwide|anywhere|global|latam|latin america|south america)\b", normalized(location)))


def eligible_profile_role(company, title, url):
    return ("metalfrio" not in normalized(" ".join((company, title, url)))
            and not SENIOR_TITLE.search(normalized(title)))


def eligible_brazilian_profile(job):
    if job["area"] not in PROFILE_AREAS or not eligible_profile_role(job["company"], job["title"], job["url"]):
        return False
    if "Remoto" in job["modalities"]:
        return True
    return bool(re.fullmatch(r"sao[ -]paulo, (?:sp|sao[ -]paulo), brasil", normalized(job["location"])))


def area_for(title):
    title = normalized(title)
    if re.search(r"\b(data|dados|analytics|bi|business intelligence|power bi)\b", title):
        return "Dados e BI"
    if re.search(r"\b(automation|automacao|processos|process|rpa)\b", title):
        return "Automação e Processos"
    if re.search(r"\b(developer|desenvolvedor|desenvolvedora|software|frontend|backend|full.?stack|programador|qa|sdk)\b", title):
        return "Desenvolvimento"
    if re.search(r"\b(logistics|logistica|operations analyst|analista de operacoes|supply chain)\b", title):
        return "Logística/Operações"
    return None


def catalog_area_for(title, category=""):
    area = area_for(title)
    if area:
        return area
    value = normalized(f"{title} {category}")
    for pattern, label in (
        (r"marketing|communication|comunicacao|\bseo\b|content|conteudo", "Marketing e Comunicação"),
        (r"sales|vendas|comercial|account executive|business development", "Vendas e Comercial"),
        (r"support|suporte|customer|atendimento|success", "Atendimento e Suporte"),
        (r"design|\bux\b|\bui\b", "Design"),
        (r"finance|financ|accounting|accountant|contabil|administr|legal", "Finanças e Administração"),
        (r"human resources|recursos humanos|recruit|talent|people|\bhr\b", "Recursos Humanos"),
    ):
        if re.search(pattern, value):
            return label
    return area_for(category) or "Outras áreas"


def brazilian_area_for(title, function=""):
    value = normalized(title)
    role = re.sub(r"\b(data[ -]?cent(?:er|re)s?|centros? de dados)\b", " ", value)
    if area_for(role) == "Dados e BI":
        return "Dados e BI"
    if re.search(r"\b(desenvolvedor(?:a|es|as)?|engenheir[oa] de software|developer|software engineer)\b", role):
        return "Desenvolvimento"
    programmer = r"\bprogramador(?:a|es|as)?\b(?:\s*\(a\))?"
    if re.search(programmer, role):
        if re.search(programmer + r"\s+(?:(?:de|da|do)\s+)?(?:transportes?|producao|manutencao|pcp|operacoes)\b", role):
            return "Logística/Operações"
        role = re.sub(programmer, " ", role)
        software_context = (r"\b(sistemas|aplicativos?|web|java|python|javascript|php|cobol)\b"
                            r"|(?<!\w)(?:c#|c\+\+|\.net|node\.js)(?![\w+#])")
        if area_for(role) == "Desenvolvimento" or re.search(software_context, role):
            return "Desenvolvimento"
    for pattern, area in (
        (r"\b(financ\w*|cobranca|faturamento|tesouraria|contas a (pagar|receber)|controladoria|fiscal)\b", "Finanças e Administração"),
        (r"\b(tecnologia da informacao|ti|infraestrutura de ti|devops|sistemas|ciberseguranca)\b", "Desenvolvimento"),
        (r"\b(logistic[ao]s?|operacoes|operacional|supply chain|estoque|estoquista|almoxarif\w*|armaz\w*|expedicao|fretes?|transportes?)\b", "Logística/Operações"),
        (r"\b(rh|dho|desenvolvimento humano e organizacional|departamento pessoal|gente e gestao|recrutamento)\b",
         "Recursos Humanos"),
    ):
        if re.search(pattern, value):
            return area
    area = catalog_area_for(role)
    if area != "Outras áreas":
        return area
    return {
        "supply_chain": "Logística/Operações", "distribution": "Logística/Operações",
        "information_technology": "Desenvolvimento", "human_resources": "Recursos Humanos",
        "administrative": "Finanças e Administração", "finance": "Finanças e Administração",
        "accounting_auditing": "Finanças e Administração", "sales": "Vendas e Comercial",
        "business_development": "Vendas e Comercial", "customer_service": "Atendimento e Suporte",
    }.get(function, area)


def job_dates(published, expires, *, ignore_epoch=False):
    def parse(value):
        return datetime.fromisoformat(str(value)[:10]).date().isoformat() if value else ""
    published, expires = parse(published), parse(expires)
    if ignore_epoch and expires <= "1970-01-01":
        expires = ""
    if expires and expires < datetime.now(timezone.utc).date().isoformat():
        raise ValueError("Prazo encerrado")
    return published, expires


def publication_timestamp(value):
    if not value or not re.match(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", str(value)):
        return ""
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return (parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat(timespec="milliseconds")
    except (ValueError, OverflowError):
        return ""


PCD_ACRONYM = r"\bpcds?\b"
PCD_PEOPLE = r"\bpessoas? com deficiencia\b"
PCD_AUDIENCE = rf"(?:{PCD_ACRONYM}|{PCD_PEOPLE})"
PCD_TITLE_EXCLUSION = re.compile(r"\b(?:exceto|nao (?:destinad[ao]s?|abert[ao]s?|indicad[ao]s?) (?:a|para))\s+" + PCD_AUDIENCE)
PCD_TITLE_SEPARATOR = re.compile(r"[-–—|:,();]|(?<=\s)/|/(?=\s)")
PCD_SERVICE = re.compile(
    r"\b(?:cuidador(?:a|es|as)?|atendimentos?|acompanhantes?|professor(?:a|es|as)?)\b.*"
    r"\b(?:a|de|para)\s+" + PCD_PEOPLE
)
PCD_TITLE_ELIGIBILITY = re.compile(r"\b(?:exclusiv[ao]|afirmativa|reservada)s?\s+para\s+" + PCD_AUDIENCE)
PCD_DESCRIPTION = re.compile(
    r"\b(?:vagas?|oportunidades?)\s+(?:(?:e|sao|esta|estao|tambem)\s+)*"
    r"(?:afirmativa|exclusiva|reservada|destinada|aberta)s?"
    r"\s+(?:a|para)\s+" + PCD_AUDIENCE
)
PCD_NEGATION = re.compile(r"\bnao(?!\s+(?:so|apenas)\b)\s+(?:\w+\s+){0,4}$")


def affirmative_pcd_match(value, matches):
    return any(not PCD_NEGATION.search(value[:match.start()]) for match in matches)


def pcd_title_segment(segment):
    eligibility = [
        *PCD_DESCRIPTION.finditer(segment), *PCD_TITLE_ELIGIBILITY.finditer(segment),
    ]
    if eligibility:
        return affirmative_pcd_match(segment, eligibility)
    return bool(re.search(PCD_ACRONYM, segment) or (
        re.search(PCD_PEOPLE, segment) and not PCD_SERVICE.search(segment)
    ))


def pcd_listing(title, description="", *, marked=False):
    if marked:
        return True
    title = normalized(title)
    if not PCD_TITLE_EXCLUSION.search(title) and any(map(pcd_title_segment, PCD_TITLE_SEPARATOR.split(title))):
        return True
    description = normalized(text(description, 20_000))
    return affirmative_pcd_match(description, PCD_DESCRIPTION.finditer(description))


def feed_job(source, job_id, company, title, url, location, modality, area, published, expires, fit, *, pcd=False,
             publication=None):
    job = {
        "id": f"feed-{source.lower()}-{job_id}", "company": company, "title": title,
        "url": url, "location": location, "modalities": [modality],
        "area": area, "status": "Nova", "notes": "", "message": "", "skills": [],
        "appliedAt": "", "updatedAt": "", "publishedOn": published, "deadline": expires,
        "verifiedOn": "", "publicationNote": f"Publicação informada por {source}",
        "featured": False, "source": source, "fit": fit, "pcd": pcd,
    }
    timestamp = publication_timestamp(publication)
    if timestamp:
        job["publishedAt"] = timestamp
    return job


def listing_url(url):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Link de vaga inválido")
    return parsed


def normalize_brazilian_job(source, raw):
    if not isinstance(raw, dict):
        return None
    provider, _, board = source.partition(" · ")
    job_id = str(raw.get("id") or "")
    if not re.fullmatch(r"[0-9]{1,30}", job_id):
        return None
    title = text(raw.get("name"))
    if provider == "Gupy":
        company = text(raw.get("careerPageName"), 150)
        city, state = text(raw.get("city")), text(raw.get("state"))
        modality = {"remote": "Remoto", "hybrid": "Híbrido", "on-site": "Presencial"}.get(raw.get("workplaceType"))
        # The public search does not return country; unlocated roles do not establish Brazil eligibility.
        if normalized(state).replace(" ", "-") not in BRAZILIAN_STATES or raw.get("type") == "vacancy_type_talent_pool":
            return None
        url = str(raw.get("jobUrl") or "")[:2000]
        parsed = listing_url(url)
        if (not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+gupy\.io", parsed.hostname)
                or not parsed.path.startswith(("/job/", "/jobs/"))):
            return None
        publication = raw.get("publishedDate")
        published, expires = job_dates(publication, raw.get("applicationDeadline"), ignore_epoch=True)
        area = brazilian_area_for(title)
    else:
        location = raw.get("location") or {}
        employer = raw.get("company") or {}
        if str(location.get("country", "")).lower() != "br" or str(employer.get("identifier", "")).lower() != board.lower():
            return None
        company = text(employer.get("name"), 150)
        city, state = text(location.get("city")), text(location.get("region"))
        modality = ("Remoto" if location.get("remote") is True else "Híbrido" if location.get("hybrid") is True
                    else "Presencial" if location.get("remote") is False and location.get("hybrid") is False else None)
        url = f"https://jobs.smartrecruiters.com/{board}/{job_id}"
        if re.search(r"banco de talento|talent pool", normalized(title)):
            return None
        publication = raw.get("releasedDate")
        published, expires = job_dates(publication, None)
        area = brazilian_area_for(title, (raw.get("function") or {}).get("id"))
    if not company or not title or not modality:
        return None
    location = ", ".join(part for part in (city, state, "Brasil") if part)
    return feed_job(provider, job_id, company, title, url, location, modality, area, published, expires,
                    f"Vaga do catálogo público de {provider}. Confira requisitos e disponibilidade no anúncio original.",
                    pcd=pcd_listing(title, raw.get("description"), marked=provider == "Gupy" and raw.get("disabilities") is True),
                    publication=publication)


def normalize_job(source, raw, *, catalog=False):
    if not isinstance(raw, dict):
        return None
    remotive = source == "Remotive"
    company = text(raw.get("company_name" if remotive else "companyName"), 150)
    title = text(raw.get("title" if remotive else "jobTitle"))
    location = text(raw.get("candidate_required_location" if remotive else "jobGeo"), 280)
    url = str(raw.get("url") or "")[:2000]
    source_host = "remotive.com" if remotive else "jobicy.com"
    # Only provider listing links, never credentials, scripts or arbitrary hosts.
    try:
        parsed = listing_url(url)
    except ValueError:
        return None
    if parsed.hostname != source_host:
        return None
    if not catalog and not eligible_profile_role(company, title, url):
        return None
    category = text(raw.get("category") if remotive else raw.get("jobIndustry"), 200)
    area = catalog_area_for(title, category) if catalog else area_for(title)
    if not company or not title or not raw.get("id") or not area or not eligible_location(location):
        return None
    levels = raw.get("jobLevelSlugs") or []
    if not isinstance(levels, list):
        return None
    if not catalog and not remotive and any(level in {"senior", "director"} for level in levels if isinstance(level, str)):
        return None
    publication = raw.get("publication_date" if remotive else "pubDate")
    try:
        published, expires = job_dates(publication, raw.get("expiryDate"))
    except ValueError:
        return None
    return feed_job(source, text(raw["id"], 60), company, title, url, f"Remoto · {location}", "Remoto",
                    area, published, expires,
                    f"Encontrada na API pública {source}. Confira idioma, nível, elegibilidade no Brasil e disponibilidade no anúncio; não é uma verificação manual."
                    + (" Catálogo geral, sem seleção por perfil." if catalog else ""),
                    pcd=catalog and pcd_listing(title, raw.get("description") if remotive else raw.get("jobDescription")),
                    publication=publication if catalog else None)


def pandape_posted_on(label, latest):
    match = re.fullmatch(r"(\d{1,2}) ([a-z]{3})", normalized(label))
    if not match or match[2] not in PANDAPE_MONTHS:
        return None
    month, day = PANDAPE_MONTHS[match[2]], int(match[1])
    year = latest.year - ((month, day) > (latest.month, latest.day))
    try:
        return date(year, month, day)
    except ValueError:
        return None


def pandape_jobs(raw):
    page = raw.decode("utf-8")
    if 'id="VacancyList"' not in page:
        raise ValueError("Quadro de vagas inválido")

    cards = re.finditer(r'<a\b(?=[^>]*\bclass="[^"]*\bcard-vacancy\b[^"]*")'
                        r'(?=[^>]*\bhref="/Detail/(\d{1,30})")[^>]*>(.*?)</a>', page, re.S)

    def field(pattern, card):
        match = re.search(pattern, card, re.S)
        return text(match[1]) if match else ""

    jobs = []
    latest = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    for match in cards:
        job_id, card = match.groups()
        # The board shows only day/month, in newest-first order.
        published = pandape_posted_on(field(r'<div\b[^>]*\bclass="[^"]*\bvacancy-date\b[^"]*"[^>]*>(.*?)</div>', card), latest)
        if published:
            latest = published
        title = field(r"<h3\b[^>]*>(.*?)</h3>", card)
        if not title or re.search(r"banco de talentos?|talent pool", normalized(title)):
            continue
        location = field(r'\bicon-location-pin-1"[^>]*></i>\s*</div>\s*([^<]+)', card)
        place = re.fullmatch(r"(.+) - ([A-Z]{2})", location)
        workplace = field(r'\bicon-(?:buildings|building-house)"[^>]*></i>\s*</div>\s*([^<]+)', card)
        modality = {"presencial": "Presencial", "hibrido": "Híbrido", "remoto": "Remoto",
                    "home office": "Remoto"}.get(normalized(workplace))
        if not place or place[2].lower() not in BRAZILIAN_STATES or not modality:
            continue
        jobs.append(feed_job("Pandapé", job_id, "Metalfrio Solutions", title, f"{PANDAPE_BOARD}/Detail/{job_id}",
                             f"{place[1]}, {place[2]}, Brasil", modality, brazilian_area_for(title),
                             published.isoformat() if published else "", "",
                             "Vaga no quadro oficial da Metalfrio. Confira a disponibilidade no anúncio original.",
                             pcd=pcd_listing(title, marked=bool(re.search(r'<i\b[^>]*\bclass="[^"]*\bicon-sign-disable\b', card)))))
        if len(jobs) >= 20:
            break
    return jobs


def fetch_source(source):
    brazilian = source in CATALOG_SOURCES
    pandape = source.startswith(PANDAPE_SOURCE)
    url = CATALOG_SOURCES[source] if brazilian else SOURCES[source]
    request = Request(url, headers={"Accept": "text/html" if pandape else "application/json",
                                    "User-Agent": "ProximoPasso/1.0 (job dashboard)"})
    with urlopen(request, timeout=CATALOG_SOURCE_TIMEOUT if brazilian else 10) as response:
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Feed excede o limite")
    if pandape:
        return pandape_jobs(raw)
    payload = json.loads(raw)
    rows_key = "data" if source.startswith("Gupy · ") else "content" if brazilian else "jobs"
    limit = {"data": 100, "content": 100, "jobs": 250}[rows_key]
    if not isinstance(payload, dict) or not isinstance(payload.get(rows_key), list):
        raise ValueError("Feed inválido")
    jobs = []
    for item in payload[rows_key][:limit]:
        try:
            job = normalize_brazilian_job(source, item) if brazilian else normalize_job(source, item, catalog=True)
            profile_eligible = bool(job and (eligible_brazilian_profile(job) if brazilian else normalize_job(source, item)))
        except (ValueError, TypeError, AttributeError):
            job = None  # An invalid row must not discard other results.
        if job:
            # Both views share one upstream fetch/cache, not twice the API traffic.
            job["_profileEligible"] = profile_eligible
            jobs.append(job)
    return jobs


def source_result(source):
    # Single-flight per source, including concurrent tabs on one warm instance.
    with _locks[source]:
        cached = _cache.get(source)
        ttl = CACHE_SECONDS if cached and cached[1]["ok"] else 60
        if cached and time.time() - cached[0] < ttl:
            return {**cached[1], "cached": True}
        try:
            jobs = fetch_source(source)
            result = {"name": source, "ok": True, "jobs": jobs, "cached": False,
                      "checkedAt": datetime.now(timezone.utc).isoformat()}
        except (OSError, ValueError, TypeError):
            # Existing browser data is never used here or sent to a provider.
            result = {"name": source, "ok": False, "jobs": [], "cached": False,
                      "error": "Fonte indisponível nesta consulta."}
        _cache[source] = (time.time(), result)
        return result


def fill_discovered_jobs(payload, results, *, catalog):
    # Match the HTTP JSON encoding and allow two bytes for each list separator.
    size = len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    seen = set()
    internal_fields = {"_profileEligible"} if catalog else {"_profileEligible", "pcd", "publishedAt"}
    for batch in zip_longest(*(result["jobs"] for result in results)):
        for row in batch:
            if row is None or row["id"] in seen:
                continue
            if not catalog and not row.get("_profileEligible", True):
                continue
            job = {k: v for k, v in row.items() if k not in internal_fields}
            job_size = len(json.dumps(job, ensure_ascii=False).encode("utf-8")) + 2
            if size + job_size > CATALOG_MAX_RESPONSE_BYTES:
                continue
            payload["jobs"].append(job)
            seen.add(job["id"])
            size += job_size
            if len(seen) >= CATALOG_MAX_JOBS:
                return


def discover_jobs(*, catalog=False):
    sources = (*SOURCES, *(source for source in CATALOG_SOURCES
                            if catalog or source.startswith(("Gupy · ", "SmartRecruiters · "))))
    with ThreadPoolExecutor(max_workers=min(len(sources), CATALOG_WORKERS)) as pool:
        results = list(pool.map(source_result, sources))
    payload = {
        "jobs": [], "sources": [{k: v for k, v in result.items() if k != "jobs"} for result in results],
        "checkedAt": min((r["checkedAt"] for r in results if r["ok"]), default=datetime.now(timezone.utc).isoformat()),
        "refreshAfterSeconds": CACHE_SECONDS,
    }
    fill_discovered_jobs(payload, results, catalog=catalog)
    return payload
