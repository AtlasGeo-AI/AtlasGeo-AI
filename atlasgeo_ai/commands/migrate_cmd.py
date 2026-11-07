# ==============================================================================
# SCRIPT_ID: commands_migrate_cmd
# DESCRIPTION: `atlasgeo migrate <origen> <destino>`: migra una base espacial registrada (SpatiaLite/GeoPackage o
#   PostGIS) a una conexion PostGIS registrada (p. ej. un proyecto Supabase). Sin --ejecutar solo muestra el
#   plan (no escribe nada). Mismo motor que la tool `db_migrate` del gateway y la pestana Supabase de la WebUI.
# INPUTS: {"args": "argparse.Namespace"}
# OUTPUTS: {"stdout": "plan o resultado por tabla"}
# DEPENDENCIES: [atlasgeo_ai.gateway.migrate]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import asyncio
from typing import Any


def _split(value: str | None) -> list[str] | None:
    items = [x.strip() for x in (value or "").split(",") if x.strip()]
    return items or None


def _pairs(items: list[str] | None, as_list: bool) -> dict[str, Any] | None:
    out: dict[str, Any] = {}
    for it in items or []:
        table, sep, val = it.partition("=")
        if not sep or not table.strip() or not val.strip():
            raise SystemExit(f"Error: '{it}' debe tener la forma TABLA=valor")
        out[table.strip()] = _split(val) if as_list else val.strip()
    return out or None


def _print_report(rep: dict[str, Any]) -> None:
    modo = "PLAN (no se escribio nada)" if rep.get("dry_run") else "MIGRACION"
    print(f"\n  {modo}: {rep['origen']} ({rep.get('tipo_origen')}) -> {rep['destino']} / esquema {rep['esquema_destino']}")
    print(f"  tablas: {len(rep['tablas'])} · filas totales: {rep.get('filas_totales', 0)}\n")
    for t in rep["tablas"]:
        g = t.get("geometria")
        geo = f"{g['tipo']} SRID {g['srid']}" if g else "sin geometria"
        extra = ""
        if rep.get("dry_run"):
            extra = "  [ya existe en destino]" if t.get("existe_en_destino") else ""
        else:
            extra = f"  -> {t.get('estado', '?')}" + (
                f" ({t.get('filas_en_destino')} filas en destino)" if "filas_en_destino" in t else "")
        filtro = f" [filtro: {t['filtro']}]" if t.get("filtro") else ""
        print(f"  - {t['origen']} => {t['destino']}: {t['filas']} filas{filtro}, {geo}{extra}")
        for a in t.get("avisos", []):
            print(f"      aviso: {a}")
    if rep.get("dry_run"):
        print(f"\n  {rep.get('siguiente_paso', '')}")
        if rep.get("postgis_en_destino") is False:
            print("  REQUISITO: el destino aun no tiene PostGIS. Instalalo con: "
                  f"atlasgeo postgis enable {rep['destino']}   (o --instalar-postgis al ejecutar)")
    print()


def cmd_migrate(args) -> None:
    from atlasgeo_ai.gateway import migrate

    try:
        rep = asyncio.run(migrate.migrate(
            args.origen, args.destino,
            tables=_split(args.tablas),
            where=_pairs(args.donde, False),
            columns=_pairs(args.columnas, True),
            schema=args.esquema or None,
            source_schema=args.origen_esquema,
            if_exists=args.if_exists,
            dry_run=not args.ejecutar,
            confirm_replace=args.confirmar_reemplazo,
            enable_rls=not args.sin_rls,
            limit_rows=args.limite_filas,
            install_postgis=args.instalar_postgis,
            allow_any_path=True,        # lo escribe el usuario en su terminal: puede elegir cualquier carpeta
        ))
    except migrate.MigrationError as exc:
        raise SystemExit(f"Error: {exc}") from exc
    _print_report(rep)
    if not rep.get("dry_run") and not rep.get("ok", False):
        raise SystemExit(1)
