# Publicar na Vercel Hobby

O plano **Hobby é gratuito para uso pessoal**, dentro dos limites da Vercel, e fornece um endereço `vercel.app`, sem comprar domínio. **Gemini tem quota e cobrança próprias**: hospedar de graça não garante chamadas gratuitas de IA. Não é necessário contratar Pro para este app.

## Publicação pelo navegador

**Catálogo compartilhável e contas:** após publicar esta revisão, a raiz `/` é pública e o painel de Jefferson passa a `/painel` com a mesma senha. Cadastro/login dos visitantes usam o Blob privado existente; preserve `APP_PASSWORD`, `GEMINI_API_KEY` e `BLOB_READ_WRITE_TOKEN`. Não há variável extra. Senhas usam scrypt e sessões de 7 dias são HttpOnly/Secure/SameSite; o catálogo não oferece a IA ou o currículo de Jefferson. Dados e credenciais das contas ficam em caminhos privados separados do documento original. Não copie contas de Production para Preview e acompanhe a quota de operações do Blob. O deploy inclui `accounts.py` explicitamente.

1. Use a branch `main` com as alterações desejadas incorporadas antes de importar o projeto. Este procedimento não mescla PRs automaticamente.
2. Entre em [vercel.com/signup](https://vercel.com/signup) usando **Continue with GitHub**. Escolha a conta pessoal/plano **Hobby**, não Pro nem teste do Pro.
3. Abra [vercel.com/new](https://vercel.com/new), encontre **jeff2008JsJ/Curriculo** e clique em **Import**. Se não aparecer, autorize a integração GitHub da Vercel para esse repositório.
4. Mantenha **Root Directory = `./` (raiz do repositório)** e **Framework Preset = Other**. **Não selecione `app-vagas` como raiz.** A raiz contém o currículo original, o entrypoint Python e `vercel.json`. A configuração já deixa Build Command vazio e usa `app-vagas/public` como Output Directory; não use `npm start` nem inicie um servidor manualmente.
5. Em **Environment Variables**, adicione para **Production** (e Preview se quiser testar previews):

   | Nome | Valor |
   | --- | --- |
   | `GEMINI_API_KEY` | Sua chave Gemini, obtida no [Google AI Studio](https://aistudio.google.com/apikey). Cole somente nesse campo da Vercel; nunca no código ou no chat. |
   | `APP_PASSWORD` | Uma senha longa e exclusiva escolhida por você. Protege o painel e a quota da IA; não é a senha do Google/GitHub/Devin. |

   Marque como **Sensitive**, quando a interface permitir. A variável `VERCEL` é definida pela própria plataforma. Não é necessário cadastrá-la.
6. Clique em **Deploy** e aguarde o resultado. Abra a URL de **Production** que a Vercel fornecer. No pedido de acesso do navegador, informe **usuário `jefferson`** e a senha escolhida em `APP_PASSWORD`. Não há login da Devin. O nome final do domínio depende da disponibilidade; nenhum link Vercel foi criado por esta preparação.
7. Teste o painel, o download do currículo original e **Preparar currículo com IA → Adaptar com IA**. Se não houver chave/quota válida, o app avisa e mantém preenchimento base e edição; isso não significa que a IA funcionou. Depois de alterar qualquer variável, faça **Deployments → Redeploy** para aplicá-la.

## Levar suas vagas para o novo endereço

Ao mudar de domínio (por exemplo, do preview Devin para a Vercel), use **Exportar backup** no endereço antigo e **Importar** no novo. Dados de outra origem não são lidos automaticamente. Depois de configurar o Blob privado abaixo, os aparelhos que abrem **o mesmo endereço Vercel** reúnem seu histórico automaticamente, inclusive os dados locais anteriores à sincronização. Rascunhos de currículo não entram no backup/nuvem: baixe-os separadamente em TXT/PDF.

No iPhone, abra o novo endereço no Safari, entre com o usuário/senha do painel e use **Compartilhar → Adicionar à Tela de Início**. O ícone é independente do anterior da Devin. Se pedir acesso novamente, use as mesmas credenciais; com a nuvem ativa, aguarde **Sincronizado entre seus aparelhos**. Sem nuvem, importe o backup se necessário.

## Sincronização opcional com Vercel Blob privado

1. Abra o projeto **proximo-passo** na [Vercel](https://vercel.com/dashboard), depois **Storage → Create Database → Blob** (ou **Connect Store** para um store privado existente). Use o plano Hobby, sem assinar Pro. Escolha acesso **Private**, não Public, e uma região próxima à função Python.
2. Conecte o store **somente a Production**. A conexão fornece `BLOB_READ_WRITE_TOKEN` nas variáveis server-side do projeto. Não coloque esse token em variáveis `PUBLIC_*`, código ou chat. Para testar Preview, conecte **outro store privado**; usar o mesmo token compartilha candidaturas e exclusões reais entre ambientes.
3. Preserve `APP_PASSWORD` e `GEMINI_API_KEY` já configuradas. Faça **Deployments → Redeploy**, usando a versão que inclui `/api/sync`. Sem a conexão GitHub, o deploy continua via CLI a partir da raiz: `. ~/.nvm/nvm.sh` e `vercel --prod`; apenas push no Git não publica nesse caso.
4. Antes da primeira abertura, exporte backup em **cada aparelho**. Abra `https://proximo-passo-one.vercel.app` com o login existente no celular e computador, aguarde **Sincronizado entre seus aparelhos** e confira uma candidatura/anotação em ambos. A nuvem começa vazia e é preenchida pela união dos históricos locais, não pela substituição deles.
5. Acompanhe as quotas Hobby no painel Storage. O app consulta apenas com a aba visível (a cada 2 minutos, além das ações/retorno à aba) e evita escritas sem mudanças. Sem token, o painel mostra **sincronização não configurada** e continua com localStorage; erro de rede/quota mantém pendência e não apaga a lista local.

O documento fixo é `proximo-passo/state-v1.json`, privado, com no máximo 3 MB. A API usa ETag/conditional writes na origem (`?cache=0`) para não perder uma gravação concorrente. Não há dependência Python extra nem necessidade de um banco pago. Documentação: [Blob privado](https://vercel.com/docs/vercel-blob/using-blob-sdk#private-blobs), [conditional writes](https://vercel.com/docs/vercel-blob#conditional-writes), [quotas](https://vercel.com/docs/vercel-blob/usage-and-pricing).

## Ativar Carreira Plus por Pix

1. Para vender em produção, use um plano que permita uso comercial. O [plano Hobby da Vercel](https://vercel.com/legal/terms#4-hobby-plan) só permite uso pessoal ou não comercial; mantenha o Pix desativado no Hobby.
2. Na aplicação do Mercado Pago, configure o Pix do [Checkout Transparente](https://www.mercadopago.com.br/developers/pt/docs/checkout-api-payments/integration-configuration/integrate-pix). Na Vercel, defina `MERCADO_PAGO_ACCESS_TOKEN` como variável sensível somente do servidor e faça redeploy. Sem ela, o catálogo exibe **Em breve** e continua funcionando normalmente.
3. Para confirmar pagamentos mesmo com a tela de compra fechada, configure o tópico **Pagamentos** nos [Webhooks](https://www.mercadopago.com.br/developers/pt/docs/checkout-api-payments/additional-content/your-integrations/notifications/webhooks), com a URL `https://proximo-passo-one.vercel.app/api/pix/webhook`. Salve a assinatura secreta em `MERCADO_PAGO_WEBHOOK_SECRET` na Vercel e faça redeploy. Sem o segredo, o app só confirma pelo botão de verificação e pela consulta automática da tela de compra.
4. Use credenciais e Blob separados de produção para validar. A cobrança única de R$ 9,90 libera 20 créditos de IA após confirmação do Mercado Pago. O saldo não expira, usa um documento privado separado por conta e é debitado após as cinco tentativas grátis do dia. O CPF e o e-mail do pagador são enviados diretamente pelo servidor ao Mercado Pago e não são gravados no Blob.

## Como funciona

- `api/index.py` exporta a mesma classe `Handler` usada por `app-vagas/server.py`, no formato `BaseHTTPRequestHandler` suportado pela Vercel. Não há Flask/FastAPI nem servidor persistente adicional.
- `vercel.json` encaminha **todas** as rotas ao handler antes de servir arquivos. Só os caminhos explicitamente permitidos em `server.py` são servidos; os documentos/configurações internos nunca são públicos. As rotas pessoais exigem senha, e as rotas de currículo do visitante exigem sua sessão.
- O pacote inclui o `index.html` e `curriculo.pdf` originais, além dos arquivos do app, sem copiá-los ou alterar os fatos do currículo. `requirements.txt` da raiz declara as dependências diretamente para o build Vercel; o arquivo em `app-vagas/` o reutiliza na instalação local. `.python-version` seleciona Python 3.12.
- Pelo botão **Entrar / Criar conta**, o login com `APP_PASSWORD` emite uma sessão assinada de 7 dias (HttpOnly/Secure/SameSite), sem usar o Blob. As rotas pessoais aceitam essa sessão ou HTTP Basic sobre o **HTTPS da Vercel**. O entrypoint exige `APP_PASSWORD` mesmo se as variáveis de sistema da Vercel estiverem ocultas e recusa a página e as APIs pessoais sem autenticação válida. Não configure essa senha num servidor HTTP exposto sem HTTPS.
- `GEMINI_API_KEY` fica apenas no ambiente da função. A função tem duração máxima configurada de 60 segundos, acima do timeout de 35 segundos do provider. A resposta ainda exige revisão manual.
- Visitantes autenticados têm cinco tentativas de IA por conta e por dia (horário de Brasília), compartilhadas entre montar um rascunho, adaptar para uma vaga e gerar cartas de apresentação. As tentativas são reservadas no Blob privado antes de chamar o Gemini, inclusive quando o provedor falha. O painel privado não tem limite de tentativas. Os slots de concorrência são **por instância/processo**; acompanhe a quota da chave no Google e os limites do Hobby na Vercel.
- O preview da Devin continua usando o mesmo comando e o proxy autenticado existentes. `APP_PASSWORD` não é necessário nele nem na execução local em loopback.

## Fontes e validação

Documentação oficial: [Python em `/api`](https://vercel.com/docs/functions/runtimes/python/api-directory), [configuração e rotas](https://vercel.com/docs/project-configuration/vercel-json), [plano Hobby](https://vercel.com/docs/plans/hobby).

A preparação não equivale a uma publicação: o deploy real, o domínio e o funcionamento no runtime hospedado precisam ser confirmados após conectar a conta Vercel e configurar os segredos. A instalação real em Safari/iPhone também permanece sem validação nesta VM Linux.
