"""Fixtures dos testes de exemplo (leia junto com tests/exemplos/README.md).

Herdam do tests/conftest.py a configuração `cfg` (modo simulado, saídas em pasta temporária) e `ref` (LPU, régua e
checklists). Aqui ficam só os atalhos que os exemplos repetem.
"""

from collections.abc import Callable
from pathlib import Path

import pytest

from atest.adapters.outbound.repository import load_ticket
from atest.application.pipeline import Orchestrator
from atest.bootstrap import ComponentFactory
from atest.domain.tickets import LoadedTicket

ROOT = Path(__file__).resolve().parents[2]
# Cache dos hashes de fotos fora da pasta temporária: indexar as fotos da base leva ~1,5 min na primeira execução e
# segundos nas seguintes. O .cache/ é ignorado pelo git, e a chave do cache tem caminho, tamanho e data do arquivo, então
# foto alterada é recalculada. O cache de respostas do LLM continua desligado (llm.use_disk_cache = false).
HASH_CACHE = ROOT / ".cache" / "exemplos"


@pytest.fixture(scope="session")
def cfg(cfg):
    """A `cfg` do tests/conftest.py (modo simulado, saídas temporárias) com o cache de hashes persistente."""
    return cfg.with_overrides(**{"paths.cache": HASH_CACHE})


@pytest.fixture(scope="session")
def fabrica(cfg) -> ComponentFactory:
    """Composition root: o mesmo objeto que a CLI, a Lambda e o painel usam para montar as peças."""
    return ComponentFactory(cfg)


@pytest.fixture(scope="session")
def orquestrador(fabrica) -> Orchestrator:
    """Orquestrador montado uma vez para a sessão inteira (indexar as fotos da base é o passo mais lento)."""
    return fabrica.orchestrator()


@pytest.fixture(scope="session")
def chamado(cfg) -> Callable[[str], LoadedTicket]:
    """`chamado("00534519")` carrega a pasta data/tickets/00534519 (ticket.json + anexos numerados)."""

    def carregar(ticket_id: str) -> LoadedTicket:
        return load_ticket(cfg.tickets_dir / ticket_id)

    return carregar
