# ==============================================================================
# SCRIPT_ID: workflow_folder
# DESCRIPTION: Carpeta de workflows que elige el usuario: una subcarpeta por programa (atlas, qgis, arcgis,
#   metashape, envi). Lo que se deja ahi se registra solo; el LLM guarda ahi sus recetas (subcarpeta atlas). Al
#   elegirla se pueden mover los workflows que ya estaban registrados en la carpeta anterior o en el perfil. Abre
#   una receta de AtlasGeo en el editor que eligio el usuario (VS Code, Antigravity, Cursor...), un workflow de un
#   programa con su aplicacion asociada, o la carpeta en el explorador.
# INPUTS: {"carpeta": "str ruta elegida por el usuario", "editor": "str comando o ejecutable"}
# OUTPUTS: {"dict": "carpeta, movidos, registrados; resultado de abrir"}
# DEPENDENCIES: [tools.workflows, shutil, subprocess]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from atlasgeo_ai.tools import workflows
from atlasgeo_ai.tools.config_store import file_lock

# Editores que se ofrecen si estan instalados (comando en el PATH).
KNOWN_EDITORS = {"code": "VS Code", "antigravity": "Antigravity", "cursor": "Cursor", "windsurf": "Windsurf",
                 "notepad++": "Notepad++", "subl": "Sublime Text", "zed": "Zed", "notepad": "Bloc de notas"}


def config() -> dict[str, Any]:
    reg = workflows._load()
    base = reg.get("carpeta")
    return {"carpeta": base, "subcarpetas": {s: str(Path(base) / d) for s, d in workflows.SOFTWARE_DIRS.items()}
            if base else {}, "editor": reg.get("editor") or "", "editores_detectados": detected_editors()}


def detected_editors() -> list[dict[str, str]]:
    return [{"comando": cmd, "nombre": name} for cmd, name in KNOWN_EDITORS.items() if shutil.which(cmd)]


def _under(path: Path, root: Path) -> Path | None:
    try:
        return path.resolve().relative_to(root.resolve())
    except ValueError:
        return None


def set_folder(carpeta: str, mover: bool = False) -> dict[str, Any]:
    """Elige la carpeta de workflows y crea sus subcarpetas. Las recetas que el LLM guardo en el perfil se mueven
    siempre a su subcarpeta; `mover=true` mueve tambien los workflows de la carpeta anterior (nunca sobrescribe)."""
    if not str(carpeta or "").strip():
        return {"error": "Indica la carpeta."}
    path = Path(carpeta).expanduser()
    if path.exists() and not path.is_dir():
        return {"error": f"{path} es un archivo, no una carpeta."}
    path = path.resolve()
    path.mkdir(parents=True, exist_ok=True)
    for sub in workflows.SOFTWARE_DIRS.values():
        (path / sub).mkdir(exist_ok=True)
    moved, skipped = [], []
    with file_lock(workflows.registro_path()):
        reg = workflows._load()
        old = reg.get("carpeta")
        sources = [workflows.legacy_recipes_dir()]
        if mover and old and Path(old).resolve() != path:
            sources.append(Path(old))
        reg["carpeta"] = str(path)
        for nombre, item in reg["workflows"].items():
            src = Path(item["path"])
            if not src.is_file() or not any(_under(src, root) is not None for root in sources):
                continue
            dest = path / workflows.SOFTWARE_DIRS.get(item.get("software"), "") / src.name
            if dest.exists():
                skipped.append(f"{nombre}: ya existe {dest}")
                continue
            shutil.move(str(src), str(dest))
            item["path"] = str(dest.resolve())
            moved.append(nombre)
        workflows._save(reg)
    return {"estado": "ok", "carpeta": str(path), "movidos": moved, "omitidos": skipped, "registrados": scan(),
            "subcarpetas": sorted(workflows.SOFTWARE_DIRS.values())}


def scan() -> list[str]:
    """Registra los workflows nuevos de las subcarpetas (no los ya registrados ni los que el usuario quito)."""
    base = workflows.folder()
    if base is None or not base.is_dir():
        return []
    reg = workflows._load()
    known = {str(Path(w["path"]).resolve()) for w in reg["workflows"].values()}
    ignored = set(reg.get("ignorados") or [])
    added = []
    for sub in workflows.SOFTWARE_DIRS.values():
        folder = base / sub
        if not folder.is_dir():
            continue
        for path in sorted(folder.iterdir()):
            key = str(path.resolve())
            if not path.is_file() or key in known or key in ignored or workflows.workflow_software(path) is None:
                continue
            software = workflows.workflow_software(path)
            alias = workflows.free_alias(workflows._default_alias(path, workflows.read_steps(path, software)))
            res = workflows.add(key, alias)
            if res.get("estado") == "ok":
                added.append(res["nombre"])
                known.add(key)
    return added


def set_editor(editor: str) -> dict[str, Any]:
    """Editor con el que se abren los workflows: un comando del PATH (code, antigravity...) o la ruta a su .exe.
    Vacio = la aplicacion asociada del sistema."""
    editor = (editor or "").strip()
    if editor and _resolve_editor(editor) is None:
        found = ", ".join(e["comando"] for e in detected_editors()) or "ninguno"
        return {"error": f"No encuentro el editor '{editor}'. Usa un comando instalado ({found}) o la ruta a su "
                         "ejecutable."}
    with file_lock(workflows.registro_path()):
        reg = workflows._load()
        reg["editor"] = editor
        workflows._save(reg)
    return {"estado": "ok", "editor": editor or "(aplicacion del sistema)"}


def _resolve_editor(editor: str) -> str | None:
    if Path(editor).is_file():
        return str(Path(editor).resolve())
    return shutil.which(editor)


def _launch(cmd: list[str]) -> None:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    subprocess.Popen(cmd, shell=False, creationflags=flags)


def _system_open(path: Path, reveal: bool = False) -> None:
    if os.name == "nt":
        if reveal and path.is_file():
            _launch(["explorer", f"/select,{path}"])
        else:
            os.startfile(str(path))  # noqa: S606 - ruta de un workflow registrado o de su carpeta
    elif sys.platform == "darwin":
        _launch(["open", "-R", str(path)] if reveal else ["open", str(path)])
    else:
        _launch(["xdg-open", str(path.parent if reveal and path.is_file() else path)])


def open_workflow(nombre: str, carpeta: bool = False) -> dict[str, Any]:
    """Abre el archivo de un workflow registrado en el editor elegido (o la app del sistema); con `carpeta=true`
    muestra el archivo en su carpeta. Sin nombre y con `carpeta=true` abre la carpeta de workflows."""
    if not nombre:
        base = workflows.folder()
        if not carpeta or base is None:
            return {"error": workflows.NO_FOLDER if carpeta else "Indica el workflow."}
        _system_open(base)
        return {"estado": "ok", "abierto": str(base)}
    item = workflows._load()["workflows"].get(nombre)
    if item is None:
        return {"error": f"No hay un workflow llamado '{nombre}'."}
    path = Path(item["path"])
    if not path.is_file():
        return {"error": f"El archivo ya no existe: {path}"}
    if carpeta:
        _system_open(path, reveal=True)
        return {"estado": "ok", "abierto": str(path.parent)}
    if item.get("software") != "atlas":
        # Los workflows de un programa se editan en ese programa: los abre la aplicacion asociada del sistema.
        _system_open(path)
        return {"estado": "ok", "abierto": str(path), "editor": "(aplicacion del sistema)",
                "nota": "Al guardarlo en su programa, AtlasGeo vuelve a leer el workflow solo."}
    editor = workflows._load().get("editor") or ""
    exe = _resolve_editor(editor) if editor else None
    if editor and exe is None:
        return {"error": f"No encuentro el editor '{editor}': elige otro en la configuracion de workflows."}
    if exe:
        is_batch = os.name == "nt" and exe.lower().endswith((".cmd", ".bat"))
        _launch(["cmd", "/c", exe, str(path)] if is_batch else [exe, str(path)])
    else:
        _system_open(path)
    return {"estado": "ok", "abierto": str(path), "editor": editor or "(aplicacion del sistema)",
            "nota": "Al guardar, AtlasGeo vuelve a leer el workflow solo."}
