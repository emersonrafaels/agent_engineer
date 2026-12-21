"""Pareceres e o feedback da pessoa analista (no parecer e em cada apontamento)."""

from __future__ import annotations

import logging

from fastapi import FastAPI, HTTPException

from atest.adapters.inbound.http.deps import ApiDeps
from atest.adapters.inbound.http.run_manager import RunManager  # noqa: F401
from atest.adapters.outbound.sqlite_store import (
    Feedback,
    FeedbackInput,
    FindingFeedback,
    FindingFeedbackInput,
)
from atest.application.telemetry import event
from atest.domain import (
    Assessment,
)

log = logging.getLogger("atest.api")


def register(app: FastAPI, d: ApiDeps) -> None:
    """Registra as rotas do grupo em `app`."""
    database = d.database

    # ------------------------------------------------------------------ pareceres e feedback
    @app.get("/api/feedbacks")
    def feedback_history(limit: int = 500) -> dict:
        """Histórico de feedbacks (decisões e apontamentos) de todos os pareceres, do mais novo ao mais antigo."""
        return database.feedback_history(max(1, min(limit, 2000)))

    @app.get("/api/assessments/{pid}")
    def assessment(pid: int) -> Assessment:
        p = database.assessment(pid)
        if p is None:
            raise HTTPException(404, "parecer não encontrado")
        return p

    @app.get("/api/assessments/{pid}/feedback")
    def feedbacks(pid: int) -> list[Feedback]:
        return database.feedbacks(pid)

    @app.post("/api/assessments/{pid}/feedback", status_code=201)
    def register_feedback(pid: int, fb: FeedbackInput) -> Feedback:
        try:
            saved = database.save_feedback(pid, fb)
        except KeyError as e:
            raise HTTPException(404, "parecer não encontrado") from e
        event(
            "feedback",
            ticket=saved.ticket_id,
            assessment_id=pid,
            action=fb.action.value,
            final_decision=fb.final_decision.value if fb.final_decision else None,
            unfounded=fb.unfounded_findings,
        )
        return saved

    @app.get("/api/assessments/{pid}/findings/feedback")
    def finding_feedbacks(pid: int) -> list[FindingFeedback]:
        return database.finding_feedbacks(pid)

    @app.post("/api/assessments/{pid}/findings/{index}/feedback", status_code=201)
    def register_finding_feedback(
        pid: int, index: int, fb: FindingFeedbackInput
    ) -> FindingFeedback:
        try:
            saved = database.save_finding_feedback(pid, index, fb)
        except KeyError as e:
            raise HTTPException(404, "parecer não encontrado") from e
        except IndexError as e:
            raise HTTPException(404, f"o parecer não tem o apontamento {index}") from e
        event(
            "finding_feedback",
            ticket=saved.ticket_id,
            assessment_id=pid,
            finding=saved.finding_kind,
            verdict=fb.verdict.value,
        )
        return saved
