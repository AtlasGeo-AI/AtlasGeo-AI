# ==============================================================================
# SCRIPT_ID: views_cli_handlers
# DESCRIPTION: Handlers de comandos de la vista CLI de AtlasAI (_cmd_*). Cada
#   handler orquesta la logica de dominio de atlas_ai/tools/ y presenta el
#   resultado formateado con ux. Sin LLM.
# INPUTS: {"argparse.Namespace": "argumentos del subcomando"}
# OUTPUTS: {"stdout": "reportes formateados"}
# DEPENDENCIES: [json, tools.*, views.cli.common, views.cli.ux]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from atlas_ai.tools import graphify_mgr, mcp_mgr, projects, resources  # noqa: E402
from atlas_ai.tools.clients import autoconfigure, detect  # noqa: E402
from atlas_ai.tools.config_store import AtlasConfig  # noqa: E402
from atlas_ai.views.cli import ux  # noqa: E402
from atlas_ai.views.cli.common import _print  # noqa: E402


def _cmd_detect(_args) -> None:
    rep = detect()
    ux.enable_ansi()
    print(ux.rule("Clientes LLM"))
    for name, info in rep.items():
        if info.get("configured"):
            state = ux.ok("configurado")
        elif info["bin_detected"] or info.get("installed"):
            state = ux.dim("detectado (sin config)")
        else:
            state = ux.dim("no detectado")
        cfg = info["config_existing"] or ux.dim("(sin config)")
        print(f"  {ux.bold(name):<14} {state}  {cfg}")
    print()


def _cmd_install(args) -> None:
    from atlas_ai.tools.installer import install_component

    rep = install_component(
        component=getattr(args, "action", None) or "all",
        yes=bool(getattr(args, "yes", False)),
        no_obsidian=bool(getattr(args, "no_obsidian", False)),
    )
    _print_install_report(rep)


def _cmd_init(args) -> None:
    from atlas_ai.paths import ensure_user_environment
    from atlas_ai.tools import knowledge

    default = bool(getattr(args, "default_flag", False))
    yes = default
    config = AtlasConfig()

    # ── Banner de bienvenida ────────────────────────────────────────────────
    print(ux.banner())
    if default:
        print(ux.dim("  Modo --default: instalación desatendida con valores predeterminados."))
    ux.blank()

    # ════════════════════════════════════════════════════════════════════════
    # FASE 1: Entorno de usuario
    # ════════════════════════════════════════════════════════════════════════
    ux.phase("Entorno de usuario", "◈")
    ux.sub("Creando perfil en ~/.atlasai/ y directorios de trabajo ...")

    def _do_env():
        return ensure_user_environment()

    env = ux.step_run("Configurando entorno y directorios del perfil", _do_env, pause=0.15)

    ux.sub(f"Perfil  →  {env['profile_dir']}")
    created_d = len(env.get("created_dirs", []))
    created_f = len(env.get("created_files", []))
    if created_d or created_f:
        ux.sub(f"Creado: {created_d} carpeta(s), {created_f} archivo(s)")
    else:
        ux.sub("Todo el entorno ya existía")

    # ════════════════════════════════════════════════════════════════════════
    # FASE 2: Clientes LLM
    # ════════════════════════════════════════════════════════════════════════
    ux.phase("Clientes LLM", "◈")
    ux.sub("Escaneando clientes instalados en este equipo ...")

    import time as _time
    _time.sleep(0.3)
    detected = ux.step_run("Detectando clientes LLM", detect, pause=0.12)

    configured_clients = []
    detected_only = []
    missing_clients = []
    for name, info_d in detected.items():
        if info_d.get("configured"):
            configured_clients.append(name)
        elif info_d["bin_detected"] or info_d.get("installed"):
            detected_only.append(name)
        else:
            missing_clients.append(name)

    if configured_clients:
        ux.sub(f"Ya configurados  : {', '.join(configured_clients)}")
    if detected_only:
        ux.sub(f"Detectados s/cfg : {', '.join(detected_only)}")
    if missing_clients:
        ux.sub(f"No detectados    : {', '.join(missing_clients)}")

    candidates = [n for n, info_d in detected.items()
                  if info_d["bin_detected"] or info_d.get("configured")]
    selected: list[str] = []
    if candidates:
        if yes:
            selected = list(dict.fromkeys(candidates))
            ux.sub(f"Inyectando config en: {', '.join(selected)}")
        else:
            ux.blank()
            print(ux.dim("  ¿En qué clientes inyectar la config? (Enter = todos | ej: claude, antigravity)"))
            try:
                ans = input(ux.c("  Clientes [all]: ")).strip()
            except EOFError:  # stdin cerrado/redirigido: se asume el valor por defecto
                ans = ""
                print()
            if ans.lower() in ("", "all", "todos"):
                selected = list(dict.fromkeys(candidates))
            else:
                selected = [s.strip().lower() for s in ans.replace(";", ",").split(",")
                            if s.strip().lower() in candidates]
            if not selected:
                selected = list(dict.fromkeys(candidates))

    if selected:
        for name in selected:
            rep = ux.step_run(
                f"Inyectando configuración en {name}",
                lambda n=name: autoconfigure(n, runner="venv"),
                pause=0.10,
            )
            for w in rep.get("written", []):
                for n, info_d in w.items():
                    ux.sub(f"{n} → {info_d['path']}")
            for s in rep.get("skipped", []):
                for n, why in s.items():
                    print(ux.warn(f"  {n}: {why}"))
    else:
        ux.sub("Sin clientes detectados — se omite la inyección.")

    # ════════════════════════════════════════════════════════════════════════
    # FASE 3: Cerebros de conocimiento
    # ════════════════════════════════════════════════════════════════════════
    ux.phase("Cerebros de conocimiento", "◈")
    ux.sub("Inicializando cerebro BASE y cerebro de APRENDIZAJE ...")

    brains = ux.step_run("Creando y verificando cerebros", knowledge.ensure_brains, pause=0.15)

    ux.sub(f"BASE (versionado)       →  {brains['base']['dir']}")
    for sub_name, path in list(brains["learning_subdirs"].items())[:2]:
        ux.sub(f"APRENDIZAJE/{sub_name:<12} →  {path}")
    if brains["created"]:
        ux.sub(f"Nuevas carpetas creadas: {len(brains['created'])}")

    obs_cfg = brains.get("obsidian", {})
    if obs_cfg.get("estado") == "clonado":
        ux.step("Plugins Obsidian clonados", detail=str(obs_cfg.get("ruta", "")), pause=0.10)
    elif obs_cfg.get("estado") == "ya_existia":
        ux.sub(f".obsidian ya presente en {obs_cfg.get('ruta', '')}")

    # Modo de aprendizaje
    modo_inicial = knowledge.get_mode()
    knowledge.set_mode(modo_inicial)
    _time.sleep(0.15)

    if modo_inicial == "production":
        ux.step("Modo APRENDIZAJE activo",
                detail="BASE = solo lectura. Todo se guarda en ~/.atlasai/brain_learning/",
                pause=0.12)
    else:
        ux.step("Modo DEVELOPMENT activo",
                detail="Scripts validados → cerebro BASE. 'brains export' para producción.",
                pause=0.12)

    # ════════════════════════════════════════════════════════════════════════
    # FASE 4: Graphify (grafo de conocimiento)
    # ════════════════════════════════════════════════════════════════════════
    ux.phase("Graphify — grafo de conocimiento", "◈")
    ux.sub("Graphify indexa código y docs como grafo consultable entre sesiones.")

    from atlas_ai.tools.installer import ask_yes, _install_graphify_tool

    if yes:
        instalar = True
        ux.sub("Instalación automática (--default)")
    else:
        instalar = ask_yes("  ¿Deseas instalar graphify (CLI + skill)?", default=False)

    if instalar:
        if not shutil.which("graphify"):
            uv = shutil.which("uv")
            ux.sub("Descargando graphify desde GitHub/PyPI con uv ...")

            def _install_g():
                return _install_graphify_tool(uv)

            ok_bool, out = ux.step_run("Instalando graphify CLI", _install_g, pause=0.15)
            if not ok_bool:
                print(ux.err(f"No se pudo instalar graphify: {out[:300]}"))
        else:
            ux.step("graphify CLI ya instalado",
                    detail=str(shutil.which("graphify")), pause=0.10)

        if shutil.which("graphify"):
            reg = ux.step_run("Registrando skill de graphify", graphify_mgr.register, pause=0.12)
            if reg.get("code") != 0:
                print(ux.warn(f"graphify install: {reg.get('salida', reg.get('error', ''))[:200]}"))

            targets = [p for p in selected if p in graphify_mgr.VALID_PLATFORMS]
            if not targets:
                targets = list(graphify_mgr.DEFAULT_PLATFORMS)

            rep = ux.step_run(
                "Configurando graphify para clientes LLM",
                lambda: graphify_mgr.install(targets),
                pause=0.10,
            )
            for r_item in rep.get("results", []):
                if r_item["code"] == 0:
                    ux.sub(f"config creada para {r_item['platform']}")
                else:
                    print(ux.warn(f"{r_item['platform']}: {r_item['salida'][:200]}"))

            upd = ux.step_run(
                "Generando grafo inicial del usuario",
                graphify_mgr.update,
                pause=0.12,
            )
            if upd.get("code", -1) == -1:
                print(ux.warn(upd.get("error", "graphify no disponible")))
            elif upd.get("code") != 0:
                print(ux.warn(f"graphify update: código {upd.get('code')}"))
            else:
                ux.sub("Grafo generado en ~/.atlasai/graphify/graphify-out/")
    else:
        ux.sub("graphify omitido. Instala luego con 'atlas-ai install graphify'.")

    # ════════════════════════════════════════════════════════════════════════
    # FASE 5: Obsidian (memoria a largo plazo)
    # ════════════════════════════════════════════════════════════════════════
    ux.phase("Obsidian — memoria a largo plazo", "◈")
    ux.sub("Obsidian guarda lecciones, logs y scripts en una bóveda local.")

    from atlas_ai.tools.installer import _detect_obsidian, _setup_obsidian

    det_obs = ux.step_run("Verificando instalación de Obsidian", _detect_obsidian, pause=0.12)

    if not det_obs["instalado"]:
        print(ux.warn("Obsidian no detectado en este equipo."))
        ux.sub("Instala desde https://obsidian.md y configura con 'atlas-ai install obsidian'.")
    else:
        ux.step("Obsidian detectado", detail=str(det_obs.get("ruta", "")), pause=0.10)
        if default or yes:
            ux.sub("(--default) Credenciales pendientes → 'atlas-ai install obsidian'.")
        else:
            res = _setup_obsidian(ask=True, yes=False)
            estado = res.get("token")
            if estado in ("configurado", "ya_configurado"):
                ux.step(f"Obsidian: {estado}", detail=res.get("url", ""), pause=0.10)
            elif estado in ("omitido", "sin_token"):
                ux.sub(f"Obsidian: {estado} — configura luego con 'atlas-ai install obsidian'.")
            else:
                print(ux.warn(f"Obsidian: {res}"))

    # ════════════════════════════════════════════════════════════════════════
    # FASE 6: SpatiaLite
    # ════════════════════════════════════════════════════════════════════════
    ux.phase("SpatiaLite — extensión espacial SQLite", "◈")
    ux.sub("SpatiaLite añade ST_* a SQLite/GeoPackage para datos vectoriales locales.")
    ux.sub("Descargará mod_spatialite desde Gaia-SINS → ~/.atlasai/binarios/")

    from atlas_ai.tools.installer import ask_yes, _install_spatialite_ext

    if yes:
        instalar_spatialite = True
        ux.sub("Instalación automática (--default)")
    else:
        instalar_spatialite = ask_yes("  ¿Deseas instalar SpatiaLite (mod_spatialite)?", default=False)

    if instalar_spatialite:
        ux.sub("Descargando binarios de SpatiaLite ...")

        def _install_sl():
            return _install_spatialite_ext(yes=yes)

        res_sl = ux.step_run("Descargando y descomprimiendo SpatiaLite", _install_sl, pause=0.15)
        estado_sl = res_sl.get("estado")
        if estado_sl in ("instalado", "detectado", "ya_instalado"):
            ux.step(f"mod_spatialite: {estado_sl}",
                    detail=str(res_sl.get("ruta", "")), pause=0.10)
            dir_reg = res_sl.get("dir") or (
                Path(res_sl.get("ruta", "")).parent if res_sl.get("ruta") else "")
            if dir_reg:
                ux.sub(f"Carpeta '{dir_reg}' registrada en atlas_config.json")
        elif estado_sl == "solo_windows":
            print(ux.warn(res_sl.get("detalle", "")))
        elif estado_sl == "omitido":
            ux.sub(f"SpatiaLite: {res_sl.get('detalle', 'omitido')}")
        elif estado_sl in ("fallo_descarga", "fallo_extraccion", "sin_binario",
                           "fallo_instalacion", "no_encontrado", "sin_gestor"):
            print(ux.err(f"No se pudo instalar SpatiaLite ({estado_sl}: {res_sl.get('detalle', '')})"))
        else:
            print(ux.warn(f"SpatiaLite: {estado_sl}"))
    else:
        ux.sub("SpatiaLite omitido. Instala luego con 'atlas-ai install spatialite'.")

    # ════════════════════════════════════════════════════════════════════════
    # FASE 7: PostGIS
    # ════════════════════════════════════════════════════════════════════════
    ux.phase("PostGIS — PostgreSQL espacial", "◈")
    ux.sub("PostGIS habilita ST_* sobre PostgreSQL para consultas vectoriales en servidor.")

    from atlas_ai.tools.installer import ask_yes, _detect_postgres, _setup_postgis_local

    _postgis_status = "omitido"
    _postgis_detail = ""

    if default:
        det_pg = ux.step_run("Verificando instalación de PostgreSQL", _detect_postgres, pause=0.12)
        if det_pg["instalado"]:
            ux.step("PostgreSQL detectado", detail=str(det_pg.get("psql", "")), pause=0.10)
            ux.sub("(--default) Credenciales pendientes → 'atlas-ai postgis add <alias>'.")
            _postgis_status = "pendiente"
        else:
            print(ux.warn("PostgreSQL NO detectado en este equipo."))
            ux.sub("Instala PostgreSQL y registra la conexión con 'atlas-ai postgis add'.")
            _postgis_status = "no_detectado"
    elif yes:
        def _setup_pg():
            return _setup_postgis_local(yes=yes)

        res_pg = ux.step_run("Activando PostGIS", _setup_pg, pause=0.15)
        estado_pg = res_pg.get("estado")
        if estado_pg == "activado":
            ux.step(
                f"PostGIS activo en {res_pg['host']}:{res_pg['port']}/{res_pg['dbname']}",
                detail=f"versión {res_pg['version']} — conexión '{res_pg['conn']}'",
                pause=0.10,
            )
            _postgis_status = "ok"
        elif estado_pg == "sin_postgres":
            print(ux.warn(res_pg.get("detalle", "PostgreSQL no detectado.")))
            _postgis_status = "no_detectado"
        elif estado_pg == "fallo_conexion":
            print(ux.err(f"No se pudo activar PostGIS: {res_pg.get('detalle', '')}"))
            _postgis_status = "error"
        else:
            print(ux.warn(f"PostGIS: {estado_pg}"))
    else:
        instalar_postgis = ask_yes("  ¿Deseas activar PostGIS local (detectar PostgreSQL)?", default=False)
        if instalar_postgis:
            res_pg = ux.step_run(
                "Activando PostGIS local",
                lambda: _setup_postgis_local(yes=yes),
                pause=0.15,
            )
            estado_pg = res_pg.get("estado")
            if estado_pg == "activado":
                ux.step(
                    f"PostGIS activo en {res_pg['host']}:{res_pg['port']}/{res_pg['dbname']}",
                    detail=f"versión {res_pg['version']} — conexión '{res_pg['conn']}'",
                    pause=0.10,
                )
                _postgis_status = "ok"
            elif estado_pg == "sin_postgres":
                print(ux.warn(res_pg.get("detalle", "PostgreSQL no detectado.")))
                _postgis_status = "no_detectado"
            elif estado_pg == "fallo_conexion":
                print(ux.err(f"No se pudo activar PostGIS: {res_pg.get('detalle', '')}"))
                _postgis_status = "error"
            else:
                print(ux.warn(f"PostGIS: {estado_pg}"))
        else:
            ux.sub("PostGIS omitido. Registra conexiones con 'atlas-ai postgis add'.")

    # ════════════════════════════════════════════════════════════════════════
    # Guardar configuración
    # ════════════════════════════════════════════════════════════════════════
    knowledge.config_brains()
    saved = ux.step_run(
        "Guardando configuración en atlas_config.json",
        lambda: config.save(config.load()),
        pause=0.12,
    )
    ux.sub(f"Escrito en {saved}")

    # ════════════════════════════════════════════════════════════════════════
    # RESUMEN FINAL
    # ════════════════════════════════════════════════════════════════════════
    cfg_final = config.load()
    conns_pg = cfg_final.get("postgis_conns", {})

    summary_rows: list[tuple[str, str, str]] = [
        ("Entorno ~/.atlasai/",     "configurado",          "ok"),
        ("Clientes LLM",            ", ".join(selected) if selected else "ninguno",
         "ok" if selected else "warn"),
        ("Cerebro BASE",            brains["base"]["dir"],  "ok"),
        ("Cerebro APRENDIZAJE",     "~/.atlasai/brain_learning/", "ok"),
        ("Modo de aprendizaje",     modo_inicial,           "info"),
        ("Graphify",
         "instalado" if shutil.which("graphify") else "omitido",
         "ok" if shutil.which("graphify") else "warn"),
        ("Obsidian",
         "detectado" if det_obs["instalado"] else "no detectado",
         "ok" if det_obs["instalado"] else "warn"),
        ("SpatiaLite",
         estado_sl if instalar_spatialite else "omitido",  # type: ignore[possibly-undefined]
         "ok" if instalar_spatialite and estado_sl in ("instalado", "detectado", "ya_instalado") else "warn"),  # type: ignore[possibly-undefined]
        ("PostGIS",
         "conexión registrada" if conns_pg else "pendiente credenciales",
         "ok" if conns_pg else "warn"),
    ]

    ux.summary_box("ATLAS AI — Instalación completada", summary_rows)

    # Pendientes en modo default
    if default and not conns_pg:
        print(ux.warn("Credenciales pendientes de configurar:"))
        print(ux.info("  PostGIS → atlas-ai postgis add <alias> --host ... --user ... --password ..."))
        print(ux.info("  Obsidian → atlas-ai install obsidian  (API key + URL del plugin)"))
        ux.blank()

    print(ux.dim("  Siguiente paso recomendado: instala Obsidian (https://obsidian.md)"))
    print(ux.dim("  y configúralo con 'atlas-ai install obsidian' para activar la memoria"))
    print(ux.dim("  persistente del agente entre sesiones."))
    ux.blank()


def _print_install_report(rep: dict) -> None:
    for step in rep.get("steps", []):
        for key, value in step.items():
            if isinstance(value, dict):
                continue
            if "ya_instalado" in str(value) or "ok" in str(value) or "instaladas" in str(value):
                print(ux.ok(f"{key}: {value}"))
            elif "omitido" in str(value) or "avisar" in str(value) or "fallo" in str(value):
                print(ux.warn(f"{key}: {value}"))
            else:
                print(ux.dim(f"{key}: {value}"))
    for key, comp in (("spatialite", "SpatiaLite"), ("postgis", "PostGIS"),
                      ("obsidian", "Obsidian")):
        info = rep.get(key) or {}
        if not info:
            continue
        estado = info.get("estado", str(info))
        if estado in ("instalado", "detectado", "ya_instalado", "instalador_lanzado",
                      "configurado", "ya_configurado", "descargado"):
            print(ux.ok(f"{key}: {estado} -> {info.get('ruta') or info.get('archivo') or info.get('token') or ''}".rstrip(" -> ")))
        elif estado in ("omitido", "sin_token", "no_soportado", "solo_windows"):
            print(ux.warn(f"{key}: {estado}  {info.get('detalle', '')}"))
        else:
            print(ux.err(f"{key}: {estado}  {info.get('detalle', '')}"))
    for key in ("qgis", "arcgis"):
        info = rep.get(key) or {}
        if not info:
            continue
        if info.get("instalado"):
            print(ux.ok(f"{key}: {info.get('mensaje', 'instalado')}"))
        else:
            print(ux.warn(f"{key}: {info.get('mensaje', 'no instalado')}"))
    print()


def _cmd_brains(args) -> None:
    from atlas_ai.tools import knowledge

    if args.action == "status":
        st = knowledge.status()
        modo = ux.ok(st["modo"]) if st["modo"] == "development" else ux.warn(st["modo"])
        print(ux.rule("Cerebros de conocimiento"))
        print(f"  {ux.bold('modo'):<10} {modo}   -> guarda en {ux.bold(st['escritura'])}")
        print()
        for key in ("base", "learning"):
            info = st.get(key) or {}
            estado = ux.ok("existe") if info.get("existe") else ux.err("no existe")
            extra = ux.dim("  (SOLO LECTURA)") if info.get("solo_lectura") else ""
            print(f"  {ux.bold(key):<10} {estado}  {info.get('dir', '?')}{extra}")
            print(f"  {ux.dim('archivos'):<10} {info.get('archivos', 0)}   ({info.get('tipo', '?')})")
        legacy = knowledge.drop_legacy_external_notes()
        if legacy:
            print(ux.warn("Las carpetas de notas 'conectadas' ya no se usan; se quitaron de tu configuracion:"))
            for ruta in legacy:
                print(ux.dim(f'  {ruta}  ->  atlas-ai brains import-obsidian "{ruta}"'))
        print()
        return
    if args.action == "mode":
        rep = knowledge.set_mode(args.modo)
        if rep.get("estado") == "modo_invalido":
            print(ux.err(f"Modo inválido: {rep['modo']} (usa {rep['valido']})"))
        else:
            escritura = "cerebro BASE" if rep["modo"] == "development" else "cerebro APRENDIZAJE"
            print(ux.ok(f"Modo {rep['modo']}: los scripts guardados van al {escritura}."))
        print()
        return
    if args.action == "list":
        scripts = knowledge.list_scripts()
        brain = knowledge.writable_brain()
        print(ux.rule(f"Scripts guardados (cerebro {brain.upper()})"))
        if not scripts:
            print(ux.dim("  Sin scripts guardados todavía."))
        else:
            for sid, meta in sorted(scripts.items()):
                print(f"  {ux.bold(sid):<28} {ux.dim(str(meta.get('destino') or meta.get('origen', '')))}")
        print()
        return
    if args.action == "import-obsidian":
        from atlas_ai.brain.importer import import_markdown

        rep = import_markdown(args.ruta, layer=args.capa)
        if "error" in rep:
            print(ux.err(rep["error"]))
        else:
            print(ux.ok(f"Importados {rep['nodos']} nodos y {rep['aristas']} enlaces a la capa {rep['layer']}"))
            print(ux.dim("  " + ", ".join(f"{k}={v}" for k, v in sorted(rep["por_tipo"].items()))))
        print()
        return
    if args.action == "stats":
        from atlas_ai.tools.script_registry import learning_stats

        st = learning_stats()
        print(ux.rule("Ciclo de aprendizaje"))
        print(f"  scripts creados     {st['scripts_created']}")
        print(f"  reutilizados        {st['scripts_reused']}  ({st['reuse_pct']}%)")
        print(f"  ejecuciones totales {st['total_runs']}  ({st['runs_per_script']} por script)")
        for t in st["top"]:
            print(f"    {t['script_id']:<28} {t['runs']} uso(s)  {ux.dim(str(t['server']))}")
        if not st["scripts_created"]:
            print(ux.dim("  Aún no hay scripts guardados con validate_script(save=true)."))
        print()
        return
    if args.action == "export":
        rep = knowledge.export_brain(args.destino)
        if rep.get("estado") == "vacio":
            print(ux.warn("Cerebro BASE vacío: no hay nada que exportar."))
        else:
            print(ux.ok(f"Cerebro BASE exportado ({rep['archivos']} archivos) -> {rep['destino']}"))
            print(ux.dim("  Despliega este .zip en el entorno de producción."))
        print()
        return
    if args.action == "import":
        rep = knowledge.import_brain(args.origen)
        if rep.get("estado") == "no_encontrado":
            print(ux.err(f"Origen no encontrado: {rep['path']}"))
        elif rep.get("estado") == "no_zip":
            print(ux.err(f"'{rep['path']}' no es un .zip de cerebro válido."))
        else:
            print(ux.ok(f"Cerebro BASE importado ({rep['archivos']} archivos) desde {rep['origen']}"))
            print(ux.dim("  Fusionado en el cerebro BASE; en producción queda de solo lectura."))
        print()
        return


def _cmd_setup(args) -> None:
    from atlas_ai.tools.clients import (
        CLIENTS,
        build_client_payload,
        remove_client_config,
    )
    from atlas_ai.paths import ensure_user_environment

    ux.enable_ansi()

    # Modo list: clientes LLM y su config (antes `llm list`).
    if args.action == "list":
        rep = detect()
        configured = {n: i for n, i in rep.items() if i.get("configured")}
        print(ux.rule("Clientes LLM configurados con atlas-gateway"))
        if not configured:
            print(ux.dim("  Ninguno todavía."))
            print(ux.dim("  Configúralos con: atlas-ai setup --auto [--client <cliente>]"))
        else:
            for name, info in configured.items():
                print(f"  {ux.bold(name):<14} {ux.ok('OK')}  {info['config_existing']}  ({info['format']})")
        print()
        return

    # Modo remove: quitar el MCP atlas-gateway de la config del cliente.
    if args.remove:
        client = args.remove if isinstance(args.remove, str) else args.client
        if not client:
            print(ux.err("Indica el cliente: atlas-ai setup --remove <cliente>"))
            print()
            return
        rep = remove_client_config(client, args.target)
        if rep.get("estado") == "no_encontrado":
            print(ux.warn(f"{client}: no se encontró archivo de config."))
        elif rep.get("estado") == "no_json":
            print(ux.err(f"{client}: '{rep['path']}' no es JSON válido."))
        elif rep.get("estado") == "no_registrado":
            print(ux.dim(f"{client}: atlas-gateway no estaba registrado en {rep['path']}"))
        else:
            print(ux.ok(f"{client}: atlas-gateway eliminado de {rep['path']}"))
        print()
        return

    # Paso 1: inicializar el entorno de usuario en ~/.atlasai/ (idempotente).
    env = ensure_user_environment()
    print(ux.rule("Entorno de usuario (~/.atlasai/)"))
    print(f"  {ux.dim('perfil')} {env['profile_dir']}")
    for name, path in env["ensured"].items():
        print(f"  {ux.dim(name):<16} {path}")
    if env["created_dirs"] or env["created_files"]:
        print(ux.ok(f"  creado: {len(env['created_dirs'])} carpetas, "
                    f"{len(env['created_files'])} archivos"))
    print()

    # Modo escritura: solo con --auto (--manual o nada = solo mostrar).
    if args.auto:
        rep = autoconfigure(args.client, args.runner, args.target)
        for w in rep.get("written", []):
            for name, info in w.items():
                print(ux.ok(f"{name}: config escrito en {info['path']} "
                            f"(merged {len(info['merged_servers'])} servidor(es))"))
        for s in rep.get("skipped", []):
            for name, why in s.items():
                print(ux.err(f"{name}: {why}"))
        print()
        return

    # Modo vista (default o --manual): JSON exacto del cliente (o --manual <cliente>).
    client = args.manual if isinstance(args.manual, str) else args.client
    names = [client] if client else list(CLIENTS)
    ux.enable_ansi()
    print(ux.rule("Configuración MCP por cliente (solo vista, no escribe)"))
    for name in names:
        spec = CLIENTS[name]
        target = next((p for p in spec["targets"]() if p.exists()), spec["targets"]()[0])
        print(f"\n{ux.bold(name.upper())}  ->  {target}")
        print(ux.dim(f"  formato: {spec.get('format', 'json')} | runner: {args.runner}"))
        _print(build_client_payload(name, args.runner))
    print()
    print(ux.dim("Para ESCRIBIR el MCP en la config del cliente:  atlas-ai setup --auto [--client <cliente>]"))
    print()


def _cmd_mcp(args) -> None:
    from atlas_ai.commands import mcp_cmd

    handler = {
        "add": mcp_cmd.cmd_add,
        "list": mcp_cmd.cmd_list,
        "remove": mcp_cmd.cmd_remove,
        "update": mcp_cmd.cmd_update,
        "connect": mcp_cmd.cmd_connect,
        "disconnect": mcp_cmd.cmd_disconnect,
        "connections": mcp_cmd.cmd_connections,
    }[args.action]
    handler(args)
    if args.action in ("add", "remove", "update"):
        # Aplica el cambio en el daemon vivo sin que el usuario tenga que pedirle al LLM atlas_reload.
        _print_reload(_request_reload(), announce_missing=False)


def _cmd_skill(args) -> None:
    from atlas_ai.commands import skill_cmd

    handler = {
        "add": skill_cmd.cmd_add,
        "list": skill_cmd.cmd_list,
        "remove": skill_cmd.cmd_remove,
        "update": skill_cmd.cmd_update,
        "validate": skill_cmd.cmd_validate,
        "sync-brain": skill_cmd.cmd_sync_brain,
    }[args.action]
    handler(args)


def _cmd_gee(args) -> None:
    from atlas_ai.commands import gee_cmd

    {"status": gee_cmd.cmd_status, "login": gee_cmd.cmd_login, "project": gee_cmd.cmd_project,
     "verify": gee_cmd.cmd_verify, "logout": gee_cmd.cmd_logout}[args.action](args)


def _cmd_supabase(args) -> None:
    from atlas_ai.commands import supabase_cmd

    {"status": supabase_cmd.cmd_status, "connect": supabase_cmd.cmd_connect, "test": supabase_cmd.cmd_test,
     "disconnect": supabase_cmd.cmd_disconnect}[args.action](args)


def _cmd_migrate(args) -> None:
    from atlas_ai.commands import migrate_cmd

    migrate_cmd.cmd_migrate(args)


def _cmd_experts(args) -> None:
    from atlas_ai.commands import experts_cmd

    {"list": experts_cmd.cmd_list, "show": experts_cmd.cmd_show, "install": experts_cmd.cmd_install}[args.action](args)


def _cmd_spatialite(args) -> None:
    from atlas_ai.commands import db_cmd

    handler = {
        "add": db_cmd.spatialite_add,
        "list": db_cmd.spatialite_list,
        "remove": db_cmd.spatialite_remove,
    }[args.action]
    handler(args)


def _cmd_postgis(args) -> None:
    from atlas_ai.commands import db_cmd

    handler = {
        "add": db_cmd.postgis_add,
        "list": db_cmd.postgis_list,
        "remove": db_cmd.postgis_remove,
        "enable": db_cmd.postgis_enable,
    }[args.action]
    handler(args)


def _cmd_use(args) -> None:
    names = ["*"] if "all" in args.names else list(dict.fromkeys(args.names))
    rep = mcp_mgr.use_mcps(names, AtlasConfig())
    if "error" in rep:
        print(ux.err(rep["error"]))
        return
    print(ux.ok(f"MCPs activos: {', '.join(rep['use_mcps'])}"))
    _print_reload(_request_reload(), announce_missing=False)
    print()


def _cmd_arcgis(args) -> None:
    from atlas_ai.commands import arcgis_cmd

    {
        "install-addin": arcgis_cmd.arcgis_install,
        "uninstall-addin": arcgis_cmd.arcgis_uninstall,
        "status": arcgis_cmd.arcgis_status,
    }[args.action](args)


def _cmd_workspace(args) -> None:
    from atlas_ai.commands import workspace_cmd

    handler = {
        "create": workspace_cmd.workspace_create,
        "add": workspace_cmd.workspace_add,
        "rescan": workspace_cmd.workspace_rescan,
        "list": workspace_cmd.workspace_list,
        "remove": workspace_cmd.workspace_remove,
        "put": workspace_cmd.workspace_put,
        "files": workspace_cmd.workspace_files,
    }[args.action]
    handler(args)


def _cmd_lidar(args) -> None:
    from atlas_ai.commands import lidar_cmd

    {
        "classify": lidar_cmd.lidar_classify,
        "train": lidar_cmd.lidar_train,
        "models": lidar_cmd.lidar_models,
        "info": lidar_cmd.lidar_info,
    }[args.action](args)


def _cmd_ui(args) -> None:
    from atlas_ai.views.webui import run_server

    run_server(port=args.port)


def _cmd_update(args) -> None:
    target = getattr(args, "path", None) or "."
    if target in (".", ""):
        target = None  # default: indexa ~/.atlasai y escribe en graphify-out del perfil
    rep = graphify_mgr.update(target)
    if rep.get("code", -1) == -1:
        print(ux.err(rep.get("error", "graphify no disponible")))
        return
    if rep.get("code") == 0:
        print(ux.ok("Grafo del usuario actualizado en ~/.atlasai/graphify/graphify-out/"))
        print(f"  {ux.dim(str(rep.get('salida', ''))[:400])}")
    else:
        print(ux.warn(f"Graphify update con código {rep.get('code')}"))
        print(f"  {ux.dim(str(rep.get('salida', ''))[:400])}")


def _cmd_graphify(args) -> None:
    if args.action == "list":
        _print(graphify_mgr.status())
        return
    if args.action == "update":
        rep = graphify_mgr.update()
        if rep.get("code", -1) == -1:
            print(ux.err(rep.get("error", "graphify no disponible")))
        elif rep.get("code") == 0:
            print(ux.ok("Grafo del usuario actualizado en ~/.atlasai/graphify/graphify-out/"))
        else:
            print(ux.warn(f"Graphify update con código {rep.get('code')}"))
            print(f"  {ux.dim(str(rep.get('salida', ''))[:400])}")
        return
    plats = getattr(args, "platforms", None) or graphify_mgr.DEFAULT_PLATFORMS
    if args.action == "install":
        rep = graphify_mgr.install(plats)
    else:
        rep = graphify_mgr.uninstall(plats)
    if "error" in rep:
        print(ux.err(rep["error"]))
        return
    for res in rep.get("results", []):
        estado = "ok" if res.get("code") == 0 else "fallo"
        fn = ux.ok if res.get("code") == 0 else ux.err
        print(fn(f"graphify {args.action} '{res['platform']}': {estado}"))
        salida = (res.get("salida") or "").strip()
        if salida:
            print(f"  {ux.dim(salida[:400])}")
    print()


def _cmd_add_workspace(args) -> None:
    rep = resources.add_workspace(args.name, args.path, create=bool(getattr(args, "create", False)),
                                  utm_zone=getattr(args, "utm", "") or "", require_utm=True)
    if rep.get("estado") == "no_encontrado":
        print(ux.err(f"Carpeta no encontrada: {rep['ruta']}"))
        return
    if rep.get("estado") in ("sin_nombre", "utm_requerida"):
        print(ux.err(rep.get("detalle") or "Datos de workspace no validos"))
        return
    print(ux.ok(f"Workspace '{rep['workspace']}' cargado -> {rep['path']}"))
    print("  Catálogo: " + ", ".join(f"{k}={v}" for k, v in sorted(rep["counts"].items()) if v))
    if rep.get("project"):
        print(ux.ok(f"Proyecto registrado: .atlas/ en {rep['project']['atlas_dir']}"))
    print()


def _cmd_rescan_workspace(args) -> None:
    rep = resources.rescan_workspace(args.name)
    if rep.get("estado") == "no_registrado":
        print(ux.err(f"Workspace '{args.name}': no registrado"))
        return
    print(ux.ok(f"Workspace '{rep['workspace']}' re-escaneado"))
    print("  Catálogo: " + ", ".join(f"{k}={v}" for k, v in sorted(rep["counts"].items()) if v))
    print()


def _cmd_list_workspaces(_args) -> None:
    _print(resources.list_workspaces(AtlasConfig()))


def _cmd_rm_workspace(args) -> None:
    rep = resources.remove_workspace(args.name)
    if rep.get("estado") == "no_registrado":
        print(ux.warn(f"Workspace '{args.name}': no registrado"))
        return
    print(ux.ok(f"Workspace '{args.name}': {rep['estado']}"))
    print()


def _cmd_project_list(_args) -> None:
    ux.enable_ansi()
    plist = projects.list()
    print(ux.rule("Proyectos registrados (retomar sin recargar)"))
    if not plist:
        print(ux.dim("  Sin proyectos. Registra un workspace y Atlas creará .atlas/ + la ficha en el registro."))
        return
    for p in plist:
        counts = ", ".join(f"{k}={v}" for k, v in sorted(p.get("counts", {}).items()) if v) or "-"
        print(f"  {ux.bold(p['name']):<20} {ux.dim(p['path'])}")
        print(f"    {'atlas':<20} {p.get('atlas_dir', '-')}  [{counts}]")
    print()


def _cmd_project_resume(args) -> None:
    ux.enable_ansi()
    rep = projects.resume(args.name)
    if rep.get("estado") == "no_registrado":
        print(ux.err(f"Proyecto '{args.name}': no registrado"))
        return
    print(ux.rule(f"Proyecto: {args.name}"))
    print(f"  {ux.dim('ruta')}   {rep['path']}")
    print(f"  {ux.dim('mapa')}   {rep.get('md_path', '-')}")
    print()
    print(rep.get("markdown", "(sin markdown)")[:3000])
    print()


def _cmd_project_rm(args) -> None:
    ok = projects.remove(args.name)
    if not ok:
        print(ux.warn(f"Proyecto '{args.name}': no registrado"))
        return
    print(ux.ok(f"Proyecto '{args.name}' eliminado del registro maestro"))
    print()


def _cmd_project(args) -> None:
    {"list": _cmd_project_list, "resume": _cmd_project_resume, "rm": _cmd_project_rm}[args.action](args)


def _cmd_memory(args) -> None:
    {"search": _cmd_memory_search, "save": _cmd_memory_save}[args.action](args)


def _cmd_memory_search(args) -> None:

    from atlas_ai.brain.hooks import SOURCE_TYPES, search_memory_sync

    SOURCE_KEYS = tuple(SOURCE_TYPES)

    sources = None
    if getattr(args, "sources", None):
        sources = [s.strip() for s in args.sources.split(",") if s.strip()]
        bad = [s for s in sources if s not in SOURCE_KEYS]
        if bad:
            print(ux.err(f"Fuentes inválidas: {', '.join(bad)} (usa {', '.join(SOURCE_KEYS)})"))
            print()
            raise SystemExit(2)

    try:
        results = search_memory_sync(args.query, sources, args.limit)
    except Exception as exc:  # noqa: BLE001
        print(ux.err(f"Error buscando en memoria: {exc}"))
        print()
        raise SystemExit(1)

    ux.enable_ansi()
    print(ux.rule(f"Memoria — resultados para «{args.query}»"))
    if not results:
        print(ux.dim("  Sin resultados."))
        print()
        return
    for r in results:
        print(f"  {ux.bold(r['source']):<10} score={r['score']:<4} {ux.dim(r['layer'] + ' · ' + r['id'])}")
        print(f"    {r['title']}")
        print(f"    {ux.dim(r['snippet'])}")
        print()


def _cmd_memory_save(args) -> None:
    from atlas_ai.brain import get_brain

    topic = getattr(args, "topic", None) or " ".join(args.nota.split()[:6]) or "nota_cli"
    tags = [t.strip() for t in args.tags.split(",") if t.strip()] if getattr(args, "tags", None) else []
    try:
        node = get_brain().note(topic, args.nota, tags=tags)
    except Exception as exc:  # noqa: BLE001
        print(ux.err(f"No se pudo guardar la nota: {exc}"))
        print()
        raise SystemExit(1)
    print(ux.ok(f"Nota guardada en el cerebro ({node['layer']}): {node['id']}"))
    print()


def _cmd_gateway(args) -> None:
    {
        "status": _cmd_gateway_status,
        "stop": _cmd_gateway_stop,
        "start": _cmd_gateway_start,
        "restart": _cmd_gateway_restart,
        "reload": _cmd_gateway_reload,
    }[args.gateway_cmd](args)


def _probe_daemon_status() -> dict | None:
    """Sonda síncrona al daemon compartido (comando de control 'status');
    None si no hay ninguno vivo en el puerto configurado."""
    import asyncio

    from atlas_ai.gateway import daemon as gw_daemon

    async def _probe():
        return await gw_daemon.send_control_command(
            gw_daemon.daemon_port(), {"cmd": "status"}
        )

    try:
        resp = asyncio.run(_probe())
    except Exception:  # noqa: BLE001
        return None
    # Una respuesta {"ok": false} (token rechazado) no es un daemon "activo".
    return resp if resp and resp.get("ok") else None


def _cmd_gateway_status(_args) -> None:
    """Daemon compartido (vivo/clientes) + backends, llamadas en ejecución,
    jobs y actividad reciente.

    El gateway (atlas-gateway) corre en un proceso separado de esta CLI, sin
    memoria compartida (ver obsidian/AtlasAI/Memoria/errores_frecuentes.md) —
    por eso la parte de backends/actividad LEE el JSONL de eventos
    (core/activity_store.py); la parte de "daemon compartido" sí es una sonda
    en vivo (TCP local) porque para eso existe (ver gateway/daemon.py).
    """
    from atlas_ai.tools.gateway_activity import gateway_activity

    ux.enable_ansi()
    print(ux.rule("Gateway — estado"))

    daemon_status = _probe_daemon_status()
    if daemon_status:
        uptime_s = daemon_status.get("uptime_s")
        uptime = f", arriba {uptime_s:.0f}s" if isinstance(uptime_s, (int, float)) else ""
        print(
            ux.ok(
                f"Daemon compartido activo (pid={daemon_status.get('pid')}, "
                f"{daemon_status.get('clients', 0)} cliente(s) conectado(s){uptime})"
            )
        )
    else:
        print(ux.warn("Sin daemon compartido vivo (se arranca solo con la próxima ventana que conecte)."))

    data = gateway_activity()
    backends = data["backends"]

    if not backends:
        print(ux.warn("Sin datos aún: arranca el gateway (atlas-gateway) para ver su estado aquí."))
        print()
        return

    print(f"\n  {ux.bold('Backends')}")
    for name, info in sorted(backends.items()):
        up = info["status"] == "up"
        line = f"{name:<16} {'conectado' if up else 'caído':<10} {info.get('tools', 0)} herramientas · visto {info.get('last_seen') or '-'}"
        print(ux.ok(line) if up else ux.err(line))
        if info.get("reason"):
            print(f"    {ux.dim(info['reason'])}")
        calls = info.get("calls")
        if calls:
            calls_line = (
                f"{calls['total']} llamadas · {calls['success']} ok / "
                f"{calls['error']} error · {calls['avg_latency_ms']:.0f} ms prom."
            )
            print(f"    {ux.dim(calls_line)}")

    running = data.get("running", [])
    print(f"\n  {ux.bold('En ejecución ahora')}")
    if not running:
        print(ux.dim("  Nada en ejecución."))
    for r in running:
        print(f"  ▶ {r['tool']:<28} -> {r['server']:<16} {r['elapsed_s']:.0f}s")

    jobs = data.get("jobs", [])
    if jobs:
        print(f"\n  {ux.bold('Jobs recientes')}")
        for j in jobs[:8]:
            steps = " › ".join(f"{s_['name']}[{s_['status']}]" for s_ in j["steps"])
            dur = f" {j['duration_s']}s" if j.get("duration_s") is not None else ""
            print(f"  {j['status']:<8} {j['name']}{dur}")
            if steps:
                print(f"    {ux.dim(steps)}")

    activity = data["activity"]
    print(f"\n  {ux.bold('Actividad reciente')}")
    if not activity:
        print(ux.dim("  Sin llamadas registradas todavía."))
    for a in activity[:15]:
        mark = "✓" if a["state"] == "ok" else ("⛔" if a["state"] == "circuito abierto" else "✗")
        print(f"  {a['ts']}  {mark} {a['tool']:<28} -> {a['server']:<16} {a['duration_ms']:.0f} ms")
    print()


def _gateway_relay_pids() -> list[int]:
    """PIDs de procesos `atlas-gateway` (relays/gateways que lanzan los clientes LLM), sin el propio.
    Solo nombre de ejecutable; vacio si no se puede listar."""
    import csv
    import os
    import subprocess

    me = os.getpid()
    out: list[int] = []
    try:
        if os.name == "nt":
            res = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq atlas-gateway.exe", "/FO", "CSV", "/NH"],
                capture_output=True, text=True, timeout=15, check=False)
            for row in csv.reader(res.stdout.splitlines()):
                if len(row) > 1 and row[0].lower() == "atlas-gateway.exe" and row[1].isdigit():
                    out.append(int(row[1]))
        else:
            res = subprocess.run(["pgrep", "-x", "atlas-gateway"], capture_output=True, text=True,
                                 timeout=15, check=False)
            out = [int(x) for x in res.stdout.split() if x.isdigit()]
    except (OSError, subprocess.SubprocessError):
        return []
    return [p for p in out if p != me]


def _kill_tree(pid: int) -> bool:
    import os
    import subprocess

    try:
        if os.name == "nt":
            r = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                               timeout=30, check=False)
            return r.returncode == 0
        import signal as _signal

        os.kill(pid, _signal.SIGTERM)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def _cmd_gateway_stop(args) -> None:
    """Apaga el daemon compartido (ver _stop_daemon). Con --all cierra ADEMAS los procesos atlas-gateway que
    lanzaron los clientes LLM (relays o gateways autonomos con sus backends): el cliente los muestra como
    desconectados hasta que reinicie su MCP / abra una ventana nueva."""
    _stop_daemon(args)
    if not getattr(args, "all", False):
        remaining = _gateway_relay_pids()
        if remaining:
            print(ux.warn(
                f"Quedan {len(remaining)} proceso(s) atlas-gateway lanzados por clientes LLM (pid {', '.join(map(str, remaining))}). "
                "'stop' solo apaga el daemon compartido; esos procesos son de cada ventana de tu cliente. "
                "Usa 'atlas-ai gateway stop --all' para cerrarlos tambien."))
            print()
        return
    pids = _gateway_relay_pids()
    if not pids:
        print(ux.ok("No quedan procesos atlas-gateway."))
        print()
        return
    for pid in pids:
        if _kill_tree(pid):
            print(ux.ok(f"atlas-gateway pid={pid}: cerrado (con sus backends)."))
        else:
            print(ux.err(f"atlas-gateway pid={pid}: no se pudo cerrar."))
    print(ux.dim("  Tu cliente LLM los relanzará al reiniciar su MCP o abrir una ventana nueva."))
    print()


def _stop_daemon(_args) -> None:
    """Apaga el daemon compartido del gateway (y con él, todos los backends).
    Afecta a TODAS las ventanas conectadas -- sus relays se reconectarán
    (y relanzarán el daemon) en la siguiente llamada a una tool."""
    import asyncio

    from atlas_ai.gateway import daemon as gw_daemon

    ux.enable_ansi()
    port = gw_daemon.daemon_port()

    async def _stop():
        return await gw_daemon.send_control_command(port, {"cmd": "stop"})

    try:
        response = asyncio.run(_stop())
    except Exception:  # noqa: BLE001 - daemon caido/puerto cerrado: seguir con el fallback por PID
        response = None
    if response and response.get("ok"):
        print(ux.ok("Señal de apagado enviada al daemon compartido."))
        print()
        return

    # El puerto de control no respondió: fallback best-effort con el PID del
    # lock file (puede estar obsoleto si el daemon ya murió solo).
    lock = gw_daemon.read_lock_file()
    if not lock:
        print(ux.warn("No hay ningún daemon compartido corriendo."))
        print()
        return

    pid = lock.get("pid")
    import os

    # El lock puede estar corrupto u obsoleto: pid 0/negativo/1 en POSIX mata el
    # grupo de procesos o init, y nuestro propio pid cerraria esta CLI.
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1 or pid == os.getpid():
        print(ux.err(f"Lock del daemon con pid no válido ({pid!r}); se descarta."))
        gw_daemon.remove_lock_file()
        print()
        return
    print(ux.warn(f"El daemon no respondió por el puerto {port}; forzando cierre del pid={pid}."))
    try:
        import signal as _signal

        os.kill(pid, _signal.SIGTERM)
        print(ux.ok(f"Señal enviada al pid={pid}."))
    except (OSError, ProcessLookupError, TypeError) as exc:
        print(ux.err(f"No se pudo cerrar el pid={pid}: {exc}"))
    gw_daemon.remove_lock_file()
    print()


def _wait_daemon_down(port: int, timeout: float = 20.0) -> bool:
    import asyncio
    import time

    from atlas_ai.gateway import daemon as gw_daemon

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not asyncio.run(gw_daemon._port_accepts(port)):
            return True
        time.sleep(0.5)
    return False


def _request_reload(timeout: float = 180.0) -> dict | None:
    """Pide al daemon compartido la recarga en caliente. None si no hay daemon (o no respondio)."""
    import asyncio

    from atlas_ai.gateway import daemon as gw_daemon

    async def _go():
        return await gw_daemon.send_control_command(
            gw_daemon.daemon_port(), {"cmd": "reload"}, timeout=timeout)

    try:
        return asyncio.run(_go())
    except Exception:  # noqa: BLE001 - sin daemon / puerto cerrado
        return None


def _print_reload(resp: dict | None, *, announce_missing: bool = True) -> bool:
    """Imprime el resultado de una recarga; True si el daemon la aplico."""
    if not resp:
        if announce_missing:
            print(ux.warn("No hay daemon compartido vivo: nada que recargar. El próximo arranque del gateway "
                          "(o 'atlas-ai gateway start') ya usará la configuración nueva."))
        return False
    if not resp.get("ok"):
        print(ux.err(resp.get("error") or "El daemon rechazó la recarga."))
        return False
    rep = resp.get("reload") or {}
    parts = []
    for key, label in (("iniciados", "iniciados"), ("reiniciados", "reiniciados"), ("detenidos", "detenidos")):
        if rep.get(key):
            parts.append(f"{label}: {', '.join(rep[key])}")
    print(ux.ok("Gateway recargado" + (" — " + " · ".join(parts) if parts else " — sin cambios en los backends")
                + f" ({len(rep.get('mantenidos') or [])} sin tocar)."))
    for err in rep.get("errores") or []:
        print(ux.err(f"  backend con error: {err}"))
    return True


def _cmd_gateway_reload(_args) -> None:
    """Recarga en caliente: MCPs nuevos/quitados/cambiados y .env, SIN cortar las ventanas conectadas."""
    ux.enable_ansi()
    print(ux.rule("Gateway — recarga"))
    ok = _print_reload(_request_reload())
    if ok:
        print(ux.dim("  Si tu cliente LLM no ve las tools nuevas, reconecta su MCP o abre una conversación nueva."))
    print()


def _cmd_gateway_start(_args) -> None:
    """Levanta el daemon compartido si no hay uno (desacoplado de esta consola)."""
    import asyncio

    from atlas_ai.gateway import daemon as gw_daemon

    ux.enable_ansi()
    port = gw_daemon.daemon_port()
    if _probe_daemon_status():
        print(ux.ok(f"El daemon compartido ya está activo en el puerto {port}."))
        print()
        return
    gw_daemon.spawn_detached_daemon(port)
    print(ux.dim(f"  Arrancando el daemon en el puerto {port} y sus backends..."))
    if asyncio.run(gw_daemon.wait_for_daemon(port, timeout=45.0)):
        st = _probe_daemon_status() or {}
        print(ux.ok(f"Daemon compartido activo (pid={st.get('pid', '?')})."))
    else:
        print(ux.err("El daemon no respondió a tiempo; revisa ~/.atlasai/logs/gateway.log"))
        print()
        raise SystemExit(1)
    print()


def _cmd_gateway_restart(args) -> None:
    """stop + start: reinicia el daemon compartido (recarga código, config y backends)."""
    from atlas_ai.gateway import daemon as gw_daemon

    ux.enable_ansi()
    _stop_daemon(args)
    if not _wait_daemon_down(gw_daemon.daemon_port()):
        print(ux.err("El daemon no liberó el puerto a tiempo; usa 'atlas-ai gateway stop' y reintenta."))
        print()
        raise SystemExit(1)
    _cmd_gateway_start(args)


def _cmd_capabilities(args) -> None:
    """Cobertura de tareas GIS por tools (o búsqueda de la tool para una tarea)."""
    from atlas_ai.tools.capabilities import coverage_report, find_tool_for_task

    ux.enable_ansi()
    print(ux.rule("Capacidades de Atlas"))
    if args.query:
        matches = find_tool_for_task(" ".join(args.query), limit=6)
        if not matches:
            print(ux.warn("Sin coincidencias en el catálogo."))
        for m in matches:
            line = f"{m['task']}  ->  {m['mcp']}.{m['tool']}" if m["status"] == "available" else f"{m['task']}  ->  (gap)"
            print(ux.ok(line) if m["status"] == "available" else ux.warn(line))
            if m["hint"]:
                print(f"    {ux.dim(m['hint'])}")
        print()
        return
    rep = coverage_report()
    if args.gaps:
        print(f"\n  {ux.bold('Tareas sin tool (' + str(len(rep['gaps'])) + ')')}")
        for g in rep["gaps"]:
            print(ux.warn(f"[{g['domain']}] {g['task']}"))
            print(f"    {ux.dim(g['hint'])}")
        print()
        return
    print(f"\n  Cobertura: {rep['available']}/{rep['total_tasks']} tareas ({rep['coverage_pct']}%)\n")
    for dom, d in sorted(rep["by_domain"].items()):
        print(f"  {dom:<16} {d['available']}/{d['total']}")
    print(ux.dim("\n  atlas-ai capabilities --gaps   para ver lo que falta"))
    print()


def _cmd_report(args) -> None:
    """Genera el reporte profesional de un job (o lista los reportes). Sin LLM."""
    from atlas_ai.paths import reports_dir
    from atlas_ai.reporting.job_report import generate_job_report

    ux.enable_ansi()
    print(ux.rule("Reportes"))
    if args.job_id == "list":
        d = reports_dir()
        entries: list[tuple[float, int, Path]] = []
        for p in (d.glob("*") if d.exists() else []):
            if p.suffix not in (".pdf", ".html"):
                continue
            try:  # el archivo pudo borrarse entre el glob y el stat
                st = p.stat()
            except OSError:
                continue
            entries.append((st.st_mtime, st.st_size, p))
        entries.sort(key=lambda e: e[0], reverse=True)
        if not entries:
            print(ux.dim("  Aún no hay reportes."))
        for _mt, size, p in entries[:20]:
            print(f"  {p.name}  {ux.dim(str(size // 1024) + ' KB')}")
        print()
        return
    res = generate_job_report(args.job_id, formato=args.formato, template=args.plantilla)
    if not res["ok"]:
        print(ux.err(res["error"]))
        print()
        raise SystemExit(1)
    else:
        print(ux.ok(f"Reporte de «{res['job']}» generado"))
        print(f"    {ux.dim(res['path'])}")
    print()


def _cmd_ingest(args) -> None:
    """Convierte documentos a Markdown localmente (MarkItDown) y los guarda según
    su contenido: normas/teoría -> Docs del cerebro; procedimiento -> skill."""
    from atlas_ai.tools.ingest import ingest_many

    ux.enable_ansi()
    print(ux.rule("Ingesta de documentos"))
    kw = {"destino": args.destino}
    if args.nombre and len(args.paths) == 1:
        kw["name"] = args.nombre
    failed = 0
    for r in ingest_many(args.paths, **kw):
        if not r["ok"]:
            print(ux.err(f"{r['file']}: {r['error']}"))
            failed += 1
            continue
        destino = "skill" if r["destino"] == "skill" else "Docs del cerebro"
        auto = " (clasificado automáticamente)" if r.get("clasificado_auto") else ""
        print(ux.ok(f"{r['file']} -> {destino}{auto}"))
        print(f"    {ux.dim(r.get('path') or r.get('full_doc', ''))}")
        if r.get("section_count"):
            print(f"    {ux.dim(str(r['section_count']) + ' nota(s) por sección · modo ' + r['modo'])}")
    print()
    if failed:
        raise SystemExit(1)


def _cmd_doctor(_args) -> None:
    import importlib.util
    import logging as _logging
    import platform
    from pathlib import Path as _Path

    from atlas_ai.gateway.config import get_server_registry
    from atlas_ai.gateway.spatial import spatialite_enabled
    from atlas_ai.gateway.vault import VaultManager
    from atlas_ai.paths import obsidian_vault_dir, repo_root

    ux.enable_ansi()
    print(ux.rule("AtlasAI — Diagnóstico del sistema"))

    # --- Servidores MCP registrados (get_server_registry() ya filtra a los
    # que están 'ready' y sin token pendiente; ver ServerSpec.ready). ---
    print(f"\n  {ux.bold('Servidores MCP')}")
    try:
        servers = get_server_registry()
    except Exception as exc:  # noqa: BLE001
        print(ux.err(f"No se pudo cargar el registro de servidores: {exc}"))
        servers = []
    if not servers:
        print(ux.warn("Ningún servidor MCP registrado."))
    for spec in servers:
        entry_status = "sin entry_check" if spec.entry_check is None else (
            "existe" if spec.entry_check.exists() else "NO EXISTE"
        )
        line = f"{spec.name:<16} ready={spec.ready!s:<5} entry_check: {entry_status}"
        print(ux.ok(line) if spec.ready else ux.err(line))

    # --- Python ---
    print(f"\n  {ux.bold('Entorno Python')}")
    print(ux.ok(f"versión {platform.python_version()}"))
    print(f"    {ux.dim('ejecutable')} {sys.executable}")
    venv_dir = (repo_root() / ".venv").resolve()
    current_prefix = _Path(sys.prefix).resolve()
    in_repo_venv = current_prefix == venv_dir or venv_dir in current_prefix.parents
    if in_repo_venv:
        print(ux.ok("es el .venv del proyecto"))
    else:
        print(ux.warn(f"no parece ser el .venv del proyecto ({venv_dir})"))

    # --- Dependencias opcionales ---
    print(f"\n  {ux.bold('Dependencias opcionales')}")
    optional = {
        "weasyprint": "reportes PDF",
        "reportlab": "reportes PDF (fallback)",
        "laspy": "LiDAR",
        "rasterio": "LiDAR / remote sensing",
        "pdal": "LiDAR (motor SMRF/PMF real para classify_ground; via conda, no pip)",
        "pystac_client": "remote sensing (STAC)",
        "psutil": "telemetría opcional de la WebUI",
    }
    for mod, desc in optional.items():
        try:
            found = importlib.util.find_spec(mod) is not None
        except (ImportError, ValueError, ModuleNotFoundError):
            found = False
        line = f"{mod:<16} {desc}"
        print(ux.ok(line) if found else ux.warn(line))

    # --- Binarios externos ---
    print(f"\n  {ux.bold('Binarios externos')}")
    psql = shutil.which("psql")
    print(ux.ok(f"psql (PostGIS)  {psql}") if psql else ux.warn("psql (PostGIS)  no encontrado en PATH"))
    print(ux.ok("mod_spatialite  detectado") if spatialite_enabled()
          else ux.warn("mod_spatialite  no detectado"))

    # --- Software GIS y puertos ---
    from atlas_ai.commands import doctor_cmd

    print(f"\n  {ux.bold('Software GIS y servicios')}")
    for level, label, detail in doctor_cmd.run_checks():
        line = f"{label:<18} {detail}"
        print({"ok": ux.ok, "warn": ux.warn, "err": ux.err}[level](line))

    # --- Vault (Obsidian) ---
    print(f"\n  {ux.bold('Vault (Obsidian)')}")
    try:
        vault_root = obsidian_vault_dir()
        vm = VaultManager(_logging.getLogger("atlas.cli.doctor"), str(vault_root))
        print(ux.ok(f"raíz  {vault_root}") if vault_root.is_dir()
              else ux.err(f"raíz no existe: {vault_root}"))
        for label, d in (
            ("Logs", vm.logs_dir), ("Memoria", vm.memoria_dir),
            ("Scripts", vm.scripts_dir), ("Docs", vm.docs_dir),
        ):
            print(ux.ok(f"{label:<10} {d}") if d.is_dir() else ux.warn(f"{label:<10} falta: {d}"))
    except Exception as exc:  # noqa: BLE001
        print(ux.err(f"Error verificando vault: {exc}"))

    print()


__all__ = [name for name in globals() if name.startswith("_cmd_")]
