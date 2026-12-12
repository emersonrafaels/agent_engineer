"""Atalho: o módulo mudou para `atest.application.stages.scope` (arquitetura hexagonal). Mantido para imports antigos."""

import sys

import atest.application.stages.scope as _m

sys.modules[__name__] = _m
