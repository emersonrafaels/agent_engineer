"""Atalho para o lote: o caso de uso em `atest.application.batch` e a montagem dos componentes em
`atest.bootstrap`. Mantido para os imports antigos."""

from atest.application.batch import *  # noqa: F403
from atest.application.batch import (  # noqa: F401
    BatchResult,
    BatchRunner,
    OnComplete,
    OnProgress,
    RunOutputWriter,
    new_run_id,
)
from atest.bootstrap import ComponentFactory  # noqa: F401
