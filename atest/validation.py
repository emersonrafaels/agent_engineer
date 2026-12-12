"""Atalho: o módulo mudou para `atest.application.validation` (arquitetura hexagonal). Mantido para imports antigos."""

import sys

import atest.application.validation as _m

sys.modules[__name__] = _m
