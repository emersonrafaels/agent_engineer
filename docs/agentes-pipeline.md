# Como os agentes conversam na pipeline

Este documento explica como as etapas da análise de um chamado (os "agentes") trocam informação entre si hoje.
O código está em [`atest/application/pipeline.py`](../atest/application/pipeline.py) (orquestrador),
[`atest/application/analysis.py`](../atest/application/analysis.py) (contexto compartilhado e classe base) e
[`atest/application/stages/`](../atest/application/stages/) (uma etapa por arquivo).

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
