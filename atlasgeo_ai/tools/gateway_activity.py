"""Parsea gateway.log para reconstruir el estado de los backends y la actividad reciente del gateway. El gateway
corre en un proceso aparte tanto de la WebUI como de la CLI — `atlasgeo_ai.core.event_bus. EventBus` ya
escribe cada evento en gateway.log con un formato reconocible; esta función lo reconstruye en datos
estructurados reutilizables por CUALQUIER vista (WebUI: tarjetas de estado; CLI: `atlasgeo gateway status`),
sin necesitar ningún canal nuevo entre procesos."""

from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any

from atlasgeo_ai.core.activity_store import read_events, read_tool_usage
from atlasgeo_ai.paths import gateway_log_path

log = logging.getLogger(__name__)

_LINE_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) - \S+ - \S+ - \[gateway\] (?P<rest>.*)$"
)
_UP_RE = re.compile(r"^'(?P<server>[\w.-]+)' up \((?P<tools>\d+) herramientas\)$")
_DOWN_RE = re.compile(r"^'(?P<server>[\w.-]+)' down \(rc=(?P<rc>[^)]*)\)(?::\s*(?P<reason>.*))?$")
_CALL_RE = re.compile(
    r"^call_tool '(?P<tool>[^']+)' -> '(?P<server>[\w.-]+)' \((?P<state>ok|fail|circuito abierto), (?P<ms>[\d.]+)ms\)(?::\s*(?P<error>.*))?$"
)

_MAX_ACTIVITY = 30


# clientInfo.name que declara cada cliente MCP -> nombre que entiende el usuario (se busca por fragmento, sin
# distinguir mayusculas; el primero que coincida gana). Solo "local-agent-mode" esta verificado en esta instalacion;
# el resto son los nombres habituales de cada cliente. Lo desconocido se muestra tal cual.
_CLIENT_LABELS: tuple[tuple[str, str], ...] = (
    ("local-agent-mode", "Claude"),
    ("claude-code", "Claude Code"),
    ("claude", "Claude"),
    ("codex", "Codex (ChatGPT)"),
    ("chatgpt", "ChatGPT"),
    ("openai", "ChatGPT"),
    ("antigravity", "Antigravity"),
    ("agy", "Antigravity"),
    ("gemini", "Gemini"),
    ("opencode", "OpenCode"),
    ("cursor", "Cursor"),
    ("cline", "Cline"),
    ("qwen", "Qwen"),
    ("copilot", "Copilot"),
    ("aider", "Aider"),
    ("hermes", "Hermes"),
    ("vscode", "VS Code"),
)


def client_label(raw: str | None) -> str:
    """Nombre legible del cliente LLM a partir del clientInfo.name del protocolo MCP."""
    name = str(raw or "").strip()
    low = name.lower()
    for fragment, label in _CLIENT_LABELS:
        if fragment in low:
            return label
    return name or "cliente"


_STALE_RUNNING_S = 15 * 60  # una llamada "en ejecución" sin cierre tras 15 min se descarta


def _parse_ts(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace(" ", "T"))
    except ValueError:
        return None


def from_events(
    events: list[dict[str, Any]], now: datetime | None = None, max_jobs: int = 12
) -> dict[str, Any]:
    """Estado del workflow a partir del JSONL de eventos del gateway (F1):
    backends, llamadas EN EJECUCIÓN, actividad terminada y jobs con sus pasos."""
    now = now or datetime.now()
    backends: dict[str, dict[str, Any]] = {}
    call_stats: dict[str, dict[str, float]] = {}
    running: dict[str, dict[str, Any]] = {}
    activity: list[dict[str, Any]] = []
    jobs: dict[str, dict[str, Any]] = {}
    sessions: dict[str, str] = {}      # sesion -> cliente LLM (client_seen; client_left la quita)

    for evt in events:
        name = evt.get("name")
        p = evt.get("payload") or {}
        if p.get("server") == _LOCAL and p.get("tool") in POSTGIS_LOCAL_TOOLS:
            p = {**p, "server": "postgis"}      # las tools nativas de PostGIS cuentan en su nodo, no en «local»
        ts = str(evt.get("ts", "")).replace("T", " ")

        if name == "daemon_started":
            sessions.clear()
            running.clear()
        elif name == "client_seen" and p.get("session"):
            sessions[str(p["session"])] = client_label(p.get("client"))
        elif name == "client_left":
            sessions.pop(str(p.get("session")), None)

        if name in ("backend_up", "backend_down"):
            # Si el backend se reinicio o cayo, sus llamadas pendientes ya no pueden terminar: no se quedan "pegadas".
            for k, r in list(running.items()):
                if r.get("server") == p.get("server"):
                    running.pop(k, None)
        if name == "tool_cancelled":
            # Descartada por el usuario: una llamada concreta, todas las de un servidor o todas.
            if p.get("call_id"):
                running.pop(p["call_id"], None)
            for k, r in list(running.items()):
                if p.get("server") and r.get("server") == p["server"]:
                    running.pop(k, None)
                elif not p.get("call_id") and not p.get("server"):
                    running.pop(k, None)
        if name == "backend_up":
            backends[p.get("server", "?")] = {"status": "up", "last_seen": ts, "tools": int(p.get("tools") or 0)}
        elif name == "backend_down":
            srv = p.get("server", "?")
            backends[srv] = {
                "status": "down", "last_seen": ts,
                "tools": backends.get(srv, {}).get("tools", 0),
                "reason": (str(p.get("reason") or "").strip() or None),
            }
        elif name == "tool_started":
            running[p.get("call_id") or f"{p.get('server')}:{p.get('tool')}:{ts}"] = {
                "call_id": p.get("call_id"), "server": p.get("server"), "tool": p.get("tool"),
                "started_at": ts, "arg_keys": p.get("arg_keys") or [], "detail": p.get("detail") or "", "client": client_label(p.get("client")) if p.get("client") else None,
            }
        elif name == "tool_called":
            key = p.get("call_id")
            if key in running:
                running.pop(key, None)
            else:  # eventos sin call_id (versiones previas): cierra la más antigua igual
                for k, r in list(running.items()):
                    if r["server"] == p.get("server") and r["tool"] == p.get("tool"):
                        running.pop(k, None)
                        break
            state = "ok" if p.get("success") else ("circuito abierto" if p.get("circuit_open") else "fail")
            ms = float(p.get("duration_ms") or 0)
            server = p.get("server", "?")
            activity.append({
                "ts": ts, "tool": p.get("tool"), "server": server, "state": state,
                "duration_ms": ms, "error": p.get("error"),
                "client": client_label(p.get("client")) if p.get("client") else None,
            })
            st = call_stats.setdefault(server, {"total": 0, "success": 0, "error": 0, "total_ms": 0.0})
            st["total"] += 1
            st["total_ms"] += ms
            st["success" if state == "ok" else "error"] += 1
        elif name == "job_started":
            jobs[p["id"]] = {
                "id": p["id"], "name": p.get("name", "?"), "status": "running",
                "steps": [], "started_at": ts, "finished_at": None, "error": None,
                "params": p.get("params") or {}, "sources": p.get("sources") or [],
                "output_files": [], "brain_node": None,
            }
        elif name == "job_step" and p.get("id") in jobs:
            steps = jobs[p["id"]]["steps"]
            existing = next((s_ for s_ in steps if s_["name"] == p.get("step")), None)
            if existing is None:
                existing = {"name": p.get("step"), "status": "running", "detail": ""}
                steps.append(existing)
            existing["status"] = p.get("status", existing["status"])
            existing["detail"] = p.get("detail", existing["detail"]) or ""
        elif name == "job_done" and p.get("id") in jobs:
            jobs[p["id"]].update(
                status=p.get("status", "success"), finished_at=ts, error=p.get("error"),
                output_files=p.get("output_files") or [],
                brain_node=p.get("brain_node"),
            )

    for server, st in call_stats.items():
        backends.setdefault(server, {"status": "up", "last_seen": None, "tools": len(POSTGIS_LOCAL_TOOLS) if server == "postgis" else 0})
        backends[server]["calls"] = {
            "total": int(st["total"]), "success": int(st["success"]), "error": int(st["error"]),
            "avg_latency_ms": round(st["total_ms"] / st["total"], 1) if st["total"] else 0.0,
        }

    live: list[dict[str, Any]] = []
    for r in running.values():
        started = _parse_ts(r["started_at"])
        elapsed = (now - started).total_seconds() if started else 0.0
        if elapsed > _STALE_RUNNING_S:
            continue
        live.append({**r, "elapsed_s": round(max(elapsed, 0.0), 1)})

    job_list = list(jobs.values())[-max_jobs:][::-1]
    for j in job_list:
        a, b = _parse_ts(j["started_at"]), _parse_ts(j["finished_at"]) or now
        j["duration_s"] = round((b - a).total_seconds(), 1) if a else None

    clients: dict[str, dict[str, Any]] = {}
    for client in sessions.values():
        clients.setdefault(client, {"name": client, "sessions": 0, "running": 0})["sessions"] += 1
    for r in live:
        if r.get("client") in clients:
            clients[r["client"]]["running"] += 1

    return {
        "backends": backends,
        "clients": sorted(clients.values(), key=lambda c: c["name"]),
        "activity": activity[-_MAX_ACTIVITY:][::-1],
        "running": live,
        "jobs": job_list,
        "source": "events",
    }


_from_events = from_events      # alias historico (tests y llamadores previos)


# Backends que el gateway solo registra si el usuario los configuro. Se muestran siempre en el workflow para que
# se vea que existen y que les falta (antes solo aparecian tras arrancar el gateway y con configuracion hecha).
_OPTIONAL_BACKENDS = {
    "postgis": "sin configurar (credenciales POSTGRES_* o conexiones en Bases de datos)",
    "arcgispro": "sin configurar (ArcGIS Pro: atlasgeo install arcgis)",
    "metashape": "sin configurar (Agisoft Metashape no detectado: instalalo o define METASHAPE_EXE)",
    "envi": "sin configurar (ENVI / IDL)",
    "rustgis": "sin configurar (rustgis-cli: atlasgeo install rustgis o RUSTGIS_CLI_PATH)",
    "supabase": "sin configurar (token + proyecto en la vista Supabase)",
}
_LOCAL = "__local__"
# Tools nativas del gateway que sirven PostGIS con las conexiones registradas en la WebUI (sin proceso MCP propio).
POSTGIS_LOCAL_TOOLS = ("postgis_conn_list", "postgis_conn_schema", "postgis_conn_query", "db_migrate", "enable_extension")
_CATALOG_TTL_S = 20.0
# (instante, backends, si el registro de servidores se pudo leer)
_catalog_cache: tuple[float, dict[str, dict[str, Any]], bool] | None = None


def catalog_backends() -> dict[str, dict[str, Any]]:
    """Backends que existen en esta instalacion, tengan o no el gateway arrancado.

    `status`: "idle" (configurado, aun sin eventos) o "unconfigured" (falta configuracion). Nunca lanza."""
    global _catalog_cache
    import time

    now = time.monotonic()
    if _catalog_cache and now - _catalog_cache[0] < _CATALOG_TTL_S:
        return _catalog_cache[1]
    out: dict[str, dict[str, Any]] = {
        _LOCAL: {"status": "idle", "tools": 0, "last_seen": None, "note": "herramientas locales del gateway"},
    }
    registry_read = False
    try:
        from atlasgeo_ai.gateway.config import get_server_registry

        for spec in get_server_registry():
            out[spec.name] = {"status": "idle", "tools": 0, "last_seen": None, "note": spec.description[:80]}
        registry_read = True
    except Exception:  # noqa: BLE001 - config ilegible: se muestra al menos lo opcional
        log.debug("config ilegible: se muestra al menos lo opcional", exc_info=True)
    try:                # conexiones PostGIS registradas en la WebUI: las sirven las tools nativas postgis_conn_*
        from atlasgeo_ai.databases.postgis import registered_conns

        if registered_conns():
            out.setdefault("postgis", {"status": "idle", "tools": len(POSTGIS_LOCAL_TOOLS), "last_seen": None,
                                       "note": "conexiones PostGIS registradas (postgis_conn_*)"})
    except Exception:  # noqa: BLE001
        log.debug("catalog_backends: fallo no critico ignorado", exc_info=True)
    for name, note in _OPTIONAL_BACKENDS.items():
        out.setdefault(name, {"status": "unconfigured", "tools": 0, "last_seen": None, "note": note})
    _catalog_cache = (now, out, registry_read)
    return out


def known_backends() -> set[str] | None:
    """Nombres de los backends que existen hoy en esta instalacion; None si el registro de servidores no se pudo
    leer (entonces no se puede saber cuales se retiraron)."""
    backends = catalog_backends()
    return set(backends) if _catalog_cache and _catalog_cache[2] else None


def _with_catalog(data: dict[str, Any]) -> dict[str, Any]:
    """Anade al estado los backends del catalogo que aun no tienen eventos (sin pisar los reales) y quita los que
    solo quedan en eventos viejos de un servidor que ya no existe."""
    backends = data.setdefault("backends", {})
    known = known_backends()
    if known is not None:
        for name in [name for name in backends if name not in known]:
            del backends[name]
    for name, info in catalog_backends().items():
        backends.setdefault(name, dict(info))
    return data


def gateway_activity(tail_lines: int = 1000) -> dict[str, Any]:
    """Estado del gateway para WebUI/CLI. Prefiere el JSONL de eventos (tiene
    llamadas en ejecución y jobs); si no existe, cae al parseo de gateway.log.
    Siempre incluye el catalogo de backends: el workflow no depende de haber arrancado el gateway."""
    events = read_events()
    if events:
        data = from_events(events)
        if data["backends"] or data["activity"] or data["running"] or data["jobs"]:
            data["usage"] = read_tool_usage()
            return _with_catalog(data)
    data = _from_log(tail_lines)
    data.setdefault("running", [])
    data.setdefault("jobs", [])
    data.setdefault("source", "log")
    data["usage"] = read_tool_usage()
    return _with_catalog(data)


def _tail_lines(path: Any, n: int, *, block: int = 64 * 1024, max_bytes: int = 8 * 1024 * 1024) -> list[str]:
    """Ultimas `n` lineas del archivo leyendo bloques desde el final (sin cargar un log de GB entero).

    Lee a lo sumo `max_bytes`; si la linea cortada al inicio de la ventana es parcial, se descarta."""
    if n <= 0:
        return []
    with open(path, "rb") as fh:
        size = fh.seek(0, 2)
        pos, data = size, b""
        while pos > 0 and data.count(b"\n") <= n and len(data) < max_bytes:
            step = min(block, pos)
            pos -= step
            fh.seek(pos)
            data = fh.read(step) + data
    lines = data.decode("utf-8", errors="replace").splitlines()
    if pos > 0 and lines:
        lines = lines[1:]          # primera linea posiblemente cortada
    return lines[-n:]


def _from_log(tail_lines: int = 1000) -> dict[str, Any]:
    """Reconstruye {backends, activity} leyendo las últimas `tail_lines` de
    gateway.log. Nunca lanza: si el log no existe (gateway nunca corrió en
    este perfil), devuelve estructuras vacías.

    ``backends[name]`` incluye, además de status/last_seen/tools, un bloque
    ``calls`` agregado sobre TODA la ventana leída (no solo los últimos
    ``_MAX_ACTIVITY`` del feed): total, éxitos, errores y latencia media —
    la base de datos del dashboard de salud."""
    path = gateway_log_path()
    backends: dict[str, dict[str, Any]] = {}
    activity: list[dict[str, Any]] = []
    call_stats: dict[str, dict[str, float]] = {}

    if not path.exists():
        return {"backends": backends, "activity": activity}

    try:
        lines = _tail_lines(path, tail_lines)
    except OSError:
        return {"backends": backends, "activity": activity}

    for line in lines:
        m = _LINE_RE.match(line)
        if not m:
            continue
        ts, rest = m.group("ts"), m.group("rest")

        m_up = _UP_RE.match(rest)
        if m_up:
            backends[m_up.group("server")] = {
                "status": "up", "last_seen": ts, "tools": int(m_up.group("tools")),
            }
            continue

        m_down = _DOWN_RE.match(rest)
        if m_down:
            name = m_down.group("server")
            prev_tools = backends.get(name, {}).get("tools", 0)
            backends[name] = {
                "status": "down", "last_seen": ts, "tools": prev_tools,
                "reason": (m_down.group("reason") or "").strip() or None,
            }
            continue

        m_call = _CALL_RE.match(rest)
        if m_call:
            server = m_call.group("server")
            state = m_call.group("state")
            ms = float(m_call.group("ms"))
            activity.append({
                "ts": ts, "tool": m_call.group("tool"), "server": server,
                "state": state, "duration_ms": ms,
            })
            stats = call_stats.setdefault(
                server, {"total": 0, "success": 0, "error": 0, "total_ms": 0.0}
            )
            stats["total"] += 1
            stats["total_ms"] += ms
            if state == "ok":
                stats["success"] += 1
            else:
                stats["error"] += 1

    for server, stats in call_stats.items():
        backends.setdefault(server, {"status": "up", "last_seen": None, "tools": 0})
        backends[server]["calls"] = {
            "total": int(stats["total"]),
            "success": int(stats["success"]),
            "error": int(stats["error"]),
            "avg_latency_ms": round(stats["total_ms"] / stats["total"], 1) if stats["total"] else 0.0,
        }

    return {"backends": backends, "activity": activity[-_MAX_ACTIVITY:][::-1]}
