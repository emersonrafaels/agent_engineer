"""Portas padrão das etapas: chamados em pasta, anexos em disco e contratos em arquivo, conforme a configuração."""

from __future__ import annotations

from typing import TYPE_CHECKING

from atest.adapters.outbound.fs_tickets import FileTickets
from atest.adapters.outbound.media import FileMedia
from atest.application.ports import StagePorts

if TYPE_CHECKING:
    from atest.application.settings import Settings


def file_ports(cfg: Settings) -> StagePorts:
    """As portas de arquivo para a configuração (pastas de chamados, histórico e contratos)."""
    from atest.adapters.outbound.contracts_fs import ContractStore

    return StagePorts(
        tickets=FileTickets(cfg.tickets_dir, cfg.history_dir),
        media=FileMedia(),
        contracts=ContractStore(cfg.contracts_dir),
    )
