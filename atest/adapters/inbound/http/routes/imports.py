"""Chamados em lote (manifesto + arquivos) e exclusão de chamado enviado pelo painel."""

from __future__ import annotations

import logging
import shutil
from datetime import datetime
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, Response

from atest.adapters.inbound.http.deps import ApiDeps
from atest.adapters.inbound.http.run_manager import RunManager  # noqa: F401
from atest.adapters.outbound.import_mapping import (
    Inspection,
    Mapping,
    MappingInput,
    inspect,
    mapped_rows,
    suggest,
)
from atest.adapters.outbound.repository import (
    load_ticket,
)
from atest.adapters.outbound.ticket_import import (
    BatchImporter,
    FileResolver,
    ImportReport,
    TicketInputError,
    manifest_template,
)
from atest.application.telemetry import event

log = logging.getLogger("atest.api")


def register(app: FastAPI, d: ApiDeps) -> None:
    """Registra as rotas do grupo em `app`."""
    manager, staging, writer, folder_of, ui_allows = (
        d.manager,
        d.staging,
        d.writer,
        d.folder_of,
        d.ui_allows,
    )

    # ------------------------------------------------------------------ chamados em lote (manifesto + arquivos)
    @app.exception_handler(TicketInputError)
    def ticket_input_error(_: Request, e: TicketInputError) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, status_code=422)

    @app.get("/api/imports/template")
    def import_template() -> Response:
        """Modelo do manifesto do lote: aba Chamados, Instruções e Listas (cadastro ativo)."""
        return Response(
            manifest_template(manager.cfg_base.catalog),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="modelo_lote_chamados_atest.xlsx"'},
        )

    @app.post("/api/imports", status_code=201)
    def import_start(
        manifest: Annotated[UploadFile, File()],
        base_dir: Annotated[str, Form(max_length=500)] = "",
        batch: Annotated[str, Form(max_length=80)] = "",
    ) -> dict:
        """Abre uma importação: guarda a planilha numa área temporária e propõe o de-para de colunas; devolve o token."""
        ui = manager.cfg_base.ui.run_bar
        ui_allows(ui.new_ticket and ui.batch_import, "Cadastrar chamados em lote")
        name = batch.strip() or f"Lote {datetime.now():%d/%m/%Y %H:%M}"
        token = staging.create(manifest.filename or "", manifest.file.read(), base_dir=base_dir, batch=name)
        try:
            mapping, found = suggest(staging.manifest(token), writer().catalog)  # recusa já uma planilha ilegível
            if not found.rows:
                raise TicketInputError("A planilha não tem nenhuma linha de dados abaixo do cabeçalho.")
        except TicketInputError:
            staging.drop(token)
            raise
        staging.update(token, mapping=mapping.model_dump())
        return {"token": token, "batch": name, **found.model_dump(mode="json")}

    @app.put("/api/imports/{token}/mapping")
    def import_mapping(token: str, body: MappingInput) -> Inspection:
        """Troca o de-para (aba, linha do cabeçalho, coluna de cada campo, valores fixos) e confere os valores de novo."""
        path, catalog = staging.manifest(token), writer().catalog
        if body.columns is None:
            mapping, found = suggest(path, catalog, body.sheet, body.header_row)
        else:
            current = Mapping.model_validate(staging.meta(token)["mapping"])
            mapping = Mapping(
                sheet=current.sheet if body.sheet is None else body.sheet,
                header_row=body.header_row or current.header_row,
                columns=body.columns,
                fixed={f: v.strip() for f, v in body.fixed.items() if v.strip()},
            )
            found = inspect(path, catalog, mapping)
        staging.update(token, mapping=mapping.model_dump())
        return found

    @app.post("/api/imports/{token}/files")
    def import_files(
        token: str,
        files: Annotated[list[UploadFile], File()],
        paths: Annotated[list[str], Form()] = [],  # noqa: B006 — caminho relativo de cada arquivo (mesma ordem)
    ) -> dict:
        """Recebe uma parte dos arquivos da pasta do lote (o painel envia em blocos), com o caminho relativo."""
        for i, up in enumerate(files):
            rel = paths[i] if i < len(paths) and paths[i] else (up.filename or "")
            staging.add_file(token, rel, up.file.read())
        return {"received": len(files), "total": len(staging.uploads(token))}

    def import_plan(token: str):
        meta = staging.meta(token)
        rows, unknown = mapped_rows(staging.manifest(token), Mapping.model_validate(meta["mapping"]))
        base = meta.get("base_dir") or ""
        resolver = FileResolver(
            uploads=staging.uploads(token),
            base_dir=Path(base).expanduser() if base else None,
            allow_local=manager.cfg_base.panel.import_local_paths,
            roots=list(manager.cfg_base.panel.import_roots),
        )
        importer = BatchImporter(writer())
        report, planned = importer.plan(rows, resolver, meta["batch"], token)
        report.unknown_columns = unknown
        return importer, report, planned

    @app.post("/api/imports/{token}/plan")
    def import_preview(token: str) -> ImportReport:
        """Prévia: valida cada linha (dados, cadastro, arquivos, orçamento) sem gravar nada."""
        return import_plan(token)[1]

    @app.post("/api/imports/{token}/commit")
    def import_commit(token: str, only_valid: bool = True) -> ImportReport:
        """Cria os chamados válidos (ids em ordem de abertura) e apaga a área temporária.

        Args:
            only_valid: False recusa a importação inteira se alguma linha tiver erro.
        """
        importer, report, planned = import_plan(token)
        if not only_valid and len(planned) < len(report.rows):
            raise HTTPException(422, f"{len(report.rows) - len(planned)} linha(s) com erro: corrija o manifesto ou importe só as válidas.")
        if not planned:
            raise HTTPException(422, "Nenhuma linha válida para importar.")
        importer.commit(report, planned)
        staging.drop(token)
        event("tickets_imported", batch=report.batch, tickets=len(report.created), rows=len(report.rows))
        return report

    @app.delete("/api/imports/{token}", status_code=204)
    def import_cancel(token: str) -> Response:
        staging.drop(token)
        return Response(status_code=204)

    @app.delete("/api/tickets/{tid}", status_code=204)
    def delete_ticket(tid: str) -> Response:
        ui_allows(manager.cfg_base.ui.actions.delete_uploaded, "Apagar chamados enviados")
        folder = folder_of(tid)
        if load_ticket(folder).data.origin != "upload":
            raise HTTPException(
                403, "Só chamados enviados pelo painel podem ser apagados."
            )
        shutil.rmtree(folder)
        event("ticket_deleted", ticket=tid)
        return Response(status_code=204)
