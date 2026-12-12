"""Atalho: os provedores de LLM ficam na lib reutilizável `llm_gateway` (libs/llm_gateway).

Para incluir outro provedor (modelo local...), implemente `llm_gateway.Provider` e registre com
`llm_gateway.register("nome", fabrica)`; depois use "nome:modelo" no config/settings.toml. Opções específicas de um
provedor vêm de [llm.provider_options.<nome>] e chegam como argumentos da fábrica.
"""

from llm_gateway import (
    PROVIDERS,
    DocumentPart,
    ImagePart,
    Part,
    Provider,
    ProviderError,
    ProviderResponse,
    Request,
    TextPart,
    Usage,
    clear_instances,
    get,
    register,
    set_instance,
    split_model,
)

__all__ = [
    "PROVIDERS",
    "DocumentPart",
    "ImagePart",
    "Part",
    "Provider",
    "ProviderError",
    "ProviderResponse",
    "Request",
    "TextPart",
    "Usage",
    "clear_instances",
    "get",
    "register",
    "set_instance",
    "split_model",
]
