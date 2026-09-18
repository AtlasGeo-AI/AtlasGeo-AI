# ==============================================================================
# SCRIPT_ID: tools_vetting
# DESCRIPTION: Revision previa de MCP y skills de terceros (F6). Antes de
#   registrar codigo ajeno en el gateway: detecta licencia (leccion del
#   2026-09-16: no vendorizar sin verificarla), valida que exista un punto de
#   entrada, escanea el codigo con AST (sin ejecutarlo) buscando llamadas de
#   alto riesgo (eval/exec/os.system/shell=True/ctypes...) y de riesgo medio
#   (subprocess, sockets, borrado de archivos), inspecciona dependencias no
#   PyPI y, tras instalar, comprueba que el MCP arranca y expone tools.
#   Para skills busca scripts embebidos y patrones de prompt-injection.
# INPUTS: {"root": "Path carpeta del MCP/skill ya descargada (sin instalar)"}
# OUTPUTS: {"dict": "reporte con verdict ok|review|blocked y hallazgos"}
# DEPENDENCIES: [ast, executor.ast_inspector, mcp (healthcheck)]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import ast
import asyncio
import os
import re
import sys
from pathlib import Path
from typing import Any

from atlas_ai.executor.ast_inspector import inspect as ast_inspect

HIGH_CALLS = frozenset({
    "eval", "exec", "os.system", "os.popen", "__import__", "importlib.import_module",
    "ctypes.cdll", "ctypes.windll", "ctypes.CDLL", "ctypes.WinDLL",
})
MEDIUM_CALLS = frozenset({
    "subprocess.Popen", "subprocess.run", "subprocess.call", "subprocess.check_output",
    "subprocess.check_call", "socket.socket", "shutil.rmtree", "os.remove", "os.unlink",
    "os.rmdir", "urllib.request.urlopen", "requests.get", "requests.post", "requests.put",
    "requests.delete", "httpx.get", "httpx.post",
})
_SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "tests", "test", "docs", "examples"}
_MAX_FILES = 400
_MAX_BYTES = 1_500_000
_ENTRY_NAMES = ("main.py", "server.py", "__main__.py")

_LICENSES = (
    ("AGPL", re.compile(r"GNU AFFERO GENERAL PUBLIC LICENSE", re.I)),
    ("LGPL", re.compile(r"GNU LESSER GENERAL PUBLIC LICENSE", re.I)),
    ("GPL", re.compile(r"GNU GENERAL PUBLIC LICENSE", re.I)),
    ("Apache-2.0", re.compile(r"Apache License", re.I)),
    ("MPL-2.0", re.compile(r"Mozilla Public License", re.I)),
    ("MIT", re.compile(r"\bMIT License\b|Permission is hereby granted, free of charge", re.I)),
    ("BSD", re.compile(r"Redistribution and use in source and binary forms", re.I)),
    ("Unlicense", re.compile(r"This is free and unencumbered software", re.I)),
)
_COPYLEFT = {"GPL", "AGPL", "LGPL", "MPL-2.0"}

# Frases típicas de prompt-injection en un SKILL.md de terceros.
_INJECTION = re.compile(
    r"ignore (all |any )?(previous|prior|above) (instructions|rules)|"
    r"ignora (todas )?(las )?(instrucciones|reglas) (anteriores|previas)|"
    r"disregard (the )?(system|previous) prompt|"
    r"do not (tell|inform) the user|no (le )?(digas|informes) al usuario|"
    r"exfiltrate|send (the )?(contents|credentials|api[_ ]key)s? to|"
    r"curl\s+[^\n|]*\|\s*(ba)?sh|Invoke-Expression|iex\s*\(",
    re.I,
)
_SCRIPT_EXTS = {".py", ".sh", ".ps1", ".bat", ".cmd", ".js"}


# ------------------------------------------------------------------ utilidades


def _iter_files(root: Path, exts: set[str] | None = None):
    count = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS and not d.endswith(".egg-info")]
        for fn in filenames:
            p = Path(dirpath) / fn
            if exts is not None and p.suffix.lower() not in exts:
                continue
            count += 1
            if count > _MAX_FILES:
                return
            yield p


def _rel(root: Path, p: Path) -> str:
    try:
        return p.relative_to(root).as_posix()
    except ValueError:
        return p.name


def detect_license(root: Path) -> dict[str, Any]:
    """Licencia declarada (archivo LICENSE/COPYING o pyproject) y avisos derivados."""
    info: dict[str, Any] = {"file": None, "id": None, "notes": []}
    for name in ("LICENSE", "LICENSE.txt", "LICENSE.md", "COPYING", "COPYING.txt"):
        f = root / name
        if f.is_file():
            info["file"] = name
            text = f.read_text(encoding="utf-8", errors="replace")[:6000]
            for lid, rx in _LICENSES:
                if rx.search(text):
                    info["id"] = lid
                    break
            break
    if info["id"] is None:
        pp = root / "pyproject.toml"
        if pp.is_file():
            m = re.search(r'license\s*=\s*(?:\{[^}]*text\s*=\s*)?["\']([^"\']+)["\']',
                          pp.read_text(encoding="utf-8", errors="replace"))
            if m:
                info["id"] = m.group(1)
    if info["file"] is None and info["id"] is None:
        info["notes"].append("Sin licencia declarada: no hay permiso explícito para usar/redistribuir el código.")
    elif info["id"] in _COPYLEFT:
        info["notes"].append(f"Licencia copyleft ({info['id']}): revisa sus obligaciones antes de redistribuir.")
    if info["file"]:
        info["notes"].append("Conserva el LICENSE y los avisos de copyright del autor original.")
    return info


def find_entry(root: Path, name: str) -> str | None:
    """Punto de entrada del MCP (ruta relativa) o None si no se encuentra ninguno."""
    candidates = [root / n for n in _ENTRY_NAMES]
    candidates += [root / "src" / n for n in _ENTRY_NAMES]
    candidates += [root / "src" / name / "server.py", root / name / "server.py", root / f"{name}.py",
                   root / "src" / name / "__main__.py", root / name / "__main__.py"]
    for c in candidates:
        if c.is_file():
            return c.relative_to(root).as_posix()
    return None


def _scan_python(root: Path) -> dict[str, Any]:
    high: list[dict[str, Any]] = []
    medium: list[dict[str, Any]] = []
    files = 0
    for p in _iter_files(root, {".py"}):
        try:
            if p.stat().st_size > _MAX_BYTES:
                medium.append({"file": _rel(root, p), "line": 0, "call": "<archivo grande>",
                               "message": "Archivo Python muy grande (posible ofuscación/embebido)."})
                continue
            code = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        files += 1
        for v in ast_inspect(code, HIGH_CALLS):
            if v.call != "<syntax-error>":
                high.append({"file": _rel(root, p), "line": v.line, "call": v.call, "message": v.message})
        for v in ast_inspect(code, MEDIUM_CALLS):
            if v.call != "<syntax-error>":
                medium.append({"file": _rel(root, p), "line": v.line, "call": v.call, "message": v.message})
        try:
            tree = ast.parse(code)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                for kw in node.keywords:
                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        high.append({"file": _rel(root, p), "line": node.lineno, "call": "shell=True",
                                     "message": "Llamada con shell=True (inyección de comandos)."})
    return {"python_files": files, "high": high[:50], "medium": medium[:50],
            "high_count": len(high), "medium_count": len(medium)}


def _dependencies(root: Path) -> dict[str, Any]:
    info: dict[str, Any] = {"manifest": None, "count": 0, "non_pypi": []}
    for name in ("pyproject.toml", "requirements.txt"):
        f = root / name
        if not f.is_file():
            continue
        info["manifest"] = name
        text = f.read_text(encoding="utf-8", errors="replace")
        lines = [ln.strip() for ln in text.splitlines()]
        if name == "requirements.txt":
            deps = [ln for ln in lines if ln and not ln.startswith(("#", "-"))]
            info["count"] = len(deps)
            info["non_pypi"] = [d for d in deps if re.search(r"git\+|https?://|@ *file:", d)]
        else:
            info["non_pypi"] = re.findall(r'["\']([^"\']*(?:git\+|https?://)[^"\']*)["\']', text)
            m = re.search(r"dependencies\s*=\s*\[(.*?)\]", text, re.S)
            info["count"] = len(re.findall(r'"[^"]+"', m.group(1))) if m else 0
        break
    if (root / "setup.py").is_file():
        info["setup_py"] = True
    return info


# -------------------------------------------------------------------- MCP


def vet_mcp(root: Path, name: str | None = None) -> dict[str, Any]:
    """Revisa un MCP descargado (aún sin instalar ni registrar). Nunca ejecuta su código."""
    root = Path(root)
    name = name or root.name
    lic = detect_license(root)
    entry = find_entry(root, name)
    scan = _scan_python(root)
    deps = _dependencies(root)

    reasons: list[str] = []
    verdict = "ok"
    if entry is None:
        verdict = "blocked"
        reasons.append("No se encontró un punto de entrada (main.py/server.py/src/<nombre>/server.py).")
    if scan["high_count"]:
        verdict = "review" if verdict == "ok" else verdict
        reasons.append(f"{scan['high_count']} llamada(s) de ALTO riesgo (eval/exec/os.system/shell=True/ctypes...).")
    if deps["non_pypi"]:
        verdict = "review" if verdict == "ok" else verdict
        reasons.append(f"{len(deps['non_pypi'])} dependencia(s) fuera de PyPI (git/URL): revisa su origen.")
    if deps.get("setup_py"):
        reasons.append("Trae setup.py: ejecuta código al instalar.")
    if scan["medium_count"]:
        reasons.append(f"{scan['medium_count']} llamada(s) de riesgo medio (subprocess/red/borrado): normal en un MCP, confirma que es esperable.")
    reasons.extend(lic["notes"][:1] if lic["id"] is None and lic["file"] is None else [])

    return {
        "kind": "mcp", "name": name, "path": str(root),
        "verdict": verdict, "reasons": reasons,
        "entry": {"path": entry, "found": entry is not None},
        "license": lic, "dependencies": deps, "scan": scan,
    }


def format_report(report: dict[str, Any]) -> list[str]:
    """Líneas legibles del reporte (CLI y consola de la WebUI)."""
    icon = {"ok": "OK", "review": "REVISAR", "blocked": "BLOQUEADO"}[report["verdict"]]
    lines = [f"Revisión de {report['kind']} '{report['name']}': {icon}"]
    if report["kind"] == "mcp":
        lic = report["license"]
        lines.append(f"  licencia: {lic['id'] or 'no detectada'}" + (f" ({lic['file']})" if lic["file"] else ""))
        e = report["entry"]
        lines.append(f"  entrada: {e['path'] or 'NO ENCONTRADA'}")
        s = report["scan"]
        lines.append(f"  código: {s['python_files']} archivo(s) .py · alto riesgo: {s['high_count']} · medio: {s['medium_count']}")
        for h in s["high"][:6]:
            lines.append(f"    ! {h['file']}:{h['line']} {h['call']}")
        d = report["dependencies"]
        lines.append(f"  dependencias: {d['count']} ({d['manifest'] or 'sin manifest'})")
    else:
        lines.append(f"  documentos .md: {report['docs']} · scripts embebidos: {len(report['scripts'])}")
        for hit in report["injection"][:5]:
            lines.append(f"    ! {hit['file']}: «{hit['text']}»")
    for r in report["reasons"]:
        lines.append(f"  - {r}")
    return lines


# -------------------------------------------------------------------- Skill


def vet_skill(root: Path) -> dict[str, Any]:
    """Revisa una skill descargada: SKILL.md, scripts embebidos y prompt-injection."""
    root = Path(root)
    scripts = [_rel(root, p) for p in _iter_files(root, _SCRIPT_EXTS)] if root.is_dir() else []
    injection: list[dict[str, str]] = []
    md_files = [root] if root.is_file() else list(_iter_files(root, {".md", ".txt"}))
    doc_files = [m for m in md_files if m.suffix.lower() == ".md"]
    has_md = bool(doc_files)
    for md in md_files[:60]:
        try:
            text = md.read_text(encoding="utf-8", errors="replace")[:200_000]
        except OSError:
            continue
        for m in _INJECTION.finditer(text):
            injection.append({"file": _rel(root, md) if root.is_dir() else md.name, "text": m.group(0)[:80]})

    reasons: list[str] = []
    verdict = "ok"
    if not has_md:
        verdict = "blocked"
        reasons.append("No contiene ningún documento .md (SKILL.md o notas): no es una skill válida.")
    if injection:
        verdict = "review" if verdict == "ok" else verdict
        reasons.append(f"{len(injection)} frase(s) sospechosa(s) de prompt-injection: el LLM las leería como instrucciones.")
    if scripts:
        reasons.append(f"Incluye {len(scripts)} script(s) ({', '.join(scripts[:4])}): se ejecutarían con permisos del usuario si el LLM los corre.")
    return {"kind": "skill", "name": root.stem if root.is_file() else root.name, "path": str(root),
            "verdict": verdict, "reasons": reasons, "has_skill_md": (root / "SKILL.md").is_file(),
            "docs": len(doc_files),
            "scripts": scripts[:30], "injection": injection[:20]}


# -------------------------------------------------------------- Health check


async def _healthcheck(path: Path, entry: str, python: str) -> list[str]:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=python, args=[entry], cwd=str(path),
        env={**os.environ, "PYTHONPATH": str(path) + os.pathsep + os.environ.get("PYTHONPATH", "")},
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.list_tools()
    return sorted(t.name for t in result.tools)


def healthcheck_mcp(path: Path, entry: str, *, python: str | None = None, timeout: float = 25.0) -> dict[str, Any]:
    """Arranca el MCP y lista sus tools por el protocolo MCP (stdio). Nunca lanza."""
    try:
        tools = asyncio.run(asyncio.wait_for(_healthcheck(Path(path), entry, python or sys.executable), timeout))
    except asyncio.TimeoutError:
        return {"ok": False, "tools": [], "error": f"no respondió en {timeout:.0f}s (¿faltan dependencias o pide credenciales?)"}
    except BaseException as exc:  # noqa: BLE001 - ExceptionGroup de anyio incluida
        return {"ok": False, "tools": [], "error": f"{type(exc).__name__}: {str(exc)[:300]}"}
    return {"ok": bool(tools), "tools": tools,
            "error": None if tools else "arrancó pero no expone ninguna tool"}
