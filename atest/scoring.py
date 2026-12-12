"""Atalho: o módulo mudou para `atest.application.stages.scoring` (arquitetura hexagonal). Mantido para imports antigos."""

import sys

import atest.application.stages.scoring as _m

sys.modules[__name__] = _m
