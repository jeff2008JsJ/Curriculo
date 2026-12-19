import io
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import URLError
from unittest.mock import patch

import pytest

import buscar_vagas
import robo


AGORA = datetime(2026, 12, 16, tzinfo=timezone.utc)
FONTE = "brasil/vagas"
CONFIG = {
    "fontes_github": [FONTE],
    "idade_maxima_vaga_dias": 30,
    "empresas_bloqueadas": [],
    "palavras_chave": ["BI", "SQL"],
    "limite_diario": 5,
}
CORPO = (
    "Empresa: Equipe Exemplo\n"
    "### Descrição da vaga\n"
    "Criação de painéis em Power BI.\n"
    "### Localização\n"
    "São Paulo/SP, híbrido\n"
    "### Como se candidatar\n"
    "Envie seu currículo para [recrutamento](mailto:RH@equipe.invalid.com)."
)


def issue(**campos):
    return {
        "state": "open",
        "number": 42,
        "created_at": "2026-12-10T12:00:00Z",
        "title": "[SP] Analista de BI",
        "body": CORPO,
        "labels": [],
        **campos,
    }


def resposta_json(dados):
    return io.StringIO(json.dumps(dados))


def test_busca_repositorio_publico_e_mapeia_issue_com_email_de_candidatura():
    with patch.object(buscar_vagas, "urlopen", side_effect=[
        resposta_json({"visibility": "public", "has_issues": True}),
        resposta_json([issue(), issue(number=43, created_at="2026-11-01T00:00:00Z")]),
    ]) as http:
        vagas = buscar_vagas.buscar_vagas(CONFIG, "token-ficticio", AGORA)
    assert vagas == [{
        "empresa": "Equipe Exemplo",
        "cargo": "Analista de BI",
        "email": "rh@equipe.invalid.com",
        "local": "São Paulo/SP",
        "modalidade": "Híbrido",
        "link": "https://github.com/brasil/vagas/issues/42",
        "descricao": "Criação de painéis em Power BI.",
    }]
    requisicao = http.call_args.args[0]
    assert "/issues?state=open&sort=created&direction=desc" in requisicao.full_url
    assert requisicao.get_header("Authorization") == "Bearer token-ficticio"


@pytest.mark.parametrize(("fonte", "habilidade"), [
    ("phpdevbr/vagas", "Excel"),
    ("dotnetdevbr/vagas", "VBA"),
])
def test_fontes_adicionadas_aplicam_palavras_chave_do_perfil(fonte, habilidade):
    config = json.loads(Path(robo.__file__).with_name("config.example.json").read_text(encoding="utf-8"))
    assert fonte in config["fontes_github"]
    config["fontes_github"] = [fonte]
    anuncio = issue(
        title="[SP] Analista de relatórios",
        body=CORPO.replace("Criação de painéis em Power BI.", f"Preparação de relatórios com {habilidade}."),
    )
    with patch.object(buscar_vagas, "urlopen", side_effect=[
        resposta_json({"visibility": "public", "has_issues": True}),
        resposta_json([anuncio]),
    ]) as http:
        encontradas = buscar_vagas.buscar_vagas(config, agora=AGORA)
    assert len(encontradas) == 1
    assert f"/repos/{fonte}/issues?" in http.call_args.args[0].full_url
    assert robo.selecionar_vagas(encontradas, config, []) == encontradas


@pytest.mark.parametrize(
    "campos",
    [
        {"state": "closed"},
        {"pull_request": {}},
        {"labels": [{"name": "Vaga preenchida"}]},
        {"body": CORPO + "\n### Válida até\n15/12/2026"},
        {"body": CORPO.replace("Equipe Exemplo", "Agência XYZ para Métal-Frio")},
        {"title": "[Híbrido] Analista de BI", "body": CORPO.replace("São Paulo/SP", "Recife/PE")},
        {"body": CORPO.replace("Como se candidatar", "Dados da empresa").replace("Envie seu currículo para ", "")},
        {"body": CORPO.split("Envie")[0] + "Use o formulário. Dúvidas: rh@empresa.invalid.com"},
        {"body": CORPO.split("Envie")[0] + "<!-- rh@empresa.invalid.com -->"},
        {"body": CORPO.replace("RH@equipe.invalid.com", "Noreply@github.com")},
        {"body": CORPO.replace("RH@equipe.invalid.com", "vaga@exemplo.com.br")},
    ],
)
def test_descarta_anuncios_inadequados(campos):
    assert buscar_vagas.vaga_da_issue(issue(**campos), FONTE, AGORA.date(), {"metalfrio"}) is None


def test_busca_remota_em_anuncio_sem_formulario_padrao():
    anuncio = issue(
        title="[Remoto] Analista de BI @ Equipe XYZ",
        body="Para se inscrever, envie seu currículo para rh@equipe-xyz.invalid.com.",
    )
    vaga = buscar_vagas.vaga_da_issue(anuncio, FONTE, AGORA.date(), {"metalfrio"})
    assert vaga["local"] == vaga["modalidade"] == "Remoto"
    assert vaga["empresa"] == "Equipe XYZ"


@pytest.mark.parametrize("endereco", [
    "Meu endereço é **rh@empresa.invalid.com**.",
    "Envie para `rh@empresa.invalid.com`.",
    "Envie para <rh@empresa.invalid.com>.",
    "[E-mail](mailto:rh@empresa.invalid.com)",
])
def test_extrai_email_sem_marcadores_markdown(endereco):
    anuncio = issue(body=CORPO.split("Envie")[0] + endereco)
    vaga = buscar_vagas.vaga_da_issue(anuncio, FONTE, AGORA.date(), {"metalfrio"})
    assert vaga["email"] == "rh@empresa.invalid.com"


@pytest.mark.parametrize("titulo", ["Como se candidatar", "How to apply"])
def test_formulario_na_secao_de_candidatura_nao_usa_email_de_outra_secao(titulo):
    corpo = (
        CORPO.split("### Como se candidatar")[0]
        + f"### {titulo}\nPreencha o [formulário](https://empresa.invalid/formulario?contato=form@empresa.invalid.com).\n"
        + "### Contato da agência\nEnvie seu currículo para nosso cadastro geral: contato@empresa.invalid.com."
    )
    assert buscar_vagas.vaga_da_issue(issue(body=corpo), FONTE, AGORA.date(), {"metalfrio"}) is None


@pytest.mark.parametrize("secao", [
    "## Como se candidatar: rh@empresa.invalid.com",
    "## How to apply\n### By email\nrh@empresa.invalid.com",
    "## Como se candidatar\n### Por e-mail: rh@empresa.invalid.com",
])
@pytest.mark.parametrize("nivel_seguinte", ["##", "#"])
def test_le_email_do_cabecalho_ou_subsecao_sem_incluir_proxima_secao(secao, nivel_seguinte):
    corpo = (
        CORPO.split("### Como se candidatar")[0] + secao
        + f"\n{nivel_seguinte} Contato geral\ncontato@recrutadora.invalid.com"
    )
    vaga = buscar_vagas.vaga_da_issue(issue(body=corpo), FONTE, AGORA.date(), {"metalfrio"})
    assert vaga["email"] == "rh@empresa.invalid.com"


@pytest.mark.parametrize("titulo", ["Dúvidas", "Contato", "Questions"])
def test_ignora_subsecao_de_contato_incluindo_suas_subsecoes(titulo):
    corpo = (
        CORPO.split("### Como se candidatar")[0]
        + f"## Como se candidatar\n### {titulo}\n"
        + "contato@empresa.invalid.com\n#### Outros canais\ninfo@empresa.invalid.com\n"
        + "### Envio de currículo\nrh@empresa.invalid.com"
    )
    vaga = buscar_vagas.vaga_da_issue(issue(body=corpo), FONTE, AGORA.date(), {"metalfrio"})
    assert vaga["email"] == "rh@empresa.invalid.com"


@pytest.mark.parametrize("email", ["candidaturas@empresa.invalid.com", "rh@inscricoes.empresa.invalid.com"])
def test_nao_reconhece_secao_de_candidatura_por_palavras_no_email(email):
    corpo = CORPO.split("### Como se candidatar")[0] + f"## Contato: **{email}**"
    assert buscar_vagas.vaga_da_issue(issue(body=corpo), FONTE, AGORA.date(), {"metalfrio"}) is None


@pytest.mark.parametrize("campo", ["Requirements", "Technologies"])
def test_filtra_palavra_chave_em_campos_ingleses_apos_descricao_longa(campo):
    corpo = (
        "### Job description\n" + "Maintain internal tools and reports. " * 20
        + f"\n### {campo}\nSQL\n"
        + "### Location\nRemote\n"
        + "### How to apply\nrh@empresa.invalid.com"
    )
    anuncio = issue(title="[Remote] Support Analyst", body=corpo)
    vaga = buscar_vagas.vaga_da_issue(anuncio, FONTE, AGORA.date(), {"metalfrio"})
    assert robo.selecionar_vagas([vaga], CONFIG, []) == [vaga]


def test_falha_da_api_e_repo_privado_nao_impedem_consultar_outra_fonte(capsys):
    config = dict(CONFIG, fontes_github=["brasil/indisponivel", "brasil/privado", FONTE])
    with patch.object(buscar_vagas, "urlopen", side_effect=[
        URLError("timeout"),
        resposta_json({"visibility": "private", "has_issues": True}),
        resposta_json({"visibility": "public", "has_issues": True}),
        resposta_json([issue()]),
    ]) as http:
        assert len(buscar_vagas.buscar_vagas(config, agora=AGORA)) == 1
    assert http.call_count == 4
    assert all(chamada.args[0].get_header("Authorization") is None for chamada in http.call_args_list)
    assert "Não foi possível consultar brasil/indisponivel" in capsys.readouterr().err


def test_robo_combina_csv_manual_e_busca_aplicando_filtros_e_sem_gravar(tmp_path, monkeypatch, capsys):
    pasta = Path(robo.__file__).parent
    config = json.loads((pasta / "config.example.json").read_text(encoding="utf-8"))
    config.update(CONFIG)
    (tmp_path / "config.example.json").write_text(json.dumps(config), encoding="utf-8")
    vaga = buscar_vagas.vaga_da_issue(issue(), FONTE, AGORA.date(), {"metalfrio"})
    csv_texto = (
        "empresa,cargo,email,local,modalidade,link,descricao\n"
        "Empresa Manual,Analista de SQL,rh@manual.invalid.com,Remoto,Remoto,https://manual.invalid/,\n"
    )
    csv = tmp_path / "vagas.csv"
    csv.write_text(csv_texto, encoding="utf-8")
    historico = tmp_path / "enviadas.json"
    historico_texto = json.dumps([{"empresa": "Outro Nome", "email_sha256": robo.chave_email("rh@anterior.invalid.com")}])
    historico.write_text(historico_texto, encoding="utf-8")
    monkeypatch.setattr(robo, "PASTA", tmp_path)
    monkeypatch.delenv("VAGAS_CSV", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    vagas_publicas = [
        vaga,
        dict(vaga, empresa="Duplicada", email="rh@duplicada.invalid.com"),
        dict(vaga, empresa="Já enviada", email="rh@anterior.invalid.com", link=vaga["link"] + "3"),
        dict(vaga, empresa="Fora da área", cargo="Gerente Comercial", descricao="", link=vaga["link"] + "4"),
    ]
    with patch.object(buscar_vagas, "buscar_vagas", return_value=vagas_publicas), patch.object(robo.smtplib, "SMTP_SSL") as smtp:
        robo.rodar(enviar=False, buscar=True)
        smtp.assert_not_called()
    saida = capsys.readouterr().out
    assert "Busca pública: 1 vaga(s) nova(s) compatível(is)." in saida
    assert "- Empresa Manual: Analista de SQL\n- Equipe Exemplo: Analista de BI" in saida
    assert "- Duplicada" not in saida and "- Já enviada" not in saida and "- Fora da área" not in saida
    assert csv.read_text(encoding="utf-8") == csv_texto
    assert historico.read_text(encoding="utf-8") == historico_texto
