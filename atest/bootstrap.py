"""Composition root do Atest.AI: o único lugar que conhece os dois lados do hexágono e liga as portas da aplicação
aos adaptadores.

- `ComponentFactory(cfg)` monta o cliente de LLM (simulado, síncrono ou Message Batches), o índice de fotos e o
  orquestrador, a partir da configuração. CLI, Lambda e painel montam tudo por ele.
- `register_defaults()` preenche `atest.application.ports.DEFAULTS` com os adaptadores de arquivo, para quem monta
  uma etapa ou um caso de uso sem passar portas (testes, scripts). O carregador da configuração o chama sob demanda.
"""

from __future__ import annotations

import logging
from pathlib import Path

from imaging import HashCache

from atest.adapters.outbound.llm import BatchClient, ProviderClient
from atest.adapters.outbound.photo_index import PhotoIndex
from atest.adapters.outbound.repository import FileTicketRepository, References
from atest.adapters.outbound.simulated_llm import SimulatedClient
from atest.adapters.outbound.stage_ports import file_ports
from atest.application.analysis import AnalysisScope
from atest.application.pipeline import Orchestrator
from atest.application.ports import DEFAULTS
from atest.application.session import LlmClient
from atest.application.settings import BatchMode, Mode, Settings

log = logging.getLogger("atest.batch")


class ComponentFactory:
    """Monta cliente de LLM, índice de fotos e orquestrador a partir da configuração."""

    _hash_caches: dict[Path, HashCache] = (
        {}
    )  # um cache por arquivo, compartilhado pelas execuções do processo (painel)

    def __init__(self, cfg: Settings):
        self.cfg = cfg

    def client(self) -> LlmClient:
        """Simulado, síncrono por provedor ou Message Batches, conforme [execution.mode] e [batch.kind].

        Returns:
            `SimulatedClient` no modo simulado; `BatchClient` no modo API com [batch.kind] = "batch";
            `ProviderClient` (síncrono) nos demais casos.

        Os argumentos passados ao SimulatedClient:
            delay_s: espera artificial por chamada ([panel.simulated_delay_s]), para o painel mostrar o progresso.
            noise: probabilidade (0–1) de cada campo do gabarito vir trocado ([validation.simulated_noise]), imitando
                erros típicos de um modelo (perder ou inventar um apontamento, ler mal uma foto) para testar a validação.
        """
        # Simulado: responde pelo gabarito, sem chamar nenhuma API (não precisa de chave nem gera custo).
        if self.cfg.execution.mode == Mode.SIMULATED:
            return SimulatedClient(
                self.cfg,
                delay_s=self.cfg.panel.simulated_delay_s,
                noise=self.cfg.validation.simulated_noise,
            )
        # Lote: junta as chamadas de todos os chamados e envia pela Message Batches API (mais barato, mais lento).
        if self.cfg.batch.kind == BatchMode.BATCH:
            return BatchClient(self.cfg)
        # Síncrono: cada chamada vai direto ao provedor do modelo.
        return ProviderClient(self.cfg)

    def hash_cache(self) -> HashCache:
        """Cache de hashes de fotos compartilhado pelo processo."""
        # Um cache por arquivo, criado na primeira vez: as execuções seguintes do painel não recalculam os hashes.
        file = self.cfg.cache_dir / "photo_hashes.json"
        if file not in self._hash_caches:
            self._hash_caches[file] = HashCache(file)
        return self._hash_caches[file]

    def photo_index(self, scope: AnalysisScope | None = None) -> PhotoIndex | None:
        """Índice de fotos do histórico e dos chamados atuais (só na Fase 2 da régua).

        Args:
            scope: chamados que entram no índice (backtest); None = todos.

        Returns:
            O índice com os hashes de todas as fotos (usando o cache de hashes do processo); None na Fase 1.

        Os argumentos passados ao PhotoIndex.from_folders:
            folders: histórico (chamados antigos) e chamados atuais, onde procurar fotos reaproveitadas.
            crops: recortes de borda ([rubric.hash_crops]) para achar a mesma foto cortada ou com moldura.
            cache: cache de hashes em disco, compartilhado pelo processo.
        """
        # Na Fase 1 da régua não há checagem de reaproveitamento: evita o custo de indexar todas as fotos.
        if self.cfg.pipeline.phase < 2:
            return None
        history = self.cfg.history_dir.resolve()
        return PhotoIndex.from_folders(
            self.cfg.history_dir,
            self.cfg.tickets_dir,
            crops=self.cfg.rubric.hash_crops,
            cache=self.hash_cache(),
            only=(
                None
                if scope is None or scope.tickets is None
                else lambda tid, folder: scope.sees(
                    tid, "history" if folder.resolve() == history else "tickets"
                )
            ),
        )

    def orchestrator(
        self, client: LlmClient | None = None, scope: AnalysisScope | None = None
    ) -> Orchestrator:
        """Orquestrador com as referências, o cliente e o índice de fotos da configuração.

        Args:
            client: cliente de LLM a usar; None cria o da configuração (ver `client`).
            scope: o que a comparação com outros chamados enxerga (backtest); None = toda a base, situação atual.

        Returns:
            Um `Orchestrator` pronto para analisar chamados.
        """
        return Orchestrator(
            self.cfg,
            References(self.cfg),
            client or self.client(),
            self.photo_index(scope),
            scope=scope,
        )


def register_defaults() -> None:
    """Liga os adaptadores padrão (arquivos de dados, clientes da configuração) às portas da aplicação."""
    DEFAULTS.stage_ports = DEFAULTS.stage_ports or file_ports
    DEFAULTS.tickets = DEFAULTS.tickets or FileTicketRepository()
    DEFAULTS.orchestrator = DEFAULTS.orchestrator or (lambda cfg: ComponentFactory(cfg).orchestrator())
