"""Exemplo 4: foto reaproveitada de outro chamado (lib `imaging` + porta `PhotoIndexPort`).

Três peças, de fora para dentro:
    libs/imaging (hashes.py)                       hash perceptual: impressão digital que muda pouco quando a foto é
                                                   comprimida, reenviada por WhatsApp ou recortada
    atest/adapters/outbound/photo_index.py         PhotoIndex: os hashes de todas as fotos do histórico e dos chamados
    atest/application/stages/photos.py             PhotoStage pergunta à porta "essa foto já apareceu antes?" e cria o
                                                   apontamento reused_photo, que trava o chamado (exemplo 1)

Breakpoints sugeridos:
    libs/imaging/src/imaging/hashes.py             distance
    atest/adapters/outbound/photo_index.py         PhotoIndex.search   o limite estrito para foto escura ou tremida
    atest/application/stages/photos.py             PhotoStage.run
"""

from imaging import compute_hashes, distance, hashes_with_crops
from PIL import Image

from atest.application.pipeline import Orchestrator
from atest.domain import Recommendation

ORIGINAL = "00498812"  # chamado antigo (data/history), com as fotos originais
SUSPEITO = "00517706"  # CFTV: duas fotos dele são as do chamado antigo, reenviadas


def test_a_mesma_foto_comprimida_e_recortada_tem_hash_proximo(cfg, tmp_path):
    foto = cfg.history_dir / ORIGINAL / "attachments" / "IMG_20260614_093822.jpg"
    outra = cfg.history_dir / ORIGINAL / "attachments" / "IMG_20260614_094530.jpg"
    # "Reenvio por WhatsApp": corta 4% de cada borda e salva em JPEG de baixa qualidade.
    copia = tmp_path / "reenviada.jpg"
    with Image.open(foto) as img:
        w, h = img.size
        img.crop((int(w * 0.04), int(h * 0.04), int(w * 0.96), int(h * 0.96))).save(copia, quality=35)

    # A cópia é comparada com a original inteira e com recortes de borda dela (pega a foto cortada ou com moldura).
    recortes = hashes_with_crops(foto, cfg.rubric.hash_crops)
    d_copia = min(distance(compute_hashes(copia), h) for h in recortes)
    d_outra = min(distance(compute_hashes(outra), h) for h in recortes)

    assert d_copia <= cfg.rubric.hash_max_distance  # parecida o bastante: provável reaproveitamento
    assert d_outra > d_copia  # outra foto do mesmo serviço fica mais longe


def test_o_indice_acha_a_foto_original_no_historico(fabrica, cfg, chamado):
    indice = fabrica.photo_index()  # o mesmo que o bootstrap entrega à etapa de fotos (porta PhotoIndexPort)
    t = chamado(SUSPEITO)
    foto = t.attachment("WhatsApp Image 2026-09-30 at 15.02.11.jpeg")

    parecidas = indice.find(t.id, t.data.dates.supplier_submission, foto.path, cfg.rubric)

    distancia, mais_parecida = parecidas[0]
    assert mais_parecida.ticket_id == ORIGINAL
    assert mais_parecida.file == "IMG_20260614_093822.jpg"
    assert distancia <= cfg.rubric.hash_max_distance


def test_foto_reaproveitada_trava_o_chamado(orquestrador, chamado):
    parecer = orquestrador.analyze(chamado(SUSPEITO))

    reaproveitadas = [f for f in parecer.findings if f.kind == "reused_photo"]
    assert {f.reference for f in reaproveitadas} == {"WhatsApp Image 2026-09-30 at 15.02.11.jpeg", "IMG_20260930_150318.jpg"}
    assert all(ORIGINAL in f.evidence for f in reaproveitadas)  # a evidência cita o chamado de onde veio a foto
    assert parecer.recommendation == Recommendation.RETURN_LOCKED


def test_sem_indice_a_etapa_de_fotos_nao_procura_reaproveitamento(cfg, ref, orquestrador, chamado):
    # Trocar a porta muda o comportamento sem mudar a etapa: aqui o orquestrador é montado sem índice de fotos.
    sem_indice = Orchestrator(cfg, ref, orquestrador.client, photo_index=None)

    parecer = sem_indice.analyze(chamado(SUSPEITO))

    assert not any(f.kind == "reused_photo" for f in parecer.findings)
    assert parecer.recommendation != Recommendation.RETURN_LOCKED
