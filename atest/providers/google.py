"""Atalho: o módulo mudou para `llm_gateway.providers.google` (lib reutilizável em libs/llm_gateway)."""

import sys

import llm_gateway.providers.google as _m

sys.modules[__name__] = _m
