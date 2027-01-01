# Como os agentes conversam na pipeline

Este documento explica como as etapas da análise de um chamado (os "agentes") trocam informação entre si hoje.
O código está em [`atest/application/pipeline.py`](../atest/application/pipeline.py) (orquestrador),
[`atest/application/analysis.py`](../atest/application/analysis.py) (contexto compartilhado e classe base) e
[`atest/application/stages/`](../atest/application/stages/) (uma etapa por arquivo).
Para testar cada etapa, veja [como-testar.md](como-testar.md).

## Resumo

- **Os agentes não conversam diretamente.** Nenhuma etapa chama outra, e nenhuma chamada ao LLM recebe a resposta de
  outra chamada como histórico de conversa. Cada chamada ao modelo é única e isolada: prompt de sistema + texto/imagens
  montados pela etapa → resposta em JSON validada por um schema Pydantic.
- **A comunicação é por um quadro compartilhado (blackboard):** o `AnalysisContext` de cada chamado. As etapas rodam
  em sequência; cada uma lê os campos que as anteriores preencheram e grava os seus.
- **O que um agente "diz" ao outro vira texto no prompt.** Quando uma etapa precisa do resultado de outra (por exemplo,
  a leitura do escopo para conferir o orçamento), ela lê o objeto do contexto e o descreve em texto dentro do próprio
  prompt.
- **A decisão é da régua, não do modelo.** Os modelos leem e classificam; as regras determinísticas de cada etapa
  transformam a leitura em apontamentos (`Finding`), e a etapa de score aplica a régua. O último agente só redige o
  parecer a partir de uma decisão já tomada.
- **O orquestrador não conhece regra de negócio:** só roda a lista de etapas em ordem, mede o tempo, avisa o progresso
  e monta o `Assessment` final.

## O fluxo

```mermaid
flowchart TD
    T[Chamado carregado<br/>LoadedTicket] --> CTX[(AnalysisContext<br/>quadro compartilhado)]

    CTX --> S0[1. checklist<br/>modelo rápido]
    S0 -->|checklist incompleto: ctx.halt| END[Parecer sem score<br/>devolvido ao fornecedor]
    S0 --> S1[2. scope<br/>modelo principal]
    S1 --> S2[3. related<br/>modelo rápido]
    S2 --> S3[4. quote<br/>modelo principal]
    S3 --> S4[5. contract<br/>modelo principal]
    S4 --> S5[6. photos<br/>modelo principal, visão]
    S5 --> S6[7. documents<br/>modelo principal, visão/OCR]
    S6 --> S7[8. coherence<br/>modelo principal]
    S7 --> S8[9. score<br/>só regras]
    S8 --> S9[10. assessment<br/>modelo rápido, só redação]
    S9 --> A[Assessment<br/>parecer final]
```

Cada seta é "a etapa seguinte começa quando a anterior termina, com o mesmo contexto". Não há execução em paralelo
dentro de um chamado; o paralelismo é entre chamados (veja [Entre chamados](#entre-chamados)).

## O contexto compartilhado (`AnalysisContext`)

É um `dataclass` criado pelo `Orchestrator.analyze` para cada chamado. Os campos principais:

| Campo | Quem grava | Quem lê |
|---|---|---|
| `ticket` | orquestrador | todas |
| `session` (sessão de LLM do chamado: modelo por tarefa, rastro e custo) | orquestrador | todas que chamam o modelo |
| `attachments` (anexos classificados) | checklist | photos, documents |
| `checklist` | checklist | parecer final |
| `halt` (encerra a análise) | checklist | orquestrador |
| `scope` (leitura do escopo) | scope | related, quote, photos, documents, coherence |
| `related` (chamados da mesma agência) | related | `rationale()` → assessment |
| `items`, `quote_notes`, `service_coverage` | quote | contract, photos, documents, coherence, score |
| `bdi` (BDI da região) | quote | `rationale()` → assessment |
| `contract` | contract | `rationale()` → assessment |
| `photos`, `photo_analysis`, `integrity` | photos | coherence, score |
| `documents` | documents | coherence, score |
| `coherence` | coherence | parecer final |
| `findings` (apontamentos) | quase todas acrescentam | score (ajusta e filtra), assessment |
| `confidence_reducers` | várias (ex.: orçamento ilegível, fotos não lidas) | score |
| `score`, `amount_at_issue`, `amount_at_issue_pct` | score | assessment |
| `text` (resumo e mensagem ao fornecedor) | assessment | parecer final |
| `durations` | orquestrador (`timed_stage`) | parecer final |

Duas regras de convivência:

- **Acrescentar, não apagar.** As etapas de conferência só acrescentam em `findings` e `confidence_reducers`. Quem
  reescreve a lista é a etapa de contrato (ajusta apontamentos de preço de itens cobertos pelo contrato) e a de score
  (aplica a régua da esteira).
- **Parar pelo `halt`.** Uma etapa encerra a análise preenchendo `ctx.halt` com os campos do parecer. O orquestrador
  confere `ctx.halted` depois de cada etapa e não roda as seguintes.

## Cada agente: o que recebe e o que entrega

Os nomes das tarefas (`task`) são os mesmos de `config/prompts.toml` e de `[models.tasks]`. Todo prompt de sistema é
`[prompts.engineer]` (preâmbulo comum de engenheiro) + o prompt da tarefa (`LlmSession.system`).

| # | Etapa | Tarefa(s) no LLM | Recebe do contexto | Entrega no contexto |
|---|---|---|---|---|
| 1 | `checklist` | `identify_attachments` (rápido) | chamado e anexos | `attachments`, `checklist`; `halt` se faltar evidência |
| 2 | `scope` | `scope` (principal) | texto do chamado | `scope`; apontamentos `vague_scope`, `inconsistent_scope` |
| 3 | `related` | `related_tickets` (rápido) | `scope` + chamados da mesma agência (pela porta de chamados) | `related`; apontamento de possível duplicidade |
| 4 | `quote` | `quote_review` (principal) | `scope` + planilha (lida por regra) + LPU | `items`, `quote_notes`, `service_coverage`, `bdi`; apontamentos de orçamento |
| 5 | `contract` | `contract_check` (principal) | `items` + contrato publicado do fornecedor | `contract`; ajusta `findings` dos itens |
| 6 | `photos` | `photos` (principal, visão) | `attachments`, `scope`, `items` + fotos | `photos`, `photo_analysis`, `integrity`; apontamentos de fotos e de quantidade |
| 7 | `documents` | `documents` (principal, visão) | `attachments`, `scope`, `items` + documentos | `documents`; apontamentos de documento e preço de mercado |
| 8 | `coherence` | `coherence` (principal) | `scope`, `items`, `photo_analysis`, `photos`, `documents` (tudo em texto) | `coherence`; apontamentos de categoria/causa e solução |
| 9 | `score` | — | `findings`, `items`, `photo_analysis`, `documents`, `service_coverage`, `confidence_reducers` | `findings` ajustados, `score`, `amount_at_issue(_pct)` |
| 10 | `assessment` | `assessment` (rápido) | `ctx.scoring_input()`: score, apontamentos, observações e racional | `text` (resumo e mensagem ao fornecedor) |

Observações:

- A tarefa `contract_extraction` não roda na análise: o contrato é extraído uma vez no admin, revisado e publicado. A
  etapa `contract` só consulta a versão publicada.
- Algumas etapas saem sem chamar o modelo: `related` quando a regra está desligada ou não há candidatos; `contract`
  sem contrato ou sem itens; `documents` sem documentos. Nesses casos o campo fica vazio ou com o motivo.
- Se a chamada ao modelo falha, a etapa segue com um redutor de confiança (fotos ou documentos não lidos) em vez de
  derrubar o chamado. Na redação final, a falha cai para o texto por regra (`AssessmentWriter.from_template`).
- A etapa `contract` aparece no progresso do painel como parte do orçamento (`progress = Stage.QUOTE`).

## Como o resultado de um agente chega ao outro

Os objetos do contexto viram texto no prompt da etapa que precisa deles. Exemplos:

- `coherence` monta blocos como `LEITURA DO ESCOPO:` (com `ScopeStage.describe(ctx.scope)`), a lista de itens do
  orçamento, a leitura das fotos e as perguntas e respostas dos documentos.
- `related` inclui `LEITURA DO ESCOPO:` junto com os chamados candidatos da mesma agência.
- `quote`, `photos` e `documents` recebem `ctx.scope` (e `ctx.items`, nas duas últimas) como argumentos e os descrevem
  no prompt.
- `assessment` recebe `ctx.scoring_input()`, que junta o score, os apontamentos, as `observations()` (notas das
  etapas que não viraram apontamento) e o `rationale()` (racional técnico montado por regra: cobertura do pedido,
  contagem nas fotos, preço × LPU/BDI/contrato, chamados relacionados, o que as fotos mostram do problema).

Não há memória de conversa entre as chamadas: a `LlmSession` só guarda o rastro (`calls`: tarefa, modelo, tokens,
custo, hashes do prompt e do schema) para o parecer e para o custo do chamado.

## Entre chamados

Os chamados não se falam durante a análise, com duas exceções em que um chamado lê o que existe de outros:

- **`related`** procura chamados da mesma agência pela porta de chamados (`StagePorts`), respeitando o
  `AnalysisScope` (no backtest, só os chamados do escopo e a situação na data de abertura).
- **`photos`** (Fase 2 da régua) compara as fotos com o índice de fotos de outros chamados (`PhotoIndexPort`) para
  detectar reaproveitamento.

O `BatchRunner` ([`atest/application/batch.py`](../atest/application/batch.py)) roda os chamados em **ondas** por data
de abertura (a mais antiga primeiro). Uma onda só começa quando a anterior termina, assim o chamado mais novo já
encontra os anteriores analisados. Dentro da onda, os chamados rodam em paralelo (`[pipeline.parallel]` threads no
modo síncrono; na Message Batches API, uma thread por chamado, para que cada rodada de chamadas vire um único lote).
O cliente de LLM é um só para todos os chamados; a sessão (`LlmSession`) é uma por chamado.

## Trocar, remover ou acrescentar um agente

1. Crie uma subclasse de `AnalysisStage` com `name`, `progress` e `run(ctx)`.
2. Se ela produz algo novo, acrescente o campo em `AnalysisContext` e, se for para o parecer, em
   `Orchestrator._results` e no modelo `Assessment`.
3. Se ela chama o modelo, use `ctx.session.ask("<tarefa>", parts, Schema, ...)` e crie o prompt `<tarefa>` em
   `config/prompts.toml`.
4. Coloque a etapa na posição certa em `Orchestrator.default_stages` (ela só enxerga o que as anteriores gravaram),
   ou passe outra lista em `stages=` ao criar o `Orchestrator`.

## Referências técnicas

As técnicas e frameworks que sustentam a comunicação entre os agentes, onde cada um aparece no código e onde ler mais.

### Padrões de arquitetura

| Técnica | Onde está no código | Referência |
|---|---|---|
| **Blackboard** (quadro compartilhado): os agentes não se chamam, leem e escrevem num estado comum | `AnalysisContext` em [`analysis.py`](../atest/application/analysis.py) | B. Hayes-Roth, *A blackboard architecture for control*, Artificial Intelligence 26(3), 1985; F. Buschmann et al., *Pattern-Oriented Software Architecture, Vol. 1: A System of Patterns*, Wiley, 1996 (capítulo "Blackboard") |
| **Pipes and Filters** / pipeline sequencial de etapas | `Orchestrator.analyze` percorre `self.stages` em ordem | Buschmann et al., *POSA Vol. 1*, 1996 (capítulo "Pipes and Filters") |
| **Strategy / Template Method**: cada etapa é uma subclasse intercambiável de `AnalysisStage` | [`stages/`](../atest/application/stages/), `Orchestrator(stages=...)` | E. Gamma, R. Helm, R. Johnson, J. Vlissides, *Design Patterns*, Addison-Wesley, 1994 |
| **Arquitetura hexagonal** (portas e adaptadores): etapas falam com chamados, anexos, contratos e índice de fotos só por portas | [`ports.py`](../atest/application/ports.py), [`adapters/`](../atest/adapters/) | A. Cockburn, *Hexagonal Architecture* — <https://alistair.cockburn.us/hexagonal-architecture/> |
| **Composition root**: um só lugar monta etapas, portas e cliente de LLM | [`bootstrap.py`](../atest/bootstrap.py) | M. Seemann, *Composition Root* — <https://blog.ploeh.dk/2011/07/28/CompositionRoot/> |

### Agentes com LLM

| Técnica | Onde está no código | Referência |
|---|---|---|
| **Workflow com encadeamento de prompts** (*prompt chaining*): caminho fixo definido no código, cada chamada recebe a saída das anteriores em texto, em vez de um agente autônomo que escolhe os próximos passos | `Orchestrator.default_stages`, blocos `LEITURA DO ESCOPO:` etc. | Anthropic, *Building effective agents* (2024) — <https://www.anthropic.com/research/building-effective-agents> |
| **Saída estruturada** com JSON Schema gerado do modelo Pydantic | `LlmSession.ask(..., Schema)`; Anthropic `messages.parse(output_format=...)`, OpenAI/IARA `response_format` estrito, Gemini `response_schema` em [`libs/llm_gateway/providers/`](../libs/llm_gateway/src/llm_gateway/providers/) | Anthropic Structured outputs — <https://docs.claude.com/en/docs/build-with-claude/structured-outputs>; OpenAI Structured Outputs — <https://platform.openai.com/docs/guides/structured-outputs>; Gemini Structured output — <https://ai.google.dev/gemini-api/docs/structured-output> |
| **Extração pelo LLM + decisão por regra** (o modelo lê e classifica, a régua determinística decide) | apontamentos via `scorer.finding`, `ScoringStage`, `ScoreCalculator` em [`domain/score.py`](../atest/domain/score.py) | Anthropic, *Building effective agents* (uso de workflows previsíveis com verificação por código) |
| **Visão e leitura de PDF pelo modelo** (fotos, OCR de documentos) | etapas `photos` e `documents`; `ImagePart` / `DocumentPart` em [`contract.py`](../libs/llm_gateway/src/llm_gateway/contract.py) | Anthropic Vision — <https://docs.claude.com/en/docs/build-with-claude/vision>; PDF support — <https://docs.claude.com/en/docs/build-with-claude/pdf-support> |
| **Prompt de sistema em camadas** (preâmbulo comum de engenheiro + prompt da tarefa) | `LlmSession.system`, [`config/prompts.toml`](../config/prompts.toml) | Anthropic, Giving Claude a role with a system prompt — <https://docs.claude.com/en/docs/build-with-claude/prompt-engineering/system-prompts> |
| **Modelo por papel** (principal × rápido) com sobrescrita por tarefa e **modelo de contingência** (*fallback*) | `LlmSession.model_for_task`, `[models]` / `[models.tasks]`, `GatewayClient` em [`client.py`](../libs/llm_gateway/src/llm_gateway/client.py) | Anthropic, Choosing a model — <https://docs.claude.com/en/docs/about-claude/models/choosing-a-model> |
| **Prompt caching** do provedor (`cache_control: ephemeral` no prefixo fixo) | [`providers/anthropic.py`](../libs/llm_gateway/src/llm_gateway/providers/anthropic.py) | Anthropic Prompt caching — <https://docs.claude.com/en/docs/build-with-claude/prompt-caching> |
| **Message Batches API**: todas as chamadas de uma rodada da onda viram um lote | `BatchRunner._analyze_wave`, `messages.batches` em [`providers/anthropic.py`](../libs/llm_gateway/src/llm_gateway/providers/anthropic.py) | Anthropic Batch processing — <https://docs.claude.com/en/docs/build-with-claude/batch-processing> |
| **Cache local de respostas** (hash de modelo + prompt + conteúdo + schema) para reexecução sem custo | `DiskCache` em [`client.py`](../libs/llm_gateway/src/llm_gateway/client.py) | — (técnica de memoização; chave por hash de conteúdo) |
| **Rate limit**: fila por modelo, pausa compartilhada em HTTP 429 e respeito ao `retry-after` | [`ratelimit.py`](../libs/llm_gateway/src/llm_gateway/ratelimit.py) | Anthropic Rate limits — <https://docs.claude.com/en/api/rate-limits> |
| **Tempo limite por chamada** (*deadline*) sem contar a espera por cota | `run_with_deadline` em [`deadline.py`](../libs/llm_gateway/src/llm_gateway/deadline.py) | Python `threading` — <https://docs.python.org/3/library/threading.html> |

### Integridade de evidências

| Técnica | Onde está no código | Referência |
|---|---|---|
| **Hash perceptual** pHash (DCT) e dHash (gradiente), com recortes de borda, comparados por **distância de Hamming** | [`libs/imaging/hashes.py`](../libs/imaging/src/imaging/hashes.py), `PhotoIndexPort` | N. Krawetz, *Looks Like It* (pHash) — <https://www.hackerfactor.com/blog/index.php?/archives/432-Looks-Like-It.html>; *Kind of Like That* (dHash) — <https://www.hackerfactor.com/blog/index.php?/archives/529-Kind-of-Like-That.html>; biblioteca ImageHash — <https://github.com/JohannesBuchner/imagehash>; R. W. Hamming, *Error detecting and error correcting codes*, Bell System Technical Journal 29(2), 1950 |
| **Data EXIF** (`DateTimeOriginal`) e orientação da foto | [`libs/imaging/photo.py`](../libs/imaging/src/imaging/photo.py) | CIPA DC-008 (Exif 2.3) — <https://www.cipa.jp/std/documents/e/DC-008-2012_E.pdf>; Pillow ExifTags — <https://pillow.readthedocs.io/en/stable/reference/ExifTags.html> |
| **Comparação "no ponto do tempo"** no backtest (sem *look-ahead*: o chamado só enxerga os anteriores e a situação na data de abertura) | `AnalysisScope(point_in_time=True)`, ondas cronológicas do `BatchRunner` | M. López de Prado, *Advances in Financial Machine Learning*, Wiley, 2018 (cap. 11–12, armadilhas de backtest) |

### Execução e observabilidade

| Técnica | Onde está no código | Referência |
|---|---|---|
| **Paralelismo por chamado** com threads, em ondas | `BatchRunner._analyze_all` / `_analyze_wave` | Python `concurrent.futures` — <https://docs.python.org/3/library/concurrent.futures.html> |
| **Log estruturado em JSON** com contexto propagado (id da execução e do chamado em todo evento) | `context(run=..., ticket=...)` e `event(...)` em [`libs/obslog/`](../libs/obslog/src/obslog/) | Python `contextvars` — <https://docs.python.org/3/library/contextvars.html>; `logging` — <https://docs.python.org/3/library/logging.html> |
| **Rastro de cada chamada ao LLM** (tarefa, modelo, tokens, custo, hashes de prompt e schema) no parecer | `LlmSession.calls`, `LlmCall`, `Assessment.llm_calls` | — |

### Frameworks e bibliotecas

| Biblioteca | Para quê | Documentação |
|---|---|---|
| Pydantic v2 | modelos de domínio, schemas das respostas do LLM e validação | <https://docs.pydantic.dev/latest/> (JSON Schema: <https://docs.pydantic.dev/latest/concepts/json_schema/>) |
| Anthropic Python SDK | provedor Claude (Messages, Batches, saída estruturada) | <https://github.com/anthropics/anthropic-sdk-python> |
| OpenAI Python SDK | provedor opcional `openai:` | <https://github.com/openai/openai-python> |
| Google Gen AI SDK | provedor opcional `google:` | <https://googleapis.github.io/python-genai/> |
| Dynaconf | configuração em TOML por ambiente (`config/`) | <https://www.dynaconf.com/> |
| FastAPI + Uvicorn | API do painel (adaptador de entrada) | <https://fastapi.tiangolo.com/>, <https://www.uvicorn.org/> |
| openpyxl | leitura por regra da planilha do orçamento | <https://openpyxl.readthedocs.io/> |
| Pillow, ImageHash, NumPy | fotos, EXIF e hashes perceptuais | <https://pillow.readthedocs.io/>, <https://github.com/JohannesBuchner/imagehash>, <https://numpy.org/doc/> |
| pypdf | fotos e texto de dentro dos PDFs | <https://pypdf.readthedocs.io/> |
| LangGraph (opcional) | só no exemplo do fluxo em volta da análise (pausa para decisão humana, estado durável, ciclo de reenvio); a análise em si **não** usa LangGraph | [`examples/copilot_flow_langgraph.py`](../examples/copilot_flow_langgraph.py); <https://langchain-ai.github.io/langgraph/concepts/human_in_the_loop/> |
