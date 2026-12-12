"""Execuções (lote, validação, backtest): disparo, parada, retomada, relatórios e exportação."""

from __future__ import annotations

import logging
import re
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import Response

from atest.adapters.inbound.http.deps import ApiDeps
from atest.adapters.inbound.http.run_manager import RunManager  # noqa: F401
from atest.adapters.inbound.http.schemas import (
    Run,
    RunRequest,
)
from atest.adapters.outbound.backtest_export import to_json, to_xlsx
from atest.application.backtest import (
    BacktestComparison,
    BacktestReport,
    BacktestReporter,
    RunMeta,
)
from atest.application.backtest import compare as compare_backtests
from atest.domain import (
    Assessment,
)

log = logging.getLogger("atest.api")


def register(app: FastAPI, d: ApiDeps) -> None:
    """Registra as rotas do grupo em `app`."""
    cfg, database, manager = (
        d.cfg,
        d.database,
        d.manager,
    )

    # ------------------------------------------------------------------ execuções
    @app.post("/api/runs")
    def start(request: RunRequest) -> Run:
        """Valida o pedido, cria a execução e roda em uma thread; devolve o estado inicial."""
        return manager.start(request)

    @app.post("/api/runs/{ex_id}/stop")
    def stop_run(ex_id: str) -> Run:
        """Para a execução no próximo checkpoint: os chamados em andamento terminam e ficam gravados."""
        return manager.stop(ex_id)

    @app.post("/api/runs/{ex_id}/resume")
    def resume_run(ex_id: str, force: bool = False) -> Run:
        """Retoma a execução interrompida de onde parou (só os chamados sem parecer e os que deram erro)."""
        return manager.resume(ex_id, force)

    @app.get("/api/runs")
    def list_runs() -> list[dict]:
        return database.list_runs(30)

    @app.get("/api/runs/{ex_id}")
    def execution(ex_id: str, light: bool = False) -> Run:
        return manager.get(ex_id, light)

    @app.get("/api/runs/{ex_id}/validation")
    def validation_report(ex_id: str) -> dict:
        rel = database.validation(ex_id)
        if rel is None:
            raise HTTPException(
                404,
                "execução sem relatório de validação (ainda rodando ou sem gabarito)",
            )
        return rel

    @app.get("/api/validations")
    def validations() -> list[dict]:
        return [e for e in database.list_runs(100) if e["validation"]]

    @app.get("/api/backtests")
    def backtests() -> list[dict]:
        return [e for e in database.list_runs(200) if (e.get("options") or {}).get("backtest")]

    def build_backtest(ex_id: str) -> tuple[BacktestReport, list[Assessment]]:
        """Relatório completo do backtest e os pareceres da rodada."""
        ex = manager.get(ex_id, light=True)
        row = database.run(ex_id)
        ids = (row["tickets"] if row and row["tickets"] else None) or list(ex.tickets)
        errors = {k: v.error or "" for k, v in ex.tickets.items() if v.status == "error"}
        assessments = database.run_assessments(ex_id)
        labels = {k: t.description for k, t in manager.cfg_base.rubric.finding_types.items()}
        meta = RunMeta(
            label=ex.label, mode=ex.mode.value, batch_mode=ex.batch_mode.value, models=ex.models, signature=ex.signature,
            phase=ex.phase, created_at=ex.created_at, completed_at=ex.completed_at, status=ex.status,
        )  # fmt: skip
        report = BacktestReporter(cfg.tickets_dir, cfg.ground_truth_dir, labels).build(
            ex_id, ids, assessments, errors, ex.backtest, meta
        )
        return report, assessments

    @app.get("/api/runs/{ex_id}/backtest")
    def backtest_report(ex_id: str) -> BacktestReport:
        """Relatório do backtest: por chamado (score, notas, apontamentos com os textos, itens do orçamento) e agregados
        (score, tipos de apontamento, recortes, orçamento, matrizes, operação e concordância)."""
        return build_backtest(ex_id)[0]

    @app.get("/api/runs/{ex_id}/backtest/compare/{other_id}")
    def backtest_compare(ex_id: str, other_id: str) -> BacktestComparison:
        """Compara esta rodada (B) com outra (A) nos chamados em comum."""
        return compare_backtests(build_backtest(other_id)[0], build_backtest(ex_id)[0])

    @app.get("/api/runs/{ex_id}/backtest/export")
    def backtest_export(ex_id: str, format: Literal["xlsx", "json"] = "xlsx", compare: str | None = None) -> Response:
        """Baixa o backtest em Excel (uma aba por recorte) ou JSON (relatório + pareceres completos).

        Args:
            compare: id de outra rodada: acrescenta a comparação (aba Comparação no Excel).
        """
        report, assessments = build_backtest(ex_id)
        comparison = compare_backtests(build_backtest(compare)[0], report) if compare else None
        slug = re.sub(r"[^A-Za-z0-9_-]+", "_", report.meta.label or "backtest").strip("_")[:50] or "backtest"
        name = f"backtest_{slug}_{ex_id}.{format}"
        if format == "json":
            content, media = to_json(report, assessments, comparison), "application/json"
        else:
            labels = {k: t.description for k, t in manager.cfg_base.rubric.finding_types.items()}
            content = to_xlsx(report, assessments, labels, comparison)
            media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return Response(content, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})
