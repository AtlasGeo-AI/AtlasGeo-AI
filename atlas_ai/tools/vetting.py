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
import tempfile
from pathlib import Path
from typing import Any

# HIGH_CALLS / MEDIUM_CALLS tienen UNA sola fuente: executor.ast_inspector (se reexportan aquí).
from atlas_ai.executor.ast_inspector import HIGH_CALLS, MEDIUM_CALLS, inspect_tree

# Solo se omiten dependencias/VCS: tests, docs y examples SE ESCANEAN (un MCP
# malicioso puede esconder código ahí y se importa igual).
_SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__"}
# Anidados (no en la raiz) solo se omiten VCS/cache/node_modules: un `src/venv/__init__.py` se
# importaria como `venv` (sombrea la stdlib) y NO debe quedar sin escanear.
_SKIP_DIRS_NESTED = {".git", "node_modules", "__pycache__"}
# Binarios importables/cargables por Python sin fuente: no se pueden auditar con AST.
_BINARY_EXTS = {".pyc", ".pyo", ".pyd", ".so", ".dll", ".dylib", ".exe", ".pyw"}
_MAX_FILES = 5000
_MAX_BYTES = 1_500_000
_MAX_TEXT_BYTES = 200_000
_INCOMPLETE_REASON = "escaneo incompleto"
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
_OTHER_SCRIPT_EXTS = _SCRIPT_EXTS - {".py"}

# Patrones de riesgo en scripts no-Python (.js/.sh/.ps1/.bat/.cmd): escaneo por texto.
_SCRIPT_HIGH = re.compile(
    r"curl\s+[^\n|]*\|\s*(ba)?sh|wget\s+[^\n|]*\|\s*(ba)?sh|Invoke-Expression|\biex\s*\(|"
    r"-EncodedCommand|powershell(\.exe)?\s+-e(nc)?\b|base64\s+(-d|--decode)|"
    r"\beval\s*\(|new\s+Function\s*\(|rm\s+-rf\s+(/|~|\$HOME)",
    re.I,
)
_SCRIPT_MEDIUM = re.compile(
    r"child_process|require\(['\"]net['\"]\)|Invoke-WebRequest|Invoke-RestMethod|"
    r"DownloadString|\bcurl\b|\bwget\b|\bnc\s+-|Start-Process|reg\s+add",
    re.I,
)


# ------------------------------------------------------------------ utilidades


def _collect_files(root: Path, exts: set[str] | None = None) -> tuple[list[Path], bool]:
    """Archivos bajo ``root`` (filtrados por extensión) y si se TRUNCÓ por ``_MAX_FILES``."""
    out: list[Path] = []
    root_s = os.path.normpath(str(root))
    for dirpath, dirnames, filenames in os.walk(root):
        skip = _SKIP_DIRS if os.path.normpath(dirpath) == root_s else _SKIP_DIRS_NESTED
        dirnames[:] = [d for d in dirnames if d not in skip and not d.endswith(".egg-info")]
        for fn in filenames:
            p = Path(dirpath) / fn
            if exts is not None and p.suffix.lower() not in exts:
                continue
            if len(out) >= _MAX_FILES:
                return out, True
            out.append(p)
    return out, False


def _find_symlinks(root: Path) -> list[str]:
    """Enlaces simbolicos dentro de ``root`` (pueden apuntar a archivos fuera: ssh keys, .env...)."""
    out: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        for n in [*dirnames, *filenames]:
            p = Path(dirpath) / n
            if p.is_symlink():
                out.append(_rel(root, p))
                if len(out) >= 20:
                    return out
    return out


def _iter_files(root: Path, exts: set[str] | None = None):
    yield from _collect_files(root, exts)[0]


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
    """Escanea .py (AST, un solo parseo por archivo) y scripts .js/.sh/.ps1/.bat/.cmd (texto).

    ``incomplete`` es True si algún archivo no pudo analizarse (demasiado grande,
    ilegible, sin parsear) o si se superó ``_MAX_FILES``: el veredicto no puede ser ``ok``.
    """
    high: list[dict[str, Any]] = []
    medium: list[dict[str, Any]] = []
    incomplete: list[str] = []
    files = 0
    other = 0
    paths, truncated = _collect_files(root, {".py"} | _OTHER_SCRIPT_EXTS | _BINARY_EXTS)
    if truncated:
        incomplete.append(f"más de {_MAX_FILES} archivos")
    for p in paths:
        rel = _rel(root, p)
        is_py = p.suffix.lower() == ".py"
        if p.suffix.lower() in _BINARY_EXTS:
            medium.append({"file": rel, "line": 0, "call": "<binario>",
                           "message": "Binario/bytecode importable sin fuente: no se puede auditar."})
            incomplete.append(rel)
            continue
        try:
            if p.stat().st_size > _MAX_BYTES:
                medium.append({"file": rel, "line": 0, "call": "<archivo grande>",
                               "message": "Archivo muy grande (posible ofuscación/embebido): no escaneado."})
                incomplete.append(rel)
                continue
            raw = p.read_bytes()
            code = raw.decode("utf-8", errors="replace")
        except OSError:
            incomplete.append(rel)
            continue
        if not is_py:
            other += 1
            for m in _SCRIPT_HIGH.finditer(code):
                high.append({"file": rel, "line": code.count("\n", 0, m.start()) + 1,
                             "call": m.group(0)[:40], "message": "Patrón de ejecución/descarga de alto riesgo en script."})
            for m in _SCRIPT_MEDIUM.finditer(code):
                medium.append({"file": rel, "line": code.count("\n", 0, m.start()) + 1,
                               "call": m.group(0)[:40], "message": "Patrón de riesgo medio en script (proceso/red)."})
            continue
        files += 1
        try:
            # bytes: ast.parse respeta la cookie `# coding:` y el BOM igual que el import real
            # (con texto ya decodificado, `# coding: utf-7` esconderia codigo tras `+AAo-`).
            tree = ast.parse(raw)
        except (SyntaxError, ValueError, LookupError):
            medium.append({"file": rel, "line": 0, "call": "<no parseable>",
                           "message": "No se pudo analizar (SyntaxError): código sin escanear."})
            incomplete.append(rel)
            continue
        for v in inspect_tree(tree, HIGH_CALLS):
            high.append({"file": rel, "line": v.line, "call": v.call, "message": v.message})
        for v in inspect_tree(tree, MEDIUM_CALLS):
            medium.append({"file": rel, "line": v.line, "call": v.call, "message": v.message})
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                for kw in node.keywords:
                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        high.append({"file": rel, "line": node.lineno, "call": "shell=True",
                                     "message": "Llamada con shell=True (inyección de comandos)."})
    return {"python_files": files, "script_files": other, "high": high[:50], "medium": medium[:50],
            "high_count": len(high), "medium_count": len(medium),
            "incomplete": bool(incomplete), "incomplete_files": incomplete[:20]}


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
    if scan["incomplete"]:
        verdict = "review" if verdict == "ok" else verdict
        reasons.append(f"{_INCOMPLETE_REASON}: {len(scan['incomplete_files'])} archivo(s) sin analizar "
                       f"({', '.join(scan['incomplete_files'][:3])}) o se superó el límite de archivos.")
    links = _find_symlinks(root)
    if links:
        verdict = "review" if verdict == "ok" else verdict
        reasons.append(f"{len(links)} enlace(s) simbólico(s) ({', '.join(links[:3])}): pueden apuntar fuera de la carpeta.")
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
        lines.append(f"  código: {s['python_files']} archivo(s) .py (+{s.get('script_files', 0)} scripts) · alto riesgo: {s['high_count']} · medio: {s['medium_count']}")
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
    incomplete = False
    if root.is_dir():
        script_paths, trunc_a = _collect_files(root, _SCRIPT_EXTS)
        md_files, trunc_b = _collect_files(root, {".md", ".txt"})
        incomplete = trunc_a or trunc_b
        scripts = [_rel(root, p) for p in script_paths]
    else:
        scripts, md_files = [], [root]
    injection: list[dict[str, str]] = []
    doc_files = [m for m in md_files if m.suffix.lower() == ".md"]
    has_md = bool(doc_files)
    for md in md_files:
        try:
            if md.stat().st_size > _MAX_TEXT_BYTES:
                incomplete = True
            text = md.read_text(encoding="utf-8", errors="replace")[:_MAX_TEXT_BYTES]
        except OSError:
            incomplete = True
            continue
        for m in _INJECTION.finditer(text):
            injection.append({"file": _rel(root, md) if root.is_dir() else md.name, "text": m.group(0)[:80]})
    scan = _scan_python(root) if root.is_dir() and scripts else None

    reasons: list[str] = []
    verdict = "ok"
    if not has_md:
        verdict = "blocked"
        reasons.append("No contiene ningún documento .md (SKILL.md o notas): no es una skill válida.")
    if injection:
        verdict = "review" if verdict == "ok" else verdict
        reasons.append(f"{len(injection)} frase(s) sospechosa(s) de prompt-injection: el LLM las leería como instrucciones.")
    if scan and scan["high_count"]:
        verdict = "review" if verdict == "ok" else verdict
        reasons.append(f"{scan['high_count']} llamada(s) de ALTO riesgo en los scripts embebidos.")
    if incomplete or (scan and scan["incomplete"]):
        verdict = "review" if verdict == "ok" else verdict
        reasons.append(f"{_INCOMPLETE_REASON}: algún archivo no pudo analizarse o se superó el límite de archivos.")
    links = _find_symlinks(root) if root.is_dir() else []
    if links:
        verdict = "review" if verdict == "ok" else verdict
        reasons.append(f"{len(links)} enlace(s) simbólico(s) ({', '.join(links[:3])}): pueden exponer archivos fuera de la skill.")
    if scripts:
        reasons.append(f"Incluye {len(scripts)} script(s) ({', '.join(scripts[:4])}): se ejecutarían con permisos del usuario si el LLM los corre.")
    return {"kind": "skill", "name": root.stem if root.is_file() else root.name, "path": str(root),
            "verdict": verdict, "reasons": reasons, "has_skill_md": (root / "SKILL.md").is_file(),
            "docs": len(doc_files),
            "scripts": scripts[:30], "injection": injection[:20]}


# -------------------------------------------------------------- Health check


async def _list_tools(params: Any) -> list[str]:
    from mcp import ClientSession
    from mcp.client.stdio import stdio_client

    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.list_tools()
    return sorted(t.name for t in result.tools)


async def _healthcheck(path: Path, entry: str, python: str) -> list[str]:
    from mcp import StdioServerParameters

    from atlas_ai.executor.sandbox import build_safe_env

    # Código de terceros: entorno FILTRADO (sin tokens/credenciales del usuario ni el
    # PYTHONPATH del repo); HOME/USERPROFILE apuntan a un temporal.
    with tempfile.TemporaryDirectory(prefix="atlas_hc_") as home:
        params = StdioServerParameters(
            command=python, args=[entry], cwd=str(path),
            env=build_safe_env(home=Path(home), extra={"PYTHONPATH": str(path)}),
        )
        return await _list_tools(params)


def healthcheck_mcp(path: Path, entry: str, *, python: str | None = None, timeout: float = 25.0) -> dict[str, Any]:
    """Arranca el MCP y lista sus tools por el protocolo MCP (stdio). Nunca lanza."""
    try:
        tools = asyncio.run(asyncio.wait_for(_healthcheck(Path(path), entry, python or sys.executable), timeout))
    except asyncio.TimeoutError:
        return {"ok": False, "tools": [], "error": f"no respondió en {timeout:.0f}s (¿faltan dependencias o pide credenciales?)"}
    except Exception as exc:  # noqa: BLE001 - ExceptionGroup de anyio incluida (es subclase de Exception)
        return {"ok": False, "tools": [], "error": f"{type(exc).__name__}: {str(exc)[:300]}"}
    return {"ok": bool(tools), "tools": tools,
            "error": None if tools else "arrancó pero no expone ninguna tool"}
