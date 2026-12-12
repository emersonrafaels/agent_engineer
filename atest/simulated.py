"""Atalho: o módulo mudou para `atest.adapters.outbound.simulated_llm` (arquitetura hexagonal). Mantido para imports antigos."""

import sys

import atest.adapters.outbound.simulated_llm as _m

sys.modules[__name__] = _m
