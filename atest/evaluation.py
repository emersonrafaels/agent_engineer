"""Atalho: o módulo mudou para `atest.application.evaluation` (arquitetura hexagonal). Mantido para imports antigos."""

import sys

import atest.application.evaluation as _m

sys.modules[__name__] = _m
