"""Adaptador `PhotoIndexPort`: hashes perceptuais (lib `imaging`) das fotos de outros chamados, para a etapa de fotos
detectar reaproveitamento."""

from __future__ import annotations

import os
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from imaging import HashCache, Hashes, compute_hashes, detail_level, distance

from atest.adapters.outbound.repository import load_ticket
from atest.domain import Rubric

DEFAULT_CROPS = [0.02, 0.05, 0.1]
HASH_THREADS = min(4, os.cpu_count() or 1)  # abrir e reduzir a foto solta o GIL: threads aceleram o cache vazio


@dataclass(frozen=True)
class IndexedPhoto:
    """Foto já conhecida (histórico ou lote atual), com hashes da foto inteira e de recortes de borda."""

    ticket_id: str
    submission: date
    file: str
    hashes: list[Hashes]
    detail_level: float = 100.0


@dataclass
class PhotoIndex:
    """Hashes das fotos de outros chamados, para detectar reaproveitamento."""

    records: list[IndexedPhoto] = field(default_factory=list)
    crops: list[float] = field(default_factory=lambda: list(DEFAULT_CROPS))
    cache: HashCache = field(default_factory=HashCache)

    @classmethod
    def from_folders(
        cls,
        *folders: Path,
        crops: list[float] | None = None,
        cache: HashCache | None = None,
        only: Callable[[str, Path], bool] | None = None,
    ) -> PhotoIndex:
        """Indexa todas as fotos das pastas de chamados (histórico + chamados atuais).

        Args:
            folders: pastas que contêm uma subpasta por chamado (pastas inexistentes são ignoradas).
            crops: frações de recorte de borda usadas nos hashes; None usa `DEFAULT_CROPS`.
            cache: cache de hashes em disco (salvo no fim); None cria um em memória.
            only: (id do chamado, pasta de origem) → entra no índice? None = todos (o backtest restringe a base).

        Returns:
            O índice com uma entrada por foto.
        """
        index = cls(
            crops=crops if crops is not None else list(DEFAULT_CROPS),
            cache=cache or HashCache(),
        )
        for folder in folders:
            if Path(folder).exists():
                index.add_folder(Path(folder), only)
        index.cache.save()
        return index

    def add_folder(
        self, tickets_folder: Path, only: Callable[[str, Path], bool] | None = None
    ) -> None:
        """Indexa as fotos dos chamados de uma pasta (todos, ou só os que `only` aceitar)."""
        photos = []
        for p in sorted(tickets_folder.iterdir()):
            # Só subpastas que são chamados (têm ticket.json).
            if not (p / "ticket.json").exists():
                continue
            if only is not None and not only(p.name, tickets_folder):
                continue
            ticket = load_ticket(p)
            photos += [(ticket, a) for a in ticket.attachments if a.is_image and a.path.exists()]
        # Hashes da foto inteira e dos recortes + nível de detalhe (do cache, se a foto já foi vista).
        with ThreadPoolExecutor(HASH_THREADS) as pool:
            found = pool.map(lambda x: self.cache.get(x[1].path, self.crops), photos)
            for (ticket, a), (hashes, detail) in zip(photos, found, strict=True):
                self.records.append(
                    IndexedPhoto(ticket.id, ticket.data.dates.supplier_submission, a.name, hashes, detail)
                )

    def search(
        self,
        ticket_id: str,
        submission: date,
        h: Hashes,
        rubric: Rubric,
        photo_detail: float = 100.0,
    ) -> list[tuple[int, IndexedPhoto]]:
        """Fotos de chamados ANTERIORES parecidas, da mais parecida para a menos.

        Se uma das duas fotos tem pouco detalhe (escura, tremida), vale o limite estrito da régua: só cópia
        praticamente idêntica conta.

        Args:
            ticket_id: chamado da foto (fotos do próprio chamado não contam).
            submission: data de envio pelo fornecedor (só chamados enviados até essa data contam).
            h: hashes da foto procurada.
            rubric: régua ([hash_max_distance], [hash_max_distance_low_detail], [hash_min_detail]).
            photo_detail: nível de detalhe da foto procurada.

        Returns:
            Pares (distância de Hamming, foto indexada) dentro do limite, da menor distância para a maior.
        """

        def limit(r: IndexedPhoto) -> int:
            # Foto escura/tremida tem hash parecido com qualquer outra foto escura: exige distância bem menor.
            low = min(photo_detail, r.detail_level) < rubric.hash_min_detail
            return (
                rubric.hash_max_distance_low_detail if low else rubric.hash_max_distance
            )

        # Só fotos de OUTROS chamados enviados até a mesma data (a foto original é a mais antiga).
        candidates = (
            r
            for r in self.records
            if r.ticket_id != ticket_id and r.submission <= submission
        )
        # Distância = a menor entre a foto procurada e a foto inteira ou qualquer recorte da candidata.
        matches = [(min(distance(h, x) for x in r.hashes), r) for r in candidates]
        return sorted([(d, r) for d, r in matches if d <= limit(r)], key=lambda x: x[0])

    def find(
        self, ticket_id: str, submission: date, photo: Path, rubric: Rubric
    ) -> list[tuple[int, IndexedPhoto]]:
        """`search` para a foto no disco: calcula os hashes e o nível de detalhe dela (porta `PhotoIndexPort`)."""
        return self.search(ticket_id, submission, compute_hashes(photo), rubric, detail_level(photo))
