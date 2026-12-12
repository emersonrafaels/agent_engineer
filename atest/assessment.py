"""Atalho: o módulo mudou para `atest.application.stages.assessment` (arquitetura hexagonal). Mantido para imports antigos."""

import sys

import atest.application.stages.assessment as _m

sys.modules[__name__] = _m
