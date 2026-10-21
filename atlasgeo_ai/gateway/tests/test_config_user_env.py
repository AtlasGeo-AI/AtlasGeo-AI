"""El gateway lee el .env del perfil (~/.atlasgeo/.env): con un .whl, repo_root() es site-packages y no tiene .env."""
import subprocess
import sys


def test_config_carga_el_env_del_perfil(tmp_path):
    (tmp_path / ".env").write_text("ARCPY_PYTHON_PATH=C:/ArcGIS/python.exe\n", encoding="utf-8")
    code = "import os; import atlasgeo_ai.gateway.config as c; print(c._arcgis_configured(), os.environ.get('ARCPY_PYTHON_PATH'))"
    env = {k: v for k, v in __import__("os").environ.items() if k != "ARCPY_PYTHON_PATH"}
    env["ATLASGEO_HOME"] = str(tmp_path)
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
    assert out.stdout.strip().endswith("True C:/ArcGIS/python.exe"), out.stderr
