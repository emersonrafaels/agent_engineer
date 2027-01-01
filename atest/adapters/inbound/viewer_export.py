"""Versão de leitura do painel: um único HTML (ou ASPX, para o SharePoint) com o histórico de pareceres embutido.

O modelo da página fica em `viewer/atest-viewer.html` (HTML, CSS e JS puros, sem build). Este módulo monta o pacote
de dados no mesmo formato que a API entrega ao painel React (chamado, parecer, decisões da pessoa analista e o rastro
das chamadas ao modelo), reduz as fotos e troca os marcadores do modelo.

Uso:
    python main.py --export-viewer [PASTA] [--runs ID,ID] [--all-versions] [--no-photos]
    GET /api/viewer/export?format=html|aspx|json   (botão "Exportar versão de leitura", em Operação)
"""

from __future__ import annotations

import base64
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import HTTPException
from imaging.photo import jpeg_bytes

from atest.adapters.inbound.http.deps import ApiDeps, build_deps
from atest.application.settings import ROOT, Settings
from atest.application.telemetry import event

log = logging.getLogger("atest.viewer")

FORMAT = "atest-viewer/1"
TEMPLATE = ROOT / "viewer" / "atest-viewer.html"
FONT = ROOT / "panel" / "node_modules" / "@fontsource-variable" / "archivo" / "files" / "archivo-latin-wdth-normal.woff2"
LOGO = ROOT / "panel" / "src" / "assets" / "itau.png"
IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff")

DATA_MARK = "__ATEST_DATA__"
FONT_MARK = "/*__ATEST_FONT__*/"
LOGO_MARK = "__ATEST_LOGO__"

# nomes dos conjuntos de dados, como em routes/settings.py (GET /api/datasets)
DATASET_LABELS = {
    "validation": "Validação (defeitos injetados)",
    "itau": "Itaú",
    "casos": "Casos Itaú - Salesforce",
    "scenarios": "Cenários de teste",
    "backtest": "Backtest 2026 (3 agências, jan a dez)",
    "uploaded": "Enviados pelo painel",
}

ExportFormat = Literal["html", "aspx", "json"]


def build_bundle(
    deps: ApiDeps,
    *,
    runs: list[str] | None = None,
    all_versions: bool = False,
    photos: bool = True,
    photo_side: int = 960,
    photo_quality: int = 65,
) -> dict[str, Any]:
    """Pacote de dados da versão de leitura.

    Args:
        deps: dependências da API do painel (banco, configuração e as funções que montam chamado e resumo).
        runs: só os pareceres destas execuções; None = qualquer execução.
        all_versions: todos os pareceres de cada chamado; False = só o mais recente.
        photos: embutir as fotos (reduzidas) como `data:` URI.
        photo_side: lado máximo das fotos, em pixels.
        photo_quality: qualidade JPEG das fotos (1 a 95).

    Returns:
        Dicionário serializável em JSON com `format`, `app`, `tickets`, `assessments`, `feedbacks`, `runs` e `media`.
    """
    cfg, database = deps.cfg, deps.database
    eff = deps.manager.cfg_base  # configuração efetiva (TOML + portal)
    hidden = set(eff.ui.ticket_list.hidden_datasets)
    wanted_runs = set(runs or [])

    # pareceres por chamado, do mais novo ao mais antigo
    by_ticket: dict[str, list[dict[str, Any]]] = {}
    for row in database.list_assessments():
        if wanted_runs and row["run_id"] not in wanted_runs:
            continue
        by_ticket.setdefault(row["ticket_id"], []).append(row)

    tickets: list[dict[str, Any]] = []
    assessments: dict[str, list[dict[str, Any]]] = {}
    feedbacks: dict[str, dict[str, Any]] = {}
    media: dict[str, str] = {}
    run_ids: set[str] = set()

    for tid, rows in sorted(by_ticket.items()):
        ticket = _ticket(deps, tid)
        if ticket is not None and ticket.get("dataset") in hidden:
            continue
        chosen = rows if all_versions else rows[:1]
        versions = []
        for row in chosen:
            a = database.assessment(row["id"])
            if a is None:
                continue
            data = a.model_dump(mode="json")
            data["record_id"] = row["id"]
            versions.append(data)
            feedbacks[str(row["id"])] = {
                "decisions": [f.model_dump(mode="json") for f in database.feedbacks(row["id"])],
                "findings": [f.model_dump(mode="json") for f in database.finding_feedbacks(row["id"])],
            }
            if row["run_id"]:
                run_ids.add(row["run_id"])
        if not versions:
            continue
        if ticket is None:  # chamado apagado da pasta de dados: o parecer guarda o essencial
            ticket = _ticket_from_assessment(versions[0])
        tickets.append(ticket)
        assessments[tid] = versions
        if photos:
            for name in _image_names(ticket, versions):
                key = f"{tid}/{name}"
                if key not in media and (uri := _photo_uri(cfg, tid, name, photo_side, photo_quality)):
                    media[key] = uri

    tickets.sort(key=lambda t: assessments[t["ticket_id"]][0]["generated_at"], reverse=True)
    others = _related_tickets(deps, assessments, media if photos else None, photo_side, photo_quality)
    return {
        "format": FORMAT,
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "options": {"runs": sorted(wanted_runs), "all_versions": all_versions, "photos": photos},
        "app": _app_info(cfg, eff),
        "tickets": tickets,
        "assessments": assessments,
        "feedbacks": feedbacks,
        "runs": _runs(database, run_ids),
        "others": others,
        "media": media,
    }


def render_html(bundle: dict[str, Any], template: Path = TEMPLATE) -> str:
    """Modelo da página com os dados, a fonte e o logo embutidos."""
    html = template.read_text(encoding="utf-8")
    # fonte e logo antes dos dados: assim nenhum texto dos pareceres é confundido com um marcador
    if FONT.is_file():
        font = base64.b64encode(FONT.read_bytes()).decode("ascii")
        face = (
            '@font-face{font-family:"Archivo Variable";font-style:normal;font-display:swap;'
            f'font-weight:100 900;font-stretch:62% 125%;src:url(data:font/woff2;base64,{font}) format("woff2")}}'
        )
        html = html.replace(FONT_MARK, face, 1)
    logo = f"data:image/png;base64,{base64.b64encode(LOGO.read_bytes()).decode('ascii')}" if LOGO.is_file() else ""
    html = html.replace(LOGO_MARK, logo, 1)
    return html.replace(DATA_MARK, embed_json(bundle), 1)


def embed_json(data: Any) -> str:
    """JSON seguro dentro de `<script type="application/json">`: nada nos dados fecha a tag nem abre comentário."""
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return text.replace("</", "<\\/").replace("<!--", "<\\u0021--").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def render(bundle: dict[str, Any], fmt: ExportFormat) -> str:
    """Conteúdo do arquivo no formato pedido (o ASPX é o mesmo HTML, com a extensão que o SharePoint exibe)."""
    if fmt == "json":
        return json.dumps(bundle, ensure_ascii=False)
    return render_html(bundle)


def file_name(fmt: ExportFormat, when: datetime | None = None) -> str:
    """Nome do arquivo exportado, ex.: atest-leitura-20261215-1430.aspx."""
    return f"atest-leitura-{(when or datetime.now()):%Y%m%d-%H%M}.{fmt}"


def export_files(
    cfg: Settings,
    out_dir: Path,
    *,
    runs: list[str] | None = None,
    all_versions: bool = False,
    photos: bool = True,
) -> tuple[list[Path], dict[str, Any]]:
    """Grava a versão de leitura em `out_dir`: `.html` (abrir localmente), `.aspx` (SharePoint) e `.json` (dados).

    Returns:
        Os arquivos gravados e um resumo (chamados, pareceres, fotos e tamanho do HTML).
    """
    bundle = build_bundle(build_deps(cfg), runs=runs, all_versions=all_versions, photos=photos)
    out_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    html = render_html(bundle)
    written = []
    for fmt, content in (("html", html), ("aspx", html), ("json", render(bundle, "json"))):
        path = out_dir / file_name(fmt, now)  # type: ignore[arg-type]
        path.write_text(content, encoding="utf-8")
        written.append(path)
    info = summary_of(bundle, html)
    event("viewer_export", **info, folder=str(out_dir))
    return written, info


def summary_of(bundle: dict[str, Any], html: str) -> dict[str, Any]:
    """Números do export, para o log e a saída do comando."""
    return {
        "tickets": len(bundle["tickets"]),
        "assessments": sum(len(v) for v in bundle["assessments"].values()),
        "photos": len(bundle["media"]),
        "runs": len(bundle["runs"]),
        "html_mb": round(len(html.encode("utf-8")) / 1_048_576, 2),
    }


# ---------------------------------------------------------------------------------------------- partes do pacote
def _ticket(deps: ApiDeps, tid: str) -> dict[str, Any] | None:
    """Chamado como na aba Entrada (GET /api/tickets/{id}), sem as URLs da API; None se a pasta sumiu."""
    try:
        detail = deps.ticket_detail(tid).model_dump(mode="json")
    except HTTPException:
        return None
    except Exception:  # planilha ou ticket.json corrompido: segue com o que o parecer guardou
        log.warning("chamado %s não pôde ser lido para a versão de leitura", tid, exc_info=True)
        return None
    for a in detail.get("attachments") or []:
        a.pop("url", None)
    detail["dataset_label"] = DATASET_LABELS.get(detail.get("dataset", ""), detail.get("dataset", ""))
    return detail


def _related_tickets(
    deps: ApiDeps, assessments: dict[str, list[dict[str, Any]]], media: dict[str, str] | None, side: int, quality: int
) -> dict[str, dict[str, Any]]:
    """Chamados da mesma agência que o parecer mostra (duplicado ou relacionado) e que não estão no export: o modal de
    comparação precisa do escopo, do orçamento e das fotos deles."""
    out: dict[str, dict[str, Any]] = {}
    for versions in assessments.values():
        for a in versions:
            related = a.get("related") or {}
            show = related.get("show_probability", 40)
            for r in related.get("tickets") or []:
                tid = r.get("ticket_id")
                if r.get("source") != "tickets" or tid in assessments or tid in out:
                    continue
                if not (r.get("flagged") or r.get("probability", 0) >= show):
                    continue
                detail = _ticket(deps, tid)
                if detail is None:
                    continue
                out[tid] = detail
                if media is not None:
                    for name in _image_names(detail, []):
                        key = f"{tid}/{name}"
                        if key not in media and (uri := _photo_uri(deps.cfg, tid, name, side, quality)):
                            media[key] = uri
    return out


def _ticket_from_assessment(a: dict[str, Any]) -> dict[str, Any]:
    """Chamado mínimo a partir do parecer, quando a pasta do chamado não existe mais."""
    branch = a.get("branch") or {}
    return {
        "ticket_id": a["ticket_id"],
        "origin": "",
        "dataset": "",
        "dataset_label": "",
        "workstream": a.get("workstream", ""),
        "category": a.get("category", ""),
        "category_label": a.get("category", ""),
        "symptom": a.get("symptom", ""),
        "symptom_label": a.get("symptom", ""),
        "scope": a.get("requested_scope", ""),
        "branch": branch.get("name") or branch.get("code") or "",
        "branch_code": branch.get("code", ""),
        "branch_name": branch.get("name", ""),
        "environment": branch.get("environment", ""),
        "supplier": a.get("supplier", ""),
        "quoted_value": a.get("quoted_value"),
        "moment": a.get("moment", ""),
        "maintenance_type": a.get("maintenance_type", ""),
        "blocks_opening": False,
        "solution_description": "",
        "dates": {},
        "quote": None,
        "quote_error": "chamado fora da pasta de dados: só o parecer foi exportado",
        "attachments": [{"index": x["index"], "name": x["name"], "is_image": _is_image(x["name"])} for x in a.get("attachments") or []],
    }


def _image_names(ticket: dict[str, Any], versions: list[dict[str, Any]]) -> list[str]:
    """Imagens citadas pelo chamado e pelos pareceres (anexos, fotos avaliadas e documentos em foto)."""
    names = [a["name"] for a in ticket.get("attachments") or [] if a.get("is_image") or _is_image(a["name"])]
    for v in versions:
        names += [p["file"] for p in v.get("photos") or []]
        names += [d["file"] for d in v.get("documents") or [] if _is_image(d["file"])]
    return list(dict.fromkeys(names))


def _is_image(name: str) -> bool:
    return name.lower().endswith(IMAGE_SUFFIXES)


def _photo_uri(cfg: Settings, tid: str, name: str, side: int, quality: int) -> str | None:
    """Foto reduzida como `data:` URI, procurada como na rota de anexos (pasta atual e histórico)."""
    for base in (cfg.tickets_dir, cfg.history_dir):
        path = (base / tid / "attachments" / name).resolve()
        if not path.is_relative_to(base.resolve()) or not path.is_file():
            continue
        try:
            data = jpeg_bytes(path, max_side=side, quality=quality)
        except Exception:  # imagem que o Pillow não abre: fica de fora, a página avisa
            log.warning("foto %s/%s não pôde ser reduzida", tid, name, exc_info=True)
            return None
        return f"data:image/jpeg;base64,{base64.b64encode(data).decode('ascii')}"
    return None


def _app_info(cfg: Settings, eff: Settings) -> dict[str, Any]:
    """O que a página mostra da configuração; nada de credenciais, caminhos ou usuários."""
    # os limites de valor em questão entram para a página refazer a régua quando a pessoa analista marca "não procede"
    rubric = eff.rubric.model_dump(
        mode="json",
        include={
            "weights",
            "discount_by_severity",
            "bands",
            "confidence",
            "relevant_amount_at_issue_pct",
            "max_amount_at_issue_for_approve_pct",
            "max_amount_at_issue_for_caveats_pct",
        },
    )
    # tipo → tipos que ele absorve na mesma validação: a página refaz a conta do score como o painel
    rubric["absorbs"] = {k: t.absorbs for k, t in eff.rubric.finding_types.items() if t.absorbs}
    return {
        "environment": cfg.environment,
        "version": cfg.version,
        "rubric_version": eff.rubric.version,
        "prompts_version": cfg.prompts.version,
        "signature": eff.signature(),
        "main_model": cfg.models.main,
        "fast_model": cfg.models.fast,
        "phase": cfg.pipeline.phase,
        "rubric": rubric,
        "finding_types": {
            k: t.model_dump(mode="json", include={"validation", "severity", "description"}) for k, t in eff.rubric.finding_types.items()
        },
        "locations": {o.value: o.label for o in eff.catalog.locations},
        "notice": eff.ui.notice,
    }


RUN_FIELDS = (
    "id",
    "created_at",
    "completed_at",
    "status",
    "mode",
    "batch_mode",
    "phase",
    "models",
    "input_tokens",
    "output_tokens",
    "cost_usd",
    "cost_brl",
    "label",
    "evaluation",
    "errors",
)


def _runs(database: Any, ids: set[str]) -> list[dict[str, Any]]:
    """Resumo das execuções de onde vieram os pareceres exportados, da mais nova à mais antiga."""
    out = []
    for rid in ids:
        r = database.run(rid)
        if r is None:
            continue
        row = {k: r.get(k) for k in RUN_FIELDS}
        tickets = r.get("tickets") or []
        row["n_tickets"] = len(tickets)
        row["tickets"] = list(tickets)
        out.append(row)
    return sorted(out, key=lambda r: r["created_at"] or "", reverse=True)
