# ==============================================================================
# SCRIPT_ID: views_cli_wizard
# DESCRIPTION: Asistente `atlas-ai init`: (1) panel de lo detectado en el equipo, (2) checklist de componentes,
#   (3) datos opcionales que solo el usuario puede dar (cliente LLM, PostGIS, Supabase, GEE; Enter = omitir y
#   completar luego en la WebUI), (4) instalacion con progreso y (5) resumen con los pendientes exactos.
#   Los secretos se piden con entrada oculta y nunca se imprimen. `--default` no pregunta nada.
# INPUTS: {"default": "bool (sin preguntas)"}
# OUTPUTS: {"stdout": "panel, progreso y resumen"}
# DEPENDENCIES: [tools.installer, tools.clients, tools.knowledge, tools.gee_auth, tools.supabase_mcp, views.cli.ux]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import shutil
import sys
from dataclasses import dataclass, field
from typing import Any

from atlas_ai.views.cli import ux

# clave, nombre, descripcion (el valor por defecto lo decide la deteccion)
COMPONENTS: list[tuple[str, str, str]] = [
    ("graphify", "Graphify", "grafo de conocimiento del código y los scripts"),
    ("spatialite", "SpatiaLite", "SQL espacial sobre SQLite / GeoPackage"),
    ("postgis", "PostGIS local", "PostgreSQL espacial (pide usuario y contraseña)"),
    ("qgis", "Plugin de QGIS", "puente en vivo con QGIS Desktop"),
    ("arcgis", "ArcGIS Pro", "intérprete arcpy (solo Windows)"),
    ("supabase", "Supabase", "proyecto en la nube vía Atlas (token + ID)"),
    ("gee", "Google Earth Engine", "procesamiento en la nube (proyecto + cuenta Google)"),
]
# con --default solo se instala lo que no necesita datos del usuario
DEFAULT_SELECTION = ("graphify", "spatialite")

LATER = {
    "postgis": "atlas-ai install postgis   (o WebUI → Datos → Bases de datos)",
    "qgis": "atlas-ai install qgis       (luego actívalo en QGIS)",
    "arcgis": "atlas-ai install arcgis",
    "supabase": "atlas-ai supabase connect --project-ref <ID>   (o WebUI → Supabase)",
    "gee": "atlas-ai gee login && atlas-ai gee project <ID>   (o WebUI → GEE)",
    "graphify": "atlas-ai install graphify",
    "spatialite": "atlas-ai install spatialite",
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


@dataclass
class Result:
    rows: list[tuple[str, str, str]] = field(default_factory=list)
    pending: list[tuple[str, str]] = field(default_factory=list)

    def add(self, label: str, value: str, status: str = "ok") -> None:
        self.rows.append((label, value, status))

    def later(self, key: str, label: str = "") -> None:
        self.pending.append((label or key, LATER[key]))


# ------------------------------------------------------------------ 1. deteccion

def scan() -> dict[str, Any]:
    """Todo lo que el equipo ya tiene, sin instalar ni escribir nada."""
    from atlas_ai.tools import gee_auth
    from atlas_ai.tools.clients import detect
    from atlas_ai.tools.installer import _detect_arcgis_pro, _detect_postgres, _detect_qgis_profile_dirs

    def safe(fn, default):
        try:
            return fn()
        except Exception:  # noqa: BLE001 - una deteccion rota no detiene el asistente
            return default

    return {
        "python": sys.version.split()[0],
        "uv": shutil.which("uv"),
        "graphify": shutil.which("graphify"),
        "clients": safe(detect, {}),
        "postgres": safe(_detect_postgres, {"instalado": False}),
        "qgis": bool(shutil.which("qgis") or safe(_detect_qgis_profile_dirs, [])),
        "arcgis": safe(_detect_arcgis_pro, {"instalado": False}),
        "pdal": bool(shutil.which("pdal")),
        "gee_pkg": safe(gee_auth.installed, False),
    }


def show_scan(sc: dict[str, Any]) -> None:
    ux.phase("Tu equipo", "◈")
    llm = [n for n, i in sc["clients"].items() if i.get("bin_detected") or i.get("installed") or i.get("configured")]
    rows = [
        ("Python", sc["python"], "ok"),
        ("uv", "instalado" if sc["uv"] else "no está en el PATH", "ok" if sc["uv"] else "warn"),
        ("Clientes LLM", ", ".join(llm) or "ninguno detectado", "ok" if llm else "warn"),
        ("QGIS", "detectado" if sc["qgis"] else "no detectado", "ok" if sc["qgis"] else "dim"),
        ("ArcGIS Pro", "detectado" if sc["arcgis"].get("instalado") else "no detectado",
         "ok" if sc["arcgis"].get("instalado") else "dim"),
        ("PostgreSQL local", "detectado" if sc["postgres"].get("instalado") else "no detectado",
         "ok" if sc["postgres"].get("instalado") else "dim"),
        ("PDAL (LiDAR)", "detectado" if sc["pdal"] else "no detectado", "ok" if sc["pdal"] else "dim"),
        ("Earth Engine API", "instalada" if sc["gee_pkg"] else "falta (uv sync)", "ok" if sc["gee_pkg"] else "warn"),
    ]
    ux.table(rows)


# ------------------------------------------------------------------ 2-3. preguntas

def _llm_candidates(sc: dict[str, Any]) -> list[str]:
    return [n for n, i in sc["clients"].items() if i.get("bin_detected") or i.get("configured")]


def ask_plan(sc: dict[str, Any], default: bool) -> Plan:
    from atlas_ai.tools import supabase_mcp as sm

    plan = Plan()
    cands = _llm_candidates(sc)
    if default:
        plan.selected = list(DEFAULT_SELECTION)
        plan.clients = cands
        return plan

    # --- componentes
    detected = {
        "graphify": True, "spatialite": True,
        "postgis": bool(sc["postgres"].get("instalado")),
        "qgis": sc["qgis"], "arcgis": bool(sc["arcgis"].get("instalado")),
        "supabase": False, "gee": False,
    }
    ux.phase("Qué instalar", "◈")
    ux.sub("Siempre se crean: perfil, cerebros y la conexión con tu cliente LLM.")
    ux.sub("Marca lo opcional. Lo que omitas lo completas luego (WebUI o un comando).")
    plan.selected = ux.checklist("Componentes opcionales",
                                 [(k, n, d, detected[k]) for k, n, d in COMPONENTS])

    # --- datos: todo opcional
    ux.phase("Tus datos (opcional)", "◈")
    ux.sub("Enter omite cualquier pregunta: lo terminas en la WebUI (atlas-ai ui).")
    ux.sub("Las contraseñas y tokens no se muestran y solo se guardan en tu perfil local.")

    if cands:
        ans = ux.ask(f"Clientes LLM donde inyectar Atlas ({', '.join(cands)})", "todos")
        if ans.lower() in ("todos", "all", ""):
            plan.clients = cands
        else:
            plan.clients = [s.strip().lower() for s in ans.replace(";", ",").split(",")
                            if s.strip().lower() in cands] or cands
    else:
        ux.sub("No hay clientes LLM detectados: usa 'atlas-ai setup' cuando instales uno.")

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
        plan.gee_project = ux.ask("ID del proyecto de Google Cloud con Earth Engine [Enter = omitir]")
        if plan.gee_project and sc["gee_pkg"]:
            plan.gee_login = ux.confirm("¿Abrir ahora el inicio de sesión de Google?", default=True)
    return plan


# ------------------------------------------------------------------ 4. instalacion

def _base(res: Result, plan: Plan, sc: dict[str, Any]) -> dict[str, Any]:
    from atlas_ai.paths import ensure_user_environment
    from atlas_ai.tools import knowledge
    from atlas_ai.tools.clients import autoconfigure
    from atlas_ai.tools.config_store import AtlasConfig

    ux.phase("Instalando", "◈")
    env = ux.step_run("Perfil y carpetas en ~/.atlasai", ensure_user_environment, pause=0.1)
    res.add("Perfil", str(env["profile_dir"]), "ok")

    done: list[str] = []
    for name in plan.clients:
        rep = ux.step_run(f"Conectando Atlas con {name}",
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
        res.pending.append(("Clientes LLM", "atlas-ai setup --auto   (o instala un cliente y repite)"))

    brains = ux.step_run("Cerebros BASE y APRENDIZAJE", knowledge.ensure_brains, pause=0.1)
    mode = knowledge.get_mode()
    knowledge.set_mode(mode)
    res.add("Cerebros", f"modo {mode}", "ok")
    ux.sub("BASE solo lectura; lo aprendido va a ~/.atlasai/brain_learning/" if mode == "production"
           else "Scripts validados → cerebro BASE ('brains mode production' para cambiar)")
    knowledge.config_brains()
    AtlasConfig().save(AtlasConfig().load())
    return brains


def _graphify(res: Result, plan: Plan) -> None:
    from atlas_ai.tools import graphify_mgr
    from atlas_ai.tools.installer import _install_graphify_tool

    if not shutil.which("graphify"):
        ok, out = ux.step_run("Instalando graphify", lambda: _install_graphify_tool(shutil.which("uv")), pause=0.1)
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
    from atlas_ai.tools.installer import _install_spatialite_ext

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
    from atlas_ai.tools.installer import _setup_postgis_local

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
    from atlas_ai.tools.installer import _install_qgis_plugin

    r = ux.step_run("Plugin de QGIS", lambda: _install_qgis_plugin(yes=True), pause=0.1)
    if r.get("instalado"):
        res.add("Plugin de QGIS", "copiado (actívalo en QGIS)", "ok")
    else:
        res.add("Plugin de QGIS", "no se pudo copiar", "warn")
        ux.sub(str(r.get("mensaje", ""))[:200])
        res.later("qgis", "Plugin de QGIS")


def _arcgis(res: Result) -> None:
    from atlas_ai.tools.installer import _configure_arcgis_pro

    r = ux.step_run("ArcGIS Pro (arcpy)", _configure_arcgis_pro, pause=0.1)
    ok = bool(r.get("configurado") or r.get("instalado") or r.get("python_path"))
    res.add("ArcGIS Pro", "configurado" if ok else "no detectado", "ok" if ok else "warn")
    if not ok:
        res.later("arcgis", "ArcGIS Pro")


def _supabase(res: Result, plan: Plan) -> None:
    from atlas_ai.tools import supabase_mcp as sm
    from atlas_ai.tools.config_store import AtlasConfig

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
        res.pending.append(("Supabase", "atlas-ai supabase test"))


def _gee(res: Result, plan: Plan, sc: dict[str, Any]) -> None:
    from atlas_ai.tools import gee_auth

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
        res.pending.append(("Earth Engine", "atlas-ai gee login   (o WebUI → GEE → Conectar con Google)"))


def execute(plan: Plan, sc: dict[str, Any]) -> Result:
    res = Result()
    _base(res, plan, sc)
    runners = {
        "graphify": lambda: _graphify(res, plan),
        "spatialite": lambda: _spatialite(res),
        "postgis": lambda: _postgis(res, plan, sc),
        "qgis": lambda: _qgis(res),
        "arcgis": lambda: _arcgis(res),
        "supabase": lambda: _supabase(res, plan),
        "gee": lambda: _gee(res, plan, sc),
    }
    for key, _n, _d in COMPONENTS:
        if key in plan.selected:
            try:
                runners[key]()
            except Exception as exc:  # noqa: BLE001 - un componente roto no corta el resto del asistente
                res.add(dict((k, n) for k, n, _ in COMPONENTS)[key], f"fallo: {type(exc).__name__}", "err")
                ux.sub(str(exc)[:200])
                res.later(key, dict((k, n) for k, n, _ in COMPONENTS)[key])
        else:
            res.later(key, dict((k, n) for k, n, _ in COMPONENTS)[key])
            res.rows.append((dict((k, n) for k, n, _ in COMPONENTS)[key], "no seleccionado", "dim"))
    return res


# ------------------------------------------------------------------ 5. resumen

def show_result(res: Result) -> None:
    ux.summary_box("ATLAS AI — Instalación completada", res.rows)
    seen: set[str] = set()
    pend = [(n, c) for n, c in res.pending if not (n in seen or seen.add(n))]
    if pend:
        print(f"  {ux.bold('Pendiente (opcional)')}")
        for name, cmd in pend:
            print(f"   {ux.c('›')} {name:<20} {ux.dim(cmd)}")
        print()
    print(f"  {ux.bold('Siguiente paso')}")
    print(f"   {ux.c('›')} atlas-ai ui       {ux.dim('abre el panel: aquí terminas la configuración con formularios')}")
    print(f"   {ux.c('›')} atlas-ai doctor   {ux.dim('verifica el entorno')}")
    print(f"   {ux.c('›')} Reinicia tu cliente LLM para que vea las herramientas de Atlas.")
    print()


def run(default: bool = False) -> None:
    """Punto de entrada de `atlas-ai init`."""
    print(ux.banner())
    if default:
        print(ux.dim("  Modo --default: instalación desatendida, sin preguntas."))
    sc = ux.step_run("Revisando tu equipo", scan, pause=0.1)
    show_scan(sc)
    plan = ask_plan(sc, default)
    res = execute(plan, sc)
    show_result(res)


__all__ = ["run", "scan", "ask_plan", "execute", "Plan", "Result", "COMPONENTS"]

