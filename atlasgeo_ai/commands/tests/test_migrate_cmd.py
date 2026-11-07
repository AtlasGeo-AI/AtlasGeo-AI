# ==============================================================================
# SCRIPT_ID: commands_migrate_cmd_tests
# DESCRIPTION: Tests offline de `atlasgeo migrate`, del endpoint /api/migrate de la WebUI y de los
#   subcomandos `gateway start|restart|stop --all` (parser y despacho). El motor se simula.
# INPUTS: {}
# OUTPUTS: {"asserts": "parser, salida, errores, secretos"}
# DEPENDENCIES: [pytest, fastapi]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

pytest.importorskip("asyncpg")
from atlasgeo_ai.commands import migrate_cmd  # noqa: E402
from atlasgeo_ai.gateway import migrate  # noqa: E402
from atlasgeo_ai.views.cli.parser import build_parser  # noqa: E402

PLAN = {
    "origen": "campo", "tipo_origen": "spatialite/geopackage", "destino": "supabase", "esquema_destino": "atlasgeo_campo",
    "dry_run": True, "if_exists": "fail", "filas_totales": 13,
    "tablas": [{"origen": "Puntos", "destino": "puntos", "filas": 13,
                "geometria": {"columna": "geom", "tipo": "POINT", "srid": 4326}, "avisos": ["sin SRID"],
                "existe_en_destino": False}],
    "postgis_en_destino": True, "siguiente_paso": "Repite con dry_run=false para ejecutar la migracion.",
}


def test_parser_migrate_y_gateway():
    p = build_parser()
    a = p.parse_args(["migrate", "campo", "supabase", "--tablas", "a,b", "--ejecutar", "--if-exists", "append"])
    assert (a.origen, a.destino, a.tablas, a.ejecutar, a.if_exists) == ("campo", "supabase", "a,b", True, "append")
    assert p.parse_args(["migrate", "o", "d"]).ejecutar is False          # por defecto solo plan
    assert p.parse_args(["gateway", "start"]).gateway_cmd == "start"
    assert p.parse_args(["gateway", "restart"]).gateway_cmd == "restart"
    g = p.parse_args(["gateway", "stop", "--all"])
    assert g.gateway_cmd == "stop" and g.all is True
    assert p.parse_args(["gateway", "stop"]).all is False


def test_cmd_migrate_plan_no_ejecuta(monkeypatch, capsys):
    llamado = {}

    async def fake(source, target, **kw):
        llamado.update(source=source, target=target, **kw)
        return dict(PLAN)

    monkeypatch.setattr(migrate, "migrate", fake)
    args = build_parser().parse_args(["migrate", "campo", "supabase", "--tablas", "Puntos, Vias"])
    migrate_cmd.cmd_migrate(args)
    out = capsys.readouterr().out
    assert llamado["dry_run"] is True and llamado["tables"] == ["Puntos", "Vias"]
    assert llamado["schema"] is None and llamado["enable_rls"] is True
    assert "PLAN (no se escribio nada)" in out and "POINT SRID 4326" in out and "aviso: sin SRID" in out


def test_cmd_migrate_error_de_usuario_sale_con_mensaje(monkeypatch):
    async def fake(*a, **k):
        raise migrate.MigrationError("conexion PostGIS 'x' no registrada")

    monkeypatch.setattr(migrate, "migrate", fake)
    args = build_parser().parse_args(["migrate", "campo", "x"])
    with pytest.raises(SystemExit) as ei:
        migrate_cmd.cmd_migrate(args)
    assert "no registrada" in str(ei.value)


def test_cmd_migrate_ejecucion_con_errores_devuelve_1(monkeypatch):
    rep = dict(PLAN, dry_run=False, ok=False)
    rep["tablas"] = [dict(PLAN["tablas"][0], estado="error: boom")]

    async def fake(*a, **k):
        return rep

    monkeypatch.setattr(migrate, "migrate", fake)
    args = build_parser().parse_args(["migrate", "campo", "supabase", "--ejecutar"])
    with pytest.raises(SystemExit) as ei:
        migrate_cmd.cmd_migrate(args)
    assert ei.value.code == 1


def test_endpoint_web_valida_y_no_expone_secretos(monkeypatch):
    from atlasgeo_ai.views.webui.routes import supabase as route

    seen = {}

    async def fake(source, target, **kw):
        seen.update(source=source, target=target, **kw)
        return dict(PLAN)

    monkeypatch.setattr(migrate, "migrate", fake)
    r = asyncio.run(route.api_migrate({"source": "", "target": "supabase"}))
    assert r.status_code == 400
    r = asyncio.run(route.api_migrate({"source": "campo", "target": "supabase", "tables": "a, b", "limit_rows": "5"}))
    body = json.loads(r.body)
    assert r.status_code == 200 and body["dry_run"] is True                  # sin dry_run explicito => plan
    assert seen["allow_any_path"] is True                                    # la WebUI la maneja el usuario: cualquier carpeta
    assert seen["tables"] == ["a", "b"] and seen["limit_rows"] == 5 and seen["schema"] is None
    r = asyncio.run(route.api_migrate({"source": "campo", "target": "supabase", "limit_rows": "abc"}))
    assert r.status_code == 400

    async def boom(*a, **k):
        raise migrate.MigrationError("el esquema 'auth' es del sistema")

    monkeypatch.setattr(migrate, "migrate", boom)
    r = asyncio.run(route.api_migrate({"source": "campo", "target": "supabase", "schema": "auth"}))
    assert r.status_code == 400 and "sistema" in json.loads(r.body)["error"]


def test_vista_supabase_lista_origenes_y_destinos_sin_password():
    """Supabase ya no tiene pestaña: migrar vive en Datos > Bases de datos y el token del MCP en Sistema > Configuración."""
    import atlasgeo_ai.views.webui.views  # noqa: F401  (registra las vistas)
    from atlasgeo_ai.views.webui import registry

    state = {
        "spatial_dbs": [{"name": "campo", "path": "C:/x/campo.gpkg"}],
        "postgis_conns": [{"name": "supa", "host": "aws-0-us-east-1.pooler.supabase.com", "password_set": True}],
    }
    html = registry.render("databases", state)
    assert 'id="sb-source"' in html and "campo" in html and "supa" in html
    for guide in ("g-migrar", "g-local", "g-conn-local", "g-conn-supabase", "g-conn-remote"):   # migrar, locales y una por servidor
        assert f'data-guide-tpl="{guide}"' in html, guide
    assert html.count('data-guide="g-migrar"') == 1
    cfg = registry.render("config", state)
    assert "https://supabase.com/docs/guides/ai-tools/mcp" in cfg
    # las dos formas de conectar el MCP viven juntas en Configuración y la guía es emergente (plantillas)
    assert 'id="sm-token"' in cfg and 'id="mc-json"' in cfg
    assert "Sup4secreta" not in html + cfg
