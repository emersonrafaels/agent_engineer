"""Roda o backtest no conjunto de 3 agências ao longo de 2026 (0500xxxx) e resume o resultado no terminal.

Os chamados ficam em data/backtest/, fora da base do painel. Usa a mesma API, sem subir o servidor. A rodada fica no banco e
aparece em Validação › Backtest, mas lá sai sem os dados dos chamados: o relatório completo é o exportado em output/backtests/.
Se o painel estiver aberto, rode por ele: os dois gravariam no mesmo banco, e este script marcaria como interrompida uma
execução em andamento lá.

    python examples/backtest_2026.py                       # simulado: responde pelo gabarito; não mede o modelo
    python examples/backtest_2026.py --noise 0.15          # simulado com erros artificiais
    python examples/backtest_2026.py --mode api            # modelo real (cobrado pelo provedor)
    python examples/backtest_2026.py --compare <run_id>    # compara com outra rodada
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from atest.adapters.inbound.http.app import create_app  # noqa: E402
from atest.adapters.outbound.config_loader import load_settings  # noqa: E402

DATASET = "backtest"


def ticket_ids(tickets_dir: Path) -> list[str]:
    files = sorted(tickets_dir.glob("05*/ticket.json"))
    return [f.parent.name for f in files if json.loads(f.read_text(encoding="utf-8"))["dataset"] == DATASET]


def run(client: TestClient, ids: list[str], a: argparse.Namespace) -> str:
    """Dispara a rodada e espera terminar; devolve o id."""
    label = f"Backtest 2026 · {a.mode}" + (f" · ruído {a.noise:.0%}" if a.noise else "")
    r = client.post("/api/runs", json={
        "tickets": ids, "mode": a.mode, "label": label, "simulated_noise": a.noise, "refresh": a.refresh,
        "backtest": {"chronological": True, "same_day_parallel": True, "universe": "selection", "point_in_time": True},
    })  # fmt: skip
    if r.status_code != 200:
        raise SystemExit(f"Não foi possível iniciar: {r.text}")
    run_id, seen = r.json()["id"], -1
    while True:
        e = client.get(f"/api/runs/{run_id}?light=true").json()
        finished = sum(t["status"] in ("done", "error") for t in e["tickets"].values())
        if finished != seen and (finished % 6 == 0 or a.mode == "api"):
            print(f"  {finished}/{len(ids)} chamados", flush=True)
        seen = finished
        if e["status"] != "running":
            return run_id
        time.sleep(0.5)


def agreement(name: str, g: dict) -> str:
    kappa = "—" if g["kappa"] is None else f"{g['kappa']:.2f}"
    return (f"{name}: {g['exact']}/{g['n']} iguais (kappa {kappa}); segue/para em {g['direction']}/{g['n']}; "
            f"paradas a mais {g['extra_stops']}, a menos {g['missed_stops']}")  # fmt: skip


def show(rep: dict) -> None:
    print(f"\nRodada {rep['run_id']}: {rep['done']}/{rep['n']} analisados, {rep['errors']} erro(s), "
          f"custo R$ {rep['cost_brl']:.2f}, período {rep['period'][0]} a {rep['period'][1]}")  # fmt: skip
    print(agreement("Gabarito", rep["ground_truth"]))
    print(agreement("Decisão real", rep["actual_decision"]))
    print(f"Duplicados apontados: {rep['duplicates_flagged']} · fotos reaproveitadas: {rep['reused_photos']} · "
          f"orçado R$ {rep['quoted_total']:,.2f} · em questão R$ {rep['amount_at_issue_total']:,.2f}")  # fmt: skip
    groups = defaultdict(list)
    for r in rep["rows"]:
        groups[r["branch"].split(" (")[0]].append(r)
    print(f"\n{'Agência':32}{'n':>3}{'= gab.':>8}{'= real':>8}{'param':>7}{'score':>7}")
    for branch, rows in sorted(groups.items()):
        done = [r for r in rows if r["recommendation"]]
        scores = [r["score"] for r in done if r["score"] is not None]
        stops = sum(r["recommendation"] not in ("approve", "approve_with_caveats") for r in done)
        print(f"{branch:32}{len(rows):>3}{sum(r['recommendation'] == r['expected'] for r in done):>8}"
              f"{sum(r['recommendation'] == r['actual'] for r in done):>8}{stops:>7}"
              f"{sum(scores) / len(scores) if scores else 0:>7.1f}")  # fmt: skip
    print("\nPor mês: " + " · ".join(f"{m['month'][5:]}: {m['n']} ({m['stops']} param)" for m in rep["months"]))
    for title, field in (("gabarito", "expected"), ("decisão real", "actual")):
        diff = [r for r in rep["rows"] if r["recommendation"] and r["recommendation"] != r[field]]
        print(f"\nDiferentes da referência ({title}): {len(diff)}")
        for r in diff:
            print(f"  {r['ticket_id']}  {r['opened_at']}  {r['branch'].split(' (')[0]:30}  {r[field]} → {r['recommendation']}")
    for r in rep["rows"]:
        if r["status"] != "done":
            print(f"  SEM PARECER {r['ticket_id']}: {r['error']}")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=["simulated", "api"], default="simulated")
    ap.add_argument("--noise", type=float, default=0.0, help="só no simulado: chance (0 a 1) de cada decisão sair errada")
    ap.add_argument("--refresh", action="store_true", help="modo API: ignora o cache e chama o modelo de novo")
    ap.add_argument("--compare", metavar="RUN_ID", help="compara com uma rodada anterior")
    a = ap.parse_args()
    cfg = load_settings().with_overrides(**{"panel.simulated_delay_s": 0.0, "observability.console_level": "WARNING"})
    cfg = cfg.with_overrides(**{"paths.data": cfg.data_dir / DATASET, "paths.references": cfg.references_dir})
    ids = ticket_ids(cfg.tickets_dir)
    if not ids:
        raise SystemExit("Sem chamados: rode python generator/build_backtest_dataset.py")
    client = TestClient(create_app(cfg))
    run_id = run(client, ids, a)
    rep = client.get(f"/api/runs/{run_id}/backtest").json()
    show(rep)
    if a.compare:
        c = client.get(f"/api/runs/{run_id}/backtest/compare/{a.compare}").json()
        print(f"\nComparada com {a.compare}: mesma recomendação em {c['same_recommendation']}/{c['n_common']}, "
              f"mesma direção em {c['same_direction']}/{c['n_common']}, "
              f"diferença média do score {c['score_abs_delta_mean']} ponto(s)")  # fmt: skip
    out = cfg.output_dir / "backtests"
    out.mkdir(parents=True, exist_ok=True)
    for fmt in ("xlsx", "json"):
        r = client.get(f"/api/runs/{run_id}/backtest/export", params={"format": fmt, "compare": a.compare})
        path = out / f"backtest_2026_{run_id}.{fmt}"
        path.write_bytes(r.raise_for_status().content)
        print("exportado →", path)


if __name__ == "__main__":
    main()
