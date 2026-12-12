"""Atalho: o módulo mudou para `atest.application.stages.documents` (arquitetura hexagonal). Mantido para imports antigos."""

import sys

import atest.application.stages.documents as _m

sys.modules[__name__] = _m
