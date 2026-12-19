# Robô de candidaturas

O robô combina vagas que você já revisou com uma busca opcional em anúncios públicos e prepara candidaturas em português com o `curriculo.pdf` da raiz em anexo. Ele não altera o currículo e não depende do `app-vagas/` nem da Vercel.

## Prepare a lista e simule

1. Use Python 3.12 e abra um terminal na pasta `robo-candidaturas/`.
2. Use `vagas.exemplo.csv` como referência para preencher o `vagas.csv`, que começa só com o cabeçalho. As colunas são `empresa,cargo,email,local,modalidade,link,descricao`. Um campo com vírgula deve ficar entre aspas. Inclua apenas vagas abertas cujo canal de candidatura aceite currículo por e-mail.
3. Rode `python robo.py` ou `python robo.py --dry-run`. A simulação lista as vagas selecionadas sem chamar o Gmail ou o Gemini e sem alterar o histórico. Para experimentar com os exemplos no Linux, rode `VAGAS_CSV="$(cat vagas.exemplo.csv)" python robo.py --dry-run`. Esses endereços são ignorados no modo de envio.

O nome padrão da assinatura é **Jerfferson de Carvalho Santos**, como no currículo. Para personalizar, copie `config.example.json` para `config.json` e ajuste `nome` e, opcionalmente, `telefone`. Um valor não vazio de `CANDIDATO_NOME` tem prioridade; se estiver ausente ou em branco, vale o nome local ou, na falta dele, o padrão. Você também pode usar `CANDIDATO_TELEFONE` no ambiente. Não publique a lista de contatos reais no repositório: use a cópia local sem adicioná-la ao Git ou passe o CSV pela variável de ambiente `VAGAS_CSV`.

O robô busca no cargo e na descrição termos de Dados, BI, Automação, Excel, VBA, SQL, Power BI e Python, sem distinguir maiúsculas e acentos. Ele ignora e-mails inválidos, bloqueia sempre a Metalfrio e não repete empresas nem endereços já registrados. A opção `limite_diario` limita cada rodada de 1 a 5 envios; rodadas adicionais não podem ultrapassar 5 envios no mesmo dia, considerando a data do sistema (UTC no GitHub Actions).

## Busque vagas públicas

- Rode `python buscar_vagas.py` para consultar as fontes e contar os anúncios elegíveis, sem enviar e-mails.
- Rode `python robo.py --buscar-vagas --dry-run` para simular a rodada com a lista manual primeiro e os anúncios públicos depois. O resumo informa quantas vagas novas da busca passaram nos filtros, mesmo se sobrarem menos vagas na cota do dia. A busca não sobrescreve o CSV manual nem grava os anúncios coletados: a cada rodada, só usa os que a API ainda lista como abertos.

A busca consulta issues abertas de [Backend Brasil](https://github.com/backend-br/vagas), [Frontend Brasil](https://github.com/frontendbr/vagas), [React Brasil](https://github.com/react-brasil/vagas), [QA Brasil](https://github.com/qa-brasil/vagas), [PHP BR](https://github.com/phpdevbr/vagas) e [.NET Brasil](https://github.com/dotnetdevbr/vagas). Ajuste `fontes_github` e `idade_maxima_vaga_dias` (padrão: 30) em `config.json` para mudar as fontes e a janela. O robô consulta até três páginas de 100 issues por fonte, da mais recente para a mais antiga. Ele só aceita anúncios remotos ou situados em São Paulo/SP (inclusive híbridos em São Paulo), que indiquem explicitamente um e-mail de candidatura e passem nos filtros de palavras-chave, bloqueio e histórico. Anúncios que indicam apenas um formulário ou um e-mail genérico de contato não servem.

O token `GITHUB_TOKEN` é opcional no terminal; a API anônima tem um limite menor de chamadas. Se uma fonte falhar, o robô segue com as outras e com a lista manual. Nenhum novo secret precisa ser configurado no GitHub Actions.

## Envie pelo Gmail

1. Ative a [verificação em duas etapas](https://myaccount.google.com/signinoptions/two-step-verification) na Conta Google.
2. Crie uma [senha de app](https://myaccount.google.com/apppasswords) para o robô. Se essa opção estiver indisponível, verifique as regras de segurança da conta com o suporte do Google ou o administrador do Workspace.
3. Configure `GMAIL_USER` com seu endereço Gmail e `GMAIL_APP_PASSWORD` com a senha de app. Não use sua senha normal e não salve a senha de app em arquivos ou no Git. O robô usa `smtp.gmail.com` com TLS na porta 465.
4. Confira a simulação novamente; quando quiser enviar, execute `python robo.py --enviar`.

`GEMINI_API_KEY` é opcional. Ela permite ao Gemini personalizar uma frase do e-mail usando somente o nome do candidato, a empresa, o cargo e a descrição da vaga. O PDF, o endereço do destinatário e o telefone não são enviados ao Gemini. Sem chave, se a API falhar ou se a frase não passar na validação, o robô usa o texto padrão.

## GitHub Actions

Em **Settings → Secrets and variables → Actions**, configure os dois segredos obrigatórios: `GMAIL_USER` e `GMAIL_APP_PASSWORD`. `CANDIDATO_NOME`, `CANDIDATO_TELEFONE` e `GEMINI_API_KEY` são opcionais. A lista de vagas pode vir do segredo opcional `VAGAS_CSV` (conteúdo completo do CSV, com cabeçalho); sem ele, o workflow lê `vagas.csv`.

Acesse **Actions → Robô de candidaturas → Run workflow** na branch `main`. O workflow combina o CSV com a busca pública usando o token fornecido pelo GitHub. A opção padrão é `dry-run`; selecione `enviar` apenas para uma rodada real. A execução diária está prevista para **12:23 UTC (9h23 em Brasília)** e também começa em modo de simulação. Depois de revisar a configuração, crie a variável do repositório `ROBO_ENVIO_AGENDADO` com valor `true` para ativar o envio real agendado. Remova a variável para voltar a apenas simular.

O arquivo `enviadas.json` guarda o nome da empresa, a data e uma impressão SHA-256 do endereço (sem gravar o endereço em texto aberto). O robô registra os envios aceitos e marca recusas permanentes do destinatário como `falha`, sem repetir o contato nem consumir a cota da rodada. Como o repositório é público, nomes de empresas e datas registrados também ficam públicos. Quando o histórico mudar, o workflow tenta gravá-lo em `main`. Se o GitHub bloquear o push ou uma rodada for interrompida, confira a pasta **Enviados** do Gmail e reconcilie o histórico antes de tentar novamente. Não use o envio local em paralelo com o GitHub Actions: mantenha uma única fonte de histórico.

### Agendamento local (opcional)

No Linux, use `crontab -e` e, por exemplo, `0 10 * * * /usr/bin/python3 /caminho/Curriculo/robo-candidaturas/robo.py --dry-run`. No Windows, crie uma tarefa diária no **Agendador de Tarefas**: use o caminho do `python.exe` como programa e o caminho absoluto de `robo.py` entre aspas, seguido de `--dry-run`, como argumentos. Configure as credenciais no ambiente da conta que executará a tarefa antes de trocar `--dry-run` por `--enviar`.

## Testes

```sh
python -m pip install -r requirements.txt
python -m pytest -q
```

Os testes simulam a busca no GitHub, o SMTP e o Gemini: não enviam e-mails e não exigem segredos.
