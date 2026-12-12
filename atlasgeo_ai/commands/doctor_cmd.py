# ==============================================================================
# SCRIPT_ID: commands_doctor_cmd
# DESCRIPTION: Comprobaciones del software GIS para `atlasgeo doctor`: ENVI (y si
#   hay otra sesion abierta), ArcGIS Pro, QGIS, PDAL, GPU y puertos del gateway y
#   la WebUI. Cada comprobacion devuelve (nivel, etiqueta, detalle) con nivel
#   "ok" | "warn" | "err"; ninguna lanza excepciones ni arranca productos.
# INPUTS: {}
# OUTPUTS: {"checks": "list[tuple[str, str, str]]"}
# DEPENDENCIES: [stdlib]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import glob
import importlib.util
import os
import shutil
import socket
import subprocess
import sys

from atlasgeo_ai.views.webui import WEBUI_DEFAULT_PORT

Check = tuple[str, str, str]


def _port_in_use(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.4):
            return True
    except OSError:
        return False


def check_envi() -> list[Check]:
    from atlasgeo_ai.builtin_mcps.envi.core import catalog, install
    from atlasgeo_ai.builtin_mcps.envi.ops.session_ops import extension_info
    from atlasgeo_ai.builtin_mcps.envi.session import bridge, procs

    exe = install.find_exe()
    if exe is None:
        return [("warn", "ENVI", "no encontrado (define ENVI_HOME o ENVI_IDL_EXE en .env si lo usas)")]
    out: list[Check] = [("ok", "ENVI", f"{exe} · {len(catalog.catalog(str(exe)))} tareas en el catalogo")]
    ext = extension_info(exe)
    if ext["extension_installed"] and "extension_hint" not in ext:
        out.append(("ok", "ENVI puente", f"extension AtlasGeo Bridge {bridge.BRIDGE_VERSION} instalada"))
    else:
        out.append(("warn", "ENVI puente", ext["extension_hint"]))
    others = procs.running(procs.ENVI_PROCS)
    if others and bridge.state()["state"] != "alive":
        pids = ", ".join(f"{o['name']} PID {o['pid']}" for o in others)
        out.append(("warn", "ENVI sesion", f"hay un ENVI abierto sin el puente ({pids}): ENVI solo admite una sesion "
                                           "por licencia; instala la extension y reinicia ENVI"))
    return out


def check_arcgis() -> list[Check]:
    from atlasgeo_ai.commands import arcgis_cmd

    v = arcgis_cmd.pro_version()
    if sys.platform != "win32":
        return [("warn", "ArcGIS Pro", "solo existe en Windows")]
    if v is None:
        return [("warn", "ArcGIS Pro", "no detectado")]
    ok = v[:2] >= arcgis_cmd.MIN_PRO
    return [("ok" if ok else "warn", "ArcGIS Pro",
             ".".join(map(str, v)) + ("" if ok else f" (el puente en vivo pide >= {'.'.join(map(str, arcgis_cmd.MIN_PRO))})"))]


def check_qgis() -> list[Check]:
    exe = shutil.which("qgis") or shutil.which("qgis-bin") or shutil.which("qgis-ltr")
    if not exe and os.name == "nt":
        hits = sorted(glob.glob(r"C:\Program Files\QGIS*\bin\qgis-bin.exe") + glob.glob(r"C:\OSGeo4W*\bin\qgis-bin.exe"))
        exe = hits[-1] if hits else None
    return [("ok", "QGIS", exe)] if exe else [("warn", "QGIS", "no detectado (el MCP de QGIS no podra conectar)")]


def check_pdal() -> list[Check]:
    try:
        from atlasgeo_ai.builtin_mcps.lidar.core import pdal_cli

        exe = pdal_cli.find_pdal_exe()
        if exe:
            return [("ok", "PDAL", f"{exe} · {pdal_cli.pdal_version(exe)}")]
    except Exception as exc:  # noqa: BLE001 - diagnostico: nunca debe romper
        return [("warn", "PDAL", f"no se pudo comprobar: {exc}")]
    return [("warn", "PDAL", "no encontrado: LiDAR usa laspy (mas lento, sin SMRF/PMF nativo)")]


def check_gpu() -> list[Check]:
    smi = shutil.which("nvidia-smi")
    has_xgb = importlib.util.find_spec("xgboost") is not None
    if smi:
        name = ""
        try:
            name = subprocess.run([smi, "--query-gpu=name", "--format=csv,noheader"], capture_output=True,
                                  text=True, timeout=10).stdout.strip().splitlines()[0]
        except (OSError, subprocess.SubprocessError, IndexError):
            pass
        return [("ok" if has_xgb else "warn", "GPU", f"{name or 'NVIDIA'}" + ("" if has_xgb else " · falta xgboost (extra lidar)"))]
    return [("warn", "GPU", "sin NVIDIA: el ML de LiDAR corre en CPU")]


def check_extras() -> list[Check]:
    """Extras opcionales (lidar, geo...): si faltan paquetes, dice que comando los instala. PDAL va aparte (check_pdal)."""
    from atlasgeo_ai.commands import extras_cmd

    out: list[Check] = []
    for row in extras_cmd.status():
        if row["name"] == "lidar-pdal":
            continue
        if row["ok"]:
            out.append(("ok", f"extra {row['name']}", "instalado"))
        else:
            out.append(("warn", f"extra {row['name']}",
                        f"faltan {', '.join(row['missing'])} (opcional): {extras_cmd.install_hint(row['name'])}"))
    return out


def check_ports(gateway_port: int | None = None, ui_port: int = WEBUI_DEFAULT_PORT) -> list[Check]:
    out: list[Check] = []
    if gateway_port is None:
        try:
            from atlasgeo_ai.gateway import daemon

            gateway_port = daemon.daemon_port()
        except Exception:  # noqa: BLE001
            gateway_port = None
    if gateway_port:
        up = _port_in_use(gateway_port)
        out.append(("ok" if up else "warn", f"Gateway :{gateway_port}", "daemon activo" if up else "no esta corriendo (se arranca con el cliente LLM)"))
    up = _port_in_use(ui_port)
    out.append(("ok" if up else "warn", f"WebUI :{ui_port}", "activa" if up else "apagada (atlasgeo ui)"))
    return out


def run_checks() -> list[Check]:
    checks: list[Check] = []
    for fn in (check_envi, check_arcgis, check_qgis, check_pdal, check_gpu, check_extras, check_ports):
        try:
            checks.extend(fn())
        except Exception as exc:  # noqa: BLE001 - una comprobacion rota no tumba el diagnostico
            checks.append(("warn", fn.__name__.replace("check_", ""), f"no se pudo comprobar: {exc}"))
    return checks

