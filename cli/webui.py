# ==============================================================================
# SCRIPT_ID: cli_webui
# DESCRIPTION: Pagina local de administracion de AtlasAI (opcional, "atlas-ai ui").
#   Servidor HTTP local (stdlib, sin dependencias) con formularios para agregar/
#   eliminar/listar skills, agentes, proveedores (API keys) y MCPs. Interactua con
#   los mismos modulos del CLI, por lo que NO usa el LLM ni consume tokens.
# INPUTS: {"port": "int", "host": "str"}
# OUTPUTS: {"HTTP": "paginas + endpoints JSON"}
# DEPENDENCIES: [http.server, json, urllib.parse]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import json
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from cli import mcp_mgr, resources
from cli.config_store import AtlasConfig

HOST = "127.0.0.1"


class _Handler(BaseHTTPRequestHandler):
    config = AtlasConfig()

    # -------------------------------------------------------- endpoints

    def do_GET(self) -> None:  # noqa: N802
        url = urlparse(self.path)
        if url.path == "/api/state":
            self._json(resources.list_providers(self.config))
        elif url.path == "/":
            self._html(_PAGE)
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self) -> None:  # noqa: N802
        url = urlparse(self.path)
        length = int(self.headers.get("Content-Length", 0))
        body = parse_qs(self.rfile.read(length).decode("utf-8"))
        data = {k: (v[0] if v else "") for k, v in body.items()}

        route = {
            "/api/add-provider": lambda: resources.add_provider(
                data.get("name", ""), api_key=data.get("api_key") or None,
                base_url=data.get("base_url") or None),
            "/api/rm-provider": lambda: resources.remove_provider(data.get("name", "")),
            "/api/add-skill": lambda: resources.add_skill(data.get("name_or_path", ""), yes=True),
            "/api/rm-skill": lambda: resources.remove_skill(data.get("name", ""), yes=True),
            "/api/add-agent": lambda: resources.add_agent(
                data.get("name", ""), path=data.get("ruta") or None,
                model=data.get("model") or None, yes=True),
            "/api/rm-agent": lambda: resources.remove_agent(data.get("name", ""), yes=True),
            "/api/use-mcp": lambda: mcp_mgr.use_mcps(
                ["*"] if data.get("names", "").strip().lower() == "all"
                else [n.strip() for n in data.get("names", "").split(",") if n.strip()],
                self.config),
            "/api/rm-mcp": lambda: mcp_mgr.remove_mcp(data.get("name", ""), yes=True),
        }.get(url.path)
        if route is None:
            self._json({"error": "not found"}, 404)
            return
        try:
            self._json(route())
        except Exception as exc:  # noqa: BLE001
            self._json({"error": str(exc)}, 500)

    # ---------------------------------------------------------- helpers

    def _json(self, payload: Any, code: int = 200) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _html(self, text: str) -> None:
        raw = text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args: Any) -> None:  # silencioso
        pass


_PAGE = """<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<title>AtlasAI - Admin local</title>
<style>
body{font-family:system-ui,Segoe UI,sans-serif;max-width:960px;margin:24px auto;padding:0 16px;color:#222}
h1{font-size:22px}h2{font-size:17px;margin-top:28px}
form{display:inline-block;background:#f6f7f9;padding:10px 14px;border-radius:8px;margin:4px 0}
input,button{font-size:14px;padding:4px 8px;margin:2px}
table{border-collapse:collapse;width:100%}td,th{border:1px solid #ddd;padding:6px 8px;text-align:left}
code{background:#eee;padding:1px 4px;border-radius:4px}
</style></head><body>
<h1>AtlasAI — Administración local (sin LLM)</h1>
<p>Los cambios se guardan en <code>atlas_config.json</code> y los usa el gateway al reiniciar.</p>

<h2>Proveedores (API keys)</h2>
<form method="POST" action="/api/add-provider">
  <input name="name" placeholder="deepseek | claude | gemini | ...">
  <input name="api_key" type="password" placeholder="API key (opcional, si vacía se pide por consola)">
  <input name="base_url" placeholder="base_url (opcional)">
  <button>Guardar proveedor</button>
</form>

<h2>Skills</h2>
<form method="POST" action="/api/add-skill">
  <input name="name_or_path" placeholder="ruta o nombre del skill">
  <button>Registrar skill</button>
</form>

<h2>Agentes</h2>
<form method="POST" action="/api/add-agent">
  <input name="name" placeholder="nombre del agente">
  <input name="model" placeholder="modelo (ej. llama3.2 / gpt-4o)">
  <input name="ruta" placeholder="ruta de la carpeta (opcional)">
  <button>Registrar agente</button>
</form>

<h2>MCPs del gateway</h2>
<form method="POST" action="/api/use-mcp">
  <input name="names" placeholder="qgis, obsidian o all">
  <button>Activar MCPs</button>
</form>

<h2>Estado (atlas_config.json)</h2>
<pre id="state">cargando...</pre>
<script>
fetch('/api/state').then(r=>r.json()).then(j=>{document.getElementById('state').textContent=JSON.stringify(j,null,2)});
</script>
</body></html>"""


def run_server(port: int = 8787, host: str = HOST, open_browser: bool = True) -> None:
    server = ThreadingHTTPServer((host, port), _Handler)
    url = f"http://{host}:{port}/"
    print(f"AtlasAI UI en {url}  (Ctrl+C para salir)")
    if open_browser:
        with __import__("contextlib").suppress(Exception):
            webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()