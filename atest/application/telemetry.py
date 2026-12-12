"""Telemetria da aplicação: eventos estruturados no logger "atest", com o contexto da execução, do chamado e da
etapa (lib `obslog`). Como cada evento vira texto e para onde vai (arquivo JSON, terminal em português) é escolha
do adaptador `atest.adapters.outbound.telemetry`."""

from __future__ import annotations

from contextlib import AbstractContextManager
from typing import Any

import obslog

_events = obslog.EventLogger("atest")
log = _events.logger
event = _events.event
waiting = _events.waiting


def context(run: str | None = None, ticket: str | None = None) -> AbstractContextManager[None]:
    """Associa a execução e o chamado a todos os eventos registrados dentro do bloco."""
    return obslog.bind(run=run, ticket=ticket)


def timed_stage(name: str, durations: dict[str, float]) -> AbstractContextManager[None]:
    """Mede e registra a duração de uma etapa do pipeline (eventos stage_start, stage_end e stage_error)."""
    return _events.timed("stage", name, durations)


def current(field: str) -> Any:
    """Campo de contexto em vigor ("run", "ticket" ou "stage"), ou None."""
    return obslog.fields().get(field)


__all__ = ["context", "current", "event", "log", "timed_stage", "waiting"]
