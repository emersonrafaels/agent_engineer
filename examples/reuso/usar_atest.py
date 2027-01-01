"""Reuso do núcleo do Atest.AI (pacote `atest`) em OUTRO projeto: análise completa, uma etapa, a régua e a Lambda.

No outro projeto, aponte o Python para o clone (o pacote `atest` põe sozinho `libs/*/src` no caminho de import):

    pip install -r <clone>/requirements.txt
    # bash:        export PYTHONPATH=<clone>
    # PowerShell:  $env:PYTHONPATH = "<clone>"

Rode:  python usar_atest.py [id_do_chamado]      (padrão: 00534519, em modo simulado, sem chave e sem custo)

A configuração vem de <clone>/config/*.toml. Mude o que precisar com `with_overrides` (como abaixo) ou com variáveis
ATEST_<SECAO>__<CAMPO> (ex.: ATEST_EXECUTION__MODE=api). Saídas, banco, logs e cache vão para uma pasta temporária.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from atest.adapters.inbound.lambda_handler import TicketHandler
from atest.adapters.outbound.config_loader import load_settings
from atest.adapters.outbound.repository import References, load_ticket, read_ticket_quote
from atest.application.analysis import AnalysisContext
from atest.application.session import LlmSession
from atest.bootstrap import ComponentFactory
from atest.domain.score import ScoreCalculator


def configuracao(tmp: Path):
    """A configuração do clone, em modo simulado e com tudo que é gravado numa pasta temporária."""
    return load_settings().with_overrides(
        **{
            "execution.mode": "simulated",  # "api" chama o provedor de [models]; precisa da chave no ambiente
            "paths.output": tmp / "output",
            "paths.database": tmp / "atest.db",
            "paths.logs": tmp / "logs",
            "paths.cache": tmp / "cache",
            "observability.log_console": False,
        }
    )


def ler_orcamento(cfg, ticket_id: str) -> None:
    """Capacidade sem LLM: ler a planilha padrão do orçamento."""
    quote = read_ticket_quote(load_ticket(cfg.tickets_dir / ticket_id))
    print(f"[orçamento] {len(quote.items)} itens; 1º: {quote.items[0].description} a R$ {quote.items[0].unit_value:.2f}")


def usar_regua(cfg) -> None:
    """Capacidade sem LLM: a régua transforma apontamentos em score e recomendação."""
    regua = ScoreCalculator(References(cfg).rubric)
    r = regua.compute([regua.finding("price_above_reference", "preço acima da LPU", "item 1")])
    print(f"[régua] score {r.score} | {r.recommendation.value} | confiança {r.confidence.value}")


def analisar(orquestrador, cfg, ticket_id: str) -> None:
    """A análise completa: as 10 etapas e o parecer (`Assessment`, um modelo Pydantic)."""
    parecer = orquestrador.analyze(load_ticket(cfg.tickets_dir / ticket_id))
    print(f"[análise] {ticket_id}: score {parecer.score} | {parecer.recommendation.value}")
    for f in parecer.findings:
        print(f"           - {f.kind}: {f.description}")
    # parecer.model_dump(mode="json") dá o JSON completo para guardar ou devolver por API


def uma_etapa(orquestrador, cfg, ticket_id: str) -> None:
    """Uma etapa sozinha. Ela só enxerga o que as anteriores gravaram no contexto: o orçamento precisa do escopo."""
    ticket = load_ticket(cfg.tickets_dir / ticket_id)
    ctx = AnalysisContext(ticket=ticket, session=LlmSession(orquestrador.client, cfg, ticket.id))
    etapas = {e.name: e for e in orquestrador.stages}
    for nome in ("checklist", "scope", "quote"):
        etapas[nome].run(ctx)
    print(f"[etapas] após o orçamento: {sorted(f.kind for f in ctx.findings)}")


def pela_lambda(cfg, ticket_id: str) -> None:
    """A mesma análise pelo contrato da Lambda: evento JSON entra, parecer JSON sai (sem gravar no banco)."""
    resposta = TicketHandler(cfg).handle({"ticket_id": ticket_id})
    print(f"[lambda] ok={resposta['ok']} status={resposta['status']} score={resposta['assessment']['score']}")
    json.dumps(resposta, default=str)  # serializável: pode voltar direto numa API


if __name__ == "__main__":
    ticket_id = sys.argv[1] if len(sys.argv) > 1 else "00534519"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        cfg = configuracao(Path(tmp))
        ler_orcamento(cfg, ticket_id)
        usar_regua(cfg)
        # Monte o orquestrador uma vez e reaproveite: indexar as fotos da base é o passo mais lento.
        orquestrador = ComponentFactory(cfg).orchestrator()
        analisar(orquestrador, cfg, ticket_id)
        uma_etapa(orquestrador, cfg, ticket_id)
        pela_lambda(cfg, ticket_id)
