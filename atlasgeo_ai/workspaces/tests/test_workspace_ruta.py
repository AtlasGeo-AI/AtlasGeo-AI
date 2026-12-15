"""La carpeta de un workspace la da el usuario y nunca esta dentro del perfil (~/.atlasgeo)."""

from __future__ import annotations

from atlasgeo_ai.paths import user_home
from atlasgeo_ai.tools import resources


def test_sin_carpeta_no_se_crea(monkeypatch, tmp_path):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    rep = resources.add_workspace("demo", "", create=True, utm_zone="18S", require_utm=True)
    assert rep["estado"] == "ruta_no_valida" and "carpeta" in rep["detalle"]
    assert not (user_home() / "workspace" / "demo").exists()


def test_carpeta_dentro_del_perfil_se_rechaza(monkeypatch, tmp_path):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    dentro = user_home() / "workspace"
    rep = resources.add_workspace("demo", str(dentro), create=True, utm_zone="18S", require_utm=True)
    assert rep["estado"] == "ruta_no_valida" and "perfil" in rep["detalle"]
    assert not (dentro / "demo").exists()


def test_carpeta_del_usuario_fuera_del_perfil(monkeypatch, tmp_path):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    rep = resources.add_workspace("demo", str(tmp_path / "proyectos"), create=True, utm_zone="18S",
                                  require_utm=True)
    assert rep.get("estado") not in ("ruta_no_valida", "no_encontrado") and (tmp_path / "proyectos").is_dir()
