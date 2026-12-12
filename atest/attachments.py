"""Atalho: o módulo mudou para `atest.adapters.outbound.attachments` (arquitetura hexagonal). Mantido para imports antigos."""

import sys

import atest.adapters.outbound.attachments as _m

sys.modules[__name__] = _m
