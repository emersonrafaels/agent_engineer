"""De-para de colunas do lote: planilha de qualquer layout → campos esperados, com conferência dos valores."""

from __future__ import annotations

import io
import json
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from atest.adapters.inbound.http.app import create_app
from atest.adapters.outbound.import_mapping import Mapping, inspect, mapped_rows, suggest
from atest.adapters.outbound.ticket_import import TicketInputError, parse_ticket_date

# planilha "do cliente": título em cima, nomes próprios, colunas a mais, sem a esteira
HEADER = ["Nº Chamado", "Aberto em", "Dt. Fechamento", "Ponto", "Tipo de serviço", "Defeito", "Relato do problema", "Parecer", "Gestor"]


def _rows(category: str, symptom: str) -> list[list]:
    return [
        ["Chamados 2026"], [], HEADER,
        ["M-1", datetime(2026, 9, 10), "01/10/2026", 418, category, symptom, "Disjuntor desarmando", "Devolvido", "Ana"],
        ["M-2", "ontem", "", 99999, category, symptom, "Tomadas queimadas", "", "Bia"],
        [None, None, None, None, None, None, None, None, "observação solta"],
    ]  # fmt: skip


def _book(sheets: dict[str, list[list]]) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.fixture
def electrical(cfg) -> tuple[str, str]:
    cat = next(e for e in cfg.catalog.categories if e.value == "electrical")
    return cat.label, next(e for e in cfg.catalog.symptoms if e.value == "electrical_failure").label


@pytest.fixture
def client_sheet(tmp_path, electrical) -> Path:
    path = tmp_path / "cliente.xlsx"
    path.write_bytes(_book({"Capa": [["Relatório"], ["feito por X"]], "Base": _rows(*electrical)}))
    return path


def test_suggests_columns_of_an_unknown_layout(cfg, client_sheet):
    mapping, found = suggest(client_sheet, cfg.catalog)
    assert (mapping.sheet, mapping.header_row, found.sheets) == ("Base", 3, ["Capa", "Base"])
    names = {f: HEADER[i] for f, i in mapping.columns.items()}
    assert names == {
        "referencia": "Nº Chamado", "data_abertura": "Aberto em", "data_encerramento": "Dt. Fechamento",
        "agencia_codigo": "Ponto", "categoria": "Tipo de serviço", "sintoma": "Defeito",
        "descricao_problema": "Relato do problema", "decisao_real": "Parecer",
    }  # fmt: skip
    assert found.unknown_columns == ["Gestor"] and found.rows == 2
    assert found.missing == ["Esteira", "Planilha de orçamento (caminho) ou Pasta de anexos (caminho)"]


def test_checks_types_per_field(cfg, client_sheet):
    fields = {f.name: f for f in suggest(client_sheet, cfg.catalog)[1].fields}
    opened, code = fields["data_abertura"], fields["agencia_codigo"]
    assert (opened.filled, opened.invalid) == (2, 1)
    assert (opened.examples[0].line, opened.examples[0].value) == (5, "ontem")
    assert code.invalid == 1 and code.examples[0].reason == "não é um número de 0 a 9999"
    assert fields["categoria"].invalid == 0 and fields["data_encerramento"].filled == 1


def test_manual_mapping_fixed_value_and_shared_column(cfg, client_sheet):
    mapping, _ = suggest(client_sheet, cfg.catalog)
    # o número do chamado também é o nome da pasta de anexos; a esteira é a mesma para todos
    chosen = Mapping(**mapping.model_dump() | {"columns": mapping.columns | {"pasta_anexos": 0}, "fixed": {"esteira": "SETA"}})
    found = inspect(client_sheet, cfg.catalog, chosen)
    by = {f.name: f for f in found.fields}
    assert found.missing == [] and by["pasta_anexos"].match == "manual" and by["categoria"].match == "similar"
    assert by["esteira"].filled == 2 and by["esteira"].invalid == 0
    rows, unknown = mapped_rows(client_sheet, chosen)
    assert [r.text("esteira") for r in rows] == ["SETA", "SETA"] and rows[0].text("pasta_anexos") == "M-1"
    assert unknown == ["Gestor"]

    for bad in ({"columns": {"nao_existe": 0}}, {"columns": {"esteira": 99}}, {"fixed": {"data_abertura": "01/01/2026"}},
                {"columns": {"esteira": 0}, "fixed": {"esteira": "SETA"}}):  # fmt: skip
        with pytest.raises(TicketInputError):
            inspect(client_sheet, cfg.catalog, Mapping(sheet="Base", header_row=3, **bad))


def test_csv_with_title_and_column_found_by_content(cfg, tmp_path, electrical):
    path = tmp_path / "lote.csv"
    path.write_bytes(f"Lista, setembro\nXPTO;Grupo;Agência\nSETA;{electrical[0]};Centro\nSISR;{electrical[0]};Sul\n".encode("cp1252"))
    mapping, found = suggest(path, cfg.catalog, header_row=2)
    assert mapping.columns == {"esteira": 0, "categoria": 1, "agencia_nome": 2}
    assert {f.name: f.match for f in found.fields if f.column is not None} == {
        "esteira": "content", "categoria": "content", "agencia_nome": "exact"}  # fmt: skip
    assert suggest(path, cfg.catalog)[0].header_row == 2


def test_dates_out_of_range_are_refused():
    for v in (418, 12345678000199):  # número do ponto ou CNPJ na coluna de data
        with pytest.raises(ValueError):
            parse_ticket_date(v)


def test_mapping_through_the_api_until_commit(cfg, client_sheet):
    c = TestClient(create_app(cfg))
    r = c.post("/api/imports", files={"manifest": ("vazia.xlsx", _book({"A": [["esteira", "categoria"]]}))})
    assert r.status_code == 422 and "nenhuma linha" in r.json()["detail"]

    start = c.post("/api/imports", files={"manifest": ("cliente.xlsx", client_sheet.read_bytes())}, data={"batch": "Lote de-para"}).json()
    url, columns = f"/api/imports/{start['token']}", {f["name"]: f["column"] for f in start["fields"] if f["column"] is not None}
    # outra aba/cabeçalho: sugere de novo
    again = c.put(f"{url}/mapping", json={"sheet": "Base", "header_row": 3}).json()
    assert again["columns"] == start["columns"]
    assert c.put(f"{url}/mapping", json={"sheet": "Não tem"}).status_code == 422
    found = c.put(f"{url}/mapping", json={"columns": columns | {"pasta_anexos": 0}, "fixed": {"esteira": "SETA"}}).json()
    assert found["missing"] == []

    src = cfg.tickets_dir / "00534519" / "attachments"
    files = {"lote/M-1/orcamento.xlsx": next(src.glob("*.xlsx")), "lote/M-1/a.jpg": next(src.glob("IMG_*.jpg"))}
    c.post(f"{url}/files", files=[("files", (Path(k).name, p.read_bytes())) for k, p in files.items()], data={"paths": list(files)})
    good, bad = c.post(f"{url}/plan").json()["rows"]
    assert good["ok"] and good["n_photos"] == 1 and good["opened_on"] == "2026-09-10"
    # a linha ruim mostra os problemas dos dados e o do arquivo de uma vez
    assert not bad["ok"] and "ontem" in bad["errors"][0] and "99999" in bad["errors"][0] and "M-2" in bad["errors"][1]
    try:
        done = c.post(f"{url}/commit").json()
        t = json.loads((cfg.tickets_dir / done["created"][0] / "ticket.json").read_text(encoding="utf-8"))
        assert len(done["created"]) == 1 and t["workstream"] == "SETA" and t["import_batch"] == "Lote de-para"
        assert t["actual_decision"] == "return_to_supplier" and t["branch"]["code"] == "0418"
    finally:
        for f in cfg.tickets_dir.glob(f"{cfg.paths.upload_id_prefix}*/ticket.json"):
            if json.loads(f.read_text(encoding="utf-8")).get("import_batch") == "Lote de-para":
                c.delete(f"/api/tickets/{f.parent.name}")
