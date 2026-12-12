"""Atalho: o módulo mudou para `llm_gateway.contract` (lib reutilizável em libs/llm_gateway)."""

import sys

import llm_gateway.contract as _m

sys.modules[__name__] = _m
