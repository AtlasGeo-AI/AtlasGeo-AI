# ==============================================================================
# SCRIPT_ID: brain_store_robustez_tests
# DESCRIPTION: Tests de robustez del GraphStore: separadores Unicode en registros,
#   append con lock y salto de linea, truncado/reemplazo del archivo, escrituras
#   idempotentes (upsert/touch/add_edge), slugify sin colisiones y tombstones.
# INPUTS: {}
# OUTPUTS: {"asserts": "atlasgeo_ai.brain.store.GraphStore"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.brain.store import EDGES_FILE, NODES_FILE, GraphStore, slugify  # noqa: E402


def _store(tmp_path, name="g"):
    return GraphStore(tmp_path / name, "learning")


def test_separadores_unicode_no_parten_el_registro(tmp_path):
    s = _store(tmp_path)
    body = "linea dos tres\x85cuatro\x0bcinco"
    s.upsert_node(type="note", title="raro", body=body)
    fresh = _store(tmp_path)          # relee desde disco
    assert fresh.get_node("note:raro")["body"] == body
    assert fresh.skipped_lines == 0


def test_registro_ilegible_se_cuenta(tmp_path):
    s = _store(tmp_path)
    s.upsert_node(type="note", title="a")
    with (s.root / NODES_FILE).open("ab") as fh:
        fh.write(b"{esto no es json\n")
    s.upsert_node(type="note", title="b")
    fresh = _store(tmp_path)
    assert {n["id"] for n in fresh.nodes()} == {"note:a", "note:b"} and fresh.skipped_lines == 1


def test_append_antepone_salto_si_el_archivo_no_termina_en_newline(tmp_path):
    s = _store(tmp_path)
    s.upsert_node(type="note", title="a")
    path = s.root / NODES_FILE
    path.write_bytes(path.read_bytes().rstrip(b"\n"))      # escritura previa cortada sin \n
    s.upsert_node(type="note", title="b")
    ids = {n["id"] for n in _store(tmp_path).nodes()}
    assert ids == {"note:a", "note:b"}


def test_escrituras_concurrentes_no_pierden_nodos(tmp_path):
    stores = [_store(tmp_path, "shared") for _ in range(3)]

    def work(st, k):
        for i in range(15):
            st.upsert_node(type="note", title=f"n{k}_{i}")

    ts = [threading.Thread(target=work, args=(st, k)) for k, st in enumerate(stores)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    fresh = _store(tmp_path, "shared")
    assert len(fresh.nodes()) == 45 and fresh.skipped_lines == 0


def test_refresh_detecta_truncado_y_reemplazo(tmp_path):
    s = _store(tmp_path, "shared")
    reader = _store(tmp_path, "shared")
    for t in ("uno", "dos", "tres"):
        s.upsert_node(type="note", title=t)
    assert len(reader.nodes()) == 3
    # Reemplazo por un archivo mas corto (git pull / brains import)
    other = _store(tmp_path, "otro")
    other.upsert_node(type="note", title="solo")
    (s.root / NODES_FILE).write_bytes((other.root / NODES_FILE).read_bytes())
    assert [n["id"] for n in reader.nodes()] == ["note:solo"]
    # Reemplazo por uno de igual o mayor tamano pero otro contenido
    big = _store(tmp_path, "grande")
    for t in ("a" * 40, "b" * 40, "c" * 40, "d" * 40):
        big.upsert_node(type="note", title=t)
    (s.root / NODES_FILE).write_bytes((big.root / NODES_FILE).read_bytes())
    assert len(reader.nodes()) == 4 and "note:solo" not in {n["id"] for n in reader.nodes()}


def test_upsert_identico_no_reescribe_y_touch_no_reemite_el_cuerpo(tmp_path):
    s = _store(tmp_path)
    s.upsert_node(type="script", title="s", body="x" * 5000, tags=["a"])
    size = (s.root / NODES_FILE).stat().st_size
    again = s.upsert_node(type="script", title="s", body="x" * 5000, tags=["a"])
    assert (s.root / NODES_FILE).stat().st_size == size and again["id"] == "script:s"
    t = s.touch("script:s", uses=3)
    assert t["uses"] == 3 and t["body"] == "x" * 5000
    assert (s.root / NODES_FILE).stat().st_size < size + 300      # solo un parche, no 5 KB
    fresh = _store(tmp_path)                                        # el parche se aplica al releer
    n = fresh.get_node("script:s")
    assert n["uses"] == 3 and n["body"] == "x" * 5000 and n["title"] == "s"


def test_add_edge_sin_acumular_es_idempotente(tmp_path):
    s = _store(tmp_path)
    s.upsert_node(type="script", title="a")
    s.upsert_node(type="mcp", title="q")
    s.add_edge("script:a", "mcp:q", "part_of", accumulate=False)
    size = (s.root / EDGES_FILE).stat().st_size
    e = s.add_edge("script:a", "mcp:q", "part_of", accumulate=False)
    assert e["weight"] == 1.0 and (s.root / EDGES_FILE).stat().st_size == size


def test_slugify_no_colapsa_titulos_no_latinos_ni_largos():
    assert slugify("日本語") != slugify("中文") and slugify("日本語").startswith("sin_titulo_")
    a, b = slugify("x" * 80 + "a"), slugify("x" * 80 + "b")
    assert a != b and len(a) <= 64
    assert slugify("Reproyección Ñandú!") == "reproyeccion_nandu" and slugify("") == "sin_titulo"


def test_delete_node_deja_tombstone_y_quita_aristas(tmp_path):
    s = _store(tmp_path)
    s.upsert_node(type="script", title="a")
    s.upsert_node(type="mcp", title="q")
    s.add_edge("script:a", "mcp:q", "part_of")
    assert s.delete_node("script:a") and not s.delete_node("script:a")
    fresh = _store(tmp_path)
    assert fresh.get_node("script:a") is None and fresh.edges() == []
    json.loads((s.root / NODES_FILE).read_text(encoding="utf-8").splitlines()[-1])


def test_nodo_borrado_y_recreado_conserva_sus_aristas_nuevas_al_releer(tmp_path):
    """Un tombstone solo borra las aristas anteriores a el (antes se perdian todas al reiniciar)."""
    s = _store(tmp_path)
    s.upsert_node(type="folder", title="carpeta")
    s.upsert_node(type="script", title="t")
    s.add_edge("script:t", "folder:carpeta", "part_of")
    s.delete_node("script:t")
    s.upsert_node(type="script", title="t")
    s.add_edge("script:t", "folder:carpeta", "part_of")
    assert len(s.edges()) == 1

    fresh = _store(tmp_path)          # proceso nuevo: relee desde disco
    assert fresh.get_node("script:t") is not None
    assert [(e["src"], e["dst"]) for e in fresh.edges()] == [("script:t", "folder:carpeta")]


def test_tombstone_sigue_borrando_las_aristas_viejas_al_releer(tmp_path):
    s = _store(tmp_path)
    s.upsert_node(type="folder", title="c")
    s.upsert_node(type="script", title="t")
    s.add_edge("script:t", "folder:c", "part_of")
    s.delete_node("script:t")
    assert _store(tmp_path).edges() == []
