# ==============================================================================
# SCRIPT_ID: commands_db_cli_tests
# DESCRIPTION: Paridad CLI de la parte de bases de datos: `preflight`, `postgis schemas|tables`, `spatialite tables`
#   (parser, salida, codigos de salida y errores). El motor y las conexiones se simulan.
# INPUTS: {}
# OUTPUTS: {"asserts": "comandos registrados, salida legible, exit 0/1/2, errores sin traza"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.commands import db_cmd  # noqa: E402
from atlasgeo_ai.gateway import geom_preflight, migrate, postgis  # noqa: E402
from atlasgeo_ai.views.cli.parser import build_parser  # noqa: E402


def _report(estado="ok", invalidas=0):
    report = {
        "motor": "postgis", "tabla": "s.distritos", "columna_geometria": "geom", "filas_aprox_tabla": 8,
        "indices": {"espacial": "distritos_geom_gix", "otros": ["distritos_pkey (fid)"]},
        "estado": estado,
        "subconjunto": {"filtro": "(tabla completa)", "filas": 8, "geometrias_nulas": 0, "invalidas": invalidas, "max_vertices": 3509},
        "recomendaciones": [],
    }
    if invalidas:
        report["subconjunto"]["motivos"] = [{"motivo": "Self-intersection", "n_muestra": invalidas}]
        report["recomendaciones"] = ["usa ST_MakeValid dentro de la consulta"]
    return report


def test_los_comandos_nuevos_estan_en_el_parser():
    parser = build_parser()
    a = parser.parse_args(["preflight", "supa", "distritos", "--esquema", "s", "--donde", "x = 1", "--tabla-completa"])
    assert (a.base, a.tabla, a.esquema, a.geom, a.donde, a.tabla_completa) == ("supa", "distritos", "s", "geom", "x = 1", True)
    assert parser.parse_args(["postgis", "schemas", "supa"]).action == "schemas"
    t = parser.parse_args(["postgis", "tables", "supa", "--esquema", "gis"])
    assert (t.action, t.esquema) == ("tables", "gis")
    assert parser.parse_args(["spatialite", "tables", "campo"]).action == "tables"


@pytest.mark.parametrize("estado, codigo", [("ok", 0), ("revisar", 1), ("falta_filtro", 2)])
def test_preflight_devuelve_un_codigo_de_salida_por_estado(monkeypatch, capsys, estado, codigo):
    async def fake_run(args):
        assert args["conn"] == "supa" and args["table"] == "distritos"          # una conexion registrada va como `conn`
        report = _report(estado, invalidas=2 if estado == "revisar" else 0)
        if estado == "falta_filtro":
            report["mensaje"] = "acota con where"
        return report

    monkeypatch.setattr(postgis, "registered_conns", lambda: {"supa": {}})
    monkeypatch.setattr(geom_preflight, "run", fake_run)
    args = build_parser().parse_args(["preflight", "supa", "distritos"])
    with pytest.raises(SystemExit) as exit_info:
        db_cmd.db_preflight(args)
    assert exit_info.value.code == codigo
    out = capsys.readouterr().out
    assert "s.distritos" in out and "distritos_geom_gix" in out
    if estado == "revisar":
        assert "invalidas: 2" in out and "Self-intersection" in out and "ST_MakeValid" in out


def test_preflight_de_un_archivo_va_como_db_y_un_error_sale_sin_traza(monkeypatch):
    seen = {}

    async def fake_run(args):
        seen.update(args)
        raise ValueError("la tabla 'x' no existe")

    monkeypatch.setattr(postgis, "registered_conns", lambda: {})
    monkeypatch.setattr(geom_preflight, "run", fake_run)
    with pytest.raises(SystemExit) as exit_info:
        db_cmd.db_preflight(build_parser().parse_args(["preflight", "campo", "x"]))
    assert seen["db"] == "campo" and "conn" not in seen
    assert "no existe" in str(exit_info.value)


def test_postgis_schemas_y_tables_usan_el_motor_compartido(monkeypatch, capsys):
    async def schemas(source):
        return ["atlasgeo_vectores", "public"]

    async def tables(source, schema):
        assert (source, schema) == ("supa", "gis")
        return ["distritos", "predios"]

    monkeypatch.setattr(postgis, "registered_conns", lambda: {"supa": {}})
    monkeypatch.setattr(migrate, "list_source_schemas", schemas)
    monkeypatch.setattr(migrate, "list_source_tables", tables)
    parser = build_parser()
    db_cmd.postgis_schemas(parser.parse_args(["postgis", "schemas", "supa"]))
    db_cmd.postgis_tables(parser.parse_args(["postgis", "tables", "supa", "--esquema", "gis"]))
    out = capsys.readouterr().out
    assert "atlasgeo_vectores" in out and "predios" in out


def test_postgis_schemas_rechaza_un_alias_que_no_es_una_conexion(monkeypatch):
    monkeypatch.setattr(postgis, "registered_conns", lambda: {"supa": {}})
    with pytest.raises(SystemExit) as exit_info:
        db_cmd.postgis_schemas(build_parser().parse_args(["postgis", "schemas", "campo"]))
    assert "no es una conexion PostGIS registrada" in str(exit_info.value)


def test_registrar_una_gdb_no_advierte_de_extension(monkeypatch, tmp_path, capsys):
    """Regresion: `.gdb` no estaba en la lista local de extensiones y una Geodatabase valida salia con una advertencia falsa."""
    gdb_dir = tmp_path / "datos.gdb"
    gdb_dir.mkdir()
    monkeypatch.setattr(db_cmd, "add_spatial_db", lambda alias, path: {"db": alias, "path": path, "tipo": "geodatabase", "capas": ["a"]})
    db_cmd.spatialite_add(build_parser().parse_args(["spatialite", "add", str(gdb_dir), "--alias", "g"]))
    out = capsys.readouterr().out
    assert "Advertencia" not in out and "Geodatabase 'g' registrada" in out


def test_listar_esquemas_de_un_archivo_local_es_vacio():
    import asyncio

    assert asyncio.run(migrate.list_source_schemas("un_archivo_cualquiera")) == []
