"""Exemplo 1: a régua (núcleo do hexágono, camada de domínio).

O modelo de linguagem não dá nota. Ele aponta divergências; a régua (config/rubric.toml) converte cada apontamento em
desconto, e o `ScoreCalculator` (atest/domain/score.py) faz a conta: nota por validação, score ponderado, confiança e
recomendação. É código puro: sem arquivo, sem rede, sem LLM. Por isso é o melhor lugar para começar a debugar.

Breakpoints sugeridos:
    atest/domain/score.py  ScoreCalculator.compute          a conta inteira
    atest/domain/score.py  ScoreCalculator._recommendation  a ordem das regras (trava → conferência → falta → faixa)
    atest/domain/score.py  ScoreCalculator.proportional     o desconto proporcional ao que foi enviado
"""

import pytest

from atest.domain import Confidence, Recommendation, Severity, ValidationResult
from atest.domain.score import Measures, ScoreCalculator


@pytest.fixture()
def regua(ref) -> ScoreCalculator:
    # A régua vem da configuração (adaptador), mas o cálculo só recebe o objeto `Rubric`: o domínio não lê arquivo.
    return ScoreCalculator(ref.rubric)


def test_sem_apontamentos_o_chamado_e_aprovado_com_100(regua):
    resultado = regua.compute([])

    assert resultado.score == 100
    assert resultado.grades.scope == resultado.grades.quote == resultado.grades.photos == 100
    assert resultado.confidence == Confidence.HIGH
    assert resultado.recommendation == Recommendation.APPROVE


def test_um_apontamento_desconta_a_severidade_da_validacao_dele(regua, ref):
    # `finding` monta o apontamento com o que a régua diz do tipo: validação, severidade, desconto, trava...
    preco_alto = regua.finding("price_above_reference", "R$ 48,00 contra R$ 32,00 da LPU", "item 3: Disjuntor")
    assert preco_alto.validation == ValidationResult.QUOTE
    assert preco_alto.severity == Severity.MEDIUM

    resultado = regua.compute([preco_alto])

    desconto = ref.rubric.discount_by_severity[Severity.MEDIUM]
    assert resultado.grades.quote == 100 - desconto  # só a nota de Orçamento cai
    assert resultado.grades.scope == resultado.grades.photos == 100
    # Score = média das três notas ponderada pelos pesos da régua.
    pesos = ref.rubric.weights
    esperado = round(
        (100 * pesos[ValidationResult.SCOPE] + (100 - desconto) * pesos[ValidationResult.QUOTE] + 100 * pesos[ValidationResult.PHOTOS])
        / sum(pesos.values())
    )
    assert resultado.score == esperado


def test_o_mesmo_tipo_repetido_desconta_uma_vez_so(regua):
    um = regua.compute([regua.finding("price_above_reference", "caro", "item 1")])
    dois = regua.compute(
        [regua.finding("price_above_reference", "caro", "item 1"), regua.finding("price_above_reference", "caro", "item 2")]
    )
    # Os dois seguem listados como evidência no parecer, mas a nota é a mesma.
    assert um.grades.quote == dois.grades.quote


def test_trava_de_integridade_devolve_qualquer_que_seja_a_nota(regua):
    # reused_photo tem `lock = true` na régua: é a regra de maior prioridade.
    foto_reaproveitada = regua.finding("reused_photo", "igual à foto do chamado 00498812", "IMG_1.jpg")
    assert foto_reaproveitada.lock

    resultado = regua.compute([foto_reaproveitada])

    assert resultado.recommendation == Recommendation.RETURN_LOCKED
    assert resultado.recommendation_reason.startswith("Trava de integridade")


def test_falta_do_fornecedor_devolve_mesmo_com_score_alto(regua):
    # duplicate_item tem `returns = true`: o que ajustar já está claro, então volta ao fornecedor.
    duplicado = regua.finding("duplicate_item", "item 5 repete o item 1", "item 5: Tomada", amount=168.0)
    assert duplicado.returns

    resultado = regua.compute([duplicado])

    assert resultado.score >= 85  # a nota daria "aprovar"...
    assert resultado.recommendation == Recommendation.RETURN_TO_SUPPLIER  # ...mas a regra de falta vem antes da faixa
    assert "duplicidade" in resultado.recommendation_reason


def test_ponto_a_esclarecer_vira_aprovar_com_ressalvas(regua):
    # price_not_comparable tem `caveats = true`: não impede aprovar, mas não aprova direto.
    sem_referencia = regua.finding("price_not_comparable", "fora da LPU e sem preço de mercado", "item 2")

    resultado = regua.compute([sem_referencia])

    assert resultado.score >= 85
    assert resultado.recommendation == Recommendation.APPROVE_WITH_CAVEATS


def test_redutores_de_confianca_levam_a_revisao_detalhada(regua, ref):
    # Redutores não descontam nota: dizem que a entrada é incerta (foto ilegível, orçamento não lido, modelo fora).
    limite = ref.rubric.confidence.low_with_n_reducers
    extras = ["unreadable_quote", "photos_not_analyzed", "documents_not_analyzed", "coherence_not_checked"][:limite]

    resultado = regua.compute([], extra_reducers=extras)

    assert resultado.score == 100
    assert resultado.confidence == Confidence.LOW
    assert resultado.recommendation == Recommendation.DETAILED_REVIEW


def test_desconto_proporcional_ao_que_o_fornecedor_enviou(regua, ref):
    # 1 foto ruim em 6 pesa menos que 6 em 6. Sem medidas (None), o tipo desconta a severidade inteira.
    ruim = [regua.finding("unreadable_photo", "foto tremida", "IMG_1.jpg")]
    todas = [regua.finding("unreadable_photo", "foto tremida", f"IMG_{i}.jpg") for i in range(6)]
    seis_fotos = Measures(photos=6)

    uma_em_seis = regua.proportional(ruim, seis_fotos)[0]
    seis_em_seis = regua.proportional(todas, seis_fotos)[0]

    cheio = ref.rubric.discount_by_severity[ruim[0].severity]
    piso = ref.rubric.proportional_floor
    assert seis_em_seis.discount == cheio
    assert uma_em_seis.discount == round(cheio * (piso + (1 - piso) / 6))
    assert uma_em_seis.extent_label == "1 de 6 fotos"
