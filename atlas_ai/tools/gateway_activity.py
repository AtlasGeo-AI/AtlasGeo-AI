# ==============================================================================
# SCRIPT_ID: tools_gateway_activity
# DESCRIPTION: Parsea gateway.log para reconstruir el estado de los backends y
#   la actividad reciente del gateway (Fase 2.3/7.2). El gateway corre en un
#   proceso aparte tanto de la WebUI como de la CLI (ver
#   obsidian/AtlasAI/Memoria/errores_frecuentes.md) — `atlas_ai.core.event_bus.
#   EventBus` ya escribe cada evento en gateway.log con un formato reconocible;
#   esta función lo reconstruye en datos estructurados reutilizables por
#   CUALQUIER vista (WebUI: tarjetas de estado; CLI: `atlas-ai gateway status`),
#   sin necesitar ningún canal nuevo entre procesos.
# INPUTS: {}
# OUTPUTS: {"dict": "backends: {name: {status, last_seen, tools}}, activity: [...]"}
# DEPENDENCIES: [atlas_ai.paths]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import re
from typing import Any

from atlas_ai.paths import logs_dir

_LINE_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) - \S+ - \S+ - \[gateway\] (?P<rest>.*)$"
)
_UP_RE = re.compile(r"^'(?P<server>[\w.-]+)' up \((?P<tools>\d+) herramientas\)$")
_DOWN_RE = re.compile(r"^'(?P<server>[\w.-]+)' down \(rc=(?P<rc>[^)]*)\)(?::\s*(?P<reason>.*))?$")
_CALL_RE = re.compile(
    r"^call_tool '(?P<tool>[^']+)' -> '(?P<server>[\w.-]+)' \((?P<state>ok|fail|circuito abierto), (?P<ms>[\d.]+)ms\)$"
)

_MAX_ACTIVITY = 30


def gateway_activity(tail_lines: int = 1000) -> dict[str, Any]:
    """Reconstruye {backends, activity} leyendo las últimas `tail_lines` de
    gateway.log. Nunca lanza: si el log no existe (gateway nunca corrió en
    este perfil), devuelve estructuras vacías.

    ``backends[name]`` incluye, además de status/last_seen/tools, un bloque
    ``calls`` agregado sobre TODA la ventana leída (no solo los últimos
    ``_MAX_ACTIVITY`` del feed): total, éxitos, errores y latencia media —
    la base de datos del dashboard de salud (Fase 7)."""
    path = logs_dir() / "gateway.log"
    backends: dict[str, dict[str, Any]] = {}
    activity: list[dict[str, Any]] = []
    call_stats: dict[str, dict[str, float]] = {}

    if not path.exists():
        return {"backends": backends, "activity": activity}

    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-tail_lines:]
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
