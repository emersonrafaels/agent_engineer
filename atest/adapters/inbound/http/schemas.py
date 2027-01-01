"""Modelos de entrada e saída da API do painel e funções auxiliares sem estado."""

from __future__ import annotations

import json
import logging
from datetime import date, datetime
from typing import Literal

import llm_gateway as providers
from pydantic import BaseModel, Field

from atest.adapters.outbound.config_loader import KEY_ENV_VAR, has_credentials
from atest.application.backtest import (
    BacktestOptions,
)
from atest.application.evaluation import Evaluation, TicketComparison
from atest.application.settings import BatchMode, Mode, Settings, UiSettings
from atest.domain import (
    Assessment,
    Catalog,
    LpuItem,
    Quote,
    Stage,
)

log = logging.getLogger("atest.api")


class Expected(BaseModel):
    """Gabarito resumido de um chamado, para comparação na tela."""

    recommendation: str
    score: int | None
    findings: list[str]
    optional: list[str]
    missing: list[str]


class LastAssessment(BaseModel):
    """Último parecer gravado do chamado (lista da Análise)."""

    assessment_id: int
    run_id: str | None
    generated_at: str
    recommendation: str
    score: int | None
    mode: str
    feedback: str | None
    duplicate_of: list[str] = Field(
        default_factory=list,
        description="chamados da mesma agência que o parecer apontou como possível duplicado",
    )


def flagged_related(raw: str | None) -> list[str]:
    """Ids dos chamados marcados como possível duplicado, a partir de `related.tickets` gravado no parecer (JSON)."""
    if not raw:
        return []
    try:
        return [t["ticket_id"] for t in json.loads(raw) if t.get("flagged")]
    except (ValueError, TypeError, KeyError):
        return []


class TicketSummary(BaseModel):
    """Linha da lista de chamados do painel."""

    ticket_id: str
    origin: str
    dataset: str
    workstream: str
    category: str
    category_label: str
    symptom: str
    symptom_label: str
    scope: str
    branch: str = Field(
        description="agência como aparece na tela: nome e código, ou só o que foi informado"
    )
    branch_code: str = ""
    branch_name: str = ""
    environment: str
    supplier: str
    blocks_opening: bool | None = None
    solution_description: str = ""
    quoted_value: float | None
    moment: str
    maintenance_type: str
    n_photos: int
    opened_at: date | None = None
    status: str = Field("", description="situação do chamado, em português")
    is_open: bool | None = Field(
        None, description="ainda aberto, pelas situações encerradas da régua"
    )
    closed_at: date | None = Field(None, description="data de encerramento, quando conhecida")
    import_batch: str = Field("", description="lote da importação em massa (vazio = enviado um a um ou do dataset)")
    external_ref: str = Field("", description="referência no sistema de origem")
    actual_decision: str | None = Field(None, description="decisão real informada na importação")
    expected: Expected | None
    last: LastAssessment | None
    tags: list[str] = (
        []
    )  # cenários de teste que o gabarito descreve (atest/scenarios.py)
    scenario: dict[str, str] | None = (
        None  # catálogo de cenários (0300…): id, título e o que testa
    )


class AttachmentInfo(BaseModel):
    """Anexo com a URL para abrir no painel."""

    index: int
    name: str
    content_type: str
    url: str
    is_image: bool


class TicketDetail(TicketSummary):
    """Chamado completo para a aba Entrada: dados, anexos, orçamento lido e histórico."""

    dates: dict[str, str | None]
    quote: Quote | None
    quote_error: str | None
    attachments: list[AttachmentInfo]


class PhotoFacts(BaseModel):
    """Metadados de uma foto: quando foi tirada (EXIF), quando foi enviada, tamanho e nível de detalhe."""

    file: str
    url: str
    taken_at: datetime | None = Field(
        None, description="data e hora do EXIF (DateTimeOriginal)"
    )
    uploaded_on: date | None = None
    size_bytes: int | None = None
    width: int | None = None
    height: int | None = None
    detail: float | None = None


class TicketFacts(BaseModel):
    """Dados de um chamado para comparar com outro (agência, fornecedor, datas, situação)."""

    ticket_id: str
    source: Literal["tickets", "history"]
    workstream: str
    category_label: str
    symptom_label: str
    scope: str
    branch_code: str
    branch_name: str
    branch_label: str = ""
    environment: str
    supplier_name: str
    supplier_cnpj: str
    quoted_value: float | None
    opening: date
    supplier_submission: date
    manager_review: date | None
    status: str
    n_photos: int
    last_recommendation: str | None = None
    last_score: int | None = None


class ReuseComparison(BaseModel):
    """Foto reaproveitada: o chamado atual, o chamado de origem, as duas fotos e a checagem de ordem no tempo."""

    current: TicketFacts
    current_photo: PhotoFacts
    origin: TicketFacts
    origin_photo: PhotoFacts
    distance: int | None = Field(
        None,
        description="phash + dhash (0 = idênticas), comparando também com recortes da original",
    )
    limit: int
    basis: Literal["exif", "mixed", "dates"] = Field(
        description="exif: data/hora das duas fotos; mixed: só uma tem EXIF; dates: só datas de envio"
    )
    origin_moment: datetime
    current_moment: datetime
    chronology_ok: bool = Field(
        description="a origem é anterior ou igual ao chamado atual"
    )
    gap_hours: float
    same_branch: bool = Field(
        description="mesma agência: pelo código quando os dois têm; senão, pelo nome"
    )
    same_supplier: bool


class RunRequest(BaseModel):
    """Pedido de execução vindo do painel (chamados escolhidos ou conjunto + amostra)."""

    tickets: list[str] = Field(
        default_factory=list, description="ids; ou use conjunto (+ amostra)"
    )
    dataset: str | None = Field(
        None, description="scenarios | validation | itau | casos | uploaded | all"
    )
    sample: int | None = Field(
        None, ge=1, description="amostra aleatória (reprodutível) do conjunto"
    )
    simulated_noise: float = Field(0.0, ge=0, le=0.6, description="só no modo simulado")
    label: str = ""
    mode: Mode = Mode.SIMULATED
    phase: int = Field(2, ge=1, le=2)
    batch_mode: BatchMode = BatchMode.SYNC
    main_model: str | None = None
    fast_model: str | None = None
    provider: str | None = Field(
        None,
        description="provedor escolhido no painel (um de panel.providers); sem ele, vale a configuração",
    )
    refresh: bool = Field(
        False,
        description="executa o agente de novo, sem reaproveitar respostas do modelo salvas no cache em disco",
    )
    backtest: BacktestOptions | None = Field(
        None,
        description="roda como backtest: ordem de abertura, base de comparação e situação na data",
    )


class TicketState(BaseModel):
    """Progresso de um chamado dentro de uma execução."""

    ticket_id: str
    opened_at: date | None = None
    status: Literal["queue", "running", "done", "error"] = "queue"
    stage: Stage | None = None
    completed_stages: list[Stage] = Field(default_factory=list)
    assessment: Assessment | None = None
    recommendation: str | None = None
    score: int | None = None
    comparison: TicketComparison | None = None
    error: str | None = None


class Run(BaseModel):
    """Execução em andamento ou concluída, como o painel acompanha."""

    id: str
    created_at: datetime
    completed_at: datetime | None = None
    status: Literal["running", "completed", "interrupted"] = Field(
        "running", description="interrupted: parou antes do fim (a pedido ou por falha); dá para retomar do checkpoint"
    )
    stopping: bool = Field(False, description="parada pedida: os chamados em andamento estão terminando")
    mode: Mode
    batch_mode: BatchMode
    phase: int
    models: dict[str, str]
    tickets: dict[str, TicketState]
    evaluation: Evaluation | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    cost_brl: float = 0.0
    api_batches: list[str] = Field(default_factory=list)
    output_folder: str | None = None
    label: str = ""
    signature: str = ""
    simulated_noise: float = 0.0
    has_validation: bool = False
    backtest: BacktestOptions | None = None


class Option(BaseModel):
    """Item do cadastro para os campos de escolha (categoria, sintoma, local)."""

    value: str
    label: str
    enabled: bool = True
    workstreams: list[str] = Field(
        default_factory=list,
        description="categoria: esteiras em que vale (vazio = todas)",
    )
    categories: list[str] = Field(
        default_factory=list,
        description="sintoma: categorias em que vale (vazio = todas)",
    )


def catalog_options(catalog: Catalog, kind: str) -> list[Option]:
    return [Option(**e.model_dump(mode="json")) for e in catalog.entries(kind)]


class LoginInput(BaseModel):
    username: str = Field(max_length=80)
    password: str = Field(max_length=200)


class SaveSectionInput(BaseModel):
    data: dict | None = None
    comment: str = Field("", max_length=500)


class NewUserInput(BaseModel):
    username: str = Field(max_length=40)
    password: str = Field(max_length=200)


class PasswordInput(BaseModel):
    current: str = Field(max_length=200)
    new: str = Field(max_length=200)


class DeleteAssessmentsInput(BaseModel):
    """Limpeza do histórico de análises: os pareceres escolhidos ou todos."""

    ids: list[int] = Field(default_factory=list, max_length=100_000)
    all: bool = Field(False, description="apaga todos os pareceres (ignora ids)")


# Suba quando o painel passar a depender de rotas ou campos novos da API (panel/src/api.ts: PANEL_API).
PANEL_API = 13
SectionName = Literal["rubric", "checklists", "catalog", "ui", "bdi", "waiver", "models", "execution", "costs", "quality"]


class ProviderChoice(BaseModel):
    """Provedor do seletor do painel (config: [panel.providers]), com os modelos que ele preenche."""

    id: str
    label: str
    main: str = Field(description='"provedor:modelo" principal')
    fast: str
    available: bool = Field(description="há credencial no ambiente")
    credentials: list[str] = Field(
        default_factory=list,
        description="variáveis de ambiente que o provedor exige (só os nomes)",
    )


def provider_choices(cfg: Settings) -> list[ProviderChoice]:
    """Provedores do seletor: o de [models].main (sempre, primeiro, com os modelos de [models]) e os ativos de panel.providers."""
    default = cfg.llm.default_provider

    def full(m: str) -> str:
        return m if ":" in m else f"{default}:{m}"

    def choice(name: str, label: str, main: str, fast: str) -> ProviderChoice:
        return ProviderChoice(
            id=name,
            label=label or name,
            main=main,
            fast=fast,
            available=has_credentials(name),
            credentials=list(KEY_ENV_VAR.get(name, ())),
        )

    main, fast = full(cfg.models.main), full(cfg.models.fast)
    current = providers.split_model(main, default)[0]
    p = cfg.panel.providers.get(current)
    fast_same = providers.split_model(fast, default)[0] == current
    out = {
        current: choice(
            current,
            p.label if p else "",
            main,
            fast if fast_same else (p.fast if p else main),
        )
    }
    for name, p in cfg.panel.providers.items():
        if p.enabled and name not in out:
            out[name] = choice(name, p.label, p.main, p.fast)
    return list(out.values())


class ModelOption(BaseModel):
    """Modelo conhecido pela configuração: da tabela de preços ou já usado em models.*."""

    id: str = Field(
        description='"provedor:modelo", como vai para models.main / models.fast'
    )
    provider: str
    name: str
    input_price: float | None = Field(
        None, description="USD por milhão de tokens de entrada"
    )
    output_price: float | None = None
    detail: str = Field(
        "", description="complemento mostrado no painel, ex.: o backend da IARA"
    )
    text_only: bool = Field(
        False, description="não lê imagens: falha nas tarefas com fotos e anexos"
    )


class AppSettings(BaseModel):
    """Configuração exposta ao painel (modelos, provedores, chaves faltando, limites do portão)."""

    environment: str
    version: str
    api_available: bool
    main_model: str
    fast_model: str
    phase: int
    batch_mode: str
    rubric_version: str
    prompts_version: str
    usd_brl_rate: float
    categories: list[Option]
    symptoms: list[Option]
    locations: list[Option] = []
    # LPU de cada esteira (código, descrição, unidade, preço): o painel troca o código pelo nome nos textos
    lpu: dict[str, list[LpuItem]] = {}
    providers: list[str]
    missing_keys: list[str]
    signature: str
    validation: dict
    rubric: dict = (
        {}
    )  # pesos, descontos por severidade, faixas e confiança: o painel explica o score com eles
    models: list[ModelOption] = (
        []
    )  # sugestões para os campos de modelo (a pessoa pode digitar outro)
    keyed_providers: list[str] = (
        []
    )  # provedores com chave de API no ambiente (só os nomes, nunca a chave)
    provider_choices: list[ProviderChoice] = (
        []
    )  # seletor de provedor do painel (o primeiro é o da configuração)
    panel_api: int = (
        PANEL_API  # revisão do contrato com o painel: front-end mais novo que o servidor avisa para reiniciar
    )
    import_local_paths: bool = True  # lote: o manifesto pode citar caminhos do disco do servidor
    ui: UiSettings = UiSettings()  # o que o painel mostra ([ui] do ambiente + ajustes do portal)


class Dataset(BaseModel):
    """Conjunto de chamados disponível (cenários de teste, validação, Itaú, casos do Salesforce, enviados)."""

    name: str
    label: str
    n: int


# ============================================================================ execuções em segundo plano
