"""Domínio do Atest.AI: modelos e regras puras (sem I/O, sem infraestrutura).

- `models`: chamado, orçamento, régua, apontamentos, parecer, cadastro (categorias, sintomas, locais).
- `tickets`: chamado carregado (dados + pasta + anexos) e gabarito.
- `llm_schemas`: o que o modelo devolve em cada tarefa (saída estruturada).
- `score`: régua aplicada (apontamentos → notas, score, confiança e recomendação).
- `formatting`: textos (R$, linguagem simples, mensagens de erro em português).

`from atest.domain import X` continua valendo para os modelos (reexportados de `models`).
"""

from atest.domain.models import *  # noqa: F403
from atest.domain.models import set_catalog_loader  # noqa: F401  (explícito: usado pela configuração)
