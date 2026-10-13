# ==============================================================================
# SCRIPT_ID: brain_cache_fuentes_truncado_tests
# DESCRIPTION: Robustez del cerebro (Tanda C): cache de get_brain() por perfil/modo,
#   cache de tokens de search invalidada por seq/tombstone, indice externo con tope LRU
#   (tokens, no texto), fuentes de search_memory validadas y documentos grandes troceados
#   en notas encadenadas (sin truncado silencioso).
# INPUTS: {}
# OUTPUTS: {"asserts": "comportamiento de brain.brain/hooks/vault_adapter"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlas_ai.brain import Brain, GraphStore, get_brain  # noqa: E402
from atlas_ai.brain import brain as brain_mod  # noqa: E402
from atlas_ai.brain.hooks import DEFAULT_SOURCES, search_memory_sync  # noqa: E402
from atlas_ai.brain.store import MAX_BODY  # noqa: E402
from atlas_ai.brain.vault_adapter import BrainVault  # noqa: E402


@pytest.fixture()
def profile(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS_AI_HOME", str(tmp_path / "perfil"))
    monkeypatch.setenv("ATLAS_AI_BRAIN_BASE", str(tmp_path / "base"))
    monkeypatch.delenv("MEMORY", raising=False)       # el .env del repo define MEMORY=development
    monkeypatch.setenv("ATLAS_MEMORY", "production")
    brain_mod.clear_brain_cache()
    yield tmp_path
    brain_mod.clear_brain_cache()


# ------------------------------------------------------------------ get_brain


def test_get_brain_reutiliza_la_instancia_y_ve_escrituras_externas(profile):
    a = get_brain()
    assert get_brain() is a
    a.note("Primera", "ndvi uno")
    # otro "proceso" escribe en el mismo grafo: la instancia cacheada lo ve por refresh incremental
    other = GraphStore(brain_mod.learning_root(), "learning")
    other.upsert_node(type="lesson", title="Desde otro proceso", body="ndvi dos")
    titles = {n["title"] for n in get_brain().search("ndvi", layers=("learning",))}
    assert titles == {"Primera", "Desde otro proceso"}


def test_get_brain_se_invalida_con_el_perfil_y_el_modo(profile, monkeypatch):
    a = get_brain()
    monkeypatch.setenv("ATLAS_AI_HOME", str(profile / "otro_perfil"))
    b = get_brain()
    assert b is not a and b.learning.root != a.learning.root
    monkeypatch.setenv("ATLAS_MEMORY", "development")
    c = get_brain()
    assert c is not b and c.mode == "development" and c.base.writable


def test_env_memory_generico_es_obsoleto_pero_se_acepta(profile, monkeypatch):
    from atlas_ai.tools import knowledge

    monkeypatch.delenv("ATLAS_MEMORY")
    monkeypatch.setenv("MEMORY", "learning")
    monkeypatch.setattr(knowledge, "_legacy_memory_warned", False)
    with pytest.warns(DeprecationWarning, match="ATLAS_MEMORY"):
        assert knowledge.get_mode() == "production"
    assert knowledge.set_mode("inventado")["valido"] == ["development", "production"]


# ------------------------------------------------------------------ cache de tokens


def test_cache_de_tokens_se_invalida_al_cambiar_o_borrar_el_nodo(tmp_path):
    s = GraphStore(tmp_path / "g", "learning")
    s.upsert_node(type="note", title="Nota", body="geoide raster")
    assert [h["title"] for h in s.search("geoide")] == ["Nota"]
    assert s._tok_cache                                     # quedo cacheado
    s.upsert_node(type="note", title="Nota", body="solo vectores")
    assert s.search("geoide") == [] and [h["title"] for h in s.search("vectores")] == ["Nota"]
    s.delete_node("note:nota")
    assert s.search("vectores") == [] and "note:nota" not in s._tok_cache


def test_touch_no_rompe_la_busqueda_con_cache(tmp_path):
    s = GraphStore(tmp_path / "g", "learning")
    s.upsert_node(type="script", title="Script NDVI", body="calcula ndvi")
    before = s.search("ndvi")[0]["score"]
    s.touch("script:script_ndvi")
    assert s.search("ndvi")[0]["score"] == before


# ------------------------------------------------------------------ fuentes


def _brain_with(tmp_path, monkeypatch) -> Brain:
    b = Brain(learning=GraphStore(tmp_path / "learning", "learning"),
              base=GraphStore(tmp_path / "base", "base", writable=False), mode="production")
    monkeypatch.setattr("atlas_ai.brain.get_brain", lambda: b)
    return b


def test_fuente_desconocida_es_error(tmp_path, monkeypatch):
    _brain_with(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="fuentes desconocidas"):
        search_memory_sync("ndvi", sources=["scripts", "inventada"])


def test_external_ya_no_es_una_fuente_valida(tmp_path, monkeypatch):
    b = _brain_with(tmp_path, monkeypatch)
    b.note("Leccion NDVI", "ndvi del usuario")
    assert "external" not in DEFAULT_SOURCES
    assert search_memory_sync("ndvi")
    with pytest.raises(ValueError, match="fuentes desconocidas"):
        search_memory_sync("ndvi", sources=["external"])


def test_learning_con_otras_fuentes_filtra_tipos_y_capa(tmp_path, monkeypatch):
    b = _brain_with(tmp_path, monkeypatch)
    b.note("Leccion NDVI", "ndvi lesson", type="lesson")
    b.add("script", "ndvi_script", body="ndvi code")
    res = search_memory_sync("ndvi", sources=["learning", "scripts"])
    assert {r["source"] for r in res} == {"script"} and {r["layer"] for r in res} == {"learning"}
    assert {r["source"] for r in search_memory_sync("ndvi", sources=["learning"])} == {"lesson", "script"}


# ------------------------------------------------------------------ documentos grandes


def test_documento_pequeno_no_se_trunca(tmp_path):
    b = Brain(learning=GraphStore(tmp_path / "l", "learning"), base=GraphStore(tmp_path / "b", "base", writable=False),
              mode="production")
    doc = b.record_document("Norma", "# Norma\ntexto corto", sections=[("Alcance", "a" * 30)])
    assert doc["truncated"] is False and doc["parts"] == 1 and len(doc["section_ids"]) == 1


def test_documento_grande_se_trocea_en_notas_encadenadas(tmp_path):
    b = Brain(learning=GraphStore(tmp_path / "l", "learning"), base=GraphStore(tmp_path / "b", "base", writable=False),
              mode="production")
    content = "".join(f"linea {i} " + "x" * 90 + "\n" for i in range(5000))     # ~480 KB
    assert len(content) > 2 * MAX_BODY
    doc = b.record_document("Informe grande", content)
    assert doc["truncated"] is True and doc["parts"] >= 3
    store = b.learning
    parts = [store.get_node("doc:informe_grande")] + [
        store.get_node(f"note:informe_grande_parte_{i}") for i in range(2, doc["parts"] + 1)]
    assert all(p is not None for p in parts)
    assert "".join(p["body"] for p in parts) == content                       # nada se perdio
    rels = {(e["src"], e["dst"], e["rel"]) for e in store.edges()}
    assert ("doc:informe_grande", "note:informe_grande_parte_2", "related") in rels
    assert ("note:informe_grande_parte_2", "doc:informe_grande", "part_of") in rels


def test_ingest_text_devuelve_secciones_y_aviso_de_troceo(tmp_path):
    b = Brain(learning=GraphStore(tmp_path / "l", "learning"), base=GraphStore(tmp_path / "b", "base", writable=False),
              mode="production")
    v = BrainVault(brain=b)
    md = "# T\n\n## Alcance\n" + "texto del alcance de la norma tecnica\n" * 3 + "\n## Otro\n" + "mas texto aqui y alla\n" * 3
    res = v.ingest_text(md, "Norma", source="n.md", dest_root=tmp_path, update_index=False)
    assert len(res["section_notes"]) == res["section_count"] == 2
    assert res["truncated"] is False and res["sections_dropped"] == 0
    big = v.ingest_text("# Gigante\n" + "palabra " * 80_000, "Gigante")
    assert big["truncated"] is True and big["parts"] > 1
