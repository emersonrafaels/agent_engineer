"""Exemplo 6: as decisões do produto, um chamado por situação (os 13 casos do deck, data/tickets/00…).

Cada caso é um chamado completo analisado pelo `Orchestrator` em modo simulado, e o parecer é comparado com o
gabarito (data/ground_truth/<id>.json) pelo mesmo avaliador que o lote e a aba Validação usam
(atest/application/evaluation.py: GroundTruthEvaluator.compare). Use o id do teste para debugar só um caso, por exemplo:

    python -m pytest tests/exemplos/test_06_casos_do_produto.py -k travado
    (ou a configuração "Pytest: exemplos (filtro -k)" do VS Code, com o filtro "travado")

Breakpoint sugerido: atest/application/pipeline.py, Orchestrator.analyze, condicional `ticket.id == "00517706"`.
"""

import pytest

from atest.application.evaluation import GroundTruthEvaluator
from atest.domain import Recommendation as R

CASOS = [
    # id do teste,                    chamado,    recomendação,              apontamentos que precisam aparecer
    pytest.param("00530121", R.APPROVE, set(), id="aprova_impermeabilizacao_sem_apontamentos"),
    pytest.param("00536640", R.APPROVE, set(), id="aprova_cftv_e_alarme_sem_apontamentos"),
    pytest.param("00537215", R.APPROVE, {"price_above_reference"}, id="aprova_com_preco_pouco_acima_da_lpu"),
    pytest.param("00535003", R.APPROVE, {"spreadsheet_mismatch"}, id="aprova_com_planilha_divergente_de_pouco_valor"),
    pytest.param("00540277", R.APPROVE, {"inconsistent_scope", "spreadsheet_mismatch"}, id="aprova_com_confianca_media"),
    pytest.param("00538890", R.APPROVE, {"missing_after_photo", "unreadable_photo"}, id="aprova_mesmo_sem_foto_do_depois"),
    pytest.param(
        "00531877",
        R.APPROVE_WITH_CAVEATS,
        # com o BDI (LPU × 1,10 no Sudeste) o excedente do preço cai e a nota de Orçamento já fica abaixo do teto do
        # valor em questão: o apontamento de teto não desconta mais nada
        {"price_above_reference", "quantity_above_expected"},
        id="ressalvas_ar_condicionado_com_valor_em_questao",
    ),
    pytest.param("00534519", R.RETURN_TO_SUPPLIER, {"duplicate_item"}, id="devolve_item_cobrado_duas_vezes"),
    pytest.param("00482193", R.RETURN_TO_SUPPLIER, {"out_of_scope_item"}, id="devolve_pintura_com_item_fora_do_escopo"),
    pytest.param("00533402", R.DETAILED_REVIEW, {"vague_scope", "unreadable_photo"}, id="revisao_detalhada_por_baixa_confianca"),
    pytest.param("00517706", R.RETURN_LOCKED, {"reused_photo", "photo_dated_before"}, id="travado_foto_reaproveitada"),
    pytest.param("00523310", R.CHECKLIST_RETURNED, set(), id="checklist_devolvido_faltam_evidencias"),
    pytest.param("00539412", R.CHECKLIST_RETURNED, set(), id="checklist_devolvido_alarme"),
]


@pytest.mark.parametrize(("ticket_id", "recomendacao", "apontamentos"), CASOS)
def test_o_parecer_bate_com_o_gabarito(orquestrador, chamado, cfg, ticket_id, recomendacao, apontamentos):
    parecer = orquestrador.analyze(chamado(ticket_id))

    comparacao = GroundTruthEvaluator(cfg.ground_truth_dir).compare(parecer)

    assert parecer.recommendation == recomendacao == comparacao.expected
    assert comparacao.recommendation_ok and comparacao.checklist_ok
    # O score não precisa bater exato: a validação mede a recomendação e os apontamentos (no 00533402 o gabarito diz 92
    # e o parecer dá 60, porque os opcionais que aparecem também descontam; a recomendação é a mesma).
    assert comparacao.missed == []  # nenhum apontamento esperado faltou
    assert apontamentos <= {f.kind for f in parecer.findings}
    # `comparacao.extra` lista os tipos a mais (fora dos esperados e dos opcionais do gabarito): a validação conta
    # como falso positivo. Nos cenários, aparece o relevant_amount_at_issue, que deriva do valor em questão.
    if recomendacao == R.CHECKLIST_RETURNED:
        # Sem score: a análise parou no checklist, e o fornecedor recebe a lista do que falta.
        assert parecer.score is None and not parecer.checklist.complete
        assert parecer.supplier_message
    else:
        assert parecer.summary and parecer.grades is not None


def test_todo_parecer_carrega_a_rastreabilidade(orquestrador, chamado):
    parecer = orquestrador.analyze(chamado("00531877"))

    # O que permite auditar um parecer meses depois: versões da régua e dos prompts, modelos, assinatura da configuração.
    assert parecer.rubric_version and parecer.prompts_version and parecer.config_signature
    assert parecer.mode == "simulated" and parecer.phase == 2
    assert {"main", "fast"} <= set(parecer.models)
    # Cada apontamento diz o que viu (evidência), onde (referência) e quanto pesou (desconto e fração atingida).
    for f in parecer.findings:
        assert f.evidence and f.description and 0 <= f.extent <= 1
    # O valor em questão é a soma do que os apontamentos de orçamento contestam.
    assert parecer.amount_at_issue > 0 and 0 < parecer.amount_at_issue_pct <= 100
