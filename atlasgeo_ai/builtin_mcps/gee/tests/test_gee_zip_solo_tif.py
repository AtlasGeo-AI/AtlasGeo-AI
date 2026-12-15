"""SEC-15: de un zip descargado de Earth Engine solo se extraen los GeoTIFF (una banda por archivo)."""

from __future__ import annotations

import io
import zipfile

from atlasgeo_ai.builtin_mcps.gee.engine import transfer


def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_zip_de_varias_bandas_extrae_solo_los_tif(tmp_path, monkeypatch):
    data = _zip({"b1.tif": b"II*\x00uno", "b2.TIFF": b"II*\x00dos", "leeme.bat": b"del *", "sub/x.py": b"print()"})
    monkeypatch.setattr(transfer, "_fetch", lambda url: data)
    out = transfer._download("https://ee.test/x", str(tmp_path / "escena.tif"))
    folder = tmp_path / "escena"
    assert out["files"] == ["b1.tif", "b2.TIFF"]
    assert sorted(p.name for p in folder.rglob("*") if p.is_file()) == ["b1.tif", "b2.TIFF"]


def test_zip_con_un_solo_tif_queda_como_el_archivo_pedido(tmp_path, monkeypatch):
    monkeypatch.setattr(transfer, "_fetch", lambda url: _zip({"b1.tif": b"II*\x00uno", "otro.txt": b"x"}))
    out = transfer._download("https://ee.test/x", str(tmp_path / "escena.tif"))
    assert (tmp_path / "escena.tif").read_bytes() == b"II*\x00uno" and "output_dir" not in out
