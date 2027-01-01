"""BDI por região (data/references/bdi/): o item da LPU fica OK até preço LPU × BDI e NOK acima disso."""

import json

import pytest
from openpyxl import Workbook

from atest.adapters.outbound.bdi_reference import BdiReferenceError, parse_factor, read_agencies, read_rates
from atest.domain import BdiAgency, BdiCheck, BdiRate, Branch, QuoteItem, find_bdi
from atest.quote import QuoteStage
from atest.repository import References, list_tickets, load_ticket, read_ticket_quote
from atest.score import ScoreCalculator

from .test_rules import review

AGENCIES = [
    BdiAgency(branch=Branch(code="6104", name="Recife Boa Viagem"), region="Nordeste"),
    BdiAgency(branch=Branch(name="Ag. Campinas - Cambuí"), region="Sudeste"),
]
RATES = [
    BdiRate(region="Nordeste", workstream="SETA", factor=1.25),
    BdiRate(region="Nordeste", factor=1.20),  # sem esteira: vale para as duas
    BdiRate(region="Sudeste", workstream="SETA", factor=1.10),
]


# ------------------------------------------------------------------ busca do BDI
def test_bdi_by_branch_code_and_workstream():
    bdi = find_bdi(Branch(code="6104"), "SETA", AGENCIES, RATES)
    assert (bdi.found, bdi.factor, bdi.region) == (True, 1.25, "Nordeste")


def test_row_without_workstream_is_the_fallback():
    assert find_bdi(Branch(code="6104"), "SISR", AGENCIES, RATES).factor == 1.20


def test_bdi_by_branch_name_when_the_ticket_has_no_code():
    bdi = find_bdi(Branch(name="Itaú Ag. Campinas Cambuí"), "SETA", AGENCIES, RATES)
    assert (bdi.found, bdi.factor) == (True, 1.10)


def test_unknown_agency_or_region_without_rate_means_plain_lpu():
    bdi = find_bdi(Branch(code="0001", name="Ag. Inexistente"), "SETA", AGENCIES, RATES)
    assert (bdi.found, bdi.factor) == (False, 1.0) and "sem região" in bdi.note
    bdi = find_bdi(Branch(name="Ag. Campinas - Cambuí"), "SISR", AGENCIES, RATES)  # Sudeste só tem SETA
    assert (bdi.found, bdi.factor, bdi.region) == (False, 1.0, "Sudeste") and "SISR" in bdi.note


@pytest.mark.parametrize(("text", "factor"), [("1,25", 1.25), ("1.25", 1.25), ("125%", 1.25), ("1", 1.0)])
def test_parse_factor(text, factor):
    assert parse_factor(text) == pytest.approx(factor)


@pytest.mark.parametrize("text", ["0,25", "25%", "abc", ""])
def test_parse_factor_refuses_discount_or_text(text):
    with pytest.raises(ValueError):
        parse_factor(text)


# ------------------------------------------------------------------ planilhas
def test_sheets_in_csv_with_portuguese_headers(cfg, tmp_path):
    folder = tmp_path / "bdi"
    folder.mkdir()
    (tmp_path / "agencias").mkdir()
    (folder / "bdi.csv").write_text("Região;Esteira;BDI\nNordeste;SETA;1,25\nNordeste;;125%\n", encoding="utf-8")
    (tmp_path / "agencias" / "base_agencias.csv").write_text(
        "Ponto;;Localização;;\ncd_ponto;Nome do Ponto;Município;UF;Região\n6104;Recife Boa Viagem;Recife;PE;Nordeste\n",
        encoding="utf-8",
    )
    ref = References(cfg.with_overrides(**{"paths.references": tmp_path}))
    assert ref.bdi(Branch(code="6104"), "SETA").factor == 1.25
    assert ref.bdi(Branch(name="Recife Boa Viagem"), "SISR").factor == 1.25


def test_sheet_errors_name_the_row(tmp_path):
    bad = tmp_path / "bdi.csv"
    bad.write_text("regiao;esteira;bdi\nSul;SETA;1,15\nSul;SETA;1,20\n", encoding="utf-8")
    with pytest.raises(BdiReferenceError, match="linha 3"):
        read_rates(bad)
    bad.write_text("regiao;esteira;bdi\nSul;OUTRA;1,15\n", encoding="utf-8")
    with pytest.raises(BdiReferenceError, match="esteira"):
        read_rates(bad)
    bad.write_text("regiao;bdi\nSul;0,15\n", encoding="utf-8")
    with pytest.raises(BdiReferenceError, match="abaixo de 1"):
        read_rates(bad)
    agencies = tmp_path / "base_agencias.csv"
    agencies.write_text("Ponto;\ncd_ponto;nome do ponto\n0418;Ag. Centro\n", encoding="utf-8")
    with pytest.raises(BdiReferenceError, match=r"faltam as colunas regiao \(veio cd_ponto"):
        read_agencies(agencies)
    agencies.write_text("Ponto;;\ncd_ponto;nome do ponto;região\n0418;Ag. Centro;\n", encoding="utf-8")
    with pytest.raises(BdiReferenceError, match="linha 3"):  # conta os dois cabeçalhos
        read_agencies(agencies)


@pytest.mark.parametrize("groups", [[], [["Ponto", None, None, "Localização", None, "Região"]]])
def test_agencies_base_with_one_or_two_headers(cfg, tmp_path, groups):
    """O cabeçalho das colunas é achado com ou sem o de grupos acima; coluna a mais não atrapalha."""
    folder = tmp_path / "agencias"
    folder.mkdir()
    wb = Workbook()
    for row in [
        *groups,
        ["CD_PONTO", "AGENCIA", "NOME DO PONTO", "MUNICIPIO", "UF", "REGIAO"],
        [418, "outra coluna", "Ag. Centro", "São Paulo", "SP", "Sudeste"],
    ]:
        wb.active.append(row)
    wb.save(folder / "BASE_AGÊNCIAS.xlsx")
    agencies, _ = References(cfg.with_overrides(**{"paths.references": tmp_path})).bdi_table
    assert agencies == [
        BdiAgency(branch=Branch(code="0418", name="Ag. Centro"), city="São Paulo", state="SP", region="Sudeste")
    ]


def test_no_folder_means_no_bdi(cfg, tmp_path):
    bdi = References(cfg.with_overrides(**{"paths.references": tmp_path})).bdi(Branch(code="0418"), "SETA")
    assert (bdi.found, bdi.factor) == (False, 1.0) and bdi.note


def test_every_agency_of_the_datasets_has_a_bdi(cfg, ref):
    """Toda agência dos chamados de exemplo está em agencias/base_agencias.xlsx e a região tem BDI nas duas esteiras."""
    missing = set()
    for folder in list_tickets(cfg.tickets_dir):
        t = json.loads((folder / "ticket.json").read_text(encoding="utf-8"))
        bdi = ref.bdi(Branch.model_validate(t["branch"]), t["workstream"])
        if not bdi.found:
            missing.add(bdi.note)
    assert not missing


# ------------------------------------------------------------------ preço × LPU × BDI
NORDESTE = BdiCheck(found=True, factor=1.25, region="Nordeste", workstream="SETA")


def _flag(cfg, ref, unit_value: float, bdi: BdiCheck | None, lpu: bool = True, similar: str = "NO_REFERENCE"):
    ch = load_ticket(cfg.tickets_dir / "04159084")  # SETA; DRY-001 (parede de drywall) custa R$ 145,00/m² na LPU
    item = QuoteItem(n=1, description="Parede de drywall", unit="m²", lpu=lpu, quantity=10,
                     unit_value=unit_value, total_value=10 * unit_value)
    q = read_ticket_quote(ch).model_copy(update={"items": [item]})
    conf = review(q, {1: "DRY-001" if lpu else "NO_REFERENCE"}, {1: {"similar": similar}})
    return QuoteStage(cfg, ref, ScoreCalculator(ref.rubric)).flag(ch, q, conf, bdi)


def test_price_up_to_lpu_times_bdi_is_ok(cfg, ref):
    items, findings, _ = _flag(cfg, ref, 181.25, NORDESTE)  # 145 × 1,25
    assert not [f for f in findings if f.kind == "price_above_reference"]
    i = items[0]
    assert (i.lpu_price, i.bdi, i.reference_price, i.amount_at_issue) == (145.0, 1.25, 181.25, 0.0)


def test_price_above_lpu_times_bdi_is_nok_on_the_excess(cfg, ref):
    items, findings, _ = _flag(cfg, ref, 190.0, NORDESTE)
    f = next(f for f in findings if f.kind == "price_above_reference")
    assert f.amount_at_issue == 87.5  # (190 − 181,25) × 10 m²
    assert "LPU R$ 145,00 × BDI Nordeste 1,25" in f.evidence
    assert items[0].amount_at_issue == 87.5


def test_without_bdi_any_price_above_lpu_is_nok(cfg, ref):
    plain = BdiCheck(workstream="SETA", note="Agência X sem região na tabela de BDI")
    items, findings, notes = _flag(cfg, ref, 146.0, plain)  # a tolerância da régua não vale para a LPU
    assert [f.amount_at_issue for f in findings if f.kind == "price_above_reference"] == [10.0]
    assert items[0].reference_price == 145.0 and plain.note in notes


def test_similar_of_non_lpu_item_also_uses_the_bdi(cfg, ref):
    _, findings, _ = _flag(cfg, ref, 181.25, NORDESTE, lpu=False, similar="DRY-001")
    f = next(f for f in findings if f.kind == "similar_lpu_item")
    assert f.amount_at_issue == 0 and "dentro do preço do similar" in f.evidence
    _, findings, _ = _flag(cfg, ref, 190.0, NORDESTE, lpu=False, similar="DRY-001")
    assert next(f for f in findings if f.kind == "similar_lpu_item").amount_at_issue == 87.5
