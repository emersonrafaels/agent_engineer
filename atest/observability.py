"""Observabilidade do Atest.AI: eventos estruturados (JSON por linha) com contexto de execução, chamado e etapa.

A mecânica é da lib reutilizável `obslog` (contexto, eventos, formatadores); aqui ficam só as escolhas do Atest.AI:
o logger "atest", os campos de contexto (run, ticket, stage) e o texto em português de cada evento (`humanize`).

Cada evento relevante (início/fim de etapa, chamada ao modelo, lote enviado, erro, feedback) vira uma linha em
output/logs/atest.jsonl, pronta para ser lida por qualquer ferramenta de logs (Datadog, Splunk, ELK, CloudWatch).

No terminal, os mesmos eventos aparecem em português, uma linha por evento, para acompanhar a análise ao vivo:
início e fim de cada chamado e etapa, cada chamada ao modelo (tempo, tokens, custo) e, enquanto se espera o modelo
ou um lote, um aviso periódico ("ainda aguardando há 60 s") que vira alerta de possível travamento.
"""

from __future__ import annotations

from contextlib import AbstractContextManager
from pathlib import Path
from typing import TYPE_CHECKING, Any

import obslog

if TYPE_CHECKING:
    from .config import Settings

# loggers que escrevem nos destinos do Atest.AI: o do app e os das libs reutilizáveis
LOGGERS = ("atest", "llm_gateway", "imaging")

_events = obslog.EventLogger("atest")
log = _events.logger
event = _events.event
waiting = _events.waiting


STAGE_PT = {
    "checklist": "Checklist",
    "scope": "Escopo",
    "related": "Chamados da agência",
    "quote": "Orçamento",
    "contract": "Contrato",
    "photos": "Fotos",
    "documents": "Documentos",
    "coherence": "Categoria e solução",
    "score": "Score",
    "assessment": "Parecer",
}
LEVEL_PT = {
    "DEBUG": "DEBUG",
    "INFO": "INFO",
    "WARNING": "AVISO",
    "ERROR": "ERRO",
    "CRITICAL": "ERRO",
}


def _num(v: Any, digits: int = 1) -> str:
    """Número no formato brasileiro (1.234,5)."""
    try:
        return (
            f"{float(v):,.{digits}f}".replace(",", "X")
            .replace(".", ",")
            .replace("X", ".")
        )
    except (TypeError, ValueError):
        return str(v)


def _task(name: str | None) -> str:
    from .formatting import TASK_PT

    return TASK_PT.get(name or "", (name or "").replace("_", " "))


def _rec(value: str | None) -> str:
    from .domain import Recommendation

    try:
        return Recommendation(value).label
    except ValueError:
        return str(value)


def humanize(name: str, f: dict[str, Any]) -> str:
    """Texto em português de um evento, para o terminal. Evento sem texto próprio sai como nome + campos."""
    stage = STAGE_PT.get(f.get("_stage") or "", f.get("_stage") or "")
    model = str(f.get("model", "")).split(":")[-1]
    if name == "run_start":
        return f"=== Execução iniciada: {f.get('tickets')} chamado(s), modo {f.get('mode')}, envio {f.get('batch_mode')}, fase {f.get('phase')}"
    if name == "run_end":
        return (
            f"=== Execução concluída: {f.get('assessments')} parecer(es), {f.get('errors')} erro(s), "
            f"{_num(f.get('input_tokens'), 0)} tokens de entrada, {_num(f.get('output_tokens'), 0)} de saída, US$ {_num(f.get('cost_usd'), 4)}"
        )
    if name == "ticket_start":
        from .domain import current_catalog

        category = current_catalog().label("categories", str(f.get("category", "")))
        return f"Início da análise (esteira {f.get('workstream')}, categoria {category}, modo {f.get('mode')})"
    if name == "ticket_end":
        score = "sem score" if f.get("score") is None else f"score {f.get('score')}"
        n = len(f.get("findings") or [])
        cost, dur = _num(f.get("cost_usd"), 4), _num(f.get("duration_s"))
        return f"Fim da análise: {_rec(f.get('recommendation'))} · {score} · {n} tipo(s) de apontamento · US$ {cost} · {dur} s"
    if name == "stage_start":
        return f"Etapa {stage}: iniciada"
    if name == "stage_end":
        return f"Etapa {stage} concluída em {_num(f.get('duration_s'))} s"
    if name == "stage_error":
        return f"Etapa {stage} FALHOU após {_num(f.get('duration_s'))} s"
    if name == "llm_request":
        extra = ", ".join(
            x
            for x in (
                f"{f['images']} imagem(ns)" if f.get("images") else "",
                f"{f['documents']} PDF(s)" if f.get("documents") else "",
            )
            if x
        )
        limit = (
            f"limite {_num(float(f['timeout_s']) / 60)} min"
            if f.get("timeout_s")
            else ""
        )
        extra = ", ".join(x for x in (extra, limit) if x)
        return f"{_task(f.get('task'))}: chamando {model}{f' ({extra})' if extra else ''}..."
    if name == "llm_waiting":
        msg = f"{_task(f.get('task'))}: ainda aguardando {model} há {_num(f.get('elapsed_s'), 0)} s"
        return msg + (
            " (possível travamento: confira a conexão e o provedor)"
            if f.get("stalled")
            else ""
        )
    if name == "llm_call":
        if f.get("simulated"):
            return f"{_task(f.get('task'))}: resposta simulada em {_num(f.get('duration_s'))} s"
        origin = (
            " (do cache)"
            if f.get("from_cache")
            else " (via lote)" if f.get("via_batch") else ""
        )
        return (
            f"{_task(f.get('task'))}: resposta de {model} em {_num(f.get('duration_s'))} s{origin} · "
            f"{_num(f.get('input_tokens'), 0)} tokens de entrada, {_num(f.get('output_tokens'), 0)} de saída · US$ {_num(f.get('cost_usd'), 4)}"
        )
    if name == "llm_truncated_retry":
        return (
            f"{_task(f.get('task'))}: resposta cortada no limite de {_num(f.get('max_tokens'), 0)} tokens; "
            f"tentando de novo com {_num(f.get('retry_max_tokens'), 0)}"
        )
    if name == "llm_fallback":
        return f"{_task(f.get('task'))}: {model} falhou ({f.get('error')}); tentando {str(f.get('fallback', '')).split(':')[-1]}"
    if name == "iara_rate_limited":
        return (
            f"{_task(f.get('task'))}: limite de uso da IARA atingido em {model}; as chamadas deste modelo esperam "
            f"{_num(f.get('wait_s'), 0)} s (recusa nº {f.get('attempt')})"
        )
    if name == "iara_json_mode_fallback":
        return f"{_task(f.get('task'))}: resposta da IARA fora do formato ({f.get('reason')}); repetindo em modo {f.get('to_mode')}"
    if name == "iara_bad_output":
        return (
            f"{_task(f.get('task'))}: resposta da IARA ilegível ({f.get('detail')}, modo {f.get('mode')}); "
            "a resposta bruta foi gravada em output/logs/atest.jsonl (evento iara_bad_output)"
        )
    if name == "iara_truncated":
        if f.get("clamped"):
            return (
                f"{_task(f.get('task'))}: a IARA cortou a resposta de {model} em {_num(f.get('completion_tokens'), 0)} "
                f"de {_num(f.get('max_tokens'), 0)} tokens pedidos (o modelo/backend limita a saída abaixo do pedido)"
            )
        return (
            f"{_task(f.get('task'))}: resposta de {model} cortada pela IARA no limite de "
            f"{_num(f.get('max_tokens'), 0)} tokens"
        )
    if name == "quote_chunked":
        if f.get("proactive"):
            return f"Conferência do orçamento: {f.get('items')} itens, conferidos em {f.get('chunks')} lotes"
        return (
            f"Conferência do orçamento: lote de {f.get('items')} itens cortado no limite de saída "
            f"({f.get('error')}); refazendo em {f.get('chunks')} partes"
        )
    if name == "photos_retry":
        return f"Análise das fotos falhou ({f.get('error')}); tentando de novo"
    if name == "photos_chunked":
        if f.get("proactive"):
            return f"Análise das fotos: {f.get('photos')} fotos, analisadas em {f.get('chunks')} lotes"
        return f"Análise das {f.get('photos')} fotos falhou; tentando em {f.get('chunks')} lotes menores"
    if name == "photos_chunk_split":
        return f"Análise das fotos: lote {f.get('chunk')} ({f.get('photos')} fotos) falhou ({f.get('error')}); refazendo em lotes menores"
    if name == "attachments_chunked":
        return f"Identificação dos anexos: {f.get('attachments')} anexos, identificados em {f.get('chunks')} lotes"
    if name == "attachments_split":
        return f"Identificação dos anexos: lote de {f.get('attachments')} falhou ({f.get('error')}); dividindo ao meio"
    if name == "documents_chunked":
        return f"Leitura dos documentos: {f.get('documents')} documentos, lidos em {f.get('chunks')} lotes"
    if name == "photos_degraded":
        return f"Fotos não analisadas ({f.get('error')}): o chamado segue com confiança reduzida para conferência manual"
    if name == "photos_quantity_unchecked":
        return f"Análise das fotos: o modelo não contou os itens {f.get('items')}; registrado nas observações do parecer"
    if name == "quote_coverage_incomplete":
        return f"Conferência do orçamento: serviços pedidos sem conferência do modelo ({'; '.join(f.get('missing') or [])})"
    if name == "documents_retry":
        return f"Leitura dos documentos falhou ({f.get('error')}); tentando de novo"
    if name == "documents_degraded":
        return f"Documentos não lidos ({f.get('error')}): o chamado segue com confiança reduzida"
    if name == "coherence_retry":
        return f"Conferência de categoria e solução falhou ({f.get('error')}); tentando de novo"
    if name == "coherence_degraded":
        return f"Categoria e solução não conferidas ({f.get('error')}): o chamado segue com confiança reduzida"
    if name == "batch_sent":
        tasks = ", ".join(_task(t) for t in f.get("tasks") or [])
        return f"Lote {f.get('batch_id')} enviado a {f.get('provider')}: {f.get('requests')} pedido(s) ({tasks})"
    if name == "batch_waiting":
        return f"Lote {f.get('batch_id')} ainda em processamento há {_num(float(f.get('elapsed_s', 0)) / 60)} min"
    if name == "batch_done":
        return f"Lote {f.get('batch_id')} concluído em {_num(f.get('duration_s'))} s"
    fields = {k: v for k, v in f.items() if not k.startswith("_") and k != "event"}
    return (
        f"{name} " + " ".join(f"{k}={v}" for k, v in fields.items()) if fields else name
    )


class ConsoleFormatter(obslog.ConsoleFormatter):
    """Linha curta e legível para o terminal: hora, nível, [chamado] e o evento em português."""

    def __init__(self):
        super().__init__(humanize=humanize, subject="ticket", level_names=LEVEL_PT)


def configure_logging(cfg: Settings) -> Path | None:
    """Configura os loggers do Atest.AI (arquivo JSON lines e/ou console). Devolve o caminho do arquivo, se houver."""
    o = cfg.observability
    return obslog.configure(
        LOGGERS,
        level=o.level,
        json_path=cfg.logs_dir / "atest.jsonl" if o.log_json else None,
        console=ConsoleFormatter() if o.log_console else None,
        console_level=o.console_level,  # INFO: acompanha a análise ao vivo; WARNING: só avisos e erros
    )


def context(run: str | None = None, ticket: str | None = None) -> AbstractContextManager[None]:
    """Associa a execução e o chamado a todos os eventos registrados dentro do bloco."""
    return obslog.bind(run=run, ticket=ticket)


def timed_stage(name: str, durations: dict[str, float]) -> AbstractContextManager[None]:
    """Mede e registra a duração de uma etapa do pipeline (eventos stage_start, stage_end e stage_error)."""
    return _events.timed("stage", name, durations)


def current(field: str) -> Any:
    """Campo de contexto em vigor ("run", "ticket" ou "stage"), ou None."""
    return obslog.fields().get(field)


__all__ = [
    "ConsoleFormatter",
    "configure_logging",
    "context",
    "current",
    "event",
    "humanize",
    "log",
    "timed_stage",
    "waiting",
]
