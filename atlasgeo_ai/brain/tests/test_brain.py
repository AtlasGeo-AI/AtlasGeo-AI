# ==============================================================================
# SCRIPT_ID: brain_core_tests
# DESCRIPTION: Tests del cerebro propio (grafo JSONL): nodos/aristas, lectura
#   incremental entre "procesos", cambios desde un seq (tiempo real), busqueda,
#   capas BASE/APRENDIZAJE segun el modo y los helpers de aprendizaje
#   (script, ejecucion, documento, leccion). Todo en tmp_path.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de atlasgeo_ai.brain"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.brain import Brain, GraphStore, slugify  # noqa: E402


def _store(tmp_path: Path, name="g", layer="learning", writable=True) -> GraphStore:
    return GraphStore(tmp_path / name, layer, writable=writable)


def _brain(tmp_path: Path, base_writable=False) -> Brain:
    return Brain(learning=_store(tmp_path, "learning", "learning"),
                 base=_store(tmp_path, "base", "base", writable=base_writable))


# ------------------------------------------------------------------ store


def test_upsert_conserva_created_y_suma_etiquetas(tmp_path):
    s = _store(tmp_path)
    a = s.upsert_node(type="lesson", title="Usar CRS proyectado", body="v1", tags=["crs"])
    b = s.upsert_node(type="lesson", title="Usar CRS proyectado", body="v2", tags=["utm"])
    assert a["id"] == b["id"] == "lesson:usar_crs_proyectado"
    assert b["created"] == a["created"] and b["body"] == "v2" and b["tags"] == ["crs", "utm"]
    assert len(s.nodes()) == 1 and b["seq"] > a["seq"]


def test_validaciones(tmp_path):
    s = _store(tmp_path)
    with pytest.raises(ValueError, match="tipo de nodo"):
        s.upsert_node(type="magia", title="x")
    a = s.upsert_node(type="note", title="a")
    with pytest.raises(ValueError, match="relacion"):
        s.add_edge(a["id"], "note:b", "inventada")
    with pytest.raises(ValueError, match="consigo mismo"):
        s.add_edge(a["id"], a["id"], "related")


def test_aristas_acumulan_peso(tmp_path):
    s = _store(tmp_path)
    s.upsert_node(type="script", title="a")
    s.upsert_node(type="mcp", title="qgis")
    s.add_edge("script:a", "mcp:qgis", "part_of")
    e = s.add_edge("script:a", "mcp:qgis", "part_of")
    assert e["weight"] == 2.0 and len(s.edges()) == 1


def test_persistencia_y_lectura_incremental_entre_procesos(tmp_path):
    writer, reader = _store(tmp_path, "shared"), _store(tmp_path, "shared")
    assert reader.nodes() == []
    writer.upsert_node(type="note", title="uno")
    new_nodes, new_edges = reader.refresh()
    assert [n["id"] for n in new_nodes] == ["note:uno"] and new_edges == []
    assert reader.refresh() == ([], [])                       # nada nuevo
    writer.upsert_node(type="note", title="dos")
    assert [n["id"] for n in reader.refresh()[0]] == ["note:dos"]
    assert {n["id"] for n in _store(tmp_path, "shared").nodes()} == {"note:uno", "note:dos"}


def test_linea_incompleta_no_se_pierde(tmp_path):
    s = _store(tmp_path)
    s.upsert_node(type="note", title="a")
    f = s.root / "nodes.jsonl"
    with f.open("ab") as fh:
        fh.write(b'{"id":"note:b","type":"note","title":"b","seq":9999999999999999999')      # escritura a medias
    other = GraphStore(s.root, "learning")
    assert [n["id"] for n in other.nodes()] == ["note:a"]
    with f.open("ab") as fh:
        fh.write(b"}\n")
    assert "note:b" in {n["id"] for n in other.nodes()}


def test_lineas_corruptas_se_ignoran(tmp_path):
    root = tmp_path / "g"
    root.mkdir()
    (root / "nodes.jsonl").write_text('NO_JSON\n[1,2]\n{"id":"note:x","type":"note","title":"x","seq":1}\n', encoding="utf-8")
    assert [n["id"] for n in GraphStore(root, "learning").nodes()] == ["note:x"]


def test_changes_devuelve_solo_lo_nuevo(tmp_path):
    s = _store(tmp_path)
    s.upsert_node(type="note", title="a")
    first = s.changes(0)
    assert len(first["nodes"]) == 1 and first["seq"] == first["nodes"][0]["seq"]
    assert s.changes(first["seq"])["nodes"] == []
    s.upsert_node(type="note", title="b")
    s.add_edge("note:a", "note:b", "related")
    nxt = s.changes(first["seq"])
    assert [n["id"] for n in nxt["nodes"]] == ["note:b"] and len(nxt["edges"]) == 1


def test_search_ranking_tildes_y_filtro_de_tipo(tmp_path):
    s = _store(tmp_path)
    s.upsert_node(type="lesson", title="Reproyección de capas", body="usa UTM", tags=["crs"])
    s.upsert_node(type="script", title="buffer", body="menciona reproyeccion una vez")
    res = s.search("reproyeccion")
    assert res[0]["type"] == "lesson" and res[0]["score"] > res[1]["score"]
    assert [r["type"] for r in s.search("reproyeccion", types=["script"])] == ["script"]
    assert s.search("") == [] and s.search("zzzz") == []


def test_capa_de_solo_lectura(tmp_path):
    s = _store(tmp_path, writable=False)
    with pytest.raises(PermissionError):
        s.upsert_node(type="note", title="x")


def test_touch_suma_usos_y_reemite(tmp_path):
    s = _store(tmp_path)
    n = s.upsert_node(type="script", title="s")
    t = s.touch(n["id"], uses=2)
    assert t["uses"] == 2 and t["seq"] > n["seq"] and s.touch("script:nope") is None


# ------------------------------------------------------------------ brain


def test_lo_aprendido_va_siempre_a_aprendizaje_y_el_base_solo_guarda_skills_y_documentos(tmp_path):
    prod = _brain(tmp_path / "p")
    prod.note("Leccion", "cuerpo")
    assert len(prod.learning.nodes()) == 1 and prod.base.nodes() == []
    with pytest.raises(PermissionError):
        prod.add("skill", "x", layer="base")                  # BASE de solo lectura en producción
    dev = _brain(tmp_path / "d", True)
    dev.note("Leccion", "cuerpo")
    dev.record_execution("tarea", "error", "resumen")
    assert dev.base.nodes() == [] and len(dev.learning.nodes()) >= 2        # también en desarrollo
    for tipo in ("lesson", "error", "job", "script"):
        with pytest.raises(PermissionError):
            dev.add(tipo, "x", layer="base")
    assert dev.add("skill", "Una skill", layer="base")["layer"] == "base"
    assert dev.record_document("Norma", "# Norma\ntexto", layer="base")["layer"] == "base"


def test_record_execution_conecta_error_y_leccion_a_lo_que_tratan_sin_trabajos(tmp_path, monkeypatch):
    from atlasgeo_ai.brain import lineage

    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "home"))
    b = _brain(tmp_path)
    b.add("script", "mi_script", node_id="script:qgis_mi_script", meta={"server": "qgis", "ref": "mi_script"})
    lesson = b.record_execution("Análisis NDVI", "error", "falló el CRS", sources=["a.tif"], params={"epsg": 32718},
                                duration_seconds=2.5, memory_note="Reproyectar antes.", script_id="mi_script")
    assert lesson["type"] == "lesson" and not b.learning.nodes(type="job")
    rels = {(e["src"], e["rel"], e["dst"]) for e in b.learning.edges()}
    error = b.learning.nodes(type="error")[0]
    assert (error["id"], "learned_from", "script:qgis_mi_script") in rels           # el error, a lo que fallo
    assert (lesson["id"], "learned_from", "script:qgis_mi_script") in rels          # la leccion, a lo mismo
    assert (lesson["id"], "learned_from", error["id"]) in rels                      # y al error que resuelve
    run = lineage.recent()[-1]
    assert run["sources"] == ["a.tif"] and run["params"] == {"epsg": 32718} and run["status"] == "error"
    assert b.record_execution("Otra", "ok", "bien") is None                         # nada que aprender: nada


def test_leccion_de_un_programa_y_sin_tema(tmp_path):
    b = _brain(tmp_path)
    b.add("mcp", "gee", node_id="mcp:gee")
    general = b.learn("lesson", "Bandas de Landsat", "La banda es swir, no swir1.", about="gee")
    suelta = b.learn("lesson", "Idea", "Algo general.", about="no_existe")
    rels = {(e["src"], e["dst"]) for e in b.learning.edges()}
    assert (general["id"], "mcp:gee") in rels and not any(s == suelta["id"] for s, _ in rels)


def test_record_document_con_secciones(tmp_path):
    b = _brain(tmp_path)
    doc = b.record_document("Norma UTM", "# Norma\nTexto", sections=[("Alcance", "a"), ("Definiciones", "b")])
    notes = [n for n in b.learning.nodes(type="note")]
    assert len(notes) == 2 and doc["id"] == "doc:norma_utm"
    assert sum(1 for e in b.learning.edges() if e["rel"] == "part_of" and e["dst"] == doc["id"]) == 2


def test_search_une_capas_y_marca_la_capa(tmp_path):
    b = _brain(tmp_path)
    b.base.writable = True
    b.base.upsert_node(type="lesson", title="Sobre NDVI (base)", body="ndvi")
    b.note("NDVI del usuario", "ndvi en mi zona")
    res = b.search("ndvi")
    assert {r["layer"] for r in res} == {"base", "learning"}
    assert [r["layer"] for r in b.search("ndvi", layers=["learning"])] == ["learning"]


def test_stats_y_recent(tmp_path):
    b = _brain(tmp_path)
    b.note("a", "x")
    b.note("b", "y")
    st = b.stats()
    assert st["write_layer"] == "learning" and st["learning"]["nodes"] == 2 and st["base"]["nodes"] == 0
    assert [n["title"] for n in b.recent(limit=1)] == ["b"]


def test_slugify():
    assert slugify("Reproyección Ñandú!") == "reproyeccion_nandu"
    assert slugify("") == "sin_titulo"


def test_seq_cabe_en_un_entero_seguro_de_javascript(tmp_path):
    """La WebUI compara seq desde JS: por encima de 2**53 perderia precision y repetiria nodos."""
    s = _store(tmp_path)
    n = s.upsert_node(type="note", title="a")
    assert n["seq"] < 2**53


def test_base_root_respeta_override_y_los_tests_no_tocan_el_repo(monkeypatch, tmp_path):
    from atlasgeo_ai.brain import brain as brain_mod

    monkeypatch.setenv("ATLASGEO_BRAIN_BASE", str(tmp_path / "base"))
    assert brain_mod.base_root() == tmp_path / "base"
    monkeypatch.delenv("ATLASGEO_BRAIN_BASE")
    assert brain_mod.base_root().name == "brain_base"
    # conftest redirige a una copia temporal: el grafo versionado del repo no cambia al correr tests
    import os
    assert os.environ.get("ATLASGEO_BRAIN_BASE") is None or "atlasgeo_brain_base_tests_" in os.environ["ATLASGEO_BRAIN_BASE"]


def test_link_exige_que_existan_los_dos_nodos(tmp_path):
    b = _brain(tmp_path, base_writable=True)
    a = b.add("lesson", "a")
    with pytest.raises(ValueError):
        b.link(a["id"], "lesson:no-existe", "related")
    skill = b.add("skill", "s", layer="base")
    b.link(a["id"], skill["id"], "related")                     # APRENDIZAJE -> BASE: permitido
    doc = b.add("doc", "d", layer="base")
    with pytest.raises(ValueError):
        b.link(doc["id"], a["id"], "related", layer="base")    # BASE -> APRENDIZAJE: quedaria colgando
