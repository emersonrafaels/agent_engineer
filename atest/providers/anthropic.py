"""Atalho: o módulo mudou para `llm_gateway.providers.anthropic` (lib reutilizável em libs/llm_gateway)."""

import sys

import llm_gateway.providers.anthropic as _m

sys.modules[__name__] = _m
