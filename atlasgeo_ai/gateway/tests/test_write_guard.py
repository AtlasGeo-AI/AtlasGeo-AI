# ==============================================================================
# SCRIPT_ID: write_guard_tests
# DESCRIPTION: Borrar o sobrescribir por QGIS (native:postgisexecutesql, run_processing con salida existente,
#   export_layers_to_gpkg overwrite) exige confirmacion del usuario; leer, insertar y crear pasan.
# INPUTS: {}
# OUTPUTS: {"asserts": "rechazo con instrucciones; la clave de confirmacion no llega al backend"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json
import logging

import pytest
from mcp.types import Tool

from atlasgeo_ai.gateway import write_guard as wg
from atlasgeo_ai.gateway.router import Router

PG = "native:postgisexecutesql"


def _args(sql, **extra):
    return {"algorithm": PG, "parameter": {"DATABASE": "prueba12", "SQL": sql, **extra}}


@pytest.mark.parametrize("sql", [
    "DROP TABLE atlas_t2.parcelas",
    "DELETE FROM atlas_t2.parcelas WHERE id = 1",
    "TRUNCATE atlas_t2.parcelas",
    "UPDATE atlas_t2.parcelas SET uso = 'x'",
    "ALTER TABLE atlas_t2.parcelas DROP COLUMN uso",
    "CREATE TABLE t (a int); DELETE FROM t WHERE a = 1",             # destructiva escondida en un script de varias sentencias
    "WITH d AS (DELETE FROM t WHERE a = 1 RETURNING a) SELECT * FROM d",
])
def test_sql_destructivo_por_qgis_se_rechaza_hasta_confirmar(sql):
    msg, _ = wg.check("run_processing", _args(sql))
    assert msg and "WRITE-GUARD" in msg and "CONFIRM_DESTRUCTIVE" in msg
    ok, cleaned = wg.check("run_processing", _args(sql, CONFIRM_DESTRUCTIVE=True))
    assert ok is None and "CONFIRM_DESTRUCTIVE" not in cleaned["parameter"]       # la clave no llega a QGIS


@pytest.mark.parametrize("sql", [
    "CREATE SCHEMA IF NOT EXISTS atlas_t2",
    "CREATE TABLE atlas_t2.p (id serial, geom geometry(Polygon,32718)); CREATE INDEX i ON atlas_t2.p USING gist (geom)",
    "INSERT INTO atlas_t2.p (id) VALUES (1)",
    "UPDATE atlas_t2.p SET id = 2 WHERE id = 1",
    "SELECT count(*) FROM atlas_t2.p",
    "CREATE TABLE a (id int REFERENCES b ON DELETE CASCADE)",
])
def test_sql_que_no_borra_pasa_sin_confirmar(sql):
    assert wg.check("run_processing", _args(sql))[0] is None


@pytest.mark.parametrize("sql", ["DROP DATABASE prueba12", "COPY t TO PROGRAM 'x'", "CREATE EXTENSION file_fdw"])
def test_lo_prohibido_no_se_desbloquea_ni_confirmando(sql):
    msg, _ = wg.check("run_processing", _args(sql, CONFIRM_DESTRUCTIVE=True))
    assert msg and "WRITE-GUARD" in msg


def test_spatialite_usa_el_dialecto_sqlite():
    msg, _ = wg.check("run_processing", {"algorithm": "native:spatialiteexecutesql", "parameter": {"DATABASE": "x.sqlite", "SQL": "DELETE FROM t"}})
    assert msg and "DELETE" in msg


def test_algoritmos_que_no_ejecutan_sql_no_se_tocan(tmp_path):
    assert wg.check("run_processing", {"algorithm": "native:buffer", "parameter": {"INPUT": "a", "OUTPUT": "TEMPORARY_OUTPUT"}})[0] is None
    assert wg.check("run_processing", {"algorithm": "gdal:executesql", "parameter": {"SQL": "DROP TABLE x"}})[0] is None
    assert wg.is_sql_algorithm(PG) and not wg.is_sql_algorithm("native:buffer") and not wg.is_sql_algorithm("gdal:executesql")


def test_salida_existente_se_sobrescribiria_y_pide_confirmacion(tmp_path):
    out = tmp_path / "resultado.gpkg"
    out.write_bytes(b"x")
    args = {"algorithm": "native:buffer", "parameter": {"INPUT": "a", "OUTPUT": str(out)}}
    msg, _ = wg.check("run_processing", args)
    assert msg and "sobrescribir" in msg
    nuevo = {"algorithm": "native:buffer", "parameter": {"INPUT": "a", "OUTPUT": str(tmp_path / "nuevo.gpkg")}}
    assert wg.check("run_processing", nuevo)[0] is None
    args["parameter"]["CONFIRM_DESTRUCTIVE"] = True
    assert wg.check("run_processing", args)[0] is None


def test_export_gpkg_overwrite_pide_confirmacion(tmp_path):
    gpkg = tmp_path / "a.gpkg"
    gpkg.write_bytes(b"x")
    args = {"gpkg_path": str(gpkg), "items": [], "overwrite": True}
    assert wg.check("export_layers_to_gpkg", args)[0]
    assert wg.check("export_layers_to_gpkg", {**args, "overwrite": False})[0] is None
    assert wg.check("export_layers_to_gpkg", {**args, "gpkg_path": str(tmp_path / "nuevo.gpkg")})[0] is None
    ok, cleaned = wg.check("export_layers_to_gpkg", {**args, "confirm_destructive": True})
    assert ok is None and "confirm_destructive" not in cleaned


def test_el_router_aplica_la_compuerta_a_la_llamada_directa_y_a_atlas_call():
    r = Router(logging.getLogger("t"))
    seen = []

    async def handler(args):
        seen.append(args)
        return {"isError": False, "content": [{"type": "text", "text": "ejecutado"}]}

    r.register_local(Tool(name="run_processing", description="d", inputSchema={"type": "object"}), handler)
    res = asyncio.run(r.call_tool("run_processing", _args("DROP TABLE atlas_t2.parcelas")))
    assert res["isError"] and "WRITE-GUARD" in res["content"][0]["text"] and not seen
    res = asyncio.run(r.call_tool("run_processing", _args("DROP TABLE atlas_t2.parcelas", CONFIRM_DESTRUCTIVE=True)))
    assert not res["isError"] and seen and "CONFIRM_DESTRUCTIVE" not in seen[0]["parameter"]


# ------------------------------------------------------ find_tool_for_task: lo que se anuncia es lo que esta cargado

def _find(router, query):
    import json

    from atlasgeo_ai.gateway import local_tools

    res = asyncio.run(local_tools._handle_find_tool({"query": query, "limit": 8}, router=router))
    return json.loads(res["content"][0]["text"])


def test_find_tool_no_anuncia_available_lo_que_no_esta_cargado():
    r = Router(logging.getLogger("t"))

    async def ok(args):
        return {"isError": False, "content": [{"type": "text", "text": "ok"}]}

    r.register_local(Tool(name="spatial_db_write", description="w", inputSchema={"type": "object", "properties": {"db": {}}}), ok)
    out = _find(r, "borrar filas de una tabla postgis")
    by = {m["tool"]: m for m in out["matches"] if m.get("tool")}
    assert by["spatial_db_write"]["status"] == "available"
    assert by["execute_write_query"]["status"] == "unavailable" and "NO CARGADA" in by["execute_write_query"]["hint"]
    r.register_local(Tool(name="execute_write_query", description="w2", inputSchema={"type": "object"}), ok)
    assert {m["tool"]: m for m in _find(r, "borrar filas de una tabla postgis")["matches"] if m.get("tool")}["execute_write_query"]["status"] == "available"


def test_find_tool_no_adjunta_esquemas_solo_como_pedirlos(monkeypatch):
    monkeypatch.setenv("ATLASGEO_TOOL_EXPOSURE", "lazy")
    r = Router(logging.getLogger("t"))

    async def ok(args):
        return {"isError": False, "content": [{"type": "text", "text": "ok"}]}

    schema = {"type": "object", "properties": {"algorithm": {"type": "string"}}}
    r.register_local(Tool(name="run_processing", description="d", inputSchema=schema), ok)
    out = _find(r, "exportar o convertir un vector a file geodatabase gdb geodatabase")
    usadas = [m for m in out["matches"] if m.get("tool") == "run_processing"]
    assert usadas and all(m["schema"] == "atlas_describe(name='run_processing') si la vas a usar" for m in usadas)
    assert all(m["relacion"].endswith("%") for m in out["matches"])


def test_find_tool_sin_relacion_suficiente_no_sugiere_nada():
    out = _find(Router(logging.getLogger("t")), "area en hectareas de poligonos")
    assert out["matches"] == [] and "parecidas" not in out and "herramienta nativa" in out["note"]


# ---- BDs globales remotas (PostGIS / Supabase): toda escritura exige confirm_global_write -------------------------

@pytest.mark.parametrize("tool", sorted(wg.GLOBAL_WRITE_TOOLS - {"supabase_execute_sql", "validate_and_fix_geometries"}))
def test_escritura_remota_global_pide_confirm_global_write(tool, tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path))
    msg, _ = wg.check(tool, {"query": "INSERT INTO t VALUES (1)"})
    assert msg and "confirm_global_write=true" in msg
    msg, args = wg.check(tool, {"query": "INSERT INTO t VALUES (1)", "confirm_global_write": True})
    assert msg is None and "confirm_global_write" not in args                    # la clave no llega al backend
    assert "global_remote_write" in (tmp_path / "logs" / "global_db_audit.log").read_text(encoding="utf-8")


def test_supabase_execute_sql_lectura_libre_escritura_confirmada():
    assert wg.check("supabase_execute_sql", {"query": "SELECT 1"})[0] is None
    assert "confirm_global_write" in wg.check("supabase_execute_sql", {"query": "UPDATE t SET a=1 WHERE id=1"})[0]


def test_validate_and_fix_solo_cuenta_sin_confirmar_y_repara_con_ambas():
    assert wg.check("validate_and_fix_geometries", {"table_name": "t"})[0] is None
    assert wg.check("validate_and_fix_geometries", {"table_name": "t", "confirm_destructive": True})[0]


def test_esquema_expone_confirm_global_write():
    from mcp.types import Tool

    t = wg.with_global_flag(Tool(name="execute_write_query", inputSchema={"type": "object", "properties": {"query": {"type": "string"}}}))
    assert "confirm_global_write" in t.inputSchema["properties"]


def test_find_tool_por_programa_avisa_si_existe_en_otro(monkeypatch):
    from atlasgeo_ai.gateway import local_tools

    hit = {"ref": "compacidad", "server": "arcgispro", "kind": "tool", "que_hace": "x", "ejecutar": "y",
           "entradas": [], "salidas": []}
    monkeypatch.setattr(local_tools.references, "candidates", lambda q, server=None: {"reutilizar": None, "parecidas": []})
    monkeypatch.setattr(local_tools.references, "lookup", lambda q, server=None: hit)
    out = json.loads(asyncio.run(local_tools._handle_find_tool({"query": "indice de compacidad", "programa": "qgis"}))
                     ["content"][0]["text"])
    assert out["en_otro_programa"]["server"] == "arcgispro" and "qgis" in out["en_otro_programa"]["accion"]
    assert "note" not in out
