"""Portas da aplicação: o que as etapas da análise precisam do mundo de fora, como `Protocol`.

As etapas só conhecem estas interfaces. As implementações ficam em `atest.adapters.outbound` (pastas de chamados,
planilhas Excel, fotos, contratos em arquivo) e quem as liga é o `atest.bootstrap`. Nos testes, basta passar um
objeto com os mesmos métodos (por exemplo, um `MediaPort` que não abre arquivo nenhum).

Para que as etapas e os casos de uso possam ser montados sem passar adaptadores (como os testes e o código antigo
fazem), os padrões ficam em `DEFAULTS`, preenchido pelo `atest.bootstrap` na primeira vez que um é pedido. Quem
registra o bootstrap é o carregador da configuração, do mesmo jeito que registra o carregador do cadastro. Assim a
aplicação nunca importa um adaptador.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from llm_gateway.contract import Part

from atest.domain import Attachment, Quote, Rubric, Supplier
from atest.domain.tickets import GroundTruth, LoadedTicket

if TYPE_CHECKING:
    from atest.application.settings import Settings


class TicketSource(Protocol):
    """Chamados e seus orçamentos."""

    def quote(self, ticket: LoadedTicket, attachment: Attachment | None = None) -> Quote:
        """Orçamento do chamado (planilha indicada, ou a primeira). Levanta `QuoteError` (fora do padrão) ou
        `IndexError` (sem planilha)."""
        ...

    def others(self) -> list[tuple[LoadedTicket, str]]:
        """Os outros chamados da base, com a origem ("tickets" ou "history"); os ilegíveis ficam de fora."""
        ...


class MediaPort(Protocol):
    """Conteúdo dos anexos para o modelo e metadados das fotos."""

    def parts(self, attachment: Attachment, max_side: int) -> list[Part]:
        """Rótulo "Anexo N" + o conteúdo do anexo (imagem reduzida a `max_side` ou PDF), em formato neutro."""
        ...

    def taken_at(self, path: Path) -> datetime | None:
        """Data em que a foto foi tirada (EXIF), quando a câmera grava."""
        ...


class SimilarPhoto(Protocol):
    """Foto de outro chamado parecida com a procurada."""

    ticket_id: str
    file: str


class PhotoIndexPort(Protocol):
    """Fotos de outros chamados, para detectar reaproveitamento."""

    def find(
        self, ticket_id: str, submission: date, photo: Path, rubric: Rubric
    ) -> Sequence[tuple[int, SimilarPhoto]]:
        """Fotos de chamados ANTERIORES parecidas com `photo`: pares (distância, foto), da mais parecida."""
        ...


class ContractRepository(Protocol):
    """Contratos publicados dos fornecedores."""

    def find(self, supplier: Supplier, category: str, day: date) -> Any:
        """Contrato publicado do fornecedor para a categoria, vigente no dia (None se não houver)."""
        ...


@dataclass(frozen=True)
class StagePorts:
    """As portas que as etapas recebem.

    Attributes:
        tickets: chamados e orçamentos.
        media: conteúdo dos anexos e data das fotos.
        contracts: contratos dos fornecedores.
    """

    tickets: TicketSource
    media: MediaPort
    contracts: ContractRepository

    def replace(self, **ports: Any) -> StagePorts:
        """Cópia com algumas portas trocadas (ex.: `ports.replace(media=FakeMedia())`)."""
        return dataclasses.replace(self, **ports)


class TicketRepository(Protocol):
    """Pastas de chamados e gabaritos, para os casos de uso (lote, validação, backtest, avaliação)."""

    def list(self, tickets_dir: Path, ids: list[str] | None = None) -> list[Path]:
        """Pastas dos chamados (todas, ou só as de `ids`, na ordem pedida)."""
        ...

    def load(self, folder: Path) -> LoadedTicket:
        """Chamado da pasta (dados, anexos numerados)."""
        ...

    def ground_truth(self, ground_truth_dir: Path, ticket_id: str) -> GroundTruth | None:
        """Gabarito do chamado, quando há."""
        ...


class ReferenceProvider(Protocol):
    """LPU, régua e checklists que as etapas consultam."""

    @property
    def rubric(self) -> Rubric: ...

    @property
    def lpu(self) -> dict[str, dict[str, Any]]: ...

    @property
    def attachment_categories(self) -> dict[str, str]: ...

    def requirements(self, ticket: Any) -> list[Any]: ...

    def lpu_text(self, workstream: str) -> str: ...

    def bdi(self, branch: Any, workstream: str) -> Any:
        """BDI da agência na esteira (`BdiCheck`): o fator que multiplica o preço LPU."""
        ...


class RunStore(Protocol):
    """Onde o lote grava execução, pareceres, erros e validação (o banco do painel)."""

    def run(self, run_id: str) -> Any: ...
    def run_assessments(self, run_id: str) -> list[Any]: ...
    def create_run(self, run_id: str, **fields: Any) -> Any: ...
    def reopen_run(self, run_id: str) -> Any: ...
    def save_assessment(self, assessment: Any) -> Any: ...
    def save_run_errors(self, run_id: str, errors: dict[str, str]) -> Any: ...
    def save_validation(self, run_id: str, validation: dict[str, Any]) -> Any: ...
    def interrupt_run(self, run_id: str, **fields: Any) -> Any: ...
    def complete_run(self, run_id: str, **fields: Any) -> Any: ...


# --------------------------------------------------------------------------- padrões (ligados pelo bootstrap)
@dataclass
class Defaults:
    """Adaptadores usados quando quem monta uma etapa ou um caso de uso não passa os seus.

    Attributes:
        stage_ports: configuração → portas das etapas.
        tickets: repositório de chamados e gabaritos.
        orchestrator: configuração → orquestrador montado (cliente de LLM, índice de fotos), para o lote.
    """

    stage_ports: Callable[[Settings], StagePorts] | None = None
    tickets: TicketRepository | None = None
    orchestrator: Callable[[Settings], Any] | None = None


DEFAULTS = Defaults()
_loader: Callable[[], None] | None = None


def set_defaults_loader(loader: Callable[[], None]) -> None:
    """Registra quem preenche `DEFAULTS` na primeira vez que um padrão é pedido (o carregador da configuração
    registra o `atest.bootstrap`, do mesmo jeito que registra o carregador do cadastro)."""
    global _loader
    _loader = loader


def _default(name: str) -> Any:
    global _loader
    value = getattr(DEFAULTS, name)
    if value is None and _loader is not None:
        loader, _loader = _loader, None
        loader()
        value = getattr(DEFAULTS, name)
    if value is None:
        raise RuntimeError(f"adaptador padrão '{name}' não registrado: monte pelo atest.bootstrap (ou passe-o explicitamente)")
    return value


def default_ports(cfg: Settings) -> StagePorts:
    """Portas padrão das etapas para a configuração (as de arquivo)."""
    return _default("stage_ports")(cfg)


def tickets() -> TicketRepository:
    """Repositório padrão de chamados e gabaritos (as pastas de dados)."""
    return _default("tickets")


def default_orchestrator(cfg: Settings) -> Any:
    """Orquestrador montado com os adaptadores da configuração (cliente de LLM, índice de fotos)."""
    return _default("orchestrator")(cfg)
