"""BDI: o fator que multiplica o preço LPU em cada região, e a região de cada agência.

Duas planilhas (.xlsx, a primeira aba, ou .csv):

- `bdi/bdi.xlsx` — colunas `regiao`, `esteira`, `bdi`. Uma linha por região e esteira (SETA ou SISR); esteira em branco
  vale para as duas. `bdi` é o multiplicador: 1,25 = o item de R$ 10,00 na LPU vale até R$ 12,50 na região. Também
  aceita o percentual do preço LPU com o sinal, "125%".
- `agencias/base_agencias.xlsx` (base de agências) — dois cabeçalhos: o de grupos na 1ª linha e o das colunas na 2ª, com
  `CD_PONTO`, `NOME DO PONTO`, `MUNICIPIO`, `UF` e `REGIAO` (as outras colunas são ignoradas). A agência é achada pelo
  código do ponto quando o chamado e a planilha têm os dois; senão, pelo nome (como na comparação de chamados da mesma
  agência).

Sem as planilhas, nenhum chamado tem BDI: vale o preço LPU puro.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from atest.adapters.outbound.reference_sheet import find_sheet, read_sheet, sheets
from atest.domain import BdiAgency, BdiRate, Branch
from atest.domain.formatting import pt_validation_error

WORKSTREAMS = ("SETA", "SISR")
AGENCIES_STEM = "base_agencias"
# coluna canônica → nomes aceitos no cabeçalho (sem acento, minúsculos, com "_"), na ordem de preferência
RATE_COLUMNS = {"regiao": ("regiao",), "esteira": ("esteira", "workstream"), "bdi": ("bdi", "fator", "fator_bdi")}
AGENCY_COLUMNS = {
    "cd_ponto": ("cd_ponto", "numero_do_ponto"),
    "nome_do_ponto": ("nome_do_ponto", "agencia"),
    "municipio": ("municipio",),
    "uf": ("uf",),
    "regiao": ("regiao",),
}


class BdiReferenceError(ValueError):
    """Tabela de BDI fora do formato."""


def _key(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def _rows(path: Path, columns: dict[str, tuple[str, ...]], required: tuple[str, ...]) -> list[dict[str, str]]:
    """Linhas com as colunas pelo nome canônico; recusa a planilha sem alguma coluna obrigatória."""

    def known(cells: list[str]) -> dict[str, str]:
        """Colunas reconhecidas na linha: nome no cabeçalho → nome canônico (um só por coluna canônica)."""
        keys = {_key(c) for c in cells}
        return {name: col for col, names in columns.items() if (name := next((a for a in names if a in keys), None))}

    header, raw_rows = read_sheet(path, header_score=lambda cells: len(known(cells)))
    found = known(header)
    if missing := [c for c in required if c not in found.values()]:
        raise BdiReferenceError(
            f"{path.name}: faltam as colunas {', '.join(missing)} (veio {', '.join(header) or 'nada'})"
        )
    return [
        {"_row": raw["_row"], **{found[_key(k)]: v for k, v in raw.items() if _key(k) in found}}
        for raw in raw_rows
    ]


def parse_factor(text: str) -> float:
    """"1,25", "1.25" ou "125%" → 1.25. Recusa BDI abaixo de 1 (seria desconto sobre a LPU; "0,25" é "25%"?)."""
    raw = text.replace(" ", "")
    percent = raw.endswith("%")
    raw = raw.rstrip("%")
    if "," in raw:
        raw = raw.replace(".", "").replace(",", ".")
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"BDI '{text}' não é um número (use 1,25 ou 125%)") from None
    if percent:
        value /= 100
    if value < 1:
        raise ValueError(
            f"BDI '{text}' abaixo de 1: o BDI multiplica o preço LPU (LPU + 25% é 1,25 ou 125%)"
        )
    return value


def read_rates(path: Path) -> list[BdiRate]:
    """Linhas de bdi.xlsx.

    Raises:
        BdiReferenceError: coluna faltando, esteira desconhecida, BDI inválido ou a mesma região e esteira duas vezes.
    """
    out: list[BdiRate] = []
    seen: dict[tuple[str, str], str] = {}
    for row in _rows(path, RATE_COLUMNS, ("regiao", "bdi")):
        n = row["_row"]
        ws = row.get("esteira", "").upper()
        if ws and ws not in WORKSTREAMS:
            raise BdiReferenceError(
                f"{path.name}, linha {n}: esteira '{row['esteira']}' (use {' ou '.join(WORKSTREAMS)}, ou deixe em branco)"
            )
        try:
            rate = BdiRate(region=row.get("regiao", ""), workstream=ws, factor=parse_factor(row.get("bdi", "")))
        except ValidationError as e:
            raise BdiReferenceError(f"{path.name}, linha {n}: {pt_validation_error(e.errors())}") from e
        except ValueError as e:
            raise BdiReferenceError(f"{path.name}, linha {n}: {e}") from e
        key = (_key(rate.region), ws)
        if key in seen:
            raise BdiReferenceError(
                f"{path.name}, linha {n}: {rate.region} / {ws or 'todas as esteiras'} já está na linha {seen[key]}"
            )
        seen[key] = n
        out.append(rate)
    return out


def read_agencies(path: Path) -> list[BdiAgency]:
    """Linhas de base_agencias.xlsx.

    Raises:
        BdiReferenceError: coluna faltando, agência sem nome nem código do ponto, código inválido ou região vazia.
    """
    out: list[BdiAgency] = []
    for row in _rows(path, AGENCY_COLUMNS, ("cd_ponto", "nome_do_ponto", "regiao")):
        n = row["_row"]
        try:
            branch = Branch(code=row.get("cd_ponto", ""), name=row.get("nome_do_ponto", ""))
            out.append(
                BdiAgency(
                    branch=branch, city=row.get("municipio", ""), state=row.get("uf", ""), region=row.get("regiao", "")
                )
            )
        except ValidationError as e:
            raise BdiReferenceError(f"{path.name}, linha {n}: {pt_validation_error(e.errors())}") from e
    return out


def load(agencies_dir: Path, bdi_dir: Path) -> tuple[list[BdiAgency], list[BdiRate]]:
    """Agências (pasta agencias/) e fatores (pasta bdi/); lista vazia para a planilha que não existe."""
    # O nome do arquivo vale com ou sem acento, maiúsculas e espaços ("BASE_AGÊNCIAS.xlsx").
    found = sheets(agencies_dir) if agencies_dir.is_dir() else {}
    agencies = next((p for stem, p in found.items() if _key(stem) == AGENCIES_STEM), None)
    rates = find_sheet(bdi_dir, "bdi") if bdi_dir.is_dir() else None
    return (_cached(read_agencies, agencies) if agencies else [], _cached(read_rates, rates) if rates else [])


def _cached(read: Any, path: Path) -> list[Any]:
    """Lê de novo só se o arquivo mudou: o portal consulta a planilha várias vezes a cada gravação."""
    st = path.stat()
    return list(_read(read, path, st.st_mtime_ns, st.st_size))


@lru_cache(maxsize=8)
def _read(read: Any, path: Path, _mtime: int, _size: int) -> tuple[Any, ...]:
    return tuple(read(path))
