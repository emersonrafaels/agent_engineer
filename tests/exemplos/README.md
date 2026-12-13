# Testes de exemplo: aprender o Atest.AI debugando

Testes escritos para serem lidos e debugados, não para cobrir casos de borda: cada arquivo mostra uma capacidade do
produto, com os breakpoints sugeridos no topo e comentários dizendo o que observar. A ordem segue o hexágono, de dentro
para fora (desenho em [docs/architecture/arquitetura-hexagonal.svg](../../docs/architecture/arquitetura-hexagonal.svg)).

| Arquivo | Capacidade | Camada |
|---|---|---|
| [test_01_regua_e_score.py](test_01_regua_e_score.py) | apontamento → desconto → nota, score, confiança e recomendação; travas, faltas do fornecedor, ressalvas, desconto proporcional | domínio (puro) |
| [test_02_chamado_orcamento_lpu.py](test_02_chamado_orcamento_lpu.py) | pasta do chamado, planilha do orçamento, LPU, gabarito e a porta `TicketSource` | adaptadores de saída |
| [test_03_etapas_passo_a_passo.py](test_03_etapas_passo_a_passo.py) | as 10 etapas rodando uma a uma sobre o mesmo `AnalysisContext`; checklist incompleto encerra a análise | aplicação |
| [test_04_fotos_reaproveitadas.py](test_04_fotos_reaproveitadas.py) | hash perceptual (lib `imaging`), índice de fotos e a trava por foto reaproveitada | lib + porta `PhotoIndexPort` |
| [test_05_llm_gateway_e_sessao.py](test_05_llm_gateway_e_sessao.py) | gateway de LLM (cache em disco, contingência), a porta `LlmClient` e o modo API de ponta a ponta com provedor falso | lib + porta `LlmClient` |
| [test_06_casos_do_produto.py](test_06_casos_do_produto.py) | os 13 casos do deck, um por decisão (aprovar, ressalvas, devolver, travar, revisão, checklist), conferidos com o gabarito | caso de uso completo |
| [test_07_ponta_a_ponta.py](test_07_ponta_a_ponta.py) | CLI, lote (banco + `output/runs`), Lambda (id, anexos no evento, HTTP, erros) e painel (rodar, ler parecer, feedback) | adaptadores de entrada |

Tudo roda em **modo simulado**: o "modelo" responde pelo gabarito (`data/ground_truth`), sem chave de API e sem custo.
Banco, logs e saídas vão para uma pasta temporária, então os arquivos rastreados em `output/` não mudam.

## Rodar

```bash
python -m pytest tests/exemplos -q                 # todos (~1 min; a 1ª vez ~2,5 min, indexando as fotos)
python -m pytest tests/exemplos -m "not e2e" -q    # sem os de ponta a ponta
python -m pytest tests/exemplos -m e2e -q          # só os de ponta a ponta
python -m pytest tests/exemplos -k travado -q      # um caso pelo nome
```

A primeira execução calcula os hashes de todas as fotos da base e guarda em `.cache/exemplos/` (ignorado pelo git).
As seguintes reaproveitam o cache.

## Debugar no VS Code

1. Abra um dos arquivos e ponha os breakpoints sugeridos no topo dele (ou dentro do próprio teste).
2. Rode e depure (F5) com uma destas configurações, de [.vscode/launch.json](../../.vscode/launch.json):
   - **Pytest: arquivo aberto (filtro -k)**: o arquivo do editor; o filtro vazio roda todos dele.
   - **Pytest: exemplos (filtro -k)**: a pasta inteira, com filtro (ex.: `travado`, `lambda`, `painel`).
3. Pare no teste, entre (F11) no `analyze` ou no `run` da etapa e acompanhe `ctx` no painel de variáveis.

Pelo ícone de tubo de ensaio (Testing) também dá: clique com o botão direito no teste → **Debug Test**.

### Roteiro sugerido

1. **`test_01`**: `ScoreCalculator.compute` e `_recommendation`. Veja por que um score 88 ainda devolve ao fornecedor.
2. **`test_03::test_cada_etapa_acrescenta_a_sua_parte_ao_contexto`**: pare em cada `etapa[...].run(ctx)` e compare
   `ctx` antes e depois. Entre em `LlmSession.ask` para ver o prompt montado.
3. **`test_04::test_foto_reaproveitada_trava_o_chamado`**: breakpoint em `PhotoStage.run` e em `PhotoIndex.search`.
4. **`test_05::test_modo_api_de_ponta_a_ponta_com_provedor_falso`**: breakpoint em `ProvedorDoGabarito.generate`
   (no próprio teste) e suba a pilha de chamadas: provedor ← `GatewayClient.structured` ← `ProviderClient` ←
   `LlmSession._ask` ← etapa ← `Orchestrator.analyze`. É o caminho do modo API, sem rede.
5. **`test_07::test_painel_roda_um_chamado_mostra_o_parecer_e_grava_o_feedback`**: breakpoint na rota `POST /api/runs`
   (`atest/adapters/inbound/http/routes/runs.py`) e no `BatchRunner.run`: a execução roda numa thread do
   `run_manager`, e o teste consulta até terminar.

## Escrever um exemplo novo

- Use as fixtures de [conftest.py](conftest.py): `cfg` (simulado, pasta temporária), `ref` (LPU, régua, checklists),
  `chamado("<id>")`, `orquestrador` (montado uma vez por sessão) e `fabrica` (o composition root).
- Para trocar uma peça, troque a porta, não a etapa: `Orchestrator(cfg, ref, cliente, photo_index=None)`,
  `default_ports(cfg).replace(media=...)` ou `ProviderClient(cfg, instances={"anthropic": provedor_falso})`.
- Chamados com gabarito: `data/tickets/00…` (deck), `01…` (validação), `02…` (Itaú), `03…` (catálogo de defeitos). Os
  `04…` (Salesforce) não têm gabarito: o modo simulado recusa.
