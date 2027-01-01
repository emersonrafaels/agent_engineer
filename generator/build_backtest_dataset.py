"""Gera o conjunto BACKTEST: 3 agências com 12 chamados cada, ao longo de 2026, já encerrados e com decisão real.

Os outros conjuntos sorteiam agência e data; aqui cada chamado é fixo (`PLAN`), para o backtest ter uma história no
tempo: problemas que voltam, chamados duplicados com o original ainda aberto, foto reaproveitada meses depois e um
"quase duplicado" (mesmo problema em outro ambiente) que NÃO deve ser apontado.

Fica em data/backtest/ (tickets/ e ground_truth/), fora da base do painel. `lote.xlsx`, na mesma pasta, traz uma linha por
chamado para cadastrar o lote em Validação › Backtest › Cadastrar lote (pasta do lote: data/backtest).

Ids 0500xxxx em ordem de abertura, `dataset = "backtest"` e o lote `BATCH`. Tudo é
FICTÍCIO: agências, valores, encerramentos e a decisão real, que é o gabarito com 5 divergências plantadas (`human`).
Mecânica dos chamados e do gabarito: a de build_validation_dataset.py.

Fotos: recortes variados da biblioteca data/real_photos_itau (fora do git), que pode se repetir entre chamados; sem
foto da cena, o desenho. No fim (ou só com --check), confere que apenas as fotos plantadas parecem reaproveitadas.

    python generator/build_backtest_dataset.py            # gera e confere
    python generator/build_backtest_dataset.py --check    # só confere
    python generator/build_backtest_dataset.py --sheet    # só refaz a planilha do lote
    python examples/backtest_2026.py                      # roda o backtest
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from pathlib import Path

import numpy as np
from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_demo_dataset  # noqa: E402
import build_validation_dataset  # noqa: E402
import real_photos  # noqa: E402
from build_itau_dataset import _rmtree  # noqa: E402
from build_validation_dataset import CFG as BASE_CFG  # noqa: E402
from build_validation_dataset import MODELS, ValidationGenerator  # noqa: E402
from imaging import HashCache  # noqa: E402
from rescore_ground_truth import amount_at_issue, bdi_factor, rescore  # noqa: E402

from atest.adapters.outbound.ticket_import import TEMPLATE_COLUMNS  # noqa: E402
from atest.domain import Branch, Moment  # noqa: E402
from atest.repository import References, list_tickets, load_ticket  # noqa: E402
from atest.score import ScoreCalculator  # noqa: E402

ROOT = BASE_CFG.data_dir / "backtest"
# mesmas referências (LPU, BDI, agências), com os chamados e gabaritos deste conjunto
CFG = BASE_CFG.with_overrides(**{"paths.data": ROOT, "paths.references": BASE_CFG.references_dir})
SHEET = ROOT / "lote.xlsx"
PREFIX, DATASET, BATCH = "0500", "backtest", "Backtest 2026 - 3 agências"
SP, POA, SSA = (
    ("0731", "Ag. Vila Prudente"),
    ("2468", "Porto Alegre Moinhos de Vento"),
    ("5310", "Salvador Pituba"),
)
DUPLICATE = "possible_duplicate_ticket"
PRICE_RANGE = (1.2, 1.6)  # × o preço LPU com o BDI da região


@dataclass
class Planned:
    """Um chamado do calendário."""

    opening: date
    branch: tuple[str, str]
    service: str  # nome do modelo de serviço (MODELS)
    env: str
    q: int
    defects: list[str] = field(default_factory=list)
    duplicate_of: date | None = None  # abertura do original, na mesma agência
    closing: date | None = None  # None = poucos dias depois do envio do fornecedor
    scope: str = ""  # texto próprio (o duplicado descreve o mesmo problema com outras palavras)
    human: str = ""  # decisão real diferente do gabarito


def _d(day: int, month: int) -> date:
    return date(2026, month, day)


PLAN = sorted(
    [
        # ---- São Paulo (Sudeste)
        Planned(_d(14, 1), SP, "camera", "autoatendimento", 1),
        Planned(_d(10, 2), SP, "lamps", "corredor", 8, ["quantity"], human="approve"),
        Planned(_d(5, 3), SP, "infiltration", "copa", 5, closing=_d(10, 4)),
        Planned(
            _d(23, 3), SP, "infiltration", "copa", 5, duplicate_of=_d(5, 3), human="approve",
            scope="Forro de gesso da copa manchado e com mofo por causa de infiltração. Resolver o vazamento de água "
            "e refazer o forro, cerca de {q} m².",
        ),
        Planned(_d(16, 4), SP, "hvac", "backoffice", 3),
        Planned(_d(19, 5), SP, "outlets", "salão de atendimento", 6, ["price"]),
        Planned(_d(11, 6), SP, "preventive", "agência inteira", 8),
        Planned(_d(8, 7), SP, "camera", "estacionamento", 1, ["no_after"], human="return_to_supplier"),
        Planned(_d(12, 8), SP, "painting", "backoffice", 90),
        Planned(_d(17, 9), SP, "door", "tesouraria", 1, ["out_of_scope"]),
        Planned(_d(14, 10), SP, "painting", "salão de atendimento", 120, ["reused"]),
        Planned(_d(3, 12), SP, "preventive", "agência inteira", 8, ["spreadsheet"]),
        # ---- Porto Alegre (Sul)
        Planned(_d(22, 1), POA, "hvac", "salão de atendimento", 4),
        Planned(_d(18, 2), POA, "sensor", "backoffice", 1),
        Planned(_d(12, 3), POA, "sink", "copa", 2, ["out_of_scope", "price"]),
        Planned(_d(8, 4), POA, "outlets", "backoffice", 4),
        # mesmo problema, outro ambiente, 20 dias depois: parecido, mas não é duplicado
        Planned(_d(28, 4), POA, "outlets", "salão de atendimento", 7),
        Planned(_d(2, 6), POA, "camera", "corredor", 1, ["replacement"]),
        Planned(_d(1, 7), POA, "infiltration", "backoffice", 4, ["does_not_match"]),
        Planned(_d(22, 7), POA, "lamps", "backoffice", 6, human="return_to_supplier"),
        Planned(_d(19, 8), POA, "sensor", "tesouraria", 1, ["checklist"], closing=_d(25, 9)),
        Planned(
            _d(10, 9), POA, "sensor", "tesouraria", 1, duplicate_of=_d(19, 8),
            scope="Alarme da tesouraria dispara sozinho por causa do sensor de presença. Trocar o sensor IVP e testar a zona.",
        ),
        Planned(_d(21, 10), POA, "hvac", "backoffice", 4, ["duplicate"]),
        Planned(_d(24, 11), POA, "painting", "backoffice", 70, ["vague"]),
        # ---- Salvador (Nordeste)
        Planned(_d(8, 1), SSA, "painting", "salão de atendimento", 110),
        Planned(_d(5, 2), SSA, "sink", "cozinha dos funcionários", 2),
        Planned(_d(18, 3), SSA, "lamps", "backoffice", 10),
        Planned(_d(14, 4), SSA, "door", "backoffice", 1, ["date_before"]),
        Planned(_d(12, 5), SSA, "infiltration", "copa", 6, ["price", "quantity"]),
        Planned(_d(17, 6), SSA, "hvac", "salão de atendimento", 5, ["no_before"], human="return_to_supplier"),
        Planned(_d(14, 7), SSA, "outlets", "backoffice", 5, closing=_d(7, 8)),
        Planned(
            _d(27, 7), SSA, "outlets", "backoffice", 5, duplicate_of=_d(14, 7),
            scope="Tomadas do backoffice com defeito, uma delas queimada. Trocar {q} tomadas.",
        ),
        Planned(_d(26, 8), SSA, "camera", "autoatendimento", 1),
        Planned(_d(30, 9), SSA, "sensor", "backoffice", 1, ["reused"]),
        Planned(_d(5, 11), SSA, "preventive", "agência inteira", 6),
        Planned(_d(9, 12), SSA, "lamps", "corredor", 9, ["out_of_scope", "price", "does_not_match"]),
    ],
    key=lambda p: p.opening,
)  # fmt: skip


def ticket_id(p: Planned) -> str:
    return f"{PREFIX}{PLAN.index(p) + 1:04d}"


def _library_photo(name, kw, seed, size):
    """Foto da biblioteca sem registrar uso (ela já está toda usada); a unicidade vem do recorte (`unique_photo`)."""
    return None if name in real_photos.ALWAYS_DRAWN else real_photos.background(name, kw, seed, size)


def clean() -> None:
    for p in (ROOT / "tickets").glob(f"{PREFIX}*"):
        _rmtree(p)
    for p in (ROOT / "ground_truth").glob(f"{PREFIX}*.json"):
        p.unlink()


def build() -> list[dict]:
    refs = References(CFG)
    for code, name in (SP, POA, SSA):  # sem a agência na base, o gabarito sairia sem o BDI da região
        if not refs.bdi(Branch(code=code, name=name), "SETA").found:
            raise SystemExit(f"Agência {code} {name} sem BDI: inclua em data/references/agencias/base_agencias.xlsx")
    build_validation_dataset.ROOT = ROOT  # onde o gerador grava os chamados e os gabaritos
    (ROOT / "ground_truth").mkdir(parents=True, exist_ok=True)
    real_photos.use_profile("itau", mode="fallback")
    build_demo_dataset.real_photo = _library_photo
    clean()
    templates = {m.name: m for m in MODELS}
    # o Beta tem contrato publicado de CFTV: os itens da câmera já estariam cobertos, e o gabarito não prevê contrato
    templates["camera"] = replace(templates["camera"], supplier="Lambda")
    scorer = ScoreCalculator(CFG.rubric)
    g = ValidationGenerator(1, prefix=PREFIX, dataset=DATASET, realistic=True)
    g.hashes = [(tid, h) for (tid, _), (h, _) in photo_hashes().items()]  # como index_existing(), com cache
    out = []
    for p in PLAN:
        tid, base = ticket_id(p), templates[p.service]
        m = replace(base, environments=[p.env], q=(p.q, p.q), scope=p.scope or base.scope)
        g.branches = [p.branch]
        bdi = refs.bdi(Branch(code=p.branch[0], name=p.branch[1]), m.workstream).factor
        g.price_range = (PRICE_RANGE[0] * bdi, PRICE_RANGE[1] * bdi)
        g.one_ticket(tid, m, 1, p.opening, defects=p.defects)
        out.append(finish(p, tid, scorer, refs))
        print(f"  {tid}  {p.opening:%d/%m}  {p.branch[1]:30} {p.service:13} {out[-1]['recommendation']}", flush=True)
    return out


def finish(p: Planned, tid: str, scorer: ScoreCalculator, refs: References) -> dict:
    """Completa o chamado (encerramento, lote, decisão real) e o gabarito (duplicidade e valor com o BDI da região)."""
    gt_path = ROOT / "ground_truth" / f"{tid}.json"
    gt = json.loads(gt_path.read_text(encoding="utf-8"))
    if p.duplicate_of:
        gt["findings"] = sorted({*gt["findings"], DUPLICATE})
    gt.pop("amount_at_issue")  # o gerador usa a LPU pura; aqui vale LPU × BDI
    gt["amount_at_issue"] = amount_at_issue(gt, CFG.rubric, bdi_factor(gt, refs))
    gt = rescore(gt, scorer, refs)
    gt_path.write_text(json.dumps(gt, ensure_ascii=False, indent=2), encoding="utf-8")

    path = ROOT / "tickets" / tid / "ticket.json"
    t = json.loads(path.read_text(encoding="utf-8"))
    submitted = date.fromisoformat(t["dates"]["supplier_submission"])
    closing = p.closing or submitted + timedelta(days=random.Random(int(tid)).randint(3, 9))
    t["dates"]["closing"] = closing.isoformat()
    t |= {
        "status": "closed",
        "import_batch": BATCH,
        "external_ref": f"BT26-{p.branch[0]}-{p.opening:%m%d}",
        "actual_decision": p.human or gt["recommendation"],
    }
    path.write_text(json.dumps(t, ensure_ascii=False, indent=2), encoding="utf-8")
    return gt


# categoria do chamado gerado → categoria ativa no cadastro (só as que foram desativadas)
CATEGORIES = {"painting": "Civil", "waterproofing": "Civil", "metalwork": "Civil", "cctv_and_alarm": "Cftv"}
# local do chamado gerado → local ativo no cadastro, por esteira (o cadastro separa menos ambientes)
LOCATIONS = {
    "SETA": {
        "backoffice": "Área interna - backoffice", "copa": "Área interna - backoffice", "corredor": "Área interna - backoffice",
        "cozinha dos funcionários": "Área interna - backoffice", "salão de atendimento": "Área interna - Público",
        "tesouraria": "Área interna - backoffice", "agência inteira": "Área interna - Toda agência",
    },
    "SISR": {
        "backoffice": "Sem partição", "corredor": "Sem partição", "autoatendimento": "Área de clientes 30h", "agência inteira": "Todas",
    },
}  # fmt: skip


def write_sheet() -> int:
    """Grava `SHEET`, a planilha do lote para o painel: caminhos relativos a data/backtest. Devolve a quantidade de linhas."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Chamados"
    ws.append(TEMPLATE_COLUMNS)
    tickets = [load_ticket(p).data for p in list_tickets(CFG.tickets_dir)]
    for t in tickets:
        quote = next(a.file_name for a in t.attachments if a.file_name.lower().endswith(".xlsx"))
        env, folder = t.branch.environment, f"tickets/{t.ticket_id}/attachments"
        values = {
            "referencia": t.external_ref, "esteira": t.workstream.value,
            "etapa": "Aprovação de Orçamento" if t.moment == Moment.QUOTE else "Atestação do Serviço",
            "tipo_manutencao": "Preventiva" if t.maintenance_type.value == "preventive" else "Corretiva",
            "categoria": CATEGORIES.get(t.category.value, t.category.label), "sintoma": t.symptom.label,
            "local": LOCATIONS[t.workstream.value].get(env, env.capitalize()), "impede_abertura": "Sim" if t.blocks_opening else "Não",
            "descricao_problema": t.requested_scope, "descricao_solucao": t.solution_description,
            "agencia_nome": t.branch.name, "agencia_codigo": t.branch.code, "fornecedor": t.supplier.name,
            "data_abertura": t.dates.opening, "data_envio_fornecedor": t.dates.supplier_submission,
            "data_encerramento": t.dates.closing, "situacao": "encerrado", "decisao_real": t.actual_decision.label,
            "planilha_orcamento": f"{folder}/{quote}", "pasta_anexos": folder,
        }  # fmt: skip
        ws.append([values.get(c) for c in TEMPLATE_COLUMNS])
    for column in ws.columns:
        ws.column_dimensions[column[0].column_letter].width = min(42, max(len(str(c.value or "")) for c in column) + 2)
        for cell in column[1:]:
            if isinstance(cell.value, date):
                cell.number_format = "dd/mm/yyyy"
    ws.freeze_panes = "A2"
    wb.save(SHEET)
    return len(tickets)


def _bits(hashes) -> np.ndarray:
    """phash e dhash num vetor só: a distância do produto é a quantidade de bits diferentes."""
    return np.concatenate([np.asarray(x.hash).ravel() for x in hashes])


def photo_hashes() -> dict[tuple[str, str], tuple[list, float]]:
    """(chamado, arquivo) → hashes e detalhe de cada foto em JPG, pelo cache de hashes do pipeline."""
    cache = HashCache(CFG.cache_dir / "photo_hashes.json")
    paths = [p for base in (CFG.tickets_dir, BASE_CFG.tickets_dir, BASE_CFG.history_dir) for p in base.glob("*/attachments/*.jp*g")]
    with ThreadPoolExecutor(6) as pool:
        got = list(pool.map(lambda p: cache.get(p, CFG.rubric.hash_crops), paths))
    cache.save()
    return {(p.parent.parent.name, p.name): h for p, h in zip(paths, got, strict=True)}


def check() -> bool:
    """Compara cada foto nova com todas as de outros chamados, nos dois sentidos e sem olhar data, com os limites da
    régua: só as plantadas podem parecer reaproveitadas."""
    rubric, photos = CFG.rubric, photo_hashes()
    planted, papers = set(), set()
    for p in PLAN:
        gt = json.loads((ROOT / "ground_truth" / f"{ticket_id(p)}.json").read_text(encoding="utf-8"))
        for name, a in gt["attachments"].items():
            if a["category"].endswith("_doc"):  # termo e relatório: a etapa de fotos do pipeline não os compara
                papers.add((ticket_id(p), name))
            if a.get("reused_from"):
                planted.add((f"{ticket_id(p)}/{name}", a["reused_from"]))
    keys = list(photos)
    crops = np.array([[_bits(h) for h in photos[k][0]] for k in keys])  # foto × recorte × bits
    detail = np.array([photos[k][1] for k in keys])
    found = set()
    for i, (tid, name) in enumerate(keys):
        if not tid.startswith(PREFIX) or (tid, name) in papers:
            continue
        forward = (crops != crops[i, 0]).sum(axis=2).min(axis=1)  # a nova é a cópia
        backward = (crops[:, None, 0] != crops[i]).sum(axis=2).min(axis=1)  # a nova é a origem
        low = np.minimum(detail, detail[i]) < rubric.hash_min_detail
        limit = np.where(low, rubric.hash_max_distance_low_detail, rubric.hash_max_distance)
        for k in np.flatnonzero(np.minimum(forward, backward) <= limit):
            if keys[k][0] != tid:
                found.add((f"{tid}/{name}", "/".join(keys[k])))
    ok = True
    for pair in sorted(planted):
        hit = pair in found
        ok &= hit
        print(f"  {pair[0]} reaproveitada de {pair[1]}: {'detectada' if hit else 'NÃO DETECTADA'}")
    for a, b in sorted(found):
        if (a, b) not in planted and (b, a) not in planted:
            ok = False
            print(f"  {a} parece com {b}, sem ter sido plantada")
    print("Conferência das fotos:", "ok" if ok else "FALHOU")
    return ok


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="só confere a semelhança das fotos")
    ap.add_argument("--sheet", action="store_true", help="só refaz a planilha do lote")
    args = ap.parse_args()
    if args.sheet:
        print(f"{write_sheet()} chamados em {SHEET}")
        sys.exit()
    if not args.check:
        summary = build()
        write_sheet()
        print(f"{len(summary)} chamados ({PREFIX}xxxx):", dict(Counter(x["recommendation"] for x in summary)))
    sys.exit(0 if check() else 1)
