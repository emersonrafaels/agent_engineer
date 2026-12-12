"""Chamados: lista, detalhe, histórico, fatos das fotos, reaproveitamento, anexos e envio pelo painel."""

from __future__ import annotations

import logging
import tempfile
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from PIL import Image

from atest.adapters.inbound.http.deps import ApiDeps
from atest.adapters.inbound.http.run_manager import RunManager  # noqa: F401
from atest.adapters.inbound.http.schemas import (
    PhotoFacts,
    ReuseComparison,
    TicketDetail,
    TicketFacts,
    TicketSummary,
)
from atest.adapters.outbound.attachments import (
    compute_hashes,
    detail_level,
    distance,
    exif_date,
    hashes_with_crops,
)
from atest.adapters.outbound.repository import (
    QuoteError,
    list_tickets,
    load_ticket,
    read_ticket_quote,
)
from atest.adapters.outbound.spreadsheet import spreadsheet_template
from atest.adapters.outbound.ticket_import import (
    TicketForm,
    TicketInputError,
)
from atest.application.telemetry import event
from atest.domain import (
    Branch,
    MaintenanceType,
    Moment,
    Workstream,
)

log = logging.getLogger("atest.api")


def register(app: FastAPI, d: ApiDeps) -> None:
    """Registra as rotas do grupo em `app`."""
    cfg, database, manager, writer, summary, attachment_info, folder_of, ui_allows = (
        d.cfg,
        d.database,
        d.manager,
        d.writer,
        d.summary,
        d.attachment_info,
        d.folder_of,
        d.ui_allows,
    )

    # ------------------------------------------------------------------ chamados
    @app.get("/api/tickets")
    def tickets() -> list[TicketSummary]:
        return [summary(p) for p in list_tickets(cfg.tickets_dir)]

    @app.get("/api/tickets/{tid}")
    def ticket(tid: str) -> TicketDetail:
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

    @app.get("/api/tickets/{tid}/history")
    def ticket_history(tid: str) -> list[dict]:
        return database.ticket_history(tid)

    def any_folder(tid: str) -> tuple[Path, Literal["tickets", "history"]]:
        """Pasta do chamado entre os atuais e o histórico (onde ficam os chamados antigos usados na checagem de integridade)."""
        if not tid.isdigit() or len(tid) != 8:
            raise HTTPException(404, f"chamado {tid} não encontrado")
        for base, source in (
            (cfg.tickets_dir, "tickets"),
            (cfg.history_dir, "history"),
        ):
            folder = (base / tid).resolve()
            if (
                folder.is_relative_to(base.resolve())
                and (folder / "ticket.json").exists()
            ):
                return folder, source  # type: ignore[return-value]
        raise HTTPException(404, f"chamado {tid} não encontrado")

    def ticket_facts(tid: str) -> tuple[TicketFacts, Path]:
        folder, source = any_folder(tid)
        ch = load_ticket(folder)
        d = ch.data
        hist = database.ticket_history(tid)
        facts = TicketFacts(
            ticket_id=d.ticket_id,
            source=source,
            workstream=d.workstream.value,
            category_label=d.category.label,
            symptom_label=d.symptom.label,
            scope=d.requested_scope,
            branch_code=d.branch.code,
            branch_name=d.branch.name,
            branch_label=d.branch.label,
            environment=d.branch.environment,
            supplier_name=d.supplier.name,
            supplier_cnpj=d.supplier.cnpj,
            quoted_value=d.quoted_value,
            opening=d.dates.opening,
            supplier_submission=d.dates.supplier_submission,
            manager_review=d.dates.manager_review,
            status=d.status,
            n_photos=sum(a.is_image for a in ch.attachments),
            last_recommendation=hist[0]["recommendation"] if hist else None,
            last_score=hist[0]["score"] if hist else None,
        )
        return facts, folder

    def photo_facts(tid: str, folder: Path, name: str) -> tuple[PhotoFacts, Path]:
        base = (folder / "attachments").resolve()
        path = (base / name).resolve()
        if not path.is_relative_to(base) or not path.is_file():
            raise HTTPException(404, f"foto {name} não encontrada no chamado {tid}")
        meta = next(
            (a for a in load_ticket(folder).data.attachments if a.file_name == name),
            None,
        )
        try:
            with Image.open(path) as img:
                w, h = img.size
            detail = round(detail_level(path), 1)
        except OSError as e:  # inclui arquivo que não é imagem
            raise HTTPException(422, f"{name} não é uma imagem legível") from e
        return (
            PhotoFacts(
                file=name,
                url=f"/api/tickets/{tid}/attachments/{name}",
                taken_at=exif_date(path),
                uploaded_on=meta.data_upload if meta else None,
                size_bytes=path.stat().st_size,
                width=w,
                height=h,
                detail=detail,
            ),
            path,
        )

    @app.get("/api/tickets/{tid}/reuse")
    def photo_reuse(
        tid: str, file: str, origin: str, origin_file: str
    ) -> ReuseComparison:
        """Compara a foto `file` do chamado `tid` com a foto `origin_file` do chamado `origin`, de onde ela teria sido reaproveitada."""
        cur, cur_folder = ticket_facts(tid)
        org, org_folder = ticket_facts(origin)
        cur_photo, cur_path = photo_facts(tid, cur_folder, file)
        org_photo, org_path = photo_facts(origin, org_folder, origin_file)
        try:
            dist = min(
                distance(compute_hashes(cur_path), h)
                for h in hashes_with_crops(org_path, manager.cfg_base.rubric.hash_crops)
            )
        except OSError:
            dist = None
        low = (
            min(cur_photo.detail or 100, org_photo.detail or 100)
            < manager.cfg_base.rubric.hash_min_detail
        )

        # momento de cada foto: data e hora do EXIF; sem EXIF (comum em foto reenviada por WhatsApp), o dia do envio
        def moment(ph: PhotoFacts, t: TicketFacts) -> datetime:
            return ph.taken_at or datetime.combine(
                ph.uploaded_on or t.supplier_submission, datetime.min.time()
            )

        o_m, c_m = moment(org_photo, org), moment(cur_photo, cur)
        n_exif = bool(org_photo.taken_at) + bool(cur_photo.taken_at)
        basis = "exif" if n_exif == 2 else "mixed" if n_exif == 1 else "dates"
        return ReuseComparison(
            current=cur,
            current_photo=cur_photo,
            origin=org,
            origin_photo=org_photo,
            distance=dist,
            limit=(
                manager.cfg_base.rubric.hash_max_distance_low_detail
                if low
                else manager.cfg_base.rubric.hash_max_distance
            ),
            basis=basis,
            origin_moment=o_m,
            current_moment=c_m,
            chronology_ok=o_m <= c_m,
            gap_hours=round((c_m - o_m).total_seconds() / 3600, 1),
            same_branch=Branch(code=cur.branch_code, name=cur.branch_name).same_as(
                Branch(code=org.branch_code, name=org.branch_name)
            ),
            same_supplier=cur.supplier_cnpj == org.supplier_cnpj,
        )

    @app.get("/api/tickets/{tid}/attachments/{name}")
    def attachment(tid: str, name: str) -> FileResponse:
        for base in (cfg.tickets_dir, cfg.history_dir):
            path = (base / tid / "attachments" / name).resolve()
            if path.is_relative_to(base.resolve()) and path.is_file():
                return FileResponse(path)
        raise HTTPException(404, "anexo não encontrado")

    @app.get("/api/spreadsheet-template")
    def download_template() -> Response:
        """Modelo da planilha de orçamento: só a aba Itens (os dados do chamado vêm do formulário do Novo chamado)."""
        return Response(
            spreadsheet_template(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": 'attachment; filename="modelo_orcamento_atest.xlsx"'
            },
        )

    @app.post("/api/tickets", status_code=201)
    def send_ticket(
        workstream: Annotated[Workstream, Form()],
        category: Annotated[str, Form(min_length=1)],
        symptom: Annotated[str, Form(min_length=1)],
        maintenance_type: Annotated[MaintenanceType, Form()],
        moment: Annotated[Moment, Form()],
        scope: Annotated[str, Form(min_length=3)],
        branch_name: Annotated[
            str, Form(max_length=120)
        ] = "",  # nome e/ou código: pelo menos um
        branch_code: Annotated[str, Form(max_length=12)] = "",  # de 0 a 9999
        environment: Annotated[str, Form()] = "",  # local do chamado
        supplier_name: Annotated[
            str, Form()
        ] = "",  # em branco: usa o fornecedor da planilha
        supplier_cnpj: Annotated[str, Form()] = "",
        opened_on: Annotated[date | None, Form()] = None,
        blocks_opening: Annotated[bool, Form()] = False,
        solution_description: Annotated[str, Form(max_length=4000)] = "",
        spreadsheet: Annotated[UploadFile, File()] = ...,  # type: ignore[assignment]
        attachments: Annotated[list[UploadFile], File()] = [],  # noqa: B006
    ) -> TicketSummary:
        ui_allows(manager.cfg_base.ui.run_bar.new_ticket, "Enviar chamados pelo painel")
        form = TicketForm(
            workstream=workstream,
            category=category,
            symptom=symptom,
            maintenance_type=maintenance_type,
            moment=moment,
            scope=scope,
            branch_name=branch_name,
            branch_code=branch_code,
            environment=environment,
            supplier_name=supplier_name,
            supplier_cnpj=supplier_cnpj,
            opened_on=opened_on,
            blocks_opening=blocks_opening,
            solution_description=solution_description,
        )
        w = writer()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            spreadsheet_path = tmp_dir / Path(spreadsheet.filename or "quote.xlsx").name
            spreadsheet_path.write_bytes(spreadsheet.file.read())
            files = []
            for up in attachments:
                name = Path(up.filename or "").name
                if not name:
                    raise HTTPException(422, "Anexo sem nome.")
                target = tmp_dir / "attachments" / name
                target.parent.mkdir(exist_ok=True)
                target.write_bytes(up.file.read())
                files.append(target)
            try:
                with w.ids_lock:
                    tid = w.allocate_ids(1)[0]
                    ticket, _ = w.build(form, tid, spreadsheet_path, files)
                    final_target = w.write(ticket, spreadsheet_path, files)
            except TicketInputError as e:
                raise HTTPException(422, str(e)) from e
        event("ticket_uploaded", ticket=tid, category=category, attachments=len(files) + 1)
        return summary(final_target)
