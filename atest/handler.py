"""Atalho: o módulo mudou para `atest.adapters.inbound.lambda_handler` (arquitetura hexagonal). Mantido para imports antigos."""

import sys

import atest.adapters.inbound.lambda_handler as _m

sys.modules[__name__] = _m
