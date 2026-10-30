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
