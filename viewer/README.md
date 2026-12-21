# Versão de leitura do Atest.AI

Uma página **só de leitura**, em **um único arquivo**, para compartilhar o painel com as pessoas analistas antes do produto ir para produção. Ela mostra pareceres que já foram gerados, sem chamar o modelo:

- **Análise**: a lista de chamados (com busca e filtros de esteira, recomendação e conjunto) e as mesmas abas do painel: *Parecer* (checklist, score, conta da régua, apontamentos, mensagem ao fornecedor, decisão da pessoa analista), *Entrada do chamado*, *Escopo*, *Agência*, *Orçamento*, *Fotos*, *Documentos* e *Agentes*. A aba *Agentes* traz a linha do tempo das chamadas ao modelo e o JSON de cada resposta.
- **Operação**: volume, custo, tempo, recomendações, decisões das pessoas analistas, custo por agente e as execuções incluídas no export.
- **Como funciona**: o caminho do chamado, a régua do score e o papel de cada agente.

A página é independente do painel React, que continua igual. O modelo da página fica em [`atest-viewer.html`](atest-viewer.html): HTML, CSS e JavaScript puros, sem build e sem nenhum recurso externo (CDN, fonte ou imagem de fora).

## Exportar

| Como | O que sai |
|---|---|
| `python main.py --export-viewer` | `output/viewer/atest-leitura-AAAAMMDD-HHMM.html`, `.aspx` e `.json` |
| `python main.py --export-viewer PASTA` | os mesmos três arquivos, em `PASTA` |
| Painel › **Operação** › **Exportar versão de leitura** | baixa o `.aspx`, o `.html` ou o `.json` |

Opções (no comando ou nas caixas do menu):

- **Padrão**: vai o **último parecer de cada chamado analisado**.
- `--all-versions` (ou a caixa *Todas as versões de cada chamado*): vão todos os pareceres de cada chamado, e a página ganha um seletor de versão.
- `--runs ID,ID`: só os pareceres dessas execuções (os ids aparecem em Operação › Execuções recentes).
- `--no-photos` (ou desmarcar *Incluir as fotos*): o arquivo fica bem menor. Com fotos, cada uma vai reduzida a 960 px (cerca de 9 MB para 38 chamados e 109 fotos).

Ficam fora os chamados dos conjuntos escondidos em `[ui.ticket_list] hidden_datasets`. Da configuração vão só a versão, o ambiente, a régua, os prompts e os modelos: nenhuma credencial, caminho ou usuário do portal. **Os nomes de quem registrou decisões no painel vão junto**, como aparecem na aba Parecer.

## Publicar no SharePoint

1. Exporte e pegue o arquivo **`.aspx`** (o conteúdo é o mesmo do `.html`; a extensão `.aspx` é a que o SharePoint abre como página, enquanto o `.html` costuma ir direto para download).
2. Suba numa biblioteca de documentos do site e compartilhe o link do arquivo.
3. A página usa JavaScript embutido. Se o site não permitir script personalizado, ela abre em branco. Nesse caso, peça a liberação ao administrador do site ou compartilhe o `.html` para abrir localmente no navegador.

Dá para mandar alguém direto para um chamado: o endereço guarda o chamado e a aba (ex.: `...atest-leitura.aspx#t=04174388&tab=calls`).

## Atualizar os dados sem subir a página de novo

O botão **Abrir resultados** (no topo da página) carrega no navegador um `.json` exportado depois, ou mesmo outro `.html`/`.aspx`. Isso troca só o que a pessoa vê; o arquivo publicado não muda. Para todos verem os dados novos, exporte de novo e substitua o `.aspx` na biblioteca.

## Parecer: Resumo ou Completo, e a decisão da pessoa analista

Na aba **Parecer**, a pessoa escolhe entre **Resumo** (recomendação, pontos de atenção e mensagem ao fornecedor) e **Completo** (checklist, conta do score e cada apontamento com a evidência), como no painel. A escolha fica no navegador.

A **decisão da pessoa analista** funciona como no painel: dá para marcar apontamentos como **Não procede** (a régua é recalculada na hora), escolher a decisão final, escrever o motivo e registrar. A decisão fica salva **no navegador de quem registrou** (`localStorage`); nada volta para o banco do Atest.AI.

Para compartilhar, use o menu **Decisões** no topo: **Exportar decisões (.json)** baixa um arquivo, e quem recebe usa **Importar decisões** (ou **Abrir resultados**, que reconhece o arquivo) para juntar com as próprias. Decisões já importadas não se repetem. As decisões deste navegador entram também nas contas de **Operação › Feedback das pessoas analistas**.

Aberto sem dados (o `atest-viewer.html` desta pasta, cru), a página mostra direto a área para escolher ou arrastar um export.

## Manutenção

- O exportador fica em [`atest/adapters/inbound/viewer_export.py`](../atest/adapters/inbound/viewer_export.py). Ele monta o pacote com as mesmas funções da API do painel (`build_deps`): o chamado sai como em `GET /api/tickets/{id}` e o parecer como em `GET /api/assessments/{id}`. A rota é `GET /api/viewer/export` (`routes/viewer.py`).
- Marcadores do modelo, trocados no export: `__ATEST_DATA__` (os dados), `/*__ATEST_FONT__*/` (a fonte Archivo, se `panel/node_modules` existir) e `__ATEST_LOGO__`.
- Os rótulos (recomendações, tipos de apontamento, tarefas dos agentes, etapas) são **copiados** de `panel/src/format.ts` e de alguns componentes; o topo do `<script>` diz de onde vem cada um. Quando o painel ganhar um tipo de apontamento ou uma aba nova, atualize aqui também. Um rótulo que faltar aparece com o código legível (ex.: `novo tipo`), sem quebrar a página.
- Testes: `python -m pytest tests/test_viewer_export.py`. Eles cobrem o pacote, o escape dos dados, a ausência de segredos, a rota, o comando e o `node --check` do JS.
