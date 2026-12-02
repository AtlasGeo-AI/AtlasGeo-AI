# ==============================================================================
# SCRIPT_ID: webui_reorganizacion_pestanas_tests
# DESCRIPTION: Reorganizacion de la WebUI (solo diseño): (1) Bases de datos = Local | Remoto, con SpatiaLite/SQLite,
#   GeoPackage y Geodatabase en Local, y PostgreSQL / Supabase / Otro servidor en Remoto; (2) la configuracion de cada
#   servicio vive en Sistema > Configuración con los MISMOS IDs que usa el JS; (3) LiDAR y Earth Engine forman el grupo
#   Teledetección; (4) ya no existe la pestaña Supabase.
# INPUTS: {}
# OUTPUTS: {"asserts": "ids, vistas, navegacion"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================
from __future__ import annotations

import asyncio
import json
import re
import sys
from collections import Counter
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

import atlasgeo_ai.views.webui.views  # noqa: E402,F401  (registra todas las vistas)
from atlasgeo_ai.views.webui import registry  # noqa: E402

STATE = {
    "spatial_dbs": [
        {"name": "campo", "path": "C:/x/campo.sqlite"},
        {"name": "base", "path": "C:/x/base.gpkg"},
        {"name": "predios", "path": "C:/x/predios.gdb"},
    ],
    "postgis_conns": [
        {"name": "supa", "host": "aws-0-us-east-1.pooler.supabase.com", "port": "5432",
         "user": "postgres.abcdefghijklmnopqrst", "dbname": "postgres", "password_set": True},
        {"name": "mi_pg", "host": "localhost", "port": "5432", "user": "postgres", "dbname": "gis", "password_set": False},
        {"name": "gcp", "host": "34.1.2.3", "port": "5432", "user": "u", "dbname": "d", "password_set": True},
    ],
}
JS = (Path(__file__).resolve().parents[1] / "static" / "js" / "app.js").read_text(encoding="utf-8")


def _ids(html: str) -> list[str]:
    return re.findall(r'\sid="([^"]+)"', html)


def _sin_duplicados(html: str) -> None:
    dup = [i for i, n in Counter(_ids(html)).items() if n > 1]
    assert not dup, f"IDs repetidos: {dup}"


def test_bases_de_datos_local_y_remoto_con_sus_tipos():
    html = registry.render("databases", STATE)
    _sin_duplicados(html)
    assert 'data-db-scope="local"' in html and 'data-db-scope="remote"' in html
    for need in ("tbl-sdb", "sdb-load", "tbl-pgs", "sb-source", "sb-target", "sb-plan", "sb-run"):
        assert f'id="{need}"' in html, need
    # UN solo boton de carga para todos los formatos (la gdb es carpeta: el chip «Geodatabase» cambia su selector)
    assert html.count("data-pick-sdb") == 1 and "data-pick-gdb" not in html and "data-pick-dbs" not in html
    for ext in (".sqlite", ".sqlite3", ".db", ".spatialite", ".gpkg", ".gdb"):
        assert ext in html, ext
    # chips de tipo: Todos + uno por formato, con su contador
    for chip in ("all", "sqlite", "gpkg", "gdb"):
        assert f'data-db-ftype="{chip}"' in html, chip
    assert re.search(r'data-db-ftype="all">Todos <small>3</small>', html)
    for preset in ("local", "supabase", "remote"):
        assert f'data-db-preset="{preset}"' in html
    # una sola lista; cada archivo lleva su tipo (el chip lo filtra) y los tres aparecen en «Todos»
    tabla = html.split('id="tbl-sdb"')[1].split("</table>")[0]
    for kind, name in (("sqlite", "campo"), ("gpkg", "base"), ("gdb", "predios")):
        assert re.search(rf'<tr data-sdbkind="{kind}"><td><b>{name}</b>', tabla), (kind, name)
    # cada conexion lleva su tipo
    for kind, name in (("supabase", "supa"), ("local", "mi_pg"), ("remote", "gcp")):
        assert re.search(rf'data-pgkind="{kind}"><td><b>{name}</b>', html), (kind, name)
    # la conexion a la base se queda aqui; el token y la config de GEE ya NO
    assert 'id="sm-token"' not in html and 'id="gee-login"' not in html


def test_configuracion_trae_cada_servicio_con_los_ids_que_usa_el_js():
    html = registry.render("config", STATE)
    _sin_duplicados(html)
    for need in ("sm-token", "sm-ref", "sm-write", "sm-save", "sm-test", "sm-clear", "sm-msg", "mc-client", "mc-json", "mc-save",
                 "gee-login", "gee-relogin", "gee-logout", "gee-status", "gee-project-row", "gee-project", "gee-save-project",
                 "gee-install-js", "gee-js-status", "gee-repo", "gee-repo-save", "gee-repo-status", "cfg-supabase", "cfg-gee",
                 "cfg-desktop", "cfg-clients", "cfg-notes"):
        assert f'id="{need}"' in html, need
    for hook in ('data-job="install-qgis-plugin"', 'data-job="install-arcgis"', 'data-kind="graphify-install"',
                 'data-kind="import-notes"', 'data-kind="set-obsidian"'):
        assert hook in html, hook
    for guide in ("g-token", "g-json"):
        assert f'data-guide-tpl="{guide}"' in html, guide


def test_las_pestanas_de_origen_ya_no_traen_su_configuracion():
    gee = registry.render("gee", STATE)
    assert 'id="gee-map"' in gee and 'id="gee-login"' not in gee and 'id="gee-conn-panel"' not in gee
    assert 'data-goto="config"' in gee
    assert "data-kind=\"set-obsidian\"" not in registry.render("system", STATE)
    assert "install-qgis-plugin" not in registry.render("system", STATE)
    assert "graphify-install" not in registry.render("graphify", STATE)


def test_ya_no_hay_pestana_supabase_y_hay_grupo_teledeteccion():
    assert "supabase" not in {v["key"] for v in registry.all_views()}
    assert "config" in {v["key"] for v in registry.all_views()}
    groups = JS.split("const NAV_GROUPS")[1].split("];")[0]
    assert "label: 'Teledetección'" in groups and "views: ['lidar', 'gee']" in groups
    assert "views: ['databases', 'biblioteca', 'workflows']" in groups and "views: ['system', 'config', 'tools', 'atlastools']" in groups
    assert "'lidar'" not in groups.split("id: 'work'")[1].split("\n")[0]


def test_remoto_una_lista_con_chips_formulario_plegable_y_guias_por_servidor():
    html = registry.render("databases", STATE)
    _sin_duplicados(html)
    # tres pestañas: la migración ya no va al final de Remoto
    for scope in ("local", "remote", "migrate"):
        assert f'data-db-scope="{scope}"' in html
    remoto = html.split('data-db-pane="remote"')[1].split('data-db-pane="migrate"')[0]
    migrar = html.split('data-db-pane="migrate"')[1]
    assert 'id="sb-source"' in migrar and 'id="sb-plan"' in migrar and 'id="sb-source"' not in remoto
    # una sola lista con chips de tipo (con contador) y una columna Tipo por fila
    for chip in ("all", "local", "supabase", "remote"):
        assert f'data-pg-filter="{chip}"' in remoto, chip
    assert re.search(r'data-pg-filter="all">Todos <small>3</small>', remoto)
    assert "<th>Tipo</th>" in remoto and 'data-show="all"' in remoto
    # el formulario es UNO solo y vive en una ventana flotante (nace cerrada) que abre el boton «+ Nueva conexión»
    assert remoto.count('data-kind="add-postgis"') == 1
    assert re.search(r'id="conn-modal"[^>]*hidden', remoto) and "data-toggle-conn" in remoto
    assert 'role="dialog"' in remoto and remoto.count("data-conn-close") >= 3      # fondo, X y Cancelar
    assert 'id="conn-form"' not in html
    # la ayuda vive SOLO en la guia: ni cuadro azul de ayuda ni textos repetidos por tipo
    assert "db-preset-hint" not in html and "Session pooler" not in remoto.split('data-guide-tpl')[0]
    # guia flotante por servidor: boton en el formulario + una plantilla por tipo
    assert 'id="conn-guide-btn"' in remoto and 'data-guide="g-conn-local"' in remoto
    for guide in ("g-conn-local", "g-conn-supabase", "g-conn-remote", "g-migrar"):
        assert f'data-guide-tpl="{guide}"' in html, guide
    supa = html.split('data-guide-tpl="g-conn-supabase"')[1].split("</template>")[0]
    assert "Connect" in supa and "Session pooler" in supa and "ID del proyecto" in supa
    # «Migrar…» en cada base: locales y servidores
    for name in ("campo", "base", "predios", "supa", "mi_pg", "gcp"):
        assert f'data-migrate-from="{name}"' in html, name
    # buscador de los selectores de la migracion
    assert 'data-select-filter="#sb-source"' in html and 'data-select-filter="#sb-target"' in html


def test_el_js_conecta_chips_formulario_guias_y_migrar_por_fila():
    assert "db-preset-hint" not in JS and "p.hint" not in JS
    for token in ("function setPgFilter", "function setConnForm", "data-pg-filter", "data-toggle-conn", "data-conn-close",
                  "data-migrate-from", "DB_GUIDE", "g-conn-supabase", "setDbScope('migrate')", "data-select-filter"):
        assert token in JS, token
    # el tipo de servidor del formulario ya NO filtra la lista (eso lo hacen los chips)
    set_kind = JS.split("function setDbKind(kind)")[1].split("// Lista de conexiones")[0]
    assert "tbl-pgs" not in set_kind


def test_local_tiene_la_misma_estructura_que_remoto():
    html = registry.render("databases", STATE)
    local = html.split('data-db-pane="local"')[1].split('data-db-pane="remote"')[0]
    # cabecera con la accion principal a la derecha, guia propia, chips + filtro, lista con scroll y cabecera fija
    assert 'db-head db-head-row' in local and 'id="sdb-load"' in local and 'data-guide="g-local"' in local
    assert 'class="db-filters"' in local and 'data-filter="#tbl-sdb"' in local
    assert 'db-scroll db-tall' in local and 'sdb-hint' not in html
    assert 'data-guide-tpl="g-local"' in html
    guia = html.split('data-guide-tpl="g-local"')[1].split("</template>")[0]
    for token in (".gpkg", ".gdb", "carpeta", "solo la desconecta"):
        assert token in guia, token
    # sin bases: mensaje vacio con la accion
    vacio = registry.render("databases", {**STATE, "spatial_dbs": []})
    assert "Aún no hay ninguna base conectada" in vacio


def test_migrar_permite_elegir_origen_y_destino_entre_archivos_y_servidores():
    html = registry.render("databases", STATE)
    _sin_duplicados(html)
    migrar = html.split('data-db-pane="migrate"')[1]
    src = migrar.split('id="sb-source"')[1].split("</select>")[0]
    dst = migrar.split('id="sb-target"')[1].split("</select>")[0]
    # origen: archivos locales y servidores, agrupados
    assert 'optgroup label="Archivos locales"' in src and 'optgroup label="Servidores PostGIS"' in src
    for name, kind in (("campo", "archivo"), ("base", "archivo"), ("predios", "archivo"), ("supa", "servidor"), ("gcp", "servidor")):
        assert f'value="{name}" data-kind="{kind}"' in src, name
    # destino: servidores, GeoPackage existentes (con su ruta) y la opcion de crear uno nuevo; sqlite/gdb NO son destino
    assert 'optgroup label="Servidores PostGIS"' in dst and 'optgroup label="GeoPackage (archivo)"' in dst
    assert re.search(r'value="base" data-kind="gpkg" data-path="C:/x/base.gpkg"', dst)
    assert 'value="campo"' not in dst and 'value="predios"' not in dst
    assert 'value="__new_gpkg__" data-kind="nuevo"' in dst
    # campos que dependen de la eleccion
    for need in ("sb-source-schema", "sb-source-schema-row", "sb-newgpkg-row", "sb-newgpkg-dir", "sb-newgpkg-name", "sb-schema-field"):
        assert f'id="{need}"' in migrar, need
    # el GeoPackage nuevo va en CUALQUIER carpeta (selector de carpetas), no en un workspace
    assert 'data-pick="#sb-newgpkg-dir"' in migrar and "sb-newgpkg-ws" not in html and "workspace" not in migrar.split("data-guide-tpl")[0].lower()


def test_el_js_de_migrar_arma_el_destino_y_el_esquema_de_origen():
    assert "'/outputs/'" not in JS and "sb-newgpkg-ws" not in JS
    for token in ("targetValue", "source_schema", "sb-newgpkg-dir", "/api/migrate/schemas", "loadSchemas", "sb-newgpkg-name",
                  "El origen y el destino son la misma base"):
        assert token in JS, token


def test_endpoint_de_esquemas_solo_para_servidores(monkeypatch):
    from atlasgeo_ai.gateway import postgis
    from atlasgeo_ai.views.webui.routes import supabase as route

    seen = {}

    async def fake_query(name, sql, params=(), limit=20):
        seen["sql"] = sql
        return {"rows": [{"s": "atlasgeo_vectores"}, {"s": "public"}], "columns": ["s"], "truncated": False}

    monkeypatch.setattr(postgis, "registered_conns", lambda: {"supa": {}})
    monkeypatch.setattr(postgis, "query", fake_query)
    ok = json.loads(asyncio.run(route.api_migrate_schemas({"source": "supa"})).body)
    assert ok["schemas"] == ["atlasgeo_vectores", "public"] and "geometry_columns" in seen["sql"]
    assert seen["sql"].lstrip().upper().startswith("SELECT")                    # solo lectura
    archivo = json.loads(asyncio.run(route.api_migrate_schemas({"source": "campo"})).body)
    assert archivo["schemas"] == []                                              # un archivo local no tiene esquemas

    async def boom(*a, **k):
        raise RuntimeError("sin PostGIS")

    monkeypatch.setattr(postgis, "query", boom)
    r = asyncio.run(route.api_migrate_schemas({"source": "supa"}))
    assert r.status_code == 400 and "sin PostGIS" in json.loads(r.body)["error"]


@pytest.mark.parametrize("host, tipo", [
    ("aws-0-us-east-1.pooler.supabase.com", "supabase"), ("db.abc.supabase.co", "supabase"),
    ("localhost", "local"), ("127.0.0.1", "local"), ("::1", "local"), ("", "local"),
    ("192.168.1.20", "local"), ("10.0.0.5", "local"),
    ("172.16.0.9", "local"), ("172.31.255.1", "local"),                                   # el rango privado llega hasta 172.31
    ("172.32.0.1", "remote"), ("8.8.8.8", "remote"), ("34.123.45.67", "remote"), ("db.miempresa.com", "remote"),
])
def test_el_tipo_de_servidor_se_deduce_del_host(host, tipo):
    from atlasgeo_ai.views.webui.views.databases import _pg_kind

    assert _pg_kind(host) == tipo


def test_aviso_de_supabase_solo_mientras_no_haya_una_conexion_de_supabase():
    sin = registry.render("databases", {**STATE, "postgis_conns": [c for c in STATE["postgis_conns"] if "supabase" not in c["host"]]})
    con = registry.render("databases", STATE)
    assert 'class="db-note"' in sin and "Sistema › Configuración es opcional" in sin
    assert 'class="db-note"' not in con                                        # ya conectó Supabase: el aviso sobra
    assert "<button" not in sin.split('class="db-note"')[1].split("</p>")[0]   # es un mensaje, no un boton


def test_las_celdas_cortas_de_las_listas_no_se_parten_en_dos_lineas():
    """Regresion: la regla `td.nw` (tipo, base, contrasena) se perdio en una edicion y los nombres salian partidos."""
    html = registry.render("databases", STATE)
    assert ".db-scroll td.nw" in html and 'class="nw"' in html
