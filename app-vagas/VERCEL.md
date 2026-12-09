# Publicar na Vercel Hobby

O plano **Hobby é gratuito para uso pessoal**, dentro dos limites da Vercel, e fornece um endereço `vercel.app`, sem comprar domínio. **Gemini tem quota e cobrança próprias**: hospedar de graça não garante chamadas gratuitas de IA. Não é necessário contratar Pro para este app.

## Publicação pelo navegador

1. Incorpore o [PR #2](https://github.com/jeff2008JsJ/Curriculo/pull/2) à branch `main` antes de importar o projeto. A configuração Vercel ainda está nesse PR; importar a `main` antiga publicaria apenas o currículo, não o painel. Este procedimento não mescla o PR automaticamente.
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

No [app atual](https://proximo-passo--yni1zy11.preview.devinapps.com), use **Exportar backup**. No novo endereço Vercel, use **Importar** e confirme. Como são sites diferentes, os dados salvos no navegador **não migram nem sincronizam automaticamente**. Rascunhos de currículo não entram no backup: baixe-os separadamente em TXT/PDF.

No iPhone, abra o novo endereço no Safari, entre com o usuário/senha do painel e use **Compartilhar → Adicionar à Tela de Início**. O ícone novo é independente do ícone anterior da Devin. Se o app instalado pedir acesso novamente, use as mesmas credenciais e importe o backup se necessário.

## Como funciona

- `api/index.py` exporta a mesma classe `Handler` usada por `app-vagas/server.py`, no formato `BaseHTTPRequestHandler` suportado pela Vercel. Não há Flask/FastAPI nem servidor persistente adicional.
- `vercel.json` encaminha **todas** as rotas ao handler antes de servir arquivos: HTML, ícones, manifest, PDFs e API passam pela mesma senha. Só os caminhos explicitamente permitidos em `server.py` são servidos; fonte Python, arquivos de configuração e HTML original do currículo não viram páginas públicas do painel.
- O pacote inclui o `index.html` e `curriculo.pdf` originais, além dos arquivos do app, sem copiá-los ou alterar os fatos do currículo. `requirements.txt` da raiz declara as dependências diretamente para o build Vercel; o arquivo em `app-vagas/` o reutiliza na instalação local. `.python-version` seleciona Python 3.12.
- A senha usa HTTP Basic sobre o **HTTPS da Vercel**. O entrypoint exige `APP_PASSWORD` mesmo se as variáveis de sistema da Vercel estiverem ocultas: sem essa configuração, recusa servir o app; sem senha válida, recusa página e API antes de chamar o Gemini. Não configure essa senha num servidor HTTP exposto sem HTTPS.
- `GEMINI_API_KEY` fica apenas no ambiente da função. A função tem duração máxima configurada de 60 segundos, acima do timeout de 35 segundos do provider. A resposta ainda exige revisão manual.
- O limite de 30 tentativas/hora e os dois slots de IA existentes são **por instância/processo**; em serverless não são um limite global de conta nem garantia de gasto. A senha restringe quem pode chamar a IA; acompanhe a quota da chave no Google e os limites do Hobby na Vercel.
- O preview da Devin continua usando o mesmo comando e o proxy autenticado existentes. `APP_PASSWORD` não é necessário nele nem na execução local em loopback.

## Fontes e validação

Documentação oficial: [Python em `/api`](https://vercel.com/docs/functions/runtimes/python/api-directory), [configuração e rotas](https://vercel.com/docs/project-configuration/vercel-json), [plano Hobby](https://vercel.com/docs/plans/hobby).

A preparação não equivale a uma publicação: o deploy real, o domínio e o funcionamento no runtime hospedado precisam ser confirmados após conectar a conta Vercel e configurar os segredos. A instalação real em Safari/iPhone também permanece sem validação nesta VM Linux.
