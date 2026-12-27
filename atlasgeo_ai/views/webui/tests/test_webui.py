"""Tests de la WebUI modular de AtlasGeo AI: registro automático de vistas, render de cada fragmento, estáticos
(index.html/css/js) y endpoints FastAPI. Sin LLM."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from atlasgeo_ai.core import log_view
from atlasgeo_ai.paths import logs_dir
from atlasgeo_ai.views.webui import jobs, registry
from atlasgeo_ai.views.webui.routes import connections

STATIC = Path(__file__).resolve().parent.parent / "static"


def test_inicio_webui_no_muestra_diagnostico_de_instalacion(monkeypatch, capsys):
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    import uvicorn

    from atlasgeo_ai.core import logs
    from atlasgeo_ai.views.webui import server

    monkeypatch.setattr(logs, "setup_process_logging", lambda *args, **kwargs: None)
    monkeypatch.setattr(server, "threading", SimpleNamespace(Thread=MagicMock()))
    monkeypatch.setattr(server, "pick_port", lambda host, port: port)
    monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: None)
    server.run_server()
    output = capsys.readouterr().out
    assert "AtlasGeo AI UI en " in output
    assert "Código servido desde" not in output
    assert "--editable" not in output


def test_all_views_registered():
    keys = [v["key"] for v in registry.all_views()]
    for expected in ("dashboard", "skills", "databases", "files",
                     "workspaces", "system"):
        assert expected in keys
    assert "graphify" not in keys


def test_views_render_fragments():
    state = jobs.state()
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

    from atlasgeo_ai.views.webui import server

    client = TestClient(server.app)
    r = client.get("/")
    assert r.status_code == 200
    assert b"AtlasGeo AI" in r.content
    assert client.get("/api/state").status_code == 200
    r = client.get("/api/view/dashboard")
    assert r.status_code == 200 and "kpi" in r.json()["html"]
    assert client.get("/api/view/nonexistent").status_code == 404
    assert client.post("/api/action", json={"kind": "nope"}).status_code == 400
    # /api/views incluye iconos SVG y /api/search responde 200
    assert client.get("/api/views").status_code == 200
    r = client.get("/api/search?q=.py")
    assert r.status_code == 200 and "files" in r.json()
    # /api/open rechaza rutas fuera de workspaces
    r = client.post("/api/open", json={"path": "C:/Windows/System32/notepad.exe"})
    assert r.status_code in (403, 404)
    # el cwd (repo) ya NO cuenta como zona permitida
    r = client.post("/api/open", json={"path": str(Path(__file__).resolve())})
    assert r.status_code == 403


def test_workspaces_registry_not_in_config():
    """El registro de workspaces vive en ~/.atlasgeo/workspace/workspaces.json,
    NO dentro de atlasgeo_config.json (que guarda solo configuracion del sistema)."""
    import json

    from atlasgeo_ai.core import config_store
    from atlasgeo_ai.core.config_store import AtlasConfig
    from atlasgeo_ai.paths import user_home

    config = AtlasConfig()
    # El registro es un archivo propio (workspaces.json); el conftest lo aísla del perfil real, así que aquí se escribe
    # uno de prueba en lugar de depender de que exista en ~/.atlasgeo (que en un perfil recién creado no está).
    assert config_store.WORKSPACES_PATH.name == "workspaces.json"
    config_store.WORKSPACES_PATH.write_text(json.dumps({"workspaces": {}}), encoding="utf-8")
    config.list_workspaces()
    reg = json.loads(config_store.WORKSPACES_PATH.read_text(encoding="utf-8"))
    assert "workspaces" in reg
    # atlasgeo_config.json no debe contener la clave workspaces.
    cfg_path = user_home() / "atlasgeo_config.json"
    if cfg_path.exists():
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        assert "workspaces" not in cfg


def test_dir_browser_endpoints():
    from fastapi.testclient import TestClient

    from atlasgeo_ai.views.webui import server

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
    r = client.get("/api/dirs", params={"path": "Z:/no/existe/atlasgeo_xyz"})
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

    from atlasgeo_ai.views.webui import server

    monkeypatch.setattr(shutil, "which", lambda _name: None)
    client = TestClient(server.app)
    r = client.post("/api/pick-dir", json={"title": "test"})
    if sys.platform == "darwin":
        return  # macOS siempre tiene osascript, no aplica el 501.
    assert r.status_code == 501
    assert r.json()["error"] == "unsupported"


def test_projects_single_registry_no_dup_files(monkeypatch, tmp_path):
    """Al registrar un proyecto NO se crea .atlasgeo/atlasgeo.json: el estado vive solo en workspaces.json."""
    import json

    from atlasgeo_ai.core import config_store
    from atlasgeo_ai.tools import resources

    ws_reg = tmp_path / "perfil" / "workspace" / "workspaces.json"
    monkeypatch.setattr(config_store, "WORKSPACES_PATH", ws_reg)
    project_dir = tmp_path / "catastro_pasco"
    project_dir.mkdir()
    (project_dir / "predios.shp").write_text("x", encoding="utf-8")
    (project_dir / "ndvi.tif").write_text("x", encoding="utf-8")

    rep = resources.add_workspace("catastro_pasco", str(project_dir))
    assert rep.get("estado") != "no_encontrado"

    at = project_dir / ".atlasgeo"
    assert (at / "ATLASGEO.md").is_file(), "debe existir el mapa legible"
    assert (at / "catalog.json").is_file(), "debe existir el catálogo portable"
    assert not (at / "atlasgeo.json").exists(), "atlasgeo.json ya no debe generarse"

    assert ws_reg.is_file(), "el registro único debe existir"
    reg = json.loads(ws_reg.read_text(encoding="utf-8"))
    assert "catastro_pasco" in reg["workspaces"]
    assert reg["workspaces"]["catastro_pasco"]["counts"]["vectores"] == 1


def test_active_workspace_config_store(monkeypatch, tmp_path):
    """Los workspaces activos se guardan en workspaces.json (pueden ser varios)."""
    from atlasgeo_ai.core import config_store
    from atlasgeo_ai.core.config_store import AtlasConfig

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

    from atlasgeo_ai.core import config_store
    from atlasgeo_ai.gateway import local_tools
    from atlasgeo_ai.workspaces import workspace as gw_ws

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

    from atlasgeo_ai.core import config_store
    from atlasgeo_ai.core.config_store import AtlasConfig

    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlasgeo_config.json")
    dbs = tmp_path / "dbs"
    dbs.mkdir()
    import sqlite3
    for nombre in ("catastro.gpkg", "predios.sqlite"):
        con = sqlite3.connect(dbs / nombre)
        con.execute("CREATE TABLE t (id INTEGER)")
        con.commit()
        con.close()

    job = jobs.Job("add-spatial-dbs", "Cargar BDs")
    asyncio.run(jobs.h_add_spatial_dbs(job, {"files": [
        str(dbs / "catastro.gpkg"), str(dbs / "predios.sqlite"), str(dbs / "noexiste.db"),
    ]}))

    names = set(AtlasConfig().list_spatial_dbs())
    assert {"catastro", "predios"} <= names
    assert "noexiste" not in names
    assert any("noencontrada" in ln["text"] or "no_encontrada" in ln["text"] or "no encontrada" in ln["text"] for ln in job.lines)


def test_parse_pgpass_and_ini():
    res = connections._parse_pgpass("localhost:5432:postgres:admin:secreto\n# comentario\n")
    assert res == {"host": "localhost", "port": "5432", "dbname": "postgres",
                   "user": "admin", "password": "secreto"}
    # Wildcards (*) se sustituyen por defaults
    res = connections._parse_pgpass("*:*:*:geo:*")
    assert res["host"] == "localhost" and res["port"] == "5432"
    assert res["dbname"] == "postgres" and res["user"] == "geo"

    res = connections._parse_ini_conn("[connection]\nhost=192.168.1.5\nport=5433\n"
                                 "dbname=sig\nuser=admin\npassword=xyz\n")
    assert res == {"host": "192.168.1.5", "port": "5433", "dbname": "sig",
                   "user": "admin", "password": "xyz"}
    # clave=valor sueltos
    res = connections._parse_kv_conn("host=localhost\nport=5432\ndbname=geo\nuser=postgres\npassword=clave")
    assert res == {"host": "localhost", "port": "5432", "dbname": "geo",
                   "user": "postgres", "password": "clave"}


def test_parse_conn_endpoint(tmp_path):
    from fastapi.testclient import TestClient

    from atlasgeo_ai.views.webui import server

    f = tmp_path / "pgpass.conf"
    f.write_text("localhost:5432:geo:admin:clave\n", encoding="utf-8")
    client = TestClient(server.app)
    # sin haberla elegido en un selector nativo (ni estar en un workspace): rechazada
    assert client.post("/api/parse-conn", json={"path": str(f)}).status_code == 403
    from atlasgeo_ai.views.webui.routes.common import remember_picked, take_secret

    remember_picked([str(f)])
    r = client.post("/api/parse-conn", json={"path": str(f)})
    assert r.status_code == 200
    d = r.json()
    assert d["kind"] == "pgpass"
    assert d["fields"]["dbname"] == "geo" and d["fields"]["user"] == "admin"
    assert d["fields"]["password"] == "" and d["fields"]["password_set"] is True   # la clave no viaja al navegador
    assert "clave" not in r.text
    assert take_secret(d["fields"]["conn_ref"]) == "clave"
    assert client.post("/api/parse-conn", json={"path": str(f)}).status_code == 403   # un solo uso
    r2 = client.post("/api/parse-conn", json={"path": str(tmp_path / "no-existe.pgpass")})
    assert r2.status_code == 404
    big = tmp_path / "grande.ini"
    big.write_text("host=x\n" + "#" * 70_000, encoding="utf-8")
    remember_picked([str(big)])
    assert client.post("/api/parse-conn", json={"path": str(big)}).status_code == 413


def test_job_emit_writes_system_log(monkeypatch, tmp_path):
    """Cada línea del job se persiste en ~/.atlasgeo/logs/system.log (consola en vivo)."""
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    job = jobs.Job("test-x", "X")
    job.emit("ok", "mensaje_de_prueba")
    logp = logs_dir() / "system.log"
    assert logp.exists()
    content = logp.read_text(encoding="utf-8")
    assert "mensaje_de_prueba" in content
    assert "[ok]" in content


def test_logs_endpoint_tail(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    from fastapi.testclient import TestClient

    from atlasgeo_ai.views.webui import server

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
    row = log_view.parse_line(
        "gateway", "2026-08-14 01:54:16 - atlasgeo.supervisor - INFO - [gateway] 'qgis' up (pid=123)")
    assert row["level"] == "mcp" and row["src"] == "gateway"
    assert "'qgis' up" in row["text"]

    row = log_view.parse_line(
        "qgis", "2026-08-14 02:00:00 - QgisMCPServer - ERROR - fallo al procesar")
    assert row["level"] == "err" and row["src"] == "qgis"

    row = log_view.parse_line(
        "postgis", "2026-08-14 02:00:01 - postgis-mcp - WARNING - consulta lenta")
    assert row["level"] == "warn"

    row = log_view.parse_line("system", "[12:00:00] [sys] mensaje de info")
    assert row["level"] == "info" and row["src"] == "system"


def test_views_include_filters_and_edit_buttons():
    """Las vistas CRUD exponen input[data-filter] y template[data-edit-tpl]."""
    from atlasgeo_ai.views.webui import jobs

    state = jobs.state()
    for key, table in (("workspaces", "tbl-workspaces"), ("skills", "tbl-skills")):
        html = registry.render(key, state)
        assert f'data-filter="#{table}"' in html
    # Databases: filtro de conexiones PostGIS y, en Local, UNA lista de bases con filtro por nombre (si hay archivos)
    assert 'data-filter="#tbl-pgs"' in registry.render("databases", state)
    con_archivos = {**state, "spatial_dbs": [{"name": "a", "path": "C:/a.sqlite"}, {"name": "b", "path": "C:/b.gpkg"},
                                             {"name": "c", "path": "C:/c.gdb"}]}
    html = registry.render("databases", con_archivos)
    assert 'data-filter="#tbl-sdb"' in html
    for key, tpl in (("workspaces", "edit-workspace"), ("databases", "edit-spatial-db"),
                     ("databases", "edit-postgis")):
        html = registry.render(key, state)
        assert f'data-edit-tpl="{tpl}"' in html
    # Skills y MCPs NO exponen botón/plantilla de edición
    for key in ("skills",):
        html = registry.render(key, state)
        assert "data-edit-tpl=" not in html
        assert 'data-edit="' not in html


def test_rename_workspace_config_store(monkeypatch, tmp_path):
    from atlasgeo_ai.core import config_store
    from atlasgeo_ai.core.config_store import AtlasConfig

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

    from atlasgeo_ai.core import config_store
    from atlasgeo_ai.core.config_store import AtlasConfig

    cfg_path = tmp_path / "perfil" / "atlasgeo_config.json"
    monkeypatch.setattr(config_store, "CONFIG_PATH", cfg_path)
    cfg = AtlasConfig()
    cfg.register_skill("gis_ml", path=str(tmp_path), active=True)

    job = jobs.Job("edit-skill", "Editar skill")
    asyncio.run(jobs.h_edit_skill(job, {"name": "gis_ml", "active": "0"}))
    assert cfg.list_skills()["gis_ml"]["active"] is False


def test_edit_spatial_db_and_postgis_handlers(monkeypatch, tmp_path):
    import asyncio

    db = tmp_path / "catastro.gpkg"
    db.write_text("x", encoding="utf-8")
    from atlasgeo_ai.core import config_store
    from atlasgeo_ai.core.config_store import AtlasConfig

    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlasgeo_config.json")
    cfg = AtlasConfig()
    cfg.add_spatial_db("catastro", path=str(db))
    cfg.add_postgis_conn("geo", host="192.168.1.5", port=5432,
                         user="admin", password="x", dbname="sig")

    job = jobs.Job("edit-spatial-db", "Editar BD")
    asyncio.run(jobs.h_edit_spatial_db(job, {"name": "catastro", "path": str(db)}))
    job = jobs.Job("edit-postgis", "Editar PostGIS")
    asyncio.run(jobs.h_edit_postgis(job, {
        "name": "geo", "new_name": "geo_prod", "host": "10.0.0.1", "port": "5433",
    }))
    conns = cfg.list_postgis_conns()
    assert "geo_prod" in conns
    assert conns["geo_prod"]["host"] == "10.0.0.1"
    assert conns["geo_prod"]["port"] == 5433


def test_rename_delete_file_handlers(monkeypatch, tmp_path):
    import asyncio

    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    from atlasgeo_ai.workspaces import workspace as gw_ws

    proj = tmp_path / "ws_archivos"
    proj.mkdir()
    (proj / "ndvi.tif").write_text("x", encoding="utf-8")
    gw_ws.add_workspace("ws_archivos", str(proj))

    src = proj / "ndvi.tif"
    job = jobs.Job("rename-file", "Renombrar")
    asyncio.run(jobs.h_rename_file(job, {"path": str(src), "new_name": "ndvi2.tif"}))
    assert (proj / "ndvi2.tif").exists()

    job = jobs.Job("delete-file", "Eliminar")
    asyncio.run(jobs.h_delete_file(job, {"path": str(proj / "ndvi2.tif")}))
    assert not (proj / "ndvi2.tif").exists()
    from atlasgeo_ai.paths import trash_dir
    assert (trash_dir() / "ndvi2.tif").exists()

    # Fuera de workspaces -> error
    out = tmp_path / "fuera.txt"
    out.write_text("x", encoding="utf-8")
    job = jobs.Job("rename-file", "Renombrar")
    try:
        asyncio.run(jobs.h_rename_file(job, {"path": str(out), "new_name": "x.txt"}))
        assert False, "debió fallar (fuera de workspace)"
    except SystemExit:
        pass

def test_pick_port_salta_al_siguiente_libre():
    import socket

    from atlasgeo_ai.views.webui import server

    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen(1)
        taken = busy.getsockname()[1]
        chosen = server.pick_port("127.0.0.1", taken)
        assert chosen != taken and chosen > taken


def test_estaticos_se_revalidan_siempre():
    from fastapi.testclient import TestClient

    from atlasgeo_ai.views.webui import server

    r = TestClient(server.app).get("/static/js/app.js")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"


# ---- Seguridad local (Host / Origin) ---------------------------------------
def test_security_check_request_unit():
    from atlasgeo_ai.views.webui.security import check_request

    assert check_request("127.0.0.1:8787", "GET") is None
    from atlasgeo_ai.views.webui.security import TOKEN as _T

    assert check_request("localhost:8787", "POST", origin="http://localhost:8787", token=_T) is None
    assert check_request("[::1]:8787", "GET") is None
    assert "Host" in check_request("evil.example.com", "GET")             # DNS rebinding
    assert "Host" in check_request("127.0.0.1.evil.com:8787", "GET")
    assert "Origin" in check_request("127.0.0.1:8787", "POST", origin="https://evil.example.com", token=_T)
    assert "cross-site" in check_request("127.0.0.1:8787", "POST", sec_fetch_site="cross-site")
    from atlasgeo_ai.views.webui.security import TOKEN

    assert check_request("127.0.0.1:8787", "POST", token=TOKEN) is None     # curl/CLI sin Origin pero con token
    assert "Token" in check_request("127.0.0.1:8787", "POST")               # sin token
    assert "Token" in check_request("127.0.0.1:8787", "POST", token="otro")
    assert check_request("localhost:8787", "POST", origin="http://localhost:8787", token=TOKEN) is None
    # mismo host, OTRO puerto = otra app local: rechazado
    assert "Origin" in check_request("localhost:8787", "POST", origin="http://localhost:9999", token=TOKEN)
    assert "Origin" in check_request("127.0.0.1:8787", "POST", origin="null", token=TOKEN)


def test_server_rechaza_host_y_origin_ajenos():
    from fastapi.testclient import TestClient

    from atlasgeo_ai.views.webui.server import app

    c = TestClient(app)
    assert c.get("/api/views").status_code == 200
    assert c.get("/api/views", headers={"host": "evil.example.com"}).status_code == 403
    r = c.post("/api/action", json={"kind": "x"}, headers={"origin": "https://evil.example.com"})
    assert r.status_code == 403
    # origen con el mismo host pero otro puerto
    r = c.post("/api/action", json={"kind": "nope"}, headers={"origin": "http://testserver:9999"})
    assert r.status_code == 403 and "Origin" in r.json()["error"]
    # sin token (o con uno falso): rechazado; con el del proceso: pasa
    r = c.post("/api/action", json={"kind": "nope"}, headers={"x-atlasgeo-token": ""})
    assert r.status_code == 403 and "Token" in r.json()["error"]
    r = c.post("/api/action", json={"kind": "nope"}, headers={"x-atlasgeo-token": "falso"})
    assert r.status_code == 403
    assert c.post("/api/action", json={"kind": "nope"}).status_code == 400


def test_get_de_la_api_desde_otro_sitio_rechazado():
    """Un <img src=".../api/..."> en una web cualquiera no debe ejecutar GET con efectos (registrar recetas,
    listar carpetas o forzar un acceso SMB a una ruta UNC)."""
    from fastapi.testclient import TestClient

    from atlasgeo_ai.views.webui.security import TOKEN, check_request
    from atlasgeo_ai.views.webui.server import app

    assert "cross-site" in check_request("127.0.0.1:8787", "GET", sec_fetch_site="cross-site", path="/api/dirs")
    assert "Origin" in check_request("127.0.0.1:8787", "GET", origin="https://evil.example.com", path="/api/dirs")
    assert check_request("127.0.0.1:8787", "GET", sec_fetch_site="same-origin", path="/api/dirs", token=TOKEN) is None
    assert check_request("127.0.0.1:8787", "GET", sec_fetch_site="same-origin", path="/api/dirs", cookie=TOKEN) is None
    assert "Sesion" in check_request("127.0.0.1:8787", "GET", path="/api/dirs")    # sin sesion no se lee la API
    assert check_request("127.0.0.1:8787", "GET", sec_fetch_site="cross-site", path="/") is None   # abrir la WebUI

    c = TestClient(app)
    cross = {"sec-fetch-site": "cross-site", "origin": "https://evil.example.com"}
    r = c.get("/api/wfe/open", params={"path": r"\\atacante\s\x.atlas.json"}, headers=cross)
    assert r.status_code == 403
    assert c.get("/api/dirs", params={"path": "C:/Windows"}, headers={"sec-fetch-site": "cross-site"}).status_code == 403
    assert c.get("/api/views", headers={"sec-fetch-site": "same-origin"}).status_code == 200


def test_index_inyecta_token_y_cabeceras_de_seguridad():
    from fastapi.testclient import TestClient

    from atlasgeo_ai.views.webui.security import TOKEN
    from atlasgeo_ai.views.webui.server import app

    r = TestClient(app).get("/")
    assert f'content="{TOKEN}"' in r.text and "__ATLASGEO_TOKEN__" not in r.text
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["x-frame-options"] == "SAMEORIGIN"
    csp = r.headers["content-security-policy"]
    assert "default-src 'self'" in csp
    assert "unsafe-inline" not in csp.split("script-src")[1].split(";")[0]


def test_testserver_solo_con_entorno_de_test(monkeypatch):
    from atlasgeo_ai.views.webui.security import check_request

    monkeypatch.delenv("ATLASGEO_WEBUI_TESTING")
    assert "Host" in check_request("testserver", "GET")


def test_api_open_rechaza_ejecutables_y_abre_datos(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from atlasgeo_ai.views.webui import server

    exe = tmp_path / "x.exe"
    exe.write_bytes(b"MZ")
    csv = tmp_path / "datos.csv"
    csv.write_text("a,b\n", encoding="utf-8")
    monkeypatch.setattr(server, "within_workspace", lambda p, allow_root=True: True)
    opened: list[str] = []
    monkeypatch.setattr(os, "startfile", lambda p: opened.append(p), raising=False)
    monkeypatch.setattr(server, "_shell", lambda cmd: opened.append(cmd[-1]))
    c = TestClient(server.app)
    r = c.post("/api/open", json={"path": str(exe)})
    assert r.status_code == 403 and not opened
    assert c.post("/api/open", json={"path": str(csv)}).status_code == 200
    assert len(opened) == 1
    # 'En Explorador' solo abre la carpeta contenedora, nunca el ejecutable
    opened.clear()
    assert c.post("/api/open", json={"path": str(exe), "mode": "explorer"}).status_code == 200
    assert opened and Path(opened[0]).resolve() == tmp_path.resolve()


def test_upload_no_sobrescribe_ni_sale_del_workspace(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from atlasgeo_ai.tools import resources
    from atlasgeo_ai.views.webui import server

    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "a.txt").write_text("original", encoding="utf-8")
    monkeypatch.setattr(resources, "list_workspaces", lambda cfg: {"demo": {"path": str(ws)}})
    monkeypatch.setattr(resources, "rescan_workspace", lambda name: None)
    c = TestClient(server.app)
    r = c.post("/api/upload", data={"workspace": "demo", "ingest": "0"},
               files=[("files", ("a.txt", b"nuevo", "text/plain"))])
    assert r.status_code == 200 and r.json()["saved"] == 1
    assert (ws / "a.txt").read_text(encoding="utf-8") == "original"
    assert (ws / "a_2.txt").read_text(encoding="utf-8") == "nuevo"
    # traversal: nada guardado -> 400
    r = c.post("/api/upload", data={"workspace": "demo", "ingest": "0", "rels": '["../fuera.txt"]'},
               files=[("files", ("fuera.txt", b"x", "text/plain"))])
    assert r.status_code == 400 and not (tmp_path / "fuera.txt").exists()
    # ya no se crean proyectos desde /api/upload
    r = c.post("/api/upload", data={"project": "nuevo", "target_path": str(tmp_path / "p"), "ingest": "0"},
               files=[("files", ("a.txt", b"x", "text/plain"))])
    assert r.status_code == 400
    # tope de tamano
    from atlasgeo_ai.views.webui.routes import common as webui_common

    monkeypatch.setattr(webui_common, "MAX_UPLOAD_MB", 0)
    r = c.post("/api/upload", data={"workspace": "demo", "ingest": "0"},
               files=[("files", ("grande.bin", b"x" * 10, "application/octet-stream"))])
    assert r.status_code == 413 and not (ws / "grande.bin").exists()


def test_picker_no_interpola_title_ni_filter(monkeypatch):
    from atlasgeo_ai.views.webui.routes import pickers

    evil = '$(calc) `whoami` "; Remove-Item x'
    script = pickers._windows_files_script(True)
    assert "calc" not in script and "whoami" not in script
    assert "$env:ATLASGEO_PICK_TITLE" in script and "$env:ATLASGEO_PICK_FILTER" in script
    env = pickers._pick_env(title=evil, filter="Todos|*.*")
    assert env["ATLASGEO_PICK_TITLE"] == evil

    captured = {}

    def fake_run(cmd, **kw):
        captured["cmd"], captured["env"] = cmd, kw.get("env")

        class P:
            stdout = b""
        return P()

    monkeypatch.setattr(pickers.subprocess, "run", fake_run)
    pickers._windows_folder_pick(evil)
    assert evil not in captured["cmd"][-1] and captured["env"]["ATLASGEO_PICK_TITLE"] == evil
    pickers._windows_files_pick(evil, evil, False, evil)
    assert evil not in captured["cmd"][-1] and captured["env"]["ATLASGEO_PICK_FILTER"] == evil
    assert captured["env"]["ATLASGEO_PICK_DIR"] == evil and "$env:ATLASGEO_PICK_DIR" in captured["cmd"][-1]


def test_picker_un_dialogo_a_la_vez(monkeypatch):
    import asyncio

    from fastapi.testclient import TestClient

    from atlasgeo_ai.views.webui.routes import pickers
    from atlasgeo_ai.views.webui.server import app

    lock = asyncio.Lock()
    monkeypatch.setattr(lock, "locked", lambda: True)
    monkeypatch.setattr(pickers, "_files_picker", lambda: (lambda *a: []))
    monkeypatch.setattr(pickers, "_PICK_LOCK", lock)
    r = TestClient(app).post("/api/pick-files", json={})
    assert r.status_code == 409


def test_dashboard_no_ofrece_perfil_de_mcps_ni_duplica_acciones(monkeypatch):
    from atlasgeo_ai.views.webui.views import dashboard

    monkeypatch.setattr(dashboard, "gateway_activity",
                        lambda: {"backends": {"qgis": {"status": "up"}, "envi": {"status": "down"}}})
    html = registry.render("dashboard", {"skills": [], "mcps": []})
    assert 'data-kind="use-mcps"' not in html and "mcp-profile" not in html
    assert "install-deps" not in html        # sin acciones repetidas
    assert "Proyectos" not in html


def test_gateway_activity_incluye_uso(monkeypatch, tmp_path):
    from atlasgeo_ai.tools import gateway_activity as ga

    monkeypatch.setattr(ga, "read_events", lambda: [])
    monkeypatch.setattr(ga, "read_tool_usage", lambda: [{"tool": "ping", "server": "qgis", "calls": 3}])
    monkeypatch.setattr(ga, "_from_log", lambda n=1000: {"backends": {}, "activity": []})
    assert ga.gateway_activity()["usage"][0]["tool"] == "ping"


def test_dashboard_muestra_el_plantel_de_expertos(monkeypatch):
    from atlasgeo_ai.views.webui.views import dashboard

    monkeypatch.setattr(dashboard, "gateway_activity", lambda: {"backends": {}})
    html = registry.render("dashboard", {"skills": [], "mcps": []})
    assert "Agentes expertos" in html
    for eid in ("atlasgeo-lidar", "atlasgeo-teledeteccion", "atlasgeo-sig", "atlasgeo-datos", "atlasgeo-fotogrametria"):
        assert eid in html


# ---- Documentos -> Markdown (MarkItDown, sin LLM) ------------------------------
def _client():
    from fastapi.testclient import TestClient

    from atlasgeo_ai.views.webui.server import app

    return TestClient(app)


def test_documentos_se_convierten_a_markdown_sin_workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "home"))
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

    from atlasgeo_ai.tools.ingest import convert_to_markdown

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
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "home"))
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


def test_iconos_de_mcp_se_listan_por_nombre_de_archivo(tmp_path, monkeypatch):
    """El usuario copia qgis.svg etc. en static/img/mcp y el diagrama del Workflow los usa; lo demas se ignora."""
    from fastapi.testclient import TestClient

    from atlasgeo_ai.views.webui import server

    carpeta = tmp_path / "img" / "mcp"
    carpeta.mkdir(parents=True)
    for nombre in ("QGIS.svg", "arcgispro.png", "README.md", "raro nombre.svg", "notas.txt"):
        (carpeta / nombre).write_text("x", encoding="utf-8")
    monkeypatch.setattr(server, "STATIC_DIR", tmp_path)
    res = TestClient(server.app).get("/api/flow/icons")
    assert res.status_code == 200
    assert res.json() == {"qgis": "/static/img/mcp/QGIS.svg", "arcgispro": "/static/img/mcp/arcgispro.png"}


def test_supabase_rechaza_un_token_que_no_lo_parece_y_no_lo_guarda(tmp_path, monkeypatch):
    """Una contrasena de 11 caracteres en el campo del token terminaba guardada y daba un 401 opaco."""
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    from fastapi.testclient import TestClient

    from atlasgeo_ai.core.config_store import AtlasConfig
    from atlasgeo_ai.views.webui import server

    client = TestClient(server.app)
    ref = "abcdefghijklmnopqrst"
    r = client.post("/api/supabase-mcp", json={"project_ref": ref, "token": "Corta#1234x"})
    assert r.status_code == 400 and "sbp_" in r.json()["error"] and "PostGIS" in r.json()["error"]
    assert AtlasConfig().get_supabase_mcp_public()["token_set"] is False          # nada se guardo
    ok = client.post("/api/supabase-mcp", json={"project_ref": ref, "token": "sbp_" + "a" * 40})
    assert ok.status_code == 200 and ok.json()["token_set"] is True



def test_la_pagina_solo_se_entrega_con_sesion():
    """El token no se sirve a cualquiera: el enlace de `atlasgeo ui` deja una cookie; sin ella, pagina de aviso."""
    from fastapi.testclient import TestClient

    from atlasgeo_ai.views.webui import security
    from atlasgeo_ai.views.webui.server import app

    anon = TestClient(app)
    anon.headers.pop("X-AtlasGeo-Token", None)
    r = anon.get("/")
    assert r.status_code == 401 and security.TOKEN not in r.text
    assert anon.get("/api/views").status_code == 403
    r = anon.get("/", params={"t": security.TOKEN}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert security.SESSION_COOKIE in r.headers["set-cookie"] and "httponly" in r.headers["set-cookie"].lower()
    r = anon.get("/")                                            # la cookie ya esta en el cliente
    assert r.status_code == 200 and security.TOKEN in r.text
    assert anon.get("/api/views").status_code == 200
    assert anon.get("/api/wfe/open", params={"path": "x"}).status_code == 405       # abrir receta: solo POST
