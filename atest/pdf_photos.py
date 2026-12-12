"""Atalho: o módulo mudou para `imaging.pdf_photos` (lib reutilizável em libs/imaging)."""

import sys

import imaging.pdf_photos as _m

sys.modules[__name__] = _m
