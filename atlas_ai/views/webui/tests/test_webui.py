# ==============================================================================
# SCRIPT_ID: views_webui_tests
# DESCRIPTION: Tests de la WebUI modular de AtlasAI: registro automático de
#   vistas, render de cada fragmento, estáticos (index.html/css/js) y endpoints
#   FastAPI. Sin LLM.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de registry + estaticos + server"}
# DEPENDENCIES: [pytest, views.webui]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from atlas_ai.paths import logs_dir
from atlas_ai.views.webui import registry  # noqa: E402
from atlas_ai.tools import console  # noqa: E402

STATIC = Path(__file__).resolve().parent.parent / "static"


def test_all_views_registered():
    keys = [v["key"] for v in registry.all_views()]
    for expected in ("dashboard", "skills", "mcps", "databases", "files",
                     "workspaces", "graphify", "system"):
        assert expected in keys


def test_views_render_fragments():
    state = console.state()
    for v in registry.all_views():
        html = registry.render(v["key"], state)
        assert len(html) > 50
        assert html.lstrip().startswith("<")


def test_static_files_exist():
    assert (STATIC / "index.html").exists()
    assert (STATIC / "css" / "app.css").exists()
    assert (STATIC / "js" / "app.js").exists()
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert "/static/css/app.css" in html
    assert "/static/js/app.js" in html


def test_server_endpoints():
    from fastapi.testclient import TestClient

    from atlas_ai.views.webui import server

    client = TestClient(server.app)
    r = client.get("/")
    assert r.status_code == 200
    assert b"AtlasAI" in r.content
    assert client.get("/api/state").status_code == 200
    r = client.get("/api/view/dashboard")
    assert r.status_code == 200 and "kpi" in r.json()["html"]
    assert client.get("/api/view/nonexistent").status_code == 404
    assert client.post("/api/action", json={"kind": "nope"}).status_code == 400
    # /api/views incluye iconos SVG y /api/search responde 200
    assert client.get("/api/views").status_code == 200
    r = client.get("/api/search?q=.py")
    assert r.status_code == 200 and "files" in r.json()
    # /api/open rechaza rutas fuera de workspaces/repo
    r = client.post("/api/open", json={"path": "C:/Windows/System32/notepad.exe"})
    assert r.status_code in (403, 404)


def test_workspaces_registry_not_in_config():
    """El registro de workspaces vive en ~/.atlasai/workspace/workspaces.json,
    NO dentro de atlas_config.json (que guarda solo configuracion del sistema)."""
    import json

    from atlas_ai.paths import user_home
    from atlas_ai.tools import config_store
    from atlas_ai.tools.config_store import AtlasConfig

    config = AtlasConfig()
    # El registro es un archivo propio (workspaces.json); el conftest lo aísla del perfil real, así que aquí se escribe
    # uno de prueba en lugar de depender de que exista en ~/.atlasai (que en un perfil recién creado no está).
    assert config_store.WORKSPACES_PATH.name == "workspaces.json"
    config_store.WORKSPACES_PATH.write_text(json.dumps({"workspaces": {}}), encoding="utf-8")
    config.list_workspaces()
    reg = json.loads(config_store.WORKSPACES_PATH.read_text(encoding="utf-8"))
    assert "workspaces" in reg
    # atlas_config.json no debe contener la clave workspaces.
    cfg_path = user_home() / "atlas_config.json"
    if cfg_path.exists():
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        assert "workspaces" not in cfg


def test_dir_browser_endpoints():
    from fastapi.testclient import TestClient

    from atlas_ai.views.webui import server

    client = TestClient(server.app)
    # Sin path: arranca en el home del usuario y devuelve subdirectorios.
    r = client.get("/api/dirs")
    assert r.status_code == 200
    d = r.json()
    assert "path" in d and "dirs" in d and "parent" in d
    assert Path(d["path"]).is_dir()
    # path absoluto valido
    r = client.get("/api/dirs", params={"path": d["path"]})
    assert r.status_code == 200
    assert r.json()["path"] == d["path"]
    # path inexistente -> 404
    r = client.get("/api/dirs", params={"path": "Z:/no/existe/atlas_xyz"})
    assert r.status_code == 404
    # mkdir crea una carpeta dentro de una base valida
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        r = client.post("/api/dirs/mkdir", json={"path": tmp, "name": "sub_nueva"})
        assert r.status_code == 200
        created = r.json()
        assert created["created"] is True
        assert Path(created["path"]).is_dir()
    # nombre invalido -> 400
    r = client.post("/api/dirs/mkdir", json={"path": d["path"], "name": "a/b"})
    assert r.status_code == 400


def test_pick_dir_native_dialog(monkeypatch):
    """El diálogo nativo de selección de carpeta usa Windows/macOS siempre, o
    zenity/kdialog en Linux; si ninguno está disponible responde 501 (el
    cliente cae al navegador web de /api/dirs). En Windows se omite porque
    abriría el diálogo real y bloquearía la suite."""
    if os.name == "nt":
        import pytest

        pytest.skip("en Windows abriría el diálogo nativo real")

    from fastapi.testclient import TestClient

    from atlas_ai.views.webui import server

    monkeypatch.setattr(server.shutil, "which", lambda _name: None)
    client = TestClient(server.app)
    r = client.post("/api/pick-dir", json={"title": "test"})
    if sys.platform == "darwin":
        return  # macOS siempre tiene osascript, no aplica el 501.
    assert r.status_code == 501
    assert r.json()["error"] == "unsupported"


def test_projects_single_registry_no_dup_files(monkeypatch, tmp_path):
    """Al registrar un proyecto NO se crea ~/.atlasai/projects.json ni
    .atlas/atlas.json: el estado vive solo en workspaces.json."""
    import json

    from atlas_ai.tools import config_store, projects, resources

    ws_reg = tmp_path / "perfil" / "workspace" / "workspaces.json"
    monkeypatch.setattr(config_store, "WORKSPACES_PATH", ws_reg)
    legacy = tmp_path / "perfil" / "projects.json"
    monkeypatch.setattr(projects, "LEGACY_PROJECTS_JSON", legacy)

    project_dir = tmp_path / "catastro_pasco"
    project_dir.mkdir()
    (project_dir / "predios.shp").write_text("x", encoding="utf-8")
    (project_dir / "ndvi.tif").write_text("x", encoding="utf-8")

    rep = resources.add_workspace("catastro_pasco", str(project_dir))
    assert rep.get("estado") != "no_encontrado"

    at = project_dir / ".atlas"
    assert (at / "ATLAS.md").is_file(), "debe existir el mapa legible"
    assert (at / "catalog.json").is_file(), "debe existir el catálogo portable"
    assert not (at / "atlas.json").exists(), "atlas.json ya no debe generarse"

    assert ws_reg.is_file(), "el registro único debe existir"
    reg = json.loads(ws_reg.read_text(encoding="utf-8"))
    assert "catastro_pasco" in reg["workspaces"]
    assert reg["workspaces"]["catastro_pasco"]["counts"]["vectores"] == 1
    assert not legacy.exists(), "projects.json no debe crearse"


def test_projects_legacy_projects_json_migrated(monkeypatch, tmp_path):
    """Si existía ~/.atlasai/projects.json (versión duplicada), se fusiona una
    sola vez en workspaces.json y el archivo se elimina."""
    import json

    from atlas_ai.tools import config_store, projects

    ws_reg = tmp_path / "perfil" / "workspace" / "workspaces.json"
    monkeypatch.setattr(config_store, "WORKSPACES_PATH", ws_reg)
    legacy = tmp_path / "perfil" / "projects.json"
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_text(json.dumps({"projects": {
        "viejo_catastro": {
            "path": str(tmp_path / "otra_ruta"),
            "scanned_at": "2025-12-01T00:00:00",
            "counts": {"scripts": 3, "rasters": 2},
        }
    }}), encoding="utf-8")
    monkeypatch.setattr(projects, "LEGACY_PROJECTS_JSON", legacy)

    plist = projects.list()
    assert any(p["name"] == "viejo_catastro" for p in plist)
    reg = json.loads(ws_reg.read_text(encoding="utf-8"))
    assert "viejo_catastro" in reg["workspaces"]
    assert reg["workspaces"]["viejo_catastro"]["counts"]["scripts"] == 3
    assert not legacy.exists(), "projects.json debe eliminarse tras la migración"


def test_active_workspace_config_store(monkeypatch, tmp_path):
    """Los workspaces activos se guardan en workspaces.json (pueden ser varios)."""
    from atlas_ai.tools import config_store
    from atlas_ai.tools.config_store import AtlasConfig

    ws_reg = tmp_path / "perfil" / "workspace" / "workspaces.json"
    ws_reg.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(config_store, "WORKSPACES_PATH", ws_reg)
    cfg = AtlasConfig()
    cfg.register_workspace("alpha", path=str(tmp_path), slug="alpha", counts={})
    cfg.register_workspace("beta", path=str(tmp_path), slug="beta", counts={})
    cfg.register_workspace("gamma", path=str(tmp_path), slug="gamma", counts={})

    # VARIOS activos a la vez
    assert cfg.get_active_workspaces() == []
    assert cfg.set_active_workspaces(["alpha", "beta"])["ok"] is True
    assert cfg.get_active_workspaces() == ["alpha", "beta"]
    ws = cfg.list_workspaces()
    assert ws["alpha"]["active"] is True and ws["beta"]["active"] is True
    assert ws["gamma"]["active"] is False
    # Compat single: set_active_workspace(x) deja SOLO x (el método get devuelve el 1º)
    assert cfg.set_active_workspace("gamma") is True
    assert cfg.get_active_workspaces() == ["gamma"]
    assert cfg.get_active_workspace() == "gamma"
    # Quitar UNO de la lista sin tocar el resto
    cfg.set_active_workspaces(["gamma", "alpha"])
    assert cfg.set_active_workspaces(["gamma"])["ok"] is True
    assert cfg.get_active_workspaces() == ["gamma"]
    # Inexistentes -> ok False con la lista 'missing'
    res = cfg.set_active_workspaces(["gamma", "zz_nope"])
    assert res["ok"] is False and res["missing"] == ["zz_nope"]
    # Desactivar todos (compat '')
    assert cfg.set_active_workspace("") is True
    assert cfg.get_active_workspaces() == []
    # Eliminar un activo lo saca de la lista
    cfg.set_active_workspaces(["alpha", "beta"])
    cfg.unregister_workspace("alpha")
    assert cfg.get_active_workspaces() == ["beta"]


def test_workspace_tools_use_active(monkeypatch, tmp_path):
    """workspace_catalog sin 'workspace' usa el FOCO y workspace_list marca los activos."""
    import asyncio
    import json

    from atlas_ai.gateway import local_tools, workspace as gw_ws
    from atlas_ai.tools import config_store

    ws_reg = tmp_path / "perfil" / "workspace" / "workspaces.json"
    ws_reg.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(config_store, "WORKSPACES_PATH", ws_reg)

    proj = tmp_path / "proyecto_uno"
    proj.mkdir()
    (proj / "dato.shp").write_text("x", encoding="utf-8")
    gw_ws.add_workspace("proyecto_uno", str(proj))
    gw_ws.set_active_workspaces(["proyecto_uno"])

    res = asyncio.run(local_tools._handle_workspace_catalog({}))
    payload = json.loads(res["content"][0]["text"])
    assert payload["workspace"] == "proyecto_uno"
    assert payload["catalogo"]["vectores"]["total"] == 1

    res = asyncio.run(local_tools._handle_workspace_list({}))
    payload = json.loads(res["content"][0]["text"])
    assert payload["foco"] == "proyecto_uno"
    assert payload["workspaces_activos"] == ["proyecto_uno"]
    assert payload["workspaces"]["proyecto_uno"]["activo"] is True


def test_add_spatial_dbs_handler(monkeypatch, tmp_path):
    """Registra VARIAS BDs espaciales en un solo job (nombre = stem del archivo)."""
    import asyncio

    from atlas_ai.tools import config_store
    from atlas_ai.tools.config_store import AtlasConfig

    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlas_config.json")
    dbs = tmp_path / "dbs"
    dbs.mkdir()
    (dbs / "catastro.gpkg").write_text("x", encoding="utf-8")
    (dbs / "predios.sqlite").write_text("x", encoding="utf-8")

    job = console.Job("add-spatial-dbs", "Cargar BDs")
    asyncio.run(console.h_add_spatial_dbs(job, {"files": [
        str(dbs / "catastro.gpkg"), str(dbs / "predios.sqlite"), str(dbs / "noexiste.db"),
    ]}))

    names = set(AtlasConfig().list_spatial_dbs())
    assert {"catastro", "predios"} <= names
    assert "noexiste" not in names
    assert any("noencontrada" in ln["text"] or "no_encontrada" in ln["text"] or "no encontrada" in ln["text"] for ln in job.lines)


def test_parse_pgpass_and_ini():
    from atlas_ai.views.webui import server

    res = server._parse_pgpass("localhost:5432:postgres:admin:secreto\n# comentario\n")
    assert res == {"host": "localhost", "port": "5432", "dbname": "postgres",
                   "user": "admin", "password": "secreto"}
    # Wildcards (*) se sustituyen por defaults
    res = server._parse_pgpass("*:*:*:geo:*")
    assert res["host"] == "localhost" and res["port"] == "5432"
    assert res["dbname"] == "postgres" and res["user"] == "geo"

    res = server._parse_ini_conn("[connection]\nhost=192.168.1.5\nport=5433\n"
                                 "dbname=sig\nuser=admin\npassword=xyz\n")
    assert res == {"host": "192.168.1.5", "port": "5433", "dbname": "sig",
                   "user": "admin", "password": "xyz"}
    # clave=valor sueltos
    res = server._parse_kv_conn("host=localhost\nport=5432\ndbname=geo\nuser=postgres\npassword=clave")
    assert res == {"host": "localhost", "port": "5432", "dbname": "geo",
                   "user": "postgres", "password": "clave"}


def test_parse_conn_endpoint(tmp_path):
    from fastapi.testclient import TestClient

    from atlas_ai.views.webui import server

    f = tmp_path / "pgpass.conf"
    f.write_text("localhost:5432:geo:admin:clave\n", encoding="utf-8")
    client = TestClient(server.app)
    r = client.post("/api/parse-conn", json={"path": str(f)})
    assert r.status_code == 200
    d = r.json()
    assert d["kind"] == "pgpass"
    assert d["fields"]["dbname"] == "geo" and d["fields"]["user"] == "admin"
    r2 = client.post("/api/parse-conn", json={"path": str(tmp_path / "no-existe.pgpass")})
    assert r2.status_code == 404


def test_job_emit_writes_system_log(monkeypatch, tmp_path):
    """Cada línea del job se persiste en ~/.atlasai/logs/system.log (consola en vivo)."""
    monkeypatch.setenv("ATLAS_AI_HOME", str(tmp_path / "perfil"))
    job = console.Job("test-x", "X")
    job.emit("ok", "mensaje_de_prueba")
    logp = logs_dir() / "system.log"
    assert logp.exists()
    content = logp.read_text(encoding="utf-8")
    assert "mensaje_de_prueba" in content
    assert "[ok]" in content


def test_logs_endpoint_tail(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS_AI_HOME", str(tmp_path / "perfil"))
    from fastapi.testclient import TestClient

    from atlas_ai.views.webui import server

    logp = logs_dir() / "system.log"
    logp.parent.mkdir(parents=True, exist_ok=True)
    logp.write_text("[12:00:00] [ok] linea uno\n[12:00:01] [err] linea dos\n", encoding="utf-8")
    client = TestClient(server.app)
    body = client.get("/api/logs?lines=5").json()
    texts = [x["text"] for x in body["lines"]]
    assert "linea uno" in texts and "linea dos" in texts
    one = next(x for x in body["lines"] if x["text"] == "linea uno")
    assert one["level"] == "ok" and one["src"] == "system"


def test_logs_parse_python_and_mcp_levels(tmp_path):
    """La consola unifica los logs python (gateway/MCPs) y los de jobs (system),
    etiquetando el nivel y el origen de cada línea."""
    from atlas_ai.views.webui import server

    row = server._parse_log_line(
        "gateway", "2026-08-14 01:54:16 - atlas.supervisor - INFO - [gateway] 'qgis' up (pid=123)")
    assert row["level"] == "mcp" and row["src"] == "gateway"
    assert "'qgis' up" in row["text"]

    row = server._parse_log_line(
        "qgis", "2026-08-14 02:00:00 - QgisMCPServer - ERROR - fallo al procesar")
    assert row["level"] == "err" and row["src"] == "qgis"

    row = server._parse_log_line(
        "postgis", "2026-08-14 02:00:01 - postgis-mcp - WARNING - consulta lenta")
    assert row["level"] == "warn"

    row = server._parse_log_line("system", "[12:00:00] [sys] mensaje de info")
    assert row["level"] == "info" and row["src"] == "system"


def test_views_include_filters_and_edit_buttons():
    """Las vistas CRUD exponen input[data-filter] y template[data-edit-tpl]."""
    from atlas_ai.tools import console

    state = console.state()
    for key, table in (("workspaces", "tbl-workspaces"), ("skills", "tbl-skills"),
                       ("mcps", "tbl-mcps"), ("databases", "tbl-sdbs")):
        html = registry.render(key, state)
        assert f'data-filter="#{table}"' in html
    # Databases también tiene el filtro de PostGIS
    assert 'data-filter="#tbl-pgs"' in registry.render("databases", state)
    for key, tpl in (("workspaces", "edit-workspace"), ("databases", "edit-spatial-db"),
                     ("databases", "edit-postgis")):
        html = registry.render(key, state)
        assert f'data-edit-tpl="{tpl}"' in html
    # Skills y MCPs NO exponen botón/plantilla de edición
    for key in ("skills", "mcps"):
        html = registry.render(key, state)
        assert "data-edit-tpl=" not in html
        assert 'data-edit="' not in html


def test_rename_workspace_config_store(monkeypatch, tmp_path):
    from atlas_ai.tools import config_store
    from atlas_ai.tools.config_store import AtlasConfig

    ws_reg = tmp_path / "perfil" / "workspace" / "workspaces.json"
    ws_reg.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(config_store, "WORKSPACES_PATH", ws_reg)
    cfg = AtlasConfig()
    cfg.register_workspace("alpha", path=str(tmp_path), slug="alpha", counts={})
    cfg.set_active_workspaces(["alpha"])

    assert cfg.rename_workspace("alpha", "beta") is True
    ws = cfg.list_workspaces()
    assert "alpha" not in ws and "beta" in ws
    assert cfg.get_active_workspaces() == ["beta"]
    # Renombrar a un nombre en uso falla
    cfg.register_workspace("gamma", path=str(tmp_path), slug="gamma", counts={})
    assert cfg.rename_workspace("beta", "gamma") is False


def test_edit_mcp_and_skill_handlers(monkeypatch, tmp_path):
    import asyncio

    from atlas_ai.tools import config_store
    from atlas_ai.tools.config_store import AtlasConfig

    cfg_path = tmp_path / "perfil" / "atlas_config.json"
    monkeypatch.setattr(config_store, "CONFIG_PATH", cfg_path)
    cfg = AtlasConfig()
    cfg.register_mcp("qgis", source="local", path=str(tmp_path), entry="main.py", active=True)
    cfg.register_skill("gis_ml", path=str(tmp_path), active=True)

    job = console.Job("edit-mcp", "Editar MCP")
    asyncio.run(console.h_edit_mcp(job, {"name": "qgis", "new_name": "qgis2", "entry": "server.py"}))
    mcps = cfg.list_mcps()
    assert "qgis2" in mcps and mcps["qgis2"]["entry"] == "server.py"

    job = console.Job("edit-skill", "Editar skill")
    asyncio.run(console.h_edit_skill(job, {"name": "gis_ml", "active": "0"}))
    assert cfg.list_skills()["gis_ml"]["active"] is False


def test_edit_spatial_db_and_postgis_handlers(monkeypatch, tmp_path):
    import asyncio

    db = tmp_path / "catastro.gpkg"
    db.write_text("x", encoding="utf-8")
    from atlas_ai.tools import config_store
    from atlas_ai.tools.config_store import AtlasConfig

    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlas_config.json")
    cfg = AtlasConfig()
    cfg.add_spatial_db("catastro", path=str(db))
    cfg.add_postgis_conn("geo", host="192.168.1.5", port=5432,
                         user="admin", password="x", dbname="sig")

    job = console.Job("edit-spatial-db", "Editar BD")
    asyncio.run(console.h_edit_spatial_db(job, {"name": "catastro", "path": str(db)}))
    job = console.Job("edit-postgis", "Editar PostGIS")
    asyncio.run(console.h_edit_postgis(job, {
        "name": "geo", "new_name": "geo_prod", "host": "10.0.0.1", "port": "5433",
    }))
    conns = cfg.list_postgis_conns()
    assert "geo_prod" in conns
    assert conns["geo_prod"]["host"] == "10.0.0.1"
    assert conns["geo_prod"]["port"] == 5433


def test_rename_delete_file_handlers(monkeypatch, tmp_path):
    import asyncio

    monkeypatch.setenv("ATLAS_AI_HOME", str(tmp_path / "perfil"))
    from atlas_ai.gateway import workspace as gw_ws

    proj = tmp_path / "ws_archivos"
    proj.mkdir()
    (proj / "ndvi.tif").write_text("x", encoding="utf-8")
    gw_ws.add_workspace("ws_archivos", str(proj))

    src = proj / "ndvi.tif"
    job = console.Job("rename-file", "Renombrar")
    asyncio.run(console.h_rename_file(job, {"path": str(src), "new_name": "ndvi2.tif"}))
    assert (proj / "ndvi2.tif").exists()

    job = console.Job("delete-file", "Eliminar")
    asyncio.run(console.h_delete_file(job, {"path": str(proj / "ndvi2.tif")}))
    assert not (proj / "ndvi2.tif").exists()
    from atlas_ai.paths import user_home
    assert (user_home() / "trash" / "ndvi2.tif").exists()

    # Fuera de workspaces -> error
    out = tmp_path / "fuera.txt"
    out.write_text("x", encoding="utf-8")
    job = console.Job("rename-file", "Renombrar")
    try:
        asyncio.run(console.h_rename_file(job, {"path": str(out), "new_name": "x.txt"}))
        assert False, "debió fallar (fuera de workspace)"
    except SystemExit:
        pass

def test_pick_port_salta_al_siguiente_libre():
    import socket

    from atlas_ai.views.webui import server

    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen(1)
        taken = busy.getsockname()[1]
        chosen = server.pick_port("127.0.0.1", taken)
        assert chosen != taken and chosen > taken


def test_estaticos_se_revalidan_siempre():
    from fastapi.testclient import TestClient

    from atlas_ai.views.webui import server

    r = TestClient(server.app).get("/static/js/app.js")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"


# ---- Seguridad local (Host / Origin) ---------------------------------------
def test_security_check_request_unit():
    from atlas_ai.views.webui.security import check_request

    assert check_request("127.0.0.1:8787", "GET") is None
    assert check_request("localhost:8787", "POST", origin="http://localhost:8787") is None
    assert check_request("[::1]:8787", "GET") is None
    assert "Host" in check_request("evil.example.com", "GET")             # DNS rebinding
    assert "Host" in check_request("127.0.0.1.evil.com:8787", "GET")
    assert "Origin" in check_request("127.0.0.1:8787", "POST", origin="https://evil.example.com")
    assert "cross-site" in check_request("127.0.0.1:8787", "POST", sec_fetch_site="cross-site")
    assert check_request("127.0.0.1:8787", "POST") is None                 # curl/CLI sin Origin


def test_server_rechaza_host_y_origin_ajenos():
    from fastapi.testclient import TestClient

    from atlas_ai.views.webui.server import app

    c = TestClient(app)
    assert c.get("/api/views").status_code == 200
    assert c.get("/api/views", headers={"host": "evil.example.com"}).status_code == 403
    r = c.post("/api/action", json={"kind": "x"}, headers={"origin": "https://evil.example.com"})
    assert r.status_code == 403


def test_dashboard_ofrece_perfil_de_mcps_y_ya_no_duplica_acciones(monkeypatch):
    from atlas_ai.views.webui.views import dashboard

    monkeypatch.setattr(dashboard, "gateway_activity",
                        lambda: {"backends": {"qgis": {"status": "up"}, "envi": {"status": "down"}}})
    html = registry.render("dashboard", {"use_mcps": ["qgis"], "skills": [], "mcps": []})
    assert 'data-kind="use-mcps"' in html and 'value="qgis" checked' in html
    assert 'value="envi"' in html and 'value="envi" checked' not in html      # solo qgis activo
    assert "graphify-update" not in html and "install-deps" not in html        # sin acciones repetidas
    assert "Proyectos" not in html


def test_gateway_activity_incluye_uso(monkeypatch, tmp_path):
    from atlas_ai.tools import gateway_activity as ga

    monkeypatch.setattr(ga, "read_events", lambda: [])
    monkeypatch.setattr(ga, "read_tool_usage", lambda: [{"tool": "ping", "server": "qgis", "calls": 3}])
    monkeypatch.setattr(ga, "_from_log", lambda n=1000: {"backends": {}, "activity": []})
    assert ga.gateway_activity()["usage"][0]["tool"] == "ping"


def test_dashboard_muestra_el_plantel_de_expertos(monkeypatch):
    from atlas_ai.views.webui.views import dashboard

    monkeypatch.setattr(dashboard, "gateway_activity", lambda: {"backends": {}})
    html = registry.render("dashboard", {"skills": [], "mcps": []})
    assert "Agentes expertos" in html
    for eid in ("atlas-lidar", "atlas-teledeteccion", "atlas-sig", "atlas-datos", "atlas-fotogrametria"):
        assert eid in html


# ---- Documentos -> Markdown (MarkItDown, sin LLM) ------------------------------
def _client():
    from fastapi.testclient import TestClient

    from atlas_ai.views.webui.server import app

    return TestClient(app)


def test_documentos_se_convierten_a_markdown_sin_workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS_AI_HOME", str(tmp_path / "home"))
    client = _client()
    files = [
        ("files", ("tabla.csv", b"zona,area\nA,10\nB,20\n", "text/csv")),
        ("files", ("nota.html", b"<h1>Norma</h1><p>Texto de la norma.</p>", "text/html")),
        ("files", ("virus.exe", b"MZ", "application/octet-stream")),
    ]
    r = client.post("/api/documents/upload", files=files, data={"modo": "convertir"})
    assert r.status_code == 200
    res = {x["file"]: x for x in r.json()["results"]}
    assert res["tabla.csv"]["ok"] and res["tabla.csv"]["path"].endswith(".md")
    assert "zona" in res["tabla.csv"]["preview"]
    assert res["nota.html"]["ok"] and res["nota.html"]["tokens_aprox"] >= 1
    assert not res["virus.exe"]["ok"]                              # formato no soportado
    listed = client.get("/api/documents").json()["documents"]
    assert {d["filename"] for d in listed} >= {"tabla.md", "nota.md"}
    assert client.get("/api/documents/tabla.md").status_code == 200
    assert client.get("/api/documents/..%2Fsecreto.md").status_code in (404, 400)


def test_documentos_xlsx_y_docx_tienen_extras_de_markitdown(tmp_path):
    """Sin los extras [xlsx,docx,pptx,pdf] MarkItDown falla con MissingDependencyException."""
    import openpyxl

    from atlas_ai.tools.ingest import convert_to_markdown

    wb = openpyxl.Workbook()
    wb.active.append(["capa", "ha"])
    wb.active.append(["bosque", 12])
    x = tmp_path / "datos.xlsx"
    wb.save(x)
    r = convert_to_markdown(x, tmp_path / "out")
    assert "bosque" in Path(r["path"]).read_text(encoding="utf-8")
    import importlib

    for mod in ("mammoth", "pptx", "pdfminer"):
        importlib.import_module(mod)


def test_vista_documentos_registrada():
    assert "documents" in [v["key"] for v in registry.all_views()]


def test_documentos_modo_destilar_va_al_cerebro_de_aprendizaje(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS_AI_HOME", str(tmp_path / "home"))
    html = (
        "<h1>Norma</h1><h2>Agradecimientos</h2><p>Gracias a todos los que colaboraron en este documento.</p>"
        "<h2>Requisitos</h2><p>El error máximo permitido en la posición horizontal es de 0.5 m en todo el proyecto.</p>"
    ).encode("utf-8")
    r = _client().post("/api/documents/upload", files=[("files", ("norma.html", html, "text/html"))],
                       data={"modo": "destilar", "foco": "error posicion"})
    assert r.status_code == 200
    res = r.json()["results"][0]
    assert res["ok"] and res["destino"] == "destilado" and res["layer"] == "learning"
    assert "0.5 m" in res["preview"] and "Gracias a todos" not in res["preview"]
