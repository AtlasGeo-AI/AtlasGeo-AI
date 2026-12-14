"""Jobs de workflows: registro, carpeta, validacion, confirmaciones y automatizacion."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from atlasgeo_ai.views.webui.jobs.job import Job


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
