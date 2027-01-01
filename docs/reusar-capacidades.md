# Reusar as capacidades do Atest.AI em outro projeto

Para times que querem usar, no próprio projeto, peças do Atest.AI: o cliente de LLM com saída estruturada, a detecção
de foto reaproveitada, o log estruturado, a leitura de orçamento, a régua de score ou a análise completa de um chamado.

Os exemplos deste guia rodam como estão. Eles estão em [`examples/reuso/`](../examples/reuso/) e foram testados a partir
de uma pasta fora do repositório, como ficaria num projeto de outro time.

## Escolha o nível de reuso

| Você quer… | Use | Depende do Atest.AI? |
|---|---|---|
| chamar LLMs (Claude, GPT, Gemini, IARA) com resposta validada em Pydantic, cache, contingência e lote | lib `llm_gateway` | não |
| saber se uma foto já foi usada antes (hash perceptual), ler data EXIF, extrair fotos de PDF | lib `imaging` | não |
| log em JSON com contexto (id do pedido em todo evento) | lib `obslog` | não |
| ler a planilha de orçamento, aplicar a régua, rodar uma etapa ou a análise completa no seu código | pacote `atest` (núcleo) | sim, o clone inteiro |
| mandar um chamado e receber o parecer, sem importar código | Lambda ou API HTTP do painel | sim, como serviço |

As três libs são o caminho mais limpo: têm `pyproject.toml` próprio, não importam nada de `atest` e não precisam
da configuração do projeto. Cada uma tem um README:
[llm_gateway](../libs/llm_gateway/README.md), [imaging](../libs/imaging/README.md) e
[obslog](../libs/obslog/README.md).

## Passo 0: clonar e criar o ambiente

```bash
git clone <url-do-repositório> atestai
cd atestai
git checkout <tag-ou-commit>     # fixe uma versão: o outro projeto não deve mudar de comportamento sozinho
```

Use Python 3.11 ou mais novo.

## Nível 1: as libs genéricas

### Instalar no seu projeto

No ambiente virtual do **seu** projeto:

```bash
pip install -e <clone>/libs/llm_gateway[anthropic]   # extras: [openai], [google], [pdf]
pip install -e <clone>/libs/imaging                  # extra [pdf] para fotos de dentro de PDF
pip install -e <clone>/libs/obslog
```

Sem clonar, dá para instalar direto do git:

```bash
pip install "llm-gateway[anthropic] @ git+<url-do-repositório>@<tag>#subdirectory=libs/llm_gateway"
```

Dentro do Itaú, para a IARA instale também `iara_genai_sdk` pelo Artifactory interno e defina `IARA_CLIENT_ID` e
`IARA_CLIENT_SECRET`. Os modelos ficam no formato `iara:<modelo>` (ex.: `iara:gpt-4.1`).

### Usar

```python
from pydantic import BaseModel
from llm_gateway import TextPart
from llm_gateway.client import GatewayClient, GatewayConfig

class Resumo(BaseModel):
    titulo: str
    pontos: list[str]

client = GatewayClient(GatewayConfig(default_provider="anthropic"))
resumo, chamada = client.structured(
    task="resumo",
    system="Resuma em um título e até 3 pontos.",
    parts=[TextPart("O fornecedor trocou seis tomadas e um disjuntor.")],
    output=Resumo,                         # a resposta já vem validada como Resumo
    model="anthropic:claude-sonnet-5-5",   # ou "iara:gpt-4.1", "openai:...", "google:..."
    max_tokens=500,
    meta={},
)
print(resumo.titulo, chamada.input_tokens, chamada.output_tokens)
```

```python
from imaging import compute_hashes, distance, exif_date

d = distance(compute_hashes("foto_nova.jpg"), compute_hashes("foto_antiga.jpg"))   # 0 = idênticas, 128 = máximo
print(d, exif_date("foto_nova.jpg"))
```

O Atest.AI considera uma foto reaproveitada quando a distância fica até `hash_max_distance`, em `config/rubric.toml`.
Calibre esse limite com as suas fotos.

```python
from pathlib import Path
from obslog import EventLogger, bind, configure

configure(["meu_projeto"], json_path=Path("logs/eventos.jsonl"))
log = EventLogger("meu_projeto")
with bind(pedido="123"):
    log.event("analise_iniciada", origem="api")   # sai com pedido=123
```

Exemplo completo, que roda sem chave (o gateway usa um provedor falso):
[`examples/reuso/usar_libs.py`](../examples/reuso/usar_libs.py).

```bash
python <clone>/examples/reuso/usar_libs.py              # usa duas fotos do histórico do clone
python <clone>/examples/reuso/usar_libs.py a.jpg b.jpg  # ou as suas
```

Saída esperada:

```text
[gateway] tentativa 1: 'resposta de modelo-a' | do cache=False | tokens=120
[gateway] tentativa 2: 'resposta de modelo-a' | do cache=True | tokens=0
[imaging] distância entre as fotos: 46 | EXIF de IMG_20260614_093822.jpg: 2026-06-14 09:38:22
[obslog] {"ts": "...", "level": "INFO", "logger": "meu_projeto", "msg": "analise_iniciada", "pedido": "123", ...}
```

## Nível 2: o núcleo do Atest.AI (`atest`)

O pacote `atest` ainda **não** é instalável com `pip` (o `pyproject.toml` da raiz não declara pacotes). Hoje, o seu
projeto aponta o Python para o clone:

```bash
pip install -r <clone>/requirements.txt
# bash
export PYTHONPATH=<clone>
# PowerShell
$env:PYTHONPATH = "<clone>"
```

Ao ser importado, o `atest` põe sozinho `libs/*/src` no caminho de import, então não é preciso instalar as libs à
parte.

### Configuração

A configuração vem sempre de `<clone>/config/*.toml`, qualquer que seja a pasta de onde o seu código roda. Ajuste o que
precisar sem editar os arquivos:

```python
from pathlib import Path
from atest.adapters.outbound.config_loader import load_settings

cfg = load_settings().with_overrides(**{
    "execution.mode": "simulated",           # "api" chama o modelo de [models] (precisa da chave)
    "paths.output": Path("saidas/atest"),    # tudo que o Atest.AI grava fica no SEU projeto
    "paths.database": Path("saidas/atest.db"),
    "paths.logs": Path("saidas/logs"),
    "paths.cache": Path("saidas/cache"),
})
```

Também valem variáveis de ambiente no formato `ATEST_<SECAO>__<CAMPO>`, por exemplo `ATEST_EXECUTION__MODE=api` e
`ATEST_MODELS__MAIN=iara:gpt-4.1`. Para a IARA, siga a seção "Rodando no Itaú (IARA GenAI)" do
[README](../README.md#rodando-no-itaú-iara-genai).

> Redirecione `paths.*` como acima. Senão, o Atest.AI grava em `<clone>/output/`, e alguns arquivos dessa pasta são
> rastreados pelo git.

### Chamar as capacidades

```python
from atest.adapters.outbound.repository import References, load_ticket, read_ticket_quote
from atest.application.analysis import AnalysisContext
from atest.application.session import LlmSession
from atest.bootstrap import ComponentFactory
from atest.domain.score import ScoreCalculator

# 1. Ler a planilha padrão do orçamento (sem LLM)
ticket = load_ticket(cfg.tickets_dir / "00534519")
quote = read_ticket_quote(ticket)

# 2. A régua: apontamentos → score, confiança e recomendação (sem LLM)
regua = ScoreCalculator(References(cfg).rubric)
r = regua.compute([regua.finding("price_above_reference", "preço acima da LPU", "item 1")])

# 3. A análise completa (as 10 etapas). Monte o orquestrador uma vez e reaproveite.
orquestrador = ComponentFactory(cfg).orchestrator()
parecer = orquestrador.analyze(ticket)          # Assessment (Pydantic)
parecer.model_dump(mode="json")                 # JSON completo do parecer

# 4. Só algumas etapas: cada uma enxerga apenas o que as anteriores gravaram no contexto
ctx = AnalysisContext(ticket=ticket, session=LlmSession(orquestrador.client, cfg, ticket.id))
etapas = {e.name: e for e in orquestrador.stages}
for nome in ("checklist", "scope", "quote"):
    etapas[nome].run(ctx)
print(ctx.items, ctx.findings)
```

Exemplo completo: [`examples/reuso/usar_atest.py`](../examples/reuso/usar_atest.py). Ele roda em modo simulado, sem
chave e sem custo, e grava tudo numa pasta temporária.

```bash
python <clone>/examples/reuso/usar_atest.py            # chamado 00534519
python <clone>/examples/reuso/usar_atest.py 03000013   # outro chamado com gabarito
```

Saída esperada para `00534519`:

```text
[orçamento] 5 itens; 1º: Tomada 2P+T 10A c/ placa a R$ 28.00
[régua] score 94 | approve | confiança high
[análise] 00534519: score 88 | return_to_supplier
           - price_above_reference: Preço acima da referência
           - duplicate_item: Item cobrado em duplicidade
[etapas] após o orçamento: ['duplicate_item', 'price_above_reference']
[lambda] ok=True status=200 score=88
```

A primeira execução demora alguns minutos, porque indexa as fotos da base para a checagem de reaproveitamento. As
seguintes são rápidas.

O modo simulado responde a partir do gabarito em `data/ground_truth` e só funciona com os chamados que têm gabarito
(prefixos `00`, `01`, `02` e `03`). Com chamados seus, use `execution.mode = "api"`.

### Usar os seus dados em vez das pastas do Atest.AI

As etapas não leem arquivos diretamente. Elas usam **portas** (protocolos em
[`atest/application/ports.py`](../atest/application/ports.py)), e você pode trocar qualquer uma por um adaptador seu:

| Porta | O que faz | Para trocar |
|---|---|---|
| `TicketSource` | orçamento do chamado e outros chamados para comparação | `default_ports(cfg).replace(tickets=MeuRepositorio())` |
| `MediaPort` | conteúdo dos anexos para o modelo e data EXIF | `.replace(media=MinhaMidia())` (ex.: ler do S3) |
| `ContractRepository` | contrato do fornecedor vigente | `.replace(contracts=MeusContratos())` |
| `PhotoIndexPort` | fotos de outros chamados, para detectar reaproveitamento | `Orchestrator(..., photo_index=MeuIndice())` |
| `LlmClient` | quem responde às perguntas ao modelo | `ComponentFactory(cfg).orchestrator(client=MeuCliente())` |

Exemplo de montagem com portas próprias:

```python
from atest.application.pipeline import Orchestrator
from atest.application.ports import default_ports

portas = default_ports(cfg).replace(media=MinhaMidia())
orquestrador = Orchestrator(cfg, References(cfg), ComponentFactory(cfg).client(), photo_index=None, ports=portas)
```

O chamado de entrada é um `LoadedTicket`, com os dados do `ticket.json` e os anexos numerados. O jeito mais simples de
montar um a partir dos seus dados é gravar a pasta no formato de `data/tickets/<id>/` e chamar `load_ticket`. O contrato
de entrada está na seção "Contrato de entrada" do [README](../README.md#contrato-de-entrada).

### Trocar o comportamento sem mexer no código

- **Etapas:** passe outra lista em `Orchestrator(stages=[...])`, por exemplo só checklist, escopo e orçamento. Veja
  [agentes-pipeline.md](agentes-pipeline.md).
- **Régua:** use `with_overrides` ou um `config/settings.local.toml` no clone (fora do git) para ativar ou desativar
  tipos de apontamento, severidades e faixas.
- **Prompts:** use `config/prompts.toml`. A versão dos prompts entra em cada parecer (`prompts_version`).
- **Modelos:** use `[models]`, `[models.tasks]` (um por tarefa) e `[models.fallback]`.

## Nível 3: como serviço (sem importar código)

### Contrato da Lambda

O handler `main.lambda_handler` recebe um evento JSON e devolve o parecer, sem gravar no banco:

```jsonc
// entrada
{"ticket_id": "00534519"}
{"ticket": { /* ticket.json */ }, "attachments": [{"file_name": "foto.jpg", "s3_uri": "s3://bucket/chave"}]}
// saída
{"ok": true, "status": 200, "run_id": "...", "ticket_id": "...", "assessment": { /* parecer */ }}
{"ok": false, "status": 400, "error": "..."}
```

Para testar localmente: `python main.py --event evento.json`. No código Python, o mesmo contrato está em
`TicketHandler(cfg).handle(evento)` (`atest/adapters/inbound/lambda_handler.py`).

### API HTTP do painel

`python main.py` sobe a API em `http://localhost:8000`. A documentação interativa (OpenAPI) fica em
`http://localhost:8000/docs`.

```bash
curl -X POST localhost:8000/api/runs -H "Content-Type: application/json" \
     -d '{"tickets": ["00534519"], "mode": "simulated"}'
curl localhost:8000/api/runs/<id>   # acompanhe até status = "completed"
```

A resposta de `GET /api/runs/<id>` traz, para cada chamado, `tickets.<id_do_chamado>` com `status`, `score`,
`recommendation` e o parecer completo em `assessment`.

## Testar a integração no seu projeto

Use o modo simulado no seu CI: é determinístico, não precisa de chave e não custa nada.

```python
# tests/test_integracao_atest.py, no SEU projeto
import pytest
from atest.adapters.outbound.config_loader import load_settings
from atest.adapters.outbound.repository import load_ticket
from atest.bootstrap import ComponentFactory


@pytest.fixture(scope="session")
def orquestrador(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("atest")
    cfg = load_settings().with_overrides(**{
        "execution.mode": "simulated",
        "llm.use_disk_cache": False,
        "paths.output": tmp / "output", "paths.database": tmp / "atest.db",
        "paths.logs": tmp / "logs", "paths.cache": tmp / "cache",
    })
    return cfg, ComponentFactory(cfg).orchestrator()


def test_chamado_com_duplicidade_volta_ao_fornecedor(orquestrador):
    cfg, orq = orquestrador
    parecer = orq.analyze(load_ticket(cfg.tickets_dir / "00534519"))
    assert parecer.recommendation.value == "return_to_supplier"
    assert {f.kind for f in parecer.findings} >= {"duplicate_item", "price_above_reference"}
```

Mais exemplos de testes, um por capacidade, estão em [como-testar.md](como-testar.md) e em
[`tests/exemplos/`](../tests/exemplos/).

## Cuidados

- **Fixe a versão** (tag ou commit). Mudar a régua, os prompts ou o modelo muda os pareceres. Cada parecer leva
  `rubric_version`, `prompts_version` e `config_signature` para rastrear isso.
- **Não grave dentro do clone.** Redirecione `paths.*` para o seu projeto.
- **Windows:** o log fica aberto enquanto o processo roda. Se apagar a pasta de saída no fim, use
  `tempfile.TemporaryDirectory(ignore_cleanup_errors=True)`, como nos exemplos.
- **Custo:** no modo API, toda chamada fica em `parecer.llm_calls`, com tokens e custo. Use `llm.use_disk_cache = true`
  em desenvolvimento para não pagar duas vezes pela mesma pergunta.
- **Dúvidas sobre o fluxo interno:** veja [agentes-pipeline.md](agentes-pipeline.md), que explica como as etapas trocam
  informação e quais técnicas usam.
