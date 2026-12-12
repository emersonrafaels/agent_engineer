"""Portas da aplicação: o que as etapas da análise precisam do mundo de fora, como `Protocol`.

As etapas só conhecem estas interfaces. As implementações ficam em `atest.adapters.outbound` (pastas de chamados,
planilhas Excel, fotos, contratos em arquivo) e quem as liga é o `atest.bootstrap`. Nos testes, basta passar um
objeto com os mesmos métodos (por exemplo, um `MediaPort` que não abre arquivo nenhum).

Para que as etapas possam ser montadas sem passar portas (como os testes e o código antigo fazem), o adaptador de
arquivos registra a fábrica padrão com `set_default_ports` — do mesmo jeito que a configuração registra o
carregador do cadastro. Assim a aplicação nunca importa um adaptador.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from llm_gateway.contract import Part

from ..domain import Attachment, Quote, Rubric, Supplier
from ..domain.tickets import LoadedTicket

if TYPE_CHECKING:
    from ..config import Settings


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


_default_factory: Callable[[Settings], StagePorts] | None = None


def set_default_ports(factory: Callable[[Settings], StagePorts]) -> None:
    """Registra a fábrica das portas usadas quando uma etapa é montada sem `ports` (o adaptador de arquivos faz isso)."""
    global _default_factory
    _default_factory = factory


def default_ports(cfg: Settings) -> StagePorts:
    """Portas padrão para a configuração (as de arquivo, registradas pelo carregador da configuração)."""
    if _default_factory is None:
        raise RuntimeError("portas padrão não registradas: importe atest.config (ou passe ports=) antes de montar as etapas")
    return _default_factory(cfg)
