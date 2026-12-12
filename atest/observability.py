"""Atalho: telemetria em `atest.application.telemetry` (eventos) e `atest.adapters.outbound.telemetry` (texto em
português, formatadores, configuração dos destinos). Mantido para os imports antigos."""

import sys

import atest.adapters.outbound.telemetry as _m

sys.modules[__name__] = _m
