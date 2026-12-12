"""Atalho: o módulo mudou para `atest.adapters.inbound.http.app` (arquitetura hexagonal). Mantido para imports antigos."""

import sys

import atest.adapters.inbound.http.app as _m

sys.modules[__name__] = _m
