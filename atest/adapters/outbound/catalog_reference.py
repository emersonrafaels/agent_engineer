"""Base de categorias, sintomas e locais (data/references/categorias/catalogo.xlsx ou catalogo.csv).

A base é uma tabela plana, como sai do Salesforce: cada linha é uma combinação válida de
esteira, categoria, sintoma e local (uma coluna cada, com os nomes como aparecem na tela). Dela sai o que é
visível no Atest.AI: as categorias de cada esteira, os sintomas de cada categoria e os locais de cada esteira.

config/catalog.toml passa a ser só o dicionário de códigos: o código gravado no chamado é o do item de mesmo nome
no TOML (assim chamados, régua e checklists seguem valendo); um nome novo ganha um código gerado a partir dele.
Os itens do TOML que não estão na base ficam desativados (chamados antigos continuam mostrando o nome).

Troca de base: a base que sai vai para a pasta `anteriores/`, ao lado da nova. Os códigos dela são mantidos e o que não
existe mais fica desativado, para os chamados do passado continuarem abrindo, sendo analisados e importados.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from pathlib import Path

from atest.adapters.outbound.reference_sheet import read_sheet, sheets, write_sheet
from atest.domain import Catalog, CatalogEntry

COLUMNS = ("esteira", "categoria", "sintoma", "local")
WORKSTREAMS = ("SETA", "SISR")
WORKSTREAM_NAMES = {"infraestrutura": "SETA", "seguranca": "SISR"}  # como as esteiras aparecem no Salesforce
PREVIOUS = "anteriores"  # pasta com as bases que já valeram
MAX_LABEL = 200


class CatalogReferenceError(ValueError):
    """Base de categorias, sintomas e locais fora do formato."""


def _key(text: str) -> str:
    """Nome normalizado para comparar (sem acento, minúsculo, espaços simples)."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return " ".join(text.lower().split())


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", _key(text)).strip("_")[:60] or "item"


def read_rows(path: Path) -> list[dict[str, str]]:
    """Linhas da base, com os nomes sem espaços nas pontas.

    Raises:
        CatalogReferenceError: falta uma das colunas esteira, categoria, sintoma, local (a ordem não importa e as outras
            são ignoradas); esteira desconhecida, coluna vazia ou nome longo demais.
    """
    header, raw_rows = read_sheet(path)
    have = [_key(h) for h in header]
    if any(have.count(c) != 1 for c in COLUMNS):
        raise CatalogReferenceError(
            f"{path.name}: o cabeçalho precisa ter as colunas {', '.join(COLUMNS)}, uma vez cada (veio {', '.join(header)})"
        )
    rows = []
    for raw in raw_rows:
        n = raw.pop("_row")
        row = {_key(k): v for k, v in raw.items()}
        row["esteira"] = WORKSTREAM_NAMES.get(_key(row["esteira"]), row["esteira"].upper())
        if row["esteira"] not in WORKSTREAMS:
            raise CatalogReferenceError(
                f"{path.name}, linha {n}: esteira '{row['esteira']}' (use {' ou '.join(WORKSTREAMS)})"
            )
        if empty := [c for c in COLUMNS if not row.get(c)]:
            raise CatalogReferenceError(f"{path.name}, linha {n}: {', '.join(empty)} vazio")
        if long := [c for c in COLUMNS if len(row[c]) > MAX_LABEL]:
            raise CatalogReferenceError(f"{path.name}, linha {n}: {', '.join(long)} com mais de {MAX_LABEL} caracteres")
        rows.append(row)
    if not rows:
        raise CatalogReferenceError(f"{path.name}: sem linhas")
    return rows


class _Codes:
    """Dá o código de cada nome: o do TOML (preferindo itens ativos) ou um gerado, sem repetir."""

    def __init__(self, entries: Iterable[CatalogEntry]) -> None:
        entries = list(entries)
        self.by_label: dict[str, CatalogEntry] = {}
        for e in sorted(entries, key=lambda e: not e.enabled):  # ativos primeiro
            self.by_label.setdefault(_key(e.label), e)
        self.taken = {e.value for e in entries}
        self.given: dict[str, str] = {}

    def __call__(self, label: str) -> str:
        k = _key(label)
        if k in self.given:
            return self.given[k]
        if (known := self.by_label.get(k)) is not None:
            code = known.value
        else:
            base = code = _slug(label)
            n = 2
            while code in self.taken:
                code = f"{base[:57]}_{n}"
                n += 1
            self.taken.add(code)
        self.given[k] = code
        return code


def _workstreams(found: set[str]) -> list[str]:
    return [] if found >= set(WORKSTREAMS) else sorted(found)


def build_catalog(rows: list[dict[str, str]], codes_from: Catalog) -> Catalog:
    """Cadastro a partir das linhas da base, com os códigos (e os itens desativados) de `codes_from`."""
    kinds = {"categories": "categoria", "symptoms": "sintoma", "locations": "local"}
    code = {kind: _Codes(codes_from.entries(kind)) for kind in kinds}

    labels: dict[str, dict[str, str]] = {kind: {} for kind in kinds}  # código → nome (1ª grafia da base)
    streams: dict[str, dict[str, set[str]]] = {"categories": {}, "locations": {}}
    symptom_categories: dict[str, list[str]] = {}
    for row in rows:
        c = {kind: code[kind](row[col]) for kind, col in kinds.items()}
        for kind, col in kinds.items():
            labels[kind].setdefault(c[kind], row[col])
        for kind in streams:
            streams[kind].setdefault(c[kind], set()).add(row["esteira"])
        cats = symptom_categories.setdefault(c["symptoms"], [])
        if c["categories"] not in cats:
            cats.append(c["categories"])

    all_categories = set(labels["categories"])
    old = {kind: {e.value: e for e in codes_from.entries(kind)} for kind in kinds}

    def symptom_cats(value: str) -> list[str]:
        cats = symptom_categories[value]
        if set(cats) >= all_categories:
            return []
        # mantém as categorias antigas (desativadas) do TOML: os chamados de exemplo seguem coerentes
        legacy = [x for x in getattr(old["symptoms"].get(value), "categories", []) if x not in all_categories]
        return cats + legacy

    def former_cats(value: str) -> list[str]:
        """Categorias em que o sintoma valia antes e hoje não vale ("*" = valia em todas)."""
        before, now = old["symptoms"].get(value), symptom_cats(value)
        if before is None or not now:
            return []
        if not before.categories:
            return ["*"]
        return [x for x in dict.fromkeys(before.categories + before.former_categories) if x not in now]

    def entries(kind: str) -> list[CatalogEntry]:
        active = [
            CatalogEntry(
                value=value,
                label=label,
                workstreams=_workstreams(streams[kind][value]) if kind in streams else [],
                categories=symptom_cats(value) if kind == "symptoms" else [],
                former_categories=former_cats(value) if kind == "symptoms" else [],
            )
            for value, label in labels[kind].items()
        ]
        retired = [
            e.model_copy(update={"enabled": False})
            for value, e in old[kind].items()
            if value not in labels[kind]
        ]
        return active + retired

    return Catalog(**{kind: entries(kind) for kind in kinds})


def load_catalog(path: Path, codes_from: Catalog) -> Catalog:
    """Cadastro da base em `path` (ver `build_catalog`), com os códigos das bases anteriores (pasta `anteriores/`).

    As bases anteriores entram em ordem de nome do arquivo: comece o nome pela data (ex.: `2026-12-31.xlsx`).
    """
    for previous in sheets(path.parent / PREVIOUS).values():
        codes_from = build_catalog(read_rows(previous), codes_from)
    return build_catalog(read_rows(path), codes_from)


def export_rows(catalog: Catalog) -> list[tuple[str, str, str, str]]:
    """Combinações esteira;categoria;sintoma;local dos itens ativos do cadastro (para gerar a base)."""
    symptoms = [e for e in catalog.symptoms if e.enabled]
    locations = [e for e in catalog.locations if e.enabled]
    rows = []
    for ws in WORKSTREAMS:
        locs = [loc for loc in locations if not loc.workstreams or ws in loc.workstreams]
        for cat in catalog.categories:
            if not cat.enabled or (cat.workstreams and ws not in cat.workstreams):
                continue
            for sym in symptoms:
                if sym.categories and cat.value not in sym.categories:
                    continue
                rows.extend((ws, cat.label, sym.label, loc.label) for loc in locs)
    return rows


def write_rows(path: Path, rows: Iterable[tuple[str, str, str, str]]) -> None:
    write_sheet(path, COLUMNS, rows, "catalogo")
