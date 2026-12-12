"""Atalho: o módulo mudou para `atest.application.costs` (arquitetura hexagonal). Mantido para imports antigos."""

import sys

import atest.application.costs as _m

sys.modules[__name__] = _m
