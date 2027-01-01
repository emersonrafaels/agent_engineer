"""Troca da base de categorias: chamados do passado continuam funcionando e o lote novo entra com a base nova."""

from __future__ import annotations

import io
import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from atest.adapters.inbound.http.app import create_app
from atest.adapters.outbound.admin_store import BASE_KEY, catalog_snapshot, merge_catalog
from atest.adapters.outbound.catalog_check import check_catalog
from atest.adapters.outbound.catalog_reference import CatalogReferenceError, export_rows, load_catalog, write_rows
from atest.adapters.outbound.sqlite_store import Database
from atest.application.batch import BatchRunner
from atest.application.stages.coherence import CoherenceStage
from atest.domain import Catalog, Category, Symptom, use_catalog

LONG = "Manutenção corretiva de instalações elétricas, quadros de distribuição, tomadas e iluminação interna e externa"
NEW_ROWS = [
    ("SETA", LONG, "Falta de energia (total ou parcial)", "Agência: área de atendimento"),
    ("SETA", "Revestimentos e acabamentos", "Parede descascando", "Agência: área de atendimento"),
    ("SETA", "Revestimentos e acabamentos", "Vandalismo / Depredação", "Agência: retaguarda"),
    ("SISR", "Segurança eletrônica", "Câmera sem imagem", "Agência: retaguarda"),
]


@pytest.fixture
def new_base(cfg, tmp_path):
    """Configuração com a base nova no lugar da atual, a atual em `anteriores/` e os chamados do passado em pasta temporária."""
    refs = tmp_path / "references"
    shutil.copytree(cfg.references_dir, refs, ignore=shutil.ignore_patterns("categorias"))
    folder = refs / "categorias"
    (folder / "anteriores").mkdir(parents=True)
    write_rows(folder / "anteriores" / "2026-12-31.xlsx", export_rows(cfg.catalog))
    write_rows(folder / "catalogo.xlsx", NEW_ROWS)
    data = tmp_path / "data"
    for tid in ("00534519", "00536640", "02000015", "01000068"):
        shutil.copytree(cfg.tickets_dir / tid, data / "tickets" / tid)
        (data / "ground_truth").mkdir(exist_ok=True)
        shutil.copy(cfg.ground_truth_dir / f"{tid}.json", data / "ground_truth")
    out = cfg.with_overrides(
        **{"paths.references": refs, "paths.data": data, "paths.database": tmp_path / "a.db", "paths.output": tmp_path / "output"}
    )
    out = out.model_copy(update={"catalog": load_catalog(folder / "catalogo.xlsx", cfg.catalog)})
    use_catalog(out.catalog)
    yield out
    use_catalog(cfg.catalog)


def test_only_new_names_are_offered_and_old_codes_keep_their_names(cfg, new_base):
    labels = {e.label for e in new_base.catalog.categories if e.enabled}
    assert labels == {LONG, "Revestimentos e acabamentos", "Segurança eletrônica"}
    for kind in ("categories", "symptoms", "locations"):
        for code in cfg.catalog.codes(kind):
            assert new_base.catalog.label(kind, code) == cfg.catalog.label(kind, code)
    codes = new_base.catalog.codes("categories")
    assert len(codes) == len(set(codes)) and all(len(c) <= 60 for c in codes)


def test_name_too_long_is_a_clear_error(cfg, tmp_path):
    write_rows(tmp_path / "catalogo.xlsx", [("SETA", "x" * 201, "Sintoma", "Local")])
    with pytest.raises(CatalogReferenceError, match="200"):
        load_catalog(tmp_path / "catalogo.xlsx", cfg.catalog)


def test_past_tickets_run_as_before_under_the_new_base(new_base):
    ids = sorted(p.name for p in new_base.tickets_dir.iterdir())
    res = BatchRunner(new_base, database=Database(new_base.database_file)).run(ids)
    assert not res.errors and len(res.assessments) == len(ids)
    for a in res.assessments:
        expected = json.loads((new_base.ground_truth_dir / f"{a.ticket_id}.json").read_text(encoding="utf-8"))
        assert a.recommendation.value == expected["recommendation"], a.ticket_id


def test_model_is_told_when_the_ticket_uses_a_former_category(new_base):
    former = CoherenceStage.former_text(Category("electrical"), Symptom("electrical_failure"))
    assert "CADASTRO ANTERIOR" in former and "não é erro de classificação" in former
    current = new_base.catalog.categories
    active = next(e.value for e in current if e.enabled)
    symptom = next(e.value for e in new_base.catalog.symptoms if e.enabled)
    assert CoherenceStage.former_text(Category(active), Symptom(symptom)) == ""


def test_special_cause_is_found_by_the_new_name(new_base):
    code = next(e.value for e in new_base.catalog.symptoms if e.label == "Vandalismo / Depredação")
    assert new_base.rubric.cause_of(code, "") == new_base.rubric.cause_of("vandalismo", "") is not None


def _portal(cfg) -> dict:
    """Versão salva no portal sobre a base atual: um item criado, um renomeado e um apagado."""
    saved = cfg.catalog.model_dump(mode="json")
    saved["categories"].append({"value": "criada_no_portal", "label": "Criada no portal", "enabled": True})
    next(e for e in saved["categories"] if e["value"] == "electrical")["label"] = "Elétrica (portal)"
    gone = saved["locations"].pop()["value"]
    return {**saved, "removed": {"locations": [gone]}, BASE_KEY: catalog_snapshot(cfg.catalog)}


def test_portal_adjustments_survive_a_switch_without_keeping_both_lists(cfg, new_base):
    saved = _portal(cfg)
    after = Catalog.model_validate(merge_catalog(new_base, saved))
    active = set(after.codes("categories", True))
    assert active == {*new_base.catalog.codes("categories", True), "criada_no_portal"}  # a lista antiga saiu
    assert after.label("categories", "electrical") == "Elétrica (portal)"  # o nome dado no portal continua
    assert saved["removed"]["locations"][0] not in after.codes("locations")
    for c in new_base.catalog.codes("categories", True):  # toda categoria nova tem sintoma para escolher
        assert any(s.enabled and s.fits(c) for s in after.symptoms), c


def test_portal_catalog_with_the_same_base_is_kept_as_saved(cfg):
    same = Catalog.model_validate(merge_catalog(cfg, _portal(cfg)))
    assert "electrical" in same.codes("categories", True) and "criada_no_portal" in same.codes("categories", True)


def test_symptom_linked_in_the_portal_follows_the_new_categories(cfg, new_base):
    """O vínculo ajustado no portal cita uma categoria que saiu: o sintoma não pode ficar sem categoria ativa."""
    saved = _portal(cfg)
    mine = next(e for e in saved["symptoms"] if e["value"] in new_base.catalog.codes("symptoms", True))
    mine["categories"] = ["electrical"]
    after = Catalog.model_validate(merge_catalog(new_base, saved))
    links = next(e for e in after.symptoms if e.value == mine["value"]).categories
    assert "electrical" not in links


def test_lot_with_new_and_former_categories_is_imported(cfg, new_base):
    src = cfg.tickets_dir / "00534519" / "attachments"
    quote = next(src.glob("*.xlsx")).read_bytes()
    old = cfg.catalog.label("categories", "electrical"), cfg.catalog.label("symptoms", "electrical_failure")
    header = ["Referência", "Esteira", "Categoria", "Sintoma", "Descrição do problema", "Núm. do ponto", "Data de abertura", "Pasta anexos"]
    rows = [
        header,
        ["N-1", "SETA", LONG, "Falta de energia (total ou parcial)", "Tomadas sem energia", 418, "10/01/2027", "lote/N-1"],
        ["N-2", "SETA", *old, "Tomadas queimadas", 418, "10/09/2026", "lote/N-2"],
        ["N-3", "SETA", "Categoria inventada", "x", "Algo", 418, "11/01/2027", "lote/N-1"],
    ]
    wb = Workbook()
    for r in rows:
        wb.active.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    c = TestClient(create_app(new_base))
    r = c.post("/api/imports", files={"manifest": ("lote.xlsx", buf.getvalue())}, data={"batch": "Base nova"})
    assert r.status_code == 201, r.text
    url = f"/api/imports/{r.json()['token']}"
    paths = ["lote/N-1/orc.xlsx", "lote/N-2/orc.xlsx"]
    c.post(f"{url}/files", files=[("files", (Path(p).name, quote)) for p in paths], data={"paths": paths})
    new, former, unknown = c.post(f"{url}/plan").json()["rows"]
    assert new["ok"] and not any("cadastro anterior" in w for w in new["warnings"])
    assert former["ok"] and any("cadastro anterior" in w for w in former["warnings"])
    assert not unknown["ok"] and "Categoria inventada" in unknown["errors"][0]
    done = c.post(f"{url}/commit").json()
    assert len(done["created"]) == 2
    listed = {t["ticket_id"] for t in c.get("/api/tickets").json()}
    assert set(done["created"]) <= listed
    for tid in done["created"]:  # a tela do chamado abre com a categoria nova e com a antiga
        assert c.get(f"/api/tickets/{tid}").status_code == 200


def test_check_catalog_reads_without_writing(cfg, tmp_path):
    path = tmp_path / "nova.xlsx"
    write_rows(path, NEW_ROWS)
    found = check_catalog(cfg, path)
    assert found.errors == [] and "ATENÇÃO" in found.render()
    assert [p.name for p in tmp_path.iterdir()] == ["nova.xlsx"]
    (tmp_path / "ruim.xlsx").write_bytes(b"nao e planilha")
    assert check_catalog(cfg, tmp_path / "ruim.xlsx").errors and check_catalog(cfg, tmp_path / "falta.xlsx").errors
