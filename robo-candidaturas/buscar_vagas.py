import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from robo import EMAIL, PASTA, carregar_config, carregar_historico, chave_empresa, email_valido, normalizar, selecionar_vagas


REPOSITORIO = re.compile(r"[a-z0-9][a-z0-9-]*/[a-z0-9][a-z0-9_.-]*", re.IGNORECASE | re.ASCII)
CABECALHO = re.compile(r"^(?P<nivel>#{1,6})[ \t]+(?P<titulo>.+)$", re.MULTILINE)
CONTATO = re.compile(r"(?<![\w.@+-])" + EMAIL.pattern + r"(?![\w@-]|\.[\w-])", EMAIL.flags)
CONTATO_MARCADO = re.compile(
    r"(?P<marca>\*{1,3}|`{1,3})(?P<email>" + EMAIL.pattern + r")(?P=marca)", EMAIL.flags
)
COMO_CANDIDATAR = re.compile(
    r"\b(?:como (?:se )?candidatar|how to apply|candidaturas?|inscricoes|envie (?:seu |o )?curriculo"
    r"|enviar (?:seu |o )?curriculo|mande (?:seu |o )?curriculo)\b"
)
SECAO_CONTATO = re.compile(r"\b(?:duvidas|perguntas|contatos?|questions?|contacts?|enquiries|inquiries)\b")
SECOES_LOCAL = {
    "local", "localizacao", "local de trabalho", "location", "modelo de trabalho", "work model", "modalidade"
}
SECOES_DESCRICAO = (
    "descricao da vaga", "job description", "requisitos", "requirements", "tecnologias", "technologies", "opportunity"
)
DOMINIOS_EXEMPLO = {"example.com", "example.org", "example.net", "exemplo.com", "exemplo.com.br"}
DOMINIOS_PESSOAIS = {"gmail.com", "outlook.com", "hotmail.com", "yahoo.com", "yahoo.com.br", "icloud.com"}


def obter_json(caminho, token):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "robo-candidaturas"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with urlopen(Request(f"https://api.github.com/{caminho}", headers=headers), timeout=10) as resposta:
        return json.load(resposta)


def secoes_markdown(corpo):
    secoes = {}
    titulos = list(CABECALHO.finditer(corpo))
    for i, titulo in enumerate(titulos):
        fim = titulos[i + 1].start() if i + 1 < len(titulos) else len(corpo)
        secoes.setdefault(normalizar(titulo["titulo"]), []).append(corpo[titulo.end():fim].strip())
    return secoes


def secoes_de_candidatura(corpo):
    secoes = []
    inicio = None
    nivel = nivel_ignorado = None
    for cabecalho in CABECALHO.finditer(corpo):
        nivel_atual = len(cabecalho["nivel"])
        titulo = normalizar(CONTATO.sub("", cabecalho["titulo"]))
        if nivel is not None and nivel_atual <= nivel:
            if inicio is not None:
                secoes.append(corpo[inicio:cabecalho.start()])
            inicio = nivel = nivel_ignorado = None
        if nivel is None:
            if COMO_CANDIDATAR.search(titulo):
                inicio, nivel = cabecalho.start(), nivel_atual
            continue
        if nivel_ignorado is not None:
            if nivel_atual > nivel_ignorado:
                continue
            inicio, nivel_ignorado = cabecalho.start(), None
        if SECAO_CONTATO.search(titulo):
            if inicio < cabecalho.start():
                secoes.append(corpo[inicio:cabecalho.start()])
            inicio, nivel_ignorado = None, nivel_atual
    if inicio is not None:
        secoes.append(corpo[inicio:])
    return secoes


def email_candidatura(corpo):
    secoes_candidatura = secoes_de_candidatura(corpo)
    if secoes_candidatura:
        trechos = [linha for trecho in secoes_candidatura for linha in trecho.splitlines()]
    else:
        trechos = [
            linha for linha in corpo.splitlines()
            if COMO_CANDIDATAR.search(normalizar(CONTATO.sub("", linha)))
        ]
    emails = set()
    for trecho in trechos:
        if re.search(r"\b(?:duvidas|perguntas|nao (?:envie|enviar)|exemplo)\b", normalizar(trecho)):
            continue
        trecho = re.sub(r"https?://[^\s)>]+", "", trecho, flags=re.I)
        trecho = CONTATO_MARCADO.sub(r"<\g<email>>", trecho)
        for contato in CONTATO.findall(trecho):
            email = contato.casefold()
            usuario, dominio = email.split("@")
            if not email_valido(email) or any(
                termo in normalizar(usuario).replace(" ", "") for termo in ("noreply", "donotreply", "exemplo")
            ):
                continue
            if dominio.endswith((".invalid", ".example", ".test")) or any(
                dominio == base or dominio.endswith("." + base)
                for base in DOMINIOS_EXEMPLO | {"github.com", "githubusercontent.com"}
            ):
                continue
            emails.add(email)
    return next(iter(emails)) if len(emails) == 1 else None


def local_e_modalidade(titulo, secoes, etiquetas):
    dados = normalizar(" ".join([titulo, *etiquetas, *(
        trecho for campo, itens in secoes.items() if campo in SECOES_LOCAL for trecho in itens
    )]))
    em_sp = re.search(r"\b(?:sp|sao paulo)\b", dados)
    remoto = re.search(r"\b(?:remoto|remota|remote|home office)\b", dados) and not re.search(
        r"\b(?:nao|sem) (?:ser |trabalho )?(?:remot[oa]|remote|home office)\b", dados
    )
    hibrido = re.search(r"\b(?:hibrid[oa]|hybrid)\b", dados)
    if em_sp:
        return "São Paulo/SP", "Híbrido" if hibrido else "Remoto" if remoto else ""
    if remoto and not hibrido:
        return "Remoto", "Remoto"
    return None


def empresa_e_cargo(titulo, corpo, secoes, email):
    cargo, _, empresa_titulo = re.sub(r"^(?:\[[^\]]+\]\s*)+", "", titulo).partition(" @ ")
    campo_empresa = re.search(r"^\s*(?:[-*]\s+)?\*{0,2}(?:empresa|company)\s*:\s*\*{0,2}\s*(.+)$", corpo, re.M | re.I)
    empresa = campo_empresa[1].strip(" *") if campo_empresa else empresa_titulo.strip()
    if not empresa:
        empresa = next((s for s in secoes.get("empresa", []) + secoes.get("company", []) if s), "")
    if not empresa:
        dominio = email.partition("@")[2]
        if dominio in DOMINIOS_PESSOAIS:
            return None
        partes = dominio.split(".")
        empresa = partes[-3] if dominio.endswith((".com.br", ".org.br", ".net.br")) else partes[-2]
    if "\n" in empresa or "@" in empresa or len(empresa) > 120 or not normalizar(cargo):
        return None
    return empresa, cargo.strip()


def vaga_da_issue(issue, repo, hoje, bloqueadas):
    titulo, corpo = issue.get("title"), issue.get("body")
    if issue.get("state") != "open" or "pull_request" in issue or not isinstance(titulo, str) or not isinstance(corpo, str):
        return None
    if type(issue.get("number")) is not int:
        return None
    corpo = re.sub(r"<!--.*?-->|^```.*?^```[^\n]*", "", corpo, flags=re.S | re.M)
    if any(b in chave_empresa(titulo) or b in chave_empresa(corpo) for b in bloqueadas):
        return None
    etiquetas = [label["name"] for label in issue.get("labels", []) if isinstance(label, dict) and isinstance(label.get("name"), str)]
    if any(re.search(r"\b(?:encerrad[ao]|preenchid[ao]|fechad[ao]|expirad[ao]|closed|filled|expired)\b", normalizar(tag))
           for tag in [titulo, *etiquetas]):
        return None
    secoes = secoes_markdown(corpo)
    for linha in corpo.splitlines():
        campo, separador, valor = linha.partition(":")
        campo = normalizar(campo)
        if separador and campo in SECOES_LOCAL:
            secoes.setdefault(campo, []).append(valor)
    for campo in ("valida ate", "valid until"):
        for trecho in secoes.get(campo, []):
            valor = trecho.strip()
            for formato in ("%d/%m/%Y", "%Y-%m-%d"):
                try:
                    data_final = datetime.strptime(valor, formato).date()
                except ValueError:
                    continue
                if data_final < hoje:
                    return None
    local = local_e_modalidade(titulo, secoes, etiquetas)
    email = email_candidatura(corpo)
    if not local or not email:
        return None
    empresa_cargo = empresa_e_cargo(titulo, corpo, secoes, email)
    if not empresa_cargo:
        return None
    empresa, cargo = empresa_cargo
    descricao = " ".join(
        trecho for campo in SECOES_DESCRICAO
        for trecho in secoes.get(campo, [])
    )
    return {
        "empresa": empresa,
        "cargo": CONTATO.sub("", cargo),
        "email": email,
        "local": local[0],
        "modalidade": local[1],
        "link": f"https://github.com/{repo}/issues/{issue['number']}",
        "descricao": " ".join(CONTATO.sub("", descricao).split()),
    }


def buscar_vagas(config, token=None, agora=None):
    agora = agora or datetime.now(timezone.utc)
    repos = config.get("fontes_github", [])
    dias = config.get("idade_maxima_vaga_dias", 30)
    if not isinstance(repos, list) or any(not isinstance(repo, str) or not REPOSITORIO.fullmatch(repo) for repo in repos):
        raise ValueError("fontes_github deve ser uma lista de repositórios no formato dono/nome.")
    if type(dias) is not int or not 1 <= dias <= 365:
        raise ValueError("idade_maxima_vaga_dias deve ser um inteiro de 1 a 365.")
    desde = agora - timedelta(days=dias)
    bloqueadas = {chave_empresa(empresa) for empresa in (*config["empresas_bloqueadas"], "Metalfrio")}
    vagas = []
    for repo in dict.fromkeys(repos):
        try:
            fonte = obter_json(f"repos/{repo}", token)
            if fonte.get("visibility") != "public" or fonte.get("archived") or not fonte.get("has_issues"):
                continue
            for pagina in range(1, 4):
                consulta = urlencode({
                    "state": "open", "sort": "created", "direction": "desc", "per_page": 100, "page": pagina,
                })
                issues = obter_json(f"repos/{repo}/issues?{consulta}", token)
                if not isinstance(issues, list):
                    raise ValueError("Lista de anúncios inválida.")
                antiga = False
                for issue in issues:
                    if not isinstance(issue, dict):
                        continue
                    try:
                        publicada = datetime.fromisoformat(issue["created_at"].replace("Z", "+00:00"))
                        if publicada.tzinfo is None:
                            continue
                    except (KeyError, ValueError, AttributeError):
                        continue
                    if publicada < desde:
                        antiga = True
                        continue
                    vaga = vaga_da_issue(issue, repo, agora.date(), bloqueadas)
                    if vaga:
                        vagas.append(vaga)
                if antiga or len(issues) < 100:
                    break
        except (OSError, ValueError, AttributeError, TypeError) as erro:
            codigo = f" HTTP {erro.code}" if hasattr(erro, "code") else ""
            print(f"Não foi possível consultar {repo} ({type(erro).__name__}{codigo}).", file=sys.stderr)
    return vagas


def main():
    config = carregar_config()
    historico = carregar_historico(PASTA / "enviadas.json")
    vagas = selecionar_vagas(buscar_vagas(config, os.environ.get("GITHUB_TOKEN")), config, historico, enviar=True)
    print(f"Busca pública: {len(vagas)} vaga(s) nova(s) elegível(is). Nenhum e-mail enviado.")


if __name__ == "__main__":
    main()
