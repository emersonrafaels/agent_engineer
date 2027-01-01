"""Reuso das libs genéricas do Atest.AI (llm_gateway, imaging, obslog) em OUTRO projeto, sem o pacote `atest`.

As três libs não importam nada do Atest.AI. No outro projeto, instale só as que for usar:

    pip install -e <clone>/libs/llm_gateway[anthropic]   # ou [openai], [google], [pdf]
    pip install -e <clone>/libs/imaging
    pip install -e <clone>/libs/obslog

Rode:  python usar_libs.py <foto1.jpg> <foto2.jpg>
       (sem argumentos, usa duas fotos do histórico do clone, se o script estiver em <clone>/examples/reuso)

Nenhuma parte deste exemplo chama um modelo de verdade: o gateway usa um provedor falso. Para chamar o Claude, troque
`instances={"falso": ...}` por nada e o modelo por "anthropic:<modelo>", com ANTHROPIC_API_KEY no ambiente.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from imaging import compute_hashes, distance, exif_date
from llm_gateway import ProviderResponse, TextPart, Usage
from llm_gateway.client import GatewayClient, GatewayConfig
from obslog import EventLogger, JsonFormatter, bind, configure
from pydantic import BaseModel


# ---------------------------------------------------------------- 1. llm_gateway: saída estruturada (Pydantic)
class Resumo(BaseModel):
    titulo: str
    pontos: list[str]


class ProvedorFalso:
    """Qualquer objeto com `generate(req, output)` serve de provedor (interface `llm_gateway.contract.Provider`)."""

    def generate(self, req, output):
        obj = output(titulo=f"resposta de {req.model}", pontos=["trocou tomadas", "trocou disjuntor"])
        return ProviderResponse(obj=obj, usage=Usage(input=120, output=30), resolved_model=req.model)


def usar_gateway(cache: Path) -> None:
    client = GatewayClient(GatewayConfig(cache_dir=cache), instances={"falso": ProvedorFalso()})
    for tentativa in (1, 2):  # a 2ª sai do cache em disco, sem tokens
        resumo, chamada = client.structured(
            task="resumo",
            system="Resuma em um título e até 3 pontos.",
            parts=[TextPart("O fornecedor trocou seis tomadas e um disjuntor.")],
            output=Resumo,
            model="falso:modelo-a",
            max_tokens=500,
            meta={},
        )
        print(f"[gateway] tentativa {tentativa}: {resumo.titulo!r} | do cache={chamada.from_cache} | tokens={chamada.input_tokens}")


# ---------------------------------------------------------------- 2. imaging: foto reaproveitada (hash perceptual)
def usar_imaging(foto_a: Path, foto_b: Path) -> None:
    d = distance(compute_hashes(foto_a), compute_hashes(foto_b))
    # 0 = idênticas; 128 = máximo. O Atest.AI considera reaproveitada até [rubric] hash_max_distance.
    print(f"[imaging] distância entre as fotos: {d} | EXIF de {foto_a.name}: {exif_date(foto_a)}")


# ---------------------------------------------------------------- 3. obslog: log estruturado com contexto
def usar_obslog(pasta: Path) -> None:
    arquivo = configure(["meu_projeto"], json_path=pasta / "eventos.jsonl")
    log = EventLogger("meu_projeto")
    with bind(pedido="123"):  # todo evento dentro do bloco leva pedido=123
        log.event("analise_iniciada", origem="exemplo")
    print(f"[obslog] {arquivo.read_text(encoding='utf-8').strip()}")
    assert JsonFormatter  # o mesmo formatador serve para Datadog, Splunk, ELK, CloudWatch


if __name__ == "__main__":
    clone = Path(__file__).resolve().parents[2]
    fotos = [Path(p) for p in sys.argv[1:3]] or sorted((clone / "data/history/00498812/attachments").glob("*.jpg"))[:2]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        usar_gateway(Path(tmp) / "cache")
        usar_imaging(*fotos)
        usar_obslog(Path(tmp))
