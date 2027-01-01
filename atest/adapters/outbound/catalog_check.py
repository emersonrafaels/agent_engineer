"""Conferência de uma base de categorias nova antes de colocá-la no lugar da atual (só lê, não grava nada).

    python main.py --check-catalog caminho/da/base_nova.xlsx

Diz se a base abre, o que continua, o que entra e o que sai, e o que hoje está ligado ao que sai: chamados já cadastrados,
checklists próprios, contratos publicados e causas especiais da régua. Nada disso dá erro na análise, mas um checklist ou
contrato preso a uma categoria que saiu deixa de valer para a categoria nova, e é melhor saber antes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

from atest.adapters.outbound.admin_store import BASE_KEY, CATALOG_PT, AdminError, AdminStore, catalog_usage, validate_catalog
from atest.adapters.outbound.catalog_reference import CatalogReferenceError, build_catalog, read_rows
from atest.adapters.outbound.contracts_fs import ContractStore
from atest.adapters.outbound.sqlite_store import Database
from atest.application.settings import Settings
from atest.domain import Catalog, CatalogEntry

SIMILAR = 0.6  # a partir daqui, um nome novo parece ser o antigo renomeado


@dataclass
class CatalogCheck:
    """Resultado da conferência: `errors` impedem o uso da base; `warnings` pedem uma decisão antes da troca."""

    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    summary: list[str] = field(default_factory=list)
    catalog: Catalog | None = None

    def render(self) -> str:
        out = [*self.summary]
        for title, lines in (("ERROS (a base não pode ser usada)", self.errors), ("ATENÇÃO", self.warnings)):
            if lines:
                out += ["", title, *(f"- {x}" for x in lines)]
        if not self.errors:
            out += ["", "A base abre sem erro." + ("" if self.warnings else " Nada fica preso ao cadastro atual.")]
        return "\n".join(out)


def _renamed(old: CatalogEntry, new: list[CatalogEntry]) -> CatalogEntry | None:
    """O item novo que parece ser o antigo com outro nome (mesma esteira, nome parecido ou contido)."""

    def score(e: CatalogEntry) -> float:
        a, b = old.label.lower(), e.label.lower()
        return 0.9 if a in b or b in a else SequenceMatcher(None, a, b).ratio()

    same = [e for e in new if not old.workstreams or not e.workstreams or set(old.workstreams) & set(e.workstreams)]
    best = max(same, key=score, default=None)
    return best if best and score(best) >= SIMILAR else None


def check_catalog(cfg: Settings, path: Path) -> CatalogCheck:
    """Confere a base em `path` contra o que está em uso.

    Args:
        cfg: configuração pura dos arquivos (o cadastro dela é a base atual).
        path: planilha nova (.xlsx ou .csv), com as colunas esteira, categoria, sintoma e local.

    Returns:
        O resultado, com os textos prontos para o terminal.
    """
    out = CatalogCheck()
    if not path.is_file():
        out.errors.append(f"arquivo não encontrado: {path}")
        return out
    try:
        rows = read_rows(path)
        new = build_catalog(rows, cfg.catalog)
        validate_catalog(new)
    except (CatalogReferenceError, AdminError) as e:
        out.errors.append(str(e))
        return out
    except Exception as e:  # arquivo que não é planilha, aba protegida...
        out.errors.append(f"não consegui ler {path.name}: {e}")
        return out
    out.catalog = new

    store = AdminStore(Database(cfg.database_file), cfg.admin) if cfg.database_file.exists() else None
    effective = store.apply(cfg) if store else cfg
    usage = catalog_usage(cfg, effective.checklists.model_dump(mode="json"))
    contracts = [c for c in ContractStore(cfg.contracts_dir).all() if c.status == "published"]

    out.summary.append(f"{path.name}: {len(rows)} linhas")
    for kind, (_, many) in CATALOG_PT.items():
        now, then = set(cfg.catalog.codes(kind, True)), set(new.codes(kind, True))
        out.summary.append(f"{many}: {len(now & then)} continuam, {len(then - now)} entram, {len(now - then)} saem")

    for kind, (one, _) in CATALOG_PT.items():
        now, then = set(cfg.catalog.codes(kind, True)), set(new.codes(kind, True))
        added = [e for e in new.entries(kind) if e.value in then - now]
        for old in (e for e in cfg.catalog.entries(kind) if e.value in now - then):
            used = usage[kind].get(old.value, {})
            held = []
            if used.get("rules"):
                held.append(f"{used['rules']} checklist(s) próprio(s)")
            if kind == "categories" and (n := sum(old.value in c.categories for c in contracts)):
                held.append(f"{n} contrato(s) publicado(s)")
            if held:
                twin = _renamed(old, added)
                hint = (
                    f'se ela virou “{twin.label}”, troque em config/catalog.toml o nome (label) de {old.value} para esse: o '
                    "código continua e tudo segue valendo"
                    if twin
                    else "recadastre na categoria nova o que precisar continuar"
                )
                out.warnings.append(f"{one} “{old.label}” sai, mas tem {' e '.join(held)}: {hint}")

    for cause, codes in cfg.rubric.special_causes.items():
        active = [*new.codes("categories", True), *new.codes("symptoms", True)]
        if not any(cfg.rubric.cause_of(c, "") == cause for c in active):
            out.warnings.append(
                f"nenhum sintoma ou categoria da base nova indica a causa especial “{', '.join(codes)}”: inclua um, ou ponha o "
                "código dele em [default.rubric.special_causes] (config/rubric.toml). Sem isso, um chamado com essa causa "
                "sempre vai para análise detalhada"
            )

    latest = store.latest("catalog") if store else None
    if latest and latest["data"] is not None and BASE_KEY not in latest["data"]:
        out.warnings.append(
            "o portal tem um cadastro salvo antes desta versão do Atest.AI, que continuaria valendo por cima da base nova: "
            "em Configuração › Categorias, sintomas e locais, use “Restaurar padrão” na hora da troca"
        )
    return out
