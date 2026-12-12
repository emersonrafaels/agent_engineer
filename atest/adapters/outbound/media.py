"""Adaptador `MediaPort` sobre os arquivos dos anexos (fotos reduzidas a JPEG, PDFs, data EXIF)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from imaging import exif_date

from atest.adapters.outbound.attachments import attachment_parts
from atest.domain import Attachment


class FileMedia:
    """Lê os anexos do disco."""

    def parts(self, attachment: Attachment, max_side: int) -> list:
        return attachment_parts(attachment, max_side)

    def taken_at(self, path: Path) -> datetime | None:
        return exif_date(path)
