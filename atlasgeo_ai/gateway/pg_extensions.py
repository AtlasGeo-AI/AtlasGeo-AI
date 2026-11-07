# ==============================================================================
# SCRIPT_ID: gateway_pg_extensions
# DESCRIPTION: Extensiones espaciales de PostgreSQL que el usuario puede instalar desde AtlasGeo (WebUI, CLI o la
#   tool `enable_extension` del gateway) con una LISTA CERRADA. `execute_write_query` sigue bloqueando
#   CREATE EXTENSION: esta es la unica via, y exige el consentimiento explicito del usuario (clic, comando o
#   confirm_install=true tras mostrarle el plan). El nombre de la extension nunca se interpola desde la entrada:
#   solo se usan las constantes de ALLOWED.
# INPUTS: {"conn": "str nombre de una conexion PostGIS registrada", "name": "str extension de la lista cerrada"}
# OUTPUTS: {"status": "dict estado por extension", "install": "dict resultado de la instalacion"}
# DEPENDENCIES: [asyncpg]
# EPSG_TARGET: n/a
# ==============================================================================
from __future__ import annotations

from typing import Any

import asyncpg

from atlasgeo_ai.gateway import migrate, postgis
from atlasgeo_ai.gateway.migrate import MigrationError, is_supabase_host, postgis_install_sql

# Lista cerrada. `requires` se instala antes si falta (solo nombres de esta misma lista o "postgis").
# Fuera a proposito: ogr_fdw (lee archivos/URLs del servidor), address_standardizer/tiger_geocoder (pesadas, datos de
# EE. UU.) y cualquier extension no espacial.
ALLOWED: dict[str, dict[str, Any]] = {
    "postgis_raster": {
        "label": "PostGIS Raster",
        "desc": "Rasters en la base: ST_Clip, ST_MapAlgebra, ST_Value, estadisticas por zona.",
        "requires": ["postgis"],
    },
    "postgis_topology": {
        "label": "PostGIS Topology",
        "desc": "Topologia (nodos, aristas, caras): detectar huecos y solapes entre poligonos.",
        "requires": ["postgis"],
        "own_schema": True,        # crea su esquema `topology`: no admite WITH SCHEMA
    },
    "postgis_sfcgal": {
        "label": "PostGIS SFCGAL",
        "desc": "Geometria 3D avanzada: ST_3DIntersection, ST_Extrude, ST_StraightSkeleton, volumenes.",
        "requires": ["postgis"],
    },
    "pgrouting": {
        "label": "pgRouting",
        "desc": "Rutas y redes: camino mas corto (Dijkstra, A*), areas de servicio, TSP.",
        "requires": ["postgis"],
    },
    "h3": {
        "label": "H3",
        "desc": "Indice hexagonal H3 de Uber: agregar puntos en celdas hexagonales.",
        "requires": [],
    },
    "h3_postgis": {
        "label": "H3 + PostGIS",
        "desc": "Puente entre H3 y PostGIS: h3_polygon_to_cells, h3_cell_to_boundary.",
        "requires": ["postgis", "h3"],
    },
}

_TRACKED = ("postgis", *ALLOWED)


def _statements(name: str, *, supabase: bool) -> list[str]:
    """SQL que instala `name` (idempotente). `name` ya validado contra ALLOWED: solo constantes."""
    if name == "postgis":
        return postgis_install_sql(supabase)
    if supabase and not ALLOWED[name].get("own_schema"):
        return ["CREATE SCHEMA IF NOT EXISTS extensions",
                f"CREATE EXTENSION IF NOT EXISTS {name} WITH SCHEMA extensions"]
    return [f"CREATE EXTENSION IF NOT EXISTS {name}"]


def check_name(name: Any) -> str:
    """Valida contra la lista cerrada; el mensaje de error dice cuales son las permitidas."""
    n = str(name or "").strip().lower()
    if n not in ALLOWED:
        raise MigrationError(
            f"la extension '{n or name}' no esta en la lista permitida. Permitidas: {', '.join(ALLOWED)}.")
    return n


def _plan(name: str, installed: dict[str, str], *, supabase: bool) -> list[str]:
    """SQL a ejecutar para `name` incluyendo los requisitos que falten, en orden."""
    sql: list[str] = []
    for dep in [*ALLOWED[name]["requires"], name]:
        if dep not in installed:
            sql.extend(_statements(dep, supabase=supabase))
    return sql


async def _snapshot(conn: asyncpg.Connection) -> tuple[dict[str, str], set[str]]:
    rows = await conn.fetch(
        "SELECT extname, extversion FROM pg_extension WHERE extname = ANY($1::text[])", list(_TRACKED))
    avail = await conn.fetch(
        "SELECT name FROM pg_available_extensions WHERE name = ANY($1::text[])", list(_TRACKED))
    return {r["extname"]: r["extversion"] for r in rows}, {r["name"] for r in avail}


async def extension_status(target: str) -> dict[str, Any]:
    """Estado de PostGIS y de cada extension de la lista cerrada en la conexion `target`. Solo lectura."""
    conn = await migrate._open_target(target)
    try:
        installed, available = await _snapshot(conn)
    finally:
        await conn.close()
    supabase = is_supabase_host(postgis.registered_conns().get(target, {}).get("host", ""))
    items = []
    for name, meta in ALLOWED.items():
        items.append({
            "name": name, "label": meta["label"], "desc": meta["desc"], "requires": list(meta["requires"]),
            "installed": name in installed, "version": installed.get(name),
            "available": name in available,
            "sql": [] if name in installed else _plan(name, installed, supabase=supabase),
        })
    return {"conn": target, "supabase": supabase, "postgis": installed.get("postgis"), "extensions": items}


async def install_extension(target: str, name: str) -> dict[str, Any]:
    """Instala `name` (y sus requisitos) en `target`. ESCRITURA: solo se llama tras el consentimiento del usuario."""
    name = check_name(name)
    supabase = is_supabase_host(postgis.registered_conns().get(target, {}).get("host", ""))
    conn = await migrate._open_target(target)
    try:
        installed, available = await _snapshot(conn)
        missing = [d for d in [*ALLOWED[name]["requires"], name] if d not in installed]
        no_server = [d for d in missing if d not in available]
        if no_server:
            raise MigrationError(
                f"el servidor de '{target}' no ofrece: {', '.join(no_server)}. Hay que instalar el paquete en el "
                "servidor PostgreSQL (en Supabase: Database > Extensions).")
        sql = _plan(name, installed, supabase=supabase)
        try:
            async with conn.transaction():          # todo o nada: un fallo a medias no deja requisitos sueltos
                for stmt in sql:
                    await conn.execute(stmt)
        except asyncpg.InsufficientPrivilegeError as exc:
            raise MigrationError(
                "el usuario de la conexion no tiene permiso para crear extensiones (hace falta superusuario o el rol "
                "que Supabase asigna a `postgres`).") from exc
        except asyncpg.PostgresError as exc:
            raise MigrationError(f"no se pudo instalar '{name}': {exc}") from exc
        after, _ = await _snapshot(conn)
    finally:
        await conn.close()
    if name not in after:
        raise MigrationError(f"'{name}' no quedo instalada en '{target}'.")
    return {"conn": target, "name": name, "version": after[name], "ya_estaba": not sql, "ejecutado": sql}


__all__ = ["ALLOWED", "check_name", "extension_status", "install_extension"]
