# ==============================================================================
# SCRIPT_ID: lidar_ml_tests
# DESCRIPTION: Tests de la clasificación LiDAR por ML (auto-entrenada, modelo guardado
#   y supervisado) y del área de vista previa (staging: guardar sin sobrescribir,
#   descartar) con una nube sintética (suelo en pendiente + edificio + árboles + ruido).
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de ml_classify y tools.lidar_stage"}
# DEPENDENCIES: [pytest, laspy, numpy, scipy, scikit-learn]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
laspy = pytest.importorskip("laspy")
pytest.importorskip("scipy")
pytest.importorskip("sklearn")
pytest.importorskip("joblib")

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from atlas_ai.builtin_mcps.lidar import ml_classify  # noqa: E402
from atlas_ai.tools import lidar_stage  # noqa: E402


def _terrain(x, y):
    return 100 + 0.15 * x + 2 * np.sin(y / 25)


def _make_las(path: Path, seed: int = 0) -> np.ndarray:
    """Terreno inclinado 100x100 m, un edificio de 8 m, árboles y ruido aislado. Devuelve la clase real."""
    r = np.random.default_rng(seed)
    n = 40000
    gx, gy = r.uniform(0, 100, n), r.uniform(0, 100, n)
    X, Y, Z, C = [gx], [gy], [_terrain(gx, gy) + r.normal(0, 0.03, n)], [np.full(n, 2)]
    bx, by, w, h = 40, 40, 14, 8
    m = 3000
    rx, ry = r.uniform(bx, bx + w, m), r.uniform(by, by + w, m)
    X.append(rx); Y.append(ry); Z.append(_terrain(rx, ry) * 0 + _terrain(bx, by) + h + r.normal(0, 0.02, m)); C.append(np.full(m, 6))
    for _ in range(25):
        tx, ty = r.uniform(5, 95, 2)
        if bx - 5 < tx < bx + w + 5 and by - 5 < ty < by + w + 5:
            continue
        a, rad = r.uniform(0, 2 * np.pi, 400), np.sqrt(r.uniform(0, 1, 400)) * 2.5
        X.append(tx + rad * np.cos(a)); Y.append(ty + rad * np.sin(a))
        Z.append(_terrain(tx, ty) + r.uniform(4, 14) * r.uniform(0.4, 1, 400) + r.normal(0, 0.3, 400)); C.append(np.full(400, 5))
    m = 40
    X.append(r.uniform(0, 100, m)); Y.append(r.uniform(0, 100, m)); Z.append(r.uniform(60, 80, m)); C.append(np.full(m, 7))
    x, y, z, c = (np.concatenate(v) for v in (X, Y, Z, C))
    header = laspy.LasHeader(point_format=1, version="1.2")
    header.scales, header.offsets = [0.001] * 3, [0, 0, 0]
    las = laspy.LasData(header)
    las.x, las.y, las.z = x, y, z
    las.classification = np.zeros(len(x), dtype=np.uint8)
    las.return_number = np.ones(len(x), dtype=np.uint8)
    las.number_of_returns = np.where(c == 5, 2, 1).astype(np.uint8)
    las.write(str(path))
    return c


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS_AI_HOME", str(tmp_path / "home"))


def test_auto_classification_finds_ground_buildings_and_trees(tmp_path):
    truth = _make_las(tmp_path / "a.las")
    rep = ml_classify.classify_ml(str(tmp_path / "a.las"), str(tmp_path / "a_ml.las"))
    assert "error" not in rep, rep
    pred = np.asarray(laspy.read(str(tmp_path / "a_ml.las")).classification)
    assert len(pred) == len(truth)
    assert (pred[truth == 2] == 2).mean() > 0.95        # suelo inclinado sin calibrar la pendiente
    assert (pred[truth == 6] == 6).mean() > 0.85        # techo plano
    assert np.isin(pred[truth == 5], (4, 5)).mean() > 0.9   # árboles como vegetación
    assert np.isin(pred[truth == 7], (7, 18)).mean() > 0.9  # aislados = ruido
    assert rep["params"]["ground_tol_m"] > 0 and rep["metrics"]["macro_f1"] > 0.9


def test_original_is_never_overwritten(tmp_path):
    _make_las(tmp_path / "a.las")
    same = ml_classify.classify_ml(str(tmp_path / "a.las"), str(tmp_path / "a.las"))
    assert "error" in same


def test_saved_model_is_reusable_on_another_tile(tmp_path):
    _make_las(tmp_path / "a.las", seed=0)
    truth_b = _make_las(tmp_path / "b.las", seed=1)
    r1 = ml_classify.classify_ml(str(tmp_path / "a.las"), str(tmp_path / "a_ml.las"), save_model="zona")
    assert "error" not in r1, r1
    assert [m["name"] for m in ml_classify.list_models()] == ["zona"]
    r2 = ml_classify.classify_ml(str(tmp_path / "b.las"), str(tmp_path / "b_ml.las"), model="zona")
    assert "error" not in r2, r2
    pred = np.asarray(laspy.read(str(tmp_path / "b_ml.las")).classification)
    assert (pred[truth_b == 2] == 2).mean() > 0.95


def test_unknown_model_gives_clear_error(tmp_path):
    _make_las(tmp_path / "a.las")
    rep = ml_classify.classify_ml(str(tmp_path / "a.las"), str(tmp_path / "o.las"), model="no_existe")
    assert "error" in rep and "no_existe" in rep["error"]


def test_supervised_training_from_classified_cloud(tmp_path):
    truth = _make_las(tmp_path / "ref.las")
    ref = laspy.read(str(tmp_path / "ref.las"))
    ref.classification = truth.astype(np.uint8)
    ref.write(str(tmp_path / "ref_labeled.las"))
    rep = ml_classify.train_model([str(tmp_path / "ref_labeled.las")], "sup")
    assert "error" not in rep, rep
    assert rep["metrics"]["macro_f1"] > 0.9
    assert Path(rep["model_path"]).is_file()
    assert "error" in ml_classify.train_model([str(tmp_path / "ref.las")], "sin_etiquetas")   # nube sin clases


def test_staging_commit_never_overwrites_and_discard_returns_source(tmp_path):
    src = tmp_path / "ws" / "nube.las"
    src.parent.mkdir()
    _make_las(src)
    out = lidar_stage.stage_path(str(src), "_ml")
    assert lidar_stage.is_staged(out) and not lidar_stage.is_staged(src)
    assert "error" not in ml_classify.classify_ml(str(src), out)
    first = lidar_stage.commit(out)
    second = lidar_stage.commit(out)
    assert Path(first).parent == src.parent and first != second and Path(second).is_file()
    assert lidar_stage.source_of(out) == str(src)
    assert lidar_stage.discard(out) == str(src) and not Path(out).exists()
    with pytest.raises(ValueError):
        lidar_stage.discard(str(src))                    # nunca borra una nube del workspace


def test_web_flow_classify_preview_then_save_download_discard(tmp_path):
    """Job con stage=1 -> vista previa (workspace intacto) -> descargar -> guardar -> descartar."""
    import time

    from fastapi.testclient import TestClient

    from atlas_ai.tools.config_store import AtlasConfig
    from atlas_ai.views.webui import server

    ws = tmp_path / "ws"
    ws.mkdir()
    src = ws / "nube.las"
    _make_las(src)
    AtlasConfig().register_workspace("ws", path=str(ws), slug="ws", counts={})
    with TestClient(server.app) as client:      # `with`: un solo event loop, si no el Job muere al cerrar cada request

        staged = client.post("/api/lidar/stage-path", json={"path": str(src), "suffix": "_ml"}).json()["path"]
        job = client.post("/api/action", json={"kind": "lidar-classify-ml", "path": str(src), "stage": "1"}).json()["job_id"]
        for _ in range(240):
            snap = client.get(f"/api/jobs/{job}").json()
            if snap["status"] != "running":
                break
            time.sleep(0.5)
        assert snap["status"] == "success", (snap, client.get(f"/api/jobs/{job}").text)
        assert list(ws.glob("*.las")) == [src]                      # nada se escribió en el workspace
        prev = client.post("/api/lidar/preview", json={"path": staged, "max_points": 5000}).json()
        assert prev["staged"] is True and "6" in prev["classification_counts"]
        assert client.get("/api/lidar/download", params={"path": staged}).status_code == 200
        assert client.get("/api/lidar/download", params={"path": str(tmp_path / "x.las")}).status_code == 404
        saved = client.post("/api/lidar/commit", json={"path": staged}).json()
        assert Path(saved["path"]).parent == ws and Path(saved["path"]).name == "nube_ml.las"
        assert client.post("/api/lidar/discard", json={"path": staged}).json()["source"] == str(src)
        assert client.post("/api/lidar/discard", json={"path": str(src)}).status_code == 403   # el original no se descarta


def test_zones_processed_one_by_one_without_duplicating_overlap(tmp_path):
    truth = _make_las(tmp_path / "a.las")
    events = []
    zones = [{"name": "Zona 1", "bbox": [0, 0, 55, 100]}, {"name": "Zona 2", "bbox": [45, 0, 100, 100]}]   # solapan 45-55
    rep = ml_classify.classify_zones(str(tmp_path / "a.las"), str(tmp_path / "z.las"), zones,
                                     on_zone=lambda name, st, info: events.append((name, st)))
    assert "error" not in rep, rep
    assert events == [("Zona 1", "procesando"), ("Zona 1", "hecho"), ("Zona 2", "procesando"), ("Zona 2", "hecho")]
    out = laspy.read(str(tmp_path / "z.las"))
    assert len(out.points) == len(truth)                          # cada punto una sola vez
    assert (np.asarray(out.classification) > 0).all()
    assert "error" in ml_classify.classify_zones(str(tmp_path / "a.las"), str(tmp_path / "a.las"), zones)


def test_zone_stop_keeps_finished_zones(tmp_path):
    _make_las(tmp_path / "a.las")
    state = {"zone2": False}

    def on_zone(name, st, info):
        state["zone2"] |= (name == "Zona 2" and st == "procesando")

    def progress(msg):                                            # latido: el usuario pulsa Detener durante la zona 2
        if msg == "" and state["zone2"]:
            raise ml_classify.Cancelled()

    zones = [{"name": "Zona 1", "bbox": [0, 0, 50, 100]}, {"name": "Zona 2", "bbox": [50, 0, 100, 100]}]
    rep = ml_classify.classify_zones(str(tmp_path / "a.las"), str(tmp_path / "z.las"), zones, progress=progress, on_zone=on_zone)
    assert rep["cancelled"] is True
    assert [(z["name"], z["status"]) for z in rep["zones"]] == [("Zona 1", "hecho")]
    out = laspy.read(str(tmp_path / "z.las"))
    assert 0 < len(out.points) < 52640 and np.asarray(out.x).max() <= 50.001

    def stop_now(msg):
        raise ml_classify.Cancelled()

    none = ml_classify.classify_zones(str(tmp_path / "a.las"), str(tmp_path / "z0.las"), zones, progress=stop_now)
    assert "error" in none and not (tmp_path / "z0.las").exists()   # nada terminado: no deja archivo vacío


def test_preview_streams_and_counts_all_points(tmp_path):
    from atlas_ai.builtin_mcps.lidar import server as lidar

    truth = _make_las(tmp_path / "a.las")
    rep = lidar._las_preview_impl(str(tmp_path / "a.las"), 3000)
    assert rep["sampled"] and 2500 < rep["sample_size"] <= 3000 and rep["total_points"] == len(truth)
    assert sum(rep["classification_counts"].values()) == len(truth)
    assert 0 <= min(p[0] for p in rep["points"]) and max(p[0] for p in rep["points"]) <= 1


def test_web_zones_job_can_be_stopped(tmp_path):
    """POST /api/jobs/<id>/cancel: el Job de zonas termina como 'cancelled' y conserva lo terminado."""
    import time

    from fastapi.testclient import TestClient

    from atlas_ai.tools.config_store import AtlasConfig
    from atlas_ai.views.webui import server

    ws = tmp_path / "ws"
    ws.mkdir()
    src = ws / "nube.las"
    _make_las(src)
    AtlasConfig().register_workspace("ws", path=str(ws), slug="ws", counts={})
    zones = json.dumps([{"name": f"Zona {i}", "bbox": [i * 20, 0, i * 20 + 20, 100]} for i in range(5)])
    with TestClient(server.app) as client:
        job = client.post("/api/action", json={"kind": "lidar-classify-zones", "path": str(src), "stage": "1", "zones": zones}).json()["job_id"]
        for _ in range(240):                                       # espera a que termine la 1.ª zona y detiene
            snap = client.get(f"/api/jobs/{job}").json()
            if any("hecho" in ln["text"] for ln in snap["lines"]):
                break
            time.sleep(0.25)
        assert client.post(f"/api/jobs/{job}/cancel").json() == {"ok": True}
        for _ in range(240):
            snap = client.get(f"/api/jobs/{job}").json()
            if snap["status"] != "running":
                break
            time.sleep(0.25)
        assert snap["status"] == "cancelled", snap["status"]
        assert client.post(f"/api/jobs/{job}/cancel").status_code == 404         # ya terminó
        assert list(ws.glob("*.las")) == [src]                     # la vista previa no toca el workspace


def test_zone_results_accumulate_across_runs(tmp_path):
    """Una zona primero, luego el resto: el archivo de salida conserva lo anterior y no duplica puntos."""
    truth = _make_las(tmp_path / "a.las")
    out = str(tmp_path / "z.las")
    r1 = ml_classify.classify_zones(str(tmp_path / "a.las"), out, [{"name": "Zona 1", "bbox": [0, 0, 50, 100]}])
    n1 = len(laspy.read(out).points)
    assert r1["kept_points"] == 0 and 0 < n1 < len(truth)
    r2 = ml_classify.classify_zones(str(tmp_path / "a.las"), out, [{"name": "Zona 2", "bbox": [50.0001, 0, 100, 100]}])
    assert r2["kept_points"] == n1 and r2["total_points"] == len(truth) - 0 or r2["total_points"] <= len(truth)
    assert len(laspy.read(out).points) == r2["total_points"]
    r3 = ml_classify.classify_zones(str(tmp_path / "a.las"), out, [{"name": "Zona 1b", "bbox": [0, 0, 50, 100]}])   # re-procesar reemplaza
    assert len(laspy.read(out).points) == r3["total_points"] <= len(truth)
    assert not (tmp_path / "z.tmp.las").exists()


def test_device_falls_back_to_cpu_without_usable_gpu(tmp_path, monkeypatch):
    dev, note = ml_classify.resolve_device("cpu")
    assert dev == "cpu"
    monkeypatch.setattr(ml_classify, "_GPU", {"available": False, "name": "X", "total_mb": 1, "free_mb": 1, "reason": "sin driver"})
    assert ml_classify.resolve_device("gpu")[0] == "cpu" and "sin driver" in ml_classify.resolve_device("auto")[1]
    # una GPU que "existe" pero falla al entrenar (VRAM/driver): sigue en CPU y lo anota
    model = ml_classify.RasgoModel("gpu")
    monkeypatch.setattr(model, "_fit_xgb", lambda X, y: (_ for _ in ()).throw(RuntimeError("out of memory")))
    X = np.random.default_rng(0).random((600, 5)).astype(np.float32)
    y = (X[:, 0] > 0.5).astype(int) + 2
    model.fit(X, y)
    rep = model.report()
    assert rep["device"] == "cpu" and "out of memory" in rep["fallback"]
    assert set(model.predict(X)) <= {2, 3}
    _make_las(tmp_path / "a.las")
    r = ml_classify.classify_ml(str(tmp_path / "a.las"), str(tmp_path / "o.las"), device="gpu")
    assert "error" not in r and r["device"]["device"] == "cpu"


def test_memory_tuning_shrinks_batches_when_ram_is_low(monkeypatch):
    monkeypatch.setattr(ml_classify, "_avail_ram", lambda: 300 * 1024**2)
    ml_classify._tune_memory()
    small = (ml_classify.CHUNK, ml_classify.MAX_CORE_POINTS)
    monkeypatch.setattr(ml_classify, "_avail_ram", lambda: 32 * 1024**3)
    ml_classify._tune_memory()
    assert small[0] < ml_classify.CHUNK and small[1] < ml_classify.MAX_CORE_POINTS
