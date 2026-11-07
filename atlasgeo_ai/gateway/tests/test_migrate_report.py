# ==============================================================================
# SCRIPT_ID: migrate_report_tests
# DESCRIPTION: El informe de db_migrate para el LLM es compacto (pocos tokens) y el detalle sigue disponible.
# INPUTS: {}
# OUTPUTS: {"asserts": "columnas en una cadena, sin columnas en la ejecucion real, detalle opcional"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import copy
import json

from atlasgeo_ai.gateway.local_tools import compact_migration_report


def _report(n_cols=79, dry_run=True):
    cols = [{"origen": f"C{i}", "destino": f"c{i}", "tipo": "double precision"} for i in range(n_cols)]
    cols[0] = {"origen": "id", "destino": "id", "tipo": "integer"}
    return {"dry_run": dry_run, "tablas": [{"origen": "distritos", "filas": 8, "columnas": cols, "avisos": []}]}


def test_el_plan_lista_pocas_columnas_en_una_cadena():
    full = _report()
    out = compact_migration_report(copy.deepcopy(full))
    t = out["tablas"][0]
    assert t["n_columnas"] == 79 and isinstance(t["columnas"], str)
    assert t["columnas"].startswith("id:integer, C1→c1:double precision") and t["columnas"].endswith("(+67 mas)")
    assert len(json.dumps(out)) < len(json.dumps(full)) / 5            # el informe pesa una fraccion


def test_la_ejecucion_real_no_repite_las_columnas():
    t = compact_migration_report(_report(dry_run=False))["tablas"][0]
    assert "columnas" not in t and t["n_columnas"] == 79


def test_pocas_columnas_no_llevan_sufijo_y_el_detalle_es_opcional():
    t = compact_migration_report(_report(n_cols=3))["tablas"][0]
    assert "mas)" not in t["columnas"]
    raw = compact_migration_report(_report(), detail=True)["tablas"][0]
    assert isinstance(raw["columnas"], list) and raw["columnas"][1]["destino"] == "c1"
