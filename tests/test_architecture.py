"""Guarda da arquitetura hexagonal: quem pode importar quem.

Camadas (de dentro para fora):
- `atest.domain`: modelos e regras puras. Só stdlib e pydantic.
- `atest.application`: casos de uso, etapas e portas (Protocols). Não conhece adaptadores nem bibliotecas de
  infraestrutura; do projeto, importa só `atest.domain` e `atest.application`; das libs reutilizáveis, só `obslog`, o
  contrato neutro `llm_gateway.contract` e o vigia de tempo `llm_gateway.deadline`.
- `atest.adapters`: entrada (CLI, HTTP, Lambda) e saída (arquivos, SQLite, Excel, LLM). Podem importar tudo.
- `libs/*` (obslog, llm_gateway, imaging): capacidades reutilizáveis em outros projetos. Nunca importam `atest`.

Os módulos antigos de `atest/` (ex.: `atest.repository`) viram atalhos para o módulo novo; o import é resolvido para o
módulo real antes de checar a regra, então importar pelo caminho antigo não escapa da guarda.
"""

from __future__ import annotations

import ast
import importlib
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIBS = ROOT / "libs"

INFRA = {
    "sqlite3",
    "openpyxl",
    "boto3",
    "botocore",
    "fastapi",
    "starlette",
    "uvicorn",
    "PIL",
    "imagehash",
    "pypdf",
    "dynaconf",
    "anthropic",
    "openai",
    "google",
    "iaragenai",
}

# Violações conhecidas, (módulo, import) já resolvidos: a lista só encolhe; vazia no fim da migração.
KNOWN: set[tuple[str, str]] = set()


def _module_name(path: Path) -> str:
    # libs/<lib>/src/<pacote>/... → <pacote>...
    rel = path.relative_to(LIBS).parts[2:] if path.is_relative_to(LIBS) else path.relative_to(ROOT).parts
    parts = list(rel)
    parts[-1] = parts[-1].removesuffix(".py")
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _imports(path: Path) -> set[str]:
    """Módulos importados pelo arquivo (absolutos), incluindo imports dentro de funções e sob TYPE_CHECKING."""
    mod = _module_name(path)
    package = mod if path.name == "__init__.py" else mod.rpartition(".")[0]
    out: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package.split(".")
                base = base[: len(base) - (node.level - 1)]
                target = ".".join(base + ([node.module] if node.module else []))
            else:
                target = node.module or ""
            if target == "__future__":
                continue
            # "from pacote import submódulo" importa o submódulo
            for a in node.names:
                full = f"{target}.{a.name}"
                out.add(full if _is_module(full) else target)
    return out


def _is_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError, AttributeError):
        return False


def _resolve(name: str) -> str:
    """Nome real do módulo (atalhos `sys.modules[...] = novo` apontam para o módulo novo)."""
    top = name.split(".")[0]
    if top not in {"atest", "obslog", "llm_gateway", "imaging"}:
        return name
    try:
        return importlib.import_module(name).__name__
    except ImportError:
        return name


def _top(name: str) -> str:
    return name.split(".")[0]


def _violation(layer: str, target: str) -> bool:
    top = _top(target)
    if layer == "lib":
        return top == "atest"
    if layer == "domain":
        if top in sys.stdlib_module_names or top in {"pydantic", "pydantic_core"}:
            return False
        return not target.startswith("atest.domain")
    if layer == "application":
        if top == "atest":  # do próprio projeto, só o domínio e a aplicação
            return not target.startswith(("atest.domain", "atest.application"))
        if top == "llm_gateway":  # o contrato neutro e o vigia de tempo (stdlib); nunca cliente, cache ou SDK
            return not target.startswith(("llm_gateway.contract", "llm_gateway.deadline"))
        return top in INFRA or top == "imaging"
    return False


def _layer(path: Path) -> str | None:
    if path.is_relative_to(LIBS):
        return "lib"
    rel = path.relative_to(ROOT).parts
    if rel[:2] == ("atest", "domain"):
        return "domain"
    if rel[:2] == ("atest", "application"):
        return "application"
    return None


def _files() -> list[Path]:
    files = list((ROOT / "atest").rglob("*.py"))
    if LIBS.exists():
        files += [p for p in LIBS.rglob("*.py") if "src" in p.parts]
    return [p for p in files if "__pycache__" not in p.parts]


def test_layers_only_import_inward():
    found: set[tuple[str, str]] = set()
    for path in _files():
        layer = _layer(path)
        if layer is None:
            continue
        for name in _imports(path):
            target = _resolve(name)
            if _violation(layer, target):
                found.add((_module_name(path), target))
    new = sorted(found - KNOWN)
    assert not new, "imports que furam a camada:\n" + "\n".join(f"  {m} -> {t}" for m, t in new)
    gone = sorted(KNOWN - found)
    assert not gone, "violações resolvidas: tire de KNOWN:\n" + "\n".join(f"  {m} -> {t}" for m, t in gone)


def test_cache_key_is_stable():
    """A chave do cache em disco não pode mudar com a reorganização (senão o cache inteiro se perde)."""
    from atest.llm_schemas import ScopeReading
    from atest.providers import ImagePart, Request, TextPart

    r = Request(
        task="scope",
        system="sys",
        parts=[TextPart("olá"), ImagePart(b"\x00\x01")],
        model="claude-x",
        max_tokens=100,
        effort="low",
    )
    assert r.key(ScopeReading, "anthropic") == "12d51355bec4db8f984f21af9236d3e3e873a16629d4f568d92c0c9fba9a724a"


def _legacy_modules() -> dict[str, Path]:
    """Caminhos antigos mantidos para compatibilidade (atalhos e fachadas em atest/*.py e atest/providers)."""
    out = {}
    for path in [*(ROOT / "atest").glob("*.py"), *(ROOT / "atest" / "providers").glob("*.py")]:
        text = path.read_text(encoding="utf-8")
        if "sys.modules[__name__] = _m" in text or text.lstrip('"').startswith(("Atalho", "Pacote de compatibilidade")):
            out[_module_name(path)] = path
    if (ROOT / "atest" / "providers" / "__init__.py").exists():
        out["atest.providers"] = ROOT / "atest" / "providers" / "__init__.py"
    return out


def test_code_does_not_import_legacy_paths():
    """Dentro de atest/ (e no main.py) o código importa pelo caminho novo; os atalhos ficam só para quem é de fora
    (testes antigos, gerador, exemplos)."""
    legacy = _legacy_modules()
    assert "atest.config" in legacy and "atest.photos" in legacy
    found = []
    for path in [*_files(), ROOT / "main.py"]:
        if path in legacy.values() or path.is_relative_to(LIBS):
            continue
        for name in _imports(path):
            if name in legacy:
                found.append(f"  {path.relative_to(ROOT)} -> {name}")
    assert not found, "imports pelo caminho antigo:\n" + "\n".join(sorted(found))
