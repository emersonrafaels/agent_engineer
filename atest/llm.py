"""Atalho para o LLM do Atest.AI: a sessão por chamado (`atest.application.session`) e os clientes sobre o
`llm_gateway` (`atest.adapters.outbound.llm`). Mantido para os imports antigos."""

from llm_gateway.client import BatchGatewayClient, GatewayClient, GatewayConfig, short_hash  # noqa: F401
from llm_gateway.deadline import LlmTimeout, TimeoutPolicy, run_with_deadline  # noqa: F401

from atest.adapters.outbound.llm import BatchClient, ProviderClient, gateway_config  # noqa: F401
from atest.application.session import (  # noqa: F401
    MAX_OUTPUT_TOKENS,
    LlmClient,
    LlmError,
    LlmSession,
    call_timeout,
    timeout_policy,
)
