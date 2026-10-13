# ==============================================================================
# SCRIPT_ID: brain_auditoria_seguridad_tests
# DESCRIPTION: Tests adversariales del cerebro: registros JSONL con tipos corruptos,
#   consultas gigantes, enlaces simbolicos y rutas con `..` en importacion/lectura
#   externa, ids con byte nulo y escrituras concurrentes con archivo truncado.
# INPUTS: {}
# OUTPUTS: {"asserts": "atlas_ai.brain (store, importer)"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlas_ai.brain import Brain, GraphStore  # noqa: E402
from atlas_ai.brain.importer import import_markdown  # noqa: E402
from atlas_ai.brain.store import EDGES_FILE, NODES_FILE  # noqa: E402
from atlas_ai.tools import config_store  # noqa: E402


def _write_raw(root: Path, fname: str, lines: list) -> None:
    root.mkdir(parents=True, exist_ok=True)
    with (root / fname).open("ab") as fh:
        for ln in lines:
            fh.write((ln if isinstance(ln, str) else json.dumps(ln)).encode("utf-8") + b"\n")


def _symlink_ok(tmp_path) -> bool:
    try:
        os.symlink(tmp_path, tmp_path / "_probe_link", target_is_directory=True)
        (tmp_path / "_probe_link").unlink()
        return True
    except (OSError, NotImplementedError):
        return False


def test_registros_con_tipos_corruptos_no_rompen_lectura_ni_busqueda(tmp_path):
    root = tmp_path / "g"
    _write_raw(root, NODES_FILE, [
        {"id": "note:ok", "type": "note", "title": "valido", "body": "geologia", "seq": 5},
        {"id": "note:seqmalo", "type": "note", "title": "seq texto", "seq": "abc"},
        {"id": "note:seqlista", "type": "note", "title": "seq lista", "seq": [1]},
        {"id": ["lista"], "type": "note", "title": "id no hasheable"},
        {"id": "note:cuerpo_int", "type": "note", "title": 7, "body": 12345, "tags": 9, "summary": None},
        {"id": "note:solo_id"},
        {"id": "note:meta", "type": "note", "title": "m", "meta": "no es dict", "uses": "x"},
        [1, 2, 3],
        "123",
    ])
    _write_raw(root, EDGES_FILE, [
        {"src": ["a"], "dst": "b", "rel": "related"},
        {"src": "note:ok", "dst": "note:meta", "rel": "related", "weight": "pesado", "seq": "z"},
    ])
    s = GraphStore(root, "learning")
    ids = {n["id"] for n in s.nodes()}
    assert "note:ok" in ids and "note:solo_id" in ids and len(ids) == 6
    s.search("geologia valido")                       # no lanza
    s.changes(0)
    s.stats()
    e = s.edges()
    assert len(e) == 1 and e[0]["weight"] == 1.0
    n = s.get_node("note:solo_id")
    assert n["type"] == "note" and n["title"] == "note:solo_id" and n["layer"] == "learning"
    # y se puede seguir escribiendo
    s.upsert_node(type="note", title="nuevo")
    assert s.get_node("note:nuevo")


def test_consulta_gigante_se_acota(tmp_path):
    s = GraphStore(tmp_path / "g", "learning")
    for i in range(50):
        s.upsert_node(type="note", title=f"nota {i}", body="alfa beta gamma " * 20)
    q = "alfa " * 200_000                               # ~1 MB de consulta
    t0 = time.monotonic()
    res = s.search(q, limit=5)
    assert time.monotonic() - t0 < 5 and len(res) == 5


def test_tags_como_texto_no_se_parten_en_caracteres(tmp_path):
    s = GraphStore(tmp_path / "g", "learning")
    n = s.upsert_node(type="note", title="t", tags="qgis")
    assert n["tags"] == ["qgis"]


def test_escritura_tras_archivo_truncado_a_mitad_de_registro(tmp_path):
    s = GraphStore(tmp_path / "g", "learning")
    s.upsert_node(type="note", title="a", body="x" * 500)
    path = s.root / NODES_FILE
    path.write_bytes(path.read_bytes()[:-200])         # corte a mitad de registro
    other = GraphStore(tmp_path / "g", "learning")
    other.upsert_node(type="note", title="b")
    fresh = GraphStore(tmp_path / "g", "learning")
    assert "note:b" in {n["id"] for n in fresh.nodes()} and fresh.skipped_lines >= 1


def test_concurrencia_mixta_nodos_y_aristas(tmp_path):
    stores = [GraphStore(tmp_path / "s", "learning") for _ in range(4)]
    errs: list[Exception] = []

    def work(st, k):
        try:
            for i in range(10):
                a = st.upsert_node(type="note", title=f"a{k}_{i}")
                b = st.upsert_node(type="note", title=f"b{k}_{i}")
                st.add_edge(a["id"], b["id"], "related")
                st.search("nota")
                st.touch(a["id"])
        except Exception as exc:  # noqa: BLE001
            errs.append(exc)

    ts = [threading.Thread(target=work, args=(st, k)) for k, st in enumerate(stores)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    fresh = GraphStore(tmp_path / "s", "learning")
    assert not errs and len(fresh.nodes()) == 80 and len(fresh.edges()) == 40 and fresh.skipped_lines == 0


# ---------------------------------------------------------------- importador / externo

@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS_AI_HOME", str(tmp_path / "perfil"))
    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlas_config.json")
    return tmp_path


def _brain(tmp_path: Path) -> Brain:
    return Brain(learning=GraphStore(tmp_path / "l", "learning"),
                 base=GraphStore(tmp_path / "b", "base", writable=False), mode="production")


def test_importar_no_sigue_enlaces_fuera_de_la_carpeta(tmp_path):
    if not _symlink_ok(tmp_path):
        pytest.skip("sin permiso para crear enlaces simbolicos")
    vault = tmp_path / "vault"
    (vault / "Memoria").mkdir(parents=True)
    (vault / "Memoria" / "bien.md").write_text("# Bien\ncontenido legitimo", encoding="utf-8")
    secreto = tmp_path / "secreto.md"
    secreto.write_text("# Secreto\ntoken-super-secreto", encoding="utf-8")
    os.symlink(secreto, vault / "Memoria" / "fuga.md")
    os.symlink(tmp_path / "no_existe.md", vault / "Memoria" / "roto.md")   # enlace roto: no aborta
    b = _brain(tmp_path)
    r = import_markdown(vault, layer="learning", brain=b)
    assert r["nodos"] == 1
    assert not any("token-super-secreto" in n.get("body", "") for n in b.learning.nodes())
