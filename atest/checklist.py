"""Atalho: o módulo mudou para `atest.application.stages.checklist` (arquitetura hexagonal). Mantido para imports antigos."""

import sys

import atest.application.stages.checklist as _m

sys.modules[__name__] = _m
