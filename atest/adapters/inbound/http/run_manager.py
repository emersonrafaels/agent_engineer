"""Execuções disparadas pelo painel (uma thread por execução, com parada e retomada)."""

from __future__ import annotations

import json
import logging
import threading
from datetime import date, datetime

import llm_gateway as providers
from fastapi import HTTPException

from atest.adapters.inbound.http.schemas import (
    Run,
    RunRequest,
    TicketState,
    provider_choices,
)
from atest.adapters.outbound.config_loader import missing_keys
from atest.adapters.outbound.sqlite_store import (
    Database,
)
from atest.application.backtest import (
    BacktestOptions,
)
from atest.application.batch import BatchRunner, new_run_id
from atest.application.evaluation import GroundTruthEvaluator
from atest.application.settings import BatchMode, Mode, Settings
from atest.application.validation import DatasetCatalog
from atest.bootstrap import ComponentFactory
from atest.domain import (
    Assessment,
    Stage,
)
from atest.domain.formatting import error_message

log = logging.getLogger("atest.api")


class RunManager:
    """Dispara execuções em segundo plano e guarda o progresso em memória (com fallback para o banco)."""

    def __init__(self, cfg_base: Settings, database: Database):
        self.cfg_base = cfg_base
        self.database = database
        self.runs: dict[str, Run] = {}
        self.stops: dict[str, threading.Event] = {}
        self.lock = threading.Lock()
        # Execuções que estavam rodando quando o servidor parou: ficam interrompidas, prontas para retomar.
        if database is not None:
            database.interrupt_orphan_runs()

    def resolve_ids(self, request: RunRequest) -> list[str]:
        """Chamados da execução: os escolhidos na tela ou uma amostra reprodutível de um conjunto."""
        if request.tickets:
            return request.tickets
        catalog = DatasetCatalog(self.cfg_base)
        ids = catalog.sample(catalog.ids(request.dataset or "all"), request.sample)
        if not ids:
            raise HTTPException(422, "Nenhum chamado no conjunto escolhido.")
        return ids

    def run_settings(self, request: RunRequest) -> Settings:
        """Configuração da execução: a base com modo, fase, envio, provedor e modelos escolhidos no painel."""
        base = self.cfg_base
        overrides: dict = {
            "validation.simulated_noise": (
                request.simulated_noise if request.mode == Mode.SIMULATED else 0.0
            ),
            "execution.mode": request.mode,
            "pipeline.phase": request.phase,
            "batch.kind": request.batch_mode,
            "models.main": request.main_model or base.models.main,
            "models.fast": request.fast_model or base.models.fast,
            "llm.refresh_cache": request.refresh,
        }
        if request.provider:
            choice = next(
                (c for c in provider_choices(base) if c.id == request.provider), None
            )
            if choice is None:
                raise HTTPException(
                    422,
                    f"Provedor '{request.provider}' não está em panel.providers (config/settings.toml).",
                )
            overrides["models.main"] = request.main_model or choice.main
            overrides["models.fast"] = request.fast_model or choice.fast

            # tarefas e contingência configuradas para outro provedor não valem quando a pessoa escolhe um provedor
            def same(m: str) -> bool:
                return (
                    providers.split_model(m, base.llm.default_provider)[0] == choice.id
                )

            overrides["models.tasks"] = {
                k: m for k, m in base.models.tasks.items() if same(m)
            }
            overrides["models.fallback"] = {
                k: m for k, m in base.models.fallback.items() if same(m)
            }
        cfg = base.with_overrides(**overrides)
        if cfg.execution.mode == Mode.API and (missing := missing_keys(cfg)):
            raise HTTPException(
                400,
                f"Modo API sem credencial para: {', '.join(missing)}. Preencha config/.secrets.toml ou as variáveis de ambiente.",
            )
        return cfg

    def start(self, request: RunRequest) -> Run:
        """Valida o pedido, cria a execução e roda em uma thread; devolve o estado inicial."""
        ids = self.resolve_ids(request)
        cfg = self.run_settings(request)
        batch_mode = request.batch_mode if request.mode == Mode.API else BatchMode.SYNC
        ex = Run(
            id=new_run_id(),
            created_at=datetime.now(),
            mode=request.mode,
            batch_mode=batch_mode,
            phase=request.phase,
            models={"main": cfg.models.main, "fast": cfg.models.fast},
            tickets={c: TicketState(ticket_id=c, opened_at=self._opening(c)) for c in sorted(ids)},
            label=request.label,
            signature=cfg.signature(),
            simulated_noise=cfg.validation.simulated_noise,
            backtest=request.backtest,
        )
        # o pedido fica gravado com a execução: a retomada usa a mesma configuração (modo, provedor, modelos…)
        req = request.model_copy(update={"tickets": sorted(ids)}).model_dump(mode="json")
        self._launch(ex, cfg, ids, {"request": req})
        return ex

    def _launch(self, ex: Run, cfg: Settings, ids: list[str], options: dict, resume: bool = False) -> None:
        with self.lock:
            self.runs[ex.id] = ex
            self.stops[ex.id] = threading.Event()
        threading.Thread(target=self._run, args=(ex, cfg, ids, options, resume), daemon=True).start()

    def stop(self, ex_id: str) -> Run:
        """Pede a parada: os chamados em andamento terminam e ficam gravados; os demais ficam para a retomada."""
        with self.lock:
            ex, ev = self.runs.get(ex_id), self.stops.get(ex_id)
            if ex is None or ev is None or ex.status != "running":
                raise HTTPException(409, "Esta execução não está rodando.")
            ev.set()
            ex.stopping = True
        return self.get(ex_id, light=True)

    def resume(self, ex_id: str, force: bool = False) -> Run:
        """Retoma uma execução interrompida do checkpoint: roda só os chamados sem parecer (e os que deram erro).

        Args:
            ex_id: id da execução.
            force: retoma mesmo que a configuração (régua, prompts, modelos) tenha mudado desde o início.
        """
        with self.lock:
            if (ex := self.runs.get(ex_id)) and ex.status == "running":
                raise HTTPException(409, "Esta execução já está rodando.")
        row = self.database.run(ex_id)
        if row is None:
            raise HTTPException(404, "execução não encontrada")
        if row["status"] == "completed":
            raise HTTPException(409, "Esta execução já terminou: não há o que retomar.")
        options = row.get("options") or {}
        request = self._request_of(row)
        cfg = self.run_settings(request)
        if not force and row.get("signature") and cfg.signature() != row["signature"]:
            raise HTTPException(
                409,
                "A configuração mudou desde o início da execução (régua, prompts ou modelos): os chamados que faltam "
                "seriam analisados com outra configuração. Confirme para retomar assim mesmo.",
            )
        ids = list(row["tickets"] or [])
        prior = self.get(ex_id, light=True)
        tickets = {t: prior.tickets.get(t) or TicketState(ticket_id=t, opened_at=self._opening(t)) for t in sorted(ids)}
        for st in tickets.values():  # erros de antes rodam de novo
            if st.status != "done":
                st.status, st.error, st.stage, st.completed_stages = "queue", None, None, []
        ex = prior.model_copy(update={"status": "running", "completed_at": None, "stopping": False, "tickets": tickets})
        self._launch(ex, cfg, ids, {**options, "request": request.model_dump(mode="json")}, resume=True)
        return ex

    @staticmethod
    def _request_of(row: dict) -> RunRequest:
        """Pedido original da execução (gravado nas opções); execuções antigas são reconstruídas pelas colunas."""
        options = row.get("options") or {}
        if options.get("request"):
            return RunRequest.model_validate(options["request"])
        models = row.get("models") or {}
        return RunRequest(
            tickets=list(row["tickets"] or []), label=row.get("label") or "", mode=row["mode"], phase=row["phase"],
            batch_mode=row["batch_mode"], main_model=models.get("main"), fast_model=models.get("fast"),
            backtest=options.get("backtest"),
        )

    def _opening(self, tid: str) -> date | None:
        """Data de abertura lida direto do ticket.json (sem listar anexos: lotes grandes)."""
        try:
            raw = json.loads((self.cfg_base.tickets_dir / tid / "ticket.json").read_text(encoding="utf-8"))
            return date.fromisoformat(raw["dates"]["opening"])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _run(self, ex: Run, cfg: Settings, ids: list[str], options: dict, resume: bool = False) -> None:
        def on_progress(tid: str, stage: Stage) -> None:
            with self.lock:
                st = ex.tickets[tid]
                if st.stage and st.stage not in st.completed_stages:
                    st.completed_stages.append(st.stage)
                st.status, st.stage = "running", stage

        def on_complete(
            tid: str, assessment: Assessment | None, error: str | None
        ) -> None:
            with self.lock:
                st = ex.tickets[tid]
                if assessment:
                    st.status, st.assessment, st.stage = "done", assessment, Stage.DONE
                    st.recommendation, st.score = (
                        assessment.recommendation.value,
                        assessment.score,
                    )
                    st.comparison = GroundTruthEvaluator(cfg.ground_truth_dir).compare(
                        assessment
                    )
                else:
                    st.status, st.error = "error", error

        bt = ex.backtest
        try:
            # backtest: o que a comparação com outros chamados enxerga (base e situação na data) e a ordem
            scope = bt.scope(ids) if bt else None
            res = BatchRunner(
                cfg, ComponentFactory(cfg).orchestrator(scope=scope), self.database
            ).run(
                ids,
                run_id=ex.id,
                on_progress=on_progress,
                on_complete=on_complete,
                label=ex.label,
                chronological=bool(bt and bt.chronological),
                same_day_parallel=bt.same_day_parallel if bt else True,
                options={**options, **({"backtest": bt.model_dump(mode="json")} if bt else {})},
                resume=resume,
                stop=self.stops.get(ex.id),
            )
            with self.lock:
                if res.interrupted:
                    ex.status = "interrupted"
                    for tid in res.pending:  # não começaram: pendentes, não erro
                        st = ex.tickets[tid]
                        st.status, st.stage = "queue", None
                ex.evaluation = res.evaluation
                ex.has_validation = res.validation is not None
                ex.input_tokens, ex.output_tokens = res.tokens
                ex.cost_usd = res.cost_usd
                ex.cost_brl = round(res.cost_usd * cfg.costs.usd_brl_rate, 4)
                ex.api_batches = res.api_batches
                ex.output_folder = BatchRunner._relative(res.output_folder)  # pasta fora do projeto: caminho completo
        except Exception as e:
            log.exception("execução %s falhou", ex.id)
            with self.lock:
                # a execução fica interrompida no banco (checkpoint): os pendentes rodam ao retomar
                ex.status = "interrupted"
                for st in ex.tickets.values():
                    if st.status == "running":
                        st.status, st.error = "error", error_message(e)
        finally:
            with self.lock:
                if ex.status == "running":
                    ex.status = "completed"
                ex.completed_at, ex.stopping = datetime.now(), False
                self.stops.pop(ex.id, None)

    def get(self, ex_id: str, light: bool = False) -> Run:
        """Estado da execução: da memória (em andamento) ou do banco (execuções anteriores)."""
        with self.lock:
            if ex_id in self.runs:
                ex = self.runs[ex_id]
                if light:  # progresso sem os pareceres completos (lotes grandes)
                    return ex.model_copy(
                        update={
                            "tickets": {
                                k: v.model_copy(update={"assessment": None})
                                for k, v in ex.tickets.items()
                            }
                        }
                    )
                return ex.model_copy(deep=True)
        return self._from_db(ex_id, light)

    def _from_db(self, ex_id: str, light: bool = False) -> Run:
        row = self.database.run(ex_id)
        if row is None:
            raise HTTPException(404, "execução não encontrada")
        states = {}
        for p in self.database.run_assessments(ex_id):
            states[p.ticket_id] = TicketState(
                ticket_id=p.ticket_id,
                opened_at=self._opening(p.ticket_id),
                status="done",
                stage=Stage.DONE,
                assessment=None if light else p,
                recommendation=p.recommendation.value,
                score=p.score,
                comparison=GroundTruthEvaluator(self.cfg_base.ground_truth_dir).compare(
                    p
                ),
            )
        for tid, error in (row["errors"] or {}).items():
            if tid not in states:
                states[tid] = TicketState(
                    ticket_id=tid, opened_at=self._opening(tid), status="error", error=error
                )
        for tid in row["tickets"] or []:  # ainda sem parecer (execução interrompida ou em andamento): pendentes
            if tid not in states:
                states[tid] = TicketState(ticket_id=tid, opened_at=self._opening(tid))
        backtest = (row.get("options") or {}).get("backtest")
        return Run(
            id=ex_id,
            created_at=row["created_at"],
            completed_at=row["completed_at"],
            status=row["status"] if row["status"] in ("completed", "interrupted") else "running",
            mode=row["mode"],
            batch_mode=row["batch_mode"],
            phase=row["phase"],
            models=row["models"],
            tickets=states,
            evaluation=row["evaluation"],
            input_tokens=row["input_tokens"],
            output_tokens=row["output_tokens"],
            cost_usd=row["cost_usd"],
            cost_brl=row["cost_brl"],
            api_batches=row["batches"] or [],
            output_folder=row["output_folder"],
            label=row.get("label") or "",
            signature=row.get("signature") or "",
            has_validation=row.get("validation") is not None,
            backtest=BacktestOptions.model_validate(backtest) if backtest else None,
        )


# ============================================================================ app
