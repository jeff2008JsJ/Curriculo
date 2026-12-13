"""Carreira Plus Pix and its private, conditional-write credit ledger."""
import base64
from decimal import Decimal
import hmac
import json
import os
import re
import uuid
from urllib.error import HTTPError
from urllib.request import Request, build_opener

from accounts import AccountError, account_path, member_path, member_write
from cloudsync import Conflict, NoRedirect, read_state, write_state

PRICE = Decimal("9.90")
CREDITS = 20
PAYMENT_ID = re.compile(r"[1-9][0-9]{0,24}")
REFERENCE = re.compile(r"pp-carreira-plus:([a-z][a-z0-9_-]{2,29}):[0-9a-f]{32}")
PENDING = {"pending", "in_process", "authorized", "in_mediation"}
TERMINAL = {"rejected", "cancelled", "refunded", "charged_back"}


def available():
    return bool(os.environ.get("MERCADO_PAGO_ACCESS_TOKEN", "").strip())


def configured():
    if not available():
        raise AccountError("Pagamento por Pix em breve.", 503)


def validate_ledger(value):
    if not isinstance(value, dict) or set(value) != {"balance", "credited", "active"}:
        raise ValueError("Saldo de créditos inválido.")
    credited = value["credited"]
    if (not isinstance(credited, list) or
            not all(isinstance(item, str) and PAYMENT_ID.fullmatch(item) for item in credited) or
            len(set(credited)) != len(credited) or
            type(value["balance"]) is not int or not 0 <= value["balance"] <= len(credited) * CREDITS):
        raise ValueError("Saldo de créditos inválido.")
    active = value["active"]
    if active is not None and (
        not isinstance(active, dict) or set(active) - {"code", "qr"} != {"reference", "id"} or
        not isinstance(active["reference"], str) or not REFERENCE.fullmatch(active["reference"]) or
        (active["id"] is not None and (not isinstance(active["id"], str) or not PAYMENT_ID.fullmatch(active["id"]))) or
        (("code" in active or "qr" in active) and (not isinstance(active.get("code"), str) or not 1 <= len(active["code"]) <= 4096 or
                                                  not isinstance(active.get("qr"), str) or not 1 <= len(active["qr"]) <= 200_000))
    ):
        raise ValueError("Pedido Pix inválido.")
    return value


def ledger_path(username):
    return member_path(username).rsplit("/", 1)[0] + "/ai-credits-v1.json"


def read_ledger(username):
    remote = read_state(path=ledger_path(username), validator=validate_ledger)
    if not remote["configured"]:
        raise AccountError("O saldo de créditos está indisponível.", 503)
    if remote["state"] is None:
        remote["state"] = {"balance": 0, "credited": [], "active": None}
    return remote


def save_ledger(username, remote):
    if not write_state(remote, path=ledger_path(username), validator=validate_ledger)["configured"]:
        raise AccountError("O saldo de créditos está indisponível.", 503)


def balance(username):
    return read_ledger(username)["state"]["balance"]


def spend(username):
    for _ in range(5):
        remote = read_ledger(username)
        state = remote["state"]
        if not state["balance"]:
            return None
        state["balance"] -= 1
        try:
            save_ledger(username, remote)
            return state["balance"]
        except Conflict:
            continue
    raise AccountError("Não foi possível reservar o crédito de IA. Tente novamente.", 409)


def payer_fields(payload):
    email, cpf = payload.get("email"), payload.get("cpf")
    if (not isinstance(email, str) or len(email) > 254 or
            not re.fullmatch(r"[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)+", email) or
            any(ord(c) < 32 for c in email)):
        raise AccountError("Informe um e-mail válido para o pagamento.")
    if not isinstance(cpf, str) or len(cpf) > 14 or not re.fullmatch(r"[0-9.-]+", cpf):
        raise AccountError("Informe um CPF válido para o pagamento.")
    cpf = re.sub(r"[.-]", "", cpf)
    if len(cpf) != 11 or len(set(cpf)) == 1 or any(
        (sum(int(cpf[i]) * (size + 1 - i) for i in range(size)) * 10 % 11) % 10 != int(cpf[size])
        for size in (9, 10)
    ):
        raise AccountError("Informe um CPF válido para o pagamento.")
    return {"email": email, "identification": {"type": "CPF", "number": cpf}}


def provider(payment_id=None, *, payload=None, key=None):
    configured()
    headers = {"Authorization": "Bearer " + os.environ["MERCADO_PAGO_ACCESS_TOKEN"].strip(), "Accept": "application/json"}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers.update({"Content-Type": "application/json", "X-Idempotency-Key": key})
    url = "https://api.mercadopago.com/v1/payments"
    request = Request(url if payment_id is None else f"{url}/{payment_id}", data=data, headers=headers)
    try:
        with build_opener(NoRedirect()).open(request, timeout=10) as upstream:
            payment = json.loads(upstream.read(256_001), parse_float=Decimal)
        if isinstance(payment, dict):
            return payment
    except HTTPError as error:
        if payload is not None and error.code in {400, 422}:
            raise AccountError("Mercado Pago recusou os dados do Pix. Confira o e-mail e o CPF.", 422) from None
    except (OSError, ValueError):
        pass
    raise AccountError("Não foi possível consultar o Pix no Mercado Pago. Tente novamente.", 502)


def verified_payment(payment, payment_id):
    reference = payment.get("external_reference")
    match = REFERENCE.fullmatch(reference) if isinstance(reference, str) else None
    if (str(payment.get("id")) != payment_id or not match or
            payment.get("transaction_amount") != PRICE or payment.get("currency_id") != "BRL" or
            payment.get("payment_method_id") != "pix"):
        return None
    account_path(match[1])
    return match[1]


def pix_code(payment):
    interaction = payment.get("point_of_interaction") or {}
    data = interaction.get("transaction_data") or {}
    code, qr = data.get("qr_code"), data.get("qr_code_base64")
    if not isinstance(code, str) or not 1 <= len(code) <= 4096 or not isinstance(qr, str) or not 1 <= len(qr) <= 200_000:
        return {}
    try:
        if base64.b64decode(qr, validate=True).startswith(b"\x89PNG\r\n\x1a\n"):
            return {"code": code, "qr": qr}
    except ValueError:
        pass
    return {}


def reconcile(username, payment, payment_id, *, initial_code=None):
    status = payment.get("status")
    for _ in range(5):
        remote = read_ledger(username)
        state = remote["state"]
        active = state["active"]
        if payment_id in state["credited"]:
            return {"status": "approved", "balance": state["balance"]}
        if (not active or active["reference"] != payment["external_reference"] or
                active["id"] not in (None, payment_id)):
            return {"status": "none", "balance": state["balance"]}
        if status == "approved":
            state["credited"].append(payment_id)
            state["balance"] += CREDITS
            state["active"] = {"reference": active["reference"], "id": payment_id}
        elif status in TERMINAL:
            state["active"] = None
        elif status in PENDING:
            qr = {key: active[key] for key in ("code", "qr") if key in active}
            new_qr = qr or initial_code or pix_code(payment)
            reply = {"status": "pending", "balance": state["balance"], **new_qr}
            if active["id"] == payment_id and qr == new_qr:
                return reply
            active.update(id=payment_id, **new_qr)
        else:
            raise AccountError("O estado do Pix ainda não está disponível. Tente novamente.", 502)
        try:
            save_ledger(username, remote)
            if status in PENDING:
                return reply
            return {"status": "approved" if status == "approved" else "closed", "balance": state["balance"]}
        except Conflict:
            continue
    raise AccountError("Não foi possível atualizar o pagamento. Tente novamente.", 409)


def checked_status(username, payment_id, *, initial_code=None):
    payment = provider(payment_id)
    if verified_payment(payment, payment_id) != username:
        raise AccountError("Não foi possível confirmar este Pix.", 502)
    return reconcile(username, payment, payment_id, initial_code=initial_code)


def require_no_pending_pix(username):
    state = read_ledger(username)["state"]
    active = state["active"]
    if not active or not active["id"] or active["id"] in state["credited"]:
        return
    if available():
        result = checked_status(username, active["id"])
        if result["status"] in {"approved", "closed", "none"}:
            return
    raise AccountError("Há um Pix em andamento. Aguarde a confirmação ou o vencimento antes de excluir a conta.", 409)


def status(current):
    username = current["account"]["username"]
    state = read_ledger(username)["state"]
    active = state["active"]
    if not active:
        return {"status": "none", "balance": state["balance"]}
    if active["id"] in state["credited"]:
        return {"status": "approved", "balance": state["balance"]}
    if not available():
        return {"status": "unavailable", "balance": state["balance"]}
    if not active["id"]:
        return {"status": "none", "balance": state["balance"]}
    return checked_status(username, active["id"])


def create(current, payload):
    configured()
    if not isinstance(payload, dict) or set(payload) != {"email", "cpf"}:
        raise AccountError("Informe e-mail e CPF para gerar o Pix.")
    payer = payer_fields(payload)
    with member_write(current) as username:
        remote = read_ledger(username)
        state = remote["state"]
        active = state["active"]
        if active and active["id"] and active["id"] not in state["credited"]:
            return checked_status(username, active["id"])
        if not active or active["id"]:
            active = {"reference": f"pp-carreira-plus:{username}:{uuid.uuid4().hex}", "id": None}
            state["active"] = active
            save_ledger(username, remote)
        try:
            payment = provider(payload={"transaction_amount": float(PRICE), "payment_method_id": "pix",
                                        "description": "Carreira Plus - 20 créditos de IA",
                                        "external_reference": active["reference"], "payer": payer},
                               key=active["reference"].rsplit(":", 1)[1])
        except AccountError as error:
            if error.status == 422:
                latest = read_ledger(username)
                if latest["state"]["active"] == active:
                    latest["state"]["active"] = None
                    save_ledger(username, latest)
            raise
        payment_id = str(payment.get("id"))
        if not PAYMENT_ID.fullmatch(payment_id):
            raise AccountError("Mercado Pago não retornou o identificador do Pix. Tente novamente.", 502)
        initial_code = pix_code(payment) if payment.get("external_reference") == active["reference"] else {}
        if initial_code and verified_payment(payment, payment_id) == username:
            result = reconcile(username, {**payment, "status": "pending"}, payment_id, initial_code=initial_code)
            if result["status"] == "pending" and payment.get("status") in PENDING:
                return result
        return checked_status(username, payment_id, initial_code=initial_code)


def webhook(params, headers):
    secret = os.environ.get("MERCADO_PAGO_WEBHOOK_SECRET", "").strip()
    if not available() or not secret:
        raise AccountError("Notificações Pix indisponíveis.", 503)
    if params.get("type") not in (None, ["payment"]):
        return
    ids = params.get("data.id", [])
    if len(ids) != 1 or not PAYMENT_ID.fullmatch(ids[0]):
        raise AccountError("Identificador de pagamento inválido.")
    payment_id = ids[0]
    parts = [part.strip().split("=", 1) for part in headers.get("x-signature", "").split(",")]
    signed = dict(part for part in parts if len(part) == 2)
    timestamp, signature = signed.get("ts", ""), signed.get("v1", "")
    request_id = headers.get("x-request-id", "")
    manifest = f"id:{payment_id};" + (f"request-id:{request_id};" if request_id else "") + f"ts:{timestamp};"
    expected = hmac.digest(secret.encode(), manifest.encode(), "sha256").hex()
    if (not re.fullmatch(r"[0-9]{1,16}", timestamp) or not re.fullmatch(r"[0-9a-f]{64}", signature) or
            not hmac.compare_digest(signature, expected)):
        raise AccountError("Assinatura Pix inválida.", 403)
    payment = provider(payment_id)
    username = verified_payment(payment, payment_id)
    if username:
        reconcile(username, payment, payment_id)
