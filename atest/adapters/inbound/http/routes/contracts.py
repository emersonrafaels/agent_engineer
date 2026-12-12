"""Contratos dos fornecedores no portal: envio do PDF, extração, revisão, publicação e o PDF de cada versão."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from llm_gateway.contract import ProviderError

from atest.adapters.inbound.http.deps import ApiDeps
from atest.adapters.inbound.http.run_manager import RunManager  # noqa: F401
from atest.adapters.outbound.config_loader import missing_keys
from atest.adapters.outbound.contracts_fs import ContractStore, extract_contract
from atest.adapters.outbound.llm import ProviderClient
from atest.application.session import LlmSession
from atest.application.settings import Mode
from atest.application.stages.contracts import Contract, ContractError
from atest.application.telemetry import event
from atest.bootstrap import ComponentFactory

log = logging.getLogger("atest.api")


def register(app: FastAPI, d: ApiDeps) -> None:
    """Registra as rotas do grupo em `app`."""
    cfg, manager, admin_user = (
        d.cfg,
        d.manager,
        d.admin_user,
    )

    # ------------------------------------------------------------------ contratos dos fornecedores
    contracts = ContractStore(cfg.contracts_dir)  # data/references/contracts, versionado no git

    @app.exception_handler(ContractError)
    def contract_error(_: Request, e: ContractError) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, status_code=e.status)

    @app.get("/api/admin/contracts")
    def admin_contracts(authorization: Annotated[str | None, Header()] = None) -> list[Contract]:
        admin_user(authorization)
        return contracts.all()

    @app.post("/api/admin/contracts", status_code=201)
    def admin_contract_upload(
        file: Annotated[UploadFile, File()],
        mode: Annotated[Mode, Form()] = Mode.API,
        authorization: Annotated[str | None, Header()] = None,
    ) -> Contract:
        """Lê o PDF com o modelo e cria um rascunho para revisar (o PDF fica na pasta do contrato, em data/references/contracts)."""
        user = admin_user(authorization)
        content = file.file.read()
        name = Path(file.filename or "contrato.pdf").name
        if not content.startswith(b"%PDF"):
            raise HTTPException(400, "Envie o contrato em PDF.")
        ecfg = manager.cfg_base.with_overrides(**{"execution.mode": mode})
        if mode == Mode.API and (missing := missing_keys(ecfg)):
            raise HTTPException(400, f"Modo API sem credencial para: {', '.join(missing)}.")
        client = ComponentFactory(ecfg).client() if mode == Mode.SIMULATED else ProviderClient(ecfg)
        session = LlmSession(client, ecfg, "contrato")
        try:
            draft = extract_contract(session, content, name)
        except ProviderError as e:
            raise HTTPException(502, f"O modelo não conseguiu ler o contrato: {e}") from e
        created = contracts.create(draft, user, pdf=(content, name))
        event("contract_extracted", user=user, contract_id=created.id, coverages=len(created.coverages), prices=len(created.prices))
        return created

    @app.get("/api/admin/contracts/{cid:path}")
    def admin_contract(cid: str, authorization: Annotated[str | None, Header()] = None) -> Contract:
        admin_user(authorization)
        return contracts.get(cid)

    @app.put("/api/admin/contracts/{cid:path}")
    def admin_contract_save(cid: str, body: Contract, authorization: Annotated[str | None, Header()] = None) -> Contract:
        user = admin_user(authorization)
        return contracts.save(cid, body, user)

    @app.post("/api/admin/contracts/{cid:path}/publish")
    def admin_contract_publish(cid: str, authorization: Annotated[str | None, Header()] = None) -> Contract:
        user = admin_user(authorization)
        c = contracts.publish(cid, user)
        event("contract_published", user=user, contract_id=cid, key=c.key)
        return c

    @app.delete("/api/admin/contracts/{cid:path}", status_code=204)
    def admin_contract_delete(cid: str, authorization: Annotated[str | None, Header()] = None) -> Response:
        admin_user(authorization)
        contracts.delete(cid)
        return Response(status_code=204)

    @app.get("/api/contracts/pdf/{sha}")
    def contract_pdf(sha: str) -> Response:
        """PDF do contrato (o parecer abre na página da cláusula com #page=N)."""
        found = contracts.pdf(sha)
        if found is None:
            raise HTTPException(404, "PDF do contrato não encontrado")
        name, content = found
        return Response(content, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{name}"'})
