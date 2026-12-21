"""Versão de leitura: baixa o HTML (ou ASPX, para o SharePoint) com o histórico de pareceres, ou só os dados em JSON."""

from __future__ import annotations

from typing import Literal

from fastapi import FastAPI
from fastapi.responses import Response

from atest.adapters.inbound.http.deps import ApiDeps
from atest.adapters.inbound.viewer_export import build_bundle, file_name, render, summary_of
from atest.application.telemetry import event

MEDIA = {"html": "text/html; charset=utf-8", "aspx": "text/html; charset=utf-8", "json": "application/json; charset=utf-8"}


def register(app: FastAPI, d: ApiDeps) -> None:
    """Registra as rotas do grupo em `app`."""

    @app.get("/api/viewer/export")
    def viewer_export(
        format: Literal["html", "aspx", "json"] = "aspx",
        runs: str = "",
        all_versions: bool = False,
        photos: bool = True,
    ) -> Response:
        """Página de leitura com os pareceres embutidos: o último de cada chamado (ou todos, ou só os das execuções)."""
        wanted = [r.strip() for r in runs.split(",") if r.strip()] or None
        bundle = build_bundle(d, runs=wanted, all_versions=all_versions, photos=photos)
        content = render(bundle, format)
        event("viewer_export", format=format, **summary_of(bundle, content))
        name = file_name(format)
        return Response(content, media_type=MEDIA[format], headers={"Content-Disposition": f'attachment; filename="{name}"'})
