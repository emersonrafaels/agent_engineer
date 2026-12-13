"""Exemplo 2: as entradas do produto (adaptadores de saída de arquivo).

Um chamado é uma pasta: ticket.json (dados do chamado) + attachments/ (planilha do orçamento, fotos, PDFs). Os
adaptadores leem a pasta e entregam objetos do domínio à aplicação:

    data/tickets/<id>/ticket.json   → LoadedTicket (atest/adapters/outbound/repository.py: load_ticket)
    Orcamento_*.xlsx                → Quote        (repository.py: read_quote, abas 'Chamado' e 'Itens' do Excel)
    data/references/lpu/<esteira>   → LpuItem      (repository.py: References.lpu, a tabela de preços de referência)
    data/ground_truth/<id>.json     → GroundTruth  (o "gabarito": o que o parecer deveria dizer)

As etapas não chamam essas funções diretamente: usam as portas `TicketSource` e `TicketRepository`
(atest/application/ports.py). O teste do fim mostra a porta.

Breakpoints sugeridos:
    atest/adapters/outbound/repository.py  load_ticket   como os anexos são numerados ("Anexo N")
    atest/adapters/outbound/repository.py  read_quote    a leitura da planilha padrão
"""

import pytest

from atest.adapters.outbound.repository import load_ground_truth, read_ticket_quote
from atest.application.ports import default_ports
from atest.domain import Recommendation, Workstream
from atest.domain.tickets import QuoteError

CHAMADO = "00534519"  # troca de tomadas e disjuntor numa agência (esteira SETA): um item cobrado duas vezes


def test_um_chamado_e_uma_pasta_com_dados_e_anexos(chamado):
    t = chamado(CHAMADO)

    assert t.id == CHAMADO
    assert t.data.workstream == Workstream.SETA
    assert t.data.category.value == "electrical"
    # Os anexos ficam em ordem e cada um sabe o próprio tipo (planilha, imagem, PDF).
    nomes = [a.name for a in t.attachments]
    assert nomes[0] == "Orcamento_ETA-2026-331.xlsx"
    assert [a.name for a in t.spreadsheets] == ["Orcamento_ETA-2026-331.xlsx"]
    assert sum(a.is_image for a in t.attachments) == 3


def test_o_orcamento_vem_da_planilha_excel_padrao(chamado):
    orcamento = read_ticket_quote(chamado(CHAMADO))

    assert orcamento.ticket_id == CHAMADO
    assert [i.n for i in orcamento.items] == [1, 2, 3, 4, 5]
    # O item 5 repete o item 1 (mesmo produto, mesma quantidade): é o defeito plantado neste chamado.
    assert orcamento.items[0].description.startswith("Tomada 2P+T 10A")
    assert orcamento.items[4].description.startswith("Tomada 2P+T 10A")
    assert orcamento.total_value == 654.0  # soma dos itens (campo calculado no modelo do domínio)


def test_planilha_fora_do_padrao_vira_quote_error(chamado, tmp_path):
    ruim = tmp_path / "Orcamento.xlsx"
    ruim.write_bytes(b"isto nao e um arquivo do Excel")
    t = chamado(CHAMADO)
    anexo = t.spreadsheets[0].model_copy(update={"path": ruim})

    # A etapa de checklist trata este erro: o item "orçamento" fica não atendido e o chamado volta ao fornecedor.
    with pytest.raises(QuoteError):
        read_ticket_quote(t, anexo)


def test_a_lpu_da_esteira_e_a_referencia_de_preco(ref):
    lpu = ref.lpu["SETA"]  # uma tabela por esteira (data/references/lpu/seta.xlsx)

    disjuntor = lpu["ELE-006"]
    assert disjuntor.reference_price == 32.0  # no orçamento do chamado ele veio a R$ 48,00
    # É este texto que vai no prompt de conferência do orçamento.
    assert "ELE-006" in ref.lpu_text("SETA")


def test_o_gabarito_diz_o_que_o_parecer_deveria_trazer(cfg):
    gabarito = load_ground_truth(cfg.ground_truth_dir, CHAMADO)

    assert gabarito.recommendation == Recommendation.RETURN_TO_SUPPLIER
    assert sorted(gabarito.findings) == ["duplicate_item", "price_above_reference"]
    # O modo simulado responde por ele; a validação compara o parecer real com ele.
    assert load_ground_truth(cfg.ground_truth_dir, "99999999") is None


def test_as_etapas_leem_o_chamado_pela_porta_e_nao_pelo_arquivo(cfg, chamado):
    # `default_ports(cfg)` devolve as portas ligadas aos adaptadores de arquivo (registradas pelo bootstrap).
    portas = default_ports(cfg)
    t = chamado(CHAMADO)

    # TicketSource.quote é a porta que a etapa de orçamento usa: trocar o adaptador (banco, S3, API) não muda a etapa.
    assert portas.tickets.quote(t).total_value == 654.0
