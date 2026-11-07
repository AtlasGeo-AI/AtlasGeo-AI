# ==============================================================================
# SCRIPT_ID: gee_webui_cli_tests
# DESCRIPTION: WebUI y CLI de Google Earth Engine: vista registrada, endpoints (estado, login,
#   proyecto, procesar con 401 cuando no hay sesion) y comando `atlasgeo gee`. Sin tocar Google.
# INPUTS: {}
# OUTPUTS: {"asserts": "rutas, parser, mensajes"}
# DEPENDENCIES: [pytest, fastapi]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from atlasgeo_ai.tools import gee_auth  # noqa: E402


@pytest.fixture()
def perfil(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("ATLASGEO_GEE_PROJECT", raising=False)
    monkeypatch.setattr(gee_auth, "credentials_path", lambda: tmp_path / "cred")
    monkeypatch.setattr(gee_auth, "installed", lambda: True)
    from atlasgeo_ai.tools import gee_recipes

    monkeypatch.setattr(gee_recipes, "_refresh_graph", lambda: None)
    return tmp_path


@pytest.fixture()
def client(perfil):
    from fastapi.testclient import TestClient

    from atlasgeo_ai.views.webui.server import app

    return TestClient(app)


def test_vista_gee_registrada_y_con_el_boton(client):
    assert "gee" in [v["key"] for v in client.get("/api/views").json()]
    frag = client.get("/api/view/gee")
    html = frag.json()["html"]
    assert frag.status_code == 200 and "Asset activo" in html and "Workspace" in html
    # el boton «Conectar con Google» ya no esta en el mapa: vive en Sistema > Configuración (y aqui hay un enlace)
    assert "Conectar con Google" not in html and 'data-goto="config"' in html
    assert "Conectar con Google" in client.get("/api/view/config").json()["html"]


def test_status_endpoint_guia(client, perfil):
    st = client.get("/api/gee/status").json()
    assert st["logged_in"] is False and "Inicia sesion" in st["next_step"]


def test_login_endpoint_abre_google(client, perfil, monkeypatch):
    llamadas = []
    monkeypatch.setattr(gee_auth.subprocess, "Popen", lambda cmd, **k: (llamadas.append(cmd), SimpleNamespace(pid=7))[1])
    r = client.post("/api/gee/login", json={})
    assert r.status_code == 200 and r.json()["status"] == "started" and "Authenticate" in llamadas[0][2]


def test_project_endpoint_valida(client, perfil):
    assert client.post("/api/gee/project", json={"project": "Mi Proyecto"}).status_code == 400
    ok = client.post("/api/gee/project", json={"project": "mi-proyecto-gee"})
    assert ok.status_code == 200 and ok.json()["project"] == "mi-proyecto-gee"


def test_cli_gee_parser_y_status(capsys, perfil):
    from atlasgeo_ai.views.cli.parser import build_parser

    args = build_parser().parse_args(["gee", "status"])
    assert args.command == "gee" and args.action == "status"
    from atlasgeo_ai.commands import gee_cmd

    gee_cmd.cmd_status(args)
    out = capsys.readouterr().out
    assert "sesion con Google" in out and "Inicia sesion" in out
    assert build_parser().parse_args(["gee", "project", "mi-proyecto-gee"]).project == "mi-proyecto-gee"
    assert build_parser().parse_args(["gee", "login", "--force"]).force is True
