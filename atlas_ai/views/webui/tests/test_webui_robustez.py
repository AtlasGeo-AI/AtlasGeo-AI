# ==============================================================================
# SCRIPT_ID: views_webui_tests_robustez
# DESCRIPTION: Auditoria de seguridad/robustez del backend de la WebUI: entradas
#   malformadas, traversal, Host/Origin raros y cargas utiles de tipo incorrecto.
#   Ninguna debe producir un 500 ni salir del workspace.
# INPUTS: {}
# OUTPUTS: {"asserts": "4xx controlados"}
# DEPENDENCIES: [pytest, fastapi]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from atlas_ai.views.webui import server
from atlas_ai.views.webui.security import check_request


@pytest.fixture()
def client():
    return TestClient(server.app, raise_server_exceptions=False)


@pytest.mark.parametrize("host", [
    "127.0.0.1:abc", "localhost:80@evil.com", "127.0.0.1:8787/x", "localhost:99999999",
    "127.0.0.1:8787, evil.com", "", "localhost.evil.com", "[::1]x",
])
def test_host_malformado_rechazado(host):
    assert check_request(host, "GET") is not None


@pytest.mark.parametrize("host", ["127.0.0.1:8787", "localhost", "localhost:8788", "[::1]:8787", "LOCALHOST:1"])
def test_host_loopback_aceptado(host):
    assert check_request(host, "GET") is None


def test_action_con_kind_no_hashable_es_400(client):
    for kind in ([1], {"a": 1}, 5, None):
        r = client.post("/api/action", json={"kind": kind})
        assert r.status_code == 400, kind


@pytest.mark.parametrize("path", ["/api/open", "/api/parse-conn", "/api/dirs/mkdir", "/api/lidar/preview",
                                  "/api/lidar/dem-preview", "/api/lidar/commit", "/api/lidar/discard",
                                  "/api/lidar/stage-path", "/api/lidar/live-preview"])
def test_path_de_tipo_incorrecto_no_da_500(client, path):
    for bad in (5, ["x"], {"a": 1}, True, "a\x00b"):
        r = client.post(path, json={"path": bad})
        assert r.status_code < 500, (path, bad, r.status_code)


def test_pickers_con_title_no_str_no_dan_500(client, monkeypatch):
    from atlas_ai.views.webui.routes import pickers

    monkeypatch.setattr(pickers, "_folder_picker", lambda: (lambda t: None))
    monkeypatch.setattr(pickers, "_files_picker", lambda: (lambda t, f, m: []))
    assert client.post("/api/pick-dir", json={"title": 5}).status_code < 500
    assert client.post("/api/pick-files", json={"title": ["x"], "filter": 7}).status_code < 500


def test_lidar_limites_numericos_invalidos(client, tmp_path, monkeypatch):
    from atlas_ai.views.webui.routes import lidar

    f = tmp_path / "a.tif"
    f.write_bytes(b"x")
    monkeypatch.setattr(lidar, "_within", lambda p: True)
    seen = {}
    import atlas_ai.builtin_mcps.lidar.server as ls

    monkeypatch.setattr(ls, "_dem_preview_impl", lambda p, n: seen.setdefault("n", n) and {"ok": True})
    monkeypatch.setattr(ls, "_las_preview_impl", lambda p, n, *a: seen.setdefault("m", n) and {"ok": True})
    r = client.post("/api/lidar/dem-preview", json={"path": str(f), "max_side": "abc"})
    assert r.status_code < 500
    r = client.post("/api/lidar/dem-preview", json={"path": str(f), "max_side": 10 ** 9})
    assert r.status_code < 500 and seen["n"] <= 4000
    r = client.post("/api/lidar/preview", json={"path": str(f), "max_points": 10 ** 12})
    assert r.status_code < 500 and seen["m"] <= 1_000_000


@pytest.mark.parametrize("name", ["..%2f..%2fsecreto.md", "..%5c..%5cx.md", "%2e%2e%2fx", "a%00b.md", "con"])
def test_descargas_sin_traversal(client, name):
    for base in ("/api/reports/", "/api/documents/"):
        r = client.get(base + name)
        assert r.status_code in (400, 404, 422), (base, name, r.status_code)


def test_reporte_html_va_sandboxeado(client, tmp_path, monkeypatch):
    import atlas_ai.paths as paths

    monkeypatch.setattr(paths, "reports_dir", lambda: tmp_path)
    (tmp_path / "r.html").write_text("<script>alert(1)</script>", encoding="utf-8")
    r = client.get("/api/reports/r.html?inline=1")
    assert r.status_code == 200 and "sandbox" in r.headers["content-security-policy"]


def test_upload_rutas_hostiles(tmp_path, monkeypatch, client):
    from atlas_ai.tools import resources

    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setattr(resources, "list_workspaces", lambda cfg: {"demo": {"path": str(ws)}})
    monkeypatch.setattr(resources, "rescan_workspace", lambda name: None)
    for rels in ('["C:/Windows/x.txt"]', '["/etc/x.txt"]', '["a\u0000b.txt"]', '[5]', '{"a":1}',
                 '["..\\..\\x.txt"]', '["."]', '[""]', "no es json"):
        r = client.post("/api/upload", data={"workspace": "demo", "ingest": "0", "rels": rels},
                        files=[("files", ("n.txt", b"x", "text/plain"))])
        assert r.status_code < 500, (rels, r.status_code, r.text)
    assert not (tmp_path / "x.txt").exists()
    assert [p for p in tmp_path.rglob("*.txt") if ws not in p.parents] == []


def test_documentos_archivo_grande_y_nombre_hostil(tmp_path, monkeypatch, client):
    from atlas_ai.views.webui.routes import documents

    monkeypatch.setattr(documents, "MAX_BYTES", 5)
    r = client.post("/api/documents/upload", data={"modo": "convertir"},
                    files=[("files", ("../../x.pdf", b"123456789", "application/pdf")),
                           ("files", ("/", b"1", "text/plain"))])
    assert r.status_code == 200
    assert all(not x["ok"] for x in r.json()["results"])


def test_brain_api_parametros_raros(client):
    assert client.get("/api/brain/search", params={"q": "x", "limit": -5}).status_code < 500
    assert client.get("/api/brain/search", params={"q": "x", "limit": 10 ** 12}).status_code < 500
    assert client.get("/api/brain/changes", params={"since": -1}).status_code < 500
    assert client.get("/api/brain/node", params={"id": "../../x"}).status_code == 404


def test_dirs_con_rutas_raras(client):
    for p in ("a\x00b", "C:/no/existe/nunca", "..", "\\servidor\no\existe"):
        assert client.get("/api/dirs", params={"path": p}).status_code < 500, p


def test_post_con_cuerpo_no_objeto_es_422(client):
    r = client.post("/api/action", content=b"[1,2]", headers={"content-type": "application/json"})
    assert r.status_code == 422
    r = client.post("/api/action", content=b"{no json", headers={"content-type": "application/json"})
    assert r.status_code == 422


def test_error_500_no_filtra_traza(client, monkeypatch):
    from atlas_ai.tools import console

    monkeypatch.setattr(console, "state", lambda: (_ for _ in ()).throw(RuntimeError("SECRETO_INTERNO")))
    r = client.get("/api/state")
    assert r.status_code == 500 and "SECRETO_INTERNO" not in r.text and "Traceback" not in r.text
