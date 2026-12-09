# ==============================================================================
# SCRIPT_ID: commands_extras_cmd
# DESCRIPTION: `atlasgeo install extras`: instala las dependencias opcionales (extras de
#   pyproject.toml) dentro del MISMO entorno en el que corre AtlasGeo.
#   - Instalado con `uv tool install` (desde el indice o desde un .whl local): reinstala la
#     herramienta desde el mismo origen con `--with <paquetes>`,
#     sumando lo que ya estaba registrado en uv-receipt.toml. Asi sobrevive a
#     `uv tool upgrade` (lo instalado con `uv pip install` se pierde al actualizar).
#   - Checkout del repo: `uv sync --inexact --extra ...`.
#   - Otro entorno (venv con pip): `uv pip install --python <este python>`.
# INPUTS: {"nombres": "list[str] extras (o separados por coma)", "all": "bool", "list": "bool", "dry_run": "bool"}
# OUTPUTS: {"exit": "0 si todo quedo instalado"}
# DEPENDENCIES: [uv, importlib.metadata]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from importlib import metadata
from pathlib import Path

PACKAGE = "atlasgeo-ai"
LOCAL_SOURCE_KEYS = ("path", "directory")   # uv-receipt.toml: instalado desde un archivo (.whl) o una carpeta

# extra -> (que desbloquea, entra en --all)
EXTRAS: dict[str, tuple[str, bool]] = {
    "lidar": ("LiDAR: nubes .las/.laz, clasificación, MDT/MDS/CHM y ML en GPU NVIDIA (laspy, lazrs, xgboost)", True),
    "lidar-pdal": ("PDAL nativo (SMRF/PMF); necesita libpdal, mejor con conda. No entra en --all", False),
    "geo": ("Scripts del LLM con geopandas, fiona, pyogrio, scipy y psycopg", True),
    "remote_sensing": ("Teledetección: búsqueda STAC (pystac-client) y rasters (rasterio)", True),
}


def _requirements() -> list[str]:
    """Requisitos con marcador `extra == "..."`, desde el metadato instalado o, en un checkout, desde pyproject.toml."""
    try:
        reqs = metadata.requires(PACKAGE) or []
    except metadata.PackageNotFoundError:
        reqs = []
    if any("extra ==" in r for r in reqs):
        return list(reqs)
    import tomllib

    from atlasgeo_ai.paths import repo_root

    pyproject = Path(repo_root()) / "pyproject.toml"
    if not pyproject.is_file():
        return []
    optional = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("project", {}).get("optional-dependencies", {})
    return [f'{dep}; extra == "{name}"' for name, deps in optional.items() for dep in deps]


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _marker_extra(marker: str) -> str | None:
    m = re.search(r'extra\s*==\s*["\'](.+?)["\']', marker)
    return _norm(m.group(1)) if m else None


def requirements_of(extra: str) -> list[str]:
    """Requisitos pip de un extra, sin el marcador (p. ej. `rasterio>=1.3.0`).

    El metadato instalado normaliza el nombre (`remote_sensing` -> `remote-sensing`)."""
    out: list[str] = []
    for r in _requirements():
        spec, _, marker = r.partition(";")
        if _marker_extra(marker) == _norm(extra):
            out.append(spec.strip())
    return out


def _dist_name(requirement: str) -> str:
    return re.split(r"[\[<>=!~ ;]", requirement, maxsplit=1)[0]


def _missing_in(requirement: str) -> list[str]:
    """Paquetes que faltan para una linea de requisito, incluidos los extras del propio paquete (`laspy[lazrs]` -> lazrs)."""
    name = _dist_name(requirement)
    try:
        metadata.version(name)
    except metadata.PackageNotFoundError:
        return [name]
    sub = re.search(r"\[(.+?)\]", requirement)
    if not sub:
        return []
    wanted = {_norm(s) for s in sub.group(1).split(",")}
    missing: list[str] = []
    for r in metadata.requires(name) or []:
        spec, _, marker = r.partition(";")
        if _marker_extra(marker) in wanted:
            missing.extend(_missing_in(spec.strip()))
    return missing


def status() -> list[dict]:
    """Estado de cada extra: que paquetes faltan en este entorno."""
    rows = []
    for name, (desc, in_all) in EXTRAS.items():
        reqs = requirements_of(name)
        missing = list(dict.fromkeys(m for r in reqs for m in _missing_in(r)))
        rows.append({"name": name, "desc": desc, "in_all": in_all, "requirements": reqs,
                     "missing": missing, "ok": bool(reqs) and not missing})
    return rows


def resolve(names: list[str], select_all: bool = False) -> list[str]:
    """Une nombres sueltos o separados por coma. Lanza ValueError si alguno no existe."""
    wanted: list[str] = []
    for n in names:
        wanted.extend(p.strip() for p in n.split(",") if p.strip())
    if select_all:
        wanted.extend(k for k, (_, in_all) in EXTRAS.items() if in_all)
    unknown = [w for w in wanted if w not in EXTRAS]
    if unknown:
        raise ValueError(f"extra desconocido: {', '.join(unknown)} (disponibles: {', '.join(EXTRAS)})")
    return list(dict.fromkeys(wanted))


def is_checkout() -> bool:
    from atlasgeo_ai.paths import is_development_repo

    return is_development_repo()


def tool_receipt() -> dict | None:
    """Registro de `uv tool install` del entorno actual (uv-receipt.toml), o None si no es un entorno de herramienta uv."""
    import tomllib

    path = Path(sys.prefix) / "uv-receipt.toml"
    if not path.is_file():
        return None
    try:
        return tomllib.loads(path.read_text(encoding="utf-8")).get("tool", {})
    except (OSError, ValueError):
        return None


def _receipt_spec(entry: dict) -> str:
    """Una entrada del registro como requisito: `nombre[extras]especificador` si viene de un indice, o
    `nombre[extras] @ file:///...` si se instalo desde un archivo local (.whl) o una carpeta. Lanza ValueError si su
    origen no se puede repetir y FileNotFoundError si el archivo local ya no esta."""
    local = next((key for key in LOCAL_SOURCE_KEYS if key in entry), None)
    unsupported = set(entry) - {"name", "specifier", "extras", "marker", *([local] if local else [])}
    if unsupported:
        raise ValueError(", ".join(sorted(unsupported)))
    extras = f"[{','.join(entry['extras'])}]" if entry.get("extras") else ""
    if local is None:
        return f"{entry['name']}{extras}{entry.get('specifier', '')}"
    source = Path(entry[local])
    if not source.exists():
        raise FileNotFoundError(str(source))
    return f"{entry['name']}{extras} @ {source.resolve().as_uri()}"


def build_tool_command(uv: str, extras: list[str], receipt: dict) -> list[str]:
    """`uv tool install` con `--with`: conserva lo ya registrado (desde el indice o desde el mismo .whl) y suma los
    paquetes de los extras pedidos."""
    entries = receipt.get("requirements") or []
    main = next((e for e in entries if _norm(e.get("name", "")) == PACKAGE), None)
    if main is None:
        raise RuntimeError("No se reconoce la instalación de la herramienta (falta atlasgeo-ai en uv-receipt.toml).")
    manual = f'uv tool install "<ruta al .whl de {PACKAGE}>[{",".join(extras)}]" --force'
    try:
        main_spec = _receipt_spec(main)
        withs = [_receipt_spec(e) for e in entries if e is not main]
    except FileNotFoundError as exc:
        raise RuntimeError(
            f"La herramienta se instaló desde {exc}, que ya no existe (se movió o se borró). Reinstala indicando "
            f"dónde está ahora: {manual}"
        ) from exc
    except ValueError as exc:
        raise RuntimeError(
            f"No se puede repetir el origen de esta instalación (campos: {exc}). Reinstala con el extra incluido: "
            f"{manual}"
        ) from exc
    new = [r for e in extras for r in requirements_of(e)]
    withs = list(dict.fromkeys([*withs, *new]))
    cmd = [uv, "tool", "install", main_spec]
    for w in withs:
        cmd += ["--with", w]
    return cmd


def build_command(extras: list[str], *, checkout: bool | None = None) -> tuple[list[str], Path | None]:
    """Comando de instalacion y carpeta de trabajo. En un checkout, `uv sync --inexact` (no borra lo demas)."""
    uv = shutil.which("uv")
    if not uv:
        raise RuntimeError("No se encontró `uv`. Instálalo desde https://docs.astral.sh/uv/ y vuelve a intentarlo.")
    if checkout is None:
        checkout = is_checkout()
    if checkout:
        from atlasgeo_ai.paths import repo_root

        cmd = [uv, "sync", "--inexact"]
        for e in extras:
            cmd += ["--extra", e]
        return cmd, Path(repo_root())
    receipt = tool_receipt()
    if receipt:
        return build_tool_command(uv, extras, receipt), None
    reqs = list(dict.fromkeys(r for e in extras for r in requirements_of(e)))
    return [uv, "pip", "install", "--python", sys.executable, *reqs], None


def install_hint(extra: str) -> str:
    """Texto para los mensajes de error de las herramientas."""
    return f"atlasgeo install extras {extra}"


def run(args) -> None:
    from atlasgeo_ai.views.cli import ux

    rows = status()
    names = list(getattr(args, "nombres", None) or [])
    select_all = bool(getattr(args, "all", False))
    if getattr(args, "list", False) or (not names and not select_all):
        print(ux.rule("Dependencias opcionales (extras)"))
        for r in rows:
            mark = ux.ok("instalado") if r["ok"] else ux.warn("faltan: " + ", ".join(r["missing"]))
            print(f"  {ux.bold(r['name']):<22} {r['desc']}")
            print(f"  {'':<14}{mark}")
        print()
        print(ux.dim("  Instala uno o varios:   atlasgeo install extras lidar geo"))
        print(ux.dim("  Instala todos:          atlasgeo install extras --all   (excepto lidar-pdal)"))
        return
    try:
        extras = resolve(names, select_all)
        cmd, cwd = build_command(extras)
    except (ValueError, RuntimeError) as exc:
        print(ux.err(str(exc)))
        raise SystemExit(2) from exc
    print(ux.dim("  $ " + " ".join(cmd)))
    if getattr(args, "dry_run", False):
        return
    code = subprocess.run(cmd, cwd=cwd).returncode
    if code:
        print(ux.err(f"La instalación falló (código {code})."))
        raise SystemExit(code)
    print(ux.ok("Extras instalados: " + ", ".join(extras)))
    if tool_receipt():
        print(ux.dim("  Quedan registrados en la herramienta: sobreviven a `uv tool upgrade atlasgeo-ai`."))
    print(ux.dim("  Reinicia el cliente LLM (o ejecuta atlasgeo_reload) para que los MCPs los vean."))
