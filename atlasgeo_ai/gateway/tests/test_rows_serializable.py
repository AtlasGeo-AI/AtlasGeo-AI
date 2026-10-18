# ==============================================================================
# SCRIPT_ID: gateway_rows_serializable_tests
# DESCRIPTION: Regresion: `postgis_conn_query` devolvia los NOMBRES de las columnas en lugar de los valores porque
#   PostGIS entrega filas como diccionarios y el serializador las recorria como secuencias (iterar un dict da sus
#   claves). Verifica dict y tupla, orden por `columns`, tipos no JSON y el handler completo.
# INPUTS: {}
# OUTPUTS: {"asserts": "valores, no claves"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.gateway import local_tools  # noqa: E402


def test_filas_dict_de_postgis_devuelven_valores_y_no_claves():
    res = {"columns": ["tabla", "filas", "srid"], "truncated": False,
           "rows": [{"tabla": "parcelas", "filas": 1250, "srid": 32718},
                    {"srid": 4326, "tabla": "vias", "filas": 87}]}          # orden de claves distinto
    out = local_tools._rows_to_serializable(res)
    assert out["columns"] == ["tabla", "filas", "srid"]
    assert out["rows"] == [["parcelas", 1250, 32718], ["vias", 87, 4326]]
    assert "filas" not in out["rows"][0]                                       # ya no son los nombres de campo


def test_filas_tupla_de_spatialite_siguen_igual():
    out = local_tools._rows_to_serializable({"columns": ["a", "b"], "rows": [(1, "x"), [2, None]]})
    assert out["rows"] == [[1, "x"], [2, None]]


def test_tipos_no_json_se_convierten():
    res = {"columns": ["n", "f", "geom", "ok"],
           "rows": [{"n": Decimal("12.50"), "f": date(2026, 10, 14), "geom": b"\x01\x01\x00\x00\x20", "ok": True}]}
    row = local_tools._rows_to_serializable(res)["rows"][0]
    assert row == ["12.50", "2026-10-14", "0101000020", True]
    json.dumps(row)                                                            # serializable


def test_handler_postgis_conn_query_extremo_a_extremo(monkeypatch):
    async def fake_query(conn, sql, params=(), limit=20):
        return {"columns": ["total", "srid"], "rows": [{"total": 42, "srid": 32718}], "truncated": False}

    monkeypatch.setattr(local_tools.postgis, "query", fake_query)
    r = asyncio.run(local_tools._handle_postgis_query({"conn": "supabase", "sql": "SELECT 1"}))
    assert r["isError"] is False
    payload = json.loads(r["content"][0]["text"])
    assert payload["rows"] == [[42, 32718]] and payload["columns"] == ["total", "srid"] and payload["conn"] == "supabase"


@pytest.mark.parametrize("rows", [[], None])
def test_sin_filas(rows):
    out = local_tools._rows_to_serializable({"columns": ["a"], "rows": rows or []})
    assert out["rows"] == []
