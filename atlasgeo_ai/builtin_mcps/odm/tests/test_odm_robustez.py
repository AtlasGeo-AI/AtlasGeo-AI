# ==============================================================================
# SCRIPT_ID: odm_robustez_tests
# DESCRIPTION: Auditoria de seguridad/robustez del cliente NodeODM: esquemas de URL
#   hostiles (file://), nombres de archivo que rompen el multipart, subcarpetas
#   con nombre de imagen, zip/destino invalidos y cortes de red a mitad.
# INPUTS: {}
# OUTPUTS: {"asserts": "el cliente devuelve errores claros y no lee archivos locales"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import io
import socket
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from atlasgeo_ai.builtin_mcps.odm import server as odm  # noqa: E402


def run(coro):
    return asyncio.run(coro)


@pytest.mark.parametrize("hostil", ["file:///C:/Windows/win.ini#", "ftp://x/y", "gopher://x", "javascript:alert(1)"])
def test_odm_url_solo_http(hostil):
    """urllib abriria file:// y devolveria el archivo local por get_task_output (LFI)."""
    with pytest.raises(ValueError, match="http"):
        run(odm.get_task_output("abc", 0, hostil))
    with pytest.raises(ValueError, match="http"):
        run(odm.list_tasks(hostil))


def test_env_odm_url_hostil_tambien_se_rechaza(monkeypatch):
    monkeypatch.setenv("ODM_URL", "file:///etc/passwd#")
    with pytest.raises(ValueError):
        run(odm.get_task_status("abc"))


def test_token_no_aparece_en_el_error_de_conexion(monkeypatch):
    monkeypatch.setenv("ODM_TOKEN", "TOKEN-SECRETO-123")
    res = run(odm.get_task_status("x", "http://127.0.0.1:9"))
    assert "error" in res and "TOKEN-SECRETO-123" not in str(res)


def test_multipart_neutraliza_comillas_y_saltos_en_nombres(tmp_path):
    # En Windows no se puede crear un archivo con comillas: se simula escribiendo directo.
    buf = io.BytesIO()
    f = tmp_path / "ok.jpg"
    f.write_bytes(b"x")
    odm._write_multipart(buf, {'na"me\r\nX-Evil: 1': "v"}, [str(f)])
    body = buf.getvalue().decode("utf-8", "replace")
    assert 'X-Evil' in body                      # el texto sigue, pero ya sin salto de linea ni comilla
    assert 'name="na_me__X-Evil: 1"' in body
    assert "\r\nX-Evil" not in body


def test_subcarpeta_con_nombre_de_imagen_no_rompe_la_subida(tmp_path):
    (tmp_path / "carpeta.jpg").mkdir()
    (tmp_path / "real.jpg").write_bytes(b"jpg")
    res = run(odm.start_reconstruction(str(tmp_path), "http://127.0.0.1:9"))
    # Sin NodeODM: llega hasta la conexion (error de red), NO a una excepcion IsADirectoryError.
    assert "No se pudo conectar" in res["error"]


def test_solo_subcarpetas_no_cuenta_como_imagenes(tmp_path):
    (tmp_path / "carpeta.jpg").mkdir()
    assert "No se encontraron" in run(odm.start_reconstruction(str(tmp_path), "http://127.0.0.1:9"))["error"]


def test_foto_borrada_durante_la_subida_da_error_claro(tmp_path, monkeypatch):
    (tmp_path / "a.jpg").write_bytes(b"x")

    def boom(*a, **k):
        raise PermissionError("acceso denegado")

    monkeypatch.setattr(odm, "_upload_task", boom)
    res = run(odm.start_reconstruction(str(tmp_path), "http://127.0.0.1:9"))
    assert "error" in res and "acceso denegado" in res["error"]


def test_lectura_cortada_a_mitad_en_get_text_no_lanza(monkeypatch):
    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            raise socket.timeout("timed out")

    monkeypatch.setattr(odm.urlrequest, "urlopen", lambda *a, **k: Resp())
    res = run(odm.get_task_output("abc", 0, "http://127.0.0.1:9"))
    assert "error" in res and "timed out" in res["error"]


def test_respuesta_no_json_da_error_no_excepcion(monkeypatch):
    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b"<html>proxy corporativo</html>"

    monkeypatch.setattr(odm.urlrequest, "urlopen", lambda *a, **k: Resp())
    assert "error" in run(odm.get_task_status("abc", "http://127.0.0.1:9"))


def test_download_con_destino_invalido_devuelve_error(monkeypatch, tmp_path):
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a.txt", b"hola")

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(odm.urlrequest, "urlopen", lambda *a, **k: Resp(buf.getvalue()))
    ocupado = tmp_path / "archivo"
    ocupado.write_text("soy un archivo, no una carpeta", encoding="utf-8")
    res = run(odm.download_outputs("abc", str(ocupado), "http://127.0.0.1:9"))
    assert "error" in res


def test_zip_corrupto_no_deja_basura_ni_lanza(monkeypatch, tmp_path):
    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(odm.urlrequest, "urlopen", lambda *a, **k: Resp(b"PK\x03\x04basura"))
    res = run(odm.download_outputs("abc", str(tmp_path / "o"), "http://127.0.0.1:9"))
    assert "ZIP" in res["error"]
