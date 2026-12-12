"""Atalho: o módulo mudou para `atest.application.stages.photos` (arquitetura hexagonal). Mantido para imports antigos."""

import sys

import atest.application.stages.photos as _m

sys.modules[__name__] = _m
