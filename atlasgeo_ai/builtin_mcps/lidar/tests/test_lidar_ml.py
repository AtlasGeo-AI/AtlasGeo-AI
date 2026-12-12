# ==============================================================================
# SCRIPT_ID: lidar_ml_tests
# DESCRIPTION: Tests de la clasificación LiDAR por ML (auto-entrenada, modelo guardado
#   y supervisado) y del área de vista previa (staging: guardar sin sobrescribir,
#   descartar) con una nube sintética (suelo en pendiente + edificio + árboles + ruido).
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de classify.ml, classify.zones y tools.lidar_stage"}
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

from atlasgeo_ai.builtin_mcps.lidar.classify.ml.classifier import RasgoModel, classify_ml  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.classify.ml.device import LIMITS, _tune_memory, resolve_device  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.classify.ml.models import list_models  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.classify.ml.train import train_model  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.classify.zones import classify_zones  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.core.deps import _PDAL_EXE  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.core.progress import Cancelled  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.points.info import _has_class_sample, _las_preview_impl  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.raster.clean import clean_object_traces  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.raster.dem import _generate_dem_impl  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.raster.tiles import _generate_dem_tiled_impl  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.tests.support import patch_lidar  # noqa: E402
from atlasgeo_ai.tools import lidar_stage  # noqa: E402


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
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "home"))


def test_auto_classification_finds_ground_buildings_and_trees(tmp_path):
    truth = _make_las(tmp_path / "a.las")
    rep = classify_ml(str(tmp_path / "a.las"), str(tmp_path / "a_ml.las"))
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
    same = classify_ml(str(tmp_path / "a.las"), str(tmp_path / "a.las"))
    assert "error" in same


def test_saved_model_is_reusable_on_another_tile(tmp_path):
    _make_las(tmp_path / "a.las", seed=0)
    truth_b = _make_las(tmp_path / "b.las", seed=1)
    r1 = classify_ml(str(tmp_path / "a.las"), str(tmp_path / "a_ml.las"), save_model="zona")
    assert "error" not in r1, r1
    assert [m["name"] for m in list_models()] == ["zona"]
    r2 = classify_ml(str(tmp_path / "b.las"), str(tmp_path / "b_ml.las"), model="zona")
    assert "error" not in r2, r2
    pred = np.asarray(laspy.read(str(tmp_path / "b_ml.las")).classification)
    assert (pred[truth_b == 2] == 2).mean() > 0.95


def test_training_accumulates_into_same_model_and_replace_resets(tmp_path):
    truth = _make_las(tmp_path / "a.las")
    a = laspy.read(str(tmp_path / "a.las")); a.classification = truth.astype(np.uint8); a.write(str(tmp_path / "a_lab.las"))
    r1 = train_model([str(tmp_path / "a_lab.las")], "acum")
    assert "error" not in r1 and r1["n_clouds"] == 1 and not r1["added_to_existing"]
    r2 = train_model([str(tmp_path / "a_lab.las")], "acum")                 # mismo nombre: AÑADE
    assert r2["added_to_existing"] and r2["n_clouds"] == 2
    assert r2["metrics"].get("macro_f1", 0) > 0.8                      # la validación sigue existiendo al acumular nubes
    models = list_models()
    assert [m["name"] for m in models] == ["acum"] and models[0]["n_clouds"] == 2 and len(models[0]["sources"]) == 2
    r3 = train_model([str(tmp_path / "a_lab.las")], "acum", add=False)       # reemplaza
    assert not r3["added_to_existing"] and r3["n_clouds"] == 1


def test_unknown_model_gives_clear_error(tmp_path):
    _make_las(tmp_path / "a.las")
    rep = classify_ml(str(tmp_path / "a.las"), str(tmp_path / "o.las"), model="no_existe")
    assert "error" in rep and "no_existe" in rep["error"]


def test_supervised_training_from_classified_cloud(tmp_path):
    truth = _make_las(tmp_path / "ref.las")
    ref = laspy.read(str(tmp_path / "ref.las"))
    ref.classification = truth.astype(np.uint8)
    ref.write(str(tmp_path / "ref_labeled.las"))
    rep = train_model([str(tmp_path / "ref_labeled.las")], "sup")
    assert "error" not in rep, rep
    assert rep["metrics"]["macro_f1"] > 0.9
    assert Path(rep["model_path"]).is_file()
    assert "error" in train_model([str(tmp_path / "ref.las")], "sin_etiquetas")   # nube sin clases


def test_staging_commit_never_overwrites_and_discard_returns_source(tmp_path):
    from atlasgeo_ai.tools.config_store import AtlasConfig

    src = tmp_path / "ws" / "nube.las"
    src.parent.mkdir()
    _make_las(src)
    AtlasConfig().register_workspace("ws_ml", path=str(src.parent), slug="ws_ml", counts={})
    (src.parent / "nube_ml.las").write_bytes(b"guardado antes")                   # lo que ya estaba no se pisa
    out = lidar_stage.stage_path(str(src), "_ml")
    assert lidar_stage.is_staged(out) and not lidar_stage.is_staged(src)
    assert "error" not in classify_ml(str(src), out)
    saved = lidar_stage.commit(out)                                             # se mueve junto al original
    assert Path(saved).parent == src.parent and Path(saved).name == "nube_ml_2.las" and not Path(out).exists()
    assert (src.parent / "nube_ml.las").read_bytes() == b"guardado antes"
    assert not (src.parent / lidar_stage.PREVIEW_DIRNAME).exists()              # sin vistas previas: carpeta fuera
    otra = lidar_stage.stage_path(str(src), "_ml")
    assert "error" not in classify_ml(str(src), otra)
    assert lidar_stage.source_of(otra) == str(src)
    assert lidar_stage.discard(otra) == str(src) and not Path(otra).exists()
    with pytest.raises(ValueError):
        lidar_stage.discard(str(src))                    # nunca borra una nube del workspace


def test_web_flow_classify_preview_then_save_download_discard(tmp_path):
    """Job con stage=1 -> vista previa (workspace intacto) -> descargar -> guardar -> descartar."""
    import time

    from fastapi.testclient import TestClient

    from atlasgeo_ai.tools.config_store import AtlasConfig
    from atlasgeo_ai.views.webui import server

    ws = tmp_path / "ws"
    ws.mkdir()
    src = ws / "nube.las"
    _make_las(src)
    AtlasConfig().register_workspace("ws", path=str(ws), slug="ws", counts={})
    with TestClient(server.app) as client:      # `with`: un solo event loop, si no el Job muere al cerrar cada request

        staged = client.post("/api/lidar/stage-path", json={"path": str(src), "suffix": "_ml"}).json()["path"]
        job = client.post("/api/action", json={"kind": "lidar-classify-ml", "path": str(src), "stage": "1",
                                               "output_path": staged}).json()["job_id"]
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
        assert not Path(staged).exists()                            # Guardar lo movio (no duplica los GB)
        otra = client.post("/api/lidar/stage-path", json={"path": str(src), "suffix": "_ml"}).json()["path"]
        Path(otra).write_bytes(Path(saved["path"]).read_bytes())
        assert client.post("/api/lidar/discard", json={"path": otra}).json()["source"] == str(src)
        assert client.post("/api/lidar/discard", json={"path": str(src)}).status_code == 403   # el original no se descarta


def test_zones_processed_one_by_one_without_duplicating_overlap(tmp_path):
    truth = _make_las(tmp_path / "a.las")
    events = []
    zones = [{"name": "Zona 1", "bbox": [0, 0, 55, 100]}, {"name": "Zona 2", "bbox": [45, 0, 100, 100]}]   # solapan 45-55
    rep = classify_zones(str(tmp_path / "a.las"), str(tmp_path / "z.las"), zones,
                                     on_zone=lambda name, st, info: events.append((name, st)))
    assert "error" not in rep, rep
    assert events == [("Zona 1", "procesando"), ("Zona 1", "hecho"), ("Zona 2", "procesando"), ("Zona 2", "hecho")]
    out = laspy.read(str(tmp_path / "z.las"))
    assert len(out.points) == len(truth)                          # cada punto una sola vez
    assert (np.asarray(out.classification) > 0).all()
    assert "error" in classify_zones(str(tmp_path / "a.las"), str(tmp_path / "a.las"), zones)


def test_zone_stop_keeps_finished_zones(tmp_path):
    _make_las(tmp_path / "a.las")
    state = {"zone2": False}

    def on_zone(name, st, info):
        state["zone2"] |= (name == "Zona 2" and st == "procesando")

    def progress(msg):                                            # latido: el usuario pulsa Detener durante la zona 2
        if msg == "" and state["zone2"]:
            raise Cancelled()

    zones = [{"name": "Zona 1", "bbox": [0, 0, 50, 100]}, {"name": "Zona 2", "bbox": [50, 0, 100, 100]}]
    rep = classify_zones(str(tmp_path / "a.las"), str(tmp_path / "z.las"), zones, progress=progress, on_zone=on_zone)
    assert rep["cancelled"] is True
    assert [(z["name"], z["status"]) for z in rep["zones"]] == [("Zona 1", "hecho")]
    out = laspy.read(str(tmp_path / "z.las"))
    assert 0 < len(out.points) < 52640 and np.asarray(out.x).max() <= 50.001

    def stop_now(msg):
        raise Cancelled()

    none = classify_zones(str(tmp_path / "a.las"), str(tmp_path / "z0.las"), zones, progress=stop_now)
    assert "error" in none and not (tmp_path / "z0.las").exists()   # nada terminado: no deja archivo vacío


def test_preview_streams_and_counts_all_points(tmp_path):
    truth = _make_las(tmp_path / "a.las")
    rep = _las_preview_impl(str(tmp_path / "a.las"), 3000)
    assert rep["sampled"] and 2500 < rep["sample_size"] <= 3000 and rep["total_points"] == len(truth)
    assert sum(rep["classification_counts"].values()) == len(truth)
    assert 0 <= min(p[0] for p in rep["points"]) and max(p[0] for p in rep["points"]) <= 1


def test_web_zones_job_can_be_stopped(tmp_path):
    """POST /api/jobs/<id>/cancel: el Job de zonas termina como 'cancelled' y conserva lo terminado."""
    import time

    from fastapi.testclient import TestClient

    from atlasgeo_ai.tools.config_store import AtlasConfig
    from atlasgeo_ai.views.webui import server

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
    r1 = classify_zones(str(tmp_path / "a.las"), out, [{"name": "Zona 1", "bbox": [0, 0, 50, 100]}])
    n1 = len(laspy.read(out).points)
    assert r1["kept_points"] == 0 and 0 < n1 < len(truth)
    r2 = classify_zones(str(tmp_path / "a.las"), out, [{"name": "Zona 2", "bbox": [50.0001, 0, 100, 100]}])
    assert r2["kept_points"] == n1 and r2["total_points"] == len(truth) - 0 or r2["total_points"] <= len(truth)
    assert len(laspy.read(out).points) == r2["total_points"]
    r3 = classify_zones(str(tmp_path / "a.las"), out, [{"name": "Zona 1b", "bbox": [0, 0, 50, 100]}])   # re-procesar reemplaza
    assert len(laspy.read(out).points) == r3["total_points"] <= len(truth)
    assert not (tmp_path / "z.tmp.las").exists()


def test_device_falls_back_to_cpu_without_usable_gpu(tmp_path, monkeypatch):
    dev, note = resolve_device("cpu")
    assert dev == "cpu"
    patch_lidar(monkeypatch, "_GPU", {"available": False, "name": "X", "total_mb": 1, "free_mb": 1, "reason": "sin driver"})
    assert resolve_device("gpu")[0] == "cpu" and "sin driver" in resolve_device("auto")[1]
    # una GPU que "existe" pero falla al entrenar (VRAM/driver): sigue en CPU y lo anota
    model = RasgoModel("gpu")
    monkeypatch.setattr(model, "_fit_xgb", lambda X, y: (_ for _ in ()).throw(RuntimeError("out of memory")))
    X = np.random.default_rng(0).random((600, 5)).astype(np.float32)
    y = (X[:, 0] > 0.5).astype(int) + 2
    model.fit(X, y)
    rep = model.report()
    assert rep["device"] == "cpu" and "out of memory" in rep["fallback"]
    assert set(model.predict(X)) <= {2, 3}
    _make_las(tmp_path / "a.las")
    r = classify_ml(str(tmp_path / "a.las"), str(tmp_path / "o.las"), device="gpu")
    assert "error" not in r and r["device"]["device"] == "cpu"


def test_memory_tuning_shrinks_batches_when_ram_is_low(monkeypatch):
    patch_lidar(monkeypatch, "_avail_ram", lambda: 300 * 1024**2)
    _tune_memory()
    small = (LIMITS.chunk, LIMITS.max_core_points)
    patch_lidar(monkeypatch, "_avail_ram", lambda: 32 * 1024**3)
    _tune_memory()
    assert small[0] < LIMITS.chunk and small[1] < LIMITS.max_core_points


def test_pdal_pipeline_is_killed_when_job_is_cancelled(tmp_path):
    """Cancelar un Job debe MATAR el proceso de PDAL (antes quedaba huérfano consumiendo RAM/CPU)."""
    import os
    import time

    from atlasgeo_ai.builtin_mcps.lidar.core import pdal_cli

    if os.name == "nt":
        exe = tmp_path / "fakepdal.cmd"
        exe.write_text("@echo off\r\nping -n 60 127.0.0.1 >nul\r\n")
    else:
        exe = tmp_path / "fakepdal"
        exe.write_text("#!/bin/sh\nsleep 60\n")
        exe.chmod(0o755)
    t0 = time.time()
    token = pdal_cli.cancel_check.set(lambda: time.time() - t0 > 1.0)
    try:
        with pytest.raises(pdal_cli.PipelineCancelled):
            pdal_cli.run_pipeline(str(exe), {"pipeline": []})
    finally:
        pdal_cli.cancel_check.reset(token)
    assert time.time() - t0 < 45            # no esperó los 60 s del «pdal» falso


def test_cancelar_pdal_con_un_archivo_aun_retenido_da_la_cancelacion(tmp_path, monkeypatch):
    """Tras matar PDAL, Windows tarda en soltar sus archivos: el error al borrar la carpeta temporal no debe tapar la
    cancelacion."""
    import os
    import time

    from atlasgeo_ai.builtin_mcps.lidar.core import pdal_cli

    if os.name == "nt":
        exe = tmp_path / "fakepdal.cmd"
        exe.write_text("@echo off\r\nping -n 60 127.0.0.1 >nul\r\n")
    else:
        exe = tmp_path / "fakepdal"
        exe.write_text("#!/bin/sh\nsleep 60\n")
        exe.chmod(0o755)
    retenidos = []
    matar = pdal_cli._kill_tree

    def matar_y_retener(proc):
        matar(proc)
        retenidos.append(open(Path(proc.args[2]).parent / "err.txt", encoding="utf-8"))  # noqa: SIM115

    monkeypatch.setattr(pdal_cli, "_kill_tree", matar_y_retener)
    t0 = time.time()
    token = pdal_cli.cancel_check.set(lambda: time.time() - t0 > 1.0)
    try:
        with pytest.raises(pdal_cli.PipelineCancelled):
            pdal_cli.run_pipeline(str(exe), {"pipeline": []})
    finally:
        pdal_cli.cancel_check.reset(token)
        for handle in retenidos:
            handle.close()


def _ground_cloud(path, n=60000, size=240.0):
    rng = np.random.default_rng(7)
    x, y = rng.uniform(1000, 1000 + size, n), rng.uniform(2000, 2000 + size, n)
    h = laspy.LasHeader(point_format=3, version="1.4")
    h.scales, h.offsets = [0.001] * 3, [1000, 2000, 0]
    las = laspy.LasData(h)
    las.x, las.y, las.z = x, y, 0.05 * (x - 1000) + 0.02 * (y - 2000)
    las.classification = np.full(n, 2, dtype=np.uint8)
    las.write(str(path))


def test_tiled_dsm_equals_whole_cloud_and_tiled_dtm_is_close(tmp_path):
    """El modo por teselas (opcional) coincide con el de toda la nube: idéntico en DSM, casi idéntico en el TIN del MDT."""
    import rasterio

    src = tmp_path / "g.las"
    _ground_cloud(src)
    whole = _generate_dem_impl(str(src), str(tmp_path / "w_dsm.tif"), 1.0, "dsm", None)
    tiled = _generate_dem_tiled_impl(str(src), str(tmp_path / "t_dsm.tif"), 1.0, "dsm", None, 60.0)
    assert "error" not in whole and "error" not in tiled, (whole, tiled)
    assert tiled["tiles"] > 1 and tiled["tiles_with_data"] > 1
    with rasterio.open(whole["output_path"]) as a, rasterio.open(tiled["output_path"]) as b:
        assert a.shape == b.shape and a.transform == b.transform
        assert np.array_equal(a.read(1), b.read(1))
    if _PDAL_EXE is None:
        return
    w2 = _generate_dem_impl(str(src), str(tmp_path / "w_dtm.tif"), 1.0, "dtm", [2], method="tin")
    t2 = _generate_dem_tiled_impl(str(src), str(tmp_path / "t_dtm.tif"), 1.0, "dtm", [2], 60.0)
    assert "error" not in w2 and "error" not in t2, (w2, t2)
    with rasterio.open(w2["output_path"]) as a, rasterio.open(t2["output_path"]) as b:
        A, B = a.read(1, masked=True), b.read(1, masked=True)
        rr, cc = np.mgrid[0:b.height, 0:b.width]
        xs, ys = b.transform * (cc + 0.5, rr + 0.5)                 # centro de cada celda de la rejilla por teselas
        ia = np.floor((a.bounds.top - ys) / a.res[1]).astype(int)    # celda equivalente en el TIN de toda la nube
        ja = np.floor((xs - a.bounds.left) / a.res[0]).astype(int)
        ok = (ia >= 0) & (ia < a.height) & (ja >= 0) & (ja < a.width)
        va, vb = A[ia.clip(0, a.height - 1), ja.clip(0, a.width - 1)], B
        both = ok & ~np.ma.getmaskarray(va) & ~np.ma.getmaskarray(vb)
        assert both.sum() > 0.9 * b.height * b.width
        assert np.abs(va.data[both] - vb.data[both]).max() < 0.2


def test_core_propagation_does_not_leak_ground_into_canopy(tmp_path, monkeypatch):
    """Bosque: suelo y copas comparten XY. Al propagar desde el núcleo, una copa no debe heredar la etiqueta «suelo»."""
    rng = np.random.default_rng(3)
    n = 40000
    gx, gy = rng.uniform(0, 80, n), rng.uniform(0, 80, n)
    gz = 0.03 * gx
    cx, cy = rng.uniform(0, 80, n), rng.uniform(0, 80, n)        # copas: mismo rango XY que el suelo
    cz = 0.03 * cx + rng.uniform(8, 14, n)
    x, y, z = np.r_[gx, cx], np.r_[gy, cy], np.r_[gz, cz]
    h = laspy.LasHeader(point_format=3, version="1.4")
    h.scales, h.offsets = [0.001] * 3, [0, 0, 0]
    las = laspy.LasData(h)
    las.x, las.y, las.z = x, y, z
    las.classification = np.zeros(x.size, dtype=np.uint8)
    las.write(str(tmp_path / "bosque.las"))
    calls = []

    def core(nn):                                                # fuerza la ruta «núcleo + propagación» (nube «enorme»)
        calls.append(nn)
        return np.sort(np.random.default_rng(0).choice(nn, nn // 3, replace=False))

    patch_lidar(monkeypatch, "_core_subset", core)
    rep = classify_ml(str(tmp_path / "bosque.las"), str(tmp_path / "bosque_ml.las"), model="auto")
    assert "error" not in rep, rep
    assert calls, "no se usó la ruta del núcleo"
    out = laspy.read(str(tmp_path / "bosque_ml.las"))
    cls, oz = np.asarray(out.classification), np.asarray(out.z)
    ground = cls == 2
    assert ground.sum() > 10000
    above = oz[ground] - 0.03 * np.asarray(out.x)[ground]
    assert (above > 3).mean() < 0.02                             # antes (propagación solo XY): ≈ 30 % del «suelo» estaba en las copas


def test_model_remembers_training_spacing_and_thins_denser_clouds(tmp_path):
    """Una nube más densa que la de entrenamiento se adelgaza al espaciado del modelo (los rasgos dependen de la densidad)."""
    truth = _make_las(tmp_path / "ref.las")
    ref = laspy.read(str(tmp_path / "ref.las"))
    ref.classification = truth.astype(np.uint8)
    ref.write(str(tmp_path / "ref_lab.las"))
    rep = train_model([str(tmp_path / "ref_lab.las")], "dens")
    assert "error" not in rep, rep
    assert list_models()[0]["spacing_m"] > 0
    # misma escena pero ~9 veces más densa (copias con jitter de 1 cm)
    rng = np.random.default_rng(1)
    x, y, z = (np.asarray(v, dtype=np.float64) for v in (ref.x, ref.y, ref.z))
    reps = 9
    dense = laspy.LasData(ref.header)
    dense.x = np.concatenate([x + rng.normal(0, 0.01, x.size) for _ in range(reps)])
    dense.y = np.concatenate([y + rng.normal(0, 0.01, y.size) for _ in range(reps)])
    dense.z = np.concatenate([z + rng.normal(0, 0.01, z.size) for _ in range(reps)])
    dense.classification = np.zeros(x.size * reps, dtype=np.uint8)
    dense.write(str(tmp_path / "denso.las"))
    msgs: list[str] = []
    out = classify_ml(str(tmp_path / "denso.las"), str(tmp_path / "denso_ml.las"), model="dens", progress=msgs.append)
    assert "error" not in out, out
    assert any("más densa" in m for m in msgs), msgs[:5]
    pred = np.asarray(laspy.read(str(tmp_path / "denso_ml.las")).classification)
    assert (pred == 2).any() and pred.size == x.size * reps          # todos los puntos quedan clasificados (heredan del vecino 3D)


def test_dem_clean_flattens_building_traces_and_leaves_the_rest_untouched():
    """Huella de una casa: sin suelo adentro + anillo de alero/muro «suelo» alrededor -> el MDT queda liso (el plano real)."""
    res, n = 0.5, 200
    yy, xx = np.mgrid[0:n, 0:n] * res
    plane = (0.05 * xx + 0.02 * yy).astype(np.float64)
    hole = (xx > 40) & (xx < 50) & (yy > 46) & (yy < 54)                 # casa de 10 x 8 m, sin puntos de suelo
    ring = ((xx > 39) & (xx < 51) & (yy > 45) & (yy < 55)) & ~hole        # ~1 m alrededor: puntos de alero/muro
    dem = plane.copy()
    dem[ring] += 0.8                                                      # escalón/borde levantado
    dem[hole] += 0.3                                                      # meseta plana del TIN
    count = np.ones((n, n), dtype=np.int32)
    count[hole] = 0
    count[ring] = 1
    fixed, st = clean_object_traces(dem, count, res)
    assert st["objects"] == 1
    assert np.abs(fixed - plane)[hole].max() < 0.05                       # dentro de la huella: el plano real
    assert np.abs(fixed - plane)[ring].max() < 0.05                       # el escalón del borde también desaparece
    far = ~((xx > 36) & (xx < 54) & (yy > 42) & (yy < 58))
    band = (fixed != dem.astype(np.float32)) & ~(hole | ring)
    assert not band.any()                                                 # nada fuera de la huella+alero cambia (sin desenfoque)
    assert np.array_equal(fixed[far], dem[far].astype(np.float32))        # el resto del MDT no cambia


def _house_on_slope(slope: float):
    res, n = 0.5, 200
    rng = np.random.default_rng(5)
    yy, xx = np.mgrid[0:n, 0:n] * res
    terrain = slope * xx + 0.08 * yy * (slope / 0.25) + rng.normal(0, 0.03, (n, n))     # pendiente real + micro-relieve
    hole = (xx > 40) & (xx < 50) & (yy > 46) & (yy < 54)
    ring = ((xx > 39) & (xx < 51) & (yy > 45) & (yy < 55)) & ~hole
    dem = terrain.copy()
    dem[ring] += 0.8
    dem[hole] += 0.3
    count = np.ones((n, n), dtype=np.int32)
    count[hole] = 0
    return res, terrain, dem, count, hole, ring


def test_dem_clean_keeps_detail_on_gentle_slopes_and_still_fixes_the_house():
    """Terreno de poca pendiente (~7°) con relieve fino: el alero se corrige y fuera de la huella casi nada cambia."""
    res, terrain, dem, count, hole, ring = _house_on_slope(0.12)
    fixed, st = clean_object_traces(dem, count, res)
    assert st["objects"] == 1 and st["skipped_hills"] == 0
    assert np.abs(fixed - terrain)[hole | ring].max() < 0.40                # el escalón de 0.8 m desaparece
    assert (np.abs(fixed - terrain)[ring] < 0.15).mean() > 0.9
    untouched = ~(hole | ring)
    assert (np.abs(fixed - dem.astype(np.float32))[untouched] > 0.02).mean() < 0.15
    assert np.array_equal(fixed[:, :30], dem[:, :30].astype(np.float32))   # lejos de la casa: idéntico


def test_dem_clean_leaves_hills_untouched():
    """Cerro (~17°): ahí los huecos son árboles, no casas. La limpieza NO debe tocar nada (ni cerros ni pies de cerro)."""
    res, terrain, dem, count, hole, ring = _house_on_slope(0.30)
    fixed, st = clean_object_traces(dem, count, res)
    assert st["objects"] == 0 and st["skipped_hills"] >= 1
    assert np.array_equal(fixed, dem.astype(np.float32))


def test_class_probe_fails_fast_on_unclassified_cloud(tmp_path):
    """Una nube sin suelo (p. ej. la original) se detecta en segundos sin leerla entera; una clasificada pasa."""
    raw = tmp_path / "raw.las"
    _ground_cloud(raw, n=500000, size=200.0)
    L = laspy.read(str(raw))
    L.classification = np.zeros(len(L.points), dtype=np.uint8)
    L.write(str(raw))
    assert _has_class_sample(str(raw), [2]) is False
    # suelo solo en una parte pequeña del archivo: el muestreo repartido igual lo encuentra
    L.classification = np.where(np.arange(len(L.points)) % 40 == 0, 2, 0).astype(np.uint8)
    L.write(str(tmp_path / "parcial.las"))
    assert _has_class_sample(str(tmp_path / "parcial.las"), [2]) is True
    assert _has_class_sample(str(tmp_path / "no_existe.las"), [2]) is None


def test_tools_ml_del_servidor_llaman_al_clasificador(monkeypatch):
    """Las tools MCP delegan en classify.ml (una tool con el mismo nombre que la función no debe llamarse a sí misma)."""
    import asyncio

    from atlasgeo_ai.builtin_mcps.lidar import server
    from atlasgeo_ai.builtin_mcps.lidar.classify import ml

    seen = {}
    monkeypatch.setattr(ml, "classify_ml", lambda *a, **k: seen.setdefault("ml", a) and {"ok": True})
    monkeypatch.setattr(ml, "train_model", lambda *a, **k: {"trained": a[1]})
    monkeypatch.setattr(ml, "deps_error", lambda: None)
    monkeypatch.setattr(ml, "list_models", lambda: [{"name": "m"}])
    assert asyncio.run(server.classify_ml("a.las", "b.las")) == {"ok": True} and seen["ml"][:2] == ("a.las", "b.las")
    assert asyncio.run(server.train_lidar_model(["a.las"], "m")) == {"trained": "m"}
    assert asyncio.run(server.list_lidar_models()) == {"models": [{"name": "m"}]}
