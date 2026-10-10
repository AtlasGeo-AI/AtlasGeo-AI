# ==============================================================================
# SCRIPT_ID: gee_webui_cli_tests
# DESCRIPTION: WebUI y CLI de Google Earth Engine: vista registrada, endpoints (estado, login,
#   proyecto, procesar con 401 cuando no hay sesion) y comando `atlas-ai gee`. Sin tocar Google.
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

from atlas_ai.tools import gee_auth  # noqa: E402


@pytest.fixture()
def perfil(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS_AI_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("ATLAS_GEE_PROJECT", raising=False)
    monkeypatch.setattr(gee_auth, "credentials_path", lambda: tmp_path / "cred")
    monkeypatch.setattr(gee_auth, "installed", lambda: True)
    return tmp_path


@pytest.fixture()
def client(perfil):
    from fastapi.testclient import TestClient

    from atlas_ai.views.webui.server import app

    return TestClient(app)


def test_vista_gee_registrada_y_con_el_boton(client):
    assert "gee" in [v["key"] for v in client.get("/api/views").json()]
    frag = client.get("/api/view/gee")
    html = frag.json()["html"]
    assert frag.status_code == 200 and "Procesar en GEE" in html and "Conectar con Google" in html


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


def test_process_sin_sesion_devuelve_401_y_pide_login(client, perfil):
    r = client.post("/api/gee/process", json={"bbox": [-76.3, -10.8, -76.2, -10.7],
                                              "date_start": "2024-01-01", "date_end": "2024-02-01"})
    assert r.status_code == 401 and r.json()["needs_login"] is True


def test_process_lista_llama_al_composite(client, perfil, monkeypatch):
    (perfil / "cred").write_text("{}")
    gee_auth.set_project("mi-proyecto-gee")
    cfg = gee_auth.read_config()
    cfg.update({"verified": True, "verified_project": "mi-proyecto-gee"})
    gee_auth._write_config(cfg)
    from atlas_ai.builtin_mcps.gee import server as gs

    visto = {}
    monkeypatch.setattr(gs, "_composite_impl", lambda *a: visto.setdefault("args", a) and {"status": "ok", "output_path": "x.tif"})
    r = client.post("/api/gee/process", json={"mode": "composite", "bbox": [-76.3, -10.8, -76.2, -10.7],
                                              "date_start": "2024-01-01", "date_end": "2024-02-01",
                                              "sensor": "landsat9", "index": "ndvi", "max_cloud_cover": "20"})
    assert r.status_code == 200 and r.json()["output_path"] == "x.tif"
    a = visto["args"]
    assert a[3] == "landsat9" and a[4] == "ndvi" and a[7] == 20.0


def test_cli_gee_parser_y_status(capsys, perfil):
    from atlas_ai.views.cli.parser import build_parser

    args = build_parser().parse_args(["gee", "status"])
    assert args.command == "gee" and args.action == "status"
    from atlas_ai.commands import gee_cmd

    gee_cmd.cmd_status(args)
    out = capsys.readouterr().out
    assert "sesion con Google" in out and "Inicia sesion" in out
    assert build_parser().parse_args(["gee", "project", "mi-proyecto-gee"]).project == "mi-proyecto-gee"
    assert build_parser().parse_args(["gee", "login", "--force"]).force is True
