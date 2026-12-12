"""Adaptador `TicketSource` sobre as pastas de chamados: um chamado por subpasta (ticket.json + anexos) e o orçamento
na planilha Excel do chamado."""

from __future__ import annotations

import logging
from pathlib import Path

from atest.adapters.outbound.repository import load_ticket, read_ticket_quote
from atest.domain import Attachment, Quote
from atest.domain.tickets import LoadedTicket

log = logging.getLogger("atest.related")


class FileTickets:
    """Chamados da pasta atual e do histórico.

    Attributes:
        folders: (pasta com uma subpasta por chamado, origem), na ordem em que a base é lida.
    """

    def __init__(self, tickets_dir: Path, history_dir: Path):
        self.folders = ((Path(tickets_dir), "tickets"), (Path(history_dir), "history"))

    def quote(self, ticket: LoadedTicket, attachment: Attachment | None = None) -> Quote:
        return read_ticket_quote(ticket, attachment)

    def others(self) -> list[tuple[LoadedTicket, str]]:
        entries: list[tuple[LoadedTicket, str]] = []
        for folder, source in self.folders:
            if not folder.exists():
                continue
            for p in sorted(folder.iterdir()):
                if not (p / "ticket.json").exists():
                    continue
                try:
                    entries.append((load_ticket(p), source))
                except (OSError, ValueError) as e:  # chamado ilegível não derruba a análise dos outros
                    log.warning("chamado %s ignorado na comparação: %s", p.name, e)
        return entries
