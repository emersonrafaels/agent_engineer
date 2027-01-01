"""Conjunto do backtest (data/backtest, 0500xxxx): 3 agências ao longo de 2026, com história coerente e resultado igual ao gabarito."""

from __future__ import annotations

from collections import Counter

import pytest

from atest.adapters.outbound.ticket_import import BatchImporter, FileResolver, TicketWriter, read_manifest
from atest.application.backtest import BacktestOptions, BacktestReporter
from atest.application.batch import BatchRunner
from atest.bootstrap import ComponentFactory
from atest.repository import list_tickets, load_ground_truth, load_ticket


@pytest.fixture(scope="module")
def base_cfg(cfg):
    return cfg


@pytest.fixture(scope="module")
def cfg(base_cfg):
    """Chamados e gabaritos de data/backtest, com as referências (LPU, BDI, agências) da base."""
    return base_cfg.with_overrides(
        **{"paths.data": base_cfg.data_dir / "backtest", "paths.references": base_cfg.references_dir}
    )


@pytest.fixture(scope="module")
def tickets(cfg):
    return [t for p in list_tickets(cfg.tickets_dir) if p.name.startswith("05") for t in [load_ticket(p).data]]


def test_three_agencies_through_2026(tickets):
    assert sorted(Counter(t.branch.code for t in tickets).values()) == [12, 12, 12]
    openings = [t.dates.opening for t in tickets]
    assert openings == sorted(openings) and {d.month for d in openings} == set(range(1, 13))
    for t in tickets:
        assert t.dates.opening < t.dates.supplier_submission < t.dates.closing
        assert t.dates.opening.year == t.dates.closing.year == 2026
        assert t.status == "closed" and t.actual_decision and t.dataset == "backtest"


def test_batch_sheet_is_ready_to_import(cfg, tickets):
    """lote.xlsx entra no cadastro em lote sem nenhum erro, com os mesmos dados dos chamados."""
    rows, unknown = read_manifest(cfg.data_dir / "lote.xlsx")
    report, planned = BatchImporter(TicketWriter(cfg, cfg.catalog)).plan(rows, FileResolver(base_dir=cfg.data_dir), "t")
    assert not unknown and [r.errors for r in report.rows if not r.ok] == [] and len(planned) == 36
    for t, r, p in zip(tickets, report.rows, planned, strict=True):
        assert (r.ref, r.opened_on, r.closed_on) == (t.external_ref, t.dates.opening, t.dates.closing)
        assert r.actual_decision == t.actual_decision and len(p.attachments) + 1 == len(t.attachments)
        assert (p.form.moment, p.form.maintenance_type) == (t.moment, t.maintenance_type)


def test_backtest_matches_ground_truth_and_finds_the_planted_story(cfg, tickets):
    ids = [t.ticket_id for t in tickets]
    options = BacktestOptions(universe="selection")
    orchestrator = ComponentFactory(cfg).orchestrator(scope=options.scope(ids))
    result = BatchRunner(cfg, orchestrator).run(ids, chronological=True)
    assert not result.errors
    rep = BacktestReporter(cfg.tickets_dir, cfg.ground_truth_dir).build("t", ids, result.assessments, options=options)
    rows = {r.ticket_id: r for r in rep.rows}
    assert rep.ground_truth.exact == rep.n == 36
    assert not [r.ticket_id for r in rep.rows if r.missed_findings or r.extra_findings]
    assert {k: r.duplicates for k, r in rows.items() if r.duplicates} == {
        "05000010": ["05000007"], "05000024": ["05000022"], "05000028": ["05000026"],
    }  # fmt: skip
    # mesmo problema em outro ambiente: comparado com o 05000011, mas não é duplicado
    near = next(x for x in result.assessments if x.ticket_id == "05000014")
    assert {t.ticket_id: t.flagged for t in near.related.tickets}["05000011"] is False
    assert {k for k, r in rows.items() if r.reused_photo} == {"05000030", "05000031"}
    assert rep.actual_decision.n - rep.actual_decision.exact == 5
    by_id = {t.ticket_id: t for t in tickets}
    for tid, (original,) in ((k, r.duplicates) for k, r in rows.items() if r.duplicates):
        assert by_id[original].dates.closing > by_id[tid].dates.opening  # o original seguia aberto
        assert load_ground_truth(cfg.ground_truth_dir, tid).recommendation == "detailed_review"
