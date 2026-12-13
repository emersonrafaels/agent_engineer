"""Exemplo 7: o produto de ponta a ponta, pelas quatro portas de entrada (adaptadores de entrada).

    CLI       python main.py --ticket <id>           → parecer em JSON na saída padrão
    Lote      python main.py (execution.action=batch) → banco + output/runs/<run_id>/ (summary.csv, pareceres, avaliação)
    Lambda    main.lambda_handler(evento)             → {"ok": ..., "assessment": ...} (ou resposta HTTP)
    Painel    API HTTP (FastAPI)                      → POST /api/runs, acompanha, lê o parecer, grava o feedback

Tudo em modo simulado (sem chave e sem custo) e com banco, logs e saídas em pasta temporária: os arquivos rastreados
em output/ não mudam. Marcados com `e2e`: `pytest -m e2e` roda só estes; `pytest -m "not e2e"` pula.

Breakpoints sugeridos:
    atest/adapters/inbound/cli.py                main, Application.run_batch
    atest/adapters/inbound/lambda_handler.py     TicketHandler.handle
    atest/adapters/inbound/http/routes/runs.py   a rota POST /api/runs
    atest/adapters/inbound/http/run_manager.py   onde a execução do painel roda em segundo plano
    atest/application/batch.py                   BatchRunner.run
"""

import base64
import csv
import json
import time

import pytest
from fastapi.testclient import TestClient

from atest.adapters.inbound import cli
from atest.adapters.inbound.cli import Application, main
from atest.adapters.inbound.http.app import create_app
from atest.adapters.inbound.lambda_handler import TicketHandler
from atest.adapters.outbound.config_loader import load_settings
from atest.adapters.outbound.sqlite_store import Database
from atest.application.batch import BatchRunner
from atest.domain import Recommendation

from .conftest import HASH_CACHE

pytestmark = pytest.mark.e2e

CHAMADO = "00534519"  # elétrica, item cobrado duas vezes → devolver ao fornecedor


@pytest.fixture()
def ambiente(monkeypatch, tmp_path):
    """Variáveis ATEST_<SECAO>__<CHAVE>: é assim que a CLI e a Lambda recebem a configuração (além dos TOML)."""
    env = {
        "ATEST_EXECUTION__MODE": "simulated",
        "ATEST_LLM__USE_DISK_CACHE": "false",
        "ATEST_OBSERVABILITY__LOG_CONSOLE": "false",
        "ATEST_PANEL__SIMULATED_DELAY_S": "0",
        "ATEST_PATHS__OUTPUT": str(tmp_path / "output"),
        "ATEST_PATHS__DATABASE": str(tmp_path / "atest.db"),
        "ATEST_PATHS__LOGS": str(tmp_path / "logs"),
        "ATEST_PATHS__CACHE": str(HASH_CACHE),
    }
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(cli, "_handler", None)  # a Lambda guarda o handler entre invocações ("contêiner quente")
    # load_settings guarda a configuração por processo (lru_cache): sem limpar, a CLI reusaria a de outro teste e
    # gravaria nos caminhos dos TOML (output/ rastreado) em vez dos daqui.
    load_settings.cache_clear()
    assert load_settings().logs_dir == tmp_path / "logs"  # trava de segurança: nada vai para o output/ do projeto
    yield tmp_path
    load_settings.cache_clear()  # os próximos testes voltam a ler a configuração sem estas variáveis


@pytest.fixture()
def isolada(cfg, tmp_path):
    """A `cfg` com banco, saídas e logs só deste teste: execuções e feedback gravados aqui não aparecem nos outros
    testes (o painel, por exemplo, soma o feedback do banco inteiro em /api/metrics)."""
    return cfg.with_overrides(
        **{"paths.database": tmp_path / "atest.db", "paths.output": tmp_path / "output", "paths.logs": tmp_path / "logs"}
    )


# ----------------------------------------------------------------------------- CLI
def test_cli_analisa_um_chamado_e_imprime_o_parecer(ambiente, capsys):
    with pytest.raises(SystemExit) as saida:
        main(["--ticket", CHAMADO])

    assert saida.value.code == 0
    resposta = json.loads(capsys.readouterr().out)
    assert resposta["ok"] and resposta["ticket_id"] == CHAMADO
    assert resposta["assessment"]["recommendation"] == Recommendation.RETURN_TO_SUPPLIER.value

    # O log JSON (lib obslog) tem um evento por passo, todos com o id da execução e do chamado.
    linhas = [json.loads(linha) for linha in (ambiente / "logs" / "atest.jsonl").read_text(encoding="utf-8").splitlines()]
    eventos = [linha.get("event") for linha in linhas if linha.get("ticket") == CHAMADO]
    assert eventos[0] == "ticket_start" and "ticket_end" in eventos
    assert {"stage_start", "stage_end", "llm_call"} <= set(eventos)  # cada etapa e cada pergunta ao modelo


def test_cli_com_chamado_inexistente_sai_com_erro(ambiente, capsys):
    with pytest.raises(SystemExit) as saida:
        main(["--ticket", "99999999"])

    assert saida.value.code == 1
    resposta = json.loads(capsys.readouterr().out)
    assert resposta == {"ok": False, "error": "Chamado 99999999 não encontrado.", "status": 404}


# ----------------------------------------------------------------------------- lote
def test_lote_grava_o_banco_e_as_saidas_da_execucao(isolada, capsys):
    ids = ["00530121", CHAMADO, "00517706", "00523310"]
    lote = isolada.with_overrides(**{"execution.action": "batch", "execution.tickets": ids})

    assert Application(lote).run() == 0

    impresso = capsys.readouterr().out
    assert all(t in impresso for t in ids)  # uma linha por chamado concluído
    (pasta,) = (isolada.output_dir / "runs").iterdir()  # uma pasta por execução: output/runs/<run_id>/
    with open(pasta / "summary.csv", encoding="utf-8") as f:
        resumo = {linha["ticket_id"]: linha for linha in csv.DictReader(f, delimiter=";")}
    assert {t: resumo[t]["recommendation"] for t in ids} == {
        "00530121": "approve",
        CHAMADO: "return_to_supplier",
        "00517706": "return_locked",
        "00523310": "checklist_returned",
    }
    assert sorted(p.stem for p in (pasta / "assessments").glob("*.json")) == sorted(ids)
    with open(pasta / "checklist_returns.csv", encoding="utf-8") as f:
        devolvidos = list(csv.DictReader(f, delimiter=";"))
    assert [d["ticket_id"] for d in devolvidos] == ["00523310"]  # só o do checklist, com o que falta
    assert devolvidos[0]["missing"] == "after_photo,removed_items_photo,certificate"
    avaliacao = json.loads((pasta / "evaluation.json").read_text(encoding="utf-8"))
    assert avaliacao["exact_recommendation"] == len(ids)  # todas as recomendações bateram com o gabarito


def test_lote_pelo_caso_de_uso_com_o_banco(isolada, demo):
    # O mesmo que o painel e a CLI fazem por baixo: BatchRunner (aplicação) + Database (adaptador da porta RunStore).
    banco = Database(isolada.database_file)
    concluidos = []

    resultado = BatchRunner(isolada, database=banco).run(demo, on_complete=lambda tid, parecer, erro: concluidos.append(tid))

    assert not resultado.errors and len(resultado.assessments) == len(demo) == 13
    assert sorted(concluidos) == sorted(demo)
    assert resultado.evaluation.exact_recommendation == 13
    salvos = banco.run_assessments(resultado.run_id)
    assert len(salvos) == 13 and all(p.record_id for p in resultado.assessments)


# ----------------------------------------------------------------------------- Lambda
@pytest.fixture()
def lambda_(isolada) -> TicketHandler:
    return TicketHandler(isolada)


def test_lambda_com_o_id_de_um_chamado_da_pasta(lambda_):
    resposta = lambda_.handle({"ticket_id": CHAMADO})

    assert resposta["ok"] and resposta["status"] == 200
    assert resposta["assessment"]["recommendation"] == "return_to_supplier"


def test_lambda_com_o_chamado_e_os_anexos_no_proprio_evento(lambda_, cfg):
    # Como um sistema externo mandaria: os dados do chamado + cada anexo em base64 (ou s3_uri).
    pasta = cfg.tickets_dir / CHAMADO
    evento = {
        "ticket": json.loads((pasta / "ticket.json").read_text(encoding="utf-8")),
        "attachments": [
            {"file_name": a.name, "content_base64": base64.b64encode(a.read_bytes()).decode()}
            for a in sorted((pasta / "attachments").iterdir())
        ],
    }

    resposta = lambda_.handle(evento)

    assert resposta["ok"], resposta.get("error")
    assert resposta["assessment"]["recommendation"] == "return_to_supplier"


def test_lambda_atras_do_api_gateway_responde_em_http(lambda_):
    evento_http = {"requestContext": {"http": {"method": "POST"}}, "body": json.dumps({"ticket_id": CHAMADO})}

    resposta = lambda_.handle(evento_http)

    assert resposta["statusCode"] == 200
    assert json.loads(resposta["body"])["assessment"]["ticket_id"] == CHAMADO


@pytest.mark.parametrize(
    ("evento", "status"),
    [
        pytest.param({}, 400, id="sem_ticket"),
        pytest.param({"ticket_id": "123"}, 400, id="id_invalido"),
        pytest.param({"ticket_id": "99999999"}, 404, id="chamado_inexistente"),
    ],
)
def test_lambda_devolve_erro_em_vez_de_excecao(lambda_, evento, status):
    resposta = lambda_.handle(evento)

    assert resposta["ok"] is False and resposta["status"] == status and resposta["error"]


# ----------------------------------------------------------------------------- painel (API HTTP)
def _esperar(api: TestClient, run_id: str, limite_s: float = 240) -> dict:
    """A execução roda em segundo plano (run_manager): o painel consulta até terminar."""
    fim = time.monotonic() + limite_s
    while time.monotonic() < fim:
        execucao = api.get(f"/api/runs/{run_id}").json()
        if execucao["status"] != "running":
            return execucao
        time.sleep(0.05)
    raise AssertionError("a execução não terminou")


def test_painel_roda_um_chamado_mostra_o_parecer_e_grava_o_feedback(isolada):
    api = TestClient(create_app(isolada))

    # 1. A pessoa analista escolhe o chamado e manda rodar.
    pedido = api.post("/api/runs", json={"tickets": [CHAMADO], "mode": "simulated"})
    assert pedido.status_code == 200, pedido.text
    execucao = _esperar(api, pedido.json()["id"])
    assert execucao["status"] == "completed"

    # 2. Abre o parecer (o mesmo JSON do banco).
    item = execucao["tickets"][CHAMADO]
    assert item["status"] == "done"
    record_id = item["assessment"]["record_id"]
    parecer = api.get(f"/api/assessments/{record_id}").json()
    assert parecer["recommendation"] == "return_to_supplier"

    # 3. Concorda em parte: marca um apontamento como improcedente. O feedback alimenta a calibração da régua.
    fb = api.post(
        f"/api/assessments/{record_id}/feedback",
        json={"action": "adjust", "unfounded_findings": ["price_above_reference"], "comment": "exemplo"},
    )
    assert fb.status_code == 201, fb.text
    assert fb.json()["atest_recommendation"] == "return_to_supplier"
    assert [f["action"] for f in api.get(f"/api/assessments/{record_id}/feedback").json()] == ["adjust"]

    # 4. O histórico do chamado mostra a análise feita.
    assert api.get(f"/api/tickets/{CHAMADO}/history").status_code == 200


def test_painel_recusa_chamado_que_nao_existe(isolada):
    api = TestClient(create_app(isolada))

    assert api.get("/api/tickets/99999999").status_code == 404
    assert api.get("/api/assessments/987654321").status_code == 404
