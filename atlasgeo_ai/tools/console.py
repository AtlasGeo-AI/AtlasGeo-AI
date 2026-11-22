# ==============================================================================
# SCRIPT_ID: cli_console
# DESCRIPTION: Motor async de trabajos para la UI FastAPI de AtlasGeo AI. Cada
#   accion (skill, dependencias, graphify, escanear workspace)
#   se ejecuta como un Job con salida por streaming: las lineas van a un buffer
#   (snapshot) y a un queue async que alimenta un endpoint SSE. Sin LLM.
# INPUTS: {"kind": "nombre del handler + params"}
# OUTPUTS: {"JobRunner": "start/stream/list + handlers"}
# DEPENDENCIES: [asyncio, subprocess, cli.config_store]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import asyncio
import contextlib
import json
import math
import os
import threading
import platform
import shutil
import sys
import tempfile
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from atlasgeo_ai.tools import graphify_mgr, lidar_stage, projects, resources
from atlasgeo_ai.tools.config_store import AtlasConfig
from atlasgeo_ai.paths import logs_dir

CREATE_NO_WINDOW = 0x08000000 if platform.system() == "Windows" else 0


async def _exec(cmd: list[str], cwd: Path | None, job: "Job", env: dict[str, str] | None = None) -> int:
    """Ejecuta un subproceso volcando su stdout/stderr al job, línea a línea."""
    job.emit("cmd", "> " + " ".join(cmd))
    run_env = None
    if env:
        import os

        run_env = {**os.environ, **env}
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(cwd) if cwd else None,
        env=run_env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        creationflags=CREATE_NO_WINDOW,
    )
    try:
        while True:
            try:
                chunk = await proc.stdout.readline()
            except ValueError:
                # Linea mas larga que el limite del StreamReader (p. ej. progreso sin
                # saltos de linea): se descarta en vez de abortar el job con el
                # subproceso bloqueado escribiendo a una tuberia llena.
                job.emit("warn", "(línea de salida demasiado larga omitida)")
                continue
            if not chunk:
                break
            text = chunk.decode("utf-8", errors="replace").rstrip()
            if text:
                job.emit("out", text)
        return await proc.wait()
    finally:
        # Cancelacion (Descartar/Matar) o error: no dejar huerfano pip/git/uv.
        if proc.returncode is None:
            with contextlib.suppress(ProcessLookupError, OSError):
                proc.kill()
            with contextlib.suppress(Exception, asyncio.CancelledError):
                await asyncio.wait_for(proc.wait(), timeout=5)


def _py() -> str:
    return sys.executable or "python"


# ---------------------------------------------------------------------------
# Handlers (cada uno emit líneas al Job)
# ---------------------------------------------------------------------------


async def h_install_skill(job: "Job", p: dict[str, Any]) -> None:
    import re
    name = p["name_or_path"]
    job.emit("sys", f"Registrando skill: {name}")
    if re.match(r"^https?://", name.strip()):
        # Instalar desde GitHub / URL git
        if not shutil.which("git"):
            raise SystemExit("Git no está instalado. Instale Git para esta operación (https://git-scm.com/ o GitHub Desktop).")
        job.emit("sys", f"Descargando skill desde {name} (git clone --depth 1)...")
        allow_risky = str(p.get('allow_risky', '')).lower() in ('1', 'true', 'on', 'yes')
        rep = await asyncio.to_thread(resources.add_skill_git, name, True, allow_risky)
        for line in rep.get('revision_lines', []):
            job.emit('warn' if rep.get('revision', {}).get('verdict') != 'ok' else 'sys', line)
        if rep.get('estado') in ('bloqueada', 'rechazada_riesgo'):
            raise SystemExit('Skill NO instalada: ' + ('no es una skill válida' if rep['estado'] == 'bloqueada' else "hallazgos sospechosos (marca 'Permitir código de riesgo' si confías en el origen)"))
        if rep.get("estado") == "sin_git":
            raise SystemExit(rep.get("salida", "Git no está instalado. Instale Git para esta operación (https://git-scm.com/ o GitHub Desktop)."))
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
    if estado == "sin_git":
        raise SystemExit(rep.get("salida", "Git no está instalado. Instale Git para esta operación (https://git-scm.com/ o GitHub Desktop)."))
    if estado == "clone_fallo":
        raise SystemExit("git clone falló: " + rep.get("salida", ""))
    if estado == "sin_origen":
        raise SystemExit(f"Skill '{name}' no tiene origen definido para actualizar")
    job.emit("ok", f"Skill '{name}' {estado} -> {rep.get('path', '')}")


async def h_install_deps(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.tools.config_store import REPO_ROOT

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


async def h_install_qgis_plugin(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.tools.installer import _install_qgis_plugin

    job.emit("sys", "Copiando el plugin MCP al perfil de QGIS...")
    res = await asyncio.to_thread(_install_qgis_plugin, True)
    if not res.get("instalado"):
        raise SystemExit(res.get("mensaje", "no se pudo copiar el plugin"))
    job.emit("ok", res.get("mensaje", "plugin copiado"))


async def h_install_arcgis(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.tools.installer import _configure_arcgis_pro

    job.emit("sys", "Detectando ArcGIS Pro (rutas típicas + registro de Windows)...")
    res = await asyncio.to_thread(_configure_arcgis_pro)
    if not res.get("instalado"):
        raise SystemExit(res.get("mensaje", "no se detectó ArcGIS Pro"))
    if res.get("arcpy_importable"):
        job.emit("ok", f"ARCPY_PYTHON_PATH configurado: {res.get('python_path')}")
    else:
        job.emit("warn", f"Ruta configurada ({res.get('python_path')}) pero 'import arcpy' falló — revisa la licencia")


async def h_install_arcgis_addin(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.commands import arcgis_cmd

    job.emit("sys", "Copiando el add-in «AtlasGeo AI Bridge» a Documentos\\ArcGIS\\AddIns\\ArcGISPro...")
    res = await asyncio.to_thread(arcgis_cmd.install)
    if not res.get("ok"):
        raise SystemExit(res.get("error", "no se pudo instalar el add-in"))
    job.emit("ok", f"Add-in instalado ({res.get('variant')}) en {res.get('installed_to')}")
    job.emit("sys", "Abre (o reinicia) ArcGIS Pro: el puente conecta al iniciar.")


async def h_install_envi_extension(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.commands import envi_cmd

    job.emit("sys", "Copiando la extensión «AtlasGeo Bridge» a la carpeta de extensiones de ENVI...")
    res = await asyncio.to_thread(envi_cmd.install)
    if not res.get("ok"):
        raise SystemExit(res.get("error", "no se pudo instalar la extensión"))
    job.emit("ok", f"Extensión {res.get('bridge_version')} instalada en {res.get('installed_to')}")
    job.emit("sys", "Abre (o reinicia) ENVI: en su menú de extensiones aparece «AtlasGeo Bridge (conectar/desconectar)».")


async def h_install_metashape_bridge(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.commands import metashape_cmd

    job.emit("sys", "Copiando «AtlasGeo Bridge» a la carpeta de scripts de Metashape...")
    res = await asyncio.to_thread(metashape_cmd.install)
    if not res.get("ok"):
        raise SystemExit(res.get("error", "no se pudo instalar el puente"))
    job.emit("ok", f"Puente {res.get('bridge_version')} instalado en {res.get('installed_to')}")
    job.emit("sys", "Abre (o reinicia) Metashape: aparece el menú «AtlasGeo» (Conectar / Desconectar / Estado).")


async def h_graphify_install(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.paths import graphify_dir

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
        job.emit("sys", f"Instalando skill graphify en {pl} (perfil)...")
        code = await _exec([bin_path, "install", "--project", "--platform", pl], graphify_dir(), job)
        if code != 0:
            raise SystemExit(f"graphify install {pl} falló")
        job.emit("ok", f"graphify instalado en {pl}")


async def h_graphify_uninstall(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.paths import graphify_dir

    pl = (p.get("platform") or p.get("platforms") or "").strip()
    if not pl:
        raise SystemExit("plataforma requerida")
    bin_path = shutil.which("graphify")
    if not bin_path:
        raise SystemExit("graphify no está en el PATH")
    job.emit("sys", f"Desinstalando graphify de {pl} (perfil)...")
    code = await _exec([bin_path, "uninstall", "--project", "--platform", pl], graphify_dir(), job)
    if code != 0:
        raise SystemExit(f"graphify rm {pl} falló")
    job.emit("ok", f"graphify quitado de {pl}")


async def h_graphify_update(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.paths import graphify_out_dir, user_home

    bin_path = shutil.which("graphify")
    if not bin_path:
        raise SystemExit("graphify no está en el PATH")
    job.emit("sys", "Actualizando grafo de conocimiento (AST)...")
    code = await _exec(
        [bin_path, "update", str(user_home())],
        None,
        job,
        env={"GRAPHIFY_OUT": str(graphify_out_dir())},
    )
    if code != 0:
        raise SystemExit("graphify update falló")
    job.emit("ok", f"Grafo actualizado en {graphify_out_dir()}/")


async def h_add_workspace(job: "Job", p: dict[str, Any]) -> None:
    rep = await asyncio.to_thread(
        resources.add_workspace, p["name"], p["path"], create=bool(p.get("create", False)),
        utm_zone=str(p.get("utm_zone") or ""), require_utm=True,
    )
    if rep.get("estado") == "no_encontrado":
        raise SystemExit(f"carpeta no encontrada: {rep.get('ruta')}")
    if rep.get("estado") in ("sin_nombre", "utm_requerida"):
        raise SystemExit(rep.get("detalle") or "datos de workspace no validos")
    counts = ", ".join(f"{k}={v}" for k, v in sorted(rep.get("counts", {}).items()) if v) or "-"
    job.emit("ok", f"Workspace '{rep['workspace']}' escaneado en {rep['path']}")
    job.emit("out", f"Catálogo: {counts}")
    if rep.get("utm_zone"):
        job.emit("out", f"Zona UTM de trabajo: {rep['utm_zone']} (EPSG:{rep.get('epsg')})")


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


async def h_add_biblioteca(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.tools import biblioteca

    nombre = str(p.get("name") or "").strip()
    job.emit("sys", f"Registrando '{nombre}' y escaneando sus archivos (CRS, extension, resolucion)...")
    rep = await asyncio.to_thread(biblioteca.add, nombre, str(p.get("path") or ""), str(p.get("crs") or ""))
    if rep.get("error"):
        raise SystemExit(rep["error"])
    counts = ", ".join(f"{k}={v}" for k, v in sorted(rep.get("counts", {}).items())) or "-"
    job.emit("ok", f"Carpeta '{nombre}' en la Biblioteca global: {rep['path']}")
    job.emit("out", f"Contenido: {counts} · con datos geograficos: {rep.get('con_geo', 0)}")


async def h_rescan_biblioteca(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.tools import biblioteca

    rep = await asyncio.to_thread(biblioteca.rescan, p["name"])
    if rep.get("error"):
        raise SystemExit(rep["error"])
    counts = ", ".join(f"{k}={v}" for k, v in sorted(rep.get("counts", {}).items())) or "-"
    job.emit("ok", f"'{p['name']}' re-escaneada")
    job.emit("out", f"Contenido: {counts}")


async def h_remove_biblioteca(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.tools import biblioteca

    rep = await asyncio.to_thread(biblioteca.remove, p["name"])
    if rep.get("error"):
        raise SystemExit(rep["error"])
    job.emit("ok", f"'{p['name']}' quitada de la Biblioteca (tus archivos siguen intactos)")


async def h_add_workflow(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.tools import workflows

    path = str(p.get("path") or "")
    alias = str(p.get("name") or "").strip()
    if alias == Path(path).name:          # la WebUI rellena el alias con el nombre del archivo: sin la extension
        alias = ""
    rep = await asyncio.to_thread(workflows.add, path, alias, str(p.get("copiar") or "") in ("1", "on", "true"))
    if rep.get("error"):
        raise SystemExit(rep["error"])
    job.emit("ok", f"Workflow '{rep['nombre']}' ({rep['software']}) registrado: {rep['path']}")
    if rep.get("pasos"):
        job.emit("out", "Pasos: " + " → ".join(rep["pasos"]))
    if rep.get("mal_ubicado"):
        job.emit("warn", f"El archivo {rep['mal_ubicado']} de tu carpeta de workflows.")


async def h_set_workflows_folder(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.tools import workflow_folder

    path = str(p.get("path") or "").strip()
    nombre = str(p.get("nombre") or "").strip()
    if not path:
        raise SystemExit("Elige la carpeta." if not nombre else "Elige dónde crear la carpeta.")
    if nombre:                                   # crear una carpeta nueva dentro de la elegida
        if any(c in nombre for c in '\\/:*?"<>|'):
            raise SystemExit("El nombre de la carpeta no puede tener \\ / : * ? \" < > |")
        target = Path(path) / nombre
        if target.exists():
            raise SystemExit(f"Ya existe {target}: elígela en 'Usar una carpeta que ya tengo'.")
        path = str(target)
    res = await asyncio.to_thread(workflow_folder.set_folder, path)
    if res.get("error"):
        raise SystemExit(res["error"])
    job.emit("ok", f"Carpeta de workflows: {res['carpeta']} (subcarpetas: {', '.join(res['subcarpetas'])})")
    for key, label in (("movidos", "Movidos desde tu perfil"), ("registrados", "Registrados solos"),
                       ("omitidos", "Omitidos")):
        if res[key]:
            job.emit("warn" if key == "omitidos" else "out", f"{label}: {', '.join(res[key])}")


async def h_open_workflow(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.tools import workflow_folder

    res = await asyncio.to_thread(workflow_folder.open_workflow, str(p.get("name") or ""), False)
    if res.get("error"):
        raise SystemExit(res["error"])
    job.emit("ok", f"Abierto con {res['editor']}: {res['abierto']}")
    job.emit("out", res["nota"])


async def h_open_workflow_folder(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.tools import workflow_folder

    res = await asyncio.to_thread(workflow_folder.open_workflow, str(p.get("name") or ""), True)
    if res.get("error"):
        raise SystemExit(res["error"])
    job.emit("ok", f"Carpeta abierta: {res['abierto']}")


async def h_remove_workflow(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.tools import workflows

    rep = await asyncio.to_thread(workflows.remove, p["name"])
    if rep.get("error"):
        raise SystemExit(rep["error"])
    job.emit("ok", f"Workflow '{p['name']}' quitado del registro (el archivo sigue intacto)")


async def h_validate_workflow(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.tools import workflows

    res = await asyncio.to_thread(workflows.validate, p["name"])
    if res.get("error"):
        raise SystemExit(res["error"])
    if res["software"] != "metashape":
        # Sin parametros: las entradas obligatorias se listan como lo que pedira al ejecutarse.
        problemas = [m for m in res["problemas"] if not m.startswith("Faltan entradas")]
        job.emit("ok" if not problemas else "warn",
                 f"'{p['name']}': {'se puede ejecutar' if not problemas else 'con problemas'} · pasos: "
                 + " → ".join(res["pasos"]))
        if res["entradas_obligatorias"]:
            job.emit("out", "Entradas que pide: " + ", ".join(res["entradas_obligatorias"]))
        for m in problemas + res["avisos"]:
            job.emit("warn", m)
        return
    job.emit("ok" if res["valido"] else "warn",
             f"'{p['name']}': {'válido' if res['valido'] else 'con errores'} "
             f"({res['errores']} error(es), {res['avisos']} aviso(s))")
    for s in res["pasos"]:
        for m in s["mensajes"]:
            job.emit("err" if s["estado"] == "error" else "warn", f"{s['n']}. {s['paso']}: {m}")


async def h_decide_confirmation(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.tools import confirmaciones

    aprobar = str(p.get("decision")) == "aprobar"
    res = await asyncio.to_thread(confirmaciones.decidir, str(p.get("workspace") or ""), str(p.get("name") or ""),
                                  aprobar, "webui")
    if res.get("error"):
        raise SystemExit(res["error"])
    job.emit("ok", f"Propuesta {res['id']} ({res['workflow']}) {res['estado']}: "
                   + ("el LLM puede relanzar el workflow con su arreglo." if aprobar else "no se relanzará."))


def _confirmations() -> list[dict[str, Any]]:
    from atlasgeo_ai.tools import confirmaciones

    try:
        return confirmaciones.listing()
    except (KeyError, OSError):
        return []


async def h_set_automation(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.tools import automatizacion

    def on(key: str) -> bool:              # checkbox: sin marcar no viaja en el formulario
        return str(p.get(key) or "") in ("1", "on", "true")

    res = await asyncio.to_thread(automatizacion.set_, str(p.get("name") or ""), str(p.get("errores") or "confirmar"),
                                  on("vigilante"), str(p.get("geoide") or ""), on("calibracion_fija"))
    if res.get("error"):
        raise SystemExit(res["error"])
    f = res["fotogrametria"]
    job.emit("ok", f"'{res['workspace']}': errores = {res['errores']} · vigilante = "
                   f"{'activado' if res['vigilante'] else 'desactivado'} · fotos: "
                   f"{('UTM + ' + f['geoide']) if f['geoide'] else 'solo UTM'}, calibración fija "
                   f"{'sí' if f['calibracion_fija'] else 'no'}")


def _automation(name: str) -> dict[str, Any]:
    from atlasgeo_ai.tools import automatizacion

    try:
        return automatizacion.get(name)
    except (KeyError, OSError):
        return {}


def _workflows_listing() -> list[dict[str, Any]]:
    from atlasgeo_ai.tools import workflows
    from atlasgeo_ai.tools.config_store import ConfigCorruptError

    try:
        return workflows.listing()
    except (OSError, ConfigCorruptError):
        return []


def _workflows_config() -> dict[str, Any]:
    from atlasgeo_ai.tools import workflow_folder
    from atlasgeo_ai.tools.config_store import ConfigCorruptError

    try:
        return workflow_folder.config()
    except (OSError, ConfigCorruptError):
        return {}


def _biblioteca_listing() -> list[dict[str, Any]]:
    from atlasgeo_ai.tools import biblioteca
    from atlasgeo_ai.tools.config_store import ConfigCorruptError

    try:
        return biblioteca.listing()
    except (OSError, ConfigCorruptError):   # un registro roto no debe tumbar toda la WebUI
        return []


def biblioteca_catalog(name: str) -> dict[str, Any]:
    """Catalogo de una carpeta de la Biblioteca con el mismo formato que el de un workspace (+ metadatos geo)."""
    from atlasgeo_ai.tools import biblioteca

    try:
        data = biblioteca.catalog(name)
    except (KeyError, FileNotFoundError) as exc:
        return {"workspace": name, "error": str(exc)}
    catalog = {}
    for cat in biblioteca.CATEGORIES:
        files = data.get("catalog", {}).get(cat, [])
        catalog[cat] = {"total": len(files), "files": files[:25]}
    return {"workspace": f"Biblioteca · {name}", "path": data.get("path"), "catalog": catalog}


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
        elif rep.get("estado") == "invalida":
            job.emit("err", f"[error] {rep['db']}: {rep.get('detalle') or 'BD no valida'}")
            fail += 1
        else:
            job.emit("ok", f"BD espacial '{rep['db']}' registrada -> {rep['path']}")
            if rep.get("tipo") == "geodatabase":
                job.emit("info", f"  Geodatabase de solo lectura: {len(rep.get('capas') or [])} capa(s) disponibles "
                                 f"({', '.join((rep.get('capas') or [])[:6])})")
                for bad in rep.get("con_error") or []:
                    job.emit("warn", f"  no se pudo copiar «{bad['layer']}»: {bad['error']}")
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


def _valid_port(raw: Any) -> int:
    """Puerto TCP numerico (1-65535); vacio -> 5432. SystemExit si no es valido."""
    text = str(raw if raw not in (None, "") else 5432).strip()
    if not text.isdigit() or not (1 <= int(text) <= 65535):
        raise SystemExit(f"puerto no válido: {text!r} (1-65535)")
    return int(text)


async def h_add_postgis(job: "Job", p: dict[str, Any]) -> None:
    rep = await asyncio.to_thread(
        resources.add_postgis_conn,
        p["name"],
        host=p.get("host", "localhost"),
        port=_valid_port(p.get("port")),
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


async def h_import_notes(job: "Job", p: dict[str, Any]) -> None:
    """Importa una carpeta de notas .md (p. ej. una bóveda de Obsidian) al cerebro de APRENDIZAJE."""
    from atlasgeo_ai.brain.importer import import_markdown

    path = (p.get("path") or "").strip().strip('"')
    if not path:
        raise SystemExit("indica la carpeta de tus notas (.md)")
    rep = await asyncio.to_thread(import_markdown, path, layer="learning")
    if "error" in rep:
        raise SystemExit(rep["error"])
    job.emit("ok", f"Notas importadas al cerebro: {rep['nodos']} nodo(s) y {rep['aristas']} enlace(s)")
    job.emit("out", "Se pueden volver a importar sin duplicar; tus archivos originales no se modifican.")


async def h_set_obsidian(job: "Job", p: dict[str, Any]) -> None:
    config = AtlasConfig()
    url = p.get("url", "")
    token = p.get("token", "")
    if url:
        config.set_obsidian(url=url)
    if token:
        config.set_obsidian(token=token)
    job.emit("ok", "Conexión Obsidian guardada en atlasgeo_config.json")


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


# ---------------------------------------------------------------------------
# LiDAR (LAS/LAZ): la lógica vive en los subpaquetes de atlasgeo_ai/builtin_mcps/lidar/ (points, classify, raster)
# como funciones planas (_xxx_impl), reutilizadas aquí sin pasar por MCP/LLM
# (el gateway MCP y la WebUI son procesos separados, ver
# obsidian/AtlasGeo AI/Memoria/errores_frecuentes.md).
# ---------------------------------------------------------------------------


def _lidar_path(p: dict[str, Any], key: str = "path") -> str:
    raw = (p.get(key) or "").strip().strip('"')
    if not raw:
        raise SystemExit(f"'{key}' requerido")
    if not (_within_workspace(Path(raw)) or lidar_stage.is_staged(raw)):
        raise SystemExit("ruta fuera de workspaces registrados")
    return raw


def _lidar_output_path(input_path: str, suffix: str) -> str:
    src = Path(input_path)
    return str(src.with_name(f"{src.stem}{suffix}{src.suffix or '.las'}"))


def _lidar_out(p: dict[str, Any], input_path: str, suffix: str, need_bytes: float | None = None) -> str:
    """Salida de un Job LiDAR: la explícita (la WebUI guarda directo en el workspace), o (stage=1) el área de vista
    previa, o junto al original (CLI/LLM). Antes de procesar comprueba que quepa: por defecto, tanto como la entrada
    (una nube clasificada tiene los mismos puntos); `need_bytes=0` omite la comprobación."""
    explicit = (p.get("output_path") or "").strip()
    if explicit:
        out = explicit
    elif str(p.get("stage") or "").strip().lower() in ("1", "true", "yes", "on"):
        out = lidar_stage.stage_path(input_path, suffix)
    else:
        out = _lidar_output_path(input_path, suffix)
    need = need_bytes if need_bytes is not None else (os.path.getsize(input_path) if os.path.isfile(input_path) else 0)
    if need:
        _lidar_check_space(out, need)
    return out


def _lidar_check_space(out: str, need_bytes: float, what: str = "la nube clasificada") -> None:
    folder = Path(out).parent
    if not folder.is_dir():
        return
    try:
        lidar_stage.ensure_space(folder, need_bytes, what)
    except OSError as exc:
        raise SystemExit(str(exc)) from None


def _round_up(v: float, step: float = 0.1) -> float:
    """Redondea hacia arriba a `step` (resolución sugerida, p. ej. 0.32 -> 0.4)."""
    return round(math.ceil(v / step - 1e-9) * step, 2)


def _lidar_stage_on(p: dict[str, Any]) -> bool:
    return str(p.get("stage") or "").strip().lower() in ("1", "true", "yes", "on")


def _lidar_progress(job: "Job"):
    """Callback de progreso seguro para hilos (los impl corren en asyncio.to_thread)."""
    from atlasgeo_ai.builtin_mcps.lidar.core.progress import Cancelled

    loop = asyncio.get_running_loop()

    def progress(msg: str) -> None:
        if job.cancelled:                       # "" = latido: solo comprueba si el usuario detuvo el Job
            raise Cancelled()
        if msg:
            loop.call_soon_threadsafe(job.emit, "sys", msg)

    return progress


def _lidar_flag(raw: Any) -> bool:
    return str(raw or "").strip().lower() in ("1", "true", "yes", "on")


def _lidar_int_list(raw: Any) -> list[int] | None:
    """Convierte '2,3, 4' o [2,3,4] a [2,3,4]; cadena vacía/None -> None."""
    if raw is None:
        return None
    if isinstance(raw, list):
        vals = raw
    else:
        raw = str(raw).strip()
        if not raw:
            return None
        vals = [v.strip() for v in raw.split(",") if v.strip()]
    out = [int(float(v)) for v in vals if str(v).strip() != ""]
    return out or None


def _lidar_float(raw: Any) -> float | None:
    raw = "" if raw is None else str(raw).strip()
    if not raw:
        return None
    return float(raw)


async def h_lidar_info(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.builtin_mcps.lidar.points.info import _las_info_impl

    path = _lidar_path(p)
    job.emit("sys", f"Leyendo metadatos de {path}")
    rep = await asyncio.to_thread(_las_info_impl, path)
    if "error" in rep:
        raise SystemExit(rep["error"])
    job.emit("ok", f"{rep['point_count']} puntos · formato {rep['point_format_id']} · LAS {rep['las_version']}")
    job.emit("out", f"EPSG: {rep.get('epsg') or 'no declarado'}")
    job.emit("out", f"BBox min: {rep['bbox']['min']}")
    job.emit("out", f"BBox max: {rep['bbox']['max']}")
    for cls, count in rep["classification_histogram"].items():
        job.emit("out", f"  clase {cls}: {count}")


async def h_lidar_classify_ground(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.builtin_mcps.lidar.classify.ground import _classify_ground_impl

    input_path = _lidar_path(p)
    output_path = _lidar_out(p, input_path, "_ground")
    cell_size = float(p.get("cell_size") or 1.0)
    height_threshold = float(p.get("height_threshold") or 0.5)
    engine = (p.get("engine") or "auto").strip().lower()
    pdal_method = (p.get("pdal_method") or "smrf").strip().lower()
    job.emit("sys", f"Clasificando suelo (motor={engine}) en {input_path}")
    rep = await asyncio.to_thread(
        _classify_ground_impl, input_path, output_path, cell_size, height_threshold, engine, pdal_method
    )
    if "error" in rep:
        raise SystemExit(rep["error"])
    job.emit(
        "ok",
        f"[{rep['method']}] Suelo: {rep['ground_points']}/{rep['total_points']} puntos ({rep['ground_pct']}%) "
        f"-> {rep['output_path']}",
    )
    await _rescan_after(job, rep["output_path"])
    if rep.get("engine_note"):
        job.emit("warn", rep["engine_note"])


async def h_lidar_classify_noise(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.builtin_mcps.lidar.classify.noise_veg import _classify_noise_impl

    input_path = _lidar_path(p)
    output_path = _lidar_out(p, input_path, "_sinruido")
    job.emit("sys", f"Detectando ruido en {input_path}")
    rep = await asyncio.to_thread(_classify_noise_impl, input_path, output_path)
    if "error" in rep:
        raise SystemExit(rep["error"])
    job.emit("ok", f"[{rep['method']}] Ruido (clase 7): {rep['noise_points']}/{rep['total_points']} ({rep['noise_pct']}%) -> {rep['output_path']}")
    await _rescan_after(job, rep["output_path"])


async def h_lidar_classify_vegetation(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.builtin_mcps.lidar.classify.noise_veg import _classify_vegetation_impl

    input_path = _lidar_path(p)
    output_path = _lidar_out(p, input_path, "_veg")
    job.emit("sys", f"Clasificando vegetación por altura en {input_path}")
    rep = await asyncio.to_thread(_classify_vegetation_impl, input_path, output_path)
    if "error" in rep:
        raise SystemExit(rep["error"])
    job.emit("ok", f"Vegetación baja {rep['low_vegetation']} · media {rep['medium_vegetation']} · alta {rep['high_vegetation']} -> {rep['output_path']}")
    await _rescan_after(job, rep["output_path"])


def _lidar_report_classes(job: "Job", rep: dict[str, Any]) -> None:
    total = rep["total_points"] or 1
    for cls, count in sorted(rep["class_counts"].items(), key=lambda kv: int(kv[0])):
        name = rep["class_names"].get(cls, f"clase {cls}")
        job.emit("out", f"  {cls:>2} {name:<12} {count:>10,}  ({100.0 * count / total:.1f}%)")


def _lidar_report_device(job: "Job", rep: dict[str, Any]) -> None:
    d = rep.get("device") or {}
    if d:
        job.emit("out", f"Procesado en {'GPU' if d.get('device') == 'gpu' else 'CPU'} ({d.get('engine')})")
        if d.get("fallback"):
            job.emit("warn", d["fallback"])


async def h_lidar_classify_ml(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.builtin_mcps.lidar.classify import ml

    input_path = _lidar_path(p)
    model = (p.get("model") or "auto").strip() or "auto"
    output_path = _lidar_out(p, input_path, "_ml")
    job.emit("sys", f"Clasificación ML ({'auto-entrenada en la propia nube' if model == 'auto' else 'modelo ' + model}) de {input_path}")
    progress = _lidar_progress(job)          # se crea en el hilo del loop, no dentro del worker
    rep = await asyncio.to_thread(
        lambda: ml.classify_ml(
            input_path, output_path, model,
            min_building_height=float(p.get("min_building_height") or 2.5),
            smooth=str(p.get("smooth", "1")).lower() not in ("0", "false", "no"),
            save_model=(p.get("save_model") or "").strip(),
            only_unclassified=str(p.get("only_unclassified") or "").lower() in ("1", "true", "yes"),
            device=(p.get("device") or "auto"), progress=progress,
        )
    )
    if "error" in rep:
        raise SystemExit(rep["error"])
    pr = rep["params"]
    job.emit("out", f"Parámetros estimados solos: celda {pr['cell_m']} m · pendiente {pr['slope_tan']} · tolerancia de suelo {pr['ground_tol_m']} m")
    _lidar_report_classes(job, rep)
    m = rep.get("metrics") or {}
    if m:
        job.emit("out", f"Validación ({m.get('validation')}): F1 macro {m['macro_f1']} · exactitud {m['accuracy']}")
    _lidar_report_device(job, rep)
    job.emit("ok", f"[{rep['method']}] {rep['total_points']:,} puntos en {rep['seconds']} s · confianza media {rep['mean_confidence']} "
                   f"({rep['low_confidence_pct']}% dudosos) -> {rep['output_path']}")
    if p.get("save_model"):
        job.emit("ok", f"Modelo guardado como '{p['save_model']}': reutilízalo en otras hojas con model={p['save_model']}")
    await _rescan_after(job, rep["output_path"])


async def h_lidar_classify_zones(job: "Job", p: dict[str, Any]) -> None:
    """Nubes grandes: clasifica con ML los rectángulos que dibujó el usuario, UNO tras otro (RAM = una zona).
    El usuario puede detener el proceso; lo ya terminado queda escrito."""
    from atlasgeo_ai.builtin_mcps.lidar.classify.zones import classify_zones

    input_path = _lidar_path(p)
    raw = p.get("zones") or "[]"
    try:
        zones = json.loads(raw) if isinstance(raw, str) else list(raw)
    except ValueError:
        raise SystemExit("'zones' inválido (JSON de [{name, bbox}])") from None
    if not zones:
        raise SystemExit("Dibuja al menos una zona")
    model = (p.get("model") or "auto").strip() or "auto"
    ground_auto = str(p.get("method") or "").strip().lower() == "ground-auto"
    zone_classifier = None
    thin_cell: float | None = None
    keep_top = False
    want_dsm = False
    if ground_auto:
        from atlasgeo_ai.builtin_mcps.lidar.classify import calibration

        try:
            cfg = json.loads(p["params"]) if isinstance(p.get("params"), str) else dict(p.get("params") or {})
        except ValueError:
            raise SystemExit("'params' inválido (JSON)") from None
        if not cfg.get("method"):
            raise SystemExit("Calibra primero en una zona («Calibrar en zona»): no hay configuración de suelo que aplicar")
        err = calibration.deps_error()
        if err:
            raise SystemExit(err)
        res_m = float(p.get("resolution") or 1.0)
        products = None
        want_mdt = str(p.get("mdt") or "1").strip().lower() not in ("0", "false", "no", "off")
        want_dsm = str(p.get("dsm") or "0").strip().lower() in ("1", "true", "yes", "on")
        full_cloud = str(p.get("full") or "0").strip().lower() in ("1", "true", "yes", "on")
        if not full_cloud:                       # por defecto la nube se adelgaza al repartirla (rápido y con poca RAM)
            thin_cell = calibration.thin_cell_for(res_m)
            keep_top = want_dsm or str(p.get("keep_top") or "0").strip().lower() in ("1", "true", "yes", "on")
        if want_mdt or want_dsm:
            base_out = _lidar_out(p, input_path, "_suelo_zonas", need_bytes=0)
            mdt_path = (lidar_stage.stage_path(input_path, "_mdt", ".tif") if _lidar_stage_on(p)
                        else str(Path(input_path).with_suffix("")) + "_mdt.tif") if want_mdt else None
            dsm_path = (lidar_stage.stage_path(input_path, "_dsm", ".tif") if _lidar_stage_on(p)
                        else str(Path(input_path).with_suffix("")) + "_dsm.tif") if want_dsm else None
            products = calibration.ZoneProducts(str(Path(base_out).with_name(Path(base_out).stem + "_zonas")), mdt_path, dsm_path,
                                             res_m, calibration.grid_origin(input_path, res_m),
                                             float(p.get("smooth") or 0.7), int(float(p.get("fill_cells") or 3)))
        complete = _lidar_flag(p.get("complete") if p.get("complete") is not None else "1")
        if complete:
            job.emit("sys", "En cada zona, tras el suelo se completan las clases: ruido (7), edificios (6), vegetación "
                            "baja/media/alta (3/4/5) y el resto sin clasificar (1). Edificios es una aproximación geométrica: revísala")
        zone_classifier = calibration.make_zone_classifier(cfg, res_m, progress=_lidar_progress(job), products=products,
                                                        membership=bool(thin_cell), complete=complete)
    output_path = _lidar_out(p, input_path, "_suelo_zonas" if ground_auto else "_zonas_ml", need_bytes=0)
    # espacio ANTES de procesar: la salida (lo que ya tenía + las zonas nuevas, se reescribe en un .tmp) y los recortes
    # temporales de cada zona (con su margen) en la carpeta temporal del sistema
    est = await asyncio.to_thread(lidar_stage.zone_bytes_estimate, input_path, zones, thin_cell, keep_top)
    prev = os.path.getsize(output_path) if os.path.isfile(output_path) else 0
    _lidar_check_space(output_path, prev + est)
    _lidar_check_space(os.path.join(tempfile.gettempdir(), "x"),
                       await asyncio.to_thread(lidar_stage.zone_bytes_estimate, input_path, zones, thin_cell, keep_top,
                                               float(p.get("buffer_m") or 15.0)),
                       "los recortes temporales de las zonas")
    job.emit("sys", f"{len(zones)} zona(s) de {Path(input_path).name}: se procesan una a una "
                    + (f"(suelo con la calibración: {cfg.get('name')}; MDT{' y DSM' if want_dsm else ''} por zona)" if ground_auto else (f"(modelo guardado: {model})" if model not in ("", "auto")
                                                                  else "(modelo: AUTO — sin modelo guardado: se entrena en cada zona con pseudo-etiquetas; no es tu modelo entrenado)")))
    if ground_auto:
        job.emit("sys", (f"Nube adelgazada a 1 punto por celda de {thin_cell} m" + (" (más el más alto, para DSM/CHM)" if keep_top else "")
                         + ": rápido y con poca RAM; marca «Nube completa» para clasificar todos los puntos (lento)")
                 if thin_cell else "Nube completa: se clasifican TODOS los puntos de cada zona (lento y con más RAM)")
        job.emit("out", "[productos] " + json.dumps({"cloud": output_path, "mdt": products.mdt_path if products else None,
                                                      "dsm": products.dsm_path if products else None}))
    loop = asyncio.get_running_loop()
    n_zones = len(zones)
    finished = [0]                                     # con zonas en paralelo el avance es «zonas terminadas / total»

    def on_zone(name: str, status: str, info: dict[str, Any]) -> None:
        extra = ""
        idx = int(info.get("index") or 0)
        if status == "hecho":
            extra = f" · {info['points']:,} pts · {info['seconds']} s"
        elif status == "error":
            extra = f" · {info.get('error')}"
        loop.call_soon_threadsafe(job.emit, "ok" if status == "hecho" else "sys", f"[zona {name}] {status}{extra}")
        if status == "procesando" and idx:
            loop.call_soon_threadsafe(job.emit, "sys", f"[{int(100 * finished[0] / n_zones):3d}%] zona {idx}/{n_zones}: {name}…")
        elif status in ("hecho", "vacía", "error") and idx:
            finished[0] += 1
            loop.call_soon_threadsafe(job.emit, "sys", f"[{int(100 * finished[0] / n_zones):3d}%] zona {idx}/{n_zones} {status} "
                                                        f"({finished[0]}/{n_zones} terminadas)")

    progress = _lidar_progress(job)
    rep = await asyncio.to_thread(lambda: classify_zones(
        input_path, output_path, zones, model, buffer_m=float(p.get("buffer_m") or 15.0),
        min_building_height=float(p.get("min_building_height") or 2.5), device=(p.get("device") or "auto"),
        progress=progress, on_zone=on_zone, zone_classifier=zone_classifier, thin_cell=thin_cell, keep_top=keep_top,
        workers=(int(float(p.get("workers") or 0)) or min(4, max(1, (os.cpu_count() or 2) - 1))) if thin_cell else 1))
    if "error" in rep:
        if job.cancelled:
            raise JobCancelled()
        raise SystemExit(rep["error"])
    _lidar_report_classes(job, rep)
    _lidar_report_device(job, rep)
    if rep.get("kept_points"):
        job.emit("out", f"Se conservaron {rep['kept_points']:,} puntos de zonas procesadas antes; nuevos: {rep['new_points']:,}")
    ok = sum(1 for z in rep["zones"] if z["status"] == "hecho")
    used = (f" · modelo: {model}" if model not in ("", "auto") else " · modelo: auto") if not ground_auto else ""
    job.emit("ok", f"{ok}/{len(zones)} zonas clasificadas · {rep['total_points']:,} puntos{used} -> {rep['output_path']}")
    await _rescan_after(job, rep["output_path"])
    if rep["cancelled"]:
        raise JobCancelled()


async def h_lidar_train_model(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.builtin_mcps.lidar.classify import ml

    raw = p.get("paths") or p.get("path") or ""
    paths = [_lidar_path({"path": s.strip()}) for s in (raw if isinstance(raw, list) else str(raw).replace(";", ",").split(",")) if s.strip()]
    name = (p.get("name") or "").strip()
    if not name:
        raise SystemExit("'name' requerido (nombre del modelo)")
    replace = str(p.get("replace") or "").lower() in ("1", "true", "yes")
    job.emit("sys", f"Entrenando el modelo '{name}' con {len(paths)} nube(s) ya clasificadas"
             + ("" if replace else " (si el modelo ya existe, se le AÑADEN: acumula lo aprendido)"))
    progress = _lidar_progress(job)
    rep = await asyncio.to_thread(lambda: ml.train_model(paths, name, add=not replace, device=(p.get("device") or "auto"), progress=progress))
    if "error" in rep:
        raise SystemExit(rep["error"])
    m = rep["metrics"]
    if m:
        job.emit("out", f"Validación ({m.get('validation')}): F1 macro {m['macro_f1']} · exactitud {m['accuracy']}")
    job.emit("ok", f"Modelo '{rep['name']}' guardado ({rep['seconds']} s): {rep['n_clouds']} nube(s) acumuladas, "
                   f"{rep['n_train']:,} puntos de muestra -> {rep['model_path']}")


async def h_lidar_filter_points(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.builtin_mcps.lidar.points.edit import _filter_points_impl

    input_path = _lidar_path(p)
    output_path = _lidar_out(p, input_path, "_filtered")
    keep = _lidar_int_list(p.get("keep_classifications"))
    remove = _lidar_int_list(p.get("remove_classifications"))
    min_z = _lidar_float(p.get("min_z"))
    max_z = _lidar_float(p.get("max_z"))
    sor = str(p.get("statistical_outlier_removal") or "").strip() not in ("", "0", "false", "False")
    sor_k = int(p.get("sor_k") or 8)
    sor_std_ratio = float(p.get("sor_std_ratio") or 2.0)
    job.emit("sys", f"Filtrando puntos de {input_path}")
    rep = await asyncio.to_thread(
        _filter_points_impl, input_path, output_path, keep, remove, min_z, max_z, sor, sor_k, sor_std_ratio
    )
    if "error" in rep:
        raise SystemExit(rep["error"])
    job.emit(
        "ok",
        f"Conservados {rep['kept_points']}/{rep['total_points']} puntos "
        f"(eliminados {rep['removed_points']}, {rep['removed_pct']}%) -> {rep['output_path']}",
    )
    await _rescan_after(job, rep["output_path"])
    for crit, n in (rep.get("removed_by_criterion") or {}).items():
        job.emit("out", f"  {crit}: {n} puntos no cumplen el criterio")
    if rep.get("statistical_outlier_removal"):
        sor_info = rep["statistical_outlier_removal"]
        job.emit("out", f"  SOR (k={sor_info['k']}, std_ratio={sor_info['std_ratio']}): {sor_info['method']}")


async def h_lidar_point_density(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.builtin_mcps.lidar.points.info import _point_density_impl

    path = _lidar_path(p)
    cell_size = float(p.get("cell_size") or 1.0)
    job.emit("sys", f"Calculando densidad de puntos en {path}")
    rep = await asyncio.to_thread(_point_density_impl, path, cell_size)
    if "error" in rep:
        raise SystemExit(rep["error"])
    d = rep["density_points_per_m2"]
    job.emit(
        "ok",
        f"Densidad (pts/m²): min={d['min']} max={d['max']} media={d['mean']} std={d['std']} "
        f"({rep['occupied_cells']} celdas ocupadas, celda={cell_size}m)",
    )


async def h_lidar_generate_dem(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.builtin_mcps.lidar.core.deps import _RASTERIO_AVAILABLE, _RASTERIO_ERROR
    from atlasgeo_ai.builtin_mcps.lidar.raster.dem import _generate_dem_impl
    from atlasgeo_ai.builtin_mcps.lidar.raster.tiles import _generate_dem_tiled_impl

    if not _RASTERIO_AVAILABLE:
        raise SystemExit("No se puede generar el DEM (GeoTIFF). " + _RASTERIO_ERROR)
    input_path = _lidar_path(p)
    surface = (p.get("surface") or "dtm").strip().lower()
    resolution = float(p.get("resolution") or 1.0)
    output_path = (p.get("output_path") or "").strip()
    if not output_path:
        output_path = (lidar_stage.stage_path(input_path, f"_{surface}", ".tif") if _lidar_stage_on(p)
                       else str(Path(input_path).with_suffix("")) + f"_{surface}.tif")
    job.emit("sys", f"Generando {surface.upper()} (resolución {resolution}m) desde {input_path}")
    classes = _lidar_int_list(p.get("classes"))
    if not classes and surface == "dtm":
        classes = [2]                      # WebUI: un DTM es SOLO suelo (sin caer en «todos los puntos» si no hay clasificación)
    job.emit("sys", "Clases usadas: " + (", ".join(map(str, classes)) if classes else "todas") + f" · nube: {Path(input_path).name}")
    if classes:                                       # fallar en segundos (no tras leer 7 GB) si la nube no trae esas clases
        from atlasgeo_ai.builtin_mcps.lidar.points.info import _has_class_sample

        job.emit("sys", "Comprobando que la nube tenga suelo clasificado…")
        if await asyncio.to_thread(_has_class_sample, input_path, classes) is False:
            raise SystemExit(f"'{Path(input_path).name}' no tiene puntos de la(s) clase(s) {', '.join(map(str, classes))} "
                             "(¿es la nube original sin clasificar?). Abre el RESULTADO clasificado y genera el producto desde ahí, "
                             "o clasifica primero (paso 3).")
    clean = str(p.get("clean") if p.get("clean") is not None else "1").strip().lower() not in ("0", "false", "no", "off")
    if surface == "dtm" and clean:
        job.emit("sys", "Se corrigen las huellas de edificios/objetos del MDT: interpola desde el terreno vecino y solo en terreno llano y solo lo anómalo (desactívalo con «Alisar huellas» si no lo quieres)")
    try:
        clean_slope = float(p.get("clean_slope") or 8.0)
    except ValueError:
        clean_slope = 8.0
    fill = str(p.get("fill_gaps") if p.get("fill_gaps") is not None else "1").strip().lower() not in ("0", "false", "no", "off")
    if surface == "dtm" and fill:
        job.emit("sys", "Los huecos sin suelo se rellenan con una superficie suave (no con planos del TIN) y lo que queda fuera "
                        "de la cobertura del vuelo queda sin dato (desactívalo con «Rellenar huecos» si no lo quieres)")
    if _lidar_flag(p.get("tiled")):
        tile_m = float(p.get("tile_size") or 500)
        job.emit("sys", f"Modo POR TESELAS ({tile_m:g} m): usa menos RAM, pero pueden aparecer diferencias mínimas en los bordes de las teselas")
        rep = await asyncio.to_thread(_generate_dem_tiled_impl, input_path, output_path, resolution, surface, classes, tile_m,
                                      _lidar_progress(job), clean, clean_slope, fill)
        for w in rep.get("tiles_skipped") or []:
            job.emit("warn", f"Tesela omitida ({w})")
    else:
        rep = await asyncio.to_thread(lambda: _generate_dem_impl(input_path, output_path, resolution, surface, classes, clean_objects=clean,
                                                                  clean_max_slope=clean_slope, fill_gaps=fill))
    if "error" in rep:
        raise SystemExit(rep["error"])
    method = {"tin-pdal": "malla TIN (PDAL)", "tin-pdal-tiles": "malla TIN (PDAL) por teselas",
              "mean-tiles": "promedio por celda por teselas"}.get(rep.get("method"), "promedio por celda")
    tr = rep.get("object_traces")
    if tr and tr.get("objects"):
        job.emit("out", f"Huellas corregidas: {tr['objects']} objeto(s) · {tr.get('changed_pct', tr['filled_pct'])} % del MDT modificado (el resto no se toca)"
                        + (f" · {tr['skipped_hills']} hueco(s) en cerro/pie de cerro sin tocar" if tr.get("skipped_hills") else "")
                        + (f" · {tr['skipped_large']} hueco(s) enormes sin tocar" if tr.get("skipped_large") else ""))
    gaps = rep.get("gaps") or {}
    if gaps.get("holes"):
        job.emit("out", f"Huecos sin suelo rellenados en suave: {gaps['holes']} ({gaps['filled_pct']} % del MDT, el mayor "
                        f"{gaps['largest_m2']:,} m²)" + (f" · fuera de cobertura, sin dato: {gaps['outside_pct']} %"
                                                          if gaps.get("outside_pct") else ""))
    spacing = rep.get("ground_spacing_m")
    if spacing:
        job.emit("out", f"Separación media de los puntos de suelo: {spacing:.2f} m")
        if resolution < spacing:
            job.emit("warn", f"La resolución {resolution:g} m es más fina que la separación de los puntos de suelo ({spacing:.2f} m): "
                             f"entre punto y punto solo hay triángulos y se verán facetas. Usa al menos {_round_up(spacing):g} m.")
    job.emit(
        "ok",
        f"{rep['surface'].upper()} generado ({method}) -> {rep['output_path']} "
        f"(forma {rep['shape']}, elevación {rep['elevation_min']}..{rep['elevation_max']})",
    )
    await _rescan_after(job, rep["output_path"])
    if rep.get("crs_warning"):
        job.emit("warn", rep["crs_warning"])


async def h_lidar_auto_dtm(job: "Job", p: dict[str, Any]) -> None:
    """MDT automático sin puntos de control: calibra el filtro de suelo en una ventana pequeña (validación cruzada) y,
    si no es `calibrate_only`, genera el MDT de TODA la nube por teselas con malla TIN limpia + informe de calidad.
    Emite líneas `[autodtm] {json}` que la WebUI usa para mostrar y reutilizar la calibración."""
    from atlasgeo_ai.builtin_mcps.lidar.classify import calibration
    from atlasgeo_ai.builtin_mcps.lidar.core.progress import Cancelled

    input_path = _lidar_path(p)
    resolution = float(p.get("resolution") or 1.0)
    progress = _lidar_progress(job)
    bbox = None
    raw_bbox = str(p.get("bbox") or "").replace(";", ",")
    if raw_bbox.strip():
        try:
            bbox = [float(v) for v in raw_bbox.split(",") if v.strip()]
        except ValueError:
            raise SystemExit("bbox inválido: usa minx,miny,maxx,maxy") from None
        if len(bbox) != 4 or not (bbox[2] > bbox[0] and bbox[3] > bbox[1]):
            raise SystemExit("bbox inválido: usa minx,miny,maxx,maxy")
    params = None
    if str(p.get("params") or "").strip():
        try:
            params = json.loads(p["params"]) if isinstance(p["params"], str) else dict(p["params"])
        except ValueError:
            raise SystemExit("'params' inválido (JSON)") from None
    calibrate_only = str(p.get("calibrate_only") or "").strip().lower() in ("1", "true", "yes", "on")
    try:
        if calibrate_only:
            if bbox is None:
                raise SystemExit("Dibuja una zona pequeña (≈200×200 m) sobre terreno representativo para calibrar")
            job.emit("sys", f"Calibrando en la zona {[round(v) for v in bbox]} (sin puntos de control: validación cruzada)")
            rep = await asyncio.to_thread(calibration.calibrate, input_path, bbox, progress, resolution)
            if "error" in rep:
                raise SystemExit(rep["error"])
            b = rep["best_metrics"]
            job.emit("ok", f"Mejor: {rep['best']['name']} · RMSE {b.get('rmse')} m · P95 {b.get('p95')} m · cobertura {b.get('cover_pct')}% · {rep['seconds']} s")
            job.emit("out", "[autodtm] " + json.dumps({"calibration": rep}, default=float))
            return
        output_path = (p.get("output_path") or "").strip() or (
            lidar_stage.stage_path(input_path, "_mdt_auto", ".tif") if _lidar_stage_on(p)
            else str(Path(input_path).with_suffix("")) + "_mdt_auto.tif")
        job.emit("sys", f"MDT automático de {Path(input_path).name} (resolución {resolution} m)"
                        + (" con la calibración elegida" if params else " · se calibra primero en una ventana automática"))
        rep = await asyncio.to_thread(calibration.run_auto_dtm, input_path, output_path, resolution, params, bbox,
                                      float(p.get("smooth") or 0.7), int(float(p.get("fill_cells") or 3)), progress, True,
                                      str(p.get("consensus") or "1").strip().lower() not in ("0", "false", "no", "off"))
    except Cancelled:
        raise JobCancelled() from None
    if "error" in rep:
        if job.cancelled:
            raise JobCancelled()
        raise SystemExit(rep["error"])
    qc = rep["qc"]
    job.emit("ok", f"MDT -> {rep['output_path']} · elevación {rep['elevation_min']}..{rep['elevation_max']} m · {rep['seconds']} s")
    job.emit("out", f"Calidad (validación cruzada): RMSE {qc['rmse_m']} m · P95 {qc['p95_m']} m · picos eliminados {qc['spikes_removed']:,} · "
                    f"huecos rellenados {qc['filled_pct']}% · suavizado {qc['smooth_sigma_cells']} celdas")
    cons = qc.get("consensus")
    if cons:
        job.emit("out", f"Consenso entre métodos (SMRF y CSF): coinciden {cons['agree_pct']}% de las celdas · discrepan {cons['disagree_pct']}% "
                        f"(fuerte {cons['disagree_big_pct']}%) · mapa: {cons['map']}")
    if qc["tiles_to_review"]:
        job.emit("warn", f"Revisar teselas {qc['tiles_to_review']}: error muy superior a la mediana (poco suelo o vegetación densa)")
    job.emit("out", "[autodtm] " + json.dumps({"qc": qc, "params": rep["params"], "output_path": rep["output_path"]}, default=float))
    await _rescan_after(job, rep["output_path"])


async def h_lidar_chm(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.builtin_mcps.lidar.raster.chm import _canopy_height_impl

    input_path = _lidar_path(p)
    resolution = float(p.get("resolution") or 1.0)
    threshold = float(p.get("vegetation_threshold") or 2.0)
    output_path = (p.get("output_path") or "").strip()
    if not output_path:
        output_path = (lidar_stage.stage_path(input_path, "_chm", ".tif") if _lidar_stage_on(p)
                       else str(Path(input_path).with_suffix("")) + "_chm.tif")
    # Si «Procesar» ya generó el MDT y el DSM de esta nube, el CHM es su diferencia (no se vuelve a leer la nube)
    from atlasgeo_ai.builtin_mcps.lidar.raster.chm import _chm_from_rasters_impl

    def _sib(suffix: str) -> str:
        return (lidar_stage.stage_path(input_path, suffix, ".tif") if _lidar_stage_on(p)
                else str(Path(input_path).with_suffix("")) + suffix + ".tif")

    dsm_p = _sib("_dsm")
    mdt_p = next((c for c in (_sib("_dtm"), _sib("_mdt")) if Path(c).is_file()), _sib("_dtm"))   # MDT del botón o del flujo por zonas
    rep = None
    if Path(mdt_p).is_file() and Path(dsm_p).is_file():
        job.emit("sys", "Generando CHM = DSM − MDT con los rasters ya generados (paso Productos)")
        rep = await asyncio.to_thread(_chm_from_rasters_impl, dsm_p, mdt_p, output_path, 120.0, threshold)
        if "error" in rep:
            job.emit("warn", f"{rep['error']} Se calcula desde la nube.")
            rep = None
    if rep is None and _lidar_flag(p.get("tiled")):
        from atlasgeo_ai.builtin_mcps.lidar.raster.tiles import _generate_dem_tiled_impl

        tile_m = float(p.get("tile_size") or 500)
        job.emit("sys", f"CHM por TESELAS ({tile_m:g} m): se generan primero el DSM y el MDT por teselas (pueden aparecer diferencias mínimas en los bordes)")
        progress = _lidar_progress(job)
        for surf, outp in (("dsm", dsm_p), ("dtm", mdt_p)):
            r = await asyncio.to_thread(_generate_dem_tiled_impl, input_path, outp, resolution, surf, None, tile_m, progress,
                                       str(p.get("clean") if p.get("clean") is not None else "1").strip().lower() not in ("0", "false", "no", "off"),
                                       float(p.get("clean_slope") or 8.0))
            if "error" in r:
                raise SystemExit(r["error"])
        rep = await asyncio.to_thread(_chm_from_rasters_impl, dsm_p, mdt_p, output_path, 120.0, threshold)
        if "error" in rep:
            raise SystemExit(rep["error"])
    if rep is None:
        job.emit("sys", f"Generando CHM (resolución {resolution}m) desde {input_path}"
                        + " (sin MDT/DSM previos: genera antes el MDT y el DSM para reutilizarlos)")
        rep = await asyncio.to_thread(_canopy_height_impl, input_path, output_path, resolution, 120.0, threshold)
    if "error" in rep:
        raise SystemExit(rep["error"])
    job.emit("ok", f"CHM -> {rep['output_path']} · altura máx {rep['height_max']} m · media {rep['height_mean']} m")
    job.emit("out", f"  cobertura vegetal (>= {rep['vegetation_threshold_m']} m): {rep['vegetation_cover_pct']}%")
    await _rescan_after(job, rep["output_path"])


async def h_lidar_clip_points(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.builtin_mcps.lidar.points.edit import _clip_points_impl

    input_path = _lidar_path(p)
    try:
        bbox = [float(v) for v in str(p.get("bbox") or "").replace(";", ",").split(",") if v.strip()]
    except ValueError:
        raise SystemExit("bbox inválido: usa minx,miny,maxx,maxy (números)") from None
    output_path = (p.get("output_path") or "").strip() or _lidar_output_path(input_path, "_clip")
    job.emit("sys", f"Recortando {input_path} con bbox {bbox}")
    rep = await asyncio.to_thread(_clip_points_impl, input_path, output_path, bbox)
    if "error" in rep:
        raise SystemExit(rep["error"])
    job.emit("ok", f"Conservados {rep['kept_points']}/{rep['total_points']} puntos ({rep['kept_pct']}%) -> {rep['output_path']}")
    await _rescan_after(job, rep["output_path"])


async def h_edit_workspace(job: "Job", p: dict[str, Any]) -> None:
    """Renombra un workspace (mantiene ruta y catálogo)."""
    name = p["name"]
    new_name = (p.get("new_name") or "").strip() or name
    utm = str(p.get("utm_zone") or "").strip()
    if new_name != name or not utm:
        rep = await asyncio.to_thread(resources.rename_workspace, name, new_name)
        if rep.get("estado") == "no_registrado":
            raise SystemExit(f"workspace '{name}': no registrado")
        if new_name != name:
            job.emit("ok", f"Workspace '{name}' renombrado a '{rep['nuevo']}'")
    if utm:
        rep = await asyncio.to_thread(resources.set_workspace_utm, new_name, utm)
        if rep.get("estado") == "no_registrado":
            raise SystemExit(f"workspace '{new_name}': no registrado")
        if rep.get("estado") == "utm_invalida":
            raise SystemExit(rep["detalle"])
        job.emit("ok", f"Zona UTM de '{new_name}': {rep['utm_zone']} (EPSG:{rep['epsg']})")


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
        port=_valid_port(p.get("port")) if p.get("port") else None,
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
    if not _within_workspace(src, allow_root=False):
        raise SystemExit("ruta fuera de workspaces registrados (o es la raiz del workspace)")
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
    if not _within_workspace(target, allow_root=False):
        raise SystemExit("ruta fuera de workspaces registrados (o es la raiz del workspace)")
    await asyncio.to_thread(_move_to_trash, target)
    job.emit("ok", f"Archivo movido a la papelera de AtlasGeo: {raw}")


def _within_workspace(path: Path, allow_root: bool = True) -> bool:
    """True si `path` vive dentro de un workspace registrado (seguridad).
    Con allow_root=False la RAIZ del workspace no cuenta (no se borra/renombra entero)."""
    config = AtlasConfig()
    root = Path(path).resolve()
    for w in config.list_workspaces().values():
        w_root = Path(w["path"]).resolve()
        try:
            root.relative_to(w_root)
        except ValueError:
            continue
        if not allow_root and root == w_root:
            continue
        return True
    return False


def _workspace_containing(path: Path) -> str | None:
    """Nombre del workspace registrado que contiene `path` (o None)."""
    config = AtlasConfig()
    root = Path(path).resolve()
    for name, w in config.list_workspaces().items():
        try:
            root.relative_to(Path(w["path"]).resolve())
            return name
        except ValueError:
            continue
    return None


async def _rescan_after(job: "Job", output_path: str) -> None:
    """Re-cataloga el workspace donde quedó un producto nuevo (siempre se trabaja
    dentro de un workspace que rastrea sus archivos)."""
    name = _workspace_containing(Path(output_path))
    if name is None:
        return
    await asyncio.to_thread(resources.rescan_workspace, name)
    job.emit("sys", f"Workspace '{name}' re-catalogado (producto nuevo: {Path(output_path).name})")


def _move_to_trash(target: Path) -> None:
    from atlasgeo_ai.paths import user_home

    trash = user_home() / "trash"
    trash.mkdir(parents=True, exist_ok=True)
    dest = trash / target.name
    if dest.exists():
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        dest = trash / f"{target.stem}_{stamp}{target.suffix}"
        n = 1
        while dest.exists():
            dest = trash / f"{target.stem}_{stamp}-{n}{target.suffix}"
            n += 1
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
    "install-skill": h_install_skill,
    "update-skill": h_update_skill,
    "remove-skill": h_remove_skill,
    "install-deps": h_install_deps,
    "install-qgis-plugin": h_install_qgis_plugin,
    "install-arcgis": h_install_arcgis,
    "install-arcgis-addin": h_install_arcgis_addin,
    "install-envi-extension": h_install_envi_extension,
    "install-metashape-bridge": h_install_metashape_bridge,
    "graphify-install": h_graphify_install,
    "graphify-uninstall": h_graphify_uninstall,
    "graphify-update": h_graphify_update,
    "add-workspace": h_add_workspace,
    "rescan-workspace": h_rescan_workspace,
    "add-biblioteca": h_add_biblioteca,
    "rescan-biblioteca": h_rescan_biblioteca,
    "remove-biblioteca": h_remove_biblioteca,
    "add-workflow": h_add_workflow,
    "remove-workflow": h_remove_workflow,
    "validate-workflow": h_validate_workflow,
    "set-workflows-folder": h_set_workflows_folder,
    "open-workflow": h_open_workflow,
    "open-workflow-folder": h_open_workflow_folder,
    "set-automation": h_set_automation,
    "decide-confirmation": h_decide_confirmation,
    "remove-workspace": h_remove_workspace,
    "set-active-workspace": h_set_active_workspace,
    "edit-workspace": h_edit_workspace,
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
    "import-notes": h_import_notes,
    "project-resume": h_project_resume,
    "project-remove": h_project_remove,
    "lidar-info": h_lidar_info,
    "lidar-classify-ground": h_lidar_classify_ground,
    "lidar-classify-noise": h_lidar_classify_noise,
    "lidar-classify-vegetation": h_lidar_classify_vegetation,
    "lidar-classify-ml": h_lidar_classify_ml,
    "lidar-classify-zones": h_lidar_classify_zones,
    "lidar-train-model": h_lidar_train_model,
    "lidar-filter-points": h_lidar_filter_points,
    "lidar-point-density": h_lidar_point_density,
    "lidar-generate-dem": h_lidar_generate_dem,
    "lidar-auto-dtm": h_lidar_auto_dtm,
    "lidar-chm": h_lidar_chm,
    "lidar-clip-points": h_lidar_clip_points,
}

TITLES: dict[str, str] = {
    "install-skill": "Instalar skill",
    "update-skill": "Actualizar skill",
    "remove-skill": "Eliminar skill",
    "install-deps": "Instalar dependencias",
    "install-qgis-plugin": "Configurar QGIS (copiar plugin)",
    "install-arcgis": "Configurar ArcGIS Pro (detectar arcpy)",
    "install-arcgis-addin": "Instalar add-in de ArcGIS Pro",
    "install-envi-extension": "Instalar extensión de ENVI",
    "install-metashape-bridge": "Instalar puente de Metashape",
    "graphify-install": "Instalar graphify",
    "graphify-uninstall": "Desinstalar graphify",
    "graphify-update": "Actualizar grafo (graphify)",
    "add-workspace": "Cargar workspace",
    "rescan-workspace": "Rescanear workspace",
    "add-biblioteca": "Agregar carpeta a la Biblioteca",
    "rescan-biblioteca": "Rescanear carpeta de la Biblioteca",
    "remove-biblioteca": "Quitar carpeta de la Biblioteca",
    "add-workflow": "Registrar workflow",
    "remove-workflow": "Quitar workflow",
    "validate-workflow": "Validar workflow",
    "set-workflows-folder": "Carpeta de workflows",
    "open-workflow": "Abrir workflow",
    "open-workflow-folder": "Abrir carpeta del workflow",
    "set-automation": "Configuración del workspace",
    "decide-confirmation": "Decisión sobre una propuesta del LLM",
    "remove-workspace": "Eliminar workspace",
    "set-active-workspace": "Activar workspace",
    "edit-workspace": "Editar workspace",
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
    "import-notes": "Importar notas al cerebro",
    "project-resume": "Retomar proyecto",
    "project-remove": "Quitar proyecto",
    "lidar-info": "Info LiDAR (LAS/LAZ)",
    "lidar-classify-ground": "Clasificar suelo (LiDAR)",
    "lidar-classify-noise": "Clasificar ruido (LiDAR)",
    "lidar-classify-vegetation": "Clasificar vegetación (LiDAR)",
    "lidar-classify-ml": "Clasificar con ML (LiDAR)",
    "lidar-classify-zones": "Clasificar zonas con ML (LiDAR)",
    "lidar-train-model": "Entrenar modelo de clasificación (LiDAR)",
    "lidar-filter-points": "Filtrar puntos (LiDAR)",
    "lidar-point-density": "Densidad de puntos (LiDAR)",
    "lidar-generate-dem": "Generar DEM (LiDAR)",
    "lidar-auto-dtm": "MDT automático calibrado (LiDAR)",
    "lidar-chm": "Altura del dosel CHM (LiDAR)",
    "lidar-clip-points": "Recortar nube de puntos (LiDAR)",
}


class _SystemLog:
    """Escritor de system.log: un handle abierto (linea a linea, sin abrir/cerrar
    por cada emit) con rotacion simple a system.log.1 al superar `max_bytes`."""

    def __init__(self, max_bytes: int = 5 * 1024 * 1024) -> None:
        self.max_bytes = max_bytes
        self._lock = threading.Lock()
        self._fh: Any = None
        self._path: Path | None = None
        self._size = 0

    def _close(self) -> None:
        if self._fh is not None:
            try:
                self._fh.close()
            except OSError:
                pass
        self._fh = None

    def write(self, line: str) -> None:
        try:
            with self._lock:
                path = logs_dir() / "system.log"
                if self._fh is None or self._path != path or not path.exists():
                    self._close()
                    path.parent.mkdir(parents=True, exist_ok=True)
                    self._fh = path.open("a", encoding="utf-8", buffering=1)
                    self._path = path
                    try:
                        self._size = path.stat().st_size
                    except OSError:
                        self._size = 0
                elif self._size >= self.max_bytes:
                    self._close()
                    try:
                        os.replace(path, path.with_name("system.log.1"))
                    except OSError:
                        pass
                    self._fh = path.open("a", encoding="utf-8", buffering=1)
                    self._size = 0
                self._fh.write(line)
                self._size += len(line.encode("utf-8", errors="replace"))
        except (OSError, ValueError):
            self._close()


_SYSTEM_LOG = _SystemLog()


class JobCancelled(Exception):
    """El usuario detuvo el Job (POST /api/jobs/<id>/cancel)."""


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
        self.lines: deque[dict[str, str]] = deque(maxlen=500)
        self._seq = 0                            # nº de línea (creciente): el stream SSE lo usa para no perder ni repetir líneas
        self._seq_lock = threading.Lock()        # emit() se llama tambien desde hilos (progreso LiDAR)
        self.cancel_event = threading.Event()
        self.task: asyncio.Task | None = None

    @property
    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def emit(self, stream: str, text: str) -> None:
        with self._seq_lock:
            self._seq += 1
            row = {
                "ts": datetime.now().strftime("%H:%M:%S"),
                "stream": stream,
                "text": str(text),
                "n": self._seq,
            }
            self.lines.append(row)
        self._write_log(row)

    @staticmethod
    def _write_log(row: dict[str, str]) -> None:
        """Persiste cada línea en el log centralizado ~/.atlasgeo/logs/system.log
        (Regla de Centralización de Registros): la UI lo muestra en vivo."""
        _SYSTEM_LOG.write(f"[{row['ts']}] [{row['stream']}] {row['text']}\n")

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


# Jobs que miran job.cancelled ellos mismos (hilos): no se les hace task.cancel() para que cierren limpio.
COOPERATIVE = {"lidar-classify-zones", "lidar-classify-ml", "lidar-train-model", "lidar-auto-dtm"}


class JobRunner:
    """Registro de Jobs activos con stream SSE."""

    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._tasks: set[asyncio.Task] = set()
        self._max = 50

    def start(self, kind: str, params: dict[str, Any] | None = None) -> str:
        title = TITLES.get(kind, kind)
        job = Job(kind, title)
        self._jobs[job.id] = job
        if len(self._jobs) > self._max:
            # poda: solo jobs TERMINADOS (los más antiguos primero); nunca uno en ejecución
            excess = len(self._jobs) - self._max
            for old_id in [i for i, j in self._jobs.items() if j.status != "running" and i != job.id]:
                if excess <= 0:
                    break
                self._jobs.pop(old_id, None)
                excess -= 1
        handler = HANDLERS.get(kind)
        if handler is None:
            job.emit("err", f"Tipo de trabajo desconocido: {kind}")
            job.finish("error", f"unknown kind {kind}")
            return job.id
        job.task = asyncio.get_running_loop().create_task(self._run(job, handler, params or {}))
        # referencia fuerte: el loop solo guarda weakrefs a las Task
        self._tasks.add(job.task)
        job.task.add_done_callback(self._tasks.discard)
        return job.id

    def cancel(self, job_id: str) -> bool:
        """Detiene un Job en marcha. Los que trabajan por hilos (LiDAR ML) paran solos en su siguiente latido;
        el resto se cancela en su próximo await (un proceso externo ya lanzado no se mata)."""
        job = self._jobs.get(job_id)
        if job is None or job.status != "running":
            return False
        job.cancel_event.set()
        job.emit("warn", "Deteniendo…")
        if job.kind not in COOPERATIVE and job.task is not None:
            job.task.cancel()
        return True

    async def _run(self, job: Job, handler: Any, params: dict[str, Any]) -> None:
        try:
            from atlasgeo_ai.builtin_mcps.lidar.core import pdal_cli

            pdal_cli.cancel_check.set(lambda: job.cancelled)   # los hilos del Job lo heredan: PDAL se mata al cancelar
        except ImportError:
            pass
        try:
            await handler(job, params)
            job.emit("ok", "Proceso completado correctamente")
            job.finish("success")
        except (JobCancelled, asyncio.CancelledError):
            job.emit("warn", "Proceso detenido por el usuario")
            job.finish("cancelled")
        except SystemExit as exc:
            msg = str(exc) or "cancelado"
            job.emit("err", f"[error] {msg}")
            job.finish("error", msg)
        except Exception as exc:  # noqa: BLE001
            if job.cancelled:                   # el hilo lanzó su propia excepción de cancelación
                job.emit("warn", "Proceso detenido por el usuario")
                job.finish("cancelled")
                return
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
        sent_n = 0
        idle = 0.0
        while True:
            fresh = [r for r in list(job.lines) if r["n"] > sent_n]      # por nº de línea: no se pierde la cola final
            for row in fresh:
                yield {"event": "line", "data": json.dumps(row)}
                sent_n = row["n"]
            if job.status != "running":
                # última pasada: líneas emitidas justo antes de terminar (p. ej. el resultado `[autodtm]`)
                for row in [r for r in list(job.lines) if r["n"] > sent_n]:
                    yield {"event": "line", "data": json.dumps(row)}
                    sent_n = row["n"]
                yield {"event": "done", "data": json.dumps({"status": job.status, "error": job.error})}
                return
            await asyncio.sleep(0.2)
            idle = 0.0 if fresh else idle + 0.2
            if idle >= 15:
                idle = 0.0
                yield {"event": "ping", "data": ""}


def state() -> dict[str, Any]:
    from atlasgeo_ai.gateway.discovery import discover_mcps

    config = AtlasConfig()
    return {
        "active_workspaces": config.get_active_workspaces(),
        "active_workspace": config.get_active_workspace(),
        "skills": [{"name": k, "path": v.get("path", ""), "active": v.get("active", True)}
                   for k, v in resources.list_skills(config).items()],
        "mcps": [{"name": k, "path": v.get("path", ""), "entry": v.get("entry", ""), "active": True}
                 for k, v in discover_mcps().items()],
        "obsidian": {"url": config.get_obsidian().get("url", ""),
                     "token_set": bool(config.get_obsidian().get("token", ""))},
        "workspaces": [
            {"name": k, "path": v.get("path", ""), "counts": v.get("counts", {}),
             "scanned_at": v.get("scanned_at", ""), "active": bool(v.get("active", False)),
             "utm_zone": v.get("utm_zone", ""), "epsg": v.get("epsg", ""), "automatizacion": _automation(k)}
            for k, v in resources.list_workspaces(config).items()
        ],
        "spatial_dbs": [
            {"name": k, "path": v.get("path", "")}
            for k, v in resources.list_spatial_dbs(config).items()
        ],
        "biblioteca": _biblioteca_listing(),
        "workflows": _workflows_listing(),
        "workflows_cfg": _workflows_config(),
        "confirmaciones": _confirmations(),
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
        },
    }


def workspace_catalog(name: str) -> dict[str, Any]:
    from atlasgeo_ai.gateway import workspace

    try:
        data = workspace.get_catalog(name)
    except (KeyError, FileNotFoundError) as exc:
        return {"workspace": name, "error": str(exc)}
    catalog = {}
    for cat in workspace.CATEGORY_ORDER:
        files = data["catalog"].get(cat, [])
        catalog[cat] = {"total": len(files), "files": files[:25]}
    return {"workspace": name, "path": data["path"], "catalog": catalog}