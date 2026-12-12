"""Atalho: o módulo mudou para `atest.application.stages.related` (arquitetura hexagonal). Mantido para imports antigos."""

import sys

import atest.application.stages.related as _m

sys.modules[__name__] = _m
