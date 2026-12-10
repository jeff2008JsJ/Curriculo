"""Private Blob state, using the official Blob API v13 conditional-write protocol.

No filesystem persistence, public blobs, user-supplied URLs or process-only locks.
https://vercel.com/docs/vercel-blob#conditional-writes
https://github.com/vercel/storage/blob/main/packages/blob/src/put-helpers.ts
"""
import json
import os
import re
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler

MAX_SYNC_BYTES = 3_000_000  # Below Vercel's 4.5 MB function payload limit.
PATH = "proximo-passo/state-v1.json"
FIELDS = set("id company title url modalities status location message fit notes skills publishedOn deadline verifiedOn publicationNote area featured appliedAt updatedAt source sourceUrl".split())


class Conflict(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # Never forward the private token to another origin.


def safe_key(value):
    return isinstance(value, str) and 0 < len(value) <= 100 and value not in {"__proto__", "prototype", "constructor"}


def stamp(value):
    if not (isinstance(value, list) and len(value) == 2 and type(value[0]) is int and 0 <= value[0] <= 8640000000000000
            and isinstance(value[1], str) and re.fullmatch(r"[a-zA-Z0-9-]{1,100}", value[1])):
        raise ValueError("Revisão inválida.")


def validate_state(state):
    if not isinstance(state, dict) or state.get("version") != 1:
        raise ValueError("Formato de sincronização inválido.")
    jobs, dismissed, sync = state.get("jobs"), state.get("dismissedFeedKeys"), state.get("sync")
    if not isinstance(jobs, list) or len(jobs) > 2000 or not isinstance(dismissed, list) or len(dismissed) > 10000 or any(not isinstance(k, str) or len(k) > 2000 for k in dismissed):
        raise ValueError("Lista ou exclusões inválidas.")
    if not isinstance(sync, dict) or sync.get("version") != 1 or not isinstance(sync.get("clocks"), dict) or not isinstance(sync.get("deleted"), dict) or len(sync["clocks"]) > 2000 or len(sync["deleted"]) > 10000:
        raise ValueError("Histórico de sincronização inválido.")
    for ident, fields in sync["clocks"].items():
        if not safe_key(ident) or not isinstance(fields, dict) or not set(fields) <= FIELDS:
            raise ValueError("Campos inválidos.")
        for value in fields.values():
            stamp(value)
    for ident, value in sync["deleted"].items():
        if not safe_key(ident):
            raise ValueError("Identificador inválido.")
        stamp(value)
    ids = set()
    for job in jobs:
        if not isinstance(job, dict) or set(job) != FIELDS or not safe_key(job.get("id")) or job["id"] in ids:
            raise ValueError("Vaga inválida.")
        ids.add(job["id"])
        if set(sync["clocks"].get(job["id"], {})) != FIELDS:
            raise ValueError("Histórico incompleto.")
        if not isinstance(job["status"], str) or job["status"] not in {"Nova", "Aplicada", "Entrevista", "Recusada"} or not job["company"] or not job["title"]:
            raise ValueError("Status ou vaga inválida.")
        for key, value in job.items():
            if key in {"skills", "modalities"}:
                if not isinstance(value, list) or len(value) > 12 or any(not isinstance(s, str) or len(s) > 50 for s in value):
                    raise ValueError("Habilidades/modalidades inválidas.")
            elif key == "featured":
                if type(value) is not bool:
                    raise ValueError("Destaque inválido.")
            elif not isinstance(value, str) or len(value) > 10000:
                raise ValueError("Campo inválido.")
        if not job["modalities"] or any(m not in {"Remoto", "Híbrido", "Presencial"} for m in job["modalities"]):
            raise ValueError("Modalidade inválida.")
        url = urlsplit(job["url"])
        if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password:
            raise ValueError("Link inválido.")
    # Discard unrelated properties; exportedAt is not part of the shared state.
    return {"version": 1, "jobs": jobs, "dismissedFeedKeys": dismissed, "sync": sync}


def configuration():
    token = os.environ.get("BLOB_READ_WRITE_TOKEN", "")
    if not token:
        return None
    match = re.fullmatch(r"vercel_blob_rw_([A-Za-z0-9]+)_[A-Za-z0-9_-]+", token)
    if not match:
        raise ValueError("Configuração da nuvem inválida.")
    return token, match[1].lower()


def open_blob(request):
    return build_opener(NoRedirect()).open(request, timeout=15)


def read_state(*, path=PATH, validator=validate_state):
    config = configuration()
    if not config:
        return {"configured": False}
    token, store = config
    request = Request(f"https://{store}.private.blob.vercel-storage.com/{path}?cache=0", headers={"Authorization": "Bearer " + token})
    try:
        with open_blob(request) as response:
            raw = response.read(MAX_SYNC_BYTES + 1)
            if len(raw) > MAX_SYNC_BYTES:
                raise ValueError("Estado remoto excede o limite.")
            revision = response.headers.get("ETag")
            if not revision:
                raise ValueError("Nuvem sem revisão.")
            return {"configured": True, "state": validator(json.loads(raw)), "revision": revision}
    except HTTPError as error:
        if error.code == 404:
            return {"configured": True, "state": None, "revision": None}
        raise


def write_state(payload, *, path=PATH, validator=validate_state):
    config = configuration()
    if not config:
        return {"configured": False}
    if not isinstance(payload, dict) or "revision" not in payload:
        raise ValueError("Informe a revisão da nuvem.")
    revision = payload["revision"]
    if revision is not None and (not isinstance(revision, str) or not 1 <= len(revision) <= 200 or re.search(r"[\x00-\x1f\x7f]", revision)):
        raise ValueError("Revisão inválida.")
    state = validator(payload.get("state"))
    token, _ = config
    headers = {"Authorization": "Bearer " + token, "x-api-version": "13", "x-vercel-blob-access": "private",
               "x-content-type": "application/json", "x-add-random-suffix": "0", "x-allow-overwrite": "1" if revision else "0"}
    if revision:
        headers["x-if-match"] = revision
    raw = json.dumps(state, ensure_ascii=False).encode()
    if len(raw) > MAX_SYNC_BYTES:
        raise ValueError("Estado excede 3 MB; mantenha o backup local.")
    request = Request("https://blob.vercel-storage.com/?" + urlencode({"pathname": path}), data=raw, headers=headers, method="PUT")
    try:
        with open_blob(request) as response:
            result = json.loads(response.read(10000))
            return {"configured": True, "revision": result["etag"]}
    except HTTPError as error:
        details = error.read(10000)
        if error.code in {409, 412} or (error.code == 400 and b"already_exists" in details):
            raise Conflict() from None
        raise


def list_paths(prefix):
    token, _ = configuration()
    cursor = None
    while True:
        query = {"prefix": prefix, "limit": 100}
        if cursor:
            query["cursor"] = cursor
        request = Request("https://blob.vercel-storage.com/?" + urlencode(query),
                          headers={"Authorization": "Bearer " + token, "x-api-version": "13"})
        with open_blob(request) as response:
            result = json.load(response)
        for blob in result["blobs"]:
            path = blob["pathname"]
            if not path.startswith(prefix):
                raise ValueError("Caminho de armazenamento inesperado.")
            yield path
        if not result["hasMore"]:
            return
        next_cursor = result["cursor"]
        if not next_cursor or next_cursor == cursor:
            raise ValueError("Paginação de armazenamento inválida.")
        cursor = next_cursor


def delete_paths(paths, *, revision=None):
    token, _ = configuration()
    headers = {"Authorization": "Bearer " + token, "x-api-version": "13", "Content-Type": "application/json"}
    if revision:
        headers["x-if-match"] = revision
    request = Request("https://blob.vercel-storage.com/delete", data=json.dumps({"urls": paths}).encode(),
                      headers=headers, method="POST")
    try:
        with open_blob(request):
            pass
    except HTTPError as error:
        if error.code in {409, 412}:
            raise Conflict() from None
        raise
