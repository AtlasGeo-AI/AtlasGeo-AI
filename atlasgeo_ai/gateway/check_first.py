# ==============================================================================
# SCRIPT_ID: gateway_check_first
# DESCRIPTION: Protocolo Check-First APLICADO por codigo (no solo pedido en el prompt):
#   las "salidas de emergencia" que permiten PROGRAMAR (run_qgis_code, run_arcpy_code, run_idl_code,
#   validate_script) se rechazan con un mensaje claro si en la ventana reciente nadie
#   consulto lo que ya existe (find_tool_for_task, list_skills/read_skill,
#   list_generated_scripts, search_*_tools, buscar_en_cerebro...). Consultar es barato;
#   asi el LLM nunca "se pone a programar" cuando ya hay una herramienta o skill.
# INPUTS: {"tool": "str", "ttl": "segundos (ATLASGEO_CHECK_FIRST_TTL, default 900)"}
# OUTPUTS: {"block_message": "str | None"}
# DEPENDENCIES: [stdlib]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import os
import time

from atlasgeo_ai.gateway import session as _session

# Herramientas que implican escribir/ejecutar codigo propio: ULTIMO recurso.
GATED_TOOLS = frozenset({"run_qgis_code", "run_idl_code", "validate_script", "gee_run_code", "run_metashape_code",
                         "run_arcpy_code"})

# Consultas de "que ya existe": al llamarlas se abre la ventana para programar.
DISCOVERY_TOOLS = frozenset({
    "find_tool_for_task", "list_skills", "read_skill", "list_generated_scripts",
    "search_geoprocessing_tools", "get_algorithm_details", "search_envi_tasks", "get_envi_task_details",
    "search_arcpy_tools", "list_arcpy_toolboxes", "buscar_en_cerebro", "search_memory", "list_components", "envi_check",
    "search_metashape_api", "get_metashape_api_details", "metashape_check",
    "gee_list_recipes", "gee_list_code_editor_scripts",
})

DEFAULT_TTL = 900.0   # 15 min (criterio practico: una tarea suele resolverse en esa ventana)

_PREFIX = "[ÚLTIMO RECURSO — consulta antes find_tool_for_task / list_skills / list_generated_scripts] "


def _enabled() -> bool:
    return os.getenv("ATLASGEO_CHECK_FIRST", "1").strip().lower() not in ("0", "false", "no", "off")


def _ttl() -> float:
    try:
        return max(30.0, float(os.getenv("ATLASGEO_CHECK_FIRST_TTL", DEFAULT_TTL)))
    except ValueError:
        return DEFAULT_TTL


class CheckFirst:
    """Estado de la ventana de consulta, POR SESION del daemon compartido: que
    una ventana consulte no abre la ventana de programacion de las demas. Fuera
    de una sesion (modo un-proceso, tests) se usa la clave unica "" ."""

    def __init__(self) -> None:
        self._last: dict[str, float] = {}

    @staticmethod
    def _key() -> str:
        sess = _session.current()
        return sess.id if sess is not None else ""

    @property
    def _last_discovery(self) -> float:
        return self._last.get(self._key(), 0.0)

    @_last_discovery.setter
    def _last_discovery(self, value: float) -> None:
        self._last[self._key()] = value

    def forget(self, session_id: str) -> None:
        """Libera el estado de una sesion cerrada."""
        self._last.pop(session_id, None)

    def note(self, tool: str) -> None:
        """Registra una consulta de lo existente (abre/renueva la ventana)."""
        if tool in DISCOVERY_TOOLS:
            self._last_discovery = time.monotonic()

    def block_message(self, tool: str) -> str | None:
        """Texto de rechazo si `tool` es una salida de programacion y no hubo consulta reciente; si no, None."""
        if tool not in GATED_TOOLS or not _enabled():
            return None
        from atlasgeo_ai.tools.recipe_runner import RUNNING

        if RUNNING.get():          # paso de una receta validada que lanzo el usuario: no es el LLM programando
            return None
        if self._last_discovery and (time.monotonic() - self._last_discovery) <= _ttl():
            return None
        if tool == "gee_run_code":
            return (
                "[CHECK-FIRST] Paso de consulta (no es un rechazo definitivo). Haz UNA consulta barata y VUELVE A LLAMAR "
                "gee_run_code de inmediato: find_tool_for_task(query='<la tarea>') o list_generated_scripts(query='gee ...') "
                "o gee_list_recipes / gee_list_code_editor_scripts (si ya hay una receta o un script del Code Editor, ejecutalo con gee_run_code(script_id=...) sin reescribirlo; para otro AOI/fechas/nubes/umbrales, gee_run_code(script_id=..., params={...}); edit=true solo para corregir un error del proceso). "
                "Si nada lo cubre, gee_run_code ES la herramienta correcta para umbrales (Otsu, dB), SAR, clasificacion, "
                "vectorizado (reduceToVectors) y areas: NO cambies a QGIS/ENVI por este bloqueo; todo el calculo y el "
                f"vectorizado se hacen en GEE y se descarga solo el resultado final. (Ventana abierta {int(_ttl() // 60)} min tras consultar.)"
            )
        return (
            f"[CHECK-FIRST] '{tool}' es el ÚLTIMO recurso: programar solo cuando NO exista una herramienta, skill o script "
            "que resuelva la tarea. Antes consulta (es barato) y usa lo que exista:\n"
            "  1) find_tool_for_task(query='<la tarea>') — ¿ya hay una tool?\n"
            "  2) list_skills / read_skill — ¿hay un procedimiento? (p. ej. gis-metodo-de-trabajo-geoespacial)\n"
            "  3) list_generated_scripts(query='<palabras clave>') y run_generated_script — ¿ya hay un script validado?\n"
            "  4) search_geoprocessing_tools / search_envi_tasks / search_arcpy_tools — algoritmos nativos del software.\n"
            "Si tras consultar no existe nada que sirva, vuelve a llamar a esta herramienta (la ventana queda abierta "
            f"{int(_ttl() // 60)} min) y registra el script con validate_script(save=true)."
        )

    @staticmethod
    def describe(tool_name: str, description: str) -> str:
        """Antepone el aviso de ultimo recurso a la descripcion de las herramientas de programacion."""
        if tool_name == "gee_run_code":      # herramienta legitima para umbrales/SAR/vectorizado: aviso corto, no disuasorio
            tag = "[Consulta antes find_tool_for_task / list_generated_scripts(query='gee'); luego llamala de nuevo] "
            return description if description.startswith(tag) else tag + (description or "")
        if tool_name in GATED_TOOLS and not description.startswith(_PREFIX):
            return _PREFIX + (description or "")
        return description
