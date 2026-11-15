# ==============================================================================
# SCRIPT_ID: views_cli_wizard
# DESCRIPTION: Asistente `atlasgeo init`: (1) escaneo por secciones (software GIS, clientes LLM, herramientas, nube,
#   piezas de AtlasGeo), (2) checklist de componentes, (3) datos opcionales que solo el usuario puede dar (cliente LLM,
#   PostGIS, Supabase, GEE; Enter = omitir y completar luego en la WebUI), (4) instalacion con progreso y
#   (5) resumen con los pendientes exactos. Los secretos se piden con entrada oculta y nunca se imprimen.
#   `--default` no pregunta nada.
# INPUTS: {"default": "bool (sin preguntas)"}
# OUTPUTS: {"stdout": "escaneo, progreso y resumen"}
# DEPENDENCIES: [tools.installer, tools.clients, tools.knowledge, tools.gee_auth, tools.supabase_mcp, views.cli.ux]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import os
import shutil
import sys
from dataclasses import dataclass, field
from typing import Any

from atlasgeo_ai.views.cli import ux

# clave, nombre, descripcion (el valor por defecto lo decide la deteccion)
COMPONENTS: list[tuple[str, str, str]] = [
    ("graphify", "Graphify", "grafo de conocimiento del código y los scripts"),
    ("spatialite", "SpatiaLite", "SQL espacial sobre SQLite / GeoPackage"),
    ("postgis", "PostGIS local", "PostgreSQL espacial (pide usuario y contraseña)"),
    ("qgis", "Plugin de QGIS", "puente en vivo con QGIS Desktop"),
    ("arcgis", "ArcGIS Pro", "intérprete arcpy + add-in del puente en vivo"),
    ("envi", "Extensión de ENVI", "puente en vivo: AtlasGeo trabaja en tu ventana de ENVI"),
    ("metashape", "Metashape", "registra metashape.exe para fotogrametría"),
    ("rustgis", "RustGIS", "registra rustgis-cli: el MCP trabaja en su ventana abierta"),
    ("supabase", "Supabase", "proyecto en la nube vía AtlasGeo (token + ID)"),
    ("gee", "Google Earth Engine", "procesamiento en la nube (proyecto + cuenta Google)"),
]
NAMES = {k: n for k, n, _d in COMPONENTS}
# con --default solo se instala lo que no necesita datos del usuario (y lo detectado en el equipo)
DEFAULT_SELECTION = ("graphify", "spatialite")
AUTO_IF_DETECTED = ("qgis", "arcgis", "envi", "metashape", "rustgis")

LATER = {
    "postgis": "atlasgeo install postgis   (o WebUI → Datos → Bases de datos)",
    "qgis": "atlasgeo install qgis       (luego actívalo en QGIS)",
    "arcgis": "atlasgeo install arcgis && atlasgeo arcgis install-addin",
    "envi": "cierra ENVI y ejecuta: atlasgeo envi install-extension   (o WebUI → Configuración)",
    "metashape": "instala Agisoft Metashape o define METASHAPE_EXE en ~/.atlasgeo/.env (ruta a metashape.exe)",
    "rustgis": "instala RustGIS y ejecuta: atlasgeo install rustgis   (opcional)",
    "supabase": "atlasgeo supabase connect --project-ref <ID>   (o WebUI → Supabase)",
    "gee": "atlasgeo gee login && atlasgeo gee project <ID>   (o WebUI → GEE)",
    "graphify": "atlasgeo install graphify",
    "spatialite": "atlasgeo install spatialite",
}


@dataclass
class Plan:
    selected: list[str] = field(default_factory=list)
    clients: list[str] = field(default_factory=list)
    pg_now: bool = False
    sb_ref: str = ""
    sb_token: str = ""
    gee_project: str = ""
    gee_login: bool = False
    gee_js: bool = False


@dataclass
class Result:
    rows: list[tuple[str, str, str]] = field(default_factory=list)
    pending: list[tuple[str, str]] = field(default_factory=list)

    def add(self, label: str, value: str, status: str = "ok") -> None:
        self.rows.append((label, value, status))

    def later(self, key: str, label: str = "") -> None:
        self.pending.append((label or key, LATER[key]))


# ------------------------------------------------------------------ 1. deteccion

def _find_metashape() -> str | None:
    from atlasgeo_ai.builtin_mcps.metashape.core import install

    exe = install.find_exe()
    return str(exe) if exe else None


def _metashape_bridge_installed() -> bool:
    from atlasgeo_ai.commands import metashape_cmd

    st = metashape_cmd.status()
    return bool(st.get("bridge_installed") and st.get("bridge_current"))


def _check(fn) -> tuple[str, str]:
    """(nivel, detalle) de una comprobacion de doctor; nunca lanza."""
    try:
        level, _label, detail = fn()[0]
        return level, str(detail)
    except Exception as exc:  # noqa: BLE001
        return "warn", f"no se pudo comprobar ({type(exc).__name__})"


def _safe(fn, default):
    try:
        return fn()
    except Exception:  # noqa: BLE001 - una deteccion rota no detiene el asistente
        return default


def scan() -> dict[str, Any]:
    """Todo lo que el equipo ya tiene, sin instalar ni escribir nada."""
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")           # avisos de librerias (pydantic, etc.) no son del usuario
        return _scan()


def _envi_extension_installed() -> bool:
    from atlasgeo_ai.commands import envi_cmd

    st = envi_cmd.status()
    return bool(st.get("extension_installed") and st.get("extension_current"))


def _scan() -> dict[str, Any]:
    from atlasgeo_ai.commands import arcgis_cmd, doctor_cmd
    from atlasgeo_ai.paths import user_home
    from atlasgeo_ai.tools import config_store, gee_auth, gee_runner
    from atlasgeo_ai.tools.clients import detect
    from atlasgeo_ai.tools.installer import (
        _detect_arcgis_pro,
        _detect_postgres,
        _detect_qgis_profile_dirs,
        _detect_rustgis,
        _find_spatialite_lib,
    )

    cfg = _safe(lambda: config_store.AtlasConfig().load(), {})
    qgis_lvl, qgis_txt = _check(doctor_cmd.check_qgis)
    envi_lvl, envi_txt = _check(doctor_cmd.check_envi)
    pdal_lvl, pdal_txt = _check(doctor_cmd.check_pdal)
    sb = cfg.get("supabase_mcp") or {}
    gee = _safe(gee_auth.status, {})
    return {
        "python": sys.version.split()[0],
        "uv": shutil.which("uv"),
        "git": shutil.which("git"),
        "graphify": shutil.which("graphify"),
        "clients": _safe(detect, {}),
        "postgres": _safe(_detect_postgres, {"instalado": False}),
        "qgis": qgis_lvl == "ok" or bool(_safe(_detect_qgis_profile_dirs, [])),
        "qgis_txt": qgis_txt,
        "arcgis": _safe(_detect_arcgis_pro, {"instalado": False}),
        "rustgis": _safe(_detect_rustgis, {"instalado": False}),
        "arcgis_addin": bool(_safe(arcgis_cmd._installed, None)),
        "envi": envi_lvl == "ok",
        "envi_txt": envi_txt,
        "envi_ext": envi_lvl == "ok" and bool(_safe(_envi_extension_installed, False)),
        "metashape": _safe(_find_metashape, None),
        "metashape_bridge": bool(_safe(_metashape_bridge_installed, False)),
        "pdal": pdal_lvl == "ok",
        "pdal_txt": pdal_txt,
        "gpu": bool(shutil.which("nvidia-smi")),
        "spatialite": bool(_safe(_find_spatialite_lib, None)),
        "gee_pkg": bool(gee.get("installed")),
        "gee_login": bool(gee.get("logged_in")),
        "gee_js": _safe(gee_runner.js_status, {}),
        "gee_project": gee.get("project") or "",
        "supabase": bool(sb.get("project_ref")) and bool(sb.get("token") or sb.get("token_env")),
        "profile": user_home().is_dir(),
        "docs": bool(shutil.which("markitdown")),
    }


def _row(label: str, have: bool, yes: str, no: str, optional: bool = False) -> tuple[str, str, str]:
    return (label, yes if have else no, "ok" if have else ("dim" if optional else "warn"))


def show_scan(sc: dict[str, Any]) -> None:
    """Escaneo por secciones: software GIS -> clientes LLM -> herramientas -> nube -> piezas de AtlasGeo."""
    arc = bool(sc["arcgis"].get("instalado"))

    ux.phase("1 · Software GIS", "◈")
    ux.sub("Programas que AtlasGeo controla. Si falta uno, solo se desactiva su parte; no es un error.")
    ux.table([
        _row("QGIS", sc["qgis"], "detectado · geoproceso y mapas", "no detectado (qgis.org/download)", True),
        _row("ArcGIS Pro", arc, "detectado · arcpy y layouts", "no detectado (solo Windows)", True),
        _row("ENVI / IDL", sc["envi"], "detectado · teledetección", "no detectado (licencia propia)", True),
        _row("RustGIS", bool(sc["rustgis"].get("instalado")), "detectado · GIS de escritorio en Rust", "no detectado (opcional)", True),
        _row("Agisoft Metashape", bool(sc["metashape"]), "detectado · fotogrametría", "no detectado", True),
        _row("PDAL", sc["pdal"], "detectado · LiDAR nativo", "no detectado (LiDAR usará laspy, más lento)", True),
        _row("PostgreSQL local", bool(sc["postgres"].get("instalado")), "detectado · PostGIS local",
             "no detectado (opcional; también sirve Supabase)", True),
    ])

    ux.phase("2 · Clientes LLM", "◈")
    ux.sub("Donde AtlasGeo se conecta para que el modelo use sus herramientas.")
    rows: list[tuple[str, str, str]] = []
    for name, info in sc["clients"].items():
        if info.get("configured"):
            rows.append((name, "ya conectado a AtlasGeo", "ok"))
        elif info.get("bin_detected") or info.get("installed"):
            rows.append((name, "instalado · se conectará", "ok"))
        else:
            rows.append((name, "no detectado", "dim"))
    ux.table(rows or [("(ninguno)", "no hay clientes conocidos", "warn")])

    ux.phase("3 · Herramientas necesarias", "◈")
    ux.sub("Lo que AtlasGeo necesita para funcionar. Lo marcado ⚠ lo instala el asistente o te dice cómo.")
    ux.table([
        ("Python", sc["python"], "ok"),
        _row("uv", bool(sc["uv"]), "instalado", "falta (astral.sh/uv)"),
        _row("git", bool(sc["git"]), "instalado", "falta (git-scm.com)", True),
        _row("Graphify", bool(sc["graphify"]), "instalado · grafo de conocimiento", "se instalará"),
        _row("SpatiaLite", sc["spatialite"], "instalado · SQL espacial local", "se instalará"),
        _row("Earth Engine API", sc["gee_pkg"], "instalada", "falta: uv sync"),
        _row("Conversor de documentos", sc["docs"], "markitdown listo", "opcional (ingesta de PDF/DOCX)", True),
        _row("GPU NVIDIA", sc["gpu"], "detectada · LiDAR ML acelerado", "sin GPU: el ML corre en CPU", True),
    ])

    ux.phase("4 · Nube y servicios", "◈")
    ux.table([
        _row("Google Earth Engine", sc["gee_login"] and bool(sc["gee_project"]),
             f"sesión iniciada · {sc['gee_project']}", "sin conectar (se pide el proyecto luego)", True),
        _row("Supabase", sc["supabase"], "proyecto y token guardados", "sin conectar (se pide el proyecto luego)", True),
    ])

    ux.phase("5 · Piezas de AtlasGeo", "◈")
    ux.table([
        _row("Perfil ~/.atlasgeo", sc["profile"], "existe", "se creará"),
        _row("Add-in de ArcGIS Pro", sc["arcgis_addin"], "instalado",
             "se instalará" if arc else "no aplica (sin ArcGIS Pro)", not arc),
        _row("Extensión de ENVI", bool(sc.get("envi_ext")), "instalada y al día",
             "se instalará" if sc["envi"] else "no aplica (sin ENVI)", not sc["envi"]),
        _row("Puente de Metashape", bool(sc.get("metashape_bridge")), "instalado y al día",
             "se instalará" if sc["metashape"] else "no aplica (sin Metashape)", not sc["metashape"]),
    ])
    print()
    print(ux.dim("  ✓ listo   ⚠ falta y es necesario   · opcional / no aplica"))


# ------------------------------------------------------------------ 2-3. preguntas

def _llm_candidates(sc: dict[str, Any]) -> list[str]:
    return [n for n, i in sc["clients"].items() if i.get("bin_detected") or i.get("configured")]


def _detected(sc: dict[str, Any]) -> dict[str, bool]:
    return {
        "graphify": True, "spatialite": True,
        "postgis": bool(sc["postgres"].get("instalado")),
        "qgis": bool(sc["qgis"]), "arcgis": bool(sc["arcgis"].get("instalado")), "envi": bool(sc["envi"]),
        "metashape": bool(sc["metashape"]), "rustgis": bool(sc["rustgis"].get("instalado")),
        "supabase": False, "gee": False,
    }


def ask_plan(sc: dict[str, Any], default: bool) -> Plan:
    from atlasgeo_ai.tools import supabase_mcp as sm

    plan = Plan()
    cands = _llm_candidates(sc)
    detected = _detected(sc)
    if default:
        plan.selected = list(DEFAULT_SELECTION) + [k for k in AUTO_IF_DETECTED if detected[k]]
        plan.clients = cands
        return plan

    # --- componentes
    ux.phase("Qué instalar", "◈")
    ux.sub("Siempre se crean: perfil, cerebros y la conexión con tu cliente LLM.")
    ux.sub("Marca lo opcional. Lo que omitas lo completas luego (WebUI o un comando).")
    plan.selected = ux.checklist("Componentes opcionales",
                                 [(k, n, d, detected[k]) for k, n, d in COMPONENTS])

    # --- datos: todo opcional
    ux.phase("Tus datos (opcional)", "◈")
    ux.sub("Enter omite cualquier pregunta: lo terminas en la WebUI (atlasgeo ui).")
    ux.sub("Las contraseñas y tokens no se muestran y solo se guardan en tu perfil local.")

    if cands:
        ans = ux.ask(f"Clientes LLM donde inyectar AtlasGeo ({', '.join(cands)})", "todos")
        if ans.lower() in ("todos", "all", ""):
            plan.clients = cands
        else:
            plan.clients = [s.strip().lower() for s in ans.replace(";", ",").split(",")
                            if s.strip().lower() in cands] or cands
    else:
        ux.sub("No hay clientes LLM detectados: usa 'atlasgeo setup' cuando instales uno.")

    if "postgis" in plan.selected:
        print()
        if not sc["postgres"].get("instalado"):
            ux.sub("PostgreSQL no está instalado: se omite (https://www.postgresql.org/download/).")
        elif sys.stdin.isatty():
            plan.pg_now = ux.confirm("¿Ingresar ahora los datos de tu PostgreSQL local?", default=False)

    if "supabase" in plan.selected:
        print()
        ref = ux.ask("ID del proyecto Supabase (20 caracteres, Project Settings → General) [Enter = omitir]")
        if ref and not sm._REF_RE.match(ref):
            print(ux.warn("ID no válido (es el Reference ID, no el nombre): se omite."))
            ref = ""
        if ref:
            plan.sb_ref = ref
            plan.sb_token = ux.ask_secret("Token de acceso con alcance (Account → Access Tokens)")

    if "gee" in plan.selected:
        print()
        js = sc.get("gee_js") or {}
        if not js.get("installed"):
            if not (js.get("node") and js.get("npm")):
                ux.sub("Cliente JS de Earth Engine: falta Node.js (nodejs.org); el código JS queda para después.")
            elif sys.stdin.isatty():
                ux.sub("Para ejecutar código JS del Code Editor hace falta el paquete npm @google/earthengine (descarga de internet).")
                plan.gee_js = ux.confirm("¿Instalar ahora el cliente JS de Earth Engine?", default=True)
        plan.gee_project = ux.ask("ID del proyecto de Google Cloud con Earth Engine [Enter = omitir]")
        if plan.gee_project and sc["gee_pkg"]:
            plan.gee_login = ux.confirm("¿Abrir ahora el inicio de sesión de Google?", default=True)
    return plan


# ------------------------------------------------------------------ 4. instalacion

def _base(res: Result, plan: Plan, sc: dict[str, Any]) -> None:
    from atlasgeo_ai.paths import ensure_user_environment
    from atlasgeo_ai.tools import knowledge
    from atlasgeo_ai.tools.clients import autoconfigure
    from atlasgeo_ai.tools.config_store import AtlasConfig

    ux.phase("Instalando", "◈")
    env = ux.step_run("Perfil y carpetas en ~/.atlasgeo", ensure_user_environment, pause=0.1)
    res.add("Perfil", str(env["profile_dir"]), "ok")

    done: list[str] = []
    for name in plan.clients:
        rep = ux.step_run(f"Conectando AtlasGeo con {name}",
                          lambda n=name: autoconfigure(n, runner="venv"), pause=0.08)
        for s in rep.get("skipped", []):
            for n, why in s.items():
                print(ux.warn(f"{n}: {why}"))
        if rep.get("written"):
            done.append(name)
    if done:
        res.add("Clientes LLM", ", ".join(done), "ok")
    else:
        res.add("Clientes LLM", "sin configurar", "warn")
        res.pending.append(("Clientes LLM", "atlasgeo setup --auto   (o instala un cliente y repite)"))

    ux.step_run("Cerebro de aprendizaje", knowledge.ensure_brains, pause=0.1)
    res.add("Cerebros", "listos", "ok")
    ux.sub("Lo aprendido va a ~/.atlasgeo/brain_learning/; el BASE (skills y documentos) viene con el paquete")
    knowledge.config_brains()
    AtlasConfig().save(AtlasConfig().load())


def _graphify(res: Result, plan: Plan) -> None:
    from atlasgeo_ai.tools import graphify_mgr
    from atlasgeo_ai.tools.installer import _install_graphify_tool

    if not shutil.which("graphify"):
        ok, _out = ux.step_run("Instalando graphify", lambda: _install_graphify_tool(shutil.which("uv")), pause=0.1)
        if not ok:
            res.add("Graphify", "no se pudo instalar", "err")
            res.later("graphify", "Graphify")
            return
    targets = [p for p in plan.clients if p in graphify_mgr.VALID_PLATFORMS] or list(graphify_mgr.DEFAULT_PLATFORMS)
    ux.step_run("Registrando graphify en tus clientes", lambda: graphify_mgr.install(targets), pause=0.08)
    upd = ux.step_run("Generando el grafo inicial", graphify_mgr.update, pause=0.1)
    ok = upd.get("code") == 0
    res.add("Graphify", "listo" if ok else "instalado (grafo pendiente)", "ok" if ok else "warn")


def _spatialite(res: Result) -> None:
    from atlasgeo_ai.tools.installer import _install_spatialite_ext

    r = ux.step_run("SpatiaLite (mod_spatialite)", lambda: _install_spatialite_ext(yes=True), pause=0.1)
    est = r.get("estado")
    if est in ("instalado", "detectado", "ya_instalado"):
        res.add("SpatiaLite", est, "ok")
    else:
        res.add("SpatiaLite", est or "no disponible", "warn")
        if r.get("detalle"):
            ux.sub(str(r["detalle"])[:200])
        res.later("spatialite", "SpatiaLite")


def _postgis(res: Result, plan: Plan, sc: dict[str, Any]) -> None:
    from atlasgeo_ai.tools.installer import _setup_postgis_local

    if not sc["postgres"].get("instalado"):
        res.add("PostGIS local", "PostgreSQL no instalado", "warn")
        res.later("postgis", "PostGIS local")
        return
    if not plan.pg_now:
        res.add("PostGIS local", "pendiente de datos", "warn")
        res.later("postgis", "PostGIS local")
        return
    print()
    r = _setup_postgis_local(yes=False)
    if r.get("estado") == "activado":
        res.add("PostGIS local", f"v{r['version']} · {r['conn']}", "ok")
    else:
        res.add("PostGIS local", str(r.get("estado")), "warn")
        if r.get("detalle"):
            ux.sub(str(r["detalle"])[:220])
        res.later("postgis", "PostGIS local")


def _qgis(res: Result) -> None:
    from atlasgeo_ai.tools.installer import _install_qgis_plugin

    r = ux.step_run("Plugin de QGIS", lambda: _install_qgis_plugin(yes=True), pause=0.1)
    if r.get("instalado"):
        res.add("Plugin de QGIS", "copiado (actívalo en QGIS)", "ok")
        res.pending.append(("Plugin de QGIS", "en QGIS: Complementos → Administrar → activa «AtlasGeo»"))
    else:
        res.add("Plugin de QGIS", "no se pudo copiar", "warn")
        ux.sub(str(r.get("mensaje", ""))[:200])
        res.later("qgis", "Plugin de QGIS")


def _arcgis(res: Result) -> None:
    from atlasgeo_ai.commands import arcgis_cmd
    from atlasgeo_ai.tools.installer import _configure_arcgis_pro

    r = ux.step_run("ArcGIS Pro (arcpy)", _configure_arcgis_pro, pause=0.1)
    if not r.get("instalado"):
        res.add("ArcGIS Pro", "no detectado", "warn")
        res.later("arcgis", "ArcGIS Pro")
        return
    a = ux.step_run("Add-in «AtlasGeo AI Bridge» de ArcGIS Pro", arcgis_cmd.install, pause=0.1)
    if a.get("ok"):
        res.add("ArcGIS Pro", f"arcpy + add-in ({a.get('variant')})", "ok")
        res.pending.append(("ArcGIS Pro", "abre (o reinicia) ArcGIS Pro: el puente conecta al iniciar"))
    else:
        res.add("ArcGIS Pro", "arcpy listo, add-in pendiente", "warn")
        ux.sub(str(a.get("error", ""))[:220])
        res.pending.append(("Add-in ArcGIS", "cierra ArcGIS Pro y ejecuta: atlasgeo arcgis install-addin   (o WebUI → Configuración)"))


def _envi(res: Result) -> None:
    from atlasgeo_ai.commands import envi_cmd

    a = ux.step_run("Extensión «AtlasGeo Bridge» de ENVI", envi_cmd.install, pause=0.1)
    if a.get("ok"):
        res.add("Extensión de ENVI", "instalada", "ok")
        res.pending.append(("ENVI", "abre (o reinicia) ENVI: el puente conecta al iniciar (menú «AtlasGeo Bridge»)"))
    else:
        res.add("Extensión de ENVI", "pendiente", "warn")
        ux.sub(str(a.get("error", ""))[:220])
        res.later("envi", "Extensión de ENVI")


def _rustgis(res: Result) -> None:
    from atlasgeo_ai.tools.installer import _configure_rustgis

    r = ux.step_run("RustGIS (rustgis-cli)", _configure_rustgis, pause=0.1)
    if not r.get("instalado"):
        res.add("RustGIS", "no detectado", "warn")
        res.later("rustgis", "RustGIS")
        return
    res.add("RustGIS", "rustgis-cli registrado", "ok")
    res.pending.append(("RustGIS", "abre la app y activa Ayuda → MCP Relay (Ctrl+K) para ver los resultados en su ventana"))


def _metashape(res: Result) -> None:
    from atlasgeo_ai.paths import user_home
    from atlasgeo_ai.tools.installer import _write_env_var

    exe = _find_metashape()
    if not exe:
        res.add("Metashape", "no detectado", "warn")
        res.later("metashape", "Metashape")
        return
    ux.step_run("Registrando Metashape", lambda: _write_env_var(user_home() / ".env", "METASHAPE_EXE", exe), pause=0.1)
    os.environ["METASHAPE_EXE"] = exe
    res.add("Metashape", "registrado", "ok")

    from atlasgeo_ai.commands import metashape_cmd

    b = ux.step_run("Puente «AtlasGeo Bridge» de Metashape", metashape_cmd.install, pause=0.1)
    if b.get("ok"):
        res.add("Puente de Metashape", "instalado", "ok")
        res.pending.append(("Metashape", "abre (o reinicia) Metashape: el puente conecta al iniciar (menú «AtlasGeo»)"))
    else:
        res.add("Puente de Metashape", "pendiente", "warn")
        ux.sub(str(b.get("error", ""))[:220])
        res.pending.append(("Puente de Metashape", "ejecuta: atlasgeo metashape install-bridge   (o WebUI → Configuración)"))


def _supabase(res: Result, plan: Plan) -> None:
    from atlasgeo_ai.tools import supabase_mcp as sm
    from atlasgeo_ai.tools.config_store import AtlasConfig

    if not (plan.sb_ref and plan.sb_token):
        res.add("Supabase", "pendiente de datos", "warn")
        res.later("supabase", "Supabase")
        return
    cfg = AtlasConfig()
    cfg.set_supabase_mcp(token=plan.sb_token, project_ref=plan.sb_ref, allow_write=False)
    cfg_s = cfg.get_supabase_mcp()
    s = sm.Settings(token=cfg_s["token"], project_ref=cfg_s["project_ref"], allow_write=False,
                    features=sm.parse_features(",".join(cfg_s["features"])))
    try:
        tools = ux.step_run("Probando la conexión con Supabase",
                            lambda: asyncio.run(sm.list_tools(s, use_cache=False)), pause=0.1)
        res.add("Supabase", f"{len(tools)} herramientas · solo lectura", "ok")
    except Exception as exc:  # noqa: BLE001
        res.add("Supabase", "guardado, sin verificar", "warn")
        ux.sub(f"{type(exc).__name__}: {str(exc)[:160]}")
        res.pending.append(("Supabase", "atlasgeo supabase test"))


def _gee(res: Result, plan: Plan, sc: dict[str, Any]) -> None:
    from atlasgeo_ai.tools import gee_auth, gee_runner

    if plan.gee_js:
        r = gee_runner.install_js_client()
        if "error" in r:
            res.add("Cliente JS de Earth Engine", "no se instaló", "warn")
            ux.sub(str(r["error"])[:200])
            res.pending.append(("Cliente JS de Earth Engine", "atlasgeo gee install-js   (o WebUI → GEE → Conexión)"))
        else:
            res.add("Cliente JS de Earth Engine", "@google/earthengine instalado", "ok")
    elif "gee" in plan.selected and not (sc.get("gee_js") or {}).get("installed"):
        res.pending.append(("Cliente JS de Earth Engine", "atlasgeo gee install-js   (o WebUI → GEE → Conexión)"))

    if not plan.gee_project:
        res.add("Earth Engine", "pendiente de datos", "warn")
        res.later("gee", "Earth Engine")
        return
    r = gee_auth.set_project(plan.gee_project)
    if "error" in r:
        res.add("Earth Engine", "proyecto no válido", "warn")
        ux.sub(str(r["error"])[:200])
        res.later("gee", "Earth Engine")
        return
    if plan.gee_login:
        lg = gee_auth.login()
        ux.sub("Se abrió el inicio de sesión de Google en tu navegador." if "error" not in lg else str(lg["error"])[:160])
    st = gee_auth.status()
    if st.get("logged_in"):
        res.add("Earth Engine", f"proyecto {plan.gee_project}", "ok")
    else:
        res.add("Earth Engine", f"proyecto {plan.gee_project} · falta sesión", "warn")
        res.pending.append(("Earth Engine", "atlasgeo gee login   (o WebUI → GEE → Conectar con Google)"))


def execute(plan: Plan, sc: dict[str, Any]) -> Result:
    res = Result()
    _base(res, plan, sc)
    runners = {
        "graphify": lambda: _graphify(res, plan),
        "spatialite": lambda: _spatialite(res),
        "postgis": lambda: _postgis(res, plan, sc),
        "qgis": lambda: _qgis(res),
        "arcgis": lambda: _arcgis(res),
        "envi": lambda: _envi(res),
        "metashape": lambda: _metashape(res),
        "rustgis": lambda: _rustgis(res),
        "supabase": lambda: _supabase(res, plan),
        "gee": lambda: _gee(res, plan, sc),
    }
    for key, _n, _d in COMPONENTS:
        if key in plan.selected:
            try:
                runners[key]()
            except Exception as exc:  # noqa: BLE001 - un componente roto no corta el resto del asistente
                res.add(NAMES[key], f"fallo: {type(exc).__name__}", "err")
                ux.sub(str(exc)[:200])
                res.later(key, NAMES[key])
        else:
            res.later(key, NAMES[key])
            res.rows.append((NAMES[key], "no seleccionado", "dim"))
    return res


# ------------------------------------------------------------------ 5. resumen

def show_result(res: Result) -> None:
    ux.summary_box("ATLASGEO AI — Instalación completada", res.rows)
    seen: set[str] = set()
    pend = [(n, c) for n, c in res.pending if not (n in seen or seen.add(n))]
    if pend:
        print(f"  {ux.bold('Pendiente (opcional)')}")
        for name, cmd in pend:
            print(f"   {ux.c('›')} {name:<20} {ux.dim(cmd)}")
        print()
    print(f"  {ux.bold('Siguiente paso')}")
    print(f"   {ux.c('›')} atlasgeo ui       {ux.dim('abre el panel: aquí terminas la configuración con formularios')}")
    print(f"   {ux.c('›')} atlasgeo doctor   {ux.dim('verifica el entorno')}")
    print(f"   {ux.c('›')} Reinicia tu cliente LLM para que vea las herramientas de AtlasGeo.")
    print()


def run(default: bool = False) -> None:
    """Punto de entrada de `atlasgeo init` (el banner ya lo imprime views/cli/main.py)."""
    if default:
        print(ux.dim("  Modo --default: instalación desatendida, sin preguntas."))
    sc = ux.step_run("Escaneando tu equipo", scan, pause=0.1)
    show_scan(sc)
    plan = ask_plan(sc, default)
    res = execute(plan, sc)
    show_result(res)


__all__ = ["run", "scan", "show_scan", "ask_plan", "execute", "Plan", "Result", "COMPONENTS"]
