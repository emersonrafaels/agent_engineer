"""De-para de colunas do lote: qualquer planilha de chamados → as colunas que a importação espera.

A pessoa sobe a planilha que tem. `suggest` acha a aba e a linha do cabeçalho e propõe, para cada campo esperado, a coluna
da planilha (pelo nome igual, pelo nome parecido ou pelo conteúdo). O painel mostra a proposta, a pessoa ajusta, e
`inspect` confere os valores de cada coluna: obrigatório em branco, data que não é data, categoria fora do cadastro…

Um campo sem coluna pode receber um valor fixo para o lote inteiro (ex.: esteira = SETA). A mesma coluna pode alimentar
dois campos (ex.: o número do chamado, que também é o nome da pasta de anexos).

O de-para escolhido (`Mapping`) fica no meta.json da área temporária; `mapped_rows` lê as linhas com ele.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date, datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from atest.adapters.outbound.ticket_import import (
    ALIASES,
    ATTACHMENT_TYPES,
    COLUMNS,
    HELP,
    MAX_ROWS,
    SPREADSHEET_TYPES,
    STATUS_ALIASES,
    ManifestRow,
    TicketInputError,
    match_entry,
    norm,
    parse_bool,
    parse_decision,
    parse_maintenance,
    parse_moment,
    parse_ticket_date,
    read_sheets,
)
from atest.domain import Branch, Catalog, Workstream

HEADER_SEARCH = 20  # linhas do topo em que o cabeçalho é procurado
MAX_EXAMPLES = 3

LABELS: dict[str, str] = {
    "referencia": "Número do chamado", "esteira": "Esteira", "etapa": "Etapa", "tipo_manutencao": "Tipo de manutenção",
    "categoria": "Categoria", "sintoma": "Sintoma", "local": "Local do chamado", "impede_abertura": "Impede a abertura",
    "descricao_problema": "Descrição do problema", "descricao_solucao": "Descrição da solução",
    "agencia_nome": "Nome da agência", "agencia_codigo": "Número do ponto", "fornecedor": "Fornecedor",
    "cnpj_fornecedor": "CNPJ do fornecedor", "data_abertura": "Data de abertura",
    "data_envio_fornecedor": "Data de envio do fornecedor", "data_encerramento": "Data de encerramento",
    "situacao": "Situação", "decisao_real": "Decisão real", "planilha_orcamento": "Planilha de orçamento (caminho)",
    "pasta_anexos": "Pasta de anexos (caminho)", "anexos": "Anexos avulsos (caminhos)",
}  # fmt: skip

REQUIRED = ("esteira", "categoria", "sintoma", "descricao_problema")
# basta um campo de cada grupo
ONE_OF = (("agencia_nome", "agencia_codigo"), ("planilha_orcamento", "pasta_anexos"))
RECOMMENDED = ("data_abertura", "data_encerramento", "decisao_real")
# campos em que um valor único para o lote inteiro faz sentido
FIXABLE = (
    "esteira", "etapa", "tipo_manutencao", "categoria", "sintoma", "local", "impede_abertura", "agencia_nome",
    "agencia_codigo", "fornecedor", "cnpj_fornecedor", "situacao",
)  # fmt: skip
# valor inválido nestes campos não impede o cadastro: vira aviso (ver `ticket_import.soft_problems`)
SOFT = ("etapa", "tipo_manutencao", "situacao", "cnpj_fornecedor")

# nomes comuns em planilhas de terceiros: só sugerem (a pessoa confere), ao contrário de COLUMNS, que casa direto
HINTS: dict[str, tuple[str, ...]] = {
    "referencia": ("chamado", "id chamado", "ticket", "protocolo", "ordem servico", "os", "numero os", "id", "codigo chamado"),
    "esteira": ("fila", "tipo esteira"),
    "tipo_manutencao": ("manutencao",),
    "categoria": ("categoria servico", "tipo servico", "disciplina", "especialidade"),
    "sintoma": ("falha", "defeito", "tipo problema"),
    "local": ("local agencia", "local servico", "ambiente agencia"),
    "impede_abertura": ("agencia fechada", "impacta abertura", "impede funcionamento"),
    "descricao_problema": ("problema", "problema relatado", "relato", "ocorrencia", "descricao chamado", "descricao servico"),
    "descricao_solucao": ("solucao proposta", "servico proposto", "proposta tecnica"),
    "agencia_nome": ("nome ponto", "unidade", "dependencia"),
    "agencia_codigo": ("numero agencia", "codigo ponto", "prefixo", "codigo unidade"),
    "fornecedor": ("empresa", "prestador", "prestadora", "nome fornecedor", "contratada"),
    "data_abertura": ("aberto em", "criado em", "data chamado", "data criacao", "data inicio"),
    "data_envio_fornecedor": ("enviado em", "data proposta", "data envio orcamento"),
    "data_encerramento": ("fechado em", "encerrado em", "data fechamento", "data conclusao", "data fim"),
    "situacao": ("situacao atual", "estado"),
    "decisao_real": ("parecer", "resultado", "decisao final", "decisao analista", "decisao engenheiro"),
    "planilha_orcamento": ("arquivo orcamento", "excel orcamento", "arquivo proposta", "caminho planilha"),
    "pasta_anexos": ("pasta chamado", "diretorio", "fotos", "caminho pasta", "pasta arquivos"),
    "anexos": ("fotos avulsas", "arquivos anexos", "documentos"),
}  # fmt: skip

_ABBREVIATIONS = {
    "dt": "data", "cod": "codigo", "nr": "numero", "num": "numero", "no": "numero", "n": "numero", "nro": "numero",
    "desc": "descricao", "descr": "descricao", "ag": "agencia", "forn": "fornecedor", "orc": "orcamento", "cat": "categoria",
    "manut": "manutencao", "sit": "situacao",
}  # fmt: skip
_STOPWORDS = {"de", "do", "da", "dos", "das", "o", "a", "e", "em", "para"}


# ============================================================================ contrato
class Mapping(BaseModel):
    """De-para escolhido: onde está a tabela e de onde vem cada campo."""

    sheet: str = Field("", description='aba do Excel ("" no CSV)')
    header_row: int = Field(1, ge=1, description="linha do cabeçalho, como aparece no Excel (1 = primeira)")
    columns: dict[str, int] = Field(default_factory=dict, description="campo esperado → posição da coluna (0 = coluna A)")
    fixed: dict[str, str] = Field(default_factory=dict, description="campo sem coluna → valor usado em todas as linhas")


class MappingInput(BaseModel):
    """Ajuste do de-para vindo da tela. Sem `columns`, o de-para é sugerido de novo (trocou a aba ou o cabeçalho)."""

    sheet: str | None = None
    header_row: int | None = Field(None, ge=1, le=10_000)
    columns: dict[str, int] | None = None
    fixed: dict[str, str] = Field(default_factory=dict)


class FileColumn(BaseModel):
    """Coluna da planilha enviada."""

    index: int
    name: str
    samples: list[str] = Field(default_factory=list)
    filled: int = 0


class BadValue(BaseModel):
    line: int
    value: str
    reason: str


class FieldCheck(BaseModel):
    """Campo esperado: de onde vem e o que a conferência dos valores achou."""

    name: str
    label: str
    help: str = ""
    need: Literal["required", "one_of", "recommended", "optional"] = "optional"
    column: int | None = None
    fixed: str | None = None
    match: Literal["exact", "similar", "content", "manual", "none"] = "none"
    can_fix: bool = False
    choices: list[str] = Field(default_factory=list, description="valores aceitos, quando a lista é fechada")
    filled: int = 0
    invalid: int = 0
    blocking: bool = Field(True, description="valor inválido impede o cadastro da linha (senão, só avisa)")
    examples: list[BadValue] = Field(default_factory=list)


class Inspection(BaseModel):
    """O que a tela do de-para mostra."""

    sheets: list[str]
    sheet: str
    header_row: int
    rows: int
    columns: list[FileColumn]
    fields: list[FieldCheck]
    missing: list[str] = Field(default_factory=list, description="o que falta mapear para poder seguir")
    unknown_columns: list[str] = Field(default_factory=list, description="colunas da planilha que não vão ser usadas")


# ============================================================================ leitura
def _filled(v: Any) -> bool:
    return v is not None and str(v).strip() != ""


def _show(v: Any) -> str:
    if isinstance(v, datetime | date):
        return f"{v:%d/%m/%Y}"
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return " ".join(str(v).split())[:80]


def _header_at(table: list[list[Any]]) -> tuple[int, int]:
    """(posição do cabeçalho, nota): a primeira linha com 2+ nomes conhecidos ou, sem ela, a mais preenchida só com texto."""
    best, best_score = 0, 0
    for i, row in enumerate(table[:HEADER_SEARCH]):
        cells = [c for c in row if _filled(c)]
        known = sum(norm(c) in ALIASES for c in cells)
        if known >= 2:
            return i, 1000 + known
        texts = sum(isinstance(c, str) and not re.fullmatch(r"[\d\s./:,-]+", c) for c in cells)
        if texts >= 2 and texts > best_score:
            best, best_score = i, texts
    return best, best_score


def _locate(path: Path, sheet: str | None, header_row: int | None) -> tuple[list[str], str, int]:
    """(abas, aba escolhida, linha do cabeçalho): o que a pessoa disse ou, sem isso, a aba e a linha mais prováveis."""
    tops = read_sheets(path, max_row=HEADER_SEARCH)
    names = list(tops)
    if sheet is not None and sheet not in tops:
        raise TicketInputError(f"A planilha não tem a aba '{sheet}'.")
    if sheet is None:
        # "Chamados" é a aba do modelo; empate fica com a primeira
        sheet = "Chamados" if "Chamados" in tops else max(names, key=lambda n: _header_at(tops[n])[1], default=None)
        if sheet is None:
            raise TicketInputError("O arquivo não tem nenhuma aba com dados.")
    return names, sheet, header_row or _header_at(tops[sheet])[0] + 1


def _table(path: Path, sheet: str, header_row: int) -> tuple[list[str], list[tuple[int, list[Any]]]]:
    """Nomes das colunas e linhas não vazias, com o número da linha na planilha."""
    table = read_sheets(path, sheet=sheet).get(sheet, [])
    if not any(_filled(c) for r in table for c in r):
        raise TicketInputError("A planilha está vazia.")
    if header_row > len(table):
        raise TicketInputError(f"A linha {header_row} do cabeçalho não existe: a aba tem {len(table)} linhas.")
    head = table[header_row - 1]
    rows = [(n, r) for n, r in enumerate(table[header_row:], start=header_row + 1) if any(_filled(c) for c in r)]
    if len(rows) > MAX_ROWS:
        raise TicketInputError(f"O manifesto tem {len(rows)} linhas; o limite por lote é {MAX_ROWS}.")
    width = max([len(head), *(len(r) for _, r in rows)])
    return [_show(head[i]) if i < len(head) and _filled(head[i]) else "" for i in range(width)], rows


def _cell(row: list[Any], i: int) -> Any:
    return row[i] if i < len(row) and _filled(row[i]) else None


def _to_manifest(rows: list[tuple[int, list[Any]]], mapping: Mapping) -> list[ManifestRow]:
    out = []
    for line, r in rows:
        values = {f: v for f, i in mapping.columns.items() if (v := _cell(r, i)) is not None}
        if values:  # linha só com colunas não usadas (ex.: observação solta) não é chamado
            out.append(ManifestRow(line, {**mapping.fixed, **values}))
    return out


def mapped_rows(path: Path, mapping: Mapping) -> tuple[list[ManifestRow], list[str]]:
    """Linhas do manifesto pelo de-para escolhido.

    Returns:
        (linhas não vazias, colunas da planilha que não são usadas).
    """
    names, rows = _table(path, mapping.sheet, mapping.header_row)
    used = set(mapping.columns.values())
    return _to_manifest(rows, mapping), [n for i, n in enumerate(names) if n and i not in used]


# ============================================================================ conferência dos valores
def _reason(name: str, row: ManifestRow, catalog: Catalog) -> str:
    """Por que o valor do campo não serve; "" = serve."""
    text = row.text(name)
    try:
        if name == "esteira":
            Workstream(text.upper())
        elif name.startswith("data_"):
            parse_ticket_date(row.values.get(name))
        elif name == "impede_abertura":
            parse_bool(text)
        elif name == "decisao_real":
            parse_decision(text)
        elif name == "agencia_codigo":
            Branch(code=text)
    except ValidationError:
        return "não é um número de 0 a 9999"
    except ValueError as e:
        return "use SETA ou SISR" if name == "esteira" else str(e)
    if name in _KINDS and match_entry(getattr(catalog, _KINDS[name]), text) is None:
        return "não está no cadastro"
    if name == "etapa" and parse_moment(text) is None:
        return "não reconhecida: fica Aprovação de Orçamento"
    if name == "tipo_manutencao" and parse_maintenance(text) is None:
        return "não reconhecido: fica Corretiva"
    if name == "situacao" and norm(text) not in STATUS_ALIASES:
        return "não reconhecida: fica gravada como veio"
    if name == "cnpj_fornecedor" and len(re.sub(r"\D", "", text)) != 14:
        return "não tem 14 dígitos"
    if name == "descricao_problema" and len(text) < 3:
        return "curta demais"
    if name == "descricao_solucao" and len(text) > 4000:
        return "passa de 4.000 caracteres"
    if name == "planilha_orcamento" and not text.strip('"').lower().endswith(SPREADSHEET_TYPES):
        return "não é um caminho de Excel (.xlsx)"
    if name == "anexos" and any(
        p.strip() and Path(p.strip().strip('"')).suffix.lower() not in ATTACHMENT_TYPES for p in re.split(r"[;|\n]+", text)
    ):
        return "só JPG, PNG, WEBP ou PDF, separados por ;"
    return ""


_KINDS = {"categoria": "categories", "sintoma": "symptoms", "local": "locations"}


def _choices(name: str, catalog: Catalog) -> list[str]:
    if name in _KINDS:
        return [e.label for e in getattr(catalog, _KINDS[name]) if e.enabled]
    return {
        "esteira": [w.value for w in Workstream],
        "etapa": ["Aprovação de Orçamento", "Atestação do Serviço"],
        "tipo_manutencao": ["Corretiva", "Preventiva"],
        "impede_abertura": ["Sim", "Não"],
    }.get(name, [])


# ============================================================================ sugestão
def _tokens(text: str) -> frozenset[str]:
    return frozenset(_ABBREVIATIONS.get(t, t) for t in norm(text).split("_") if t and t not in _STOPWORDS)


_NAMES = {f: [_tokens(n) for n in (*COLUMNS[f], *HINTS.get(f, ()), LABELS[f])] for f in COLUMNS}


def _similarity(header: str, field: str) -> float:
    """0 a 1: quanto o nome da coluna parece com algum nome conhecido do campo."""
    have = _tokens(header)
    if not have:
        return 0.0
    best = 0.0
    for want in _NAMES[field]:
        if have == want:
            return 0.95
        # palavras em comum; nome conhecido contido no cabeçalho ("Data de abertura do chamado") vale mais
        overlap = len(have & want) / len(have | want)
        if want <= have:
            overlap = max(overlap, 0.55 + 0.1 * len(want))
        typo = SequenceMatcher(None, " ".join(sorted(have)), " ".join(sorted(want))).ratio()
        best = max(best, min(overlap, 0.9), typo if typo >= 0.85 else 0.0)
    return min(best, 0.94)


def _suggest(names: list[str], rows: list[tuple[int, list[Any]]], catalog: Catalog) -> tuple[dict[str, int], dict[str, str]]:
    """Propõe a coluna de cada campo e diz como achou: nome igual, nome parecido ou conteúdo."""

    def fit(field: str, i: int) -> tuple[float, int]:
        """(fração dos valores que servem para o campo, valores olhados)."""
        checker: Callable[[Any], bool] = lambda v: not _reason(field, ManifestRow(0, {field: v}), catalog)  # noqa: E731
        values = [v for _, r in rows[:50] if (v := _cell(r, i)) is not None]
        return (sum(map(checker, values)) / len(values) if values else 0.0), len(values)

    columns: dict[str, int] = {}
    how: dict[str, str] = {}
    # 1. nome que a importação já conhece (cabeçalho repetido: fica a coluna mais preenchida)
    for i, n in enumerate(names):
        field = ALIASES.get(norm(n)) if n else None
        if field and (field not in columns or fit(field, i)[1] > fit(field, columns[field])[1]):
            columns[field], how[field] = i, "exact"
    # 2. nome parecido, desde que os valores sirvam; os pares mais parecidos primeiro
    pairs = sorted(
        ((_similarity(n, f), -i, f) for i, n in enumerate(names) if n for f in COLUMNS if f not in columns), reverse=True
    )
    for score, neg, field in pairs:
        i = -neg
        if score < 0.6:
            break
        if field in columns or i in columns.values():
            continue
        good, seen = fit(field, i)
        if seen and good < 0.5 and field not in ("etapa", "tipo_manutencao", "situacao"):
            continue
        columns[field], how[field] = i, "similar"
    # 3. conteúdo inconfundível, mesmo com nome estranho
    for field in ("esteira", "categoria", "sintoma", "local", "planilha_orcamento"):
        if field in columns:
            continue
        free = [(fit(field, i)[0], -i) for i in range(len(names)) if i not in columns.values() and fit(field, i)[1]]
        if free and max(free)[0] >= 0.8:
            columns[field], how[field] = -max(free)[1], "content"
    return columns, how


# ============================================================================ API do módulo
def suggest(
    path: Path, catalog: Catalog, sheet: str | None = None, header_row: int | None = None
) -> tuple[Mapping, Inspection]:
    """Lê uma planilha de qualquer layout e propõe o de-para.

    Args:
        path: planilha enviada (Excel ou CSV).
        catalog: cadastro ativo (categorias, sintomas e locais aceitos).
        sheet: aba (None = a mais provável).
        header_row: linha do cabeçalho, a partir de 1 (None = a mais provável).

    Raises:
        TicketInputError: arquivo ilegível, vazio, sem linhas de dados ou grande demais.
    """
    sheets, sheet, header_row = _locate(path, sheet, header_row)
    names, rows = _table(path, sheet, header_row)
    columns, how = _suggest(names, rows, catalog)
    mapping = Mapping(sheet=sheet, header_row=header_row, columns=columns)
    return mapping, _inspect(sheets, names, rows, mapping, catalog, how)


def inspect(path: Path, catalog: Catalog, mapping: Mapping) -> Inspection:
    """Confere um de-para escolhido na tela.

    Raises:
        TicketInputError: campo, coluna ou valor fixo que não existe.
    """
    sheets, _, _ = _locate(path, mapping.sheet, mapping.header_row)
    names, rows = _table(path, mapping.sheet, mapping.header_row)
    for f, i in mapping.columns.items():
        if f not in COLUMNS:
            raise TicketInputError(f"Campo '{f}' não existe no cadastro de chamados.")
        if not 0 <= i < len(names):
            raise TicketInputError(f"A coluna escolhida para {LABELS[f]} não existe na planilha.")
    for f in mapping.fixed:
        if f not in FIXABLE:
            raise TicketInputError(f"O campo '{LABELS.get(f, f)}' não aceita valor fixo.")
        if f in mapping.columns:
            raise TicketInputError(f"{LABELS[f]}: escolha uma coluna ou um valor fixo, não os dois.")
    # recalcula como cada coluna foi achada só para manter o selo "sugerida" nas que a pessoa não mudou
    columns, how = _suggest(names, rows, catalog)
    how = {f: how[f] if columns.get(f) == i else "manual" for f, i in mapping.columns.items()}
    return _inspect(sheets, names, rows, mapping, catalog, how)


def _inspect(
    sheets: list[str], names: list[str], rows: list[tuple[int, list[Any]]], mapping: Mapping, catalog: Catalog, how: dict[str, str]
) -> Inspection:
    file_columns = []
    for i, name in enumerate(names):
        values = [v for _, r in rows if (v := _cell(r, i)) is not None]
        if name or values:
            samples = list(dict.fromkeys(_show(v) for v in values[:50]))[:MAX_EXAMPLES]
            file_columns.append(FileColumn(index=i, name=name or f"(sem nome, coluna {i + 1})", samples=samples, filled=len(values)))

    manifest = _to_manifest(rows, mapping)
    group = {f for g in ONE_OF for f in g}
    fields = []
    for f in COLUMNS:
        check = FieldCheck(
            name=f, label=LABELS[f], help=HELP.get(f, ""), column=mapping.columns.get(f), fixed=mapping.fixed.get(f),
            need="required" if f in REQUIRED else "one_of" if f in group else "recommended" if f in RECOMMENDED else "optional",
            match=how.get(f, "none"), can_fix=f in FIXABLE, choices=_choices(f, catalog), blocking=f not in SOFT,
        )  # fmt: skip
        if check.column is not None or check.fixed:
            for row in manifest:
                if not row.text(f):
                    continue
                check.filled += 1
                if reason := _reason(f, row, catalog):
                    check.invalid += 1
                    if len(check.examples) < MAX_EXAMPLES:
                        check.examples.append(BadValue(line=row.line, value=_show(row.values[f]), reason=reason))
        fields.append(check)

    have = set(mapping.columns) | {f for f, v in mapping.fixed.items() if v.strip()}
    missing = [LABELS[f] for f in REQUIRED if f not in have]
    missing += [" ou ".join(LABELS[f] for f in g) for g in ONE_OF if not have & set(g)]
    used = set(mapping.columns.values())
    return Inspection(
        sheets=sheets, sheet=mapping.sheet, header_row=mapping.header_row, rows=len(manifest) if mapping.columns else len(rows),
        columns=file_columns, fields=fields, missing=missing,
        unknown_columns=[n for i, n in enumerate(names) if n and i not in used],
    )  # fmt: skip
