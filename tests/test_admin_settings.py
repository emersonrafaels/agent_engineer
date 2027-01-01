"""Portal de configuração: BDI, modelos, limites de execução, custos e qualidade, que antes só mudavam por arquivo."""

import copy
import shutil
import time

import llm_gateway as providers
import pytest
from fastapi.testclient import TestClient

from atest.adapters.outbound import portal_settings
from atest.adapters.outbound.llm import ProviderClient
from atest.admin import AdminError, AdminStore, validate_section
from atest.api import create_app
from atest.database import Database
from atest.domain import Branch
from atest.repository import References

from .test_admin import _login, admin_cfg  # noqa: F401  (fixture)

SECTIONS = ("bdi", "waiver", "models", "execution", "costs", "quality")
RECIFE = Branch(code="6104", name="Recife Boa Viagem")


@pytest.fixture()
def store(admin_cfg):  # noqa: F811
    return AdminStore(Database(admin_cfg.database_file), admin_cfg.admin)


def _data(store, cfg, section):
    return copy.deepcopy(store.section_data(section, cfg))


def _run(c: TestClient, ticket: str) -> dict:
    """Um chamado no modo simulado, na Fase 1: sem o índice de fotos, que não interessa ao preço e leva minutos."""
    run = c.post("/api/runs", json={"tickets": [ticket], "mode": "simulated", "phase": 1}).json()
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        r = c.get(f"/api/runs/{run['id']}").json()
        if r["status"] == "completed":
            return r["tickets"][ticket]["assessment"]
        time.sleep(0.05)
    raise AssertionError("execução não terminou")


# ------------------------------------------------------------------ comum às seções
def test_nothing_saved_changes_nothing(store, admin_cfg):  # noqa: F811
    eff = store.apply(admin_cfg)
    assert eff.signature() == admin_cfg.signature() and eff.bdi_overrides == {}
    for section in SECTIONS:
        # salvar sem mudar nada também não grava ajuste
        store.save(section, _data(store, admin_cfg, section), admin_cfg, "t", "igual")
        assert store.latest(section)["data"] is None
    assert store.apply(admin_cfg).signature() == admin_cfg.signature()


def test_saves_only_the_diff_follows_the_file_and_restores(store, admin_cfg):  # noqa: F811
    d = _data(store, admin_cfg, "execution")
    d["pipeline"]["parallel"] = 7
    d["llm"]["provider_options"]["iara"]["max_concurrent"] = 2
    vid = store.save("execution", d, admin_cfg, "t", "mais rápido")
    assert store.latest("execution")["data"] == {
        "pipeline": {"parallel": 7},
        "llm": {"provider_options": {"iara": {"max_concurrent": 2}}},
    }
    summary = store.history()[0]["summary"]
    assert "Chamados em paralelo: 3 → 7" in summary and "IARA: chamadas ao mesmo tempo: 0 → 2" in summary

    # o arquivo muda uma chave que o portal não tocou: ela vale; as outras opções da IARA continuam no lugar
    newer = admin_cfg.with_overrides(**{"llm.max_images_per_call": 9, "pipeline.parallel": 4})
    eff = store.apply(newer)
    assert (eff.llm.max_images_per_call, eff.pipeline.parallel) == (9, 7)
    iara = eff.llm.provider_options["iara"]
    assert iara["max_concurrent"] == 2 and iara["models"] == admin_cfg.llm.provider_options["iara"]["models"]

    store.save("execution", None, admin_cfg, "t", "padrão")
    assert store.apply(admin_cfg).pipeline.parallel == 3
    store.save("execution", store.version(vid)["data"], admin_cfg, "t", "de novo")
    assert store.apply(admin_cfg).pipeline.parallel == 7


@pytest.mark.parametrize("section", SECTIONS)
def test_sections_need_login(admin_cfg, section):  # noqa: F811
    c = TestClient(create_app(admin_cfg))
    assert c.put(f"/api/admin/config/{section}", json={"data": {}, "comment": "x"}).status_code == 401
    assert c.post(f"/api/admin/config/{section}/reset", json={"comment": "x"}).status_code == 401


@pytest.mark.parametrize(
    ("section", "patch", "message"),
    [
        ("execution", {"paths": {"data": "C:/"}}, "não pode ser mudado"),
        ("execution", {"execution": {"mode": "api"}}, "não pode ser mudado"),
        ("execution", {"llm": {"provider_options": {"iara": {"environment": "prod"}}}}, "não pode ser mudado"),
        ("quality", {"admin": {"seed_users": []}}, "não pode ser mudado"),
        ("execution", {"pipeline": {"parallel": 0}}, "Valor inválido"),
        ("waiver", {"pipeline": {"documents_waived_without_images": ["quote_doc"]}}, "Valor inválido"),
        ("execution", {"llm": {"timeout_min_s": 700}}, "menor ou igual ao máximo"),
        ("execution", {"llm": {"effort": "turbo"}}, "Esforço"),
        ("execution", {"llm": {"provider_options": {"iara": {"max_concurrent": -1}}}}, "0 .sem limite. a 100"),
        ("models", {"models": {"main": "xpto:modelo"}}, "desconhecido"),
        ("models", {"models": {"main": "anthropic:"}}, "provedor:modelo"),
        ("models", {"models": {"main": "iara:gpt-oss-20b"}}, "não lê imagens"),
        ("models", {"models": {"tasks": {"photos": "iara:gpt-oss-20b"}}}, "não lê imagens"),
        ("models", {"models": {"tasks": {"tarefa_nova": "anthropic:x"}}}, "Tarefa desconhecida"),
        ("models", {"panel": {"providers": {"anthropic": {"main": "openai:gpt-4.1"}}}}, "outro provedor"),
        ("models", {"panel": {"providers": {"novo": {"main": "a", "fast": "b"}}}}, "Provedor fora"),
        ("models", {"llm": {"provider_options": {"iara": {"pdf_mode": "fax"}}}}, "envio de PDF"),
        ("costs", {"costs": {"usd_brl_rate": 0}}, "Valor inválido"),
        ("costs", {"costs": {"prices": {"novo": {"input": 1}}}}, "preencha entrada"),
        ("quality", {"validation": {"accuracy_min": 85}}, "Valor inválido"),
        ("quality", {"admin": {"session_hours": 0}}, "Valor inválido"),
        ("bdi", {"Nordeste": {"SETA": 0.25}}, "fora do limite"),
        ("bdi", {"Nordeste": {"SETA": 125}}, "fora do limite"),
        ("bdi", {"Nordeste": {"SETA": "1,25"}}, "precisa ser um número"),
        ("bdi", {"Nordeste": {"OUTRA": 1.2}}, "esteira desconhecida"),
        ("bdi", {"Nordeste": {"SETA": 1.2}, " nordeste ": {"SETA": 1.3}}, "duas vezes"),
        ("bdi", {" ": {"SETA": 1.2}}, "precisa de um nome"),
    ],
)
def test_refuses_bad_values(admin_cfg, section, patch, message):  # noqa: F811
    with pytest.raises(AdminError, match=message):
        validate_section(section, patch, admin_cfg)


# ------------------------------------------------------------------ BDI
def test_bdi_override_wins_over_the_sheet(store, admin_cfg):  # noqa: F811
    d = _data(store, admin_cfg, "bdi")
    assert d["Nordeste"]["SETA"] == 1.25
    d["Nordeste"]["SETA"] = 1.4
    d["Sul"]["SETA"] = None  # a linha sai da tabela
    d["Região Nova"] = {"*": 1.1}
    store.save("bdi", d, admin_cfg, "t", "reajuste")
    assert store.latest("bdi")["data"] == {"Nordeste": {"SETA": 1.4}, "Sul": {"SETA": None}, "Região Nova": {"*": 1.1}}
    assert "BDI Nordeste, SETA: 1,25 → 1,4" in store.history()[0]["summary"]
    assert "BDI Sul, SETA: 1,15 → sem BDI" in store.history()[0]["summary"]

    eff = store.apply(admin_cfg)
    assert eff.signature() != admin_cfg.signature()
    assert References(admin_cfg).bdi(RECIFE, "SETA").factor == 1.25
    ref = References(eff)
    assert ref.bdi(RECIFE, "SETA").factor == 1.4
    assert ref.bdi(RECIFE, "SISR").factor == 1.0  # a outra esteira segue a planilha
    assert {(r.region, r.workstream) for r in ref.bdi_table[1]} >= {("Região Nova", ""), ("Sul", "SISR")}
    assert ("Sul", "SETA") not in {(r.region, r.workstream) for r in ref.bdi_table[1]}


def test_bdi_region_is_matched_without_accent_or_case(store, admin_cfg):  # noqa: F811
    saved = validate_section("bdi", {"centro-oeste": {"SETA": 1.5}}, admin_cfg)
    assert saved["Centro-Oeste"]["SETA"] == 1.5 and "centro-oeste" not in saved


def test_bdi_changes_the_price_limit_in_the_assessment(admin_cfg):  # noqa: F811
    """O mesmo chamado do Sudeste, antes e depois de mudar o BDI no portal, sem reiniciar o servidor."""
    c = TestClient(create_app(admin_cfg))
    h = _login(c)
    ref = References(admin_cfg)
    ticket = next(
        t["ticket_id"]
        for t in c.get("/api/tickets").json()
        if t["workstream"] == "SETA" and (t["expected"] or {}).get("recommendation") == "approve"
        and ref.bdi(Branch(code=t["branch_code"], name=t["branch_name"]), "SETA").region == "Sudeste"
    )
    before = _run(c, ticket)
    assert before["bdi"]["factor"] == 1.1
    r = c.put("/api/admin/config/bdi", json={"data": {"Sudeste": {"SETA": 1.0}}, "comment": "teste"}, headers=h)
    assert r.status_code == 200, r.text
    after = _run(c, ticket)
    assert after["bdi"]["factor"] == 1.0
    priced = [(b, a) for b, a in zip(before["items"], after["items"], strict=True) if b.get("lpu_price")]
    assert priced and all(a["reference_price"] == a["lpu_price"] < b["reference_price"] for b, a in priced)


def test_broken_sheet_does_not_close_the_portal(admin_cfg, tmp_path):  # noqa: F811
    refs = tmp_path / "references"
    shutil.copytree(admin_cfg.references_dir, refs, ignore=shutil.ignore_patterns("bdi"))
    (refs / "bdi").mkdir()
    (refs / "bdi" / "bdi.csv").write_text("regiao;esteira;bdi\nSul;SETA;0,15\n", encoding="utf-8")
    c = TestClient(create_app(admin_cfg.with_overrides(**{"paths.references": refs})))
    h = _login(c)
    o = c.get("/api/admin/overview", headers=h)
    assert o.status_code == 200 and "linha 2" in o.json()["errors"]["bdi"]
    r = c.put("/api/admin/config/bdi", json={"data": {"Sul": {"SETA": 1.2}}, "comment": "x"}, headers=h)
    assert r.status_code == 422 and "planilha de BDI" in r.json()["detail"]


# ------------------------------------------------------------------ modelos
def test_models_reach_the_panel_and_empty_follows_the_role(store, admin_cfg):  # noqa: F811
    d = _data(store, admin_cfg, "models")
    d["models"]["main"] = "openai:gpt-4.1"
    d["models"]["tasks"] = {"assessment": "anthropic:claude-haiku-5-5", "photos": ""}
    d["models"]["fallback"]["fast"] = ""
    d["panel"]["providers"]["openai"]["enabled"] = True
    store.save("models", d, admin_cfg, "t", "troca")
    assert store.latest("models")["data"] == {
        "models": {"main": "openai:gpt-4.1", "tasks": {"assessment": "anthropic:claude-haiku-5-5"}, "fallback": {"fast": ""}},
        "panel": {"providers": {"openai": {"enabled": True}}},
    }
    c = TestClient(create_app(admin_cfg))
    cfg_now = c.get("/api/config").json()
    assert cfg_now["main_model"] == "openai:gpt-4.1"
    assert [p["id"] for p in cfg_now["provider_choices"]][:1] == ["openai"]

    from atest.application.session import LlmSession

    session = LlmSession(None, store.apply(admin_cfg), "x")
    assert session.model_for_task("photos", fast=False)[0] == "openai:gpt-4.1"
    assert session.model_for_task("assessment", fast=True) == ("anthropic:claude-haiku-5-5", None)

    # provedor que saiu do arquivo: a sobra do ajuste não derruba a configuração
    left = {k: v.model_dump() for k, v in admin_cfg.panel.providers.items() if k != "openai"}
    assert "openai" not in store.apply(admin_cfg.with_overrides(**{"panel.providers": left})).panel.providers


def test_provider_options_take_effect_without_restart(store, admin_cfg, monkeypatch):  # noqa: F811
    """A instância do provedor era criada uma vez por processo: a opção nova só valeria depois de reiniciar."""
    monkeypatch.setenv("IARA_CLIENT_ID", "id")
    monkeypatch.setenv("IARA_CLIENT_SECRET", "secret")
    providers.clear_instances()
    try:
        old = ProviderClient(admin_cfg).provider("iara")
        assert ProviderClient(admin_cfg).provider("iara") is old  # mesma configuração, mesma instância
        d = _data(store, admin_cfg, "models")
        d["llm"]["provider_options"]["iara"]["pdf_mode"] = "text"
        store.save("models", d, admin_cfg, "t", "pdf")
        new = ProviderClient(store.apply(admin_cfg)).provider("iara")
        assert (old.pdf_mode, new.pdf_mode) == ("file", "text")
    finally:
        providers.clear_instances()


# ------------------------------------------------------------------ custos, qualidade e régua
def test_costs_add_edit_and_drop_prices(store, admin_cfg):  # noqa: F811
    from atest.application.costs import CostCalculator

    d = _data(store, admin_cfg, "costs")
    d["costs"]["usd_brl_rate"] = 6.0
    d["costs"]["prices"]["iara:gpt-4.1"]["input"] = 3.5
    d["costs"]["prices"]["openai:modelo-1.5"] = {"input": 1, "output": 2, "cache_write": 0, "cache_read": 0}
    store.save("costs", d, admin_cfg, "t", "câmbio")
    assert store.latest("costs")["data"]["costs"]["prices"]["iara:gpt-4.1"] == {"input": 3.5}
    summary = " | ".join(store.history()[0]["summary"])
    assert "Cotação do dólar (R$): 5,4 → 6" in summary and "iara:gpt-4.1: entrada 2 → 3,5" in summary
    eff = store.apply(admin_cfg)
    assert eff.signature() == admin_cfg.signature()  # custo não muda a análise
    calc = CostCalculator(eff)
    assert calc.to_brl(1) == 6.0 and calc.usd("openai:modelo-1.5", 1_000_000, 0) == 1.0
    assert calc.price("iara:gpt-4.1").output == admin_cfg.costs.prices["iara:gpt-4.1"].output

    d = _data(store, admin_cfg, "costs")
    del d["costs"]["prices"]["openai:modelo-1.5"]
    store.save("costs", d, admin_cfg, "t", "tira")
    assert "openai:modelo-1.5" not in store.apply(admin_cfg).costs.prices

    # preço ajustado de um modelo que saiu do arquivo: fica incompleto e é ignorado
    left = {k: v.model_dump() for k, v in admin_cfg.costs.prices.items() if k != "iara:gpt-4.1"}
    assert "iara:gpt-4.1" not in store.apply(admin_cfg.with_overrides(**{"costs.prices": left})).costs.prices


def test_login_rules_change_without_restart(admin_cfg):  # noqa: F811
    c = TestClient(create_app(admin_cfg))
    h = _login(c)
    r = c.put("/api/admin/config/quality", json={"data": {"admin": {"max_failed_logins": 2}}, "comment": "x"}, headers=h)
    assert r.status_code == 200, r.text
    bad = {"username": "tester", "password": "errada"}
    codes = [c.post("/api/admin/login", json=bad).status_code for _ in range(3)]
    assert codes == [401, 401, 429]


def test_waived_documents_reach_the_checklist(store, admin_cfg):  # noqa: F811
    d = _data(store, admin_cfg, "waiver")
    d["pipeline"]["documents_waived_without_images"] = []
    store.save("waiver", d, admin_cfg, "t", "cobra tudo")
    assert store.history()[0]["summary"] == [
        "Documentos não cobrados sem nenhuma imagem: termo de conclusão, relatório técnico → nenhum"
    ]
    store.save("execution", None, admin_cfg, "t", "padrão")  # os limites de execução não mexem na dispensa
    eff = store.apply(admin_cfg)
    assert eff.pipeline.documents_waived_without_images == [] and eff.signature() != admin_cfg.signature()


def test_special_causes_and_crops(store, admin_cfg):  # noqa: F811
    rubric = admin_cfg.rubric.model_dump(mode="json")
    good = copy.deepcopy(rubric)
    code = admin_cfg.catalog.codes("symptoms")[0]
    good["special_causes"]["vandalism"].append(code)
    good["hash_crops"] = [0.05]
    store.save("rubric", good, admin_cfg, "t", "causa")
    assert store.apply(admin_cfg).rubric.cause_of("x", code) == "vandalism"
    assert any("Causa especial Vandalismo" in s for s in store.history()[0]["summary"])
    for key, value, message in (
        ("special_causes", {**rubric["special_causes"], "vandalism": ["nao_existe"]}, "não está no cadastro"),
        ("special_causes", {"vandalism": []}, "definidas no código"),
        ("hash_crops", [0.6], "Recortes"),
    ):
        with pytest.raises(AdminError, match=message):
            validate_section("rubric", {**rubric, key: value}, admin_cfg)


def test_overview_never_exposes_credentials(admin_cfg, monkeypatch):  # noqa: F811
    monkeypatch.setenv("OPENAI_API_KEY", "segredo-que-nao-pode-sair")
    c = TestClient(create_app(admin_cfg))
    h = _login(c)
    o = c.get("/api/admin/overview", headers=h)
    assert "openai" in o.json()["models"]["keyed_providers"] and "segredo-que-nao-pode-sair" not in o.text
    assert o.json()["prompts"]["version"] == admin_cfg.prompts.version
    assert set(portal_settings.PATHS) < set(o.json()["sections"])


def test_every_portal_path_exists_in_the_settings(admin_cfg):  # noqa: F811
    for section, paths in portal_settings.PATHS.items():
        assert portal_settings.paths_of(section, admin_cfg) == list(paths)
        assert set(paths) <= set(portal_settings.LABEL_PT)
        assert portal_settings.settings_data(section, admin_cfg)
