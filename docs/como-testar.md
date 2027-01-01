# Como testar cada capacidade do Atest.AI

Um roteiro por capacidade: o teste automatizado que a cobre, o chamado de exemplo para ver o resultado no painel ou no
terminal e o que conferir. Para entender como as etapas trocam informação, veja
[agentes-pipeline.md](agentes-pipeline.md). Para achar chamados por tipo de problema, veja [cenarios.md](cenarios.md).
Para chamar as capacidades a partir de outro projeto, veja [reusar-capacidades.md](reusar-capacidades.md).

## Antes de começar

```bash
pip install -r requirements.txt
python -m pytest -q                  # todos os testes
python -m pytest tests/exemplos -q   # só os testes de exemplo, feitos para ler e debugar
```

**Modo simulado × modo API.** O padrão é `mode = "simulated"` (`[default.execution]` em `config/settings.toml`). Nesse
modo o "modelo" responde a partir do gabarito em `data/ground_truth`: não precisa de chave e não custa nada. Ele serve
para testar a régua, as regras, o fluxo e as telas, mas **não mede a qualidade do LLM**. Para medir a qualidade, use o
modo API (veja [Modo API: qualidade real do modelo](#modo-api-qualidade-real-do-modelo)).

**Quais chamados funcionam em cada modo:**

| Prefixo | Conjunto | Gabarito | Modo simulado |
|---|---|---|---|
| `00…` | demonstração (casos do deck) | sim | sim |
| `01…` | validação | sim | sim |
| `02…` | Itaú | sim | sim |
| `03…` | catálogo de cenários, um por defeito | sim | sim |
| `04…` | casos Itaú - Salesforce | não | não (só modo API) |
| `05…` | backtest: 3 agências ao longo de 2026, em `data/backtest` (fora da lista do painel) | sim | sim, por `examples/backtest_2026.py` |

**Três formas de testar:**

1. **pytest**: rápido e repetível. Os testes usam uma pasta temporária, então os arquivos de `output/` rastreados pelo
   git não mudam.
2. **Terminal**: `python main.py --ticket <id>` imprime o parecer de um chamado em JSON.
3. **Painel**: `python main.py` abre <http://localhost:8000>. Na aba **Cenários**, um clique abre o chamado na
   **Análise**, e **Selecionar** marca vários para analisar de uma vez.

Para debugar no VS Code, use as configurações **Pytest: arquivo aberto (filtro -k)** e **Pytest: exemplos (filtro -k)**
de `.vscode/launch.json`. O roteiro de breakpoints está em
[tests/exemplos/README.md](../tests/exemplos/README.md).

---

## 1. Checklist mínimo de evidências

O que faz: classifica cada anexo e confere se o chamado tem as evidências obrigatórias da categoria. Se faltar alguma,
o chamado volta ao fornecedor antes da análise, sem score.

```bash
python -m pytest tests/exemplos/test_03_etapas_passo_a_passo.py -k checklist_incompleto -q
python -m pytest tests/test_moment.py -k checklist -q
python -m pytest tests/test_resilience.py -k checklist -q    # identificação dos anexos em partes
python main.py --ticket 03000022
```

Confira:
- o parecer sai como **Devolvido no checklist**, `score` nulo e mensagem ao fornecedor listando o que falta;
- em `stage_durations_s`, só aparece a etapa `checklist`;
- na aprovação do orçamento (antes da execução), o checklist nunca pede foto do "depois".

Outros chamados: `00523310`, `00539412`, `02000011`.

**Chamado sem nenhuma foto.** A exigência de foto fica dispensada e todas as validações que não dependem de imagem rodam. A
nota de Fotos sai vazia, o peso dela vai para Escopo e Orçamento e o motivo da recomendação avisa. Com uma foto ou mais, o
checklist vale inteiro. Para voltar a exigir foto:
Configuração › Checklist › **Exigir fotos em todos os chamados** (ou `photos_required = true` em `config/checklists.toml`).

**Chamado sem nenhuma imagem.** Além das fotos, o checklist não cobra o termo de conclusão nem o relatório da preventiva. A
lista fica em `config/settings.toml`, `[default.pipeline]`, `documents_waived_without_images`; com `[]`, todos voltam a ser
cobrados. Se o chamado tiver ao menos uma imagem, mesmo que seja o termo fotografado, a cobrança volta. Quando a recomendação
é aprovar, o motivo lista o que não foi enviado. Dá para mudar a lista em **Configuração › Checklist mínimo**, sem reiniciar; pelo
arquivo, reinicie o painel.

```bash
python -m pytest tests/test_without_photos.py -q
python main.py --ticket 02000031
```

## 2. Leitura do escopo

O que faz: interpreta o texto do chamado (serviços pedidos, local, quantidades) e aponta escopo vago ou incoerente com a
categoria e o sintoma.

```bash
python main.py --ticket 03000004     # escopo vago
python main.py --ticket 03000005     # escopo incoerente
python main.py --ticket 03000006     # os dois: dois redutores de confiança levam à análise detalhada
```

Confira: os apontamentos `vague_scope` e `inconsistent_scope`. No painel, veja a aba **Escopo** e, no `03000006`, a
recomendação **Análise detalhada**.

## 3. Chamados da mesma agência (possível duplicidade)

O que faz: compara o chamado com os da mesma agência abertos antes dele (janela e "seguem abertos" definidos em
`[rubric.related_tickets]`). Acima de `min_probability`, vira `possible_duplicate_ticket`.

```bash
python -m pytest tests/test_related.py -q
```

Confira:
- os chamados abertos **depois** deste não entram na comparação;
- a agência é encontrada pelo código ou pelo nome normalizado;
- o duplicado leva à análise detalhada, mas uma trava de integridade tem prioridade.

Os conjuntos `validation`, `itau` e `scenarios` ficam fora dessa comparação (`[pipeline] related_skip_datasets`),
porque a agência e a data deles são sorteadas. Para ver a etapa no painel, use os casos Salesforce (`04…`, modo API) ou
envie dois chamados da mesma agência por **Novo chamado**.

## 4. Orçamento

O que faz: lê a planilha por regra, confere cada item com o escopo e compara o preço com LPU × BDI da região. Também
cobre item Não LPU com similar na LPU, duplicidade, planilha × chamado e valor em questão.

```bash
python -m pytest tests/exemplos/test_02_chamado_orcamento_lpu.py -q
python -m pytest tests/test_bdi.py tests/test_similar_lpu.py tests/test_score_proportional.py -q
python -m pytest tests/test_rules.py -k "spreadsheet or amount_at_issue" -q
python -m pytest tests/test_truncation.py -k quote -q       # orçamento grande revisado em partes
```

| Chamado | O que conferir |
|---|---|
| `03000007` | item fora do escopo |
| `03000008` | troca sem justificativa técnica |
| `03000009` | preço acima de LPU × BDI (o valor em questão é só o excedente) |
| `03000010` | quantidade acima do esperado |
| `03000011` | item cobrado em duplicidade |
| `03000012` | planilha divergente do chamado |
| `03000013` | vários erros juntos → **Devolver ao fornecedor** |
| `03000014` | os mesmos erros na aprovação do orçamento → **Aprovar com ressalvas** |

No painel, a aba **Orçamento** mostra cada item com o preço de referência (LPU, BDI e similar) e o valor em questão.

## 5. Contrato do fornecedor

O que faz: acha o contrato publicado pelo CNPJ (ou pelo nome) e pela categoria, vigente na abertura do chamado. Depois,
cruza os itens com o que o contrato cobre e com os preços contratados.

```bash
python -m pytest tests/test_contracts.py -q
```

Confira:
- sem contrato, a etapa só registra a ausência, sem desconto e sem chamar o modelo;
- com contrato, aparecem `item_covered_by_contract`, `limited_contract_coverage` e `price_above_contract`, e o preço
  contratado tem prioridade sobre a LPU;
- rascunhos são ignorados e vale a última versão publicada.

No painel, faça login e abra **Configuração › Contratos dos fornecedores**. Envie um PDF de `data/contract_samples/`, revise e publique.
Depois, analise um chamado desse fornecedor e categoria.

## 6. Fotos

### Cobertura e prova do serviço

```bash
python main.py --ticket 03000015     # foto de outro ambiente
python main.py --ticket 03000016     # sem foto do serviço concluído
python main.py --ticket 03000017     # os dois: a régua desconta uma vez só (absorção)
python main.py --ticket 03000018     # sem foto do "antes" (Fase 2)
python main.py --ticket 03000019     # foto ilegível (Fase 2)
python -m pytest tests/test_engineering.py -k photos -q   # contagem de itens medidos nas fotos
python -m pytest tests/test_resilience.py -q              # muitas fotos em partes; fotos não lidas não param o chamado
```

### Integridade: foto reaproveitada e data EXIF

```bash
python -m pytest tests/exemplos/test_04_fotos_reaproveitadas.py -q
python -m pytest tests/test_rules.py -k integrity -q
python main.py --ticket 03000020     # foto reaproveitada → Devolver com trava
python main.py --ticket 03000021     # EXIF anterior à abertura
```

Confira:
- a mesma foto comprimida ou recortada continua com hash próximo do original;
- o índice encontra a foto original no histórico;
- a trava devolve o chamado qualquer que seja a nota;
- na **Fase 1** (`[pipeline] phase = 1`), os apontamentos de "antes", ilegibilidade, reaproveitamento e data somem.

A primeira execução de `test_04` indexa todas as fotos e guarda os hashes em `.cache/exemplos/`, por isso demora mais.

### Fotos dentro de PDF (relatório SISR)

```bash
python -m pytest tests/test_pdf_photos.py -q
```

Confira: as fotos do PDF viram anexos com a pergunta e a resposta ao lado, e uma foto que contradiz a resposta do
relatório vira apontamento.

## 7. Documentos (OCR)

O que faz: transcreve relatórios, termos e prints e confere com o chamado a data, a agência, a assinatura e os preços
de mercado.

```bash
python -m pytest tests/test_caveats.py -q      # item sem preço na LPU e sem preço de mercado → ressalva
python -m pytest tests/test_pdf_photos.py -q
```

No painel, a aba **Documentos** mostra a transcrição, os campos lidos e as divergências. Confira estes apontamentos:
- `unreadable_document`: documento ilegível, reduz a confiança;
- `document_mismatch`: documento de outro chamado ou serviço;
- `document_date_inconsistent`: data do atendimento fora da janela do chamado;
- `price_above_market`: preço de mercado anexado abaixo do cobrado;
- `price_not_comparable`: item sem preço de comparação.

## 8. Categoria, causa e solução (coerência)

O que faz: com todas as evidências, julga se a categoria e o sintoma estão certos (por exemplo, vandalismo × desgaste) e
se a solução resolve o problema relatado.

```bash
python -m pytest tests/test_coherence.py -q
```

Confira:
- vandalismo aberto como falha comum, ou o contrário, vira `cause_miscategorized`;
- causa indeterminada não acusa;
- o apontamento de causa absorve o de escopo incoerente;
- se o modelo não responder, a confiança cai, mas o chamado segue.

## 9. Régua, score e recomendação

O que faz: transforma os apontamentos em notas, score, confiança e recomendação. Inclui travas, faltas do fornecedor,
ressalvas, desconto proporcional, materialidade e regras da etapa do chamado.

```bash
python -m pytest tests/exemplos/test_01_regua_e_score.py -q
python -m pytest tests/test_score_proportional.py tests/test_moment.py tests/test_caveats.py -q
python -m pytest tests/test_rules.py -k "deck or bands or absorbed" -q
```

Confira:
- sem apontamentos, o score é 100;
- o mesmo tipo de apontamento desconta uma vez só;
- mais fotos boas diluem uma ruim;
- o valor em questão a partir de 30% devolve ao fornecedor;
- na aprovação do orçamento, os apontamentos que cobram o serviço feito são descartados.

Para debugar, ponha breakpoints em `ScoreCalculator.compute` e `_recommendation` e rode `test_01`.

Para testar uma mudança na régua: altere `config/rubric.toml` (ou **Configuração › Régua do score** no painel) e rode
`python -m pytest tests/exemplos/test_06_casos_do_produto.py -q`. Se os pareceres esperados mudarem, recalcule o
gabarito com `python generator/rescore_ground_truth.py --dry-run`.

## 10. Redação do parecer

O que faz: o modelo rápido escreve o resumo e a mensagem ao fornecedor a partir da decisão da régua. Se a chamada
falhar, o texto sai por regra.

```bash
python -m pytest tests/test_engineering.py -q    # o racional técnico chega ao redator
python -m pytest tests/test_tool_markup.py -q    # limpeza de marcações e jargão em inglês
python -m pytest tests/test_moment.py -k "supplier_message or draft" -q
python -m pytest tests/test_caveats.py -k summary_lead -q   # a manchete segue a recomendação da régua
```

## 11. Pipeline de ponta a ponta (as 10 etapas)

```bash
python -m pytest tests/exemplos/test_03_etapas_passo_a_passo.py -q
python -m pytest tests/exemplos/test_06_casos_do_produto.py -q    # os 13 casos do deck contra o gabarito
python -m pytest tests/test_pipeline.py -q
```

Confira: a ordem das etapas, o que cada uma acrescenta ao `AnalysisContext` e a rastreabilidade de todo parecer (versão
da régua e dos prompts, assinatura da configuração, modelos e chamadas ao LLM). Para acompanhar no debugger, pare em cada
`etapa.run(ctx)` de `test_cada_etapa_acrescenta_a_sua_parte_ao_contexto`.

## 12. Gateway de LLM e provedores

O que faz: roteia `provedor:modelo` (Anthropic, OpenAI, Gemini, IARA) e cuida de saída estruturada, cache em disco,
modelo de contingência, limite de taxa, tempo limite, resposta cortada e Message Batches.

```bash
python -m pytest tests/exemplos/test_05_llm_gateway_e_sessao.py -q
python -m pytest tests/test_providers.py -q                       # conversão de cada provedor
python -m pytest tests/test_ratelimit.py tests/test_timeout.py tests/test_truncation.py -q
python -m pytest tests/test_pipeline.py -k "sdk or batches or iara" -q
python -m pytest libs/llm_gateway/tests -q                         # a lib isolada do projeto
```

Confira:
- a mesma pergunta sai do cache, sem tokens;
- um erro passageiro usa o modelo de contingência;
- em HTTP 429 as chamadas param juntas e respeitam o `retry-after`;
- uma chamada travada desiste no prazo;
- uma resposta cortada é repetida uma vez com limite maior;
- no modo batch, cada rodada de chamadas vira um lote.

O teste `test_modo_api_de_ponta_a_ponta_com_provedor_falso` percorre o caminho completo do modo API sem rede.

## 13. Lote, interrupção e retomada

```bash
python -m pytest tests/exemplos/test_07_ponta_a_ponta.py -k lote -q
python -m pytest tests/test_checkpoint.py -q
```

Pelo terminal, com `action = "batch"`:

```bash
# bash
ATEST_EXECUTION__ACTION=batch python main.py
# PowerShell
$env:ATEST_EXECUTION__ACTION="batch"; python main.py
```

Confira:
- a pasta `output/runs/<run_id>/` tem os pareceres, o CSV e as métricas;
- o banco registra a execução com tokens e custo;
- parar e retomar roda só os chamados que faltavam;
- uma execução órfã fica como interrompida.

No painel, use **Análise** para selecionar e rodar, e **Operação** para ver o histórico.

## 14. Validação e portão de qualidade

O que faz: roda o conjunto `validation` e compara com o gabarito. A execução reprova se não atingir `accuracy_min`,
`kappa_min`, `finding_f1_min` e `score_error_max` (`[default.validation]`).

```bash
# bash
ATEST_EXECUTION__ACTION=validate python main.py; echo $?
# PowerShell
$env:ATEST_EXECUTION__ACTION="validate"; python main.py; $LASTEXITCODE
```

O código de saída 1 indica reprovação (é assim que o CI usa). No painel, a aba **Validação** mostra acurácia com IC 95%,
kappa, F1 por tipo de apontamento, matriz de confusão e casos divergentes. No modo simulado o resultado é quase perfeito
por construção: rode em modo API para medir o modelo.

## 15. Backtest e importação em lote

```bash
python -m pytest tests/test_import_backtest.py tests/test_import_mapping.py -q
```

Confira:
- as ondas seguem a data de abertura;
- com "situação na data", um chamado usa a data de encerramento dos outros, e não a situação de hoje;
- o escopo do backtest esconde os chamados de fora, mas mantém o histórico;
- o relatório exporta em Excel e JSON e compara duas rodadas.

No painel, em **Validação › Backtest** (na janela do cadastro, **Ver tutorial** explica a planilha, a pasta e cada passo):

1. Clique em **Cadastrar lote** e escolha a planilha (qualquer nome de coluna) e a pasta com os orçamentos e as fotos.
2. Confira o **de-para das colunas**. O painel sugere a coluna de cada campo e aponta valores inválidos (datas, listas,
   número do ponto). Um campo sem coluna pode ter o mesmo valor para todos, como a esteira. Se as pastas têm o número do
   chamado, use a coluna dele também em "Pasta de anexos".
3. Em **Conferir os dados**, veja cada linha com os arquivos e o orçamento. Linhas com erro ficam de fora.
4. Cadastre. O lote aparece em **Lotes cadastrados**, e a análise só começa em **Executar lote**.

Lote cadastrado pelo painel não tem gabarito: só roda no modo Modelo (API), que tem custo. Depois, use **Comparar com**
para pôr duas rodadas lado a lado e baixe com **Excel** ou **JSON**. O mesmo cadastro abre em **Novo chamado › Cadastrar
em lote**, na Análise.

**Conjunto pronto para backtest** (`data/backtest`, `05…`): 3 agências com 12 chamados cada, de janeiro a dezembro de 2026, encerrados e com
decisão real. Tudo é fictício. O calendário e o que foi plantado em cada chamado estão em `PLAN`, em
`generator/build_backtest_dataset.py`.

Para testar o cadastro em lote no painel, escolha a planilha `data/backtest/lote.xlsx` e a pasta do lote `data/backtest`.
Os 36 chamados entram com ids novos (`9…`) e sem gabarito: só rodam no modo Modelo (API). A planilha usa as categorias e os
locais ativos no cadastro (por exemplo, pintura entra como Civil).

Pelo terminal, o conjunto roda com o gabarito:

```bash
python examples/backtest_2026.py                 # simulado: confere o fluxo e os dados, sem custo
python examples/backtest_2026.py --noise 0.15    # simulado com erros artificiais, para ver as métricas reagirem
python examples/backtest_2026.py --mode api      # modelo real: gasta a chave do provedor
python examples/backtest_2026.py --mode api --refresh --compare <id da rodada anterior>   # o modelo repete as decisões?
```

Confira, no modo simulado:
- 36 pareceres iguais ao gabarito;
- 3 duplicados (`05000010`, `05000024`, `05000028`); o `05000014` repete o problema do `05000011` em outro ambiente e
  **não** é duplicado;
- 2 fotos reaproveitadas (`05000030`, `05000031`), com trava;
- 5 decisões reais diferentes do gabarito, plantadas de propósito.

Só o modo API mede o modelo: o simulado responde pelo gabarito. A rodada aparece em **Validação › Backtest**, e o Excel e o
JSON ficam em `output/backtests/`.

## 16. Entradas do produto: terminal, Lambda e painel

```bash
python -m pytest tests/exemplos/test_07_ponta_a_ponta.py -q      # ou -m e2e
python main.py --ticket 00534519
python main.py --event evento.json                               # "-" lê da entrada padrão
```

Exemplos de `evento.json`: `{"ticket_id": "00534519"}`, ou `{"ticket": {...}, "attachments": [...]}` com os anexos em
`content_base64` ou `s3_uri`.

Confira:
- um chamado inexistente sai com erro;
- a Lambda devolve `{"ok": false, "status": 404}` em vez de lançar exceção;
- um evento com `requestContext` (vindo do API Gateway) responde com `statusCode` e `body`;
- no painel, rodar um chamado, ler o parecer e gravar o feedback funciona pela API.

## 17. Portal de configuração (admin)

```bash
python -m pytest tests/test_admin.py tests/test_catalog_reference.py -q
python -m pytest tests/test_admin_settings.py -q         # BDI, modelos, limites, custos, qualidade e dispensa de documentos
python -m pytest tests/test_category_transition.py -q    # troca da base de categorias
python main.py --check-catalog base_nova.xlsx            # confere a base nova antes da troca (não grava nada)
```

Confira:
- o login bloqueia após erros seguidos;
- uma regra desativada muda a análise, e **Restaurar padrão** volta ao comportamento original;
- cada "Salvar" cria uma versão com autor e motivo;
- categorias, sintomas e locais podem ser incluídos, renomeados e desativados.

No painel: aba **Configuração**, com o usuário de `[default.admin].seed_users`.

Para ver o BDI mudar um parecer: analise um chamado SETA do Sudeste no modo simulado (ex.: `00530121`) e veja o limite de preço
dos itens na aba Orçamento; em **Configuração › BDI por região**, mude Sudeste × SETA de 1,1 para 1 e salve; analise de novo.
Com LPU de R$ 68,00, o limite passa de R$ 74,80 para R$ 68,00. **Restaurar padrão** volta à planilha.

## 18. Versão de leitura (HTML para compartilhar)

```bash
python -m pytest tests/test_viewer_export.py -q
python main.py --export-viewer               # gera output/viewer/*.html, .aspx e .json
python main.py --export-viewer --no-photos   # arquivo bem menor
```

Confira: a página abre no navegador sem servidor, traz o último parecer de cada chamado e não contém segredos.

## 19. Arquitetura, observabilidade e dados

```bash
python -m pytest tests/test_architecture.py -q    # camadas só importam para dentro; sem caminhos antigos
python -m pytest tests/test_observability.py -q   # sinal de vida enquanto espera e alerta de travamento
python -m pytest libs/obslog/tests libs/imaging/tests -q
python -m pytest tests/test_database.py tests/test_demo_guide.py tests/test_real_photos.py -q
```

Para regenerar os conjuntos de dados depois de mudar o gerador:

```bash
python generator/build_scenarios_dataset.py    # catálogo de cenários e docs/cenarios.md
python generator/build_validation_dataset.py
```

---

## Modo API: qualidade real do modelo

```bash
cp config/.secrets.toml.example config/.secrets.toml   # preencha a chave do provedor
python examples/api_smoke_test.py                      # duas chamadas (texto e foto): valida chave e modelo
```

Depois:
- rode um chamado com `ATEST_EXECUTION__MODE=api python main.py --ticket 03000013` (no PowerShell, defina antes
  `$env:ATEST_EXECUTION__MODE="api"`);
- ou, no painel, escolha **API** na Análise.

Para medir a qualidade, rode a validação (seção 14) em modo API. Para comparar dois modelos, faça duas rodadas de
backtest no mesmo lote e use **Comparar com**. Toda chamada ao modelo fica em `llm_calls` do parecer e na aba **Chamadas
ao modelo**, com tokens e custo. Chamadas que saem do cache em disco custam zero. Para forçar chamadas novas, use
`refresh_cache = true` em `[default.llm]` (ou `ATEST_LLM__REFRESH_CACHE=true`).

## Resumo: capacidade → teste

| Capacidade | Teste principal | Chamado de exemplo |
|---|---|---|
| Checklist | `tests/exemplos/test_03…` (`-k checklist`) | `03000022` |
| Escopo | `tests/exemplos/test_06…` | `03000004`, `03000005`, `03000006` |
| Duplicidade na agência | `tests/test_related.py` | `04…` (modo API) |
| Orçamento, LPU e BDI | `tests/exemplos/test_02…`, `tests/test_bdi.py`, `tests/test_similar_lpu.py` | `03000007` a `03000014` |
| Contrato | `tests/test_contracts.py` | contrato publicado no portal |
| Fotos e integridade | `tests/exemplos/test_04…`, `tests/test_pdf_photos.py` | `03000015` a `03000021` |
| Documentos (OCR) | `tests/test_caveats.py`, `tests/test_pdf_photos.py` | aba Documentos |
| Coerência | `tests/test_coherence.py` | — |
| Régua e score | `tests/exemplos/test_01…`, `tests/test_score_proportional.py` | `03000023` |
| Redação do parecer | `tests/test_engineering.py`, `tests/test_tool_markup.py` | — |
| Pipeline completo | `tests/exemplos/test_03…`, `tests/exemplos/test_06…` | casos `00…` |
| Gateway de LLM | `tests/exemplos/test_05…`, `tests/test_providers.py` | `examples/api_smoke_test.py` |
| Lote e retomada | `tests/test_checkpoint.py` | `action = "batch"` |
| Validação | `action = "validate"` | conjunto `validation` |
| Backtest e importação | `tests/test_import_backtest.py`, `tests/test_import_mapping.py` | Validação › Backtest › Cadastrar lote |
| Terminal, Lambda e painel | `tests/exemplos/test_07…` (`-m e2e`) | `00534519` |
| Admin | `tests/test_admin.py` | aba Configuração |
| Versão de leitura | `tests/test_viewer_export.py` | `--export-viewer` |
| Arquitetura | `tests/test_architecture.py` | — |
