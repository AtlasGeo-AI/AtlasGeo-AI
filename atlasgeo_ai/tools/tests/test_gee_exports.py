from __future__ import annotations

from types import SimpleNamespace

from atlasgeo_ai.tools import gee_exports


class _Task:
    def __init__(self, tid, state, err=None):
        self.id, self._s = tid, {"state": state, "error_message": err}

    def status(self):
        return self._s


def test_registro_refresco_y_estados(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path))
    gee_exports.record("T1", "s2_ndvi", "AtlasGeo AI")
    gee_exports.record("T2", "s2_evi", "AtlasGeo AI")
    ee = SimpleNamespace(batch=SimpleNamespace(Task=SimpleNamespace(list=lambda: [_Task("T1", "RUNNING")])))
    gee_exports.refresh(ee)
    by = {e["task_id"]: e for e in gee_exports.list_exports()}
    assert by["T1"]["state"] == "RUNNING" and by["T1"]["active"] and by["T1"]["label"] == "Exportando"
    assert by["T2"]["state"] == "FAILED" and not by["T2"]["active"]     # Earth Engine ya no la conoce
    ee.batch.Task.list = lambda: [_Task("T1", "COMPLETED")]
    gee_exports.refresh(ee)
    assert gee_exports.list_exports()[1]["state"] == "COMPLETED"        # T1 es la mas antigua -> segunda


def test_sync_drive_quita_las_borradas_y_respeta_las_recientes(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path))
    for tid, d in (("A", "ndwi_a"), ("B", "ndwi_b"), ("C", "ndwi_c"), ("D", "ndwi_d")):
        gee_exports.record(tid, d, "AtlasGeo AI")
        gee_exports.update_state(tid, "COMPLETED")
    items = gee_exports._load()
    for e in items:                                   # A, B, C terminaron hace rato; D acaba de terminar
        if e["task_id"] != "D":
            e["updated_at"] = "2020-01-01T00:00:00+00:00"
    gee_exports._save(items)
    monkeypatch.setattr(gee_exports, "_drive_export_names", lambda ee: {"ndwi_a.tif", "ndwi_c-0000.tif"})
    assert gee_exports.sync_drive(None) == 1          # solo B: no esta en Drive y ya paso la gracia
    assert {e["task_id"] for e in gee_exports.list_exports()} == {"A", "C", "D"}


def test_sync_drive_sin_acceso_no_toca_nada(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path))
    gee_exports.record("A", "ndwi_a", "")

    def boom(ee):
        raise RuntimeError("403")

    monkeypatch.setattr(gee_exports, "_drive_export_names", boom)
    try:
        gee_exports.sync_drive(None)
    except RuntimeError:
        pass
    assert len(gee_exports.list_exports()) == 1
