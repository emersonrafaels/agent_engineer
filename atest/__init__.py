"""Atest.AI — validação inteligente de orçamentos e evidências de manutenção (SETA/SISR).

Arquitetura hexagonal:
- `atest.domain`: modelos e regras puras (sem I/O).
- `atest.application`: casos de uso, etapas da análise e portas (Protocols) que eles usam.
- `atest.adapters`: entrada (CLI, HTTP, Lambda) e saída (arquivos, SQLite, Excel, LLM, configuração).
- `atest.bootstrap`: monta as peças (composition root).

Capacidades reutilizáveis em outros projetos ficam em `libs/` (obslog, llm_gateway, imaging), cada uma com o seu
pyproject.toml. Instaladas (`pip install -e libs/<lib>`), são importadas do ambiente; sem instalar, as linhas abaixo
põem `libs/*/src` no caminho de import para o repositório rodar como está (python main.py, painel, generator).
"""

import sys as _sys
from pathlib import Path as _Path

__version__ = "0.1.0"

for _src in sorted((_Path(__file__).resolve().parent.parent / "libs").glob("*/src")):
    if str(_src) not in _sys.path:
        _sys.path.append(str(_src))
