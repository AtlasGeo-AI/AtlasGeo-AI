# ==============================================================================
# SCRIPT_ID: tools_brain_sync
# DESCRIPTION: Pone al dia las referencias del cerebro con todas las fuentes locales (tools de las cajas AtlasGeo-AI,
#   scripts de la carpeta de scripts de la Biblioteca y workflows registrados): registra lo que existe y marca `missing` lo que se borro
#   por fuera. Earth Engine se mantiene solo con su rastreo (gee_tracker / `atlasgeo gee sync`). Tambien migra el
#   cerebro viejo una sola vez (`reindex`): quita los nodos de scripts y workflows sin referencia (los que guardaban
#   codigo o tenian el id sin servidor) y las copias de codigo de brain_learning/scripts, que ya no se usan. Y retira
#   los nodos `job` (el linaje ya va al registro de logs): sus lecciones y errores pasan a lo que el trabajo usaba.
# INPUTS: {"aplicar": "bool (reindex: sin el solo informa lo que quitaria)"}
# OUTPUTS: {"dict": "conteo por fuente / lo que la migracion quita"}
# DEPENDENCIES: [brain.references, tools.tool_registry, tools.script_registry, tools.workflows, paths]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from atlasgeo_ai.brain import references
from atlasgeo_ai.paths import brain_learning_dir, scripts_usage_path
from atlasgeo_ai.tools import biblioteca, script_registry, tool_registry, workflows

LEGACY_SCRIPTS_DIR = "scripts"          # copias de codigo que guardaba el cerebro de aprendizaje
_REFERENCE_TYPES = ("script", "workflow")
JOB_TYPE = "job"                        # trabajos (linaje) del cerebro viejo: ahora van al registro de logs


def sync_all() -> dict[str, Any]:
    """Registra todo lo reutilizable local en el cerebro, marca `missing` lo borrado por fuera y retira los trabajos."""
    return {"tools": tool_registry.sync_brain(), "scripts": script_registry.sync_brain(biblioteca.scripts_dir()),
            "workflows": workflows.sync_all_brain(), "trabajos_retirados": retire_jobs()}


def retire_jobs() -> int:
    """Quita los nodos `job` del cerebro de aprendizaje. Lo que se aprendio de cada uno (leccion o error enlazados con
    `learned_from`) queda conectado a lo que el trabajo usaba, para no quedar suelto. Devuelve cuantos quito."""
    brain = _brain()
    store = brain.write_store
    jobs = {n["id"] for n in store.nodes(type=JOB_TYPE)}
    if not jobs:
        return 0
    edges = store.edges()
    used = {e["src"]: e["dst"] for e in edges if e["src"] in jobs and e["rel"] == "uses"}
    for e in edges:
        target = used.get(e["dst"])
        if e["rel"] == "learned_from" and e["dst"] in jobs and target and store.get_node(target) is not None:
            brain.link(e["src"], target, "learned_from", accumulate=False)
    for job in jobs:
        store.delete_node(job)
    return len(jobs)


def legacy_scripts_dir() -> Path:
    return brain_learning_dir() / LEGACY_SCRIPTS_DIR


def _brain() -> Any:
    from atlasgeo_ai.brain.brain import get_brain

    return get_brain()


def _legacy_nodes() -> list[dict[str, Any]]:
    """Nodos de scripts y workflows del cerebro viejo que no se convierten en referencia: sin `ref` y sin un workflow
    registrado con el mismo id (esos se actualizan en su lugar al sincronizar)."""
    store = _brain().write_store
    kept = {references.node_id(workflows.BRAIN_SERVER, name, "workflow") for name in workflows.names()}
    return [n for t in _REFERENCE_TYPES for n in store.nodes(type=t)
            if "ref" not in (n.get("meta") or {}) and n["id"] not in kept]


def reindex(aplicar: bool = False) -> dict[str, Any]:
    """Migra el cerebro a referencias. Sin `aplicar` solo informa; con `aplicar` sincroniza y quita lo viejo."""
    nodes = _legacy_nodes()
    folder = legacy_scripts_dir()
    copies = sorted(p.name for p in _legacy_copies(folder))
    report: dict[str, Any] = {"nodos_viejos": [n["id"] for n in nodes], "copias_de_codigo": copies,
                              "carpeta_copias": str(folder), "aplicado": aplicar}
    if not aplicar:
        return report
    report["sincronizado"] = sync_all()
    store = _brain().write_store
    for node in _legacy_nodes():
        store.delete_node(node["id"])
    for item in _legacy_copies(folder):
        if item.is_dir():
            shutil.rmtree(item)
        else:
            item.unlink(missing_ok=True)
    return report


def _legacy_copies(folder: Path) -> list[Path]:
    """Copias de codigo viejas de la carpeta; las metricas de uso vigentes (`scripts_usage_path`) viven ahi y se
    conservan."""
    if not folder.is_dir():
        return []
    keep = scripts_usage_path().resolve()
    return [p for p in folder.iterdir() if p.resolve() != keep]
