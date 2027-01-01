"""Dependências compartilhadas pelas rotas da API do painel."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from atest.adapters.inbound.http.run_manager import RunManager  # noqa: F401
from atest.adapters.inbound.http.schemas import (
    AttachmentInfo,
    Expected,
    LastAssessment,
    ModelOption,
    TicketDetail,
    TicketSummary,
    flagged_related,
    provider_choices,
)
from atest.adapters.outbound import portal_settings
from atest.adapters.outbound.admin_store import SECTIONS, AdminError, AdminStore, catalog_usage
from atest.adapters.outbound.config_loader import KEY_ENV_VAR, has_credentials
from atest.adapters.outbound.repository import (
    QuoteError,
    References,
    list_tickets,
    load_ground_truth,
    load_ticket,
    read_ticket_quote,
)
from atest.adapters.outbound.sqlite_store import (
    Database,
)
from atest.adapters.outbound.ticket_import import (
    ImportStaging,
    TicketWriter,
)
from atest.application.scenarios import tags_for
from atest.application.settings import Settings
from atest.application.stages.related import status_label
from atest.domain import (
    Attachment,
)

log = logging.getLogger("atest.api")


@dataclass
class ApiDeps:
    """O que as rotas compartilham: configuração, banco, portal, execuções, área de importação e as funções que
    montam as respostas. Montado uma vez por aplicação, em `build_deps`."""

    cfg: Any
    database: Any
    admin: Any
    base_cfg: Any
    manager: Any
    staging: Any
    writer: Any
    summary: Any
    attachment_info: Any
    folder_of: Any
    ticket_detail: Any
    model_options: Any
    portal_open: Any
    ui_allows: Any
    admin_user: Any
    overview: Any


def build_deps(cfg: Settings) -> ApiDeps:
    """Monta as dependências das rotas a partir da configuração pura dos TOML (sem `apply_saved_config`).

    Variáveis principais:
        database: banco do painel (execuções, pareceres, feedbacks, versões do portal).
        admin: portal de administração (usuários, sessões e versões salvas da configuração).
        base_cfg: configuração pura dos TOML, base para "Restaurar padrão".
        manager: execuções disparadas pelo painel, com a configuração efetiva (TOML + versões do portal).
    """
    database = Database(cfg.database_file)
    admin = AdminStore(database, cfg.admin)
    base_cfg = (
        cfg  # o que está nos TOML; a configuração efetiva fica em manager.cfg_base
    )
    manager = RunManager(admin.apply(base_cfg), database)
    staging = ImportStaging(cfg.cache_dir / "imports")

    def writer() -> TicketWriter:
        """Cadastro de chamados com o cadastro efetivo (TOML + portal)."""
        return TicketWriter(manager.cfg_base, manager.cfg_base.catalog)

    def summary(folder: Path) -> TicketSummary:
        ch = load_ticket(folder)
        d = ch.data
        g = load_ground_truth(cfg.ground_truth_dir, ch.id)
        hist = database.ticket_history(ch.id)
        last = (
            LastAssessment(
                assessment_id=hist[0]["id"],
                run_id=hist[0]["run_id"],
                generated_at=hist[0]["generated_at"],
                recommendation=hist[0]["recommendation"],
                score=hist[0]["score"],
                mode=hist[0]["mode"],
                feedback=hist[0]["feedback"],
                duplicate_of=flagged_related(hist[0].get("related_tickets")),
            )
            if hist
            else None
        )
        return TicketSummary(
            ticket_id=ch.id,
            origin=d.origin,
            dataset=d.dataset,
            workstream=d.workstream.value,
            category=d.category.value,
            category_label=d.category.label,
            symptom=d.symptom.value,
            symptom_label=d.symptom.label,
            scope=d.requested_scope,
            branch=d.branch.label,
            branch_code=d.branch.code,
            branch_name=d.branch.name,
            environment=d.branch.environment,
            supplier=d.supplier.name,
            blocks_opening=d.blocks_opening,
            solution_description=d.solution_description,
            quoted_value=d.quoted_value,
            moment=d.moment.value,
            maintenance_type=d.maintenance_type.value,
            n_photos=sum(a.is_image for a in ch.attachments),
            opened_at=d.dates.opening,
            status=status_label(d.status),
            is_open=manager.cfg_base.rubric.related_tickets.is_open(d.status),
            closed_at=d.dates.closing,
            import_batch=d.import_batch,
            external_ref=d.external_ref,
            actual_decision=d.actual_decision.value if d.actual_decision else None,
            last=last,
            expected=(
                Expected(
                    recommendation=g.recommendation.value,
                    score=g.score,
                    findings=g.findings,
                    optional=g.optional,
                    missing=g.missing,
                )
                if g
                else None
            ),
            tags=tags_for(g, manager.cfg_base.rubric),
            scenario=g.scenario if g else None,
        )

    def attachment_info(tid: str, a: Attachment) -> AttachmentInfo:
        return AttachmentInfo(
            index=a.index,
            name=a.name,
            content_type=a.content_type,
            is_image=a.is_image,
            url=f"/api/tickets/{tid}/attachments/{a.name}",
        )

    def folder_of(tid: str) -> Path:
        folder = (cfg.tickets_dir / tid).resolve()
        if (
            not folder.is_relative_to(cfg.tickets_dir.resolve())
            or not (folder / "ticket.json").exists()
        ):
            raise HTTPException(404, "chamado não encontrado")
        return folder

    def ticket_detail(tid: str) -> TicketDetail:
        """Chamado completo (aba Entrada): dados, datas, orçamento lido da planilha e anexos."""
        folder = folder_of(tid)
        ch = load_ticket(folder)
        quote, error = None, None
        if ch.spreadsheets:
            try:
                quote = read_ticket_quote(ch)
            except QuoteError as e:
                error = str(e)
        else:
            error = "sem planilha de orçamento"
        dates = {
            k: (v.isoformat() if v else None)
            for k, v in ch.data.dates.model_dump().items()
        }
        return TicketDetail(
            **summary(folder).model_dump(),
            dates=dates,
            quote=quote,
            quote_error=error,
            attachments=[attachment_info(tid, a) for a in ch.attachments],
        )

    def model_options() -> list[ModelOption]:
        """Modelos da tabela de preços + os já configurados, sem repetir, com o provedor explícito."""
        eff = manager.cfg_base
        default = eff.llm.default_provider

        def full(m: str) -> str:
            return m if ":" in m else f"{default}:{m}"

        ids = [full(m) for m in eff.costs.prices]
        ids += [
            full(m)
            for m in [
                eff.models.main,
                eff.models.fast,
                *eff.models.tasks.values(),
                *eff.models.fallback.values(),
            ]
            if m
        ]
        ids += [m for c in provider_choices(eff) for m in (c.main, c.fast)]
        # catálogo de um provedor ([llm.provider_options.<p>.models] = {grupo: [modelos]}, ex.: backends da IARA)
        detail: dict[str, str] = {}
        text_only: set[str] = set()
        for prov, opts in eff.llm.provider_options.items():
            for group, names in (opts.get("models") or {}).items():
                for name in names:
                    ids.append(f"{prov}:{name}")
                    detail.setdefault(f"{prov}:{name}", group)
            text_only |= {f"{prov}:{name}" for name in opts.get("text_only") or ()}
        out = []
        for mid in dict.fromkeys(ids):
            provider, name = mid.split(":", 1)
            price = eff.costs.prices.get(name) or eff.costs.prices.get(mid)
            out.append(
                ModelOption(
                    id=mid,
                    provider=provider,
                    name=name,
                    input_price=price.input if price else None,
                    output_price=price.output if price else None,
                    detail=detail.get(mid, ""),
                    text_only=mid in text_only,
                )
            )
        return out

    def portal_open() -> None:
        """[ui.sections] admin = false (só pelo arquivo): o portal some do painel e a API dele também fecha."""
        if not base_cfg.ui.sections.admin:
            raise HTTPException(404, "O portal de configuração está desligado neste ambiente ([ui.sections] admin).")

    def ui_allows(flag: bool, what: str) -> None:
        """Ação desligada em [ui] (arquivo ou portal): a API recusa também, não só esconde o botão."""
        if not flag:
            raise HTTPException(403, f"{what} está desligado neste painel (Configuração › Painel ou [ui] em config/settings.toml).")

    def admin_user(authorization: str | None) -> str:
        portal_open()
        token = authorization.removeprefix("Bearer ").strip() if authorization else None
        user = admin.user_for(token)
        if not user:
            raise HTTPException(401, "Sessão expirada ou inválida. Entre de novo.")
        return user

    def overview() -> dict:
        eff = manager.cfg_base
        pairs: dict[str, set[str]] = {}
        total = 0
        for folder in list_tickets(cfg.tickets_dir):
            d = load_ticket(folder).data
            total += 1
            pairs.setdefault(d.category.value, set()).add(d.symptom.value)
        usage = catalog_usage(base_cfg, eff.checklists.model_dump(mode="json"))

        def used(kind: str, code: str) -> dict[str, int]:
            return usage[kind].get(code, {"tickets": 0, "ground_truth": 0, "rules": 0})

        sections = {}
        errors = {}
        for sec in SECTIONS:
            latest = admin.latest(sec)
            try:
                data, base = admin.section_data(sec, base_cfg), admin.base_data(sec, base_cfg)
            except AdminError as e:  # planilha de BDI fora do formato: a página mostra o erro, o resto do portal abre
                data, base, errors[sec] = {}, {}, str(e)
            sections[sec] = {
                "data": data,
                "base": base,
                "overridden": bool(latest and latest["data"] is not None),
                "version_id": latest["id"] if latest else None,
            }
        lpu = References(base_cfg).lpu
        return {
            "sections": sections,
            "catalog": {  # cadastro em uso, com onde cada código aparece (o editável fica em sections.catalog)
                "categories": [
                    {
                        **e.model_dump(mode="json"),
                        "tickets": used("categories", e.value)["tickets"],
                        "usage": used("categories", e.value),
                        "symptoms_seen": sorted(pairs.get(e.value, set())),
                    }
                    for e in eff.catalog.categories
                ],
                "symptoms": [
                    {
                        **e.model_dump(mode="json"),
                        "tickets": used("symptoms", e.value)["tickets"],
                        "usage": used("symptoms", e.value),
                    }
                    for e in eff.catalog.symptoms
                ],
                "locations": [
                    {
                        **e.model_dump(mode="json"),
                        "tickets": used("locations", e.value)["tickets"],
                        "usage": used("locations", e.value),
                    }
                    for e in eff.catalog.locations
                ],
                "usage": usage,
                "tickets": total,
            },
            "lpu": {
                ws: [i.model_dump() for i in items.values()]
                for ws, items in lpu.items()
            },
            "errors": errors,
            "bdi_agencies": {} if "bdi" in errors else portal_settings.bdi_agencies(base_cfg),
            "models": {  # o que a página de modelos e a de custos precisam para montar as escolhas
                "options": [o.model_dump() for o in model_options()],
                "keyed_providers": sorted(p for p in KEY_ENV_VAR if has_credentials(p)),
                "credentials": {p: list(v) for p, v in KEY_ENV_VAR.items()},
                "tasks": list(portal_settings.TASKS),
                "image_tasks": list(portal_settings.IMAGE_TASKS),
            },
            "prompts": eff.prompts.model_dump(),  # só leitura: muda em config/prompts.toml
            "system": {
                "rubric_version": eff.rubric.version,
                "prompts_version": cfg.prompts.version,
                "signature": eff.signature(),
                "base_signature": base_cfg.signature(),
                "main_model": eff.models.main,
                "fast_model": eff.models.fast,
                "phase": eff.pipeline.phase,
                "validation": eff.validation.model_dump(),
                "environment": cfg.environment,
                "version": cfg.version,
            },
        }

    return ApiDeps(
        cfg=cfg,
        database=database,
        admin=admin,
        base_cfg=base_cfg,
        manager=manager,
        staging=staging,
        writer=writer,
        summary=summary,
        attachment_info=attachment_info,
        folder_of=folder_of,
        ticket_detail=ticket_detail,
        model_options=model_options,
        portal_open=portal_open,
        ui_allows=ui_allows,
        admin_user=admin_user,
        overview=overview,
    )
