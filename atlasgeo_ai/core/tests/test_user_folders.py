"""Carpetas personales del usuario en un solo sitio (`paths.user_folders`), sin repetir y respetando la redireccion."""

from __future__ import annotations

from pathlib import Path

from atlasgeo_ai import paths


def test_carpetas_existentes_sin_repetir_y_en_orden(tmp_path, monkeypatch):
    for name in ("Documentos", "Desktop", "Descargas", "Music"):
        (tmp_path / name).mkdir()
    redirigida = tmp_path / "otra_unidad" / "Docs"
    redirigida.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(paths, "_windows_folder", lambda csidl: redirigida if csidl == paths._CSIDL_PERSONAL else None)
    got = paths.user_folders()
    assert got == [(tmp_path / n).resolve() if n != "Docs" else redirigida.resolve()
                   for n in ("Desktop", "Docs", "Documentos", "Descargas", "Music")]
    assert paths.user_documents_dir() == redirigida


def test_documentos_sin_windows(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(paths, "_windows_folder", lambda csidl: None)
    assert paths.user_documents_dir() == tmp_path / "Documents"
