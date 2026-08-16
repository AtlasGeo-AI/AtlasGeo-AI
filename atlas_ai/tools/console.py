# ==============================================================================
# SCRIPT_ID: cli_console
# DESCRIPTION: Motor async de trabajos para la UI FastAPI de AtlasAI. Cada
#   accion (instalar MCP, skill, dependencias, graphify, escanear workspace)
#   se ejecuta como un Job con salida por streaming: las lineas van a un buffer
#   (snapshot) y a un queue async que alimenta un endpoint SSE. Sin LLM.
# INPUTS: {"kind": "nombre del handler + params"}
# OUTPUTS: {"JobRunner": "start/stream/list + handlers"}
# DEPENDENCIES: [asyncio, subprocess, cli.config_store]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import asyncio
import json
import platform
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from atlas_ai.tools import graphify_mgr, mcp_mgr, projects, resources
from atlas_ai.tools.config_store import AtlasConfig
from atlas_ai.paths import logs_dir, user_mcps_dir

CREATE_NO_WINDOW = 0x08000000 if platform.system() == "Windows" else 0


async def _exec(cmd: list[str], cwd: Path | None, job: "Job") -> int:
    """Ejecuta un subproceso volcando su stdout/stderr al job, línea a línea."""
    job.emit("cmd", "> " + " ".join(cmd))
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(cwd) if cwd else None,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        creationflags=CREATE_NO_WINDOW,
    )
    while True:
        chunk = await proc.stdout.readline()
        if not chunk:
            break
        text = chunk.decode("utf-8", errors="replace").rstrip()
        if text:
            job.emit("out", text)
    return await proc.wait()


def _py() -> str:
    return sys.executable or "python"


# ---------------------------------------------------------------------------
# Handlers (cada uno emit líneas al Job)
# ---------------------------------------------------------------------------


async def h_install_mcp(job: "Job", p: dict[str, Any]) -> None:
    import re

    source = p["source"]
    name = p.get("name") or None
    MCP_DEST = user_mcps_dir()

    job.emit("sys", f"Preparando MCP desde {source}")
    src = Path(source)
    base_name = name or (src.name if src.is_dir() else mcp_mgr._guess_from_url(source))
    safe = mcp_mgr.sanitize_name(base_name) if hasattr(mcp_mgr, "sanitize_name") else base_name

    if re.match(r"^https?://", source):
        if not mcp_mgr._git_available():
            raise SystemExit("git no está instalado. Instálalo para descargar MCPs desde GitHub.")
        tmp = MCP_DEST / f".{safe}_download"
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
        job.emit("sys", f"Descargando {source} (git clone --depth 1)...")
        code = await _exec(["git", "clone", "--depth", "1", source, str(tmp)], MCP_DEST, job)
        if code != 0:
            raise SystemExit(f"fallo al clonar {source}")
        mcp_mgr._clean_tree(tmp)
        prepared = tmp
    elif src.is_dir():
        job.emit("sys", f"Copiando '{src}' sin .git/.venv/...")
        prepared = mcp_mgr._clean_copies(src)
    else:
        raise SystemExit(f"ruta inválida: {source}")

    entry = mcp_mgr._find_entry(prepared, safe)
    job.emit("sys", f"Entry point detectado: {entry}")

    final = MCP_DEST / safe
    if final.exists():
        shutil.rmtree(final, ignore_errors=True)
    shutil.move(str(prepared), str(final))
    job.emit("ok", f"Carpeta instalada en {final}")

    manifest = None
    for fname in ("pyproject.toml", "requirements.txt"):
        if (final / fname).exists():
            manifest = final / fname
            break
    if manifest is not None:
        job.emit("sys", f"Instalando dependencias ({manifest.name})...")
        if shutil.which("uv"):
            if manifest.name == "requirements.txt":
                cmd = ["uv", "pip", "install", "-r", str(manifest)]
            else:
                cmd = ["uv", "pip", "install", "-e", str(final)]
        else:
            cmd = [_py(), "-m", "pip", "install", "-r", str(manifest)]
        code = await _exec(cmd, None, job)
        if code != 0:
            raise SystemExit("fallo al instalar dependencias")
        job.emit("ok", "Dependencias instaladas")
    else:
        job.emit("warn", "Sin manifest de dependencias (omitido)")

    config = AtlasConfig()
    config.register_mcp(safe, source=source, path=str(final), entry=entry, active=True)
    data = config.load()
    if "*" not in data["use_mcps"]:
        data["use_mcps"].append("*")
    config.save(data)
    job.emit("ok", f"MCP '{safe}' registrado y activado en el gateway")


async def h_update_mcp(job: "Job", p: dict[str, Any]) -> None:
    name = p["name"]
    config = AtlasConfig()
    entry = config.list_mcps().get(name)
    if entry is None:
        raise SystemExit(f"MCP '{name}': no registrado")
    path = Path(entry["path"])
    if not path.exists():
        raise SystemExit("carpeta faltante")
    if entry.get("source", "").startswith(("http://", "https://")):
        job.emit("sys", f"git pull en {path}")
        code = await _exec(["git", "-C", str(path), "pull"], None, job)
        if code != 0:
            raise SystemExit("git pull falló")
        job.emit("ok", f"MCP '{name}' actualizado")
    else:
        job.emit("warn", "Origen local: sin git remoto, nada que actualizar")


async def h_remove_mcp(job: "Job", p: dict[str, Any]) -> None:
    name = p["name"]
    delete = bool(p.get("delete", True))
    rep = mcp_mgr.remove_mcp(name, yes=True, delete_folder=delete)
    if rep.get("estado") == "no_registrado":
        raise SystemExit(f"MCP '{name}': no registrado")
    if rep.get("estado") == "eliminado":
        job.emit("ok", f"MCP '{name}' eliminado (carpeta borrada)")
    else:
        job.emit("ok", f"MCP '{name}' desregistrado ({rep.get('carpeta', '-')})")


async def h_use_mcps(job: "Job", p: dict[str, Any]) -> None:
    raw = p.get("names", "all")
    names = ["*"] if isinstance(raw, str) and raw.strip().lower() == "all" else [
        n.strip() for n in (raw.split(",") if isinstance(raw, str) else raw) if n.strip()
    ]
    rep = mcp_mgr.use_mcps(["*"] if names == ["all"] else names, AtlasConfig())
    if "error" in rep:
        raise SystemExit(rep["error"])
    job.emit("ok", "MCPs activos: " + ", ".join(rep["use_mcps"]))


async def h_install_skill(job: "Job", p: dict[str, Any]) -> None:
    import re
    name = p["name_or_path"]
    job.emit("sys", f"Registrando skill: {name}")
    if re.match(r"^https?://", name.strip()):
        # Instalar desde GitHub / URL git
        if not shutil.which("git"):
            raise SystemExit("git no está instalado. Instálalo para descargar skills desde GitHub.")
        job.emit("sys", f"Descargando skill desde {name} (git clone --depth 1)...")
        rep = await asyncio.to_thread(resources.add_skill_git, name, True)
        if rep.get("estado") == "clone_fallo":
            raise SystemExit("git clone falló: " + rep.get("salida", ""))
        job.emit("ok", f"Skill '{rep['skill']}' clonada -> {rep['path']}")
    else:
        rep = resources.add_skill(name, yes=True)
        if "error" in rep:
            raise SystemExit(rep.get("error") + " · " + rep.get("sugerencia", ""))
        job.emit("ok", f"Skill '{rep['skill']}' {rep['estado']} -> {rep['path']}")


async def h_remove_skill(job: "Job", p: dict[str, Any]) -> None:
    name = p["name"]
    rep = resources.remove_skill(name, yes=True)
    if rep.get("estado") == "no_registrado":
        raise SystemExit(f"Skill '{name}': no registrado")
    job.emit("ok", f"Skill '{name}': {rep['estado']}")


async def h_update_skill(job: "Job", p: dict[str, Any]) -> None:
    name = p["name"]
    job.emit("sys", f"Actualizando skill '{name}'...")
    rep = await asyncio.to_thread(resources.update_skill, name, True)
    estado = rep.get("estado", "")
    if estado == "no_registrado":
        raise SystemExit(f"Skill '{name}': no registrado")
    if estado == "clone_fallo":
        raise SystemExit("git clone falló: " + rep.get("salida", ""))
    if estado == "sin_origen":
        raise SystemExit(f"Skill '{name}' no tiene origen definido para actualizar")
    job.emit("ok", f"Skill '{name}' {estado} -> {rep.get('path', '')}")


async def h_install_deps(job: "Job", p: dict[str, Any]) -> None:
    from atlas_ai.tools.config_store import REPO_ROOT

    uv = shutil.which("uv")
    if uv:
        job.emit("sys", "uv sync (instala dependencias del proyecto)...")
        code = await _exec([uv, "sync"], REPO_ROOT, job)
        if code != 0:
            raise SystemExit("uv sync falló")
    else:
        job.emit("sys", "pip install -e . (sin uv)...")
        code = await _exec([_py(), "-m", "pip", "install", "-e", "."], REPO_ROOT, job)
        if code != 0:
            raise SystemExit("pip install falló")
    job.emit("ok", "Dependencias del proyecto instaladas")


async def h_graphify_install(job: "Job", p: dict[str, Any]) -> None:
    from atlas_ai.tools.config_store import REPO_ROOT

    raw = p.get("platforms", "")
    plats = [x.strip() for x in (raw.split(",") if isinstance(raw, str) else raw) if x.strip()]
    plats = plats or graphify_mgr.DEFAULT_PLATFORMS
    valid = set(graphify_mgr.VALID_PLATFORMS)
    unknown = [x for x in plats if x not in valid]
    if unknown:
        raise SystemExit(f"plataformas no soportadas: {unknown}")
    bin_path = shutil.which("graphify")
    if not bin_path:
        raise SystemExit("graphify no está en el PATH (uv tool install graphifyy)")
    for pl in plats:
        job.emit("sys", f"Instalando skill graphify en {pl}...")
        code = await _exec([bin_path, "install", "--platform", pl], REPO_ROOT, job)
        if code != 0:
            raise SystemExit(f"graphify install {pl} falló")
        job.emit("ok", f"graphify instalado en {pl}")


async def h_graphify_uninstall(job: "Job", p: dict[str, Any]) -> None:
    from atlas_ai.tools.config_store import REPO_ROOT

    pl = (p.get("platform") or p.get("platforms") or "").strip()
    if not pl:
        raise SystemExit("plataforma requerida")
    bin_path = shutil.which("graphify")
    if not bin_path:
        raise SystemExit("graphify no está en el PATH")
    job.emit("sys", f"Desinstalando graphify de {pl}...")
    code = await _exec([bin_path, "uninstall", pl], REPO_ROOT, job)
    if code != 0:
        raise SystemExit(f"graphify rm {pl} falló")
    job.emit("ok", f"graphify quitado de {pl}")


async def h_graphify_update(job: "Job", p: dict[str, Any]) -> None:
    from atlas_ai.tools.config_store import REPO_ROOT

    bin_path = shutil.which("graphify")
    if not bin_path:
        raise SystemExit("graphify no está en el PATH")
    job.emit("sys", "Actualizando grafo de conocimiento (AST)...")
    code = await _exec([bin_path, "update", "."], REPO_ROOT, job)
    if code != 0:
        raise SystemExit("graphify update falló")
    job.emit("ok", "Grafo actualizado en graphify-out/")


async def h_add_workspace(job: "Job", p: dict[str, Any]) -> None:
    rep = await asyncio.to_thread(
        resources.add_workspace, p["name"], p["path"], create=bool(p.get("create", False))
    )
    if rep.get("estado") == "no_encontrado":
        raise SystemExit(f"carpeta no encontrada: {rep.get('ruta')}")
    counts = ", ".join(f"{k}={v}" for k, v in sorted(rep.get("counts", {}).items()) if v) or "-"
    job.emit("ok", f"Workspace '{rep['workspace']}' escaneado en {rep['path']}")
    job.emit("out", f"Catálogo: {counts}")


async def h_rescan_workspace(job: "Job", p: dict[str, Any]) -> None:
    rep = await asyncio.to_thread(resources.rescan_workspace, p["name"])
    if rep.get("estado") == "no_registrado":
        raise SystemExit(f"workspace '{p['name']}': no registrado")
    counts = ", ".join(f"{k}={v}" for k, v in sorted(rep.get("counts", {}).items()) if v) or "-"
    job.emit("ok", f"Workspace '{p['name']}' re-escaneado")
    job.emit("out", f"Catálogo: {counts}")


async def h_remove_workspace(job: "Job", p: dict[str, Any]) -> None:
    rep = await asyncio.to_thread(resources.remove_workspace, p["name"])
    if rep.get("estado") == "no_registrado":
        raise SystemExit(f"workspace '{p['name']}': no registrado")
    job.emit("ok", f"Workspace '{p['name']}': {rep['estado']}")


async def h_add_spatial_db(job: "Job", p: dict[str, Any]) -> None:
    rep = await asyncio.to_thread(resources.add_spatial_db, p["name"], p["path"])
    if rep.get("estado") == "no_encontrado":
        raise SystemExit(f"BD no encontrada: {rep['path']}")
    job.emit("ok", f"BD espacial '{rep['db']}' registrada -> {rep['path']}")


async def h_add_spatial_dbs(job: "Job", p: dict[str, Any]) -> None:
    """Registra VARIAS BDs espaciales en un solo job (un archivo = una BD,
    el nombre se toma del nombre del archivo)."""
    files = p.get("files") or []
    if isinstance(files, str):
        files = [f.strip() for f in files.split(";") if f.strip()]
    files = [str(f).strip().strip('"') for f in files if str(f).strip()]
    if not files:
        raise SystemExit("no se recibieron archivos de BD")
    ok = fail = 0
    for file in files:
        rep = await asyncio.to_thread(resources.add_spatial_db, Path(file).stem, file)
        if rep.get("estado") == "no_encontrado":
            job.emit("err", f"[error] BD no encontrada: {rep.get('path')}")
            fail += 1
        else:
            job.emit("ok", f"BD espacial '{rep['db']}' registrada -> {rep['path']}")
            ok += 1
    if not ok and fail:
        raise SystemExit(f"ninguna BD válida ({fail} archivo(s) no encontrado(s))")
    if fail:
        job.emit("warn", f"{ok} registrada(s), {fail} con error")


async def h_remove_spatial_db(job: "Job", p: dict[str, Any]) -> None:
    rep = await asyncio.to_thread(resources.remove_spatial_db, p["name"])
    if rep.get("estado") == "no_registrada":
        raise SystemExit(f"BD '{p['name']}': no registrada")
    job.emit("ok", f"BD espacial '{p['name']}': {rep['estado']}")


async def h_add_postgis(job: "Job", p: dict[str, Any]) -> None:
    rep = await asyncio.to_thread(
        resources.add_postgis_conn,
        p["name"],
        host=p.get("host", "localhost"),
        port=int(p.get("port") or 5432),
        user=p.get("user", "postgres"),
        password=p.get("password", ""),
        dbname=p.get("dbname", "postgis_db"),
    )
    job.emit("ok", f"Conexión PostGIS '{rep['conn']}' registrada "
                   f"({rep['host']}:{rep['port']}/{rep['dbname']} as {rep['user']})")


async def h_remove_postgis(job: "Job", p: dict[str, Any]) -> None:
    rep = await asyncio.to_thread(resources.remove_postgis_conn, p["name"])
    if rep.get("estado") == "no_registrada":
        raise SystemExit(f"Conexión '{p['name']}': no registrada")
    job.emit("ok", f"Conexión PostGIS '{p['name']}': {rep['estado']}")


async def h_set_obsidian(job: "Job", p: dict[str, Any]) -> None:
    config = AtlasConfig()
    url = p.get("url", "")
    token = p.get("token", "")
    if url:
        config.set_obsidian(url=url)
    if token:
        config.set_obsidian(token=token)
    job.emit("ok", "Conexión Obsidian guardada en atlas_config.json")


async def h_project_resume(job: "Job", p: dict[str, Any]) -> None:
    rep = await asyncio.to_thread(projects.resume, p["name"])
    if rep.get("estado") == "no_registrado":
        raise SystemExit(f"proyecto '{p['name']}': no registrado")
    job.emit("ok", f"Proyecto '{p['name']}' retomado desde {rep['md_path']}")
    job.emit("out", (rep.get("markdown") or "")[:800])


async def h_project_remove(job: "Job", p: dict[str, Any]) -> None:
    ok = await asyncio.to_thread(projects.remove, p["name"])
    if not ok:
        raise SystemExit(f"proyecto '{p['name']}': no registrado")
    job.emit("ok", f"Proyecto '{p['name']}' eliminado del registro maestro")


async def h_edit_workspace(job: "Job", p: dict[str, Any]) -> None:
    """Renombra un workspace (mantiene ruta y catálogo)."""
    name = p["name"]
    new_name = (p.get("new_name") or "").strip() or name
    rep = await asyncio.to_thread(resources.rename_workspace, name, new_name)
    if rep.get("estado") == "no_registrado":
        raise SystemExit(f"workspace '{name}': no registrado")
    job.emit("ok", f"Workspace '{name}' renombrado a '{rep['nuevo']}'")


async def h_edit_mcp(job: "Job", p: dict[str, Any]) -> None:
    config = AtlasConfig()
    name = p["name"]
    entry = config.list_mcps().get(name)
    if entry is None:
        raise SystemExit(f"MCP '{name}': no registrado")
    new_name = (p.get("new_name") or "").strip() or name
    if new_name != name:
        if not config.rename_mcp(name, new_name):
            raise SystemExit(f"MCP '{new_name}': ya existe")
    entry_new = (p.get("entry") or "").strip()
    if entry_new:
        config.set_mcp_entry(new_name, entry_new)
    active = (p.get("active") or "").strip()
    if active in ("1", "0"):
        config.set_mcp_active(new_name, active == "1")
    job.emit("ok", f"MCP '{name}' editado")


async def h_edit_skill(job: "Job", p: dict[str, Any]) -> None:
    config = AtlasConfig()
    name = p["name"]
    entry = config.list_skills().get(name)
    if entry is None:
        raise SystemExit(f"skill '{name}': no registrado")
    new_name = (p.get("new_name") or "").strip() or name
    if new_name != name:
        if not config.rename_skill(name, new_name):
            raise SystemExit(f"skill '{new_name}': ya existe")
    active = (p.get("active") or "").strip()
    if active in ("1", "0"):
        config.set_skill_active(new_name, active == "1")
    job.emit("ok", f"Skill '{name}' editado")


async def h_edit_spatial_db(job: "Job", p: dict[str, Any]) -> None:
    config = AtlasConfig()
    name = p["name"]
    entry = config.list_spatial_dbs().get(name)
    if entry is None:
        raise SystemExit(f"BD '{name}': no registrada")
    new_name = (p.get("new_name") or "").strip() or name
    if new_name != name:
        if not config.rename_spatial_db(name, new_name):
            raise SystemExit(f"BD '{new_name}': ya existe")
    new_path = (p.get("path") or "").strip()
    if new_path:
        if not Path(new_path).is_file():
            raise SystemExit(f"BD no encontrada: {new_path}")
        config.set_spatial_db_path(new_name, new_path)
    job.emit("ok", f"BD espacial '{name}' editada")


async def h_edit_postgis(job: "Job", p: dict[str, Any]) -> None:
    config = AtlasConfig()
    name = p["name"]
    entry = config.list_postgis_conns().get(name)
    if entry is None:
        raise SystemExit(f"Conexión '{name}': no registrada")
    new_name = (p.get("new_name") or "").strip() or name
    updated = config.update_postgis_conn(
        name,
        host=p.get("host") or None,
        port=int(p.get("port") or 0) or None,
        user=p.get("user") or None,
        password=p.get("password") or None,
        dbname=p.get("dbname") or None,
    )
    if not updated:
        raise SystemExit(f"Conexión '{name}': no registrada")
    if new_name != name:
        if not config.rename_postgis_conn(name, new_name):
            raise SystemExit(f"Conexión '{new_name}': ya existe")
    job.emit("ok", f"Conexión PostGIS '{name}' editada")


async def h_edit_project(job: "Job", p: dict[str, Any]) -> None:
    name = p["name"]
    new_name = (p.get("new_name") or "").strip() or name
    rep = await asyncio.to_thread(resources.rename_workspace, name, new_name)
    if rep.get("estado") == "no_registrado":
        raise SystemExit(f"proyecto '{name}': no registrado")
    job.emit("ok", f"Proyecto '{name}' renombrado a '{rep['nuevo']}'")


async def h_rename_file(job: "Job", p: dict[str, Any]) -> None:
    raw = (p.get("path") or "").strip().strip('"')
    new_name = (p.get("new_name") or "").strip()
    if not raw or not new_name:
        raise SystemExit("path y new_name requeridos")
    src = Path(raw)
    if not src.exists():
        raise SystemExit(f"archivo no encontrado: {raw}")
    if not _within_workspace(src):
        raise SystemExit("ruta fuera de workspaces registrados")
    if any(c in new_name for c in '/\\:*?"<>|'):
        raise SystemExit("nombre de archivo no válido")
    dest = src.parent / new_name
    if dest.exists():
        raise SystemExit(f"ya existe: {dest}")
    await asyncio.to_thread(src.rename, dest)
    job.emit("ok", f"Archivo renombrado: {src.name} -> {new_name}")


async def h_delete_file(job: "Job", p: dict[str, Any]) -> None:
    raw = (p.get("path") or "").strip().strip('"')
    if not raw:
        raise SystemExit("path requerido")
    target = Path(raw)
    if not target.exists():
        raise SystemExit(f"archivo no encontrado: {raw}")
    if not _within_workspace(target):
        raise SystemExit("ruta fuera de workspaces registrados")
    await asyncio.to_thread(_move_to_trash, target)
    job.emit("ok", f"Archivo movido a la papelera de Atlas: {raw}")


def _within_workspace(path: Path) -> bool:
    """True si `path` vive dentro de un workspace registrado (seguridad)."""
    config = AtlasConfig()
    root = Path(path).resolve()
    for w in config.list_workspaces().values():
        try:
            root.relative_to(Path(w["path"]).resolve())
            return True
        except ValueError:
            continue
    return False


def _move_to_trash(target: Path) -> None:
    from atlas_ai.paths import user_home

    trash = user_home() / "trash"
    trash.mkdir(parents=True, exist_ok=True)
    dest = trash / target.name
    if dest.exists():
        dest = trash / f"{target.stem}_{target.name}"
    shutil.move(str(target), str(dest))


async def h_set_active_workspace(job: "Job", p: dict[str, Any]) -> None:
    """Activa/desactiva un workspace en la lista de ACTIVOS (varios a la vez).
    active='0' lo quita; cualquier otro valor (o ausencia) lo agrega."""
    name = (p.get("workspace") or "").strip()
    config = AtlasConfig()
    if name and name not in config.list_workspaces():
        raise SystemExit(f"workspace '{name}': no registrado")
    actives = config.get_active_workspaces()
    if not name:
        job.emit("ok", f"Workspaces activos: {', '.join(actives) or 'ninguno'}")
        return
    add = str(p.get("active", "1")) != "0"
    if add and name not in actives:
        actives.append(name)
    elif not add:
        actives = [a for a in actives if a != name]
    config.set_active_workspaces(actives)
    job.emit("ok", f"Workspace '{name}' " + ("ACTIVADO" if add else "desactivado"))


HANDLERS: dict[str, Any] = {
    "install-mcp": h_install_mcp,
    "update-mcp": h_update_mcp,
    "remove-mcp": h_remove_mcp,
    "use-mcps": h_use_mcps,
    "install-skill": h_install_skill,
    "update-skill": h_update_skill,
    "remove-skill": h_remove_skill,
    "install-deps": h_install_deps,
    "graphify-install": h_graphify_install,
    "graphify-uninstall": h_graphify_uninstall,
    "graphify-update": h_graphify_update,
    "add-workspace": h_add_workspace,
    "rescan-workspace": h_rescan_workspace,
    "remove-workspace": h_remove_workspace,
    "set-active-workspace": h_set_active_workspace,
    "edit-workspace": h_edit_workspace,
    "edit-mcp": h_edit_mcp,
    "edit-skill": h_edit_skill,
    "edit-spatial-db": h_edit_spatial_db,
    "edit-postgis": h_edit_postgis,
    "edit-project": h_edit_project,
    "rename-file": h_rename_file,
    "delete-file": h_delete_file,
    "add-spatial-db": h_add_spatial_db,
    "add-spatial-dbs": h_add_spatial_dbs,
    "remove-spatial-db": h_remove_spatial_db,
    "add-postgis": h_add_postgis,
    "remove-postgis": h_remove_postgis,
    "set-obsidian": h_set_obsidian,
    "project-resume": h_project_resume,
    "project-remove": h_project_remove,
}

TITLES: dict[str, str] = {
    "install-mcp": "Instalar MCP",
    "update-mcp": "Actualizar MCP",
    "remove-mcp": "Eliminar MCP",
    "use-mcps": "Activar MCPs",
    "install-skill": "Instalar skill",
    "update-skill": "Actualizar skill",
    "remove-skill": "Eliminar skill",
    "install-deps": "Instalar dependencias",
    "graphify-install": "Instalar graphify",
    "graphify-uninstall": "Desinstalar graphify",
    "graphify-update": "Actualizar grafo (graphify)",
    "add-workspace": "Cargar workspace",
    "rescan-workspace": "Rescanear workspace",
    "remove-workspace": "Eliminar workspace",
    "set-active-workspace": "Activar workspace",
    "edit-workspace": "Editar workspace",
    "edit-mcp": "Editar MCP",
    "edit-skill": "Editar skill",
    "edit-spatial-db": "Editar BD espacial",
    "edit-postgis": "Editar PostGIS",
    "edit-project": "Editar proyecto",
    "rename-file": "Renombrar archivo",
    "delete-file": "Eliminar archivo",
    "add-spatial-db": "Registrar BD espacial",
    "add-spatial-dbs": "Cargar BDs espaciales",
    "remove-spatial-db": "Eliminar BD espacial",
    "add-postgis": "Registrar PostGIS",
    "remove-postgis": "Eliminar PostGIS",
    "set-obsidian": "Guardar Obsidian",
    "project-resume": "Retomar proyecto",
    "project-remove": "Quitar proyecto",
}


class Job:
    """Un trabajo en ejecución: buffer de líneas + cola para SSE."""

    def __init__(self, kind: str, title: str) -> None:
        self.id = uuid4().hex[:10]
        self.kind = kind
        self.title = title
        self.status = "running"
        self.error: str | None = None
        self.created_at = datetime.now().isoformat(timespec="seconds")
        self.finished_at: str | None = None
        self.lines: list[dict[str, str]] = []
        self._queue: asyncio.Queue[dict[str, str]] = asyncio.Queue()

    def emit(self, stream: str, text: str) -> None:
        row = {
            "ts": datetime.now().strftime("%H:%M:%S"),
            "stream": stream,
            "text": text,
        }
        self.lines.append(row)
        self._queue.put_nowait(row)
        self._write_log(row)

    @staticmethod
    def _write_log(row: dict[str, str]) -> None:
        """Persiste cada línea en el log centralizado ~/.atlasai/logs/system.log
        (Regla de Centralización de Registros): la UI lo muestra en vivo."""
        try:
            log_dir = logs_dir()
            log_dir.mkdir(parents=True, exist_ok=True)
            with (log_dir / "system.log").open("a", encoding="utf-8") as fh:
                fh.write(f"[{row['ts']}] [{row['stream']}] {row['text']}\n")
        except OSError:
            pass

    def finish(self, status: str, error: str | None = None) -> None:
        self.status = status
        self.error = error
        self.finished_at = datetime.now().isoformat(timespec="seconds")

    def snapshot(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "title": self.title,
            "status": self.status,
            "error": self.error,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
            "lines": list(self.lines),
        }


class JobRunner:
    """Registro de Jobs activos con stream SSE."""

    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._max = 50

    def start(self, kind: str, params: dict[str, Any] | None = None) -> str:
        title = TITLES.get(kind, kind)
        job = Job(kind, title)
        self._jobs[job.id] = job
        if len(self._jobs) > self._max:
            # poda: conservar los más recientes
            for old_id in list(self._jobs)[: len(self._jobs) - self._max]:
                self._jobs.pop(old_id, None)
        handler = HANDLERS.get(kind)
        if handler is None:
            job.emit("err", f"Tipo de trabajo desconocido: {kind}")
            job.finish("error", f"unknown kind {kind}")
            return job.id
        asyncio.get_running_loop().create_task(self._run(job, handler, params or {}))
        return job.id

    async def _run(self, job: Job, handler: Any, params: dict[str, Any]) -> None:
        try:
            await handler(job, params)
            job.emit("ok", "Proceso completado correctamente")
            job.finish("success")
        except SystemExit as exc:
            msg = str(exc) or "cancelado"
            job.emit("err", f"[error] {msg}")
            job.finish("error", msg)
        except Exception as exc:  # noqa: BLE001
            msg = f"{type(exc).__name__}: {exc}"
            job.emit("err", f"[error] {msg}")
            job.finish("error", msg)

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def list(self) -> list[dict[str, Any]]:
        return [j.snapshot() for j in reversed(list(self._jobs.values()))]

    async def stream(self, job_id: str):
        """Generador SSE: primero el buffer y luego las líneas vivas."""
        job = self.get(job_id)
        if job is None:
            yield {"event": "error", "data": json.dumps({"error": "job no encontrado"})}
            return
        sent = 0
        while True:
            lines = list(job.lines)
            while sent < len(lines):
                yield {"event": "line", "data": json.dumps(lines[sent])}
                sent += 1
            if job.status != "running":
                yield {"event": "done", "data": json.dumps(
                    {"status": job.status, "error": job.error})}
                return
            try:
                row = await asyncio.wait_for(job._queue.get(), timeout=15)
                yield {"event": "line", "data": json.dumps(row)}
                sent = max(sent, len(job.lines))
            except asyncio.TimeoutError:
                yield {"event": "ping", "data": ""}


def state() -> dict[str, Any]:
    config = AtlasConfig()
    return {
        "active_workspaces": config.get_active_workspaces(),
        "active_workspace": config.get_active_workspace(),
        "skills": [{"name": k, "path": v.get("path", ""), "active": v.get("active", True)}
                   for k, v in resources.list_skills(config).items()],
        "mcps": [{"name": k, "path": v.get("path", ""), "entry": v.get("entry", ""),
                  "active": v.get("active", True), "source": v.get("source", "")}
                 for k, v in mcp_mgr.list_mcps(config).items()],
        "obsidian": {"url": config.get_obsidian().get("url", ""),
                     "token_set": bool(config.get_obsidian().get("token", ""))},
        "use_mcps": config.get_use_mcps(),
        "workspaces": [
            {"name": k, "path": v.get("path", ""), "counts": v.get("counts", {}),
             "scanned_at": v.get("scanned_at", ""), "active": bool(v.get("active", False))}
            for k, v in resources.list_workspaces(config).items()
        ],
        "spatial_dbs": [
            {"name": k, "path": v.get("path", "")}
            for k, v in resources.list_spatial_dbs(config).items()
        ],
        "postgis_conns": [
            {"name": k, "host": v.get("host", ""), "port": v.get("port", 5432),
             "user": v.get("user", ""), "dbname": v.get("dbname", ""),
             "password_set": bool(v.get("password", ""))}
            for k, v in resources.list_postgis_conns(config).items()
        ],
        "graphify": graphify_mgr.status(),
        "projects": projects.list(),
        "system": {
            "python": sys.executable,
            "uv": shutil.which("uv"),
            "graphify_bin": shutil.which("graphify"),
            "git": shutil.which("git"),
            "mcp_dir": str(user_mcps_dir()),
        },
    }


def workspace_catalog(name: str) -> dict[str, Any]:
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