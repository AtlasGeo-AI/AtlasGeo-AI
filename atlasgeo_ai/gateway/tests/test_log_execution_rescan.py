# ==============================================================================
# SCRIPT_ID: test_log_execution_rescan
# DESCRIPTION: log_execution reescanea el workspace en foco al terminar cada tarea (best-effort, nunca rompe el registro).
# INPUTS: {}
# OUTPUTS: {}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================
import asyncio

from atlasgeo_ai.gateway import local_tools, workspace
from atlasgeo_ai.tools import resources


class _Vault:
    def log_execution(self, **kwargs):
        return "nota.md"


def _run(args=None):
    base = {"task": "t", "summary": "s"}
    return asyncio.run(local_tools._handle_log_execution(_Vault(), {**base, **(args or {})}))


def test_log_execution_reescanea_el_workspace_en_foco(monkeypatch):
    monkeypatch.setattr(workspace, "focus_workspace", lambda: "Prueba2")
    seen = []
    monkeypatch.setattr(resources, "rescan_workspace", lambda name: seen.append(name) or {"counts": {"rasters": 1}})
    out = _run()
    assert seen == ["Prueba2"]
    assert "reescaneado" in out["content"][0]["text"] and out["isError"] is False


def test_log_execution_sin_workspace_no_reescanea(monkeypatch):
    monkeypatch.setattr(workspace, "focus_workspace", lambda: "")
    monkeypatch.setattr(resources, "rescan_workspace", lambda name: (_ for _ in ()).throw(AssertionError("no debe llamarse")))
    out = _run()
    assert out["isError"] is False and "reescaneado" not in out["content"][0]["text"]


def test_fallo_del_reescaneo_no_rompe_log_execution(monkeypatch):
    monkeypatch.setattr(workspace, "focus_workspace", lambda: "Prueba2")

    def boom(name):
        raise OSError("carpeta bloqueada")

    monkeypatch.setattr(resources, "rescan_workspace", boom)
    out = _run()
    assert out["isError"] is False
    assert "No se pudo reescanear" in out["content"][0]["text"]
