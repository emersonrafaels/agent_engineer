"""Atalho: o módulo mudou para `atest.adapters.outbound.backtest_export` (arquitetura hexagonal). Mantido para imports antigos."""

import sys

import atest.adapters.outbound.backtest_export as _m

sys.modules[__name__] = _m
