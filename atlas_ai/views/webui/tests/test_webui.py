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
                     "workspaces", "projects", "graphify", "system"):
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

    from atlas_ai.paths import user_home, workspace_dir
    from atlas_ai.tools.config_store import AtlasConfig

    config = AtlasConfig()
    reg_path = workspace_dir() / "workspaces.json"
    # El archivo de registro existe (o se crea al listar).
    config.list_workspaces()
    assert reg_path.is_file(), f"falta registro en {reg_path}"
    reg = json.loads(reg_path.read_text(encoding="utf-8"))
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


def test_pick_dir_native_dialog():
    """El diálogo nativo de selección de carpeta solo existe en Windows; en el
    resto de SO responde 501 (el cliente cae al navegador web de /api/dirs).
    En Windows se omite porque abriría el diálogo real y bloquearía la suite."""
    if os.name == "nt":
        import pytest

        pytest.skip("en Windows abriría el diálogo nativo real")

    from fastapi.testclient import TestClient

    from atlas_ai.views.webui import server

    client = TestClient(server.app)
    r = client.post("/api/pick-dir", json={"title": "test"})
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

    monkeypatch.setenv("ATLAS_AI_HOME", str(tmp_path / "perfil"))
    dbs = tmp_path / "dbs"
    dbs.mkdir()
    (dbs / "catastro.gpkg").write_text("x", encoding="utf-8")
    (dbs / "predios.sqlite").write_text("x", encoding="utf-8")

    job = console.Job("add-spatial-dbs", "Cargar BDs")
    asyncio.run(console.h_add_spatial_dbs(job, {"files": [
        str(dbs / "catastro.gpkg"), str(dbs / "predios.sqlite"), str(dbs / "noexiste.db"),
    ]}))

    from atlas_ai.tools.config_store import AtlasConfig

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


def test_logs_endpoint_tail(tmp_path):
    from fastapi.testclient import TestClient

    from atlas_ai.views.webui import server

    logp = logs_dir() / "system.log"
    logp.parent.mkdir(parents=True, exist_ok=True)
    logp.write_text("[12:00:00] [ok] linea uno\n[12:00:01] [err] linea dos\n", encoding="utf-8")
    client = TestClient(server.app)
    body = client.get("/api/logs?lines=5").json()
    assert [x["text"] for x in body["lines"]] == ["linea uno", "linea dos"]
    assert body["lines"][0]["stream"] == "ok"