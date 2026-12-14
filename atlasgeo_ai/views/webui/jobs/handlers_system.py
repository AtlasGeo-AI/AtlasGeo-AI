"""Jobs de sistema: dependencias, puentes de escritorio, skills, bases, PostGIS, proyectos y archivos."""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from typing import Any

from atlasgeo_ai.tools import projects, resources
from atlasgeo_ai.tools.config_store import PG_DEFAULT_HOST, PG_DEFAULT_PORT, AtlasConfig
from atlasgeo_ai.views.webui.jobs.job import Job
from atlasgeo_ai.views.webui.jobs.process import _exec, _move_to_trash, _py, _within_workspace


async def h_remove_skill(job: "Job", p: dict[str, Any]) -> None:
    name = p["name"]
    rep = await asyncio.to_thread(resources.remove_skill, name)
    if rep.get("estado") == "no_registrado":
        raise SystemExit(f"Skill '{name}': no registrada")
    if rep.get("estado") == "nombre_invalido":
        raise SystemExit(rep["detalle"])
    job.emit("ok", f"Skill '{name}' quitada del perfil y del cerebro")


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
    from atlasgeo_ai.builtin_mcps.arcgispro import bridge_setup as arcgis_bridge

    job.emit("sys", "Copiando el add-in «AtlasGeo AI Bridge» a Documentos\\ArcGIS\\AddIns\\ArcGISPro...")
    res = await asyncio.to_thread(arcgis_bridge.install)
    if not res.get("ok"):
        raise SystemExit(res.get("error", "no se pudo instalar el add-in"))
    job.emit("ok", f"Add-in instalado ({res.get('variant')}) en {res.get('installed_to')}")
    job.emit("sys", "Abre (o reinicia) ArcGIS Pro: el puente conecta al iniciar.")


async def h_install_envi_extension(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.builtin_mcps.envi import bridge_setup as envi_bridge

    job.emit("sys", "Copiando la extensión «AtlasGeo Bridge» a la carpeta de extensiones de ENVI...")
    res = await asyncio.to_thread(envi_bridge.install)
    if not res.get("ok"):
        raise SystemExit(res.get("error", "no se pudo instalar la extensión"))
    job.emit("ok", f"Extensión {res.get('bridge_version')} instalada en {res.get('installed_to')}")
    job.emit("sys", "Abre (o reinicia) ENVI: en su menú de extensiones aparece «AtlasGeo Bridge (conectar/desconectar)».")


async def h_install_metashape_bridge(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.builtin_mcps.metashape import bridge_setup as metashape_bridge

    job.emit("sys", "Copiando «AtlasGeo Bridge» a la carpeta de scripts de Metashape...")
    res = await asyncio.to_thread(metashape_bridge.install)
    if not res.get("ok"):
        raise SystemExit(res.get("error", "no se pudo instalar el puente"))
    job.emit("ok", f"Puente {res.get('bridge_version')} instalado en {res.get('installed_to')}")
    job.emit("sys", "Abre (o reinicia) Metashape: aparece el menú «AtlasGeo» (Conectar / Desconectar / Estado).")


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
    """Puerto TCP numerico (1-65535); vacio -> el de PostgreSQL. SystemExit si no es valido."""
    text = str(raw if raw not in (None, "") else PG_DEFAULT_PORT).strip()
    if not text.isdigit() or not (1 <= int(text) <= 65535):
        raise SystemExit(f"puerto no válido: {text!r} (1-65535)")
    return int(text)


async def h_add_postgis(job: "Job", p: dict[str, Any]) -> None:
    rep = await asyncio.to_thread(
        resources.add_postgis_conn,
        p["name"],
        host=p.get("host", PG_DEFAULT_HOST),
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
