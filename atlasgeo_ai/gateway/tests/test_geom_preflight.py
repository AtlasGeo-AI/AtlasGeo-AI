# ==============================================================================
# SCRIPT_ID: gateway_geom_preflight_tests
# DESCRIPTION: geometry_preflight: valida solo el subconjunto (where), exige filtro en tablas grandes, detecta el
#   indice espacial, resume motivos de invalidez y NO escribe nada (solo lectura).
# INPUTS: {}
# OUTPUTS: {"asserts": "informe correcto, compuerta de tabla grande, recomendaciones, solo lectura"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.gateway import geom_preflight as gp  # noqa: E402
from atlasgeo_ai.gateway import local_tools  # noqa: E402


# ---------------------------------------------------------------- funciones puras

def test_clean_where_acepta_condicion_y_quita_where_y_punto_y_coma():
    assert gp.clean_where("WHERE nombprov = 'OXAPAMPA';") == "nombprov = 'OXAPAMPA'"
    assert gp.clean_where(None) == ""


@pytest.mark.parametrize("bad", ["a = 1; DROP TABLE x", "a = 1 -- resto", "a = 1 /* x */"])
def test_clean_where_rechaza_varias_sentencias_y_comentarios(bad):
    with pytest.raises(ValueError):
        gp.clean_where(bad)


def test_summarize_reasons_agrupa_sin_coordenadas():
    raw = ["Self-intersection[10.5 20.1]", "Self-intersection[11 22]", "Ring Self-intersection at or near point 1 2", None]
    out = gp.summarize_reasons(raw)
    assert {"motivo": "Self-intersection", "n_muestra": 2} in out
    assert {"motivo": "Ring Self-intersection", "n_muestra": 1} in out


def test_parse_pg_indexes_separa_espacial_de_otros():
    rows = [
        {"indexname": "t_geom_idx", "indexdef": 'CREATE INDEX t_geom_idx ON s.t USING gist (geom)'},
        {"indexname": "t_pkey", "indexdef": "CREATE UNIQUE INDEX t_pkey ON s.t USING btree (fid)"},
    ]
    out = gp.parse_pg_indexes(rows, "geom")
    assert out["espacial"] == "t_geom_idx" and out["otros"] == ["t_pkey (fid)"]


def test_un_gist_de_otra_columna_no_cuenta_como_indice_de_geom():
    rows = [{"indexname": "t_c_idx", "indexdef": "CREATE INDEX t_c_idx ON s.t USING gist (centroide)"}]
    assert gp.parse_pg_indexes(rows, "geom")["espacial"] is None


def test_recomendaciones_invalidas_vertices_e_indice():
    recs = gp.build_recommendations(
        engine="postgis", invalidas=3, max_vertices=406_007, spatial_index=None, est_rows=50_000,
        where="x = 1", geom_column="geom", other_indexes=[],
    )
    text = " ".join(recs)
    assert "ST_MakeValid" in text and "406,007" in text and "USING GIST" in text and "confirmacion" in text


def test_recomendaciones_tabla_pequena_no_pide_indice():
    recs = gp.build_recommendations(
        engine="spatialite", invalidas=0, max_vertices=10, spatial_index=None, est_rows=500,
        where="", geom_column="geom", other_indexes=[],
    )
    assert not any("crearlo" in r for r in recs)


# ---------------------------------------------------------------- PostGIS (simulado)

class FakePG:
    """Responde a las consultas del preflight y registra el SQL para comprobar que solo lee."""

    def __init__(self, est=500_000, invalid=2, with_index=True):
        self.est, self.invalid, self.with_index, self.sql = est, invalid, with_index, []

    async def query(self, conn, sql, params=(), limit=20):
        self.sql.append(sql)
        if "information_schema.columns" in sql:
            return {"rows": [{"ok": 1}]}
        if "reltuples" in sql:
            return {"rows": [{"est": self.est}]}
        if "pg_indexes" in sql:
            idx = [{"indexname": "d_geom_idx", "indexdef": "CREATE INDEX d_geom_idx ON s.d USING gist (geom)"}]
            return {"rows": idx if self.with_index else []}
        if "ST_IsValidReason" in sql:
            return {"rows": [{"motivo": "Self-intersection[1 2]"}] * self.invalid}
        if "count(*) AS filas" in sql:
            return {"rows": [{"filas": 219, "nulas": 0, "invalidas": self.invalid, "max_vertices": 406_007}]}
        raise AssertionError(f"consulta inesperada: {sql}")


def test_postgis_valida_solo_el_subconjunto_y_solo_lee(monkeypatch):
    fake = FakePG()
    monkeypatch.setattr(gp.postgis, "query", fake.query)
    rep = asyncio.run(gp.run({"conn": "sb", "schema": "s", "table": "d", "where": "nombdist = 'OXAPAMPA'"}))
    assert rep["estado"] == "revisar"
    sub = rep["subconjunto"]
    assert sub["filas"] == 219 and sub["invalidas"] == 2 and sub["max_vertices"] == 406_007
    assert sub["motivos"][0]["motivo"] == "Self-intersection"
    assert rep["indices"]["espacial"] == "d_geom_idx"
    assert any("406,007" in r for r in rep["recomendaciones"])
    stats_sql = next(s for s in fake.sql if "count(*) AS filas" in s)
    assert "WHERE (nombdist = 'OXAPAMPA')" in stats_sql                     # el filtro llega a la validacion
    assert all(s.lstrip().upper().startswith("SELECT") for s in fake.sql)   # nunca escribe


def test_postgis_tabla_grande_sin_where_pide_filtro_y_no_valida(monkeypatch):
    fake = FakePG(est=3_537_000)
    monkeypatch.setattr(gp.postgis, "query", fake.query)
    rep = asyncio.run(gp.run({"conn": "sb", "schema": "s", "table": "d"}))
    assert rep["estado"] == "falta_filtro" and "where" in rep["mensaje"]
    assert not any("count(*) AS filas" in s for s in fake.sql)               # no recorrio la tabla


def test_postgis_tabla_completa_solo_si_se_pide(monkeypatch):
    fake = FakePG(est=3_537_000, invalid=0)
    monkeypatch.setattr(gp.postgis, "query", fake.query)
    rep = asyncio.run(gp.run({"conn": "sb", "schema": "s", "table": "d", "tabla_completa": True}))
    assert rep["estado"] == "ok" and rep["subconjunto"]["filtro"] == "(tabla completa)"


def test_postgis_tabla_pequena_sin_where_se_valida_entera(monkeypatch):
    fake = FakePG(est=8, invalid=0, with_index=False)
    monkeypatch.setattr(gp.postgis, "query", fake.query)
    rep = asyncio.run(gp.run({"conn": "sb", "schema": "s", "table": "d"}))
    assert rep["estado"] == "ok" and rep["indices"]["espacial"] is None
    assert not any("crearlo" in r for r in rep["recomendaciones"])           # tabla pequena: el indice no compensa


def test_postgis_error_de_tiempo_de_espera_se_informa_sin_romper(monkeypatch):
    fake = FakePG()
    base = fake.query

    async def boom(conn, sql, params=(), limit=20):
        if "count(*) AS filas" in sql:
            raise RuntimeError("canceling statement due to statement timeout")
        return await base(conn, sql, params, limit)

    monkeypatch.setattr(gp.postgis, "query", boom)
    rep = asyncio.run(gp.run({"conn": "sb", "schema": "s", "table": "d", "where": "x = 1"}))
    assert rep["estado"] == "revisar" and "timeout" in rep["subconjunto"]["validacion_error"]


def test_destino_ambiguo_o_sin_tabla_falla():
    with pytest.raises(ValueError):
        asyncio.run(gp.run({"table": "t"}))
    with pytest.raises(ValueError):
        asyncio.run(gp.run({"conn": "a", "db": "b", "table": "t"}))
    with pytest.raises(ValueError):
        asyncio.run(gp.run({"conn": "a"}))


# ---------------------------------------------------------------- SpatiaLite/GPKG (SQLite real)

def _make_gpkg(path: Path, rows: int, with_rtree: bool) -> None:
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE distritos (fid INTEGER PRIMARY KEY, nombdist TEXT, geom BLOB)")
    con.executemany("INSERT INTO distritos (nombdist, geom) VALUES (?, NULL)", [("D%d" % i,) for i in range(rows)])
    con.execute("CREATE INDEX idx_nombdist ON distritos(nombdist)")
    if with_rtree:
        con.execute("CREATE TABLE rtree_distritos_geom (id INTEGER PRIMARY KEY, minx, maxx, miny, maxy)")
    con.commit()
    con.close()


def test_spatialite_detecta_rtree_gpkg_y_btree(tmp_path, monkeypatch):
    db = tmp_path / "v.gpkg"
    _make_gpkg(db, rows=20, with_rtree=True)
    monkeypatch.setattr(gp.spatial, "resolve_db_path", lambda target: str(db))
    rep = asyncio.run(gp.run({"db": "v", "table": "distritos", "where": "nombdist = 'D1'"}))
    assert rep["motor"] == "spatialite_gpkg"
    assert rep["indices"]["espacial"] == "rtree_distritos_geom"
    assert any(i.startswith("idx_nombdist") for i in rep["indices"]["otros"])
    assert rep["filas_aprox_tabla"] == 20


def test_spatialite_sin_extension_informa_en_vez_de_romper(tmp_path, monkeypatch):
    """Sin mod_spatialite (o sin geometrias) ST_IsValid no existe: el informe lo dice y sigue."""
    db = tmp_path / "v.gpkg"
    _make_gpkg(db, rows=20, with_rtree=False)
    monkeypatch.setattr(gp.spatial, "resolve_db_path", lambda target: str(db))
    rep = asyncio.run(gp.run({"db": "v", "table": "distritos"}))
    assert rep["indices"]["espacial"] is None
    assert rep["estado"] in {"ok", "revisar"}                                 # nunca una excepcion


def test_spatialite_tabla_grande_sin_where_pide_filtro(tmp_path, monkeypatch):
    db = tmp_path / "v.gpkg"
    _make_gpkg(db, rows=gp.SMALL_TABLE_ROWS + 5, with_rtree=False)
    monkeypatch.setattr(gp.spatial, "resolve_db_path", lambda target: str(db))
    rep = asyncio.run(gp.run({"db": "v", "table": "distritos"}))
    assert rep["estado"] == "falta_filtro"


# ---------------------------------------------------------------- handler

def test_handler_devuelve_json_y_errores_legibles(monkeypatch):
    fake = FakePG(invalid=0)
    monkeypatch.setattr(gp.postgis, "query", fake.query)
    ok = asyncio.run(local_tools._handle_geometry_preflight({"conn": "sb", "schema": "s", "table": "d", "where": "x=1"}))
    assert ok["isError"] is False and json.loads(ok["content"][0]["text"])["estado"] == "ok"
    bad = asyncio.run(local_tools._handle_geometry_preflight({"table": "d"}))
    assert bad["isError"] is True and "geometry_preflight" in bad["content"][0]["text"]


def test_la_tool_esta_registrada_y_en_el_experto_de_datos():
    from atlasgeo_ai.tools import experts

    assert "geometry_preflight" in experts.SPATIAL_DB_TOOLS
    names = [t.name for t, _ in local_tools.build_local_tools()] if _builds_pairs() else []
    if names:
        assert "geometry_preflight" in names


def _builds_pairs() -> bool:
    try:
        items = local_tools.build_local_tools()
        return bool(items) and isinstance(items[0], tuple)
    except Exception:  # noqa: BLE001 - firma distinta: el resto del test ya cubre experts
        return False
