"""Atalho: o módulo mudou para `atest.application.backtest` (arquitetura hexagonal). Mantido para imports antigos."""

import sys

import atest.application.backtest as _m

sys.modules[__name__] = _m
