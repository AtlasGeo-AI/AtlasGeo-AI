# ==============================================================================
# SCRIPT_ID: tools_gee_lib
# DESCRIPTION: Tools JavaScript de AtlasGeo-AI para Earth Engine, en el repositorio de tools del Code Editor, agrupadas
#   en carpetas de primer nivel (preproceso/nubes: mascara por sensor; escenas/buscar: escenas por nubes de la escena
#   o sobre el area; mosaicos/cobertura: mosaico de una fecha que completa el area, o mediana). Las de AtlasGeo viven
#   versionadas en builtin_mcps/gee/lib y se suben al repositorio de tools; las que el usuario agregue ahi tambien se
#   usan. Los scripts las importan con require y corren igual en AtlasGeo y en el Code Editor. Aqui se resuelven los
#   require de un script (las tools de AtlasGeo desde su version vigente, todo lo demas desde el repositorio).
# INPUTS: {"code": "str script JS", "repo": "str users/<usuario>/<repo de tools>"}
# OUTPUTS: {"dict": "{ruta de require: codigo del modulo}, tools disponibles y como importarlas"}
# DEPENDENCIES: [tools.gee_scripts_repo]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from atlasgeo_ai.tools import gee_scripts_repo

LIB_SOURCE = Path(__file__).resolve().parents[1] / "builtin_mcps" / "gee" / "lib"
MAX_MODULES = 20                            # require encadenados que se resuelven en una corrida
SENSORS_MODULE = "preproceso/nubes"
_COMMENT_BLOCK = re.compile(r"/\*.*?\*/", re.DOTALL)
_SENSOR = re.compile(r"^exports\.(\w+) = sensor\(", re.MULTILINE)
_REQUIRE = re.compile(r"""\brequire\(\s*['"]([^'"]+)['"]\s*\)""")


def modules() -> dict[str, str]:
    """{<grupo>/<tool>: codigo} de las tools que mantiene AtlasGeo."""
    return {p.relative_to(LIB_SOURCE).with_suffix("").as_posix(): p.read_text(encoding="utf-8")
            for p in sorted(LIB_SOURCE.rglob("*.js"))}


def sensors() -> list[str]:
    """Sensores que tiene preproceso/nubes (exports.<sensor> = sensor({...}))."""
    return _SENSOR.findall(modules().get(SENSORS_MODULE, ""))


def require_paths(repo: str, tools: list[str] | None = None) -> dict[str, str]:
    """{<grupo>/<tool>: ruta para require} de las tools (las de AtlasGeo o la lista `tools` del repositorio)."""
    return {key: f"{repo}:{key}" for key in (tools if tools is not None else modules())}


def required(code: str) -> list[str]:
    """Rutas que importa el codigo con require (sin contar los ejemplos en comentarios)."""
    code = _COMMENT_BLOCK.sub("", code or "")
    lines = [line for line in code.splitlines() if not line.lstrip().startswith("//")]
    return list(dict.fromkeys(_REQUIRE.findall("\n".join(lines))))


def _atlas_tool(path: str) -> str | None:
    """<grupo>/<tool> si `path` importa una tool de AtlasGeo del repositorio de tools configurado; una ruta igual en
    otro repositorio es codigo del usuario."""
    repo, _, rel = path.partition(":")
    key = rel.removesuffix(".js")
    return key if repo == gee_scripts_repo.tools_repo() and key in modules() else None


def uses_atlas_tools(code: str) -> bool:
    return any(_atlas_tool(path) for path in required(code))


def resolve(code: str, read_remote: Callable[[str, str], str | None]) -> tuple[dict[str, str], str | None]:
    """({ruta de require: codigo}, error) de todos los modulos que importa el script, tambien los encadenados. Una tool
    de AtlasGeo sale de su version vigente; cualquier otro modulo (tambien tools que agrego el usuario), del
    repositorio con `read_remote(repo, ruta)`."""
    lib = modules()
    found: dict[str, str] = {}
    pending = required(code)
    while pending:
        path = pending.pop(0)
        if path in found:
            continue
        if len(found) >= MAX_MODULES:
            return found, f"el script importa mas de {MAX_MODULES} modulos"
        repo, sep, rel = path.partition(":")
        if not sep or not repo.startswith("users/"):
            return found, f"require('{path}'): usa la forma 'users/<usuario>/<repo>:<ruta>' del Code Editor"
        key = _atlas_tool(path)
        source = lib[key] if key else read_remote(repo, rel)
        if source is None:
            return found, f"No encuentro el modulo '{path}' en el repositorio del Code Editor."
        found[path] = source
        pending += required(source)
    return found, None


def sync(ee: Any, repo: str = "", delete: tuple[str, ...] = ()) -> dict[str, Any]:
    """Sube (o actualiza) las tools de AtlasGeo al repositorio de tools en un commit; no toca nada si estan al dia.
    `delete`: rutas viejas a quitar en el mismo commit."""
    from atlasgeo_ai.tools import gee_brain

    repo = repo or gee_scripts_repo.tools_repo()
    out = gee_scripts_repo.push_files(ee, modules(), repo, "AtlasGeo-AI: tools", delete)
    if not out.get("error"):
        short = repo.rsplit("/", 1)[1]
        for key, code in modules().items():
            gee_scripts_repo.remember(lambda key=key, code=code: gee_brain.register(f"{short}/{key}", code, tool=True,
                                                                                     repo=repo))
        for old in delete:
            gee_scripts_repo.remember(lambda old=old: gee_brain.forget(f"{short}/{old}"))
    return out


def summary(repo: str, repo_tools: list[str] | None = None) -> dict[str, Any]:
    """Lo que el LLM necesita para importar las tools (gee_status). `repo_tools`: lo que hay en el repositorio de tools
    (incluidas las que agrego el usuario); sin el, solo las de AtlasGeo."""
    if not repo:
        return {"require": {}, "nota": gee_scripts_repo.USER_HINT}
    tools = sorted(set(modules()) | set(repo_tools or []))
    return {
        "repo": repo,
        "require": require_paths(repo, tools),
        "sensores": sensors(),
        "uso": ("var nubes = require(<require['preproceso/nubes']>), buscar = require(<require['escenas/buscar']>), "
                "cobertura = require(<require['mosaicos/cobertura']>); var s = nubes.sentinel2; var escenas = "
                "buscar.escenas(s, aoi, PARAMS.date_start, PARAMS.date_end, PARAMS.cloud_max); var img = "
                "cobertura.mosaico(escenas, s, aoi, {scale: PARAMS.scale}) (una fecha, relleno solo del mismo dia; "
                "{fechas_anteriores: true, max_dias, inicio} solo si el usuario lo pide) o cobertura.mediana; bandas "
                "blue, green, red, nir, swir, swir2 en reflectancia mas calidad (0 base, 1 mismo dia, 2 fecha "
                "anterior, 3 nube que se dejo) y fecha; propiedades fecha_base, cobertura_pct y composicion_pct. Las "
                "demas tools del repositorio se importan igual (lee su codigo con gee_list_code_editor_scripts)."),
    }
