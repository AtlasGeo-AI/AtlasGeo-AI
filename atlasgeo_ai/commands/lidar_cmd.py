"""Comandos CLI de LiDAR (`atlasgeo lidar ...`), mismo motor que la WebUI (builtin_mcps/lidar). Subcomandos:
classify <nube> [--method ml|ground|noise|vegetation] [--model auto|<nombre>] [-o salida] [--preview] ->
clasifica; ML por defecto (sin calibrar). --preview escribe en la vista previa (carpeta temporal del sistema)
sin tocar el workspace: el resultado se abre luego en la WebUI. train <nubes clasificadas...> --name <modelo>
-> entrena un modelo ML supervisado. models -> lista los modelos guardados. info <nube> -> puntos, CRS y
clases. dem <nube> [--resolution m] [--sin-relleno] -> MDT/DSM GeoTIFF (huecos sin suelo en suave). classify
--method complete -> con el suelo hecho, ruido/edificios/vegetación y el resto 1."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from atlasgeo_ai.core import ux

_SUFFIX = {"ml": "_ml", "ground": "_ground", "noise": "_sinruido", "vegetation": "_veg", "complete": "_clases"}


def _fail(msg: str) -> None:
    print(ux.err(f"  {msg}"))
    raise SystemExit(1)


def _default_out(src: Path, method: str, preview: bool) -> str:
    if preview:
        from atlasgeo_ai.tools import lidar_stage

        return lidar_stage.stage_path(str(src), _SUFFIX[method])
    return str(src.with_name(f"{src.stem}{_SUFFIX[method]}{src.suffix or '.las'}"))


def _print_classes(rep: dict[str, Any]) -> None:
    total = rep.get("total_points") or 1
    for cls, n in sorted(rep["class_counts"].items(), key=lambda kv: int(kv[0])):
        name = rep["class_names"].get(cls, f"clase {cls}")
        print(f"    {cls:>2} {name:<12} {n:>12,}  {100.0 * n / total:5.1f}%")


def lidar_classify(args) -> None:
    src = Path(args.input)
    if not src.is_file():
        _fail(f"No existe: {src}")
    method = args.method
    out = args.output or _default_out(src, method, args.preview)
    try:
        same = Path(out).resolve() == src.resolve()
    except OSError:
        same = False
    if same:  # REGLA 3.2: nunca sobrescribir el dato original
        _fail(f"La salida coincide con la nube de entrada ({src}); elige otra ruta con -o.")
    print(ux.rule(f"LiDAR · clasificar ({method})"))
    print(ux.dim(f"  {src}  ->  {out}"))
    if method == "ml":
        from atlasgeo_ai.builtin_mcps.lidar.classify import ml

        rep = ml.classify_ml(
            str(src), out, args.model, min_building_height=args.min_building_height, smooth=not args.no_smooth,
            save_model=args.save_model or "", only_unclassified=args.only_unclassified, device=args.device,
            progress=lambda m: m and print(ux.dim(f"  {m}")),
        )
    elif method == "complete":
        from atlasgeo_ai.builtin_mcps.lidar.classify import complete

        rep = complete.complete_classes(str(src), out)
    else:
        from atlasgeo_ai.builtin_mcps.lidar.classify.ground import classify_ground_impl
        from atlasgeo_ai.builtin_mcps.lidar.classify.noise_veg import classify_noise_impl, classify_vegetation_impl

        impl = {"ground": classify_ground_impl, "noise": classify_noise_impl,
                "vegetation": classify_vegetation_impl}[method]
        rep = impl(str(src), out)
    if "error" in rep:
        _fail(rep["error"])
    print(ux.ok(f"Listo -> {rep['output_path']}"))
    if method == "complete":
        _print_classes(rep)
    elif "class_counts" in rep:
        _print_classes(rep)
        pr = rep["params"]
        print(ux.dim(f"  parámetros estimados: celda {pr['cell_m']} m · pendiente {pr['slope_tan']} · tolerancia suelo {pr['ground_tol_m']} m"))
        m = rep.get("metrics") or {}
        if m:
            print(ux.dim(f"  validación ({m.get('validation')}): F1 macro {m['macro_f1']} · exactitud {m['accuracy']}"))
        print(ux.dim(f"  confianza media {rep['mean_confidence']} · {rep['low_confidence_pct']}% dudosos · {rep['seconds']} s"))
    if args.preview:
        print(ux.dim("  Vista previa (no guardada en el workspace). Ábrela con `atlasgeo ui` > LiDAR."))
    print()


def lidar_train(args) -> None:
    from atlasgeo_ai.builtin_mcps.lidar.classify import ml

    print(ux.rule("LiDAR · entrenar modelo"))
    rep = ml.train_model([str(Path(p)) for p in args.inputs], args.name, add=not args.replace, device=args.device, progress=lambda m: m and print(ux.dim(f"  {m}")))
    if "error" in rep:
        _fail(rep["error"])
    print(ux.ok(f"Modelo '{rep['name']}' guardado -> {rep['model_path']}"))
    print(ux.dim(f"  {'añadido al existente · ' if rep.get('added_to_existing') else ''}{rep['n_clouds']} nube(s) acumuladas · {rep['n_train']:,} puntos de muestra"))
    m = rep.get("metrics") or {}
    if m:
        print(ux.dim(f"  validación ({m.get('validation')}): F1 macro {m['macro_f1']} · exactitud {m['accuracy']}"))
    print(ux.dim(f"  úsalo con: atlasgeo lidar classify <nube> --model {rep['name']}\n"))


def lidar_models(_args) -> None:
    from atlasgeo_ai.builtin_mcps.lidar.classify import ml

    print(ux.rule("LiDAR · modelos ML"))
    err = ml.deps_error()
    if err:
        _fail(err)
    g = ml.gpu_status()
    print(ux.dim(f"  dispositivo: {'GPU ' + str(g['name']) + ' (' + str(g['free_mb']) + ' MB libres)' if g['available'] else 'CPU/RAM — ' + (g['reason'] or 'sin GPU')}"))
    models = ml.list_models()
    if not models:
        print(ux.dim("  Sin modelos guardados. Crea uno con `lidar train` o `lidar classify --save-model <nombre>`."))
    for m in models:
        f1 = f"F1 {m['macro_f1']}" if m.get("macro_f1") else ""
        print(f"  {ux.bold(m['name']):<24} {m.get('created') or ''}  clases {m.get('classes')}  {f1}")
    print()


def lidar_dem(args) -> None:
    from atlasgeo_ai.builtin_mcps.lidar.raster.dem import generate_dem_impl
    from atlasgeo_ai.tools import lidar_stage

    src = Path(args.input)
    if not src.is_file():
        _fail(f"No existe: {src}")
    if not args.resolution > 0:
        _fail("--resolution debe ser > 0")
    out = args.output or lidar_stage.workspace_path(str(src), f"_{args.surface}", ".tif")
    if Path(out).exists():                          # REGLA 3.2: nunca sobrescribir
        _fail(f"Ya existe {out}; elige otra ruta con -o.")
    print(ux.rule(f"LiDAR · {args.surface.upper()} a {args.resolution:g} m"))
    print(ux.dim(f"  {src}  ->  {out}"))
    rep = generate_dem_impl(str(src), out, args.resolution, args.surface, None,
                             clean_objects=not args.sin_huellas, fill_gaps=not args.sin_relleno)
    if "error" in rep:
        _fail(rep["error"])
    print(ux.ok(f"Listo -> {rep['output_path']}  (elevación {rep['elevation_min']}..{rep['elevation_max']} m)"))
    gaps = rep.get("gaps") or {}
    if gaps.get("holes"):
        print(ux.dim(f"  huecos sin suelo rellenados en suave: {gaps['holes']} ({gaps['filled_pct']} % del MDT)"
                     + (f" · fuera de cobertura sin dato: {gaps['outside_pct']} %" if gaps.get("outside_pct") else "")))
    sp = rep.get("ground_spacing_m")
    if sp:
        print(ux.dim(f"  separación media de los puntos de suelo: {sp:.2f} m"))
        if args.resolution < sp:
            print(ux.warn(f"  La resolución es más fina que la separación del suelo: se verán facetas. Usa al menos {sp:.1f} m."))
    print()


def lidar_info(args) -> None:
    from atlasgeo_ai.builtin_mcps.lidar.points.info import las_info_impl

    rep = las_info_impl(args.input)
    if "error" in rep:
        _fail(rep["error"])
    print(ux.rule("LiDAR · info"))
    print(f"  puntos {rep['point_count']:,} · formato {rep['point_format_id']} · LAS {rep['las_version']} · EPSG {rep.get('epsg') or 'no declarado'}")
    print(f"  bbox {rep['bbox']['min']} -> {rep['bbox']['max']}")
    for cls, n in rep["classification_histogram"].items():
        print(f"    clase {cls}: {n:,}")
    print()


def lidar_commit(args) -> None:
    """Guarda un resultado de `vista_previa_lidar/` junto a su nube original (nombre unico; nunca sobrescribe)."""
    from atlasgeo_ai.tools import lidar_stage, resources
    from atlasgeo_ai.workspaces.pathguard import workspace_containing

    path = Path(args.path).expanduser().resolve()
    if not lidar_stage.is_staged(path):
        _fail("No es un resultado en vista previa (carpeta vista_previa_lidar de un workspace).")
    try:
        dest = lidar_stage.commit(str(path), args.nombre)
    except OSError as exc:
        _fail(str(exc))
    workspace = workspace_containing(dest)
    if workspace:
        resources.rescan_workspace(workspace)
    print(ux.ok(f"Guardado en {dest}"))


def lidar_discard(args) -> None:
    """Borra un resultado de la vista previa (con sus metadatos); la nube original no se toca."""
    from atlasgeo_ai.tools import lidar_stage

    try:
        origin = lidar_stage.discard(str(Path(args.path).expanduser().resolve()))
    except ValueError as exc:
        _fail(str(exc))
    print(ux.ok("Descartado" + (f"; original: {origin}" if origin else "")))
