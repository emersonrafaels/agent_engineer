"""Chamado sem nenhuma foto: tudo que não depende de imagem é conferido, e a validação de fotos fica sem nota."""

from __future__ import annotations

import json
import shutil

import pytest

from atest.adapters.outbound.sqlite_store import Database
from atest.application.batch import BatchRunner
from atest.domain import Recommendation, ValidationResult, stage_expectations
from atest.domain.score import WITHOUT_PHOTOS_NOTE, ScoreCalculator

IMAGES = (".jpg", ".jpeg", ".png", ".webp")


@pytest.fixture
def run(cfg, tmp_path):
    """run(chamado, photos=n, documents=True, **config): copia o chamado para uma pasta temporária com só n fotos e analisa (simulado)."""

    def _run(tid: str, photos: int = 0, documents: bool = True, **over):
        data = tmp_path / f"data_{tid}_{photos}_{len(over)}_{documents}"
        folder = data / "tickets" / tid
        shutil.copytree(cfg.tickets_dir / tid, folder)
        (data / "ground_truth").mkdir()
        gt = json.loads((cfg.ground_truth_dir / f"{tid}.json").read_text(encoding="utf-8"))
        (data / "ground_truth" / f"{tid}.json").write_text(json.dumps(gt), encoding="utf-8")
        ticket = json.loads((folder / "ticket.json").read_text(encoding="utf-8"))
        is_photo = {
            a["file_name"]: a["file_name"].lower().endswith(IMAGES)
            and not gt["attachments"].get(a["file_name"], {}).get("category", "").endswith("_doc")
            for a in ticket["attachments"]
        }
        drop = set([n for n, p in is_photo.items() if p][photos:])
        if not documents:  # tira também os documentos mandados como imagem
            drop |= {n for n, p in is_photo.items() if not p and n.lower().endswith(IMAGES)}
        ticket["attachments"] = [a for a in ticket["attachments"] if a["file_name"] not in drop]
        (folder / "ticket.json").write_text(json.dumps(ticket), encoding="utf-8")
        for name in drop:
            (folder / "attachments" / name).unlink()
        mine = cfg.with_overrides(
            **{"paths.data": data, "paths.references": cfg.references_dir, "paths.database": data / "a.db", "paths.output": data / "o"} | over
        )
        res = BatchRunner(mine, database=Database(mine.database_file)).run([tid])
        assert not res.errors
        return res.assessments[0]

    return _run


PHOTO_KINDS = {"photo_mismatch", "missing_after_photo", "missing_before_photo", "item_without_photo", "reused_photo",
               "unreadable_photo", "photo_dated_before", "after_photo_unconfirmed_location", "quantity_above_photos"}  # fmt: skip


def test_other_validations_run_and_photos_have_no_grade(run):
    a = run("00534519")
    assert a.checklist.complete and any(r.waived for r in a.checklist.requirements)
    assert a.grades.photos is None and a.grades.scope is not None and a.grades.quote is not None
    kinds = {f.kind for f in a.findings}
    assert {"price_above_reference", "duplicate_item"} <= kinds and not kinds & PHOTO_KINDS
    assert a.items and a.scope and a.photos == []


def test_waived_requirement_is_not_counted(run):
    a = run("00536640")
    counted = [r for r in a.checklist.requirements if not r.waived]
    assert a.checklist.total == len(counted) and a.checklist.missing == []
    assert a.recommendation == Recommendation.APPROVE and a.recommendation_reason.endswith(WITHOUT_PHOTOS_NOTE)


def test_one_photo_brings_the_whole_checklist_back(run):
    a = run("00536640", photos=1)
    assert not any(r.waived for r in a.checklist.requirements)
    assert a.recommendation == Recommendation.CHECKLIST_RETURNED


def test_photos_required_restores_the_old_rule(run):
    a = run("00536640", **{"checklists.photos_required": True})
    assert a.recommendation == Recommendation.CHECKLIST_RETURNED and a.checklist.missing and a.grades is None


def test_ticket_with_photos_is_unchanged(run):
    a = run("00536640", photos=99)
    assert a.grades.photos == 100 and a.photos and not any(r.waived for r in a.checklist.requirements)
    assert WITHOUT_PHOTOS_NOTE not in a.recommendation_reason


def test_weight_of_photos_leaves_the_score(cfg):
    scorer = ScoreCalculator(cfg.rubric)
    finding = scorer.finding("out_of_scope_item", "x")
    lost = 100 - scorer.compute([finding]).grades.quote
    res = scorer.compute([finding], skipped=frozenset({ValidationResult.PHOTOS}))
    w = {v.value: cfg.rubric.weights[v] for v in ValidationResult}
    assert res.grades.photos is None
    assert res.score == round((100 * w["scope"] + (100 - lost) * w["quote"]) / (w["scope"] + w["quote"]))


@pytest.mark.parametrize("moment", ["quote", "execution"])
def test_model_is_told_not_to_ask_for_photos(moment):
    assert stage_expectations(moment, without_photos=True) != stage_expectations(moment)
    assert "sem foto" in stage_expectations(moment, without_photos=True).lower()


WAIVED = "pipeline.documents_waived_without_images"
CERTIFICATE, REPORT = "completion_certificate_doc", "technical_report_doc"


def test_certificate_and_report_are_waived_without_any_image(run):
    a = run("00536640", documents=False)  # preventiva: pede fotos e relatório, mandados como imagem
    assert a.recommendation == Recommendation.APPROVE and a.checklist.complete and a.checklist.missing == []
    assert [r.id for r in a.checklist.requirements if r.waived_document] == ["report"]
    assert "não enviado e não cobrado: Relatório da preventiva" in a.recommendation_reason
    b = run("00523310", documents=False)
    assert "certificate" in [r.id for r in b.checklist.requirements if r.waived_document]
    assert b.recommendation != Recommendation.CHECKLIST_RETURNED


def test_waived_documents_are_configurable(run):
    a = run("00536640", documents=False, **{WAIVED: []})
    assert a.recommendation == Recommendation.CHECKLIST_RETURNED and a.checklist.missing == ["report"]
    # o relatório também aceita termo, mas o que vale é o tipo principal da exigência
    b = run("00536640", documents=False, **{WAIVED: [CERTIFICATE], "pipeline.parallel": 1})
    assert b.checklist.missing == ["report"]


def test_any_image_brings_the_documents_back(run):
    a = run("00523310", photos=1, documents=False)
    assert "certificate" in a.checklist.missing and not any(r.waived_document for r in a.checklist.requirements)


def test_photos_required_also_keeps_the_documents(run):
    a = run("00536640", documents=False, **{"checklists.photos_required": True})
    assert a.recommendation == Recommendation.CHECKLIST_RETURNED and "report" in a.checklist.missing


@pytest.mark.parametrize("kind", ["quote_doc", "room_after_photo", "nao_existe"])
def test_only_documents_can_be_waived(cfg, kind):
    with pytest.raises(ValueError):
        cfg.with_overrides(**{WAIVED: [kind]})


def test_default_comes_from_settings_toml(cfg):
    assert [c.value for c in cfg.pipeline.documents_waived_without_images] == [CERTIFICATE, REPORT]
