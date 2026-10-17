# ==============================================================================
# SCRIPT_ID: tools_env_y_cerebro_init_tests
# DESCRIPTION: Regresiones de la instalacion: (1) una ruta de Windows con espacios se escribe en el .env de forma que
#   python-dotenv la lee igual (antes "Pro\bin" se corrompia y ArcGIS Pro quedaba caido); (2) `init` no crea ni
#   escribe el cerebro BASE (carpeta de desarrollo) aunque el modo sea development.
# INPUTS: {}
# OUTPUTS: {"asserts": "valor identico; BASE intacto"}
# DEPENDENCIES: [pytest, python-dotenv]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlas_ai.tools import installer, knowledge  # noqa: E402


@pytest.mark.parametrize("value", [
    r"C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe",
    r"C:\Users\o'neil\a b\metashape.exe",
    r"C:\sin\espacios\x.exe",
    "/opt/Agisoft Metashape/metashape.sh",
])
def test_env_var_ida_y_vuelta(tmp_path, value):
    from dotenv import dotenv_values

    env = tmp_path / ".env"
    installer._write_env_var(env, "RUTA", value)
    assert dotenv_values(env)["RUTA"] == value
    installer._write_env_var(env, "RUTA", value)             # idempotente: reemplaza, no duplica
    assert env.read_text(encoding="utf-8").count("RUTA") == 1


def test_init_no_toca_el_cerebro_base(tmp_path, monkeypatch):
    base = tmp_path / "repo" / "brain_base"
    learning = tmp_path / "perfil" / "brain_learning"
    monkeypatch.setattr(knowledge, "brain_base_dir", lambda: base)
    monkeypatch.setattr(knowledge, "brain_learning_dir", lambda: learning)
    monkeypatch.setattr(knowledge, "get_mode", lambda: "development")
    monkeypatch.setattr(knowledge, "_ensure_brain_obsidian_config", lambda: {"estado": "omitido"})
    rep = knowledge.ensure_brains(include_base=False)
    assert not base.exists()
    assert learning.exists() and rep["base"]["solo_lectura"] is True
