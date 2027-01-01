"""Configuração do painel, conjuntos de dados, cenários, roteiro da demonstração e métricas."""

from __future__ import annotations

import logging

from fastapi import FastAPI

from atest.adapters.inbound.http.deps import ApiDeps
from atest.adapters.inbound.http.run_manager import RunManager  # noqa: F401
from atest.adapters.inbound.http.schemas import (
    AppSettings,
    Dataset,
    catalog_options,
    provider_choices,
)
from atest.adapters.outbound.config_loader import KEY_ENV_VAR, has_credentials, missing_keys, used_providers
from atest.adapters.outbound.demo_guide import DemoGuide, load_demo_guide
from atest.adapters.outbound.repository import (
    References,
)
from atest.application.scenarios import catalog as scenario_catalog
from atest.application.validation import DatasetCatalog

log = logging.getLogger("atest.api")


def register(app: FastAPI, d: ApiDeps) -> None:
    """Registra as rotas do grupo em `app`."""
    cfg, database, manager, model_options = (
        d.cfg,
        d.database,
        d.manager,
        d.model_options,
    )

    # ------------------------------------------------------------------ configuração e métricas
    @app.get("/api/config")
    def config() -> AppSettings:
        return AppSettings(
            environment=cfg.environment,
            version=cfg.version,
            import_local_paths=cfg.panel.import_local_paths,
            api_available=any(c.available for c in provider_choices(cfg)),
            main_model=cfg.models.main,
            fast_model=cfg.models.fast,
            phase=cfg.pipeline.phase,
            batch_mode=cfg.batch.kind.value,
            rubric_version=manager.cfg_base.rubric.version,
            prompts_version=cfg.prompts.version,
            usd_brl_rate=cfg.costs.usd_brl_rate,
            categories=catalog_options(manager.cfg_base.catalog, "categories"),
            symptoms=catalog_options(manager.cfg_base.catalog, "symptoms"),
            locations=catalog_options(manager.cfg_base.catalog, "locations"),
            lpu={
                ws: list(items.values())
                for ws, items in References(manager.cfg_base).lpu.items()
            },
            providers=sorted(used_providers(cfg)),
            missing_keys=missing_keys(cfg),
            signature=manager.cfg_base.signature(),
            validation=cfg.validation.model_dump(),
            rubric={
                **manager.cfg_base.rubric.model_dump(
                    mode="json",
                    include={
                        "weights",
                        "discount_by_severity",
                        "bands",
                        "confidence",
                        "proportional_floor",
                        "relevant_amount_at_issue_pct",
                        "max_amount_at_issue_for_approve_pct",
                        "max_amount_at_issue_for_caveats_pct",
                    },
                ),
                "absorbs": {
                    k: t.absorbs
                    for k, t in manager.cfg_base.rubric.finding_types.items()
                    if t.absorbs
                },
                # flags atuais de cada tipo: o painel reaplica a régua de hoje a pareceres gravados com régua antiga
                "finding_flags": {
                    k: {
                        "reduces_confidence": t.reduces_confidence,
                        "returns": t.returns,
                        "lock": t.lock,
                        "review": t.review,
                        "caveats": t.caveats,
                    }
                    for k, t in manager.cfg_base.rubric.finding_types.items()
                },
            },
            models=model_options(),
            keyed_providers=sorted(p for p in KEY_ENV_VAR if has_credentials(p)),
            provider_choices=provider_choices(cfg),
            ui=manager.cfg_base.ui,
        )

    @app.get("/api/datasets")
    def datasets() -> list[Dataset]:
        labels = {
            "validation": "Validação (defeitos injetados)",
            "itau": "Itaú",
            "casos": "Casos Itaú - Salesforce",
            "scenarios": "Cenários de teste (casos do deck e um por tipo de problema)",
            "backtest": "Backtest 2026 (3 agências, jan a dez)",
            "uploaded": "Enviados pelo painel",
        }
        counts = DatasetCatalog(cfg).counts()
        found = [
            Dataset(name=k, label=labels.get(k, k), n=v)
            for k, v in sorted(counts.items())
        ]
        return [*found, Dataset(name="all", label="Todos", n=sum(counts.values()))]

    @app.get("/api/scenarios")
    def scenarios() -> list[dict[str, str]]:
        """Tipos de cenário de teste, na ordem de exibição; cada chamado traz os seus em `tags`."""
        return scenario_catalog()

    @app.get("/api/guide")
    def guide() -> DemoGuide:
        """Guia de demonstração (data/demo_guide.toml): o que esperar de cada conjunto e o roteiro dos Casos Salesforce."""
        return load_demo_guide(cfg.data_dir / "demo_guide.toml")

    @app.get("/api/metrics")
    def metrics() -> dict:
        return database.metrics()
