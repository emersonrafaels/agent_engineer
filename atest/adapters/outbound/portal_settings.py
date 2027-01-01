"""Seções do portal que ajustam config/settings.toml e a tabela de BDI.

Cada seção é uma lista de caminhos permitidos do `Settings` (`PATHS`). O portal guarda só o que difere do arquivo; o
resto continua seguindo o TOML do ambiente (ou a planilha, no BDI). Chave de API, pastas, endereço do servidor, modo e
ação de execução, logs e usuários iniciais não têm caminho aqui de propósito: só o arquivo muda.

Quem versiona, grava e aplica é o `admin_store`; aqui ficam o formato, a validação e os textos.
"""

from __future__ import annotations

from typing import Any

import llm_gateway as providers
from pydantic import ValidationError

from atest.adapters.outbound import bdi_reference
from atest.application.settings import Settings
from atest.domain.formatting import pt_validation_error
from atest.domain.models import region_key

IARA = "llm.provider_options.iara"
PATHS: dict[str, tuple[str, ...]] = {
    "models": (
        "models.main",
        "models.fast",
        "models.tasks",
        "models.fallback",
        "panel.providers",
        f"{IARA}.json_mode",
        f"{IARA}.pdf_mode",
    ),
    "waiver": ("pipeline.documents_waived_without_images",),  # editada na página do checklist
    "execution": (
        "pipeline.phase",
        "pipeline.parallel",
        "pipeline.related_skip_datasets",
        "llm.effort",
        "llm.max_retries",
        "llm.timeout_base_s",
        "llm.timeout_per_image_s",
        "llm.timeout_per_document_s",
        "llm.timeout_per_1k_tokens_s",
        "llm.timeout_min_s",
        "llm.timeout_max_s",
        "llm.image_max_side",
        "llm.max_images_per_call",
        "llm.use_disk_cache",
        "batch.kind",
        "batch.batch_collect_window_s",
        "batch.batch_poll_interval_s",
        "batch.batch_max_hours",
        f"{IARA}.max_concurrent",
        f"{IARA}.rate_limit_max_wait_s",
    ),
    "costs": ("costs.usd_brl_rate", "costs.batch_discount", "costs.prices"),
    "quality": (
        "validation.dataset",
        "validation.accuracy_min",
        "validation.kappa_min",
        "validation.finding_f1_min",
        "validation.score_error_max",
        "validation.bootstrap_samples",
        "admin.session_hours",
        "admin.max_failed_logins",
        "admin.lockout_minutes",
    ),
}
# Opções da IARA não têm schema no Settings (dict livre): padrão de quando o arquivo não traz a chave.
IARA_DEFAULTS = {"json_mode": "json_schema", "pdf_mode": "file", "max_concurrent": 0, "rate_limit_max_wait_s": 300}
IARA_CHOICES = {"json_mode": ("json_schema", "json_object", "prompt"), "pdf_mode": ("file", "text")}

TASK_PT = {  # as tarefas de config/prompts.toml, com o nome que a tela mostra
    "identify_attachments": "Identificação dos anexos",
    "scope": "Leitura do escopo",
    "related_tickets": "Chamados da agência",
    "quote_review": "Orçamento",
    "contract_check": "Conferência com o contrato",
    "contract_extraction": "Extração do contrato (PDF)",
    "photos": "Análise das fotos",
    "documents": "Leitura dos documentos (OCR)",
    "coherence": "Categoria e solução",
    "assessment": "Redação do parecer",
}
TASKS = tuple(TASK_PT)
IMAGE_TASKS = ("identify_attachments", "photos", "documents")  # mandam imagem: modelo só de texto falha
EFFORTS = ("", "low", "medium", "high", "xhigh", "max")
PRICE_FIELDS = ("input", "output", "cache_write", "cache_read")
WORKSTREAM_KEYS = ("SETA", "SISR", "*")  # "*" = linha sem esteira: vale para as duas
BDI_MAX = 5.0  # acima disso é erro de digitação (125 no lugar de 1,25)

LABEL_PT: dict[str, str] = {
    "models.main": "Modelo principal",
    "models.fast": "Modelo rápido",
    "models.tasks": "Modelo da tarefa",
    "models.fallback": "Modelo de contingência",
    "panel.providers": "Provedor",
    f"{IARA}.json_mode": "IARA: formato da resposta",
    f"{IARA}.pdf_mode": "IARA: envio de PDF",
    "pipeline.phase": "Fase padrão",
    "pipeline.parallel": "Chamados em paralelo",
    "pipeline.related_skip_datasets": "Conjuntos fora da comparação de agência",
    "pipeline.documents_waived_without_images": "Documentos não cobrados sem nenhuma imagem",
    "llm.effort": "Esforço de raciocínio",
    "llm.max_retries": "Novas tentativas",
    "llm.timeout_base_s": "Tempo por chamada: base (s)",
    "llm.timeout_per_image_s": "Tempo por chamada: por imagem (s)",
    "llm.timeout_per_document_s": "Tempo por chamada: por PDF (s)",
    "llm.timeout_per_1k_tokens_s": "Tempo por chamada: por mil tokens (s)",
    "llm.timeout_min_s": "Tempo por chamada: mínimo (s)",
    "llm.timeout_max_s": "Tempo por chamada: máximo (s)",
    "llm.image_max_side": "Tamanho máximo da imagem (px)",
    "llm.max_images_per_call": "Imagens por chamada",
    "llm.use_disk_cache": "Reaproveitar respostas salvas",
    "batch.kind": "Envio padrão",
    "batch.batch_collect_window_s": "Lote: espera para juntar (s)",
    "batch.batch_poll_interval_s": "Lote: intervalo de consulta (s)",
    "batch.batch_max_hours": "Lote: prazo máximo (h)",
    f"{IARA}.max_concurrent": "IARA: chamadas ao mesmo tempo",
    f"{IARA}.rate_limit_max_wait_s": "IARA: espera pela cota (s)",
    "costs.usd_brl_rate": "Cotação do dólar (R$)",
    "costs.batch_discount": "Desconto do lote",
    "costs.prices": "Preço de",
    "validation.dataset": "Conjunto do portão",
    "validation.accuracy_min": "Acurácia mínima",
    "validation.kappa_min": "Kappa mínimo",
    "validation.finding_f1_min": "F1 mínimo dos apontamentos",
    "validation.score_error_max": "Erro máximo do score",
    "validation.bootstrap_samples": "Amostras do intervalo de confiança",
    "admin.session_hours": "Duração da sessão (h)",
    "admin.max_failed_logins": "Tentativas de login antes do bloqueio",
    "admin.lockout_minutes": "Bloqueio de login (min)",
}
SUB_PT = {
    "main": "principal",
    "fast": "rápido",
    "label": "nome",
    "enabled": "no seletor",
    "input": "entrada",
    "output": "saída",
    "cache_write": "gravação de cache",
    "cache_read": "leitura de cache",
}
# códigos que aparecem como valor no histórico
VALUE_PT: dict[str, dict[str, str]] = {
    "pipeline.documents_waived_without_images": {
        "completion_certificate_doc": "termo de conclusão",
        "technical_report_doc": "relatório técnico",
        "price_reference_doc": "referência de preço",
    },
    "llm.effort": {"low": "baixo", "medium": "médio", "high": "alto", "xhigh": "muito alto", "max": "máximo"},
    "batch.kind": {"sync": "síncrono", "batch": "em lote"},
    f"{IARA}.json_mode": {"json_schema": "esquema", "json_object": "JSON livre", "prompt": "só pelo prompt"},
    f"{IARA}.pdf_mode": {"file": "enviar o arquivo", "text": "extrair o texto"},
}


class PortalSettingError(ValueError):
    """Valor recusado numa das seções deste módulo (mensagem em português, para a tela)."""


# ============================================================================ dicionários
def deep_merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    """`base` com as chaves de `over` por cima, nível a nível (listas e valores simples substituem)."""
    out = dict(base)
    for k, v in over.items():
        out[k] = (
            deep_merge(out[k], v)
            if isinstance(v, dict) and isinstance(out.get(k), dict)
            else v
        )
    return out


def diff_from(base: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    """Só as chaves de `data` que diferem de `base`, na mesma estrutura aninhada."""
    out: dict[str, Any] = {}
    for k, v in data.items():
        b = base.get(k)
        if isinstance(v, dict) and isinstance(b, dict):
            sub = diff_from(b, v)
            if sub:
                out[k] = sub
        elif v != b:
            out[k] = v
    return out


_MISSING = object()


def _get(data: dict[str, Any], path: str) -> Any:
    node: Any = data
    for key in path.split("."):
        if not isinstance(node, dict) or key not in node:
            return _MISSING
        node = node[key]
    return node


def _put(data: dict[str, Any], path: str, value: Any) -> None:
    *parents, leaf = path.split(".")
    for key in parents:
        data = data.setdefault(key, {})
    data[leaf] = value


# ============================================================================ seções do settings.toml
def paths_of(section: str, cfg: Settings) -> list[str]:
    """Caminhos da seção que existem nesta configuração (os da IARA só com [llm.provider_options.iara])."""
    return [p for p in PATHS[section] if not p.startswith(IARA) or "iara" in cfg.llm.provider_options]


def settings_data(section: str, cfg: Settings) -> dict[str, Any]:
    """Valores da seção em `cfg`, aninhados como no TOML."""
    dump = cfg.model_dump(mode="json", include={p.split(".", 1)[0] for p in PATHS[section]})
    out: dict[str, Any] = {}
    for path in paths_of(section, cfg):
        value = _get(dump, path)
        _put(out, path, IARA_DEFAULTS[path.rsplit(".", 1)[1]] if value is _MISSING else value)
    return out


def merge_settings(section: str, cfg: Settings, saved: dict[str, Any]) -> dict[str, Any]:
    """Valores do arquivo com o que o portal mudou por cima.

    Ignora o que não é desta seção, e o que sobrou de um provedor ou preço que saiu do arquivo depois de ajustado (o
    portal guarda só o campo mudado, que sozinho não forma um registro).
    """
    base = settings_data(section, cfg)
    merged = deep_merge(base, saved)
    out: dict[str, Any] = {}
    for path in paths_of(section, cfg):
        value = _get(merged, path)
        if path == "panel.providers":
            value = {k: v for k, v in value.items() if k in cfg.panel.providers}
        elif path == "costs.prices":
            value = {k: v for k, v in value.items() if isinstance(v, dict) and set(PRICE_FIELDS) <= set(v)}
        _put(out, path, value)
    return out


def settings_changes(section: str, cfg: Settings, saved: dict[str, Any]) -> dict[str, Any]:
    """Mudanças por caminho pontilhado para `Settings.with_overrides`."""
    data = merge_settings(section, cfg, saved)
    return {path: _get(data, path) for path in paths_of(section, cfg)}


def validate_settings(section: str, data: dict[str, Any], base: Settings) -> dict[str, Any]:
    """Valida a seção dentro da configuração inteira e devolve os valores normalizados.

    Raises:
        PortalSettingError: chave que o portal não muda, valor fora do limite ou combinação que não funciona.
    """
    template = settings_data(section, base)
    _refuse_unknown(section, template, data)
    full = deep_merge(template, data)
    if section == "costs":
        for model, price in full["costs"]["prices"].items():
            if not model.strip():
                raise PortalSettingError("Há um preço sem o nome do modelo.")
            if not isinstance(price, dict) or any(price.get(f) in (None, "") for f in PRICE_FIELDS):
                raise PortalSettingError(f"Preço de {model}: preencha entrada, saída, gravação e leitura de cache (0 se não houver).")
    try:
        cfg = base.with_overrides(**{p: _get(full, p) for p in paths_of(section, base)})
    except ValidationError as e:
        raise PortalSettingError(f"Valor inválido: {pt_validation_error(e.errors())}") from e
    except (KeyError, TypeError, AttributeError) as e:
        raise PortalSettingError(f"Formato inválido na seção: {e}") from e
    if section == "models":
        _check_models(cfg)
    if section == "execution":
        _check_execution(cfg)
    _check_iara(cfg)
    out = settings_data(section, cfg)
    if section == "models":  # vazio = segue o principal ou o rápido; só fica gravado para apagar o que o arquivo define
        for kind in ("tasks", "fallback"):
            known = template["models"][kind]
            out["models"][kind] = {k: v for k, v in out["models"][kind].items() if v or k in known}
    return out


def _refuse_unknown(section: str, template: dict[str, Any], data: dict[str, Any]) -> None:
    """Recusa chave que a seção não cobre: o portal não é caminho para mudar o resto do arquivo (ex.: pastas)."""
    free = {"models.tasks", "models.fallback", "panel.providers", "costs.prices"}  # conferidos pelo schema e por _check_*

    def walk(known: dict[str, Any], sent: Any, prefix: str) -> None:
        if not isinstance(sent, dict):
            raise PortalSettingError(f"Formato inválido em '{prefix.rstrip('.') or section}'.")
        for k, v in sent.items():
            path = f"{prefix}{k}"
            if k not in known:
                raise PortalSettingError(f"'{path}' não pode ser mudado pelo portal.")
            if isinstance(known[k], dict):
                if path in free:
                    if not isinstance(v, dict):
                        raise PortalSettingError(f"Formato inválido em '{path}'.")
                else:
                    walk(known[k], v, f"{path}.")

    walk(template, data, "")
    extra = set((data.get("panel") or {}).get("providers") or {}) - set((template.get("panel") or {}).get("providers") or {})
    if extra:
        raise PortalSettingError(f"Provedor fora de [panel.providers] em config/settings.toml: {', '.join(sorted(extra))}.")


def _check_models(cfg: Settings) -> None:
    m, default = cfg.models, cfg.llm.default_provider
    text_only = {
        f"{prov}:{name}" for prov, opts in cfg.llm.provider_options.items() for name in opts.get("text_only") or ()
    }

    def check(model: str, where: str, images: bool) -> None:
        provider, name = providers.split_model(model, default)
        if not name or any(c.isspace() for c in name):
            raise PortalSettingError(f"{where}: informe o modelo no formato provedor:modelo, sem espaços.")
        if provider not in providers.PROVIDERS:
            raise PortalSettingError(
                f"{where}: provedor '{provider}' desconhecido (use {', '.join(providers.PROVIDERS)})."
            )
        if images and f"{provider}:{name}" in text_only:
            raise PortalSettingError(f"{where}: {name} não lê imagens e falharia nas fotos e nos anexos.")

    for model, where in ((m.main, "Modelo principal"), (m.fast, "Modelo rápido")):
        check(model, where, True)
    if unknown := set(m.tasks) - set(TASKS):
        raise PortalSettingError(f"Tarefa desconhecida: {', '.join(sorted(unknown))}.")
    for task, model in m.tasks.items():
        if model:
            check(model, f"Modelo da tarefa {TASK_PT[task]}", task in IMAGE_TASKS)
    if unknown := set(m.fallback) - {"main", "fast"}:
        raise PortalSettingError(f"Contingência desconhecida: {', '.join(sorted(unknown))} (use main ou fast).")
    for role, model in m.fallback.items():
        if model:
            check(model, f"Contingência do modelo {SUB_PT[role]}", True)
    for name, p in cfg.panel.providers.items():
        for role in ("main", "fast"):
            check(getattr(p, role), f"{p.label or name}, modelo {SUB_PT[role]}", p.enabled)


def _check_execution(cfg: Settings) -> None:
    if cfg.llm.effort not in EFFORTS:
        raise PortalSettingError(f"Esforço '{cfg.llm.effort}' inválido (use {', '.join(e for e in EFFORTS if e)} ou deixe no padrão).")
    if cfg.llm.timeout_min_s > cfg.llm.timeout_max_s:
        raise PortalSettingError(
            f"O tempo mínimo por chamada ({cfg.llm.timeout_min_s:g} s) precisa ser menor ou igual ao máximo ({cfg.llm.timeout_max_s:g} s)."
        )


def _check_iara(cfg: Settings) -> None:
    opts = cfg.llm.provider_options.get("iara") or {}
    for key, allowed in IARA_CHOICES.items():
        if opts.get(key, IARA_DEFAULTS[key]) not in allowed:
            raise PortalSettingError(f"{LABEL_PT[f'{IARA}.{key}']}: use {', '.join(allowed)}.")
    concurrent = opts.get("max_concurrent", 0)
    if isinstance(concurrent, bool) or not isinstance(concurrent, int) or not 0 <= concurrent <= 100:
        raise PortalSettingError("IARA, chamadas ao mesmo tempo: use um número inteiro de 0 (sem limite) a 100.")
    wait = opts.get("rate_limit_max_wait_s", 300)
    if isinstance(wait, bool) or not isinstance(wait, int | float) or not 0 <= wait <= 3600:
        raise PortalSettingError("IARA, espera pela cota: use de 0 a 3600 segundos.")


def describe_settings(section: str, before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """Frases com o que mudou, para o histórico."""
    out: list[str] = []
    for path in PATHS[section]:
        b, a = _get(before, path), _get(after, path)
        if b == a or a is _MISSING:
            continue
        label = LABEL_PT[path]
        if not isinstance(a, dict):
            out.append(f"{label}: {_value(path, None if b is _MISSING else b)} → {_value(path, a)}")
            continue
        b = b if isinstance(b, dict) else {}
        for k in sorted(set(a) | set(b)):
            vb, va = b.get(k), a.get(k)
            if vb == va or (not vb and not va):
                continue
            who = f"{label} {TASK_PT.get(k) or SUB_PT.get(k, k)}"
            if va is None:
                out.append(f"{who}: removido")
            elif isinstance(va, dict):
                old = vb or {}
                parts = [f"{SUB_PT.get(f, f)} {_value(path, old.get(f))} → {_value(path, v)}" for f, v in va.items() if old.get(f) != v]
                out.append(f"{who}: {', '.join(parts)}")
            else:
                out.append(f"{who}: {_value(path, vb)} → {_value(path, va)}")
    return out


def _value(path: str, v: Any) -> str:
    if v is True or v is False:
        return "sim" if v else "não"
    if isinstance(v, list):
        return ", ".join(_value(path, x) for x in v) or "nenhum"
    if v in (None, ""):
        return "padrão"
    if isinstance(v, str):
        return VALUE_PT.get(path, {}).get(v, v)
    return f"{v:g}".replace(".", ",") if isinstance(v, float) else str(v)


# ============================================================================ BDI
def bdi_base(cfg: Settings) -> dict[str, Any]:
    """Tabela de BDI da planilha: região → esteira → fator.

    Raises:
        PortalSettingError: planilha fora do formato.
    """
    try:
        _, rates = bdi_reference.load(cfg.agencies_dir, cfg.bdi_dir)
    except (bdi_reference.BdiReferenceError, OSError) as e:
        raise PortalSettingError(f"A planilha de BDI ou de agências tem um erro: {e}") from e
    out: dict[str, Any] = {}
    for r in rates:
        name = next((k for k in out if region_key(k) == region_key(r.region)), r.region)
        out.setdefault(name, {})[r.workstream.upper() or "*"] = r.factor
    return out


def bdi_agencies(cfg: Settings) -> dict[str, int]:
    """Quantas agências da base há em cada região (o nome como aparece primeiro na base)."""
    agencies, _ = bdi_reference.load(cfg.agencies_dir, cfg.bdi_dir)
    out: dict[str, int] = {}
    for a in agencies:
        name = next((k for k in out if region_key(k) == region_key(a.region)), a.region)
        out[name] = out.get(name, 0) + 1
    return out


def merge_bdi(base: dict[str, Any], saved: dict[str, Any]) -> dict[str, Any]:
    """Planilha com os ajustes do portal por cima; `null` é uma linha da planilha que o portal tirou."""
    return deep_merge(base, saved)


def validate_bdi(data: dict[str, Any], base: dict[str, Any]) -> dict[str, Any]:
    """Confere regiões, esteiras e fatores; usa o nome da planilha para a região que já existe lá.

    Raises:
        PortalSettingError: região vazia ou repetida, esteira desconhecida, fator abaixo de 1 ou alto demais.
    """
    out: dict[str, Any] = {}
    for region, row in data.items():
        name = " ".join(str(region).split())
        if not name or len(name) > 60:
            raise PortalSettingError("Toda região precisa de um nome de até 60 letras.")
        if any(region_key(k) == region_key(name) for k in out):
            raise PortalSettingError(f"A região {name} aparece duas vezes.")
        if not isinstance(row, dict) or set(row) - set(WORKSTREAM_KEYS):
            raise PortalSettingError(f"{name}: esteira desconhecida (use SETA, SISR ou as duas).")
        name = next((k for k in base if region_key(k) == region_key(name)), name)
        original, clean = base.get(name, {}), {}
        for ws in WORKSTREAM_KEYS:
            factor = row.get(ws)
            if factor is None:
                if ws in original:
                    clean[ws] = None
                continue
            if isinstance(factor, bool) or not isinstance(factor, int | float):
                raise PortalSettingError(f"{name}: o BDI precisa ser um número (ex.: 1,25).")
            if not 1 <= factor <= BDI_MAX:
                raise PortalSettingError(
                    f"{name}: BDI {factor:g} fora do limite. Ele multiplica o preço LPU, de 1 a {BDI_MAX:g} (LPU + 25% é 1,25)."
                )
            clean[ws] = float(factor)
        if clean:
            out[name] = clean
    return deep_merge(base, out)


def describe_bdi(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    def show(v: float | None) -> str:
        return "sem BDI" if v is None else f"{v:g}".replace(".", ",")

    out = []
    for region in [*before, *(r for r in after if r not in before)]:
        b, a = before.get(region, {}), after.get(region, {})
        for ws in WORKSTREAM_KEYS:
            if b.get(ws) != a.get(ws):
                out.append(f"BDI {region}, {'SETA e SISR' if ws == '*' else ws}: {show(b.get(ws))} → {show(a.get(ws))}")
    return out


__all__ = [
    "PATHS",
    "PortalSettingError",
    "bdi_agencies",
    "bdi_base",
    "deep_merge",
    "describe_bdi",
    "describe_settings",
    "diff_from",
    "merge_bdi",
    "merge_settings",
    "settings_changes",
    "settings_data",
    "validate_bdi",
    "validate_settings",
]
