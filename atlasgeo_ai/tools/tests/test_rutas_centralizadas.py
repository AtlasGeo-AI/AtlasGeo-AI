# ==============================================================================
# SCRIPT_ID: tools_rutas_centralizadas_tests
# DESCRIPTION: Las rutas del perfil salen SOLO de atlasgeo_ai/paths.py: ningun modulo arma `user_home() / "..."` ni
#   deduce ~/.atlasgeo por su cuenta. El perfil nuevo tiene en su raiz solo los archivos y carpetas permitidos, y el
#   manifiesto gateway/paths.json trae las rutas que leen los programas externos.
# INPUTS: {}
# OUTPUTS: {"asserts": "sin rutas armadas fuera de paths.py; raiz del perfil limpia"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import re
from pathlib import Path

from atlasgeo_ai import paths

PACKAGE = Path(paths.__file__).resolve().parent
ROOT_FILES = {".env", "atlasgeo_config.json", "atlasgeo_config.json.lock"}
ROOT_DIRS = {"biblioteca", "binarios", "brain_learning", "cache", "gateway", "logs", "skills", "tools", "workflows",
             "workspace"}
# Formas de armar una ruta del perfil por fuera de paths.py.
FORBIDDEN = (
    re.compile(r"user_home\(\)\s*/"),
    re.compile(r"""Path\.home\(\)\s*/\s*["']\.atlasgeo"""),
    re.compile(r"""["']ATLASGEO_HOME["']"""),
    # Un archivo fijo colgado de una zona del perfil (`logs_dir() / "x.log"`): va como funcion en paths.py. Las rutas
    # con un nombre variable (`workspace_dir() / nombre`) si pueden armarse fuera.
    re.compile(r"""\b(?:logs|cache|workflows|biblioteca|workspace|brain_learning|gateway|trash|skills)_dir\(\)\s*/\s*"""
               r"""(?:["'][^"'{}]+["']|[A-Z][A-Z0-9_]+\b)"""),
)
SOURCE_SUFFIXES = {".py", ".cs"}


def _sources() -> list[Path]:
    out = []
    for f in PACKAGE.rglob("*"):
        parts = set(f.parts)
        if f.suffix not in SOURCE_SUFFIXES or "tests" in parts or "node_modules" in parts or f.name == "paths.py":
            continue
        out.append(f)
    return out


def test_ninguna_ruta_del_perfil_se_arma_fuera_de_paths():
    offenders = []
    for f in _sources():
        text = f.read_text(encoding="utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), 1):
            if line.lstrip().startswith(("#", "//")):
                continue
            if any(p.search(line) for p in FORBIDDEN):
                offenders.append(f"{f.relative_to(PACKAGE)}:{number}: {line.strip()}")
    # Programas externos que no pueden importar paths.py: solo localizan el manifiesto con la raiz del perfil.
    external = (Path("builtin_mcps/arcgispro/addin/Module1.cs"), Path("builtin_mcps/qgis/plugin_mcp_qgis/atlas_paths.py"))
    offenders = [o for o in offenders if not o.startswith(tuple(str(e) for e in external))]
    assert not offenders, "Rutas del perfil armadas fuera de paths.py:\n" + "\n".join(offenders)


def test_perfil_nuevo_solo_tiene_lo_permitido(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.ENV_ATLASGEO_HOME, str(tmp_path / "perfil"))
    report = paths.ensure_user_environment()
    root = Path(report["profile_dir"])
    entries = {p.name for p in root.iterdir()}
    assert {p.name for p in root.iterdir() if p.is_dir()} == ROOT_DIRS
    assert entries - ROOT_DIRS <= ROOT_FILES


def test_manifiesto_trae_las_rutas_de_los_programas_externos(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.ENV_ATLASGEO_HOME, str(tmp_path / "perfil"))
    manifest = json.loads(paths.publish_layout().read_text(encoding="utf-8"))
    assert manifest["bridges"] == {p: paths.bridge_dir(p).as_posix() for p in paths.BRIDGE_PROGRAMS}
    assert manifest["tools"]["metashape"] == paths.tools_dir("metashape").as_posix()
    assert manifest["qgis"] == {"token": paths.qgis_token_path().as_posix(), "port_file": paths.qgis_port_path().as_posix()}
    assert all(Path(v).is_relative_to(paths.gateway_dir()) for v in manifest["bridges"].values())
    assert "\\" not in json.dumps(manifest)                               # sin escapes: ENVI runtime lo lee sin JSON_PARSE


def test_cada_zona_vive_dentro_de_una_carpeta_permitida(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.ENV_ATLASGEO_HOME, str(tmp_path / "perfil"))
    root = paths.user_home()
    zonas = [paths.lidar_models_dir(), paths.db_backups_dir(), paths.gee_node_dir(),
             paths.native_usage_path(), paths.trash_dir(), paths.gee_catalog_dir(), paths.metashape_catalog_path(),
             paths.launched_pids_path(), paths.qgis_token_path(), paths.colab_runtime_dir(), paths.gee_runtime_dir(),
             paths.metashape_runtime_dir(), paths.documents_dir(), paths.experts_dir()]
    for zona in zonas:
        assert zona.relative_to(root).parts[0] in ROOT_DIRS, zona
