"""Exemplo 5: como o produto conversa com os modelos (porta `LlmClient`, adaptador `ProviderClient`, lib `llm_gateway`).

    etapa → LlmSession.ask (aplicação: prompt e modelo da tarefa, rastro e custo do chamado)
          → LlmClient.structured (porta)
              · SimulatedClient   responde pelo gabarito (modo simulado, sem rede)
              · ProviderClient    adaptador sobre o GatewayClient da lib: cache em disco → provedor → contingência
          → Provider.generate (anthropic, openai, google, iara... ou um falso, como aqui)

Nenhum teste deste arquivo usa rede ou chave de API: os provedores são falsos.

Breakpoints sugeridos:
    libs/llm_gateway/src/llm_gateway/client.py  GatewayClient.structured   cache → provedor → contingência
    atest/application/session.py                LlmSession._ask            modelo da tarefa e nova tentativa
    atest/adapters/outbound/llm.py              ProviderClient.record      CallRecord da lib → LlmCall do domínio
"""

import re
from pathlib import Path

import pytest
from llm_gateway import ProviderResponse, TextPart, Usage
from llm_gateway.client import GatewayClient, GatewayConfig
from llm_gateway.contract import ProviderError
from pydantic import BaseModel

from atest.adapters.outbound.llm import ProviderClient
from atest.adapters.outbound.repository import load_ground_truth
from atest.adapters.outbound.simulated_llm import SimulatedClient
from atest.application.pipeline import Orchestrator
from atest.domain import LlmCall, Recommendation


class Resumo(BaseModel):
    titulo: str
    pontos: list[str]


class ProvedorFalso:
    """Implementa a interface `Provider` da lib: recebe um `Request` neutro e devolve o objeto validado."""

    def __init__(self, falha_em: str | None = None):
        self.pedidos: list[str] = []
        self.falha_em = falha_em

    def generate(self, req, output):
        self.pedidos.append(req.model)
        if req.model == self.falha_em:
            # transient=True: erro passageiro (sobrecarga, 5xx), em que vale tentar o modelo de contingência.
            raise ProviderError("sobrecarregado", transient=True)
        obj = output(titulo=f"resposta de {req.model}", pontos=["a", "b"])
        return ProviderResponse(obj=obj, usage=Usage(input=120, output=30), resolved_model=f"{req.model}-2026")


def _perguntar(client, model="falso:modelo-a", fallback=None):
    return client.structured(
        task="resumo",
        system="Resuma em um título e até 3 pontos.",
        parts=[TextPart("O fornecedor trocou seis tomadas e um disjuntor.")],
        output=Resumo,
        model=model,
        max_tokens=500,
        meta={},
        fallback=fallback,
    )


# ----------------------------------------------------------------------------- a lib sozinha (sem nada do atest)
def test_o_gateway_devolve_o_objeto_validado_e_o_registro_da_chamada():
    provedor = ProvedorFalso()
    client = GatewayClient(GatewayConfig(), instances={"falso": provedor})

    resumo, chamada = _perguntar(client)

    assert isinstance(resumo, Resumo) and resumo.titulo == "resposta de modelo-a"
    # "falso:modelo-a" → provedor "falso"; o provedor recebe só "modelo-a" (registry.split_model).
    assert chamada.provider == "falso" and chamada.model == "falso:modelo-a"
    assert chamada.resolved_model == "modelo-a-2026"  # o id que o provedor de fato usou
    assert (chamada.input_tokens, chamada.output_tokens) == (120, 30)


def test_a_mesma_pergunta_sai_do_cache_em_disco(tmp_path: Path):
    provedor = ProvedorFalso()
    client = GatewayClient(GatewayConfig(cache_dir=tmp_path), instances={"falso": provedor})

    _, primeira = _perguntar(client)
    _, segunda = _perguntar(client)

    assert provedor.pedidos == ["modelo-a"]  # o provedor só foi chamado uma vez
    assert not primeira.from_cache and segunda.from_cache
    assert segunda.input_tokens == 0  # do cache não há custo
    # A chave do cache é o hash de (modelo, prompt, conteúdo, schema): mudar qualquer um faz nova chamada.
    assert len(list(tmp_path.glob("resumo_falso_*.json"))) == 1


def test_erro_passageiro_usa_o_modelo_de_contingencia():
    provedor = ProvedorFalso(falha_em="modelo-a")
    client = GatewayClient(GatewayConfig(), instances={"falso": provedor})

    resumo, chamada = _perguntar(client, fallback="falso:modelo-b")

    assert provedor.pedidos == ["modelo-a", "modelo-b"]
    assert chamada.model == "falso:modelo-b" and resumo.titulo == "resposta de modelo-b"


def test_erro_passageiro_sem_contingencia_sobe_para_quem_chamou():
    client = GatewayClient(GatewayConfig(), instances={"falso": ProvedorFalso(falha_em="modelo-a")})

    with pytest.raises(ProviderError):
        _perguntar(client)


# ----------------------------------------------------------------------------- a porta LlmClient dentro do produto
class ClienteEspiao:
    """Um `LlmClient` qualquer serve: este repassa ao simulado e anota cada pergunta que a esteira fez."""

    simulated = True
    via_batch = False

    def __init__(self, cfg):
        self.real = SimulatedClient(cfg)
        self.perguntas: list[dict] = []

    def structured(self, **pedido):
        self.perguntas.append(pedido)
        return self.real.structured(**pedido)


def test_o_orchestrator_nao_sabe_quem_responde(cfg, ref, chamado):
    espiao = ClienteEspiao(cfg)
    orquestrador = Orchestrator(cfg, ref, espiao, photo_index=None)

    orquestrador.analyze(chamado("00534519"))

    tarefas = [p["task"] for p in espiao.perguntas]
    assert tarefas[0] == "identify_attachments" and tarefas[-1] == "assessment"
    escopo = next(p for p in espiao.perguntas if p["task"] == "scope")
    # A sessão escolheu o modelo da tarefa e montou o prompt: preâmbulo de engenheiro + prompt da tarefa.
    assert escopo["model"] in (cfg.models.main, cfg.models.fast)
    assert escopo["system"].startswith(cfg.prompts.engineer.strip()[:40])
    assert escopo["meta"]["ticket"] == "00534519"  # a sessão sempre diz de que chamado é a pergunta


# ----------------------------------------------------------------------------- o caminho do modo API, sem rede
class ProvedorDoGabarito:
    """Provedor falso que responde como um modelo responderia, tirando a resposta do gabarito do chamado.

    O que o provedor recebe é o mesmo que iria à API: o `Request` com a tarefa, o prompt e as partes (texto e
    imagens). O chamado e os anexos são lidos do próprio texto enviado, como o modelo leria.
    """

    def __init__(self, cfg):
        self.cfg = cfg
        self.simulado = SimulatedClient(cfg)
        self.imagens = 0

    def generate(self, req, output):
        texto = " ".join(p.text for p in req.parts if isinstance(p, TextPart))
        self.imagens += sum(type(p).__name__ == "ImagePart" for p in req.parts)
        anexos = re.findall(r"--- Anexo (\d+): (.+?) \(", texto)
        tid = re.search(r"Chamado (\d{8})", texto).group(1)
        meta = {"ticket": tid, "attachments": [n for _, n in anexos], "indices": [int(i) for i, _ in anexos]}
        bruto = getattr(self.simulado, f"_{req.task}")(load_ground_truth(self.cfg.ground_truth_dir, tid), meta)
        return ProviderResponse(obj=output.model_validate(bruto), usage=Usage(input=1500, output=200), resolved_model=req.model)


def test_modo_api_de_ponta_a_ponta_com_provedor_falso(cfg, ref, chamado):
    provedor = ProvedorDoGabarito(cfg)
    # O adaptador de produção (o mesmo do modo API), só com o provedor "anthropic" trocado pelo falso.
    client = ProviderClient(cfg, instances={"anthropic": provedor})
    orquestrador = Orchestrator(cfg, ref, client, photo_index=None)

    parecer = orquestrador.analyze(chamado("00534519"))

    assert parecer.mode == "api"
    assert parecer.recommendation == Recommendation.RETURN_TO_SUPPLIER
    assert sorted({f.kind for f in parecer.findings}) == ["duplicate_item", "price_above_reference"]
    assert provedor.imagens > 0  # as fotos foram de fato enviadas como imagem
    # Cada chamada virou LlmCall (domínio), com tokens, e o custo foi calculado pela tabela de preços dos modelos.
    assert all(isinstance(c, LlmCall) and c.input_tokens == 1500 for c in parecer.llm_calls)
    assert parecer.cost_usd > 0
