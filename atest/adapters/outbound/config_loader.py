"""Carregador da configuração (adaptador): o Dynaconf lê os TOML de config/ e o schema Pydantic
(`atest.application.settings`) valida e tipa.

    config/settings.toml    execução, modelos, LLM, pipeline, lote, caminhos, painel (e o que ele mostra: [ui]), logs, custos
    config/rubric.toml       pesos, severidades, faixas, tolerâncias e tipos de apontamento
    config/checklists.toml  checklist mínimo por categoria (+ manutenção e momento)
    config/prompts.toml     prompts de sistema por tarefa (versionados)
    config/.secrets.toml    ANTHROPIC_API_KEY (fora do git)

Ambiente: ATEST_ENV=desenvolvimento|producao. Sobrescrita pontual: ATEST_<SECAO>__<CHAVE>=valor.
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Any

from dynaconf import Dynaconf, Validator

from atest.application.ports import set_defaults_loader
from atest.application.settings import DIR_CONFIG, ROOT, Settings  # noqa: F401
from atest.domain import Catalog, set_catalog_loader

VALIDATORS = [
    Validator("execution.mode", is_in=["api", "simulated"]),
    Validator("execution.action", is_in=["panel", "batch", "validate"]),
    Validator("batch.kind", is_in=["sync", "batch"]),
    Validator("pipeline.phase", is_in=[1, 2]),
    Validator("models.main", "models.fast", must_exist=True),
    Validator("rubric.weights", "rubric.bands", "prompts.version", must_exist=True),
]


def _lowercase(d: Any) -> Any:
    """Chaves de dicionários (também os aninhados em listas) em minúsculas: o Dynaconf devolve algumas em maiúsculas."""
    if isinstance(d, dict):
        return {str(k).lower(): _lowercase(v) for k, v in d.items()}
    if isinstance(d, list):
        return [_lowercase(v) for v in d]
    return d


def build_dynaconf(environment: str | None = None) -> Dynaconf:
    """Carrega os TOML de config/ no ambiente pedido (ou em ATEST_ENV) com Dynaconf.

    Args:
        environment: Ambiente a selecionar; se omitido, usa ATEST_ENV ou "development".

    Os argumentos passados ao Dynaconf:
        root_path: Diretório base usado para localizar os arquivos de configuração.
        settings_files: Arquivos de configuração carregados, na ordem informada.
        secrets: Arquivo separado para configurações secretas.
        environments: Habilita configurações específicas por ambiente nos arquivos.
        env_switcher: Nome da variável de ambiente que pode selecionar o ambiente.
        env: Ambiente ativo nesta instância do Dynaconf.
        envvar_prefix: Prefixo exigido em variáveis de ambiente que sobrescrevem configurações.
        merge_enabled: Permite mesclar valores de configuração em vez de substituir estruturas inteiras.
        validators: Validadores executados para verificar os valores carregados.
    """
    return Dynaconf(
        root_path=str(DIR_CONFIG),
        settings_files=[
            "settings.toml",
            "rubric.toml",
            "checklists.toml",
            "catalog.toml",
            "prompts.toml",
        ],
        secrets=".secrets.toml",
        environments=True,
        env_switcher="ATEST_ENV",
        env=environment or os.getenv("ATEST_ENV", "development"),
        envvar_prefix="ATEST",
        merge_enabled=True,
        validators=VALIDATORS,
    )


@lru_cache(maxsize=4)
def load_settings(environment: str | None = None) -> Settings:
    """Configuração validada (Pydantic) do ambiente; resultado em cache por processo.

    As chaves de config/.secrets.toml viram variáveis de ambiente (sem sobrescrever as que já existem) e saem
    do objeto de configuração, para não irem parar em logs ou pareceres.

    Args:
        environment: ambiente do Dynaconf ("development", "production"...); None usa ATEST_ENV ou "development".

    Returns:
        A configuração validada, com `environment` preenchido.

    Raises:
        dynaconf.ValidationError: falha nos validadores (ex.: execution.mode fora de "api"/"simulated").
        pydantic.ValidationError: TOML fora do formato dos modelos de configuração.
    """

    # Instanciando as configurações do dynaconf, o ambiente é selecionado e os validadores são aplicados. Se houver falha, uma ValidationError é lançada.
    settings = build_dynaconf(environment)

    # As chaves de config/.secrets.toml viram variáveis de ambiente (sem sobrescrever as que já existem) e saem do objeto de configuração, para não irem parar em logs ou pareceres.
    for secret, variable in SECRETS.items():
        if (value := settings.get(secret)) and not os.getenv(variable):
            os.environ[variable] = value

    # Converte a configuração do Dynaconf para o modelo Pydantic, com todos os campos em minúsculas e o ambiente atual.
    data = _lowercase(settings.as_dict())
    for secret in SECRETS:
        data.pop(secret, None)
    data["environment"] = settings.current_env.lower()
    cfg = Settings.model_validate(data)
    return cfg.model_copy(update={"catalog": reference_catalog(cfg)})


def reference_catalog(cfg: Settings) -> Catalog:
    """Cadastro visível: o da base data/references/categorias/catalogo.xlsx (ou .csv), com os códigos de config/catalog.toml.

    Sem a base (ex.: testes com referências numa pasta temporária), vale o cadastro do TOML.
    """
    from atest.adapters.outbound.catalog_reference import load_catalog  # import tardio: o módulo depende de domain

    path = cfg.catalog_file
    return load_catalog(path, cfg.catalog) if path else cfg.catalog


SECRETS = {
    "anthropic_api_key": "ANTHROPIC_API_KEY",
    "openai_api_key": "OPENAI_API_KEY",
    "gemini_api_key": "GEMINI_API_KEY",
    "iara_client_id": "IARA_CLIENT_ID",
    "iara_client_secret": "IARA_CLIENT_SECRET",
    "iara_access_token": "IARA_ACCESS_TOKEN",
}
# variáveis de ambiente que um provedor precisa (todas) para funcionar
KEY_ENV_VAR: dict[str, tuple[str, ...]] = {
    "anthropic": ("ANTHROPIC_API_KEY",),
    "openai": ("OPENAI_API_KEY",),
    "google": ("GEMINI_API_KEY",),
    "iara": ("IARA_CLIENT_ID", "IARA_CLIENT_SECRET"),
}


def has_credentials(provider: str) -> bool:
    """True se todas as variáveis de credencial do provedor estão no ambiente (provedor desconhecido: True)."""
    return all(os.getenv(v) for v in KEY_ENV_VAR.get(provider, ()))


def used_providers(cfg: Settings) -> set[str]:
    """Provedores de LLM citados em models (principal, rápido, tarefas e contingência)."""
    models = [
        cfg.models.main,
        cfg.models.fast,
        *cfg.models.tasks.values(),
        *cfg.models.fallback.values(),
    ]
    # O provedor é o prefixo antes de ":"; sem prefixo, vale [llm.default_provider].
    return {
        m.split(":", 1)[0].lower() if ":" in m else cfg.llm.default_provider
        for m in models
        if m
    }


def missing_keys(cfg: Settings) -> list[str]:
    """Provedores configurados sem credencial (chave de API ou client_id/secret) no ambiente.

    Args:
        cfg: configuração; os provedores vêm de [models] (principal, rápido, tarefas e contingência).

    Returns:
        Nomes dos provedores sem credencial, em ordem alfabética; vazia se todos têm.
    """
    return sorted(p for p in used_providers(cfg) if not has_credentials(p))


def api_available(cfg: Settings | None = None) -> bool:
    """True se há chave para todos os provedores que a configuração usa."""
    if cfg is None:
        return bool(os.getenv("ANTHROPIC_API_KEY"))
    return not missing_keys(cfg)


# O domínio pega o cadastro dos arquivos de configuração por este carregador (ele não importa a configuração).
set_catalog_loader(lambda: load_settings().catalog)


def _register_defaults() -> None:
    from atest import bootstrap

    bootstrap.register_defaults()


# As etapas e os casos de uso montados sem portas usam os adaptadores padrão (arquivos), ligados pelo bootstrap só
# quando alguém pede: a aplicação nunca importa um adaptador.
set_defaults_loader(_register_defaults)
