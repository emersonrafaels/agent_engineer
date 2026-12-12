"""Portas padrão das etapas: chamados em pasta, anexos em disco e contratos em arquivo, conforme a configuração."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ...application.ports import StagePorts
from .fs_tickets import FileTickets
from .media import FileMedia

if TYPE_CHECKING:
    from ...config import Settings


def file_ports(cfg: Settings) -> StagePorts:
    """As portas de arquivo para a configuração (pastas de chamados, histórico e contratos)."""
    from ...contracts import ContractStore

    return StagePorts(
        tickets=FileTickets(cfg.tickets_dir, cfg.history_dir),
        media=FileMedia(),
        contracts=ContractStore(cfg.contracts_dir),
    )
