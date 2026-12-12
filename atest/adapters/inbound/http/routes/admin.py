"""Portal de configuração: login, seções da configuração, histórico de versões, usuários e limpeza de análises."""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import Response

from atest.adapters.inbound.http.deps import ApiDeps
from atest.adapters.inbound.http.run_manager import RunManager  # noqa: F401
from atest.adapters.inbound.http.schemas import (
    DeleteAssessmentsInput,
    LoginInput,
    NewUserInput,
    PasswordInput,
    SaveSectionInput,
    SectionName,
)
from atest.application.telemetry import event

log = logging.getLogger("atest.api")


def register(app: FastAPI, d: ApiDeps) -> None:
    """Registra as rotas do grupo em `app`."""
    database, admin, base_cfg, manager, portal_open, admin_user, overview = (
        d.database,
        d.admin,
        d.base_cfg,
        d.manager,
        d.portal_open,
        d.admin_user,
        d.overview,
    )

    @app.post("/api/admin/login")
    def admin_login(body: LoginInput) -> dict:
        portal_open()
        token, expires = admin.login(body.username, body.password)
        event("admin_login", user=body.username.strip().lower())
        return {
            "token": token,
            "username": body.username.strip().lower(),
            "expires_at": expires.isoformat(timespec="seconds"),
        }

    @app.post("/api/admin/logout", status_code=204)
    def admin_logout(authorization: Annotated[str | None, Header()] = None) -> Response:
        admin_user(authorization)
        admin.logout(authorization.removeprefix("Bearer ").strip())  # type: ignore[union-attr]
        return Response(status_code=204)

    @app.get("/api/admin/me")
    def admin_me(authorization: Annotated[str | None, Header()] = None) -> dict:
        return {"username": admin_user(authorization)}

    @app.get("/api/admin/overview")
    def admin_overview(authorization: Annotated[str | None, Header()] = None) -> dict:
        admin_user(authorization)
        return overview()

    def apply_and_overview(vid: int, user: str, section: str) -> dict:
        manager.cfg_base = admin.apply(base_cfg)
        event(
            "admin_config_saved",
            user=user,
            section=section,
            version_id=vid,
            signature=manager.cfg_base.signature(),
        )
        return overview()

    @app.put("/api/admin/config/{section}")
    def admin_save(
        section: SectionName,
        body: SaveSectionInput,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict:
        user = admin_user(authorization)
        if body.data is None:
            raise HTTPException(422, "Envie a seção completa em 'data'.")
        vid = admin.save(section, body.data, base_cfg, user, body.comment)
        return apply_and_overview(vid, user, section)

    @app.post("/api/admin/config/{section}/reset")
    def admin_reset(
        section: SectionName,
        body: SaveSectionInput,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict:
        user = admin_user(authorization)
        vid = admin.save(section, None, base_cfg, user, body.comment)
        return apply_and_overview(vid, user, section)

    @app.post("/api/admin/history/{vid}/restore")
    def admin_restore(
        vid: int,
        body: SaveSectionInput,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict:
        user = admin_user(authorization)
        old = admin.version(vid)
        comment = body.comment or f"Restaurou a versão #{vid}"
        new = admin.save(old["section"], old["data"], base_cfg, user, comment)
        return apply_and_overview(new, user, old["section"])

    @app.get("/api/admin/history")
    def admin_history(
        authorization: Annotated[str | None, Header()] = None,
    ) -> list[dict]:
        admin_user(authorization)
        return admin.history()

    @app.get("/api/admin/assessments")
    def admin_assessments(
        authorization: Annotated[str | None, Header()] = None,
    ) -> list[dict]:
        admin_user(authorization)
        return database.list_assessments()

    @app.post("/api/admin/assessments/delete")
    def admin_delete_assessments(
        body: DeleteAssessmentsInput,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict:
        """Limpa o histórico de análises: pareceres, feedbacks e chamadas ao modelo; execuções vazias saem junto."""
        user = admin_user(authorization)
        if not body.all and not body.ids:
            raise HTTPException(422, "Escolha ao menos uma análise para apagar.")
        result = database.delete_assessments(None if body.all else body.ids)
        with (
            manager.lock
        ):  # execuções concluídas guardadas em memória passam a ser lidas do banco (já sem os pareceres)
            for rid in result["runs_touched"]:
                if (ex := manager.runs.get(rid)) and ex.status == "completed":
                    del manager.runs[rid]
        event(
            "admin_assessments_deleted",
            user=user,
            all=body.all,
            assessments=result["assessments"],
            runs=len(result["runs_removed"]),
        )
        return result

    @app.get("/api/admin/users")
    def admin_users(
        authorization: Annotated[str | None, Header()] = None,
    ) -> list[dict]:
        admin_user(authorization)
        return admin.users()

    @app.post("/api/admin/users", status_code=201)
    def admin_add_user(
        body: NewUserInput, authorization: Annotated[str | None, Header()] = None
    ) -> list[dict]:
        user = admin_user(authorization)
        admin.add_user(body.username, body.password, user)
        event("admin_user_created", user=user, new_user=body.username.strip().lower())
        return admin.users()

    @app.post("/api/admin/password", status_code=204)
    def admin_password(
        body: PasswordInput, authorization: Annotated[str | None, Header()] = None
    ) -> Response:
        user = admin_user(authorization)
        admin.change_password(user, body.current, body.new)
        event("admin_password_changed", user=user)
        return Response(status_code=204)
