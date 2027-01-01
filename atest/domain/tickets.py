"""Chamado carregado (dados + pasta + anexos), gabarito do dataset e erro de planilha fora do padrão."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from atest.domain.models import Attachment, Recommendation, Ticket


class QuoteError(ValueError):
    """Planilha fora do padrão (abas/tabelas/colunas) ou com valores inválidos."""


class LoadedTicket(BaseModel):
    """Chamado + pasta + anexos numerados."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    data: Ticket
    folder: Path
    attachments: list[Attachment]

    @property
    def id(self) -> str:
        return self.data.ticket_id

    def attachment(self, name: str) -> Attachment | None:
        """Anexo pelo número (como no rótulo 'Anexo N')."""
        return next((a for a in self.attachments if a.name == name), None)

    @property
    def spreadsheets(self) -> list[Attachment]:
        """Anexos que são planilhas Excel."""
        return [a for a in self.attachments if a.is_spreadsheet]


class GroundTruth(BaseModel):
    """Resposta esperada de um chamado do dataset sintético."""

    model_config = ConfigDict(extra="ignore")

    ticket_id: str
    recommendation: Recommendation
    score: int | None
    confidence: str | None
    checklist_ok: bool
    missing: list[str]
    findings: list[str]
    optional: list[str] = []
    grades: dict[str, int | None] | None = None
    maintenance_type: str
    moment: str = "execution"
    before_applicable: bool = True
    dataset: str = "scenarios"
    service_template: str | None = None
    defects: list[str] = []
    amount_at_issue: float | None = None
    items: list[dict[str, Any]]
    attachments: dict[str, dict[str, Any]]
    scenario: dict[str, str] | None = (
        None  # catálogo de cenários (0300…): id, título e o que o chamado testa
    )
