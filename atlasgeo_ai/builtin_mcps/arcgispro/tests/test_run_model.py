# ==============================================================================
# SCRIPT_ID: arcgis_run_model_tests
# DESCRIPTION: Adaptador de workflows de ArcGIS Pro: el worker importa la caja .atbx/.tbx del usuario con un alias
#   propio y ejecuta su herramienta (modelo o script) con arcpy simulado; nombres invalidos se rechazan.
# INPUTS: {}
# OUTPUTS: {"asserts": "worker.curated_run_toolbox_tool"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import pytest

from arcgis_mcp import worker


def test_worker_de_arcgis_ejecuta_la_herramienta_de_la_caja(tmp_path):
    calls = []

    class Caja:
        @staticmethod
        def Inundacion(**kw):
            calls.append(kw)
            return "D:/w/inundacion.shp"

    class Arcpy:
        @staticmethod
        def ImportToolbox(path, alias):
            calls.append((path, alias))
            return Caja

        @staticmethod
        def GetMessages(severity=None):
            return "Succeeded"

    res = worker.curated_run_toolbox_tool(Arcpy, {"toolbox": "D:/r/caja.atbx", "tool": "Inundacion",
                                                  "params": {"dem": "D:/w/dem.tif"}})
    assert res["result"] == "D:/w/inundacion.shp" and calls == [("D:/r/caja.atbx", "atlaswf"), {"dem": "D:/w/dem.tif"}]
    for bad in ({"toolbox": "D:/r/caja.atbx", "tool": "__class__"}, {"toolbox": "D:/r/x.py", "tool": "Inundacion"},
                {"toolbox": "D:/r/caja.atbx", "tool": "NoExiste"}):
        with pytest.raises(worker.ArcpyDispatchError):
            worker.curated_run_toolbox_tool(Arcpy, bad)
