"""Bounded, read-only discovery from documented public APIs; no scraping or keys."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from html import unescape
import json
import re
import threading
import time
import unicodedata
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

SOURCES = {
    "Remotive": "https://remotive.com/api/remote-jobs?limit=250",
    "Jobicy": "https://jobicy.com/api/jobs?count=100&geo=brazil,latam,anywhere",
}
CACHE_SECONDS = 6 * 60 * 60  # Remotive recommends at most four requests/day.
MAX_BYTES = 5_000_000
_cache = {}
_locks = {source: threading.Lock() for source in SOURCES}


def normalized(value):
    return "".join(c for c in unicodedata.normalize("NFKD", str(value or "")) if not unicodedata.combining(c)).lower()


def text(value, limit=200):
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]*>", " ", str(value or "")))).strip()[:limit]


def eligible_location(location):
    # A remote job is not necessarily open to residents of Brazil.
    return bool(re.search(r"\b(brazil|brasil|worldwide|anywhere|global|latam|latin america|south america)\b", normalized(location)))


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


def normalize_job(source, raw, *, catalog=False):
    if not isinstance(raw, dict):
        return None
    remotive = source == "Remotive"
    company = text(raw.get("company_name" if remotive else "companyName"), 150)
    title = text(raw.get("title" if remotive else "jobTitle"))
    location = text(raw.get("candidate_required_location" if remotive else "jobGeo"), 280)
    url = str(raw.get("url") or "")[:2000]
    parsed = urlsplit(url)
    source_host = "remotive.com" if remotive else "jobicy.com"
    # Only provider listing links, never credentials, scripts or arbitrary hosts.
    if parsed.scheme != "https" or parsed.hostname != source_host or parsed.username or parsed.password:
        return None
    if "metalfrio" in normalized(" ".join((company, title, url))):
        return None
    category = text(raw.get("category") if remotive else raw.get("jobIndustry"), 200)
    area = catalog_area_for(title, category) if catalog else area_for(title)
    if not company or not title or not raw.get("id") or not area or not eligible_location(location):
        return None
    if not catalog and re.search(r"\b(senior|sr|lead|staff|principal|director|manager|gerente|head)\b", normalized(title)):
        return None
    levels = raw.get("jobLevelSlugs") or []
    if not isinstance(levels, list):
        return None
    if not catalog and not remotive and any(level in {"senior", "director"} for level in levels if isinstance(level, str)):
        return None
    published = str(raw.get("publication_date" if remotive else "pubDate") or "")[:10]
    expires = str(raw.get("expiryDate") or "")[:10]
    today = datetime.now(timezone.utc).date().isoformat()
    try:
        published = datetime.fromisoformat(published).date().isoformat() if published else ""
        expires = datetime.fromisoformat(expires).date().isoformat() if expires else ""
    except ValueError:
        return None
    if expires and expires < today:
        return None
    return {
        "id": f"feed-{source.lower()}-{text(raw['id'], 60)}", "company": company, "title": title,
        "url": url, "location": f"Remoto · {location}", "modalities": ["Remoto"],
        "area": area, "status": "Nova", "notes": "", "message": "", "skills": [],
        "appliedAt": "", "updatedAt": "", "publishedOn": published, "deadline": expires,
        "verifiedOn": "", "publicationNote": f"Publicação informada por {source}",
        "featured": False, "source": source,
        "fit": f"Encontrada na API pública {source}. Confira idioma, nível, elegibilidade no Brasil e disponibilidade no anúncio; não é uma verificação manual." + (" Catálogo geral, sem seleção por perfil." if catalog else ""),
    }


def fetch_source(source):
    request = Request(SOURCES[source], headers={"Accept": "application/json", "User-Agent": "ProximoPasso/1.0 (personal job dashboard)"})
    with urlopen(request, timeout=10) as response:
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Feed excede o limite")
    payload = json.loads(raw)
    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        raise ValueError("Feed inválido")
    jobs = []
    for item in payload["jobs"][:250]:
        try:
            job = normalize_job(source, item, catalog=True)
            profile_eligible = normalize_job(source, item) is not None if job else False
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


def discover_jobs(*, catalog=False):
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(source_result, SOURCES))
    jobs = [{k: v for k, v in job.items() if k != "_profileEligible"}
            for result in results for job in result["jobs"]
            if catalog or job.get("_profileEligible", True)]
    return {
        "jobs": jobs, "sources": [{k: v for k, v in result.items() if k != "jobs"} for result in results],
        "checkedAt": min((r["checkedAt"] for r in results if r["ok"]), default=datetime.now(timezone.utc).isoformat()),
        "refreshAfterSeconds": CACHE_SECONDS,
    }
