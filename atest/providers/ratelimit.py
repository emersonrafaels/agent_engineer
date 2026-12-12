"""Atalho: o módulo mudou para `llm_gateway.ratelimit` (lib reutilizável em libs/llm_gateway)."""

import sys

import llm_gateway.ratelimit as _m

sys.modules[__name__] = _m
