"""Atalho: o módulo mudou para `atest.adapters.outbound.sqlite_store` (arquitetura hexagonal). Mantido para imports antigos."""

import sys

import atest.adapters.outbound.sqlite_store as _m

sys.modules[__name__] = _m
