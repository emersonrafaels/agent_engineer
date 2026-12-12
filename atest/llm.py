"""Camada de LLM do Atest.AI sobre a lib reutilizável `llm_gateway`.

- `LlmClient`: a porta que o pipeline usa (provedores, lote ou simulado).
- `ProviderClient` / `BatchClient`: adaptadores do `llm_gateway` (`GatewayClient` / `BatchGatewayClient`) para o
  Atest.AI: leem as opções do `Settings` e devolvem o rastro de cada chamada como `LlmCall` (domínio).
  Roteamento "provedor:modelo", cache em disco, contingência e lote são do gateway.
- `SimulatedClient` (simulated.py): responde pelo gabarito.
- `LlmSession`: o que as etapas usam; escolhe o modelo por tarefa, calcula custo, registra rastro e log.
"""

from __future__ import annotations

import logging
from contextlib import nullcontext
from typing import TYPE_CHECKING, Any, Protocol, TypeVar

from llm_gateway.client import BatchGatewayClient, CallRecord, GatewayClient, GatewayConfig, short_hash
from llm_gateway.deadline import LlmTimeout, TimeoutPolicy, run_with_deadline
from pydantic import BaseModel

from . import providers
from .costs import CostCalculator
from .domain import LlmCall
from .formatting import plain_language
from .observability import event, waiting
from .providers import Part, Provider, ProviderError

if TYPE_CHECKING:
    from .config import Settings

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

# teto da nova tentativa quando a resposta é cortada no limite de tokens de saída
MAX_OUTPUT_TOKENS = 16000
LlmError = ProviderError

__all__ = [
    "MAX_OUTPUT_TOKENS",
    "BatchClient",
    "LlmClient",
    "LlmError",
    "LlmSession",
    "LlmTimeout",
    "ProviderClient",
    "call_timeout",
    "gateway_config",
    "run_with_deadline",
    "short_hash",
]


def timeout_policy(cfg: Settings) -> TimeoutPolicy:
    """Coeficientes do tempo limite de [llm]."""
    llm = cfg.llm
    return TimeoutPolicy(
        base_s=llm.timeout_base_s,
        per_image_s=llm.timeout_per_image_s,
        per_document_s=llm.timeout_per_document_s,
        per_1k_tokens_s=llm.timeout_per_1k_tokens_s,
        min_s=llm.timeout_min_s,
        max_s=llm.timeout_max_s,
    )


def call_timeout(cfg: Settings, images: int = 0, documents: int = 0, max_tokens: int = 4000) -> float:
    """Limite de cada tentativa, pelo tamanho do pedido: muitas fotos ou PDFs e respostas longas ganham mais tempo.

    Fórmula: base + imagens × s/imagem + documentos × s/documento + (max_tokens / 1000) × s/1k tokens, limitada
    entre [llm.timeout_min_s] e [llm.timeout_max_s] (ver `llm_gateway.deadline.TimeoutPolicy`).

    Returns:
        Tempo limite em segundos, arredondado a uma casa.
    """
    return timeout_policy(cfg).limit(images, documents, max_tokens)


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


class LlmClient(Protocol):
    """Contrato dos clientes de LLM usados pelo pipeline (provedores, lote ou simulado)."""

    simulated: bool
    via_batch: bool

    def structured(
        self,
        *,
        task: str,
        system: str,
        parts: list[Part],
        output: type[T],
        model: str,
        max_tokens: int,
        meta: dict[str, Any],
        fallback: str | None = None,
        timeout_s: float | None = None,
    ) -> tuple[T, LlmCall]:
        """Faz uma chamada com saída estruturada e devolve o objeto validado e o registro da chamada.

        Args:
            task: nome da tarefa (ex.: "scope", "photos"), usado no cache, no log e na escolha do prompt.
            system: prompt de sistema.
            parts: conteúdo do pedido (texto, imagens e PDFs).
            output: modelo Pydantic esperado na resposta.
            model: "provedor:modelo" (sem prefixo, vale [llm.default_provider]).
            max_tokens: limite de tokens de saída.
            meta: dados extras de rastreio (ex.: id do chamado, anexos enviados).
            fallback: modelo de contingência, usado em erro transitório; None desliga.
            timeout_s: limite de cada tentativa no provedor; None usa o padrão do SDK.

        Returns:
            (objeto validado do tipo `output`, registro da chamada com tokens, tempo, modelo e hashes).
        """
        ...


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


# --------------------------------------------------------------------------- sessão por chamado
class LlmSession:
    """Chamadas de um único chamado: escolhe o modelo da tarefa, calcula o custo e guarda o rastro.

    Attributes:
        client: cliente de LLM compartilhado (provedor, lote ou simulado).
        cfg: configuração (prompts, modelos, limites de tempo).
        ticket_id: id do chamado, enviado em `meta` de cada chamada.
        costs: conversão de tokens em custo.
        calls: rastro de todas as chamadas feitas para o chamado, na ordem; vai para o parecer.
    """

    def __init__(self, client: LlmClient, cfg: Settings, ticket_id: str):
        """
        Args:
            client: cliente de LLM usado nas chamadas.
            cfg: configuração do ambiente.
            ticket_id: id do chamado analisado.
        """
        self.client = client
        self.cfg = cfg
        self.ticket_id = ticket_id
        self.costs = CostCalculator(cfg)
        self.calls: list[LlmCall] = []

    def system(self, task: str) -> str:
        """Prompt de sistema da tarefa (config/prompts.toml, em português), depois do preâmbulo comum de engenheiro.

        Args:
            task: nome da tarefa; precisa existir um campo de mesmo nome em [prompts].

        Returns:
            [prompts.engineer] + linha em branco + prompt da tarefa (só o da tarefa, se o preâmbulo estiver vazio).
        """
        # Preâmbulo comum a todas as tarefas (o papel de engenheiro) + o prompt específico da tarefa.
        engineer = self.cfg.prompts.engineer.strip()
        task_prompt = getattr(self.cfg.prompts, task).strip()
        return f"{engineer}\n\n{task_prompt}" if engineer else task_prompt

    def model_for_task(self, task: str, fast: bool) -> tuple[str, str | None]:
        """Modelo da tarefa (sobrescrita em [models.tasks] ou o papel principal/rápido) e o de contingência do papel.

        Args:
            task: nome da tarefa.
            fast: True usa o papel "fast" ([models.fast]); False, o "main" ([models.main]).

        Returns:
            (modelo a usar, modelo de contingência do papel ou None).
        """
        role = "fast" if fast else "main"
        # Sobrescrita por tarefa em [models.tasks] vence; senão, o modelo do papel (principal ou rápido).
        model = self.cfg.models.tasks.get(task) or getattr(self.cfg.models, role)
        return model, self.cfg.models.fallback.get(role) or None

    def ask(
        self,
        task: str,
        parts: list[Part],
        output: type[T],
        *,
        system: str | None = None,
        fast: bool = False,
        max_tokens: int = 4000,
        meta: dict[str, Any] | None = None,
    ) -> T:
        """Pede uma saída estruturada para a tarefa, com o modelo da tarefa, custo e registro no log.

        Resposta cortada no limite de tokens de saída: uma nova tentativa com o dobro do limite (até MAX_OUTPUT_TOKENS).

        Args:
            task: nome da tarefa (define o prompt de sistema e o modelo, salvo sobrescrita).
            parts: conteúdo do pedido (texto, imagens e PDFs).
            output: modelo Pydantic esperado na resposta.
            system: prompt de sistema; None usa `self.system(task)`.
            fast: True usa o modelo rápido; False, o principal.
            max_tokens: limite de tokens de saída da primeira tentativa.
            meta: dados extras de rastreio, somados ao id do chamado.

        Returns:
            O objeto validado do tipo `output`, com os textos livres em linguagem simples (`plain_language`).

        Raises:
            ProviderError: erro do provedor (inclusive `LlmTimeout`) que a nova tentativa não resolveu.
        """
        try:
            return self._ask(
                task,
                parts,
                output,
                system=system,
                fast=fast,
                max_tokens=max_tokens,
                meta=meta,
            )
        except providers.ProviderError as e:
            # Só a resposta cortada no limite de saída ganha nova tentativa, com o dobro do limite (até o teto).
            bigger = min(MAX_OUTPUT_TOKENS, 2 * max_tokens)
            if not e.truncated or bigger <= max_tokens:
                raise
            event(
                "llm_truncated_retry",
                logging.WARNING,
                task=task,
                max_tokens=max_tokens,
                retry_max_tokens=bigger,
            )
            return self._ask(
                task,
                parts,
                output,
                system=system,
                fast=fast,
                max_tokens=bigger,
                meta=meta,
            )

    def _ask(
        self,
        task: str,
        parts: list[Part],
        output: type[T],
        *,
        system: str | None,
        fast: bool,
        max_tokens: int,
        meta: dict[str, Any] | None,
    ) -> T:
        """Uma tentativa de `ask`: escolhe o modelo, aplica o limite de tempo, calcula o custo e registra a chamada.

        Variáveis principais:
            limit: limite de cada tentativa no provedor (`call_timeout`, pelo tamanho do pedido).
            deadline: limite do vigia, com folga para uma nova tentativa do SDK (2 × limit + até 15 s).
            watched: só chamadas síncronas de verdade têm vigia; simulado e lote não (o lote leva horas).
            stalled: batidas do aviso "ainda aguardando" até o log marcar possível travamento.

        Os argumentos passados ao client.structured:
            system: prompt de sistema informado ou o da tarefa (`self.system`).
            meta: id do chamado + dados extras de rastreio.
            fallback: modelo de contingência do papel (principal ou rápido).
            timeout_s: `limit`, o limite de cada tentativa no provedor.
        """
        model, fallback = self.model_for_task(task, fast)
        # Quantos anexos vão no pedido: entram no cálculo do tempo limite.
        images = sum(isinstance(p, providers.ImagePart) for p in parts)
        docs = sum(isinstance(p, providers.DocumentPart) for p in parts)
        # no terminal: "chamando..." e, se demorar, "ainda aguardando há N s" (no simulado não há chamada de verdade)
        beat = self.cfg.observability.heartbeat_s
        # limite pelo tamanho do pedido; o vigia dá uma nova tentativa de folga e não vale no envio em lote (que leva horas)
        limit = call_timeout(self.cfg, images, docs, max_tokens)
        deadline = 2 * limit + min(15, limit)
        watched = not self.client.simulated and not self.client.via_batch
        stalled = (
            max(3, int(0.6 * deadline / beat) + 1) if beat > 0 else 3
        )  # "possível travamento" perto do limite, não antes
        watch = (
            waiting(
                "llm",
                beat,
                stalled_after=stalled,
                task=task,
                model=model,
                images=images,
                documents=docs,
                timeout_s=deadline,
            )
            if watched
            else nullcontext()
        )

        def call() -> tuple[T, LlmCall]:
            return self.client.structured(
                task=task,
                system=system or self.system(task),
                parts=parts,
                output=output,
                model=model,
                max_tokens=max_tokens,
                meta={"ticket": self.ticket_id, **(meta or {})},
                fallback=fallback,
                timeout_s=limit,
            )

        # Faz a chamada: com vigia (desiste em `deadline`) no síncrono real; direta no simulado e no lote.
        with watch:
            obj, ch = (
                run_with_deadline(call, deadline, f"[{task}] O modelo")
                if watched
                else call()
            )
        # Custo só para chamadas reais: simulado e cache não consomem tokens.
        if not ch.simulated and not ch.from_cache:
            ch.cost_usd = self.costs.usd(
                ch.model,
                ch.input_tokens,
                ch.output_tokens,
                ch.cache_read_tokens,
                ch.cache_write_tokens,
                ch.via_batch,
            )
        obj = plain_language(
            obj
        )  # textos livres sem nomes internos de campos nem termos em inglês
        # Guarda o rastro (vai para o parecer) e registra a chamada no log estruturado.
        self.calls.append(ch)
        event(
            "llm_call",
            task=task,
            model=ch.model,
            resolved_model=ch.resolved_model,
            duration_s=ch.duration_s,
            input_tokens=ch.input_tokens,
            output_tokens=ch.output_tokens,
            cache_read_tokens=ch.cache_read_tokens,
            cost_usd=ch.cost_usd,
            from_cache=ch.from_cache,
            via_batch=ch.via_batch,
            simulated=ch.simulated,
            prompt_version=ch.prompt_version,
            prompt_hash=ch.prompt_hash,
        )
        return obj
