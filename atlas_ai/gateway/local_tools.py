# ==============================================================================
# SCRIPT_ID: gateway_local_tools
# DESCRIPTION: Herramientas locales del gateway:
#   Fase 2 (Sandbox de Validación):
#   - validate_script: ejecuta código Python en el sandbox aislado, devuelve el
#     feedback (exit_code/stdout/stderr/error) para el bucle de autocorrección y,
#     si save=True y exit_code==0, persiste el script en generated_scripts/<server>/.
#   - list_generated_scripts: lista los scripts persistidos por servidor.
#   Fase 3 (Memoria en Obsidian):
#   - ensure_vault_structure: crea la estructura AtlasAI/{Logs,Scripts,Memoria,Docs}.
#   - log_execution: registra el resumen de una tarea (lineage) + nota de memoria.
#   - ingest_document: convierte un archivo a markdown y lo parte en notas pequeñas.
#   - read_memory: devuelve memoria/lecciones y ejecuciones recientes del vault.
#   validate_script con save=True también crea la ficha del script en el vault.
# INPUTS: {"router": "Router", "sandbox": "Sandbox", "vault": "VaultManager", "logger": "Logger"}
# OUTPUTS: {"list[(Tool, handler)]": "tools locales para router.register_local"}
# DEPENDENCIES: [mcp, gateway.sandbox, gateway.vault, gateway.config]
# ==============================================================================

from __future__ import annotations

import asyncio
import contextlib
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from mcp.types import Tool

from atlas_ai.gateway.config import SCRIPTS_PATH
from atlas_ai.executor.ast_inspector import inspect as ast_inspect
from atlas_ai.executor.sandbox import Sandbox, check_contract_header, parse_contract_header
from atlas_ai.gateway import postgis
from atlas_ai.gateway import spatial
from atlas_ai.gateway import workspace
from atlas_ai.gateway.vault import VaultManager
from atlas_ai.tools.knowledge import register_validated

ALLOWED_SERVERS = ("qgis", "spatialite", "postgis", "obsidian", "graphify", "executor")

# ---------------------------------------------------------------------------
# Schemas JSON de las herramientas locales
# ---------------------------------------------------------------------------

VALIDATE_SCRIPT_SCHEMA = {
    "type": "object",
    "properties": {
        "script": {
            "type": "string",
            "description": "Código Python completo a validar en el sandbox.",
        },
        "script_id": {
            "type": "string",
            "description": "Identificador snake_case del script (ej. ndvi_landsat).",
        },
        "server": {
            "type": "string",
            "enum": list(ALLOWED_SERVERS),
            "default": "executor",
            "description": "Servidor destino. 'qgis' valida contra el entorno QGIS vivo (execute_code).",
        },
        "timeout": {
            "type": "integer",
            "minimum": 1,
            "maximum": 300,
            "default": 60,
            "description": "Tiempo máximo de ejecución en segundos.",
        },
        "args": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Argumentos de línea de comandos para sys.argv.",
        },
        "env": {
            "type": "object",
            "additionalProperties": {"type": "string"},
            "description": "Variables de entorno extra para el subproceso (no acepta secrets).",
        },
        "save": {
            "type": "boolean",
            "default": False,
            "description": "Si exit_code == 0, persiste el script en generated_scripts/<server>/ y sus salidas en outputs/.",
        },
        "keep_sandbox": {
            "type": "boolean",
            "default": False,
            "description": "Conserva el directorio temporal del sandbox para inspección (default: se limpia).",
        },
        "report": {
            "type": "boolean",
            "default": False,
            "description": (
                "Con save=true: el sistema genera solo un reporte profesional (PDF) del script y sus "
                "productos, sin que tú lo redactes. Devuelve su ruta."
            ),
        },
    },
    "required": ["script", "script_id"],
}

RUN_SCRIPT_SCHEMA = {
    "type": "object",
    "properties": {
        "script_id": {"type": "string", "description": "Id del script guardado (ver list_generated_scripts)."},
        "server": {"type": "string", "enum": list(ALLOWED_SERVERS), "description": "Opcional: servidor donde se guardó."},
        "args": {"type": "array", "items": {"type": "string"}, "description": "Argumentos de línea de comandos del script."},
        "timeout": {"type": "number", "description": "Segundos máximos (default del sandbox)."},
        "env": {"type": "object", "additionalProperties": {"type": "string"}, "description": "Variables de entorno extra (sin secretos)."},
    },
    "required": ["script_id"],
}

FIND_TOOL_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {
            "type": "string",
            "description": "La tarea en lenguaje natural (ej. 'calcular NDVI', 'recortar nube LiDAR', 'buffer').",
        },
        "limit": {"type": "integer", "minimum": 1, "maximum": 15, "default": 5},
    },
    "required": ["query"],
}

GENERATE_JOB_REPORT_SCHEMA = {
    "type": "object",
    "properties": {
        "job_id": {
            "type": "string",
            "description": "Id del job (ver workflow/gateway status). Omítelo o 'latest' = el último trabajo.",
        },
        "formato": {"type": "string", "enum": ["pdf", "html"], "default": "pdf"},
        "template": {"type": "string", "enum": ["default", "cartographic"], "default": "default"},
    },
}

LIST_SCRIPTS_SCHEMA = {
    "type": "object",
    "properties": {
        "server": {
            "type": "string",
            "enum": list(ALLOWED_SERVERS),
            "description": "Filtrar por servidor. Si se omite, lista todos.",
        },
        "query": {
            "type": "string",
            "description": (
                "Palabras clave (check-first): devuelve solo scripts cuyo id, descripción, "
                "entradas o dependencias las contengan, ordenados por coincidencia."
            ),
        },
    },
}

LIST_COMPONENTS_SCHEMA = {
    "type": "object",
    "properties": {
        "tipo": {
            "type": "string",
            "enum": ["mcps", "skills", "todos"],
            "default": "todos",
            "description": "Tipo de componente a listar. 'todos' devuelve ambos.",
        },
        "origen": {
            "type": "string",
            "enum": ["builtin", "user", "todos"],
            "default": "todos",
            "description": "Filtrar por origen: fábrica (builtin) o usuario (user).",
        },
    },
}

LOG_EXECUTION_SCHEMA = {
    "type": "object",
    "properties": {
        "task": {
            "type": "string",
            "description": "Nombre corto de la tarea ejecutada (ej. ndvi_landsat).",
        },
        "status": {
            "type": "string",
            "enum": ["ok", "error", "en_progreso"],
            "default": "ok",
            "description": "Estado final de la ejecución.",
        },
        "summary": {
            "type": "string",
            "description": "Resumen de lo realizado: entradas, procesamiento y resultado.",
        },
        "sources": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Archivos y fuentes de origen utilizados (lineage).",
        },
        "params": {
            "type": "object",
            "additionalProperties": {},
            "description": "Parámetros aplicados (buffers, umbrales, bandas, EPSG, ...).",
        },
        "script": {
            "type": "string",
            "description": "Script o consulta SQL exacta ejecutada.",
        },
        "duration_seconds": {
            "type": "number",
            "description": "Tiempo total de procesamiento en segundos.",
        },
        "tags": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Etiquetas para categorizar la ejecución.",
        },
        "memory_note": {
            "type": "string",
            "description": "Lección/contexto a recordar entre sesiones (se guarda en AtlasAI/Memoria/).",
        },
    },
    "required": ["task", "summary"],
}

INGEST_DOCUMENT_SCHEMA = {
    "type": "object",
    "properties": {
        "file_path": {
            "type": "string",
            "description": "Ruta absoluta (o relativa al repo) del documento a ingerir.",
        },
        "doc_name": {
            "type": "string",
            "description": "Nombre opcional del documento (default: nombre del archivo).",
        },
        "destino": {
            "type": "string",
            "enum": ["auto", "docs", "skill"],
            "default": "auto",
            "description": (
                "auto (recomendado): clasifica solo — procedimiento ejecutable -> skill, "
                "normas/teoría -> Docs del cerebro. También puedes forzar docs o skill."
            ),
        },
    },
    "required": ["file_path"],
}

ENSURE_VAULT_SCHEMA = {"type": "object"}

READ_MEMORY_SCHEMA = {
    "type": "object",
    "properties": {
        "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 50,
            "default": 10,
            "description": "Número máximo de entradas a devolver por índice.",
        },
    },
}

GATEWAY_HEALTH_SCHEMA = {"type": "object", "properties": {}}

GENERATE_REPORT_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string", "description": "Título del reporte."},
        "sections": {
            "type": "array",
            "description": (
                "Bloques del reporte en orden. Cada uno es un objeto con UNA de estas formas: "
                "{\"heading\": str, \"body\": str} (texto), "
                "{\"map\": geojson_o_ruta, \"title\": str} (mapa), "
                "{\"table\": [ {col: val, ...}, ... ], \"headers\": [str, ...]?} (tabla), "
                "{\"chart\": {\"type\": str, \"data\": {\"labels\": [...], \"datasets\": [...]}}} (gráfico), "
                "{\"lineage\": {\"sources\": [...], \"params\": {...}, \"script\": str, "
                "\"duration_seconds\": num}} (linaje de datos)."
            ),
            "items": {"type": "object"},
        },
        "output_format": {"type": "string", "enum": ["pdf", "html"], "default": "pdf"},
        "template": {"type": "string", "enum": ["default", "cartographic"], "default": "default"},
    },
    "required": ["title", "sections"],
}

MEMORY_SEARCH_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {
            "type": "string",
            "description": "Palabras clave de la consulta (ej. 'reconexion backend circuit breaker').",
        },
        "sources": {
            "type": "array",
            "items": {"type": "string", "enum": ["scripts", "logs", "memoria", "docs", "learning"]},
            "description": "Subconjunto de fuentes donde buscar. Omite el campo para buscar en todas.",
        },
        "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 50,
            "default": 10,
            "description": "Número máximo de resultados a devolver, ordenados por relevancia.",
        },
    },
    "required": ["query"],
}

BRAIN_SEARCH_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {
            "type": "string",
            "description": "Palabras clave de la consulta (ej. 'errores frecuentes spatialite').",
        },
        "brain": {
            "type": "string",
            "enum": ["base", "learning", "ambos"],
            "default": "ambos",
            "description": "Cerebro donde buscar: 'base' (conocimiento del desarrollador, incrustado en producción), 'learning' (aprendizaje del usuario) o 'ambos'.",
        },
        "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 30,
            "default": 10,
            "description": "Número máximo de resultados.",
        },
    },
    "required": ["query"],
}

BRAIN_READ_SCHEMA = {
    "type": "object",
    "properties": {
        "nota": {
            "type": "string",
            "description": "Nombre/ruta relativa de la nota (ej. 'Memoria/errores_frecuentes').",
        },
        "brain": {
            "type": "string",
            "enum": ["base", "learning", "ambos"],
            "default": "ambos",
            "description": "Cerebro donde buscar la nota.",
        },
    },
    "required": ["nota"],
}

BRAIN_LIST_SCHEMA = {
    "type": "object",
    "properties": {
        "brain": {
            "type": "string",
            "enum": ["base", "learning", "ambos"],
            "default": "ambos",
            "description": "Cerebro cuyas notas listar.",
        },
    },
}

SPATIAL_DB_LIST_SCHEMA = {
    "type": "object",
    "properties": {
        "detail": {
            "type": "boolean",
            "default": True,
            "description": "Si true, incluye tablas y capas vectoriales por BD.",
        },
    },
}

SPATIAL_DB_SCHEMA_SCHEMA = {
    "type": "object",
    "properties": {
        "db": {
            "type": "string",
            "description": "Nombre registrado (atlas-cli add-spatial-db) o ruta a la BD.",
        },
        "table": {
            "type": "string",
            "description": "Tabla a inspeccionar. Si se omite, devuelve tablas y capas.",
        },
    },
    "required": ["db"],
}

SPATIAL_DB_QUERY_SCHEMA = {
    "type": "object",
    "properties": {
        "db": {
            "type": "string",
            "description": "Nombre registrado o ruta a la BD.",
        },
        "sql": {
            "type": "string",
            "description": (
                "Consulta de LECTURA (SELECT/WITH/PRAGMA). Para geometrias usa "
                "ST_AsGeoJSON(geom) o ST_AsText(geom) para salida legible."
            ),
        },
        "params": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Parámetros posicionales de la consulta (todas como texto).",
        },
        "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 500,
            "default": 20,
            "description": "Número máximo de filas devueltas (aplicado en SQL, no trae la tabla entera a memoria).",
        },
        "attach": {
            "type": "object",
            "additionalProperties": {"type": "string"},
            "description": (
                "Para JOIN entre varias BDs en una sola consulta: mapa {alias: nombre_registrado_o_ruta}. "
                "Cada BD queda disponible como '<alias>.<tabla>' dentro del SQL. "
                "Ej: attach={'ref': 'catastro'} y luego 'SELECT a.*, r.nombre FROM main.parcelas a "
                "JOIN ref.distritos r ON ST_Intersects(a.geom, r.geom)'."
            ),
        },
    },
    "required": ["db", "sql"],
}

SPATIAL_DB_CREATE_INDEX_SCHEMA = {
    "type": "object",
    "properties": {
        "db": {"type": "string", "description": "Nombre registrado o ruta a la BD."},
        "table": {"type": "string", "description": "Tabla a indexar."},
        "column": {"type": "string", "description": "Columna a indexar."},
        "spatial": {
            "type": "boolean",
            "default": False,
            "description": (
                "Si true, crea un indice espacial R-Tree (critico para ST_Intersects/ST_Contains/etc. "
                "en tablas grandes) sobre 'column' como columna de geometria. Si false, crea un indice "
                "B-Tree normal (para WHERE/JOIN/ORDER BY sobre columnas alfanumericas)."
            ),
        },
    },
    "required": ["db", "table", "column"],
}

SPATIAL_DB_EXTENT_SCHEMA = {
    "type": "object",
    "properties": {
        "db": {"type": "string", "description": "Nombre registrado o ruta a la BD."},
        "table": {"type": "string", "description": "Tabla/capa a inspeccionar."},
        "geom_column": {
            "type": "string",
            "default": "geom",
            "description": "Columna de geometria (default 'geom').",
        },
    },
    "required": ["db", "table"],
}

POSTGIS_LIST_SCHEMA = {"type": "object"}

POSTGIS_SCHEMA_SCHEMA = {
    "type": "object",
    "properties": {
        "conn": {
            "type": "string",
            "description": "Nombre de la conexión PostGIS registrada (atlas-ai add-postgis).",
        },
        "schema": {
            "type": "string",
            "default": "public",
            "description": "Esquema de Postgres (default public).",
        },
        "table": {
            "type": "string",
            "description": "Tabla a inspeccionar. Si se omite, devuelve tablas y capas vectoriales.",
        },
    },
    "required": ["conn"],
}

POSTGIS_QUERY_SCHEMA = {
    "type": "object",
    "properties": {
        "conn": {
            "type": "string",
            "description": "Nombre de la conexión PostGIS registrada (atlas-ai add-postgis).",
        },
        "sql": {
            "type": "string",
            "description": (
                "Consulta de LECTURA (SELECT/WITH). Para geometrias usa "
                "ST_AsGeoJSON(geom) o ST_AsText(geom) para salida legible."
            ),
        },
        "params": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Parámetros posicionales de la consulta (todas como texto).",
        },
        "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 500,
            "default": 20,
            "description": "Número máximo de filas devueltas.",
        },
    },
    "required": ["conn", "sql"],
}

ATLAS_PATHS_SCHEMA = {"type": "object"}

RELOAD_SCHEMA = {"type": "object"}

WORKSPACE_LIST_SCHEMA = {"type": "object"}

WORKSPACE_CATALOG_SCHEMA = {
    "type": "object",
    "properties": {
        "workspace": {
            "type": "string",
            "description": "Nombre del workspace cargado (atlas-ai add-workspace). OPcional: si se omite usa el workspace ACTIVO.",
        },
        "category": {
            "type": "string",
            "enum": list(workspace.CATEGORY_ORDER),
            "description": "Filtrar por categoría (default: todas).",
        },
        "max_files": {
            "type": "integer",
            "minimum": 5,
            "maximum": 2000,
            "default": 200,
            "description": "Máximo de archivos por categoría en la respuesta.",
        },
    },
}

WORKSPACE_REFRESH_SCHEMA = {
    "type": "object",
    "properties": {
        "workspace": {
            "type": "string",
            "description": "Nombre del workspace a re-escanear (catálogo en disco se actualiza).",
        },
    },
    "required": ["workspace"],
}


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------

def _error(message: str) -> dict[str, Any]:
    return {"isError": True, "content": [{"type": "text", "text": message}]}


async def _jbegin(orch, job, name: str):
    """Abre un paso del Job (F1); no-op si el gateway no pasó orquestador."""
    if orch is None or job is None:
        return None
    st = orch.add_step(job, name)
    await orch.start_step(job, st)
    return st


async def _jend(orch, job, st, status: str, detail: str = "") -> None:
    if orch is None or job is None or st is None:
        return
    await orch.finish_step(job, st, status, detail[:300])


async def _tracked(orch, name: str, fn, **kw):
    """Ejecuta ``fn(job)`` como Job visible en el workflow (o directo sin orquestador)."""
    if orch is None:
        return await fn(None)
    return await orch.track(name, fn, **kw)


class _NoSandboxResult:
    """Resultado vacío para persistir scripts validados fuera del sandbox local (PyQGIS)."""

    produced_files: list = []
    workdir = None


def _persist_script(
    code: str,
    script_id: str,
    server: str,
    result,
    logger: Any,
    vault: VaultManager | None = None,
    similar: list[str] | None = None,
) -> dict[str, Any]:
    """Guarda el script validado, sus salidas y la ficha en el vault."""
    dest_dir = Path(SCRIPTS_PATH) / server
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{script_id}.py"
    from atlas_ai.tools import script_registry

    previous = script_registry.archive_previous(dest, code)
    dest.write_text(code, encoding="utf-8")

    outputs = []
    if result.produced_files and result.workdir:
        out_dir = dest_dir / "outputs"
        out_dir.mkdir(parents=True, exist_ok=True)
        workdir = Path(result.workdir)
        for item in result.produced_files:
            src = workdir / item["path"]
            if src.is_file():
                target = out_dir / Path(item["path"]).name
                target.write_bytes(src.read_bytes())
                outputs.append(str(target))

    saved = {"path": str(dest), "outputs": outputs, "server": server}
    if previous is not None:
        saved["replaced_version"] = str(previous)
    with contextlib.suppress(Exception):
        script_registry.record_created(script_id, server, replaced=previous is not None)
    logger.info(f"[sandbox] script '{script_id}' persistido en {dest}")

    contract = parse_contract_header(code)
    description = contract.get("DESCRIPTION") or f"Script '{script_id}' validado en el sandbox ({server})."

    # Cerebro de escritura según el modo: en development se guarda en el BASE
    # (obsidian/AtlasAI/Scripts/), en production en el APRENDIZAJE
    # (~/.atlasai/brain_learning/scripts/). El gateway registra cada script
    # validado en el índice del cerebro correspondiente.
    with contextlib.suppress(Exception):
        saved["learning"] = register_validated(
            script_id,
            dest,
            metadata={
                "server": server,
                "descripcion": description,
                "inputs": contract.get("INPUTS", ""),
                "outputs": contract.get("OUTPUTS", ""),
                "dependencias": contract.get("DEPENDENCIES", ""),
                "epsg_target": contract.get("EPSG_TARGET", ""),
            },
        )

    if vault is not None:
        with contextlib.suppress(Exception):
            saved["ficha"] = vault.log_script(
                script_id=script_id,
                server=server,
                script_path=str(dest),
                description=description,
                dependencies=[contract["DEPENDENCIES"]] if contract.get("DEPENDENCIES") else [],
                code=code,
                inputs=contract.get("INPUTS", ""),
                outputs=contract.get("OUTPUTS", ""),
                similar=similar,
            )

    # Regla 4.2: el script nuevo debe quedar en el grafo (sin bloquear la respuesta).
    with contextlib.suppress(Exception):
        from atlas_ai.tools.graphify_mgr import schedule_update

        saved["graphify"] = schedule_update(logger)

    return saved


async def _handle_validate_script(
    router, sandbox: Sandbox, vault: VaultManager | None, args: dict[str, Any],
    orch=None, job=None,
) -> dict[str, Any]:
    script = args.get("script")
    script_id = args.get("script_id")
    if not script or not script_id:
        return _error("[gateway] validate_script requiere 'script' y 'script_id'")

    st = await _jbegin(orch, job, "Inspección AST")
    violations = ast_inspect(script)
    detalle = "; ".join(v.message for v in violations)
    await _jend(orch, job, st, "error" if violations else "success", detalle)
    if violations:
        return _error(
            f"[gateway] AST inspector bloqueó '{script_id}': {len(violations)} "
            f"violación(es) de seguridad ({detalle}). Reescribe el script sin usar "
            "llamadas del sistema/eval/exec/imports dinámicos."
        )

    server = args.get("server") or "executor"
    if server not in ALLOWED_SERVERS:
        server = "executor"
    timeout = args.get("timeout") or sandbox.default_timeout
    save = bool(args.get("save", False))
    keep_sandbox = bool(args.get("keep_sandbox", False))

    # PyQGIS: se valida en el entorno QGIS vivo vía el backend (execute_code).
    if server == "qgis":
        st = await _jbegin(orch, job, "Ejecución PyQGIS")
        qgis_result = await router.call_tool("execute_code", {"code": script})
        is_error = bool(getattr(qgis_result, "isError", False))
        await _jend(orch, job, st, "error" if is_error else "success")
        text = ""
        if hasattr(qgis_result, "content"):
            text = "\n".join(
                c.text for c in qgis_result.content if getattr(c, "type", "") == "text"
            )
        payload: dict[str, Any] = {
            "success": not is_error,
            "output": text or str(qgis_result),
            "note": "validado contra el entorno QGIS vivo (execute_code); sandbox local no aplica a PyQGIS",
        }
        if not is_error and save:
            st = await _jbegin(orch, job, "Persistir script")
            payload["contract_warnings"] = check_contract_header(script)
            payload["saved"] = _persist_script(
                script, script_id, server, _NoSandboxResult(), sandbox.logger, vault=vault
            )
            await _jend(orch, job, st, "success", payload["saved"]["path"])
        return {
            "isError": is_error,
            "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}],
        }

    st = await _jbegin(orch, job, "Sandbox")
    result = await sandbox.run_python(
        script,
        script_id=script_id,
        args=args.get("args") or [],
        timeout=timeout,
        env_extra=args.get("env"),
    )
    await _jend(orch, job, st, "success" if result.success else "error",
                "" if result.success else (result.error or (result.stderr or "")[-200:]))

    payload = result.to_dict()
    payload["feedback"] = (
        "PILAR 1 (autocorrección): si success=false, corrige el script según stderr/error y "
        "vuelve a llamar validate_script. No se persiste hasta que exit_code == 0."
    )

    if result.success and save:
        st = await _jbegin(orch, job, "Persistir script")
        payload["contract_warnings"] = check_contract_header(script)
        with contextlib.suppress(Exception):
            from atlas_ai.tools import script_registry

            similar = script_registry.find_similar(
                script_id, parse_contract_header(script).get("DESCRIPTION", ""), Path(SCRIPTS_PATH)
            )
            if similar:
                payload["similar_existing"] = similar
                payload["similar_hint"] = (
                    "Ya existen scripts parecidos: la próxima vez reutilízalos con "
                    "run_generated_script(script_id) en vez de reescribir."
                )
        payload["saved"] = _persist_script(
            script, script_id, server, result, sandbox.logger, vault=vault,
            similar=[s["script_id"] for s in payload.get("similar_existing", [])],
        )
        await _jend(orch, job, st, "success", payload["saved"]["path"])

    if vault is not None:
        with contextlib.suppress(Exception):
            payload["memory"] = vault.log_execution(
                task=f"validar_script:{script_id}",
                status="ok" if result.success else "error",
                summary=(
                    f"Validación de '{script_id}' en sandbox ({server}). "
                    f"exit_code={result.exit_code}. "
                    + ("Script persistido." if (result.success and save) else "Sin persistir.")
                ),
                params={"server": server, "timeout": timeout, "save": save},
                duration_seconds=getattr(result, "duration", None),
                tags=["validacion", server],
            )

    if not keep_sandbox and result.workdir:
        sandbox.clean_session_dir(Path(result.workdir))
        payload["workdir"] = "(sandbox limpio)"

    outputs = (payload.get("saved") or {}).get("outputs") or []
    return {
        "isError": False,
        "output_files": outputs,
        "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}],
    }


async def _handle_find_tool(args: dict[str, Any]) -> dict[str, Any]:
    from atlas_ai.tools.capabilities import find_tool_for_task

    matches = find_tool_for_task(args["query"], limit=int(args.get("limit", 5)))
    payload: dict[str, Any] = {"query": args["query"], "matches": matches}
    if not matches:
        payload["note"] = "Sin coincidencias: revisa list_tools/list_generated_scripts; si no existe, prográmalo y valídalo."
    elif all(m["status"] == "gap" for m in matches):
        payload["note"] = "Ninguna tool cubre esto todavía (gap): escribe el script, valídalo con validate_script(save=true) y quedará registrado."
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _handle_run_script(
    router, sandbox: Sandbox, vault: VaultManager | None, args: dict[str, Any], orch=None, job=None
) -> dict[str, Any]:
    """Ejecuta un script YA guardado por su id (sin reenviar el código: ahorra tokens)."""
    from atlas_ai.tools import script_registry

    script_id = args.get("script_id")
    if not script_id:
        return _error("[gateway] run_generated_script requiere 'script_id' (ver list_generated_scripts)")

    st = await _jbegin(orch, job, "Cargar script")
    entry = script_registry.find_script(script_id, Path(SCRIPTS_PATH), args.get("server"))
    if entry is None:
        await _jend(orch, job, st, "error", "no existe")
        return _error(
            f"[gateway] no existe el script '{script_id}'. Usa list_generated_scripts(query=...) "
            "para ver los disponibles; si falta, créalo con validate_script(save=true)."
        )
    code = Path(entry["path"]).read_text(encoding="utf-8")
    await _jend(orch, job, st, "success", f"{entry['origin']}:{entry['path']}")

    st = await _jbegin(orch, job, "Inspección AST")
    violations = ast_inspect(code)
    await _jend(orch, job, st, "error" if violations else "success", "; ".join(v.message for v in violations))
    if violations:
        return _error(f"[gateway] el script '{script_id}' no pasa la inspección de seguridad: "
                      + "; ".join(v.message for v in violations))

    server = entry["server"] if entry["server"] in ALLOWED_SERVERS else "executor"
    timeout = args.get("timeout") or sandbox.default_timeout
    if server == "qgis":
        st = await _jbegin(orch, job, "Ejecución PyQGIS")
        qres = await router.call_tool("execute_code", {"code": code})
        ok = not bool(getattr(qres, "isError", False))
        text = "\n".join(c.text for c in getattr(qres, "content", []) if getattr(c, "type", "") == "text")
        await _jend(orch, job, st, "success" if ok else "error")
        payload: dict[str, Any] = {"success": ok, "output": text}
    else:
        st = await _jbegin(orch, job, "Sandbox")
        result = await sandbox.run_python(
            code, script_id=script_id, args=args.get("args") or [], timeout=timeout,
            env_extra=args.get("env"),
        )
        ok = bool(result.success)
        await _jend(orch, job, st, "success" if ok else "error",
                    "" if ok else (result.error or (result.stderr or "")[-200:]))
        payload = result.to_dict()
        if result.workdir:
            sandbox.clean_session_dir(Path(result.workdir))
            payload["workdir"] = "(sandbox limpio)"
    with contextlib.suppress(Exception):
        script_registry.record_run(script_id, server, success=ok)
    with contextlib.suppress(Exception):
        if vault is not None and hasattr(vault, "script_used"):
            vault.script_used(script_id)  # el nodo del script late en el cerebro
    payload["reused_script"] = {"script_id": script_id, "origin": entry["origin"]}
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _handle_learning_stats(args: dict[str, Any]) -> dict[str, Any]:
    from atlas_ai.tools.script_registry import learning_stats

    return {"isError": False, "content": [{"type": "text", "text": json.dumps(learning_stats(), indent=2, ensure_ascii=False)}]}


async def _handle_generate_job_report(orch, args: dict[str, Any], vault=None) -> dict[str, Any]:
    """Reporte automático de un job ya registrado (sin que el LLM redacte nada)."""
    from atlas_ai.reporting.job_report import export_job_report, find_job

    job = find_job(args.get("job_id"))
    if job is None:
        return _error(
            f"[gateway] generate_job_report: no hay job '{args.get('job_id') or 'latest'}' registrado "
            "(ver `atlas-ai gateway status`)"
        )
    try:
        path = await export_job_report(
            job, formato=args.get("formato", "pdf"), template=args.get("template", "default")
        )
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] generate_job_report falló: {exc}")
    with contextlib.suppress(Exception):
        if vault is not None and hasattr(vault, "record_report"):
            vault.record_report(f"Reporte: {job['name']}", str(path), job_node=job.get("memory_note"))
    return {
        "isError": False,
        "output_files": [str(path)],
        "content": [{"type": "text", "text": json.dumps(
            {"path": str(path), "filename": path.name, "job": job["name"], "job_id": job["id"]},
            ensure_ascii=False,
        )}],
    }


async def _handle_list_scripts(args: dict[str, Any]) -> dict[str, Any]:
    """Catálogo de scripts reutilizables (runtime + cerebros) con su contrato, para el
    check-first: el LLM decide si reutilizar sin abrir cada archivo. Con ``query``
    filtra y ordena por coincidencia. Reutilizar = run_generated_script(script_id)."""
    from atlas_ai.tools import script_registry

    server = args.get("server")
    words = [w for w in str(args.get("query") or "").lower().split() if w]
    listing: dict[str, list[dict[str, Any]]] = {}
    rows: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for e in script_registry.iter_scripts(Path(SCRIPTS_PATH), server=server):
        c = e["contract"]
        entry = {
            "script_id": e["script_id"],
            "origin": e["origin"],
            "description": c.get("DESCRIPTION", ""),
            "inputs": c.get("INPUTS", ""),
            "outputs": c.get("OUTPUTS", ""),
            "dependencies": c.get("DEPENDENCIES", ""),
        }
        score = 0
        if words:
            haystack = " ".join([e["script_id"], *[str(v) for v in entry.values()]]).lower()
            score = sum(haystack.count(w) for w in words)
            if score == 0:
                continue
        rows.setdefault(e["server"], []).append((score, entry))
    for srv in sorted(rows):
        items = sorted(rows[srv], key=lambda r: -r[0])
        listing[srv] = [it for _, it in items]
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(listing, indent=2, ensure_ascii=False)}]}


async def _handle_list_components(args: dict[str, Any]) -> dict[str, Any]:
    from atlas_ai.gateway.discovery import discover_components

    tipo = args.get("tipo") or "todos"
    origen = args.get("origen") or "todos"
    inventario = discover_components()

    def _filtrar(componentes: dict) -> dict:
        if origen == "todos":
            return componentes
        return {
            name: meta
            for name, meta in componentes.items()
            if meta.get("origen") == origen
        }

    payload = {}
    if tipo in ("mcps", "todos"):
        payload["mcps"] = _filtrar(inventario.get("mcps", {}))
    if tipo in ("skills", "todos"):
        payload["skills"] = _filtrar(inventario.get("skills", {}))
    payload["_nota"] = (
        "origen 'builtin' = de fábrica (atlas_ai/builtin_mcps|builtin_skills); "
        "origen 'user' = perfil del usuario (~/.atlasai/mcps|skills). "
        "Protocolo check-first: reutiliza lo existente antes de crear."
    )
    return {
        "isError": False,
        "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}],
    }


async def _handle_ensure_vault(vault: VaultManager, args: dict[str, Any]) -> dict[str, Any]:
    report = vault.ensure_structure()
    return {
        "isError": False,
        "content": [{"type": "text", "text": json.dumps(report, indent=2, ensure_ascii=False)}],
    }


async def _handle_log_execution(vault: VaultManager, args: dict[str, Any]) -> dict[str, Any]:
    try:
        note = vault.log_execution(
            task=args["task"],
            status=args.get("status", "ok"),
            summary=args["summary"],
            sources=args.get("sources"),
            params=args.get("params"),
            script=args.get("script"),
            duration_seconds=args.get("duration_seconds"),
            tags=args.get("tags"),
            memory_note=args.get("memory_note"),
        )
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] log_execution falló: {exc}")
    return {
        "isError": False,
        "content": [
            {
                "type": "text",
                "text": (
                    "Ejecución registrada (REGLA 3.1 - lineage).\n"
                    f"Nota: {note}\n"
                    "Memoria persistida para próximas sesiones."
                    if args.get("memory_note")
                    else f"Nota: {note}"
                ),
            }
        ],
    }


async def _handle_ingest_document(vault: VaultManager, args: dict[str, Any]) -> dict[str, Any]:
    from atlas_ai.tools.ingest import IngestError, ingest_file

    try:
        report = await asyncio.to_thread(
            ingest_file,
            args["file_path"],
            destino=args.get("destino", "auto"),
            name=args.get("doc_name"),
            vault=vault,
        )
    except IngestError as exc:
        return _error(f"[gateway] ingest_document falló: {exc}")
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] ingest_document falló: {exc}")
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(report, indent=2, ensure_ascii=False)}]}


async def _handle_read_memory(vault, args: dict[str, Any]) -> dict[str, Any]:
    """Lo último que Atlas aprendió (lecciones, ejecuciones, scripts) desde el cerebro."""
    result = vault.read_recent(int(args.get("limit", 10)))
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(result, indent=2, ensure_ascii=False)}]}


async def _handle_gateway_health(router, args: dict[str, Any]) -> dict[str, Any]:
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(router.health(), indent=2, ensure_ascii=False)}]}


async def _handle_generate_report(args: dict[str, Any], orch=None, job=None, vault=None) -> dict[str, Any]:
    from atlas_ai.paths import reports_dir
    from atlas_ai.reporting import ReportBuilder, ReportingDependencyError, ReportTemplateError

    title = args.get("title")
    sections = args.get("sections")
    if not title or not sections:
        return _error("[gateway] generate_report requiere 'title' y 'sections'")

    output_format = args.get("output_format", "pdf")
    template = args.get("template", "default")
    st_build = await _jbegin(orch, job, "Armar secciones")
    try:
        builder = ReportBuilder(title, template=template)
    except ReportTemplateError as exc:
        await _jend(orch, job, st_build, "error", str(exc))
        return _error(f"[gateway] {exc}")

    for i, block in enumerate(sections):
        try:
            if "heading" in block:
                builder.add_section(block["heading"], block.get("body", ""))
            elif "map" in block:
                builder.add_map(block["map"], block.get("title", ""))
            elif "table" in block:
                builder.add_table(block["table"], block.get("headers"))
            elif "chart" in block:
                chart = block["chart"]
                builder.add_chart(chart.get("type", "bar"), chart.get("data", {}))
            elif "lineage" in block:
                lin = block["lineage"]
                builder.add_lineage(
                    sources=lin.get("sources"),
                    params=lin.get("params"),
                    script=lin.get("script"),
                    duration_seconds=lin.get("duration_seconds"),
                )
            else:
                await _jend(orch, job, st_build, "error", f"sections[{i}] tipo desconocido")
                return _error(f"[gateway] generate_report: sections[{i}] no reconoce ningún tipo de bloque válido")
        except Exception as exc:  # noqa: BLE001
            await _jend(orch, job, st_build, "error", f"sections[{i}]: {exc}")
            return _error(f"[gateway] generate_report: sections[{i}] inválida: {exc}")
    await _jend(orch, job, st_build, "success", f"{len(sections)} bloque(s)")

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    slug = "".join(c if c.isalnum() else "_" for c in title.lower())[:48].strip("_") or "reporte"
    dest = reports_dir() / f"{stamp}_{slug}"
    st_export = await _jbegin(orch, job, f"Exportar {output_format.upper()}")
    try:
        if output_format == "html":
            path = await builder.export_html(dest)
        else:
            path = await builder.export_pdf(dest)
    except ReportingDependencyError as exc:
        await _jend(orch, job, st_export, "error", str(exc))
        return _error(f"[gateway] {exc}")
    except Exception as exc:  # noqa: BLE001
        await _jend(orch, job, st_export, "error", str(exc))
        return _error(f"[gateway] generate_report falló: {exc}")
    await _jend(orch, job, st_export, "success", path.name)
    with contextlib.suppress(Exception):
        if vault is not None and hasattr(vault, "record_report"):
            vault.record_report(title, str(path))

    return {
        "isError": False,
        "output_files": [str(path)],
        "content": [{
            "type": "text",
            "text": json.dumps({"path": str(path), "format": output_format, "filename": path.name}, ensure_ascii=False),
        }],
    }


async def _handle_memory_search(args: dict[str, Any]) -> dict[str, Any]:
    from atlas_ai.brain.hooks import search_memory_sync

    try:
        results = await asyncio.to_thread(
            search_memory_sync, args["query"], args.get("sources"), int(args.get("limit", 10))
        )
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] search_memory falló: {exc}")
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(results, indent=2, ensure_ascii=False)}]}


def _brain_layers(choice: str) -> tuple[str, ...]:
    return {"base": ("base",), "learning": ("learning",)}.get(choice, ("learning", "base"))


async def _handle_brain_search(args: dict[str, Any]) -> dict[str, Any]:
    from atlas_ai.brain import get_brain

    try:
        results = get_brain().search(
            args["query"], layers=_brain_layers(args.get("brain", "ambos")), limit=int(args.get("limit", 10))
        )
        if args.get("brain", "ambos") == "ambos":  # notas externas conectadas por el usuario (opcional)
            from atlas_ai.brain.external import search_external

            results = sorted([*results, *search_external(args["query"], limit=5)], key=lambda n: -n["score"])
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] buscar_en_cerebro falló: {exc}")
    payload = {
        "resultados": [
            {"id": n["id"], "tipo": n["type"], "capa": n["layer"], "titulo": n["title"],
             "extracto": (n.get("summary") or n.get("body", ""))[:200], "score": n["score"]}
            for n in results
        ],
        "_nota": (
            "EFICIENCIA DE CONTEXTO: esto devuelve solo títulos y extractos. "
            "Usa leer_nota_cerebro con el `id` SOLO para el/los nodo(s) estrictamente relevante(s)."
        ),
    }
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _handle_brain_read(args: dict[str, Any]) -> dict[str, Any]:
    from atlas_ai.brain import get_brain

    brain = get_brain()
    key = str(args["nota"])
    layers = _brain_layers(args.get("brain", "ambos"))
    if key.startswith("external:"):
        from atlas_ai.brain.external import read_external

        ext = read_external(key)
        if ext is None:
            return _error(f"[gateway] leer_nota_cerebro: la nota externa '{key}' no está en una carpeta conectada")
        return {"isError": False, "content": [{"type": "text", "text": json.dumps({**ext, "enlaces": []}, indent=2, ensure_ascii=False)}]}
    node = None
    for layer in layers:
        node = brain.layer(layer).get_node(key)
        if node:
            break
    if node is None:  # también acepta el título
        hits = brain.search(key, layers=layers, limit=1)
        node = hits[0] if hits else None
    if node is None:
        return _error(f"[gateway] leer_nota_cerebro: no existe el nodo '{key}' (usa buscar_en_cerebro)")
    links = [
        {"rel": e["rel"], "con": e["dst"] if e["src"] == node["id"] else e["src"]}
        for layer in layers
        for e in brain.layer(layer).edges() if node["id"] in (e["src"], e["dst"])
    ]
    payload = {k: node.get(k) for k in ("id", "type", "layer", "title", "summary", "body", "tags", "uses", "updated")}
    payload["enlaces"] = links[:40]
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _handle_brain_list(args: dict[str, Any]) -> dict[str, Any]:
    from atlas_ai.brain import get_brain

    brain = get_brain()
    payload: dict[str, Any] = {}
    for layer in _brain_layers(args.get("brain", "ambos")):
        st = brain.layer(layer).stats()
        recent = sorted(brain.layer(layer).nodes(), key=lambda n: -int(n["seq"]))[:15]
        payload[layer] = {"nodos": st["nodes"], "aristas": st["edges"], "por_tipo": st["by_type"],
                          "recientes": [n["id"] for n in recent]}
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


def _rows_to_serializable(res: dict[str, Any]) -> dict[str, Any]:
    return {
        "columns": res.get("columns", []),
        "rows": [[str(c) if not isinstance(c, (str, int, float, bool, type(None))) else c
                  for c in row] for row in res.get("rows", [])],
        "truncated": res.get("truncated", False),
    }


async def _handle_spatial_dbs(args: dict[str, Any]) -> dict[str, Any]:
    detail = bool(args.get("detail", True))
    dbs = spatial.registered_dbs()
    payload: dict[str, Any] = {
        "spatialite_dll": spatial.spatialite_enabled(),
        "bases_de_datos": {},
    }
    for name, entry in sorted(dbs.items()):
        p = Path(entry["path"])
        info: dict[str, Any] = {"path": str(p), "existe": p.is_file()}
        if detail and p.is_file():
            with contextlib.suppress(Exception):
                info["tablas"] = await spatial.list_tables(str(p))
            with contextlib.suppress(Exception):
                info["capas"] = await spatial.list_layers(str(p))
        payload["bases_de_datos"][name] = info

    for ws_name, ws in sorted(workspace.list_workspaces().items()):
        try:
            catalog = workspace.get_catalog(ws_name)
        except Exception:  # noqa: BLE001
            continue
        for f in catalog["catalog"].get("bases_datos_espaciales", []):
            full = str(Path(ws["path"]) / f["path"])
            name = f"{ws_name}:{Path(f['path']).stem}"
            payload["bases_de_datos"][name] = {
                "path": full,
                "existe": Path(full).is_file(),
                "workspace": ws_name,
            }
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _handle_spatial_db_schema(args: dict[str, Any]) -> dict[str, Any]:
    try:
        db_path = spatial.resolve_db_path(args["db"])
    except ValueError as exc:
        return _error(f"[gateway] {exc}")
    try:
        table = args.get("table")
        if table:
            payload = {
                "db": args["db"],
                "tabla": table,
                "esquema": await spatial.table_schema(db_path, table),
            }
        else:
            payload = {
                "db": args["db"],
                "tablas": await spatial.list_tables(db_path),
                "capas_vectoriales": await spatial.list_layers(db_path),
            }
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] spatial_db_schema fallo: {exc}")
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _handle_spatial_db_query(args: dict[str, Any]) -> dict[str, Any]:
    try:
        db_path = spatial.resolve_db_path(args["db"])
    except ValueError as exc:
        return _error(f"[gateway] {exc}")
    try:
        res = await spatial.query(
            db_path,
            args["sql"].replace("\n", " ").strip(),
            tuple(args.get("params") or []),
            is_select=True,
            limit=args.get("limit", 20),
            attach=args.get("attach") or None,
        )
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] spatial_db_query fallo: {exc}")
    payload = _rows_to_serializable(res)
    payload["db"] = args["db"]
    payload["spatialite_disponible"] = spatial.spatialite_enabled()
    if not spatial.spatialite_enabled() and (
        "ST_" in args["sql"].upper()
    ):
        payload["aviso"] = "mod_spatialite no encontrado; ejecuta 'atlas-ai install spatialite' o define MOD_SPATIALITE."
    return {
        "isError": False,
        "content": [
            {"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}
        ],
    }


async def _handle_spatial_db_create_index(args: dict[str, Any]) -> dict[str, Any]:
    try:
        db_path = spatial.resolve_db_path(args["db"])
    except ValueError as exc:
        return _error(f"[gateway] {exc}")
    try:
        if args.get("spatial"):
            payload = await spatial.create_spatial_index(db_path, args["table"], args["column"])
        else:
            payload = await spatial.create_index(db_path, args["table"], args["column"])
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] spatial_db_create_index fallo: {exc}")
    payload["db"] = args["db"]
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _handle_spatial_db_extent(args: dict[str, Any]) -> dict[str, Any]:
    try:
        db_path = spatial.resolve_db_path(args["db"])
    except ValueError as exc:
        return _error(f"[gateway] {exc}")
    try:
        payload = await spatial.layer_extent(db_path, args["table"], args.get("geom_column", "geom"))
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] spatial_db_extent fallo: {exc}")
    payload["db"] = args["db"]
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _handle_postgis_list(args: dict[str, Any]) -> dict[str, Any]:
    conns = postgis.registered_conns()
    if not conns:
        return {
            "isError": False,
            "content": [{
                "type": "text",
                "text": (
                    "No hay conexiones PostGIS registradas. Configúralas con "
                    "'atlas-ai add-postgis <nombre> --host ... --user ... --password ... --db ...' "
                    "o en la Web UI ('atlas-ai ui')."
                ),
            }],
        }
    return {
        "isError": False,
        "content": [{"type": "text", "text": postgis.conns_to_json(conns)}],
    }


async def _handle_postgis_schema(args: dict[str, Any]) -> dict[str, Any]:
    conn = args["conn"]
    schema = args.get("schema", "public")
    try:
        table = args.get("table")
        if table:
            payload = {
                "conn": conn,
                "schema": schema,
                "tabla": table,
                "esquema": await postgis.table_schema(conn, table, schema),
            }
        else:
            payload = {
                "conn": conn,
                "schema": schema,
                "tablas": await postgis.list_tables(conn, schema),
                "capas_vectoriales": await postgis.list_layers(conn, schema),
            }
    except (KeyError, ValueError) as exc:
        return _error(f"[gateway] {exc}")
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] postgis_conn_schema fallo: {exc}")
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _handle_postgis_query(args: dict[str, Any]) -> dict[str, Any]:
    conn = args["conn"]
    try:
        res = await postgis.query(
            conn,
            args["sql"].replace("\n", " ").strip(),
            tuple(args.get("params") or []),
            limit=args.get("limit", 20),
        )
    except (KeyError, ValueError) as exc:
        return _error(f"[gateway] {exc}")
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] postgis_conn_query fallo: {exc}")
    payload = _rows_to_serializable(res)
    payload["conn"] = conn
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _handle_workspace_list(args: dict[str, Any]) -> dict[str, Any]:
    workspaces = workspace.list_workspaces()
    actives = workspace.active_workspaces()
    focus = workspace.focus_workspace()
    # Aislamiento por cliente: si este proceso define ATLAS_WORKSPACE, el LLM
    # SOLO ve ese workspace (no puede tocar los demás ni gastar tokens).
    isolated = bool((os.environ.get("ATLAS_WORKSPACE") or "").strip())
    shown = {k: v for k, v in workspaces.items() if (k == focus if isolated else True)}
    payload: dict[str, Any] = {
        "workspaces_activos": actives,
        "foco": focus,
        "aislamiento": isolated,
        "workspaces": {},
    }
    for name, ws in sorted(shown.items()):
        counts = {k: v for k, v in ws.get("counts", {}).items() if v}
        payload["workspaces"][name] = {
            "path": ws["path"],
            "scanned_at": ws.get("scanned_at", ""),
            "catalogo": counts,
            "activo": bool(ws.get("active", False)) or name in actives,
        }
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _handle_workspace_catalog(args: dict[str, Any]) -> dict[str, Any]:
    # Sin 'workspace' explícito se usa el FOCO de este proceso (ATLAS_WORKSPACE
    # o el primer workspace activo): el LLM no gasta tokens en otros proyectos.
    name = (args.get("workspace") or "").strip() or workspace.focus_workspace()
    if not name:
        actives = workspace.active_workspaces()
        hint = ", ".join(actives) if actives else "(activa uno en la UI Workspaces o define ATLAS_WORKSPACE)"
        return _error(f"[gateway] sin workspace: indica 'workspace' o usa un activo: {hint}")
    try:
        data = workspace.get_catalog(name)
    except (KeyError, FileNotFoundError) as exc:
        return _error(f"[gateway] {exc}")
    category = args.get("category")
    max_files = args.get("max_files", 200)
    root = Path(data["path"])
    catalog: dict[str, Any] = {}
    for cat in workspace.CATEGORY_ORDER:
        files = data["catalog"].get(cat, [])
        if category and cat != category:
            continue
        total = len(files)
        shown = [
            {"ruta": str(root / f["path"]), "rel": f["path"], "size": f["size"]}
            for f in files[:max_files]
        ]
        catalog[cat] = {"total": total, "archivos": shown}
    return {"isError": False, "content": [{"type": "text", "text": json.dumps({"workspace": name, "path": str(root), "catalogo": catalog}, indent=2, ensure_ascii=False)}]}


async def _handle_workspace_refresh(args: dict[str, Any]) -> dict[str, Any]:
    try:
        rep = workspace.refresh_workspace(args["workspace"])
    except KeyError as exc:
        return _error(f"[gateway] {exc}")
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(rep, indent=2, ensure_ascii=False)}]}


async def _handle_atlas_reload(reload) -> dict[str, Any]:
    if reload is None:
        return _error("[gateway] atlas_reload no disponible en este contexto")
    try:
        report = await reload()
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] atlas_reload falló: {exc}")
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(report, indent=2, ensure_ascii=False)}]}


async def _handle_atlas_paths(args: dict[str, Any]) -> dict[str, Any]:
    from atlas_ai.paths import (
        atlas_config_path,
        brain_learning_dir,
        generated_scripts_dir,
        logs_dir,
        repo_root,
        user_home,
        user_skills_dir,
        workspace_dir,
    )
    from atlas_ai.brain import base_root, learning_root
    from atlas_ai.gateway.config import GRAPHIFY_OUT_PATH
    from atlas_ai.tools.knowledge import brain_base_dir, get_mode, writable_brain

    profile = user_home()
    base = brain_base_dir()
    learning = brain_learning_dir()
    payload = {
        "modo": get_mode(),
        "cerebro_escritura": writable_brain(),
        "paths": {
            "repo": str(repo_root()),
            "perfil": str(profile),
            "config": str(atlas_config_path()),
            "brain_graph_aprendizaje": str(learning_root()),
            "brain_graph_base": str(base_root()),
            "generated_scripts": str(generated_scripts_dir()),
            "logs": str(logs_dir()),
            "workspace": str(workspace_dir()),
            "skills": str(user_skills_dir()),
            "brain_base": str(base),
            "brain_base_scripts": str(base / "scripts"),
            "brain_learning": str(learning),
            "brain_learning_scripts": str(learning / "scripts"),
            "graphify_out": str(GRAPHIFY_OUT_PATH),
            "binarios": str(spatial.binarios_dir()),
            "mod_spatialite": spatial._ext_path() or "",
        },
        "_nota": (
            "GUARDAR EN EL CEREBRO DE ATLAS (opciones recomendadas): "
            "(1) Para registrar una ejecucion/leccion usa la tool 'log_execution' "
            "(crea nodos en el grafo del cerebro: job, leccion, error). "
            "(2) Para persistir un script validado usa 'validate_script' con save=true "
            "(guarda en generated_scripts y lo enlaza en el cerebro). "
            "(3) NO escribas archivos en las rutas del cerebro: el grafo se alimenta solo por estas tools."
        ),
    }
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


# ---------------------------------------------------------------------------
# Registro
# ---------------------------------------------------------------------------

def build_local_tools(
    router, sandbox: Sandbox, vault: VaultManager, logger: Any, reload=None, orchestrator=None
) -> list[tuple[Tool, Any]]:
    """Devuelve las herramientas locales listas para router.register_local().

    ``reload`` es una corrutina opcional (gateway.reload) que re-sincroniza los
    backends MCP en caliente para la tool ``atlas_reload``.
    """
    return [
        (
            Tool(
                name="validate_script",
                description=(
                    "Valida código Python en un sandbox aislado (Fase 2). Captura stdout/stderr, "
                    "aplica timeout y devuelve el feedback (exit_code/error) para el bucle de "
                    "autocorrección. Con save=true y exit_code==0, persiste el script en "
                    "generated_scripts/<server>/, crea su ficha en AtlasAI/Scripts/ y registra "
                    "la ejecución en AtlasAI/Logs/."
                ),
                inputSchema=VALIDATE_SCRIPT_SCHEMA,
            ),
            lambda args: _tracked(
                orchestrator,
                f"validar_script:{args.get('script_id', '?')}",
                lambda job: _handle_validate_script(router, sandbox, vault, args, orchestrator, job),
                report=bool(args.get("report")) and bool(args.get("save")),
                params={"server": args.get("server", "executor"), "save": bool(args.get("save"))},
            ),
        ),
        (
            Tool(
                name="list_generated_scripts",
                description=(
                    "Catálogo de scripts ya persistidos (check-first): id, descripción, entradas, "
                    "salidas y dependencias de cada uno. Pasa query='palabras clave' para filtrar "
                    "por tarea ANTES de escribir código nuevo; reutilizar es más barato que reprogramar."
                ),
                inputSchema=LIST_SCRIPTS_SCHEMA,
            ),
            lambda args: _handle_list_scripts(args),
        ),
        (
            Tool(
                name="list_components",
                description=(
                    "Descubrimiento híbrido (Fase 4): lista los MCPs y skills disponibles con "
                    "su origen ('builtin' de fábrica o 'user' del perfil ~/.atlasai). PRIMER PASO "
                    "del protocolo check-first: antes de crear algo, mira aquí qué tools/skills "
                    "ya existen para reutilizar."
                ),
                inputSchema=LIST_COMPONENTS_SCHEMA,
            ),
            lambda args: _handle_list_components(args),
        ),
        (
            Tool(
                name="ensure_vault_structure",
                description=(
                    "Crea automáticamente la estructura de la bóveda de Obsidian si no existe: "
                    "AtlasAI/Logs/, AtlasAI/Scripts/, AtlasAI/Memoria/ y AtlasAI/Docs/, con sus "
                    "notas índice. Idempotente (Fase 3)."
                ),
                inputSchema=ENSURE_VAULT_SCHEMA,
            ),
            lambda args: _handle_ensure_vault(vault, args),
        ),
        (
            Tool(
                name="log_execution",
                description=(
                    "Registra un resumen indexado de una tarea completada en AtlasAI/Logs/ "
                    "(lineage REGLA 3.1): fuentes, parámetros, script exacto y métricas. "
                    "Con memory_note, guarda la lección en AtlasAI/Memoria/ para recordar "
                    "contexto entre sesiones. LLÁMALA SIEMPRE tras completar una tarea."
                ),
                inputSchema=LOG_EXECUTION_SCHEMA,
            ),
            lambda args: _handle_log_execution(vault, args),
        ),
        (
            Tool(
                name="ingest_document",
                description=(
                    "Ingiere un documento (PDF, DOCX, XLSX, ...) en la bóveda: lo convierte a "
                    "Markdown localmente (MarkItDown, sin tokens de LLM). Clasifica solo: normas/"
                    "teoría -> notas por sección en Docs del cerebro (según el modo dev/prod); "
                    "procedimiento ejecutable -> skill en ~/.atlasai/skills/. NOTA: subir el "
                    "archivo desde la WebUI o `atlas-ai ingest` ya hace esto sin gastar tokens."
                ),
                inputSchema=INGEST_DOCUMENT_SCHEMA,
            ),
            lambda args: _handle_ingest_document(vault, args),
        ),
        (
            Tool(
                name="read_memory",
                description=(
                    "Devuelve la memoria del agente entre sesiones: últimas entradas de "
                    "AtlasAI/Memoria/, AtlasAI/Logs/ y fichas de AtlasAI/Scripts/."
                ),
                inputSchema=READ_MEMORY_SCHEMA,
            ),
            lambda args: _handle_read_memory(vault, args),
        ),
        (
            Tool(
                name="gateway_health",
                description=(
                    "Salud del gateway (Fase 7): estado por backend (up/down/degraded), nº de "
                    "llamadas, tasa de error, latencia media y estado del circuit breaker. "
                    "Úsala para diagnosticar 'algo no responde' antes de asumir que es un bug tuyo."
                ),
                inputSchema=GATEWAY_HEALTH_SCHEMA,
            ),
            lambda args: _handle_gateway_health(router, args),
        ),
        (
            Tool(
                name="generate_report",
                description=(
                    "Genera un reporte PDF/HTML ejecutivo (Fase 3) con secciones de texto, mapas "
                    "(GeoJSON), tablas, gráficos y linaje de datos, listo para entregar al usuario. "
                    "En PDF los mapas/gráficos se resumen en texto/tabla (usa output_format='html' "
                    "para mapa/gráfico interactivo real). Guarda el archivo en ~/.atlasai/reports/ "
                    "y devuelve su ruta."
                ),
                inputSchema=GENERATE_REPORT_SCHEMA,
            ),
            lambda args: _tracked(
                orchestrator,
                f"reporte:{args.get('title', '?')[:40]}",
                lambda job: _handle_generate_report(args, orchestrator, job, vault),
                lineage=True,
                params={"formato": args.get("output_format", "pdf"), "plantilla": args.get("template", "default")},
            ),
        ),
        (
            Tool(
                name="run_generated_script",
                description=(
                    "REUTILIZA un script ya validado por su id, SIN reenviar el código (ahorra tokens): "
                    "se carga de generated_scripts o de los cerebros (aprendizaje/base), pasa la inspección "
                    "de seguridad y corre en el sandbox. Encuentra el id con list_generated_scripts(query=...)."
                ),
                inputSchema=RUN_SCRIPT_SCHEMA,
            ),
            lambda args: _tracked(
                orchestrator,
                f"reusar_script:{args.get('script_id', '?')}",
                lambda job: _handle_run_script(router, sandbox, vault, args, orchestrator, job),
            ),
        ),
        (
            Tool(
                name="learning_stats",
                description="Métrica del ciclo de aprendizaje: scripts creados, reutilizados y % de reutilización.",
                inputSchema={"type": "object", "properties": {}},
            ),
            lambda args: _handle_learning_stats(args),
        ),
        (
            Tool(
                name="find_tool_for_task",
                description=(
                    "PRIMER PASO antes de programar: dado una tarea GIS/teledetección en lenguaje natural "
                    "devuelve la tool MCP que ya la resuelve (con el algoritmo/parámetro a usar). Ej. "
                    "'calcular NDVI' -> remote_sensing.compute_spectral_index; 'buffer' -> qgis.run_processing "
                    "(native:buffer). Si status='gap' aún no existe herramienta y sí conviene programarla."
                ),
                inputSchema=FIND_TOOL_SCHEMA,
            ),
            lambda args: _handle_find_tool(args),
        ),
        (
            Tool(
                name="generate_job_report",
                description=(
                    "Reporte profesional AUTOMÁTICO de un trabajo ya ejecutado (F3): el sistema arma "
                    "resumen, pasos, productos (imágenes/mapas/tablas) y linaje desde el registro; tú "
                    "NO redactas nada (ahorra tokens). Úsala al terminar un análisis: job_id o 'latest'. "
                    "Devuelve la ruta del PDF/HTML en ~/.atlasai/reports/."
                ),
                inputSchema=GENERATE_JOB_REPORT_SCHEMA,
            ),
            lambda args: _handle_generate_job_report(orchestrator, args, vault),
        ),
        (
            Tool(
                name="search_memory",
                description=(
                    "Búsqueda léxica RANKEADA por relevancia, multi-fuente, sobre AtlasAI/Scripts, "
                    "AtlasAI/Logs, AtlasAI/Memoria, AtlasAI/Docs y el cerebro de aprendizaje a la vez, "
                    "con snippet de contexto por resultado. Úsala cuando 'buscar_en_cerebro' (solo "
                    "memoria/aprendizaje) o 'read_memory' (solo los últimos N, sin relevancia) no "
                    "basten, p. ej. para encontrar en qué log/script se tocó algo concreto."
                ),
                inputSchema=MEMORY_SEARCH_SCHEMA,
            ),
            lambda args: _handle_memory_search(args),
        ),
        (
            Tool(
                name="buscar_en_cerebro",
                description=(
                    "Busca notas por palabras clave en el cerebro de Atlas (base = conocimiento "
                    "del desarrollador, incrustado en el paquete en producción; learning = "
                    "aprendizaje del usuario). PRIMER PASO ante cualquier pregunta técnica: "
                    "devuelve SOLO títulos y extractos (eficiencia de contexto), no el contenido "
                    "completo. Luego usa leer_nota_cerebro solo para la(s) nota(s) relevante(s)."
                ),
                inputSchema=BRAIN_SEARCH_SCHEMA,
            ),
            lambda args: _handle_brain_search(args),
        ),
        (
            Tool(
                name="leer_nota_cerebro",
                description=(
                    "Lee el contenido COMPLETO de una nota concreta del cerebro (base o learning). "
                    "ÚSALA SOLO después de buscar_en_cerebro y solo para la(s) nota(s) "
                    "estrictamente relevante(s): no cargues todo el conocimiento de golpe."
                ),
                inputSchema=BRAIN_READ_SCHEMA,
            ),
            lambda args: _handle_brain_read(args),
        ),
        (
            Tool(
                name="listar_notas_cerebro",
                description=(
                    "Lista los títulos de las notas disponibles en cada cerebro (base y learning) "
                    "sin contenido. Útil para orientarse cuando no se sabe qué nota buscar."
                ),
                inputSchema=BRAIN_LIST_SCHEMA,
            ),
            lambda args: _handle_brain_list(args),
        ),
        (
            Tool(
                name="spatial_db_list",
                description=(
                    "Lista las bases de datos espaciales registradas (atlas_config.json -> spatial_dbs) "
                    "con su ruta, existencia, tablas y capas vectoriales (columna geom + SRID). "
                    "Paso 1 para analizar una o varias BDs espaciales."
                ),
                inputSchema=SPATIAL_DB_LIST_SCHEMA,
            ),
            lambda args: _handle_spatial_dbs(args),
        ),
        (
            Tool(
                name="spatial_db_schema",
                description=(
                    "Inspecciona una BD espacial por NOMBRE registrado o RUTA directa: con 'table' "
                    "devuelve las columnas y tipos (PRAGMA table_info); sin 'table' devuelve todas "
                    "las tablas y sus capas vectoriales con SRID."
                ),
                inputSchema=SPATIAL_DB_SCHEMA_SCHEMA,
            ),
            lambda args: _handle_spatial_db_schema(args),
        ),
        (
            Tool(
                name="spatial_db_query",
                description=(
                    "Ejecuta una consulta de LECTURA sobre una BD espacial (SpatiaLite/GeoPackage)"
                    " por NOMBRE registrado o RUTA directa. Habilita funciones ST_* si "
                    "mod_spatialite está disponible. Para geometrías usa ST_AsGeoJSON(geom) o "
                    "ST_AsText(geom). Solo SELECT/WITH/PRAGMA (nunca escribe). El límite se aplica "
                    "en SQL (nunca trae la tabla entera a memoria): seguro para tablas grandes. Usa "
                    "'attach' para JOIN entre varias BDs registradas en una sola consulta."
                ),
                inputSchema=SPATIAL_DB_QUERY_SCHEMA,
            ),
            lambda args: _handle_spatial_db_query(args),
        ),
        (
            Tool(
                name="spatial_db_create_index",
                description=(
                    "Crea un índice sobre una tabla de una BD espacial (por NOMBRE registrado o RUTA). "
                    "spatial=false: índice B-Tree normal para WHERE/JOIN/ORDER BY (columnas "
                    "alfanuméricas). spatial=true: índice espacial R-Tree sobre una columna de "
                    "geometría -- IMPRESCINDIBLE antes de correr ST_Intersects/ST_Contains/etc. sobre "
                    "tablas de miles o millones de registros, si no ya existe. Operación segura "
                    "(IF NOT EXISTS, no toca datos, reversible con DROP INDEX)."
                ),
                inputSchema=SPATIAL_DB_CREATE_INDEX_SCHEMA,
            ),
            lambda args: _handle_spatial_db_create_index(args),
        ),
        (
            Tool(
                name="spatial_db_extent",
                description=(
                    "Calcula el bounding box (extent) de una capa de una BD espacial: WKT y "
                    "[minx, miny, maxx, maxy]. Útil para conocer el área de un dataset antes de "
                    "cruzarlo con otro, definir un zoom/mapa, o validar que una carga de datos cayó "
                    "en el lugar esperado."
                ),
                inputSchema=SPATIAL_DB_EXTENT_SCHEMA,
            ),
            lambda args: _handle_spatial_db_extent(args),
        ),
        (
            Tool(
                name="postgis_conn_list",
                description=(
                    "Lista las conexiones PostGIS registradas (atlas_config.json -> postgis_conns) "
                    "con host, puerto, usuario y base de datos (sin contraseñas). Si no hay ninguna, "
                    "indica cómo configurarlas: atlas-ai add-postgis o la Web UI."
                ),
                inputSchema=POSTGIS_LIST_SCHEMA,
            ),
            lambda args: _handle_postgis_list(args),
        ),
        (
            Tool(
                name="postgis_conn_schema",
                description=(
                    "Inspecciona una conexión PostGIS por NOMBRE registrado: con 'table' devuelve "
                    "las columnas y tipos; sin 'table' devuelve todas las tablas y las capas "
                    "vectoriales con SRID (geometry_columns)."
                ),
                inputSchema=POSTGIS_SCHEMA_SCHEMA,
            ),
            lambda args: _handle_postgis_schema(args),
        ),
        (
            Tool(
                name="postgis_conn_query",
                description=(
                    "Ejecuta una consulta de LECTURA (SELECT/WITH) sobre una conexión PostGIS "
                    "registrada por NOMBRE. Habilita funciones ST_* (ST_Intersects, ST_Buffer, "
                    "ST_AsGeoJSON). Solo SELECT/WITH (nunca escribe)."
                ),
                inputSchema=POSTGIS_QUERY_SCHEMA,
            ),
            lambda args: _handle_postgis_query(args),
        ),
        (
            Tool(
                name="atlas_reload",
                description=(
                    "Re-sincroniza los backends MCP del gateway SIN reiniciar Atlas: arranca "
                    "los MCPs nuevos (atlas-ai mcp add o carpetas en ~/.atlasai/mcps/), detiene "
                    "los deshabilitados y reconecta los que cambiaron de config/.env. ÚSALA tras "
                    "agregar un skill o MCP, o al editar atlas_config.json. Las skills y las BDs "
                    "espaciales/PostGIS/workspaces ya se releen en cada llamada (no requieren esto)."
                ),
                inputSchema=RELOAD_SCHEMA,
            ),
            lambda args: _handle_atlas_reload(reload),
        ),
        (
            Tool(
                name="atlas_get_paths",
                description=(
                    "Devuelve las rutas FISICAS en disco de AtlasAI: bóveda de Obsidian "
                    "(vault y sus subcarpetas Logs/Scripts/Memoria/Docs), perfil del usuario "
                    "(~/.atlasai), cerebros (BASE y APRENDIZAJE), generated_scripts, logs y "
                    "graphify_out. Incluye el modo y el cerebro de escritura según el modo "
                    "(development->base, production->learning). ÚSALA cuando necesites saber "
                    "DÓNDE guardar una nota, script o memoria en el cerebro de Atlas."
                ),
                inputSchema=ATLAS_PATHS_SCHEMA,
            ),
            lambda args: _handle_atlas_paths(args),
        ),
        (
            Tool(
                name="workspace_list",
                description=(
                    "Lista los workspaces (carpetas de proyecto) cargados con atlas-ai "
                    "add-workspace: ruta, fecha de escaneo, conteo por categoría "
                    "(BDs espaciales, vectores, rasters, proyectos QGIS, scripts, documentos) "
                    "y cuáles están ACTIVOS. Si este proceso define ATLAS_WORKSPACE "
                    "(aislamiento por cliente) SOLO verás ese workspace ('foco'). "
                    "PRIMER PASO para saber qué proyecto es TU foco."
                ),
                inputSchema=WORKSPACE_LIST_SCHEMA,
            ),
            lambda args: _handle_workspace_list(args),
        ),
        (
            Tool(
                name="workspace_catalog",
                description=(
                    "Devuelve el catálogo completo de un workspace (desde memoria en disco, sin "
                    "re-escanear): rutas ABSOLUTAS de cada archivo por categoría. Usa estas rutas "
                    "directamente en spatial_db_query, run_processing (QGIS) o validate_script. "
                    "Si omites 'workspace' usa TU FOCO (ATLAS_WORKSPACE o el primer activo). "
                    "Filtra con 'category' y acota con 'max_files' para no saturar el contexto."
                ),
                inputSchema=WORKSPACE_CATALOG_SCHEMA,
            ),
            lambda args: _handle_workspace_catalog(args),
        ),
        (
            Tool(
                name="workspace_refresh",
                description=(
                    "Re-escanea un workspace en disco y actualiza su catálogo (determinista, sin "
                    "LLM). Útil cuando se añaden o quitan archivos. El conteo también se refleja "
                    "en workspace_list y spatial_db_list."
                ),
                inputSchema=WORKSPACE_REFRESH_SCHEMA,
            ),
            lambda args: _handle_workspace_refresh(args),
        ),
    ]
