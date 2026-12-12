"""Atalho: o módulo mudou para `atest.adapters.outbound.demo_guide` (arquitetura hexagonal). Mantido para imports antigos."""

import sys

import atest.adapters.outbound.demo_guide as _m

sys.modules[__name__] = _m
