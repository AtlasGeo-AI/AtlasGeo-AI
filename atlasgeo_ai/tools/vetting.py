# ==============================================================================
# SCRIPT_ID: tools_vetting
# DESCRIPTION: Revision previa de skills de terceros (F6). Antes de registrar una
#   skill ajena: valida que tenga documentos .md, busca scripts embebidos y
#   patrones de prompt-injection, y escanea los scripts con AST (sin ejecutarlos)
#   buscando llamadas de alto riesgo (eval/exec/os.system/shell=True/ctypes...) y
#   de riesgo medio (subprocess, sockets, borrado de archivos).
# INPUTS: {"root": "Path carpeta de la skill ya descargada (sin instalar)"}
# OUTPUTS: {"dict": "reporte con verdict ok|review|blocked y hallazgos"}
# DEPENDENCIES: [ast, executor.ast_inspector]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import ast
import os
import re
from pathlib import Path
from typing import Any

# HIGH_CALLS / MEDIUM_CALLS tienen UNA sola fuente: executor.ast_inspector (se reexportan aquí).
from atlasgeo_ai.executor.ast_inspector import HIGH_CALLS, MEDIUM_CALLS, inspect_tree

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


def format_report(report: dict[str, Any]) -> list[str]:
    """Líneas legibles del reporte (CLI y consola de la WebUI)."""
    icon = {"ok": "OK", "review": "REVISAR", "blocked": "BLOQUEADO"}[report["verdict"]]
    lines = [f"Revisión de {report['kind']} '{report['name']}': {icon}"]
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
