"""API do painel web (FastAPI). Também serve o front-end compilado (panel/dist).

Chamados      GET /api/tickets · GET /api/tickets/{id} · GET /api/tickets/{id}/attachments/{name}
              POST /api/tickets (upload) · DELETE /api/tickets/{id} (só enviados pelo painel)
              Lote: GET /api/imports/template · POST /api/imports · POST /api/imports/{token}/files ·
              PUT /api/imports/{token}/mapping (de-para de colunas) ·
              POST /api/imports/{token}/plan · POST /api/imports/{token}/commit · DELETE /api/imports/{token}
              GET /api/tickets/{id}/history · GET /api/tickets/{id}/reuse · GET /api/spreadsheet-template
Execuções     POST /api/runs · GET /api/runs · GET /api/runs/{id} · POST /api/runs/{id}/stop · POST /api/runs/{id}/resume
Backtest      GET /api/backtests · GET /api/runs/{id}/backtest (POST /api/runs com "backtest")
              GET /api/runs/{id}/backtest/export?format=xlsx|json · GET /api/runs/{id}/backtest/compare/{outra}
Pareceres     GET /api/assessments/{id} · GET|POST /api/assessments/{id}/feedback
              GET /api/assessments/{id}/findings/feedback · POST /api/assessments/{id}/findings/{posição}/feedback
Operação      GET /api/config · GET /api/metrics
Leitura       GET /api/viewer/export?format=html|aspx|json&runs=&all_versions=&photos= (versão de leitura em um HTML)
Portal        POST /api/admin/login · GET /api/admin/overview · PUT /api/admin/config/{seção} · usuários, histórico e limpeza de análises (com token)
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from atest.adapters.inbound.http.deps import ApiDeps, build_deps  # noqa: F401
from atest.adapters.inbound.http.routes import admin, assessments, contracts, imports, runs, settings, tickets, viewer
from atest.adapters.inbound.http.run_manager import RunManager  # noqa: F401
from atest.adapters.inbound.http.schemas import (  # noqa: F401
    PANEL_API,
    AppSettings,
    AttachmentInfo,
    Dataset,
    DeleteAssessmentsInput,
    Expected,
    LastAssessment,
    LoginInput,
    ModelOption,
    NewUserInput,
    Option,
    PasswordInput,
    PhotoFacts,
    ProviderChoice,
    ReuseComparison,
    Run,
    RunRequest,
    SaveSectionInput,
    SectionName,
    TicketDetail,
    TicketFacts,
    TicketState,
    TicketSummary,
    catalog_options,
    flagged_related,
    provider_choices,
)
from atest.adapters.outbound.admin_store import AdminError
from atest.adapters.outbound.telemetry import configure_logging
from atest.application.settings import ROOT, Settings

log = logging.getLogger("atest.api")
DIST = ROOT / "panel" / "dist"


def create_app(cfg: Settings) -> FastAPI:
    """Cria a aplicação FastAPI do painel: API em /api e front-end compilado na raiz.

    As rotas ficam em `routes/` (um módulo por grupo) e compartilham as dependências de `deps.build_deps`.

    Args:
        cfg: configuração pura dos TOML (sem `apply_saved_config`).

    Returns:
        A aplicação pronta para o uvicorn.
    """
    configure_logging(cfg)
    d = build_deps(cfg)
    app = FastAPI(title="Atest.AI", version=cfg.version)

    @app.exception_handler(AdminError)
    def admin_error(_: Request, e: AdminError) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, status_code=e.status)

    admin.register(app, d)
    contracts.register(app, d)
    settings.register(app, d)
    tickets.register(app, d)
    imports.register(app, d)
    runs.register(app, d)
    assessments.register(app, d)
    viewer.register(app, d)

    if DIST.exists():
        app.mount("/", StaticFiles(directory=DIST, html=True), name="panel")
    return app
