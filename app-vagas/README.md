# Próximo passo — vagas de TI

Catálogo público em português e painel pessoal privado, responsivos. A seleção privada mais recente é de **11/12/2026**. O currículo original e sua geração de PDF não são alterados.

## Compartilhar o catálogo e manter contas separadas

- **`/`**: catálogo aberto, sem login, com vagas presenciais, híbridas e remotas no Brasil ([Portal Gupy](https://portal.gupy.io/), [SmartRecruiters](https://developers.smartrecruiters.com/docs/posting-api) e as duas primeiras páginas do [quadro oficial da Metalfrio no Pandapé](https://metalfriosolutions.pandape.infojobs.com.br/)), além das remotas de Remotive/Jobicy elegíveis para Brasil/LATAM/global. A busca combina com filtros por área, modalidade, estado e cidade. Escolha uma UF para listar suas cidades ou selecione **Remoto** no filtro de estado para ver vagas remotas. Não equivale a uma seleção personalizada, verificação manual ou cobertura de todos os sites; as fontes e os links originais permanecem visíveis.
- **Cobertura do catálogo público**: buscas nacionais no Portal Gupy (até 90 vagas por termo), buscas adicionais na capital e no estado de São Paulo e consultas dedicadas a Guarulhos, Osasco, Barueri, Santo André, São Bernardo do Campo, Campinas e Jundiaí. Além de logística, operações, administrativo, comercial, financeiro, RH, atendimento, dados e desenvolvimento, as buscas nacionais e na capital incluem marketing, design e automação. O catálogo também consulta até 100 vagas no Brasil por quadro público da SmartRecruiters: Louis Dreyfus Company, Bosch, Expeditors, Syngenta, Eurofins, SGS, Coface, Sika, QIMA e Continental. Anúncios sem localização brasileira identificável são descartados. As consultas são feitas em paralelo com limite de concorrência e cache de até seis horas; se uma fonte falhar, as demais continuam disponíveis.
- **Visitante sem conta**: salva e acompanha vagas exclusivamente em `proximo-passo.visitante.v1` neste navegador; pode baixar backup. Não lê/escreve a chave antiga de Jefferson nem chama sua API de sincronização/IA.
- **Criar conta / Entrar**: nome, usuário sugerido automaticamente a partir do nome (editável, 3–30 caracteres ASCII, começando por letra) e senha de 6–128 caracteres. O login sugerido é mostrado antes do envio; se já existir, escolha outro. Erros aparecem em português no campo correspondente antes do POST e não apagam a senha; ela é limpa após sucesso ou ao fechar o diálogo. Nomes de usuário reservados, incluindo `jefferson`, não podem ser cadastrados. Não existe recuperação por e-mail nesta versão: guarde a senha. O modo sem conta continua funcionando se o Blob estiver indisponível.
- **`/painel`** (ou `/painel/`): painel de Jefferson, aberto ao entrar pelo catálogo com seu usuário e a senha existente em `APP_PASSWORD`. Preserva `jefferson.vagas.v1`, o documento original `proximo-passo/state-v1.json`, as nove vagas iniciais, vagas diárias, notas, candidaturas e IA. O app de Tela de Início usa `/painel`; o acesso direto por Basic Auth continua disponível, sem link ou menção pessoal no catálogo público.
- **Informações públicas:** o rodapé leva a `/termos`, `/privacidade` e ao suporte `jeff2008jl@gmail.com`. O catálogo inclui metadados Open Graph/Twitter com URLs absolutas da produção e a imagem pública `/social-preview.png` (1200×630). As páginas e a imagem não exigem conta; compartilhar o catálogo não inclui dados pessoais de visitantes.
- **`/meu-painel`**: abre automaticamente após entrar ou criar uma conta de visitante. A conta usa a mesma lista de vagas nos dois lugares: salve vagas públicas ou adicione oportunidades manualmente, acompanhe status e notas, exporte/importe o backup de vagas e acesse **Meu currículo + IA** (5 tentativas por dia). O tema Claro, Escuro ou Personalizado fica salvo por conta no navegador. O painel não recebe as vagas nem o currículo do painel privado.

As contas usam scrypt (`N=16384`, `r=8`, `p=1`, salt aleatório por conta), nunca senha em texto puro. Sessões opacas de 256 bits ficam em cookie HttpOnly/SameSite=Lax/Secure em produção; apenas hashes dos tokens vão ao Blob. Expiram em 7 dias e são revogadas no logout; até 10 dispositivos/sessões por conta. Cinco senhas erradas bloqueiam tentativas por um minuto, em estado persistido com ETag. A verificação de senha tem dois slots por processo; não é proteção distribuída contra grandes volumes de cadastros.

Contas ficam em `proximo-passo/accounts/<usuario>.json` e vagas em `proximo-passo/members/<usuario>/state-v1.json`, no **mesmo Blob privado já conectado**. Os caminhos são construídos no servidor a partir da sessão, nunca de parâmetros do cliente. `X-Account` e a cópia local usam uma chave por cadastro (o usuário para contas anteriores), para que uma aba antiga ou um novo cadastro com o mesmo usuário não reutilize dados de outra conta. As mesmas mesclas/ETags do painel preservam dados em dois aparelhos e exclusões offline. Vagas salvas sem conta ficam separadas das contas conectadas.

**Excluir minha conta** exige confirmar a senha da conta de visitante. Remove a conta, todas as suas sessões, vagas e currículo (incluindo PDF) do Blob privado, além da cópia da conta neste navegador. Não afeta as vagas salvas em modo anônimo nem o painel de Jefferson.

`GET /api/catalog` é público. Cadastro/login/logout, `/api/account/delete`, `/api/member/sync` e `/api/member/resume*` exigem cabeçalho próprio e rejeitam cross-site; escritas exigem JSON, e exclusão de conta e rotas de membros também exigem sessão. Sessões de visitantes **não** autorizam `/api/sync`, `/api/resume*`, `/curriculo.pdf`, `/seed.js` ou o painel privado de Jefferson. Essas rotas continuam exigindo sua senha exclusiva. Sem `APP_PASSWORD`, o Vercel recusa as rotas privadas de Jefferson, mas mantém o catálogo público e o painel de contas. Nenhuma chave nova ou banco adicional é necessário; contas/sessões aumentam operações no Blob, então acompanhe a quota Hobby. Preview deve usar outro store.

## Executar

Requer **Python 3.10+** e ReportLab para gerar os PDFs adaptados. HTML, CSS e módulos JavaScript são os arquivos de produção, sem build ou dependências npm.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python server.py --port 8765
```

Abra `http://localhost:8765`. Execute dentro de `app-vagas`. A porta pode ser trocada com `--port`; por padrão, o servidor aceita apenas conexões locais em `127.0.0.1`. `/healthz` é a rota de saúde. `npm start` é um atalho opcional quando Node está disponível. O cabeçalho da API impede requisições cross-origin do navegador, mas não é autenticação: não exponha o processo diretamente à rede. No Devin App, use `--host 0.0.0.0` somente atrás do proxy autenticado da Devin.

Para publicar na **Vercel Hobby**, com link independente e senha própria, siga [VERCEL.md](./VERCEL.md). A raiz de deploy é a do repositório (`./`), não `app-vagas/`.

## Funcionalidades

- **Busca independente da Devin:** ao abrir, consulta `GET /api/jobs` (autenticado) e adiciona novas vagas; o botão **Atualizar vagas** repete a atualização. O servidor consulta as APIs públicas da [Gupy](https://portal.gupy.io/), [SmartRecruiters](https://developers.smartrecruiters.com/docs/posting-api), [Remotive](https://github.com/remotive-com/remote-jobs-api) e [Jobicy](https://jobicy.com/jobs-rss-feed), com atribuição e link para o anúncio da fonte. Sem scraping, chave extra, candidatura automática ou envio de dados pessoais aos portais.
- **Cobertura limitada e explícita:** oportunidades nas quatro áreas do painel, remotas elegíveis para o Brasil ou híbridas/presenciais na capital paulista. Exclui Metalfrio, cargos explicitamente sênior e prazos vencidos informados. Não cobre todos os sites, vagas só nos EUA/Europa, LinkedIn ou Indeed; anúncios de nível/idioma incompatíveis ainda podem passar e exigem revisão. Remotive atrasa os anúncios em 24h; Jobicy retorna a janela pública de sete dias. Pode haver zero novidades.
- **Atualização segura:** os caches do navegador e do processo duram seis horas; o botão também reutiliza consulta recente. O painel compartilha as consultas por fonte com o catálogo no mesmo processo, mas não entre instâncias Vercel. São até 16 consultas em paralelo, com timeout de 6s para Gupy/SmartRecruiters e 10s para Remotive/Jobicy, até 5 MB por fonte e até 4 MB na resposta do painel. Falha parcial é mostrada; falha total não altera a lista. Nenhuma URL fornecida pelo usuário é buscada pelo servidor.
- **Histórico preservado:** a atualização somente acrescenta novos registros (até 2.000 totais); nunca atualiza/remove vaga existente, status, data de candidatura, notas, mensagem ou cadastro manual. Deduplica por ID, URL sem parâmetros de rastreamento e empresa/cargo. Exclusões são lembradas em `dismissedFeedKeys` no mesmo backup versão 1; backups antigos seguem válidos. Importar substitui também esse histórico. Reler armazenamento ao terminar a rede preserva edições feitas durante a consulta; importação ou mudança de aba durante a busca adia a mescla.

- Busca sem distinção de acentos, filtros combinados de modalidade, área e status e ordenação por recomendação, prazo, publicação ou empresa.
- Áreas: Dados e BI, Automação e Processos, Desenvolvimento e Logística/Operações.
- Modalidades múltiplas são preservadas: HR Path aparece em Remoto e Híbrido. Os detalhes de visitas e dias presenciais continuam visíveis.
- **Candidatura em um clique:** “Candidatar” abre o portal e registra Aplicada, com data local de acompanhamento. A vaga sai da tela inicial “Novas vagas” e aparece em Candidaturas, preservando notas e histórico. Não envia a candidatura nem confirma o envio: conclua no site da empresa. É possível desfazer no aviso ou voltar o status para Nova. “Ver vaga” não muda status, inclusive em entrevistas e anúncios com prazo encerrado. Candidaturas anteriores/externas precisam ser marcadas como Aplicada manualmente uma vez.
- Status Nova, Aplicada, Entrevista e Recusada, edição de vagas, cadastro e anotações pessoais. O resumo “Oportunidades salvas” permite ver todos os status; os outros resumos abrem a aba compatível.
- Exclusão de vaga com confirmação dentro do app; validação de campos em português, abaixo dos campos. A data de candidatura só é criada ao marcar Aplicada, sem inventá-la em recusa/entrevista direta.
- Contador do título e opções de status acompanham a aba atual. Prazos de até cinco dias recebem destaque; com prazo vencido, o botão muda para Ver vaga para conferir disponibilidade no portal.
- Mensagem completa e botão de cópia em cada vaga. Os links oficiais abrem em outra aba; o envio da candidatura continua sendo feito pelo usuário no portal da empresa.
- Download direto do `curriculo.pdf` na raiz deste repositório, correspondente a `https://raw.githubusercontent.com/jeff2008JsJ/Curriculo/main/curriculo.pdf`. O servidor envia `Content-Disposition: attachment` para forçar o download, sem depender de CORS de terceiros.

Ao clicar em **Atualizar vagas**, o painel mostra uma confirmação visível mesmo quando não há novidades ou a consulta recente é reutilizada. O resultado informa quantas vagas foram adicionadas, o horário da consulta e quando houve cache (até seis horas, para respeitar as fontes). Zero vagas novas não significa falha: oportunidades já salvas não são duplicadas. Falhas também aparecem no aviso, sem apagar vagas, status ou notas. A busca automática ao abrir não dispara esse aviso flutuante.

## Instalar no iPhone

Abra o App no Safari, entre se solicitado e escolha **Compartilhar → Adicionar à Tela de Início → Adicionar**. Se houver **Abrir como App da Web**, deixe ativado. O ícone próprio **Próximo passo** abre em modo standalone, sem a barra do Safari; `viewport-fit=cover` e safe-area protegem o conteúdo do recorte da câmera e do indicador inferior, em ambas as orientações. Não é um aplicativo da App Store e requer internet.

Antes de instalar, exporte um backup. O app da Tela de Início pode usar armazenamento/login separados do Safari; entre novamente no mesmo endereço. Com a nuvem configurada, a lista será reunida automaticamente; sem nuvem, importe o backup se necessário. O manifest usa credenciais da sessão porque o App é autenticado; ícones PNG de 180/192/512 px e metadados Apple são servidos explicitamente pelo backend. Não há service worker nem cache offline de currículo, dados pessoais ou respostas da IA. As instruções também estão em **Como usar o painel**.

## Gemini no servidor

**Preparar currículo com IA** em cada vaga abre uma versão preenchida a partir do `index.html` original. Cole opcionalmente a descrição (até 12.000 caracteres) e escolha **Adaptar com IA** para sugerir um resumo e destacar habilidades verificadas. Experiências, projetos, formação e contatos são copiados da fonte. Revise/edite todo o texto, copie ou baixe TXT/PDF. O PDF adaptado pode ter mais páginas; o original continua intacto.

Defina `GEMINI_API_KEY` **somente no ambiente do processo Python**. No Devin, vincule `secret:org:GEMINI_API_KEY` ao `env` da execução. Nunca escreva a chave no código, em arquivos `.env`, em argumentos da linha de comando ou no frontend. O modelo é `gemini-3.5-flash-lite`, pela API REST oficial `generateContent`, sem SDK. O modelo 2.5 recusou o acesso desta conta e recomendou o 3.5 Flash Lite.

Abrir o diálogo e baixar PDF não chamam Gemini. Só **Adaptar com IA** envia o conteúdo profissional do currículo e cargo/empresa/área/aderência/descrição da vaga ao Google. Nome e contatos do cabeçalho não entram no prompt; notas pessoais e mensagens de apresentação também não são encaminhadas. Não há cadastro automático em portais. A resposta é uma sugestão para revisão humana; o texto da vaga não é tratado como instrução. A lista de habilidades é validada contra a fonte original.

Sem chave, erro/quota, timeout, resposta inválida, habilidades inventadas ou bloqueio do modelo: a API retorna uma versão preenchida com o currículo base em modo `fallback`; a interface avisa que não houve adaptação por IA. Edição e downloads continuam disponíveis. Falha de rede não apaga o texto aberto. Há até 2 chamadas simultâneas por processo e nenhum limite de tentativas no painel privado, com timeout de 35 segundos, JSON estruturado e limites de entrada/saída. O App é protegido pela autenticação da Devin; a API não habilita CORS e exige JSON + cabeçalho próprio. Erros upstream e segredos não são enviados ao navegador.

No catálogo, visitantes com conta podem salvar um PDF com texto (até 2 MB e 12 páginas), colar o currículo ou usar **Meu currículo → Montar com IA**. O Gemini organiza as seções profissionais conforme o objetivo sem acrescentar informações; o rascunho só é salvo após revisão e confirmação. Use **Baixar PDF** para baixar uma cópia do texto salvo. Em qualquer vaga, **Currículo e carta com IA** permite adaptar o currículo ou gerar uma carta de apresentação pronta para revisar, copiar ou baixar em PDF. Na carta, o Gemini seleciona os trechos relevantes, e o app só inclui fatos presentes no currículo. Montar, adaptar e gerar cartas compartilham cinco tentativas por dia por conta (horário de Brasília). O catálogo e **Meu painel** usam o currículo privado da conta; o painel de Jefferson usa seu currículo original e não tem esse limite.

Rotas: `POST /api/resume/base` preenche sem IA, `POST /api/resume` adapta com fallback, `POST /api/resume/pdf` gera em memória o texto revisado (30–24.000 caracteres, até 400 linhas). Corpos limitados a 100 KB. Textos são escapados no PDF, nunca HTML ativo. A fonte é o `index.html` na raiz, sem duplicação dos fatos profissionais.

## Sincronização entre aparelhos

Com um **Vercel Blob privado** conectado e `BLOB_READ_WRITE_TOKEN` no servidor, o painel sincroniza candidaturas, status, datas, mensagens, anotações, vagas manuais e exclusões. Abra **o mesmo domínio e login** no celular e computador. O cartão **Seus aparelhos conectados** distingue sincronizado, pendente e não configurado; **Salvo neste navegador** confirma apenas a cópia local.

A primeira conexão faz uma **união**, nunca substitui o aparelho por uma nuvem vazia. Campos diferentes são mesclados; conflitos no mesmo campo usam a revisão mais recente (contador lógico + desempate determinístico). Alterações legadas usam as datas já registradas; a seleção padrão de um aparelho novo não apaga uma candidatura existente. Exclusões têm tombstones e não ressuscitam por uma cópia offline; importar explicitamente a vaga novamente pode restaurá-la. O histórico acompanha o backup versão 1; backups antigos continuam aceitos. Importar substitui a lista e essa escolha também se propaga aos aparelhos conectados.

Backups anteriores à nuvem não registravam a revisão de cada campo: um status Nova sem candidatura ou texto vazio pode ser padrão ou uma limpeza intencional. Na primeira migração, a escolha conservadora é preservar candidatura/texto não vazio do outro aparelho; se era uma correção intencional, refaça-a uma vez após a união. Depois da migração, voltar a Nova ou apagar notas/mensagens tem revisão explícita e sincroniza normalmente. A identidade é o ID estável da vaga, não empresa/cargo/link: anúncios salvos com IDs distintos mantêm históricos separados, mesmo que pareçam semelhantes. A deduplicação não destrutiva da descoberta de novos feeds continua inalterada.

Sincroniza ao abrir, voltar ao painel, reconectar, 1 segundo após alterações e a cada **2 minutos com a aba visível**. Não funciona em segundo plano com o app fechado. Dados são salvos localmente antes do envio; falhas de rede/configuração, corrupção, quota, conflitos persistentes ou limite de 3 MB por estado mantêm a cópia local e indicam pendência. Não limpe o navegador antes de ver **Sincronizado** ou exportar o backup. A união acima de 2.000 vagas falha sem truncar nenhum lado.

`GET/POST /api/sync` exige a autenticação e proteção cross-site do painel. O servidor só acessa um caminho fixo no Blob privado, lê da origem sem cache e grava com ETag/`x-if-match` (criação sem overwrite). Escritas concorrentes recebem 409; o cliente relê/mescla/tenta de novo. Não depende de locks de processo. Sem token, não chama o Blob. Há consumo da quota Hobby de operações/armazenamento; acompanhe em Vercel Storage, sem contratar Pro para este fluxo. Preview e produção devem usar stores diferentes para isolar dados reais. Provisionamento: [VERCEL.md](./VERCEL.md#sincronização-opcional-com-vercel-blob-privado).

## Persistência e privacidade

No painel de Jefferson, vagas e status ficam no **localStorage deste navegador e origem**, sob a chave `jefferson.vagas.v1`. Com Blob privado configurado, há também uma cópia compartilhada na nuvem; sem ele, o funcionamento continua local. Não há telemetria. As alterações sobrevivem a recargas; abas da mesma origem recebem atualizações. Dados do usuário não são gravados no git. Versões adaptadas e descrições coladas não entram no backup/sincronização: no painel, baixe TXT/PDF para guardar; no catálogo, copie o resultado antes de fechar. O currículo original salvo por um visitante fica no Blob privado, não no localStorage. O envio explícito de conteúdo profissional ao Gemini é descrito acima e na interface.

Use **Exportar backup** para guardar todas as vagas, mensagens, notas e status. **Importar** valida o arquivo e pede confirmação em um modal em português antes de substituir os dados; não mescla listas e rejeita backups com zero vagas. Uma lista vazia após exclusões explícitas continua válida no armazenamento local. Dados corrompidos não são silenciosamente sobrescritos nem substituídos por uma nova seleção. Uma falha de gravação é informada sem alegar sucesso. Limpar os dados do navegador remove o acompanhamento; mantenha um backup.

`public/seed.js` contém a seleção inicial e as seleções diárias verificadas do painel privado. Ao abrir o painel, as seleções diárias acrescentam oportunidades após a primeira tentativa de sincronização, sem alterar o histórico. Vagas duplicadas, descartadas ou vencidas não são acrescentadas. Os requisitos e ressalvas aparecem no campo de aderência; os prazos são exibidos quando divulgados. A disponibilidade de vagas pode mudar depois da verificação.

## Verificação

Requer Node 20+ apenas para os testes, sem `npm install`:

```sh
npm test
.venv/bin/python -m unittest discover -s tests -p 'test_*.py'
```

Os testes Node cobrem seleção, persistência e backups, corrupção/erros, URLs, busca, filtros e datas locais. Os testes Python cobrem a fonte do currículo, validação de entrada/saída, Gemini simulado, fallback, limites, PDF editado e endpoints reais em porta efêmera. O servidor expõe apenas arquivos listados explicitamente, nunca código Python, diretório git ou ambiente.

## Publicação

No Devin App, use `.venv/bin/python server.py --host 0.0.0.0 --port PORTA`, com a chave vinculada ao ambiente do processo e acesso somente pelo proxy autenticado. O endereço é protegido pelo acesso ao App na Devin; não é um site público sem autenticação. Visitas podem acordar esta sessão. Arquivar/encerrar a sessão gerenciadora deixa o App indisponível até ser reativado ou republicado.

O layout usa o estilo **workbench** com a fonte Segoe UI e as cores `#1f3a5f`/`#2e75b6` do `index.html` do currículo.
