# Próximo passo — vagas de TI

Painel pessoal em português, responsivo, com nove vagas e as mensagens de apresentação do levantamento verificado em **09/12/2026**. O currículo original e sua geração de PDF não são alterados.

## Executar

Requer **Python 3.10+**. Não há bibliotecas externas, instalação ou etapa de build: HTML, CSS e módulos JavaScript são os arquivos de produção.

```sh
python3 server.py --port 8765
```

Abra `http://localhost:8765`. Execute dentro de `app-vagas`. A porta pode ser trocada com `--port`; o servidor escuta em `0.0.0.0`. `/healthz` é a rota de saúde. `npm start` é um atalho opcional quando Node está disponível.

## Funcionalidades

- Busca sem distinção de acentos, filtros combinados de modalidade, área e status e ordenação por recomendação, prazo, publicação ou empresa.
- Áreas: Dados e BI, Automação e Processos, Desenvolvimento e Logística/Operações. A seleção inicial não tem vaga de Desenvolvimento; o filtro mostra o estado vazio e a área está disponível no cadastro.
- Modalidades múltiplas são preservadas: HR Path aparece em Remoto e Híbrido. Os detalhes de visitas e dias presenciais continuam visíveis.
- Status Nova, Aplicada, Entrevista e Recusada, edição de vagas, cadastro e anotações pessoais.
- Mensagem completa e botão de cópia em cada vaga. Os links oficiais abrem em outra aba. Abrir um portal **não envia candidatura nem muda o status**; o registro é manual, após o envio pelo usuário.
- Download direto do `curriculo.pdf` na raiz deste repositório, correspondente a `https://raw.githubusercontent.com/jeff2008JsJ/Curriculo/main/curriculo.pdf`. O servidor envia `Content-Disposition: attachment` para forçar o download, sem depender de CORS de terceiros.

## Persistência e privacidade

Os dados ficam apenas no **localStorage deste navegador e nesta origem**, sob a chave versionada `jefferson.vagas.v1`. Não há banco externo, telemetria, envio de currículos nem sincronização entre aparelhos. O painel e a ajuda avisam isso explicitamente. As alterações sobrevivem a recargas; abas da mesma origem recebem atualizações. Dados do usuário não são gravados no git.

Use **Exportar backup** para guardar todas as vagas, mensagens, notas e status. **Importar** valida o arquivo e pede confirmação antes de substituir os dados; não mescla listas. Dados corrompidos não são silenciosamente sobrescritos nem substituídos por uma nova seleção. Uma falha de gravação é informada sem alegar sucesso. Limpar os dados do navegador remove o acompanhamento; mantenha um backup.

`public/seed.js` contém a seleção inicial. As mensagens são transcritas integralmente do arquivo `vagas_jefferson.md` fornecido pelo usuário. Os requisitos e ressalvas do levantamento aparecem no campo de aderência, e as datas de publicação e os prazos são mantidos. A disponibilidade de vagas pode mudar depois da verificação.

## Verificação

Requer Node 20+ apenas para os testes, sem `npm install`:

```sh
npm test
```

Os testes cobrem a seleção, persistência e round-trip de backups, recuperação sem sobrescrita, erros de armazenamento, URLs inseguras, busca e filtros combinados. O servidor só expõe arquivos listados explicitamente, nunca o diretório git ou outros arquivos do repositório.

## Publicação

O mesmo comando estático é usado no Devin App. O endereço é protegido pelo acesso ao App na Devin; não é um site público sem autenticação. Visitas podem acordar esta sessão. Arquivar/encerrar a sessão gerenciadora deixa o App indisponível até ser reativado ou republicado.

O layout usa o estilo **workbench** com a fonte Segoe UI e as cores `#1f3a5f`/`#2e75b6` do `index.html` do currículo.
