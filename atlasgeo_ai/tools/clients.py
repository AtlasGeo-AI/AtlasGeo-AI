# ==============================================================================
# SCRIPT_ID: cli_clients
# DESCRIPTION: Motor de autodeteccion e instalacion de config (Fases 4 y 5).
#   Detecta los clientes LLM instalados (claude, claude-code, opencode, cursor, antigravity,
#   gemini, qwen, codex, cline, copilot, aider, hermes), construye el JSON MCP
#   del gateway y lo escribe en el archivo de config de cada cliente detectado
#   (modo automatico) o deja el JSON listo para pegar (modo manual). Cada
#   cliente usa SU formato real de config:
#     - JSON  : mcpServers  (claude, cursor, antigravity, gemini, qwen, cline, copilot)
#     - JSON  : mcp con type local + command array + environment + enabled (opencode,
#               esquema PROPIO distinto del resto; config en opencode.json, no mcp.json)
#     - TOML  : [mcp_servers.NAME]  (codex)
#     - YAML  : mcp_servers: / mcp-servers-file:  (hermes, aider)
#   Todo determinista, sin LLM.
# INPUTS: {"runner": "venv|uv"}
# OUTPUTS: {"dict": "clientes detectados + rutas escritas"}
# DEPENDENCIES: [pathlib, shutil, json, tomllib]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

from atlasgeo_ai.paths import repo_root
from atlasgeo_ai.tools.config_store import atomic_write_text, file_lock

REPO_ROOT = repo_root()
GATEWAY_PATH = REPO_ROOT / "atlasgeo_ai" / "main.py"

GATEWAY_NAME = "atlasgeo-gateway"


def _home() -> Path:
    return Path.home()


def _base_env() -> dict[str, str]:
    return {
        "PYTHONPATH": str(REPO_ROOT),
    }


def _launch(runner: str) -> tuple[str, list[str]]:
    """Comando portable del gateway. Prioridad: entry point instalado
    (atlasgeo-gateway[.exe] junto al intérprete o en el PATH) -> uv run -> python + main.py.
    Así la ruta se resuelve sola en cualquier máquina/OS."""
    entry = _installed_console_script("atlasgeo-gateway")
    if entry is not None:
        return str(entry), []
    on_path = shutil.which("atlasgeo-gateway")
    if on_path is not None:
        return on_path, []
    if runner == "uv":
        uv = shutil.which("uv")
        if uv is None:
            raise SystemExit(
                "uv no está en el PATH. Instálalo con 'uv tool install <proyecto>' "
                "(Windows: irm https://astral.sh/uv/install.ps1 | iex; "
                "Linux/macOS: curl -LsSf https://astral.sh/uv/install.sh | sh)"
            )
        return uv, ["run", "--quiet", str(GATEWAY_PATH)]
    return sys.executable or "python", [str(GATEWAY_PATH)]


def _installed_console_script(name: str) -> Path | None:
    """Devuelve el entry point instalado junto al intérprete actual (o None)."""
    scripts = Path(sys.executable).parent
    for suffix in (".exe", ""):
        cand = scripts / f"{name}{suffix}"
        if cand.is_file():
            return cand
    return None


def build_gateway_mcp(runner: str = "venv") -> dict[str, Any]:
    """JSON MCP del gateway (un solo MCP que orquesta los backends).
    Formato portable probado: command + args + env (sin cwd/description)."""
    command, args = _launch(runner)
    return {
        "mcpServers": {
            GATEWAY_NAME: {
                "command": command,
                "args": args,
                "env": _base_env(),
            }
        }
    }


def build_client_payload(client: str, runner: str = "venv") -> dict[str, Any]:
    """JSON exacto que se escribiría en la config de 'client', con SU esquema:
    opencode -> {"mcp": {..., type local + command array + environment + enabled}};
    el resto (claude, cursor, antigravity, gemini, ...) -> {"mcpServers": {...}}."""
    spec = CLIENTS[client]
    server = _json_payload_server(build_gateway_mcp(runner))
    if spec.get("mcp_key") == "mcp":
        return {"mcp": {GATEWAY_NAME: _opencode_server_entry(server)}}
    return {"mcpServers": {GATEWAY_NAME: server}}


# ---- Candidatos de ubicación del archivo de config por cliente ---------------

CLAUDE_DESKTOP_CONFIG = "claude_desktop_config.json"
# Carpetas de config que crea Claude Desktop, relativas a %LOCALAPPDATA%, segun la version (<hash> = id del editor):
#   Claude-Data\claude_<hash>\                         version nueva
#   Packages\Claude_<hash>\LocalCache\Roaming\Claude\  paquete de Microsoft Store con %APPDATA% virtualizado
_CLAUDE_LOCAL_CONFIG_DIRS = ("Claude-Data/claude_*", "Packages/Claude_*/LocalCache/Roaming/Claude")


def _claude_classic_dir() -> Path:
    """Carpeta clasica de config de Claude Desktop en este sistema."""
    apdata = os.getenv("APPDATA")
    if apdata:
        return Path(apdata) / "Claude"
    if sys.platform == "darwin":
        return _home() / "Library" / "Application Support" / "Claude"
    return _home() / ".config" / "Claude"


def _claude_app_dirs() -> list[Path]:
    """Carpetas de config que la propia app de Claude Desktop creo en esta maquina (puede haber mas de una si se
    paso de una version a otra)."""
    dirs = [_claude_classic_dir()]
    local = os.getenv("LOCALAPPDATA")
    if local:
        for pattern in _CLAUDE_LOCAL_CONFIG_DIRS:
            try:
                dirs.extend(sorted(Path(local).glob(pattern)))
            except OSError:
                continue
    return [d for d in dirs if d.is_dir()]


def _claude_app_targets() -> list[Path]:
    """Config de cada instalacion de Claude Desktop presente: el gateway se escribe en todas."""
    return [d / CLAUDE_DESKTOP_CONFIG for d in _claude_app_dirs()]


def _claude_targets() -> list[Path]:
    """Las de las instalaciones presentes primero; despues la clasica aunque aun no exista."""
    return list(dict.fromkeys([*_claude_app_targets(), _claude_classic_dir() / CLAUDE_DESKTOP_CONFIG]))


def _claude_install_dirs() -> list[Path]:
    """Instalador clasico de Claude Desktop (fuera del PATH)."""
    local = os.getenv("LOCALAPPDATA")
    return [Path(local) / "AnthropicClaude"] if local else []


def _claude_code_targets() -> list[Path]:
    """Claude Code guarda sus servidores MCP de usuario en ~/.claude.json (clave mcpServers)."""
    return [_home() / ".claude.json"]


def _opencode_targets() -> list[Path]:
    """opencode global (~/.opencode/opencode.json, legacy) y moderno
    (~/.config/opencode/opencode.json), más el project-level .opencode/opencode.json.
    NOTA: el esquema MCP de opencode difiere del resto (mcp -> type local + command array)."""
    return [
        _home() / ".opencode" / "opencode.json",
        _home() / ".config" / "opencode" / "opencode.json",
        REPO_ROOT / ".opencode" / "opencode.json",
    ]


def _cursor_targets() -> list[Path]:
    cands = [
        _home() / ".cursor" / "mcp.json",
        REPO_ROOT / ".cursor" / "mcp.json",
    ]
    apdata = os.getenv("APPDATA")
    if apdata:
        cands.append(Path(apdata) / "Cursor" / "User" / "mcp.json")
    return cands


def _antigravity_targets() -> list[Path]:
    """Google unificó su ecosistema: antigravity-cli, antigravity-ide y gemini
    comparten el MISMO JSON en ~/.gemini/config/mcp_config.json."""
    return [
        _home() / ".gemini" / "config" / "mcp_config.json",
        _home() / ".antigravity" / "config.json",
        REPO_ROOT / ".antigravity" / "config.json",
    ]


def _gemini_targets() -> list[Path]:
    """Gemini CLI: mcp_config.json (formato mcpServers, igual que Claude Desktop)."""
    return [
        _home() / ".gemini" / "config" / "mcp_config.json",
        _home() / ".gemini" / "settings.json",
        REPO_ROOT / ".gemini" / "settings.json",
    ]


def _qwen_targets() -> list[Path]:
    return [
        _home() / ".qwen" / "settings.json",
        REPO_ROOT / ".qwen" / "settings.json",
    ]


def _codex_targets() -> list[Path]:
    codex_home = os.getenv("CODEX_HOME")
    base = [Path(codex_home) / "config.toml"] if codex_home else []
    return base + [
        _home() / ".codex" / "config.toml",
        REPO_ROOT / ".codex" / "config.toml",
    ]


def _cline_targets() -> list[Path]:
    return [_home() / ".cline" / "data" / "settings" / "cline_mcp_settings.json"]


def _copilot_targets() -> list[Path]:
    return [
        _home() / ".copilot" / "mcp-config.json",
        REPO_ROOT / ".mcp.json",
    ]


def _aider_targets() -> list[Path]:
    return [
        _home() / ".aider" / "mcp.json",
        _home() / ".aider.conf.yml",
    ]


def _local_programs() -> list[Path]:
    """Carpetas de instaladores por-usuario (Windows): Programs/<App>/bin y similares."""
    local = os.getenv("LOCALAPPDATA")
    if not local:
        return []
    root = Path(local)
    out = [root / "agy" / "bin"]
    programs = root / "Programs"
    if programs.is_dir():
        for app in programs.iterdir():
            if app.name.lower().startswith("antigravity"):
                out.extend([app, app / "bin"])
    return out


def _npm_global_dirs() -> list[Path]:
    apdata = os.getenv("APPDATA")
    return [Path(apdata) / "npm"] if apdata else []


def _hermes_targets() -> list[Path]:
    return [_home() / ".hermes" / "config.yaml"]


CLIENTS: dict[str, dict[str, Any]] = {
    "claude": {
        "label": "Claude Desktop",
        "targets": _claude_targets,
        "app_targets": _claude_app_targets,
        "bin_hint": ["Claude.exe"],             # `claude` en el PATH es Claude Code, otro cliente
        "extra_dirs": _claude_install_dirs,
        "store_packages": ["Claude"],
        "format": "json",
    },
    "claude-code": {
        "label": "Claude Code",
        "targets": _claude_code_targets,
        "bin_hint": ["claude"],
        "format": "json",
    },
    "opencode": {
        "label": "OpenCode CLI",
        "targets": _opencode_targets,
        "bin_hint": ["opencode"],
        "format": "json",
        "mcp_key": "mcp",
    },
    "cursor": {
        "label": "Cursor",
        "targets": _cursor_targets,
        "bin_hint": ["cursor", "Cursor.exe"],
        "format": "json",
    },
    "antigravity": {
        "label": "Antigravity",
        "targets": _antigravity_targets,
        "bin_hint": ["agy", "antigravity", "antigravity-ide"],
        "extra_dirs": _local_programs,
        "format": "json",
    },
    "gemini": {
        "label": "Gemini CLI",
        "targets": _gemini_targets,
        "bin_hint": ["gemini"],
        "extra_dirs": _npm_global_dirs,
        "format": "json",
    },
    "qwen": {
        "label": "Qwen Code",
        "targets": _qwen_targets,
        "bin_hint": ["qwen", "qwen-code"],
        "format": "json",
    },
    "codex": {
        "label": "OpenAI Codex",
        "targets": _codex_targets,
        "bin_hint": ["codex"],
        "extra_dirs": _npm_global_dirs,
        "store_packages": ["OpenAI.Codex"],
        "format": "toml",
    },
    "cline": {
        "label": "Cline",
        "targets": _cline_targets,
        "bin_hint": ["cline"],
        "format": "json",
    },
    "copilot": {
        "label": "GitHub Copilot CLI",
        "targets": _copilot_targets,
        "bin_hint": ["copilot", "github-copilot"],
        "format": "json",
    },
    "aider": {
        "label": "Aider",
        "targets": _aider_targets,
        "bin_hint": ["aider"],
        "format": "yaml",
        "sidecar": "mcp.json",
    },
    "hermes": {
        "label": "Hermes Agent",
        "targets": _hermes_targets,
        "bin_hint": ["hermes"],
        "format": "yaml",
    },
}

CLIENT_NAMES: tuple[str, ...] = tuple(CLIENTS)


def _which_in(names: list[str], dirs: list[Path]) -> bool:
    """True si algún nombre existe como ejecutable en las carpetas dadas (fuera del PATH)."""
    exts = (".exe", ".cmd", ".bat", "") if os.name == "nt" else ("",)
    return any((d / f"{n}{e}").is_file() for d in dirs for n in names for e in exts)


def _store_package_installed(packages: list[str]) -> bool:
    """Apps de Microsoft Store (MSIX): su binario no esta en el PATH; se consulta el registro de paquetes."""
    if os.name != "nt" or not packages:
        return False
    import subprocess

    names = ",".join(f"'{p}'" for p in packages)
    cmd = f"if (Get-AppxPackage -Name {names}) {{ 'yes' }}"
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
            capture_output=True, text=True, timeout=3,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return "yes" in out


def _binary_installed(spec: dict[str, Any]) -> bool:
    """Instalado = binario en el PATH, o en carpetas conocidas del instalador, o la app ya creo su carpeta de
    config, o paquete de Store."""
    if any(shutil.which(b) is not None for b in spec["bin_hint"]):
        return True
    extra = spec.get("extra_dirs")
    if extra and _which_in(spec["bin_hint"], extra()):
        return True
    app_targets = spec.get("app_targets")
    if app_targets and app_targets():
        return True
    return _store_package_installed(spec.get("store_packages", []))


def _write_targets(spec: dict[str, Any]) -> list[Path]:
    """Donde se escribe el gateway: en la config de cada instalacion presente (aunque el archivo aun no exista) o,
    sin ellas, en la primera config existente o la primera ruta conocida."""
    app_targets = spec.get("app_targets")
    found = app_targets() if app_targets else []
    if found:
        return found
    candidates = spec["targets"]()
    return [next((p for p in candidates if p.exists()), candidates[0])]


def _existing_configs(spec: dict[str, Any]) -> list[Path]:
    """Configs que ya existen y se leen o se limpian: todas las de las instalaciones presentes, o la primera."""
    return [p for p in _write_targets(spec) if p.is_file()]


def detect() -> dict[str, dict[str, Any]]:
    """Devuelve por cliente: detección de binario y ruta de config existente.

    Instalado = binario (PATH, carpetas conocidas o paquete de Store) o ya
    configurado con atlasgeo-gateway. Una carpeta de perfil suelta NO basta: se
    informa aparte como `possible` (sin escribir nada en silencio).
    """
    result: dict[str, dict[str, Any]] = {}
    for name, spec in CLIENTS.items():
        bin_found = _binary_installed(spec)
        config_path = next(iter(_existing_configs(spec)), None)
        result[name] = {
            "label": spec["label"],
            "format": spec.get("format", "json"),
            "bin_detected": bin_found,
            "installed": bin_found,
            "possible": bool(config_path) and not bin_found,
            "configured": _gateway_configured(name),
            "config_existing": str(config_path) if config_path else None,
            "candidates": [str(p) for p in spec["targets"]()],
        }
    return result


def _json_has_gateway(path: Path, key: str = "mcpServers") -> bool:
    """True si el archivo JSON tiene <key>.atlasgeo-gateway."""
    if not path.is_file():
        return False
    try:
        data = json.loads(_read_text(path))
    except (json.JSONDecodeError, OSError):
        return False
    return GATEWAY_NAME in data.get(key, {})


def _gateway_configured(name: str) -> bool:
    """True si 'atlasgeo-gateway' está realmente inyectado en la config del cliente."""
    spec = CLIENTS[name]
    if spec.get("sidecar"):
        return _json_has_gateway(_aider_mcp_json())
    return any(_has_gateway(spec, path) for path in _existing_configs(spec))


def _has_gateway(spec: dict[str, Any], path: Path) -> bool:
    fmt = spec.get("format", "json")
    try:
        text = _read_text(path)
    except OSError:
        return False
    if fmt == "toml":
        return f"[mcp_servers.{GATEWAY_NAME}]" in text
    if fmt == "yaml":
        return any(
            line.strip().startswith(f"{GATEWAY_NAME}:")
            for line in text.splitlines()
        )
    return _json_has_gateway(path, spec.get("mcp_key", "mcpServers"))


# ---------------------------------------------------------------------------
# Escritores por formato (JSON / TOML / YAML)
# ---------------------------------------------------------------------------

def _report(path: Path, servers: list[str]) -> dict[str, Any]:
    return {"path": str(path), "merged_servers": servers}


def _json_payload_server(payload: dict[str, Any]) -> dict[str, Any]:
    """Servidor gateway tal como se inserta en configs JSON (clave mcpServers)."""
    return dict(payload.get("mcpServers", {}).get(GATEWAY_NAME, {}))


# ---------------------------------------------------------------------------
# Cirugía de texto JSON: inserta/actualiza SOLO la propiedad atlasgeo-gateway,
# sin reformatear ni tocar el resto del archivo (regla: solo agregar).
# ---------------------------------------------------------------------------

def _leading(line: str) -> str:
    return line[: len(line) - len(line.lstrip(" \t"))]


def _is_key_line(stripped: str, key: str) -> bool:
    """True si la línea (stripped) es 'key': ... (con o sin comillas)."""
    if stripped.startswith(f'"{key}"'):
        rest = stripped[len(key) + 2:]
    elif stripped.startswith(f"'{key}'"):
        rest = stripped[len(key) + 2:]
    elif stripped.startswith(key + ":"):
        rest = stripped[len(key):]
    else:
        return False
    return rest.lstrip().startswith(":")


def _find_property_line(lines: list[str], key: str, start: int, end: int | None = None) -> int | None:
    end = len(lines) if end is None else end
    for i in range(start, min(end, len(lines))):
        if _is_key_line(lines[i].strip(), key):
            return i
    return None


def _find_open_brace(lines: list[str], row: int) -> tuple[int, int]:
    """Devuelve (fila, col) del '{' que abre el valor del par en 'row'."""
    col = lines[row].find(":") + 1
    j = row
    while j < len(lines):
        cur = lines[j]
        start = col if j == row else 0
        for k in range(start, len(cur)):
            if cur[k] == "{":
                return j, k
            if cur[k] == '"':
                k += 1
                while k < len(cur):
                    if cur[k] == "\\":
                        k += 1
                    elif cur[k] == '"':
                        break
                    k += 1
        col = 0
        j += 1
    raise ValueError("no se encontró el '{' del contenedor JSON")


def _json_block_end(lines: list[str], start_line: int, start_col: int) -> int:
    """Índice de línea del '}' que cierra el bloque abierto en (start_line, start_col)."""
    depth = 0
    in_str = False
    esc = False
    i = start_line
    while i < len(lines):
        line = lines[i]
        col = start_col if i == start_line else 0
        for c in line[col:]:
            if in_str:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    in_str = False
            else:
                if c == '"':
                    in_str = True
                elif c == "{":
                    depth += 1
                elif c == "}":
                    depth -= 1
                    if depth == 0:
                        return i
        i += 1
    raise ValueError("bloque JSON sin cerrar")


def _property_value_end(lines: list[str], pi: int) -> int:
    """Índice de línea del final del valor de la propiedad en la línea pi."""
    line = lines[pi]
    col = line.find(":") + 1
    while col < len(line) and line[col] in " \t":
        col += 1
    if col < len(line) and line[col] in "{[":
        return _json_block_end(lines, pi, col)
    return pi


def _detect_child_indent(lines: list[str], open_i: int, close_i: int, fallback: str) -> str:
    for i in range(open_i + 1, close_i):
        if lines[i].strip() and not lines[i].strip().startswith("}"):
            return _leading(lines[i])
    return fallback


def _root_close_line(lines: list[str]) -> int:
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].strip().startswith("}"):
            return i
    return len(lines) - 1


def _last_nonempty_index(lines: list[str], start: int, end: int) -> int | None:
    for i in range(min(end, len(lines)) - 1, start - 1, -1):
        if lines[i].strip():
            return i
    return None


def _find_next_nonempty(lines: list[str], start: int, end: int) -> int | None:
    for i in range(start, min(end, len(lines))):
        if lines[i].strip():
            return i
    return None


def _detect_json_unit(lines: list[str]) -> int:
    for ln in lines:
        if ln.strip() and ln[0] in " \t":
            return len(_leading(ln))
    return 2


def _render_gateway_block(server: dict[str, Any], unit: int) -> list[str]:
    """Bloque de la propiedad atlasgeo-gateway a columna 0 (command+args+env)."""
    i1 = " " * unit
    i2 = " " * (2 * unit)
    lines = [f'"{GATEWAY_NAME}": {{']
    lines.append(f'{i1}"command": {json.dumps(server.get("command", ""), ensure_ascii=False)},')
    if server.get("env"):
        lines.append(f'{i1}"args": {json.dumps(server.get("args") or [], ensure_ascii=False)},')
        lines.append(f'{i1}"env": {{')
        for key, value in server["env"].items():
            lines.append(f'{i2}"{key}": {json.dumps(str(value), ensure_ascii=False)}')
        lines.append(f"{i1}}}")
    else:
        lines.append(f'{i1}"args": {json.dumps(server.get("args") or [], ensure_ascii=False)}')
    lines.append("}")
    return lines


def _opencode_server_entry(server: dict[str, Any]) -> dict[str, Any]:
    """Traduce el server gateway (command+args+env) al esquema de opencode:
    type local + command (array con command y args) + environment + enabled."""
    entry: dict[str, Any] = {
        "type": "local",
        "command": [server.get("command", "")] + list(server.get("args") or []),
        "enabled": True,
    }
    if server.get("env"):
        entry["environment"] = dict(server["env"])
    return entry


def _render_opencode_block(server: dict[str, Any], unit: int) -> list[str]:
    """Bloque atlasgeo-gateway con el esquema propio de opencode (clave mcp)."""
    i1 = " " * unit
    i2 = " " * (2 * unit)
    entry = _opencode_server_entry(server)
    lines = [f'"{GATEWAY_NAME}": {{']
    lines.append(f'{i1}"type": "local",')
    lines.append(f'{i1}"command": {json.dumps(entry["command"], ensure_ascii=False)},')
    if entry.get("environment"):
        lines.append(f'{i1}"environment": {{')
        for key, value in entry["environment"].items():
            lines.append(f'{i2}"{key}": {json.dumps(str(value), ensure_ascii=False)}')
        lines.append(f"{i1}}},")
    lines.append(f'{i1}"enabled": true')
    lines.append("}")
    return lines


def _render_entry_block(name: str, entry: dict[str, Any], unit: int) -> list[str]:
    """Bloque `"<name>": {...}` a columna 0 con la entrada tal cual (MCP remoto o de otro origen)."""
    body = json.dumps({name: entry}, indent=unit, ensure_ascii=False).splitlines()[1:-1]
    return [ln[unit:] if ln.startswith(" " * unit) else ln for ln in body]


def _json_upsert(text: str, container: str, server: dict[str, Any],
                 render=_render_gateway_block, name: str = GATEWAY_NAME) -> str:
    """Inserta o reemplaza la propiedad atlasgeo-gateway dentro del objeto 'container',
    conservando byte a byte el resto del archivo. 'render' adapta el bloque al
    esquema del cliente (opencode usa type local + command array + enabled)."""
    if not text.strip():
        unit = 2
        inner = [f'{"  "}{ln}' for ln in render(server, unit)]
        return "{\n" + f'  "{container}": {{\n' + "\n".join(inner) + "\n  }\n}\n"

    if "\n" not in text:
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"El archivo de configuracion no es JSON valido ({exc}); no se modifica"
            ) from None
        if not isinstance(data, dict) or not isinstance(data.get(container, {}), dict):
            raise ValueError("El archivo de configuracion tiene una estructura inesperada; no se modifica")
        if render is _render_opencode_block:
            data.setdefault(container, {})[name] = _opencode_server_entry(server)
        else:
            data.setdefault(container, {})[name] = dict(server)
        return json.dumps(data, indent=2, ensure_ascii=False) + "\n"

    lines = text.splitlines()
    unit = _detect_json_unit(lines)
    block = render(server, unit)
    ci = _find_property_line(lines, container, 0)
    if ci is None:
        root_close = _root_close_line(lines)
        child_indent = _detect_child_indent(lines, 0, root_close, " " * unit)
        last = _last_nonempty_index(lines, 1, root_close)
        if last is not None and not lines[last].rstrip().endswith(","):
            lines[last] = lines[last].rstrip() + ","
        inner = [child_indent + " " * unit + ln for ln in block]
        container_block = [f'{child_indent}"{container}": {{', *inner, f"{child_indent}}}"]
        lines[root_close:root_close] = container_block
        return "\n".join(lines).rstrip() + ("\n" if text.endswith("\n") else "")

    open_i, open_col = _find_open_brace(lines, ci)
    close_i = _json_block_end(lines, open_i, open_col)
    if open_i == close_i:
        raw = lines[open_i]
        prefix = raw[:open_col + 1].rstrip()
        suffix = raw[raw.find("}", open_col + 1) + 1:] if "}" in raw[open_col + 1:] else ""
        child_indent = _leading(raw) + " " * unit
        inner = [child_indent + ln for ln in block]
        lines[open_i:open_i + 1] = [prefix, *inner, child_indent + "}"]
        if suffix:
            lines[open_i + len(inner) + 1] += suffix
        return "\n".join(lines).rstrip() + ("\n" if text.endswith("\n") else "")

    child_indent = _detect_child_indent(lines, open_i, close_i, _leading(lines[open_i]) + " " * unit)
    pi = _find_property_line(lines, name, open_i + 1, close_i)
    if pi is not None:
        p_end = _property_value_end(lines, pi)
        lines[pi:p_end + 1] = [_leading(lines[pi]) + ln for ln in block]
    else:
        last = _last_nonempty_index(lines, open_i + 1, close_i)
        if last is not None and not lines[last].rstrip().endswith(","):
            lines[last] = lines[last].rstrip() + ","
        lines[close_i:close_i] = [child_indent + ln for ln in block]
    return "\n".join(lines).rstrip() + ("\n" if text.endswith("\n") else "")


def _json_remove(text: str, container: str, name: str = GATEWAY_NAME) -> str | None:
    """Quita SOLO la propiedad `name` (por defecto atlasgeo-gateway) de 'container'. Devuelve None si no existe."""
    if not text.strip():
        return None
    if "\n" not in text:
        try:
            data: dict[str, Any] = json.loads(text)
        except json.JSONDecodeError:
            return None
        obj = data.get(container, {})
        if name not in obj:
            return None
        del obj[name]
        if not obj:
            data.pop(container, None)
        return json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    lines = text.splitlines()
    ci = _find_property_line(lines, container, 0)
    if ci is None:
        return None
    open_i, open_col = _find_open_brace(lines, ci)
    close_i = _json_block_end(lines, open_i, open_col)
    if open_i == close_i:
        return None
    pi = _find_property_line(lines, name, open_i + 1, close_i)
    if pi is None:
        return None
    p_end = _property_value_end(lines, pi)
    prev = _last_nonempty_index(lines, open_i + 1, pi)
    nxt = _find_next_nonempty(lines, p_end + 1, close_i)
    if nxt is None and prev is not None and lines[prev].rstrip().endswith(","):
        lines[prev] = lines[prev].rstrip()[:-1]
    del lines[pi:p_end + 1]
    return "\n".join(lines).rstrip() + ("\n" if text.endswith("\n") else "")


def _json_server_names(text: str, container: str) -> list[str]:
    if not text.strip():
        return []
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, OSError):
        return []
    return list(data.get(container, {}))


def _read_text(path: Path) -> str:
    """Lee conservando los fines de linea originales (read_text los normaliza)."""
    return path.read_bytes().decode("utf-8")


def _safe_write(path: Path, text: str) -> None:
    """Escritura segura de configs AJENAS: `.bak` previo (una vez por contenido),
    escritura atomica y fines de linea originales (CRLF/LF) preservados."""
    eol = "\n"
    if path.exists():
        try:
            original = path.read_bytes()
        except OSError:
            original = b""
        if b"\r\n" in original:
            eol = "\r\n"
        elif b"\n" in original:
            eol = "\n"
        elif os.name == "nt" and not original:
            eol = "\n"
        bak = path.with_name(path.name + ".bak")
        try:
            shutil.copy2(path, bak)
        except OSError as exc:
            raise OSError(f"No se pudo crear la copia de respaldo {bak}: {exc}") from exc
    text = text.replace("\r\n", "\n")
    if eol == "\r\n":
        text = text.replace("\n", "\r\n")
    with file_lock(path):
        atomic_write_text(path, text, newline="")


def write_client_config(client: str, payload: dict[str, Any], path: Path) -> dict[str, Any]:
    """Inserta/crea el MCP del gateway en la config del cliente (formato real)."""
    spec = CLIENTS[client]
    if spec.get("mcp_key") == "mcp":
        return _write_opencode(path, payload)
    fmt = spec.get("format", "json")
    if fmt == "toml":
        return _write_toml(path, payload)
    if fmt == "yaml":
        if spec.get("sidecar"):
            return _write_aider(path, payload)
        return _write_hermes(path, payload)
    return _write_json(path, payload)


def _check_json_result(original: str, new_text: str, path: Path) -> None:
    """Si el original era JSON valido, el resultado tambien debe serlo (JSONC se tolera)."""
    if not original.strip():
        return
    try:
        json.loads(original)
    except json.JSONDecodeError:
        return  # JSONC/ajeno: edicion quirurgica por lineas, no se puede validar estricto
    try:
        json.loads(new_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"La edicion habria dejado {path} con JSON invalido ({exc}); abortado") from None


def _write_json(path: Path, payload: dict[str, Any]) -> dict[str, Any]:
    """JSON con mcpServers top-level (claude, gemini, qwen, cline, copilot...).
    Solo inserta/actualiza atlasgeo-gateway; el resto queda byte a byte intacto."""
    text = _read_text(path) if path.exists() else ""
    server = _json_payload_server(payload)
    new_text = _json_upsert(text, "mcpServers", server)
    _check_json_result(text, new_text, path)
    _safe_write(path, new_text)
    return _report(path, [GATEWAY_NAME])


def _write_opencode(path: Path, payload: dict[str, Any]) -> dict[str, Any]:
    """JSON con clave mcp: (esquema propio de opencode: type local + command array +
    environment + enabled). Solo agrega atlasgeo-gateway; no reformatea ni modifica
    las demás entradas (supabase, ...)."""
    text = _read_text(path) if path.exists() else ""
    server = _json_payload_server(payload)
    new_text = _json_upsert(text, "mcp", server, render=_render_opencode_block)
    _check_json_result(text, new_text, path)
    _safe_write(path, new_text)
    merged = sorted({GATEWAY_NAME, *_json_server_names(text, "mcp")})
    return _report(path, merged)


def _toml_str(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def _write_toml(path: Path, payload: dict[str, Any]) -> dict[str, Any]:
    """TOML con tabla [mcp_servers.atlasgeo-gateway] (codex). Reescritura quirúrgica
    por líneas que conserva el resto del config.toml."""
    import tomllib

    server = _json_payload_server(payload)
    original = _read_text(path) if path.exists() else ""
    if original.strip():
        try:
            tomllib.loads(original)
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"{path} no es TOML valido ({exc}); no se modifica") from None
    lines = original.splitlines()
    lines = _drop_toml_server(lines, GATEWAY_NAME)

    block = [f"[mcp_servers.{GATEWAY_NAME}]"]
    block.append(f"command = {_toml_str(server['command'])}")
    if server.get("args"):
        block.append("args = [" + ", ".join(_toml_str(a) for a in server["args"]) + "]")
    if server.get("cwd"):
        block.append(f"cwd = {_toml_str(server['cwd'])}")
    if server.get("env"):
        block.append(f"[mcp_servers.{GATEWAY_NAME}.env]")
        for key, value in server["env"].items():
            block.append(f"{key} = {_toml_str(str(value))}")
    if lines and lines[-1].strip():
        lines.append("")
    lines.extend(block)

    text = "\n".join(lines).rstrip() + "\n"
    try:
        tomllib.loads(text)  # validar ANTES de escribir
    except Exception:  # noqa: BLE001
        raise ValueError(f"config TOML invalido; no se escribe {path}") from None
    _safe_write(path, text)
    return _report(path, [GATEWAY_NAME])


def _drop_toml_server(lines: list[str], name: str) -> list[str]:
    """Elimina las tablas [mcp_servers.<name>...] (y sub-tablas) de las líneas."""
    prefix = f"[mcp_servers.{name}]"
    prefix_sub = f"[mcp_servers.{name}."
    out: list[str] = []
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        if stripped == prefix or stripped.startswith(prefix_sub):
            i += 1
            while i < len(lines):
                nxt = lines[i].strip()
                if nxt.startswith(prefix_sub) or nxt == prefix:
                    i += 1
                    continue
                if nxt.startswith("["):
                    break
                i += 1
            continue
        out.append(lines[i])
        i += 1
    return out


def _yaml_str(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _yaml_server_lines(name: str, server: dict[str, Any]) -> list[str]:
    lines = [f"  {name}:"]
    for key, value in server.items():
        if key == "description":
            continue
        if key == "args":
            lines.append("    args:")
            for arg in value:
                lines.append(f"      - {_yaml_str(str(arg))}")
        elif key == "env":
            lines.append("    env:")
            for k, v in value.items():
                lines.append(f"      {k}: {_yaml_str(str(v))}")
        else:
            lines.append(f"    {key}: {_yaml_str(str(value))}")
    return lines


def _write_hermes(path: Path, payload: dict[str, Any]) -> dict[str, Any]:
    """YAML con clave mcp_servers: en ~/.hermes/config.yaml."""
    server = _json_payload_server(payload)
    text = _read_text(path) if path.exists() else ""
    lines = text.splitlines() if text else []
    top = "mcp_servers"
    top_idx = next(
        (i for i, line in enumerate(lines)
         if not line.startswith((" ", "\t")) and line.strip() == f"{top}:"),
        None,
    )
    entry = _yaml_server_lines(GATEWAY_NAME, server)
    if top_idx is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines.extend([f"{top}:", *entry])
    else:
        end = top_idx + 1
        while end < len(lines) and (lines[end].strip() == "" or lines[end][0] in (" ", "\t")):
            end += 1
        entries = lines[top_idx + 1:end]
        indent = "  "
        for e in entries:
            if e.strip():
                indent = e[: len(e) - len(e.lstrip())]
                break
        kept: list[str] = []
        skipping = False
        for e in entries:
            stripped = e.strip()
            if not stripped:
                continue
            cur_indent = len(e) - len(e.lstrip())
            if not skipping and cur_indent == len(indent) and stripped.endswith(":") and stripped[:-1] == GATEWAY_NAME:
                skipping = True
                continue
            if skipping:
                if cur_indent > len(indent):
                    continue
                skipping = False
            kept.append(e)
        while kept and kept[-1].strip() == "":
            kept.pop()
        kept.extend(entry)
        lines = lines[:top_idx + 1] + kept + lines[end:]
    _safe_write(path, "\n".join(lines).rstrip() + "\n")
    return _report(path, [GATEWAY_NAME])


def _aider_mcp_json() -> Path:
    return _home() / ".aider" / "mcp.json"


def _write_aider(path: Path, payload: dict[str, Any]) -> dict[str, Any]:
    """Aider: escribe el JSON MCP en ~/.aider/mcp.json y apunta mcp-servers-file
    en ~/.aider.conf.yml."""
    json_path = _aider_mcp_json()
    rep = _write_json(json_path, payload)
    conf = _home() / ".aider.conf.yml"
    _upsert_yaml_scalar(conf, "mcp-servers-file", _yaml_str(str(json_path)))
    rep["path"] = str(json_path)
    rep["yaml_path"] = str(conf)
    return rep


def _upsert_yaml_scalar(path: Path, key: str, value: str) -> None:
    text = _read_text(path) if path.exists() else ""
    lines = text.splitlines() if text else []
    found = False
    for i, line in enumerate(lines):
        if not line.startswith((" ", "\t")) and line.strip().startswith(f"{key}:"):
            lines[i] = f"{key}: {value}"
            found = True
            break
    if not found:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(f"{key}: {value}")
    _safe_write(path, "\n".join(lines).rstrip() + "\n")


# ---------------------------------------------------------------------------
# Eliminación del gateway por formato
# ---------------------------------------------------------------------------

def _client_json_path(client: str, target: str | None, *, create: bool) -> tuple[Path | None, str | None]:
    """(ruta, motivo_de_error). create=True: usa la primera candidata aunque no exista, pero solo si el cliente
    esta instalado (nunca crea carpetas de clientes que no estan)."""
    spec = CLIENTS[client]
    if target:
        return Path(target), None
    candidates = spec["targets"]()
    existing = next((p for p in candidates if p.exists()), None)
    if existing is not None:
        return existing, None
    if not create:
        return None, "no_encontrado"
    if _binary_installed(spec):
        # Crear donde ya exista la carpeta del cliente (instalacion nueva o clasica); si no, la primera.
        return next((p for p in candidates if p.parent.is_dir()), candidates[0]), None
    return None, "cliente sin binario instalado ni archivo de configuracion: no se crea su config"


def install_mcp_entry(client: str, name: str, entry: dict[str, Any], target: str | None = None) -> dict[str, Any]:
    """Agrega/actualiza el servidor MCP `name` en la config JSON del cliente, con `entry` TAL CUAL (el usuario
    la pego ya en el esquema de ese cliente). No toca el resto del archivo (hace .bak). Clientes TOML/YAML
    (codex, hermes, aider): estado `manual` con el motivo; no se escribe."""
    if client not in CLIENTS:
        raise ValueError(f"cliente desconocido: {client}")
    spec = CLIENTS[client]
    if spec.get("format", "json") != "json":
        return {"estado": "manual", "client": client,
                "motivo": f"{spec['label']} usa {spec.get('format')}: copia la configuracion a mano segun su guia."}
    path, why = _client_json_path(client, target, create=True)
    if path is None:
        return {"estado": "no_instalado", "client": client, "motivo": why}
    container = spec.get("mcp_key", "mcpServers")
    text = _read_text(path) if path.exists() else ""
    new_text = _json_upsert(
        text, container, entry,
        render=lambda server, unit: _render_entry_block(name, server, unit), name=name)
    _check_json_result(text, new_text, path)
    _safe_write(path, new_text)
    return {"estado": "escrito", "client": client, "path": str(path), "name": name}


def remove_mcp_entry(client: str, name: str, target: str | None = None) -> dict[str, Any]:
    """Quita SOLO el servidor MCP `name` de la config JSON del cliente."""
    if client not in CLIENTS:
        raise ValueError(f"cliente desconocido: {client}")
    spec = CLIENTS[client]
    if spec.get("format", "json") != "json":
        return {"estado": "manual", "client": client}
    path, _why = _client_json_path(client, target, create=False)
    if path is None or not path.exists():
        return {"estado": "no_encontrado", "client": client}
    text = _read_text(path)
    new_text = _json_remove(text, spec.get("mcp_key", "mcpServers"), name)
    if new_text is None:
        return {"estado": "no_registrado", "client": client, "path": str(path)}
    _check_json_result(text, new_text, path)
    _safe_write(path, new_text)
    return {"estado": "eliminado", "client": client, "path": str(path), "name": name}


def remove_client_config(client: str, target: str | None = None) -> dict[str, Any]:
    """Quita el MCP 'atlasgeo-gateway' de la config del cliente LLM (de todas sus instalaciones presentes); `path`
    del resultado nombra los archivos de los que se quito."""
    spec = CLIENTS[client]
    paths = [Path(target)] if target else _existing_configs(spec)
    if not paths or not all(p.exists() for p in paths):
        return {"estado": "no_encontrado", "client": client}
    results = [_remove_from(client, spec, path) for path in paths]
    removed = [r["path"] for r in results if r.get("estado") == "eliminado"]
    if len(results) > 1 and removed:
        return {**results[0], "estado": "eliminado", "path": ", ".join(removed)}
    return results[0]


def _remove_from(client: str, spec: dict[str, Any], path: Path) -> dict[str, Any]:
    if spec.get("mcp_key") == "mcp":
        return _remove_opencode(client, path)
    fmt = spec.get("format", "json")
    if fmt == "toml":
        return _remove_toml(client, path)
    if fmt == "yaml":
        if spec.get("sidecar"):
            return _remove_aider(client)
        return _remove_hermes(client, path)
    return _remove_json(client, path)


def _remove_json(client: str, path: Path) -> dict[str, Any]:
    try:
        text = _read_text(path)
    except OSError:
        return {"estado": "no_json", "client": client, "path": str(path)}
    new_text = _json_remove(text, "mcpServers")
    if new_text is None:
        return {"estado": "no_registrado", "client": client, "path": str(path)}
    _safe_write(path, new_text)
    return {"estado": "eliminado", "client": client, "path": str(path)}


def _remove_toml(client: str, path: Path) -> dict[str, Any]:
    lines = _read_text(path).splitlines()
    cleaned = _drop_toml_server(lines, GATEWAY_NAME)
    if cleaned == lines:
        return {"estado": "no_registrado", "client": client, "path": str(path)}
    _safe_write(path, "\n".join(cleaned).rstrip() + "\n")
    return {"estado": "eliminado", "client": client, "path": str(path)}


def _remove_hermes(client: str, path: Path) -> dict[str, Any]:
    top = "mcp_servers"
    lines = _read_text(path).splitlines()
    top_idx = next(
        (i for i, line in enumerate(lines)
         if not line.startswith((" ", "\t")) and line.strip() == f"{top}:"),
        None,
    )
    if top_idx is None:
        return {"estado": "no_registrado", "client": client, "path": str(path)}
    end = top_idx + 1
    while end < len(lines) and (lines[end].strip() == "" or lines[end][0] in (" ", "\t")):
        end += 1
    entries = lines[top_idx + 1:end]
    indent = "  "
    for e in entries:
        if e.strip():
            indent = e[: len(e) - len(e.lstrip())]
            break
    found = False
    kept: list[str] = []
    skipping = False
    for e in entries:
        stripped = e.strip()
        if not stripped:
            continue
        cur_indent = len(e) - len(e.lstrip())
        if not skipping and cur_indent == len(indent) and stripped.endswith(":") and stripped[:-1] == GATEWAY_NAME:
            found = True
            skipping = True
            continue
        if skipping:
            if cur_indent > len(indent):
                continue
            skipping = False
        kept.append(e)
    if not found:
        return {"estado": "no_registrado", "client": client, "path": str(path)}
    new_lines = lines[:top_idx + 1] + kept + lines[end:]
    if not kept:
        new_lines = lines[:top_idx] + lines[end:]
    _safe_write(path, "\n".join(new_lines).rstrip() + "\n")
    return {"estado": "eliminado", "client": client, "path": str(path)}


def _remove_opencode(client: str, path: Path) -> dict[str, Any]:
    try:
        text = _read_text(path)
    except OSError:
        return {"estado": "no_json", "client": client, "path": str(path)}
    new_text = _json_remove(text, "mcp")
    if new_text is None:
        return {"estado": "no_registrado", "client": client, "path": str(path)}
    _safe_write(path, new_text)
    return {"estado": "eliminado", "client": client, "path": str(path)}


def _remove_aider(client: str) -> dict[str, Any]:
    json_path = _aider_mcp_json()
    if not json_path.exists():
        return {"estado": "no_encontrado", "client": client, "path": str(json_path)}
    return _remove_json(client, json_path)


def autoconfigure(
    client: str | None,
    runner: str = "venv",
    target: str | None = None,
) -> dict[str, Any]:
    """Modo automatico: escribe el JSON MCP del gateway en el archivo detectado (en Claude Desktop, en la config de
    cada instalacion presente: la clasica y la de las versiones nuevas).

    Solo escribe en clientes REALMENTE instalados (ver _binary_installed) o que ya
    tienen atlasgeo-gateway en su config. Nunca crea carpetas de clientes no
    instalados (un perfil suelto creado por un run anterior no cuenta).
    """
    payload = build_gateway_mcp(runner)
    report: dict[str, Any] = {"payload": payload, "written": [], "skipped": []}

    names = [client] if client else list(CLIENTS)
    detected = detect()
    for name in names:
        spec = CLIENTS[name]
        info = detected.get(name, {})
        exists = bool(info.get("bin_detected") or info.get("configured"))
        if target and name == client:
            paths = [Path(target)]
        elif not exists:
            reason = ("no se encontro instalado (ni en el PATH, ni su carpeta de config, ni como app de la Store) "
                      "ni con atlasgeo-gateway configurado; si lo esta, indica su config con --target <ruta>")
            report["skipped"].append({name: reason})
            continue
        else:
            paths = _write_targets(spec)
        for path in paths:
            try:
                report["written"].append({name: write_client_config(name, payload, path)})
            except Exception as exc:  # noqa: BLE001 - un cliente que falla no frena a los demas
                report["skipped"].append({name: f"{path}: {exc}"})
    return report