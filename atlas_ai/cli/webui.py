# ==============================================================================
# SCRIPT_ID: cli_webui
# DESCRIPTION: Pagina local de administracion de AtlasAI (opcional, "atlas-ai ui").
#   Servidor HTTP local (stdlib, sin dependencias) con dashboard responsive para
#   gestionar proveedores, skills, agentes, MCPs y Obsidian. Interactua con los
#   mismos modulos del CLI, por lo que NO usa el LLM ni consume tokens.
# INPUTS: {"port": "int", "host": "str"}
# OUTPUTS: {"HTTP": "dashboard + endpoints JSON"}
# DEPENDENCIES: [http.server, json, urllib.parse]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import json
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from atlas_ai.cli import mcp_mgr, resources
from atlas_ai.cli.config_store import AtlasConfig
from atlas_ai.cli.installer import install_deps

HOST = "127.0.0.1"


def _workspace_catalog(name: str) -> dict[str, Any]:
    """Devuelve el catálogo de un workspace (conteos y primeras rutas) para la UI."""
    from atlas_ai.gateway import workspace

    try:
        data = workspace.get_catalog(name)
    except (KeyError, FileNotFoundError) as exc:
        return {"workspace": name, "error": str(exc)}
    catalog = {}
    for cat in workspace.CATEGORY_ORDER:
        files = data["catalog"].get(cat, [])
        catalog[cat] = {"total": len(files), "files": files[:25]}
    return {"workspace": name, "path": data["path"], "catalog": catalog}


def _state(config: AtlasConfig) -> dict[str, Any]:
    return {
        "providers": [
            {"name": k, "set": bool(v.get("api_key")), "base_url": v.get("base_url", "")}
            for k, v in resources.list_providers(config).items()
        ],
        "skills": [{"name": k, "path": v.get("path", ""), "active": v.get("active", True)}
                   for k, v in resources.list_skills(config).items()],
        "agents": [{"name": k, "path": v.get("path", ""), "model": v.get("model", ""), "active": v.get("active", True)}
                   for k, v in resources.list_agents(config).items()],
        "mcps": [{"name": k, "path": v.get("path", ""), "entry": v.get("entry", ""), "active": v.get("active", True)}
                 for k, v in mcp_mgr.list_mcps(config).items()],
        "obsidian": {"url": config.get_obsidian().get("url", ""),
                     "token_set": bool(config.get_obsidian().get("token", ""))},
        "use_mcps": config.get_use_mcps(),
        "workspaces": [
            {"name": k, "path": v.get("path", ""), "counts": v.get("counts", {}),
             "scanned_at": v.get("scanned_at", "")}
            for k, v in resources.list_workspaces(config).items()
        ],
        "postgis_conns": [
            {"name": k, "host": v.get("host", ""), "port": v.get("port", 5432),
             "user": v.get("user", ""), "dbname": v.get("dbname", ""),
             "password_set": bool(v.get("password", ""))}
            for k, v in resources.list_postgis_conns(config).items()
        ],
    }


class _Handler(BaseHTTPRequestHandler):
    config = AtlasConfig()

    def do_GET(self) -> None:  # noqa: N802
        url = urlparse(self.path)
        if url.path == "/api/state":
            self._json(_state(self.config))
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
            "/api/set-obsidian": lambda: self.config.set_obsidian(
                url=data.get("url", ""), token=data.get("token", "")),
            "/api/install": lambda: install_deps(ask=False, yes=True),
            "/api/add-workspace": lambda: resources.add_workspace(
                data.get("name", ""), data.get("path", "")),
            "/api/rm-workspace": lambda: resources.remove_workspace(data.get("name", "")),
            "/api/rescan-workspace": lambda: resources.rescan_workspace(data.get("name", "")),
            "/api/ws-catalog": lambda: _workspace_catalog(data.get("name", "")),
            "/api/add-postgis": lambda: resources.add_postgis_conn(
                data.get("name", ""),
                host=data.get("host", "localhost"),
                port=int(data.get("port") or 5432),
                user=data.get("user", "postgres"),
                password=data.get("password", ""),
                dbname=data.get("dbname", "postgis_db")),
            "/api/rm-postgis": lambda: resources.remove_postgis_conn(data.get("name", "")),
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


_CSS = """
:root{--bg:#f1f5f9;--card:#ffffff;--ink:#0f172a;--muted:#64748b;--line:#e2e8f0;
      --brand:#2563eb;--brand2:#7c3aed;--ok:#059669;--warn:#d97706;--err:#dc2626}
*{box-sizing:border-box}
body{margin:0;font-family:system-ui,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--ink)}
header{background:linear-gradient(120deg,#0f172a,#1e293b);color:#fff;padding:22px 28px}
header h1{margin:0;font-size:20px;letter-spacing:.5px}
header .sub{color:#94a3b8;font-size:13px;margin-top:4px}
main{max-width:1100px;margin:0 auto;padding:24px 20px 60px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(340px,1fr));gap:18px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px;box-shadow:0 1px 2px rgba(15,23,42,.05)}
.card h2{margin:0 0 14px;font-size:15px;color:var(--brand);border-bottom:1px solid var(--line);padding-bottom:8px}
form{display:grid;gap:8px}
input,button{font-size:14px;padding:8px 10px;border-radius:8px;border:1px solid var(--line)}
input:focus{outline:2px solid var(--brand);border-color:transparent}
button{cursor:pointer;border:none}
button.primary{background:var(--brand);color:#fff;font-weight:600}
button.primary:hover{background:#1d4ed8}
button.danger{background:#fef2f2;color:var(--err);border:1px solid #fecaca}
button.ghost{background:#f8fafc;border:1px solid var(--line);color:var(--ink)}
table{width:100%;border-collapse:collapse;font-size:13px;margin-top:10px}
th,td{text-align:left;padding:8px 6px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-weight:600;text-transform:uppercase;font-size:11px;letter-spacing:.4px}
td code{background:#f1f5f9;padding:2px 5px;border-radius:5px;font-size:12px;word-break:break-all}
.badge{display:inline-block;padding:2px 9px;border-radius:999px;font-size:11px;font-weight:700}
.badge.ok{background:#dcfce7;color:var(--ok)}
.badge.no{background:#f1f5f9;color:var(--muted)}
.badge.off{background:#fee2e2;color:var(--err)}
.empty{color:var(--muted);font-size:13px;padding:8px 0}
.mono{font-family:ui-monospace,Consolas,monospace}
.toast{position:fixed;bottom:22px;right:22px;background:#0f172a;color:#fff;padding:10px 16px;
       border-radius:10px;font-size:13px;opacity:0;transform:translateY(8px);transition:.25s;z-index:9}
.toast.show{opacity:1;transform:none}
"""

_HTML_TEMPLATE = """<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AtlasAI — Administración local</title>
<style>{CSS}</style></head><body>
<header>
  <h1>AtlasAI — Panel de administración</h1>
  <div class="sub">Sin LLM · cambios en <code>atlas_config.json</code> · los MCPs se aplican al reiniciar el gateway</div>
</header>
<main>
<div class="grid">
  <div class="card"><h2>Proveedores (API keys)</h2>
    <form data-ep="/api/add-provider"><input name="name" placeholder="deepseek | claude | gemini | ...">
      <input name="api_key" type="password" placeholder="API key (si se deja vacía, se pide por consola)">
      <input name="base_url" placeholder="base_url (opcional)"><button class="primary">Guardar proveedor</button></form>
    <div id="providers" class="empty">Cargando...</div></div>

  <div class="card"><h2>Skills</h2>
    <form data-ep="/api/add-skill"><input name="name_or_path" placeholder="ruta o nombre del skill">
      <button class="primary">Registrar skill</button></form>
    <div id="skills" class="empty">Cargando...</div></div>

  <div class="card"><h2>Agentes</h2>
    <form data-ep="/api/add-agent"><input name="name" placeholder="nombre del agente">
      <input name="model" placeholder="modelo (llama3.2, gpt-4o, ...)">
      <input name="ruta" placeholder="ruta de carpeta (opcional)"><button class="primary">Registrar agente</button></form>
    <div id="agents" class="empty">Cargando...</div></div>

  <div class="card"><h2>MCPs del gateway</h2>
    <form data-ep="/api/use-mcp"><input name="names" placeholder="all o qgis, obsidian, mi-mcp">
      <button class="primary">Activar MCPs</button></form>
    <div id="mcps" class="empty">Cargando...</div></div>

  <div class="card"><h2>Obsidian</h2>
    <form data-ep="/api/set-obsidian"><input name="url" placeholder="URL del plugin MCP (http://127.0.0.1:27200/mcp)">
      <input name="token" type="password" placeholder="API key del plugin Obsidian">
      <button class="primary">Guardar conexión</button></form>
    <div id="obsidian" class="empty">Cargando...</div></div>

  <div class="card" style="grid-column:1/-1"><h2>Workspaces (carpetas de proyecto)</h2>
    <form data-ep="/api/add-workspace"><input name="name" placeholder="nombre (ej. mi_proyecto)">
      <input name="path" placeholder="ruta de la carpeta de trabajo (absoluta)">
      <button class="primary">Cargar y escanear</button></form>
    <div id="workspaces" class="empty">Cargando...</div></div>

  <div class="card" style="grid-column:1/-1"><h2>Conexiones PostGIS</h2>
    <p class="empty">Registra servidores PostgreSQL/PostGIS para que el LLM los consulte. El LLM las verá con <code>postgis_conn_list</code>.</p>
    <form data-ep="/api/add-postgis"><input name="name" placeholder="nombre (ej. mi_postgres)">
      <input name="host" placeholder="host (localhost)" value="localhost">
      <input name="port" type="number" placeholder="puerto" value="5432">
      <input name="user" placeholder="usuario (postgres)" value="postgres">
      <input name="password" type="password" placeholder="contraseña (opcional)">
      <input name="dbname" placeholder="base de datos" value="postgis_db">
      <button class="primary">Registrar conexión</button></form>
    <div id="postgis" class="empty">Cargando...</div></div>

  <div class="card" style="grid-column:1/-1"><h2>Sistema</h2>
    <p class="empty">MCPs activos: <code id="use_mcps">-</code></p>
    <button class="danger" id="btn-install">Instalar dependencias (uv sync)</button></div>
</div>
</main>
<div class="toast" id="toast"></div>
<script>
const $=s=>document.querySelector(s);
let state={};
function toast(m){const t=$('#toast');t.textContent=m;t.classList.add('show');setTimeout(()=>t.classList.remove('show'),2200)}
async function api(ep,data={}){const body=new URLSearchParams(data).toString();const r=await fetch(ep,{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body});return r.json()}
function badge(ok){return ok?'<span class="badge ok">SÍ</span>':'<span class="badge no">no</span>'}
function row(n,cols,delEp,delKey){return `<tr><td><b>${n}</b></td>${cols}<td><button class="danger" data-ep="${delEp}" data-key="${delKey}">Eliminar</button></td></tr>`}
function render(){
  $('#providers').innerHTML = state.providers.length?`<table><tr><th>Nombre</th><th>Key</th><th>Base URL</th><th></th></tr>`+
    state.providers.map(p=>row(p.name,`<td>${badge(p.set)}</td><td><code>${p.base_url||'-'}</code></td>`,'/api/rm-provider','name')).join('')+'</table>':'<div class="empty">Sin proveedores</div>';
  $('#skills').innerHTML = state.skills.length?`<table><tr><th>Skill</th><th>Activo</th><th></th></tr>`+
    state.skills.map(s=>row(s.name,`<td>${badge(s.active)}</td>`,'/api/rm-skill','name')).join('')+'</table>':'<div class="empty">Sin skills</div>';
  $('#agents').innerHTML = state.agents.length?`<table><tr><th>Agente</th><th>Modelo</th><th></th></tr>`+
    state.agents.map(a=>row(a.name,`<td><code>${a.model||'-'}</code></td>`,'/api/rm-agent','name')).join('')+'</table>':'<div class="empty">Sin agentes</div>';
  $('#mcps').innerHTML = state.mcps.length?`<table><tr><th>MCP</th><th>Activo</th><th>Entry</th><th></th></tr>`+
    state.mcps.map(m=>row(m.name,`<td>${badge(m.active)}</td><td><code>${m.entry||'-'}</code></td>`,'/api/rm-mcp','name')).join('')+'</table>':'<div class="empty">Sin MCPs instalados</div>';
  $('#obsidian').innerHTML = `<p class="empty">URL: <code>${state.obsidian.url||'-'}</code><br>Token: ${badge(state.obsidian.token_set)}</p>`;
  $('#use_mcps').textContent = state.use_mcps.join(', ') || '-';
  $('#workspaces').innerHTML = state.workspaces.length
    ? `<table><tr><th>Workspace</th><th>Ruta</th><th>Catálogo</th><th>Escaneado</th><th></th><th></th></tr>`+
      state.workspaces.map(w=>{
        const counts=Object.entries(w.counts).filter(([,v])=>v).map(([k,v])=>`${k}:${v}`).join(', ')||'-';
        return `<tr data-ws="${w.name}"><td><b>${w.name}</b></td><td><code>${w.path}</code></td>
          <td class="ws-cat mono">${counts}</td><td>${w.scanned_at||'-'}</td>
          <td><button class="ghost" data-ep="/api/rescan-workspace">Rescanear</button></td>
          <td><button class="danger" data-ep="/api/rm-workspace">Eliminar</button></td></tr>`;
      }).join('')+'</table>'
    : '<div class="empty">Sin workspaces cargados. Registra tu carpeta de trabajo aquí y Atlas la escaneará automáticamente (sin LLM).</div>';
  $('#postgis').innerHTML = state.postgis_conns.length
    ? `<table><tr><th>Nombre</th><th>Host</th><th>Puerto</th><th>Usuario</th><th>BD</th><th>Pass</th><th></th></tr>`+
      state.postgis_conns.map(p=>row(p.name,
        `<td><code>${p.host||'-'}</code></td><td>${p.port||'-'}</td><td>${p.user||'-'}</td>
         <td><code>${p.dbname||'-'}</code></td><td>${badge(p.password_set)}</td>`,
        '/api/rm-postgis','name')).join('')+'</table>'
    : '<div class="empty">Sin conexiones PostGIS registradas. Configura una aquí y el LLM podrá consultarla con postgis_conn_query.</div>';
}
document.querySelectorAll('form[data-ep]').forEach(f=>f.addEventListener('submit',async e=>{
  e.preventDefault();const data=Object.fromEntries(new FormData(f));const res=await api(f.dataset.ep,data);
  toast(res.error||'Guardado');f.reset();await refresh();
}));
document.body.addEventListener('click',async e=>{
  const b=e.target.closest('button[data-ep]');
  if(!b)return;const ep=b.dataset.ep,key=b.dataset.key,name=key?b.parentElement.parentElement.cells[0].innerText:null;
  if(name&&ep.startsWith('/api/rm-')&&!confirm('¿Eliminar '+name+'?'))return;
  const res=await api(ep,key?{[key]:name}:{name:name||''});toast(res.error||'Listo');await refresh();
});
$('#btn-install').addEventListener('click',async()=>{if(!confirm('¿Ejecutar uv sync?'))return;const res=await api('/api/install');toast(res.error||'Instalación completada')});
async function refresh(){state=await(await fetch('/api/state')).json();render()}
refresh();
</script></body></html>"""

_PAGE = _HTML_TEMPLATE.replace("{CSS}", _CSS)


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