"""Exemplo 3: a esteira de análise, uma etapa de cada vez (camada de aplicação).

O `Orchestrator.analyze` (atest/application/pipeline.py) cria um `AnalysisContext` por chamado e passa esse mesmo
objeto por todas as etapas, em ordem. Cada etapa lê o que as anteriores deixaram e acrescenta o seu resultado. Aqui
fazemos o laço "à mão" para ver o contexto crescer.

    checklist → escopo → chamados da agência → orçamento → contrato → fotos → documentos → categoria e solução → score → parecer

Breakpoints sugeridos (um em cada `run`, e pare para olhar `ctx` no painel de variáveis):
    atest/application/stages/checklist.py  ChecklistStage.run   anexos classificados + checklist mínimo
    atest/application/stages/quote.py      QuoteStage.run       itens × LPU × escopo pedido
    atest/application/stages/scoring.py    ScoringStage.run     a régua do exemplo 1 aplicada aos apontamentos
    atest/application/session.py           LlmSession.ask       toda pergunta ao modelo passa por aqui
"""

from atest.application.analysis import AnalysisContext
from atest.application.session import LlmSession
from atest.domain import Recommendation


def novo_contexto(orquestrador, ticket) -> AnalysisContext:
    # O mesmo que o Orchestrator.analyze faz: uma sessão de LLM por chamado guarda o rastro e o custo só dele.
    return AnalysisContext(ticket=ticket, session=LlmSession(orquestrador.client, orquestrador.cfg, ticket.id))


def test_a_ordem_das_etapas(orquestrador):
    assert [e.name for e in orquestrador.stages] == [
        "checklist",
        "scope",
        "related",
        "quote",
        "contract",
        "photos",
        "documents",
        "coherence",
        "score",
        "assessment",
    ]


def test_cada_etapa_acrescenta_a_sua_parte_ao_contexto(orquestrador, chamado):
    t = chamado("00534519")  # elétrica: item 5 repete o item 1, e o disjuntor está acima da LPU
    ctx = novo_contexto(orquestrador, t)
    etapa = {e.name: e for e in orquestrador.stages}

    # 0. Checklist: o modelo rápido diz o que é cada anexo; a regra confere os obrigatórios da categoria.
    etapa["checklist"].run(ctx)
    assert ctx.checklist.complete and not ctx.halted
    assert {a.category.value for a in ctx.attachments} >= {"quote_doc", "room_before_photo", "room_after_photo"}

    # 1. Escopo: o que foi pedido no chamado, lido pelo modelo.
    etapa["scope"].run(ctx)
    assert ctx.scope is not None

    # 2. Chamados da mesma agência (duplicidade). No conjunto de cenários a checagem é pulada, e diz por quê.
    etapa["related"].run(ctx)
    assert ctx.related.skipped

    # 3. Orçamento: cada item conferido com a LPU e com o escopo. Aqui nascem os apontamentos deste chamado.
    etapa["quote"].run(ctx)
    assert len(ctx.items) == 5
    assert sorted(f.kind for f in ctx.findings) == ["duplicate_item", "price_above_reference"]
    duplicado = next(f for f in ctx.findings if f.kind == "duplicate_item")
    assert duplicado.reference.startswith("item 5") and duplicado.amount_at_issue == 168.0

    # 4. Contrato do fornecedor: este não tem contrato publicado, e o parecer registra o motivo.
    etapa["contract"].run(ctx)
    assert not ctx.contract.found and "Sem contrato" in ctx.contract.note

    # 5–7. Fotos (antes/depois, reaproveitamento), documentos e coerência de categoria e solução.
    for nome in ("photos", "documents", "coherence"):
        etapa[nome].run(ctx)
    assert ctx.photo_analysis is not None and ctx.coherence is not None

    # 8. Score: ainda não havia nota; agora a régua transforma os apontamentos em recomendação.
    assert ctx.score is None
    etapa["score"].run(ctx)
    assert ctx.score.recommendation == Recommendation.RETURN_TO_SUPPLIER
    assert ctx.score.grades.quote < 100 == ctx.score.grades.scope

    # 9. Parecer: o texto para a pessoa analista e a mensagem para o fornecedor.
    etapa["assessment"].run(ctx)
    assert ctx.text.summary.startswith("Devolver ao fornecedor")

    # Uma chamada ao modelo por tarefa, todas registradas na sessão (vão para o parecer, com tokens e custo).
    assert [c.task for c in ctx.session.calls] == [
        "identify_attachments",
        "scope",
        "quote_review",
        "photos",
        "coherence",
        "assessment",
    ]


def test_checklist_incompleto_encerra_a_analise_na_primeira_etapa(orquestrador, chamado):
    t = chamado("00523310")  # iluminação: faltam foto do depois, foto das luminárias retiradas e o termo assinado
    ctx = novo_contexto(orquestrador, t)

    orquestrador.stages[0].run(ctx)

    assert ctx.halted  # o Orchestrator para o laço aqui
    assert ctx.checklist.missing == ["after_photo", "removed_items_photo", "certificate"]
    assert ctx.halt["recommendation"] == Recommendation.CHECKLIST_RETURNED
    assert "termo de conclusão assinado" in ctx.halt["supplier_message"]
    assert [c.task for c in ctx.session.calls] == ["identify_attachments"]  # só uma chamada: sem custo à toa


def test_o_orchestrator_faz_o_mesmo_laco_e_monta_o_parecer(orquestrador, chamado):
    etapas_vistas = []

    parecer = orquestrador.analyze(
        chamado("00534519"),
        on_progress=lambda ticket_id, etapa: etapas_vistas.append(etapa.value),  # o painel usa isto na barra de progresso
        run_id="exemplo-03",
    )

    assert parecer.recommendation == Recommendation.RETURN_TO_SUPPLIER
    assert parecer.run_id == "exemplo-03"
    assert etapas_vistas[0] == "checklist" and etapas_vistas[-1] == "done"
    # O tempo de cada etapa fica no parecer (o painel mostra; o log JSON também).
    assert set(parecer.stage_durations_s) == {e.name for e in orquestrador.stages}
