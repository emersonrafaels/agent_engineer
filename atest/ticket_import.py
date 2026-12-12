"""Atalho: o módulo mudou para `atest.adapters.outbound.ticket_import` (arquitetura hexagonal). Mantido para imports antigos."""

import sys

import atest.adapters.outbound.ticket_import as _m

sys.modules[__name__] = _m
