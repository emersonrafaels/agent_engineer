"""Adaptadores `LlmClient` sobre o `llm_gateway`: convertem a configuração do Atest.AI em `GatewayConfig` e o
registro neutro da chamada (`CallRecord`) no `LlmCall` do domínio (com a versão dos prompts)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llm_gateway.client import BatchGatewayClient, CallRecord, GatewayClient, GatewayConfig, short_hash
from llm_gateway.contract import Provider

from atest.domain import LlmCall

if TYPE_CHECKING:
    from atest.application.settings import Settings

__all__ = ["BatchClient", "ProviderClient", "gateway_config", "short_hash"]


def gateway_config(cfg: Settings) -> GatewayConfig:
    """Opções do gateway a partir de [llm], [batch], [observability] e da pasta de cache."""
    llm, b = cfg.llm, cfg.batch
    return GatewayConfig(
        default_provider=llm.default_provider,
        effort=llm.effort,
        timeout_s=llm.timeout_s,
        max_retries=llm.max_retries,
        provider_options=dict(llm.provider_options),
        cache_dir=cfg.cache_dir if llm.use_disk_cache else None,
        refresh_cache=llm.refresh_cache,
        batch_collect_window_s=b.batch_collect_window_s,
        batch_poll_interval_s=b.batch_poll_interval_s,
        batch_max_hours=b.batch_max_hours,
        heartbeat_s=cfg.observability.heartbeat_s,
    )


# --------------------------------------------------------------------------- adaptadores do llm_gateway
class ProviderClient(GatewayClient):
    """Cliente síncrono do gateway com as opções do `Settings`; o rastro sai como `LlmCall`."""

    def __init__(self, cfg: Settings, instances: dict[str, Provider] | None = None):
        """
        Args:
            cfg: configuração do ambiente ([llm], [batch], pasta de cache, versão dos prompts).
            instances: provedores já instanciados por nome (testes); None usa o registro de provedores.
        """
        self.cfg = cfg
        super().__init__(gateway_config(cfg), instances)

    def record(self, rec: CallRecord) -> LlmCall:
        """O registro do gateway como `LlmCall`, com a versão dos prompts ([prompts.version])."""
        return LlmCall(**vars(rec), prompt_version=self.cfg.prompts.version)


class BatchClient(ProviderClient, BatchGatewayClient):
    """Cliente que junta as chamadas de vários chamados e envia cada rodada como um lote assíncrono."""


