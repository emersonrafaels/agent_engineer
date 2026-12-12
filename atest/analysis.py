"""Atalho: o módulo mudou para `atest.application.analysis` (arquitetura hexagonal). Mantido para imports antigos."""

import sys

import atest.application.analysis as _m

sys.modules[__name__] = _m
