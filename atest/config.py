"""Atalho para a configuração: o schema (`atest.application.settings`) e o carregador Dynaconf
(`atest.adapters.outbound.config_loader`). Mantido para os imports antigos (`from atest.config import ...`)."""

from atest.adapters.outbound.config_loader import *  # noqa: F403
from atest.adapters.outbound.config_loader import (  # noqa: F401
    KEY_ENV_VAR,
    SECRETS,
    VALIDATORS,
    _lowercase,
)
from atest.application.settings import *  # noqa: F403
from atest.application.settings import DIR_CONFIG, ROOT, _Section  # noqa: F401
