"""Anexos do chamado → blocos de conteúdo neutros (texto, imagem, PDF) para o modelo.

A parte genérica (hashes perceptuais, EXIF, JPEG reduzido, cache de hashes) é da lib reutilizável `imaging`; aqui fica
o que é do Atest.AI: o rótulo "Anexo N" com data, página e texto do PDF, e a divisão em lotes.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import TypeVar

from imaging import HashCache, Hashes, compute_hashes, detail_level, distance, exif_date, hashes_with_crops, jpeg_bytes

from .domain import Attachment
from .providers import DocumentPart, ImagePart, Part, TextPart

__all__ = [
    "HashCache",
    "Hashes",
    "attachment_parts",
    "chunked",
    "compute_hashes",
    "detail_level",
    "distance",
    "exif_date",
    "hashes_with_crops",
    "image",
]

T = TypeVar("T")


def chunked(seq: Sequence[T], size: int) -> list[list[T]]:
    """Divide `seq` em lotes de até `size` itens, na ordem (o último pode ser menor)."""
    size = max(1, size)
    return [list(seq[i : i + size]) for i in range(0, len(seq), size)]


def image(path: Path, max_side: int = 1568) -> ImagePart:
    """JPEG reduzido ao lado máximo aceito pelos modelos (menos tokens, mesmo conteúdo)."""
    return ImagePart(data=jpeg_bytes(path, max_side), mime="image/jpeg")


def attachment_parts(attachment: Attachment, max_side: int = 1568) -> list[Part]:
    """Rótulo de texto + conteúdo, em formato neutro de provedor. O rótulo permite ao modelo citar 'Anexo N'."""
    label = TextPart(
        f"--- Anexo {attachment.index}: {attachment.name} ({attachment.content_type}) ---"
    )
    if attachment.is_image:
        info = [attachment.content_type]
        taken = exif_date(
            attachment.path
        )  # ajuda o modelo a separar antes e depois (a abertura vai no resumo do chamado)
        if taken:
            info.append(f"tirada em {taken:%d/%m/%Y %H:%M}")
        if attachment.source:
            # foto de dentro de um PDF: a pergunta e a resposta ao lado dizem o que ela deveria demonstrar
            info.append(f"foto da página {attachment.page} do PDF {attachment.source}")
            if attachment.context:
                info.append(f'texto ao lado da foto no PDF: "{attachment.context}"')
        label = TextPart(
            f"--- Anexo {attachment.index}: {attachment.name} ({'; '.join(info)}) ---"
        )
        return [label, image(attachment.path, max_side)]
    if attachment.content_type == "application/pdf":
        return [
            label,
            DocumentPart(
                data=attachment.path.read_bytes(),
                mime="application/pdf",
                title=attachment.name,
            ),
        ]
    return [
        TextPart(
            f"--- Anexo {attachment.index}: {attachment.name} ({attachment.content_type}) — formato não enviado ao modelo ---"
        )
    ]
