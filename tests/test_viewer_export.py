"""Versão de leitura (viewer/atest-viewer.html): pacote de dados, HTML com os dados embutidos, rota da API e comando."""

import json
import os
import re
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient

from atest.adapters.inbound import cli
from atest.adapters.inbound.http.app import create_app
from atest.adapters.inbound.http.deps import build_deps
from atest.adapters.inbound.viewer_export import DATA_MARK, FORMAT, TEMPLATE, build_bundle, export_files, render_html
from atest.batch import BatchRunner
from atest.database import Database

DATA_RE = re.compile(r'<script id="atest-data" type="application/json">(.*?)</script>', re.S)
INJECTION = "</script><script>alert('x')</script><!-- fim"


@pytest.fixture(scope="module")
def viewer_cfg(cfg, demo, tmp_path_factory):
    """Banco próprio com dois chamados do deck analisados (um deles duas vezes) e um texto que tenta fechar o <script>."""
    tmp = tmp_path_factory.mktemp("viewer")
    vcfg = cfg.with_overrides(**{"paths.database": tmp / "viewer.db"})
    database = Database(vcfg.database_file)
    with_photos = [t for t in demo if any((vcfg.tickets_dir / t / "attachments").glob("*.jpg"))][:2]
    first = BatchRunner(vcfg, database=database).run(with_photos)
    second = BatchRunner(vcfg, database=database).run(with_photos[:1])
    # texto do modelo com marcação: não pode sair do bloco de dados nem virar código na página
    pid = second.assessments[0].record_id
    raw = json.loads(database._rows("SELECT json FROM assessments WHERE id=?", (pid,))[0]["json"])
    raw["summary"] = INJECTION
    with database._transaction() as c:
        c.execute("UPDATE assessments SET json=? WHERE id=?", (json.dumps(raw), pid))
    return {"cfg": vcfg, "tickets": with_photos, "first": first.run_id, "second": second.run_id, "rerun": with_photos[0], "pid": pid}


def test_bundle_has_last_assessment_of_each_ticket_with_photos(viewer_cfg):
    b = build_bundle(build_deps(viewer_cfg["cfg"]))
    assert b["format"] == FORMAT
    assert sorted(t["ticket_id"] for t in b["tickets"]) == sorted(viewer_cfg["tickets"])
    assert all(len(v) == 1 for v in b["assessments"].values())
    # o chamado analisado duas vezes vem com o parecer mais novo
    assert b["assessments"][viewer_cfg["rerun"]][0]["record_id"] == viewer_cfg["pid"]
    assert {r["id"] for r in b["runs"]} == {viewer_cfg["first"], viewer_cfg["second"]}
    assert b["media"] and all(v.startswith("data:image/jpeg;base64,") for v in b["media"].values())
    assert all(k.split("/", 1)[0] in b["assessments"] for k in b["media"])
    # chamado como na aba Entrada, sem as URLs da API (a página não tem servidor)
    t = b["tickets"][0]
    assert {"scope", "quote", "attachments", "dates"} <= t.keys()
    assert all("url" not in a for a in t["attachments"])
    assert set(b["feedbacks"]) == {str(v[0]["record_id"]) for v in b["assessments"].values()}


def test_bundle_options_versions_runs_and_photos(viewer_cfg):
    deps = build_deps(viewer_cfg["cfg"])
    every = build_bundle(deps, all_versions=True, photos=False)
    assert len(every["assessments"][viewer_cfg["rerun"]]) == 2
    assert every["media"] == {}
    only_first = build_bundle(deps, runs=[viewer_cfg["first"]], photos=False)
    assert all(v[0]["run_id"] == viewer_cfg["first"] for v in only_first["assessments"].values())
    assert len(only_first["tickets"]) == 2
    assert build_bundle(deps, runs=["nao-existe"], photos=False)["tickets"] == []


def test_bundle_brings_related_tickets_for_the_compare_modal(viewer_cfg, demo):
    """O chamado duplicado ou relacionado que ficou fora do export vem em `others`, com fotos, para o modal de comparação."""
    deps = build_deps(viewer_cfg["cfg"])
    outside = next(t for t in demo if t not in viewer_cfg["tickets"])
    rid = viewer_cfg["pid"]
    raw = json.loads(deps.database._rows("SELECT json FROM assessments WHERE id=?", (rid,))[0]["json"])
    base = {"source": "tickets", "opening": "2026-01-02", "status": "open", "is_open": True}
    raw["related"] = {
        "window_days": 90,
        "include_still_open": True,
        "min_probability": 70,
        "show_probability": 40,
        "tickets": [
            {**base, "ticket_id": outside, "flagged": True, "probability": 85},
            {**base, "ticket_id": "999", "probability": 10},
        ],
    }
    with deps.database._transaction() as c:
        c.execute("UPDATE assessments SET json=? WHERE id=?", (json.dumps(raw), rid))
    try:
        b = build_bundle(deps)
        assert list(b["others"]) == [outside]
        assert b["others"][outside]["ticket_id"] == outside
        has_photo = any((viewer_cfg["cfg"].tickets_dir / outside / "attachments").glob("*.jpg"))
        assert any(k.startswith(f"{outside}/") for k in b["media"]) == has_photo
        assert build_bundle(deps, photos=False)["media"] == {}
    finally:
        raw.pop("related")
        with deps.database._transaction() as c:
            c.execute("UPDATE assessments SET json=? WHERE id=?", (json.dumps(raw), rid))


def test_html_embeds_data_safely_and_without_secrets(viewer_cfg):
    cfg = viewer_cfg["cfg"]
    b = build_bundle(build_deps(cfg), photos=False)
    html = render_html(b)
    assert DATA_MARK not in html and "__ATEST_LOGO__" not in html
    # o texto com </script> não fecha o bloco de dados: só os dois <script> da página fecham
    assert html.count("</script>") == 2
    assert INJECTION not in html
    data = json.loads(DATA_RE.search(html).group(1))
    assert data["assessments"][viewer_cfg["rerun"]][0]["summary"] == INJECTION
    # nada da configuração sensível vai para a página
    assert set(data["app"]) == {
        "environment", "version", "rubric_version", "prompts_version", "signature", "main_model", "fast_model",
        "phase", "rubric", "finding_types", "locations", "notice",
    }
    text = json.dumps(data)
    for secret in ("password", "seed_users", "api_key", "secret", "Bearer", json.dumps(str(cfg.database_file))[1:-1]):
        assert secret not in text
    # valores de credenciais do ambiente (se houver) também não
    for key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GOOGLE_API_KEY"):
        value = os.environ.get(key)
        assert not value or value not in text


def test_template_without_data_opens_the_file_picker():
    html = TEMPLATE.read_text(encoding="utf-8")
    assert DATA_MARK in html and "Abrir resultados" in html
    # Resumo × Completo e a decisão salva no navegador, com exportar e importar
    assert all(s in html for s in ("Resumo", "Completo", "localStorage", "Exportar decisões", "Importar decisões", "atest-viewer-decisions/"))
    # sem recursos externos: a página precisa abrir no SharePoint e fora da rede
    assert not re.search(r'(src|href)="https?://', html)


@pytest.mark.skipif(not shutil.which("node"), reason="sem node para conferir a sintaxe do JS")
def test_page_script_is_valid_javascript(tmp_path):
    html = TEMPLATE.read_text(encoding="utf-8")
    script = re.findall(r"<script>\n(.*?)</script>", html, re.S)[-1]
    js = tmp_path / "viewer.js"
    js.write_text(script, encoding="utf-8")
    r = subprocess.run(["node", "--check", str(js)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_route_downloads_each_format(viewer_cfg):
    c = TestClient(create_app(viewer_cfg["cfg"]))
    r = c.get("/api/viewer/export", params={"format": "json", "photos": "false"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/json")
    assert re.search(r'attachment; filename="atest-leitura-\d{8}-\d{4}\.json"', r.headers["content-disposition"])
    assert r.json()["format"] == FORMAT
    for fmt in ("aspx", "html"):
        r = c.get("/api/viewer/export", params={"format": fmt, "photos": "false", "all_versions": "true"})
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
        assert f".{fmt}" in r.headers["content-disposition"]
        assert len(json.loads(DATA_RE.search(r.text).group(1))["assessments"][viewer_cfg["rerun"]]) == 2
    r = c.get("/api/viewer/export", params={"format": "json", "photos": "false", "runs": viewer_cfg["first"]})
    assert {a[0]["run_id"] for a in r.json()["assessments"].values()} == {viewer_cfg["first"]}
    # o detalhe do chamado saiu da rota para as dependências compartilhadas: a rota continua igual
    t = c.get(f"/api/tickets/{viewer_cfg['rerun']}").json()
    assert t["ticket_id"] == viewer_cfg["rerun"] and t["attachments"][0]["url"].startswith("/api/tickets/")


def test_export_files_and_cli(viewer_cfg, tmp_path, monkeypatch, capsys):
    files, info = export_files(viewer_cfg["cfg"], tmp_path / "a", photos=False)
    assert sorted(f.suffix for f in files) == [".aspx", ".html", ".json"]
    assert files[0].read_text(encoding="utf-8") == files[1].read_text(encoding="utf-8")  # o .aspx é o mesmo HTML
    assert info["tickets"] == 2 and info["photos"] == 0

    monkeypatch.setattr(cli, "load_settings", lambda: viewer_cfg["cfg"])
    with pytest.raises(SystemExit) as e:
        cli.main(["--export-viewer", str(tmp_path / "b"), "--all-versions", "--no-photos", "--runs", viewer_cfg["second"]])
    assert e.value.code == 0
    out = capsys.readouterr().out
    assert "1 chamados, 1 pareceres" in out
    assert len(list((tmp_path / "b").iterdir())) == 3


def test_cli_rejects_viewer_options_alone():
    with pytest.raises(SystemExit):
        cli.main(["--no-photos"])
    with pytest.raises(SystemExit):
        cli.main(["--export-viewer", "x", "--port", "8001"])
