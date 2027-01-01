"""Registro de provedores de LLM (anthropic, openai, google, iara). Para incluir outro (modelo local...), implemente
`Provider` e registre com `register("nome", fabrica)`; depois use "nome:modelo".
Opções específicas de um provedor chegam como argumentos da fábrica.
"""

from __future__ import annotations

from collections.abc import Callable
from threading import Lock

from .contract import Provider

Factory = Callable[..., Provider]


def _anthropic(**kw) -> Provider:
    from .providers.anthropic import AnthropicProvider

    return AnthropicProvider(**kw)


def _openai(**kw) -> Provider:
    from .providers.openai import OpenAIProvider

    return OpenAIProvider(**kw)


def _google(**kw) -> Provider:
    from .providers.google import GoogleProvider

    return GoogleProvider(**kw)


def _iara(**kw) -> Provider:
    from .providers.iara import IaraProvider

    return IaraProvider(**kw)


PROVIDERS: dict[str, Factory] = {
    "anthropic": _anthropic,
    "openai": _openai,
    "google": _google,
    "iara": _iara,
}
_instances: dict[str, Provider] = {}
_created: dict[tuple[str, str], Provider] = {}  # criadas pela fábrica: uma por provedor e conjunto de opções
_lock = Lock()


def register(name: str, factory: Factory) -> None:
    """Registra a fábrica de um provedor sob um nome (usado em "nome:modelo")."""
    PROVIDERS[name] = factory


def split_model(model: str, default: str = "anthropic") -> tuple[str, str]:
    """'openai:gpt-x' → ('openai', 'gpt-x'); 'claude-sonnet-5-5' → (padrao, 'claude-sonnet-5-5').

    Args:
        model: "provedor:modelo" ou só o id do modelo.
        default: provedor usado quando não há prefixo.

    Returns:
        (nome do provedor em minúsculas, id do modelo no provedor).
    """
    if ":" in model:
        prov, mid = model.split(":", 1)
        return prov.strip().lower(), mid.strip()
    return default, model


def get(name: str, **kw) -> Provider:
    """Instância única por provedor e opções (os SDKs reaproveitam conexões).

    Opções diferentes criam outra instância: mudar o tempo limite ou uma opção do provedor vale na chamada seguinte, e
    quem já estava rodando continua com a sua. Uma instância injetada com `set_instance` vence sempre.

    Args:
        name: nome registrado do provedor ("anthropic", "openai", "google", "iara"...).
        **kw: argumentos da fábrica (timeout, tentativas, opções do provedor). Sem nenhum, devolve a última instância
            criada, se houver.

    Returns:
        A instância do provedor, criada na primeira chamada e reaproveitada nas seguintes.

    Raises:
        KeyError: provedor não registrado.
    """
    # Trava: várias threads (pedidos em paralelo) podem pedir o mesmo provedor ao mesmo tempo.
    with _lock:
        if name in _instances:
            return _instances[name]
        if not kw and (last := next((p for (n, _), p in reversed(_created.items()) if n == name), None)):
            return last
        key = (name, repr(sorted(kw.items())))
        if key not in _created:
            if name not in PROVIDERS:
                raise KeyError(f"provedor '{name}' não registrado; disponíveis: {', '.join(PROVIDERS)}")
            _created[key] = PROVIDERS[name](**kw)
        return _created[key]


def set_instance(name: str, provider: Provider) -> None:
    """Injeta uma instância pronta (testes, clientes com configuração própria)."""
    with _lock:
        _instances[name] = provider


def clear_instances() -> None:
    """Descarta as instâncias criadas (a próxima `get` cria de novo)."""
    with _lock:
        _instances.clear()
        _created.clear()
