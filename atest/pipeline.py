"""Atalho: o módulo mudou para `atest.application.pipeline` (arquitetura hexagonal). Mantido para imports antigos."""

import sys

import atest.application.pipeline as _m

sys.modules[__name__] = _m
