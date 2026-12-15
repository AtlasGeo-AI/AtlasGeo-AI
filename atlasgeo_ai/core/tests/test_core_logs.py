"""Registro central: cada registro llega al archivo de su servidor, sin duplicarse y sin romper si no hay disco."""

import logging

import pytest

from atlasgeo_ai import paths
from atlasgeo_ai.core import logs
from atlasgeo_ai.paths import builtin_mcps_dir, repo_root


@pytest.fixture
def log_folder(tmp_path, monkeypatch):
    """Carpeta de logs temporal, cache de archivos limpia y logger raiz restaurado al terminar."""
    monkeypatch.setenv(paths.ENV_LOGS_PATH, str(tmp_path))
    monkeypatch.setattr(logs, "_files", {})
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    yield tmp_path
    for handler in logs._files.values():
        if handler is not None:
            handler.close()
    root.handlers[:] = handlers
    root.setLevel(level)


def _record(pathname, level=logging.INFO, msg="mensaje", **extra):
    record = logging.LogRecord("prueba", level, str(pathname), 1, msg, None, None)
    record.__dict__.update(extra)
    return record


def _read(folder, server):
    path = folder / f"{server}.log"
    return path.read_text(encoding="utf-8") if path.exists() else ""


def test_el_servidor_sale_de_la_carpeta_del_modulo(log_folder):
    router = logs.ServerLogRouter()
    router.handle(_record(builtin_mcps_dir() / "lidar" / "classify" / "ground.py", msg="suelo listo"))
    assert "suelo listo" in _read(log_folder, "lidar")


def test_el_servidor_explicito_manda_sobre_la_ruta(log_folder):
    router = logs.ServerLogRouter()
    router.handle(_record(builtin_mcps_dir() / "server_kit.py", msg="tool ok", server="metashape"))
    assert "tool ok" in _read(log_folder, "metashape")


def test_terceros_solo_dejan_avisos_en_el_servidor_por_defecto(log_folder, tmp_path):
    router = logs.ServerLogRouter(default_server="gateway")
    tercero = tmp_path / "site-packages" / "httpx" / "client.py"
    router.handle(_record(tercero, msg="peticion normal"))
    router.handle(_record(tercero, level=logging.WARNING, msg="peticion lenta"))
    contenido = _read(log_folder, "gateway")
    assert "peticion lenta" in contenido and "peticion normal" not in contenido


def test_codigo_propio_fuera_de_un_servidor_va_al_servidor_por_defecto(log_folder):
    router = logs.ServerLogRouter(default_server="gateway")
    router.handle(_record(repo_root() / "atlasgeo_ai" / "gateway" / "router.py", msg="ruta lista"))
    assert "ruta lista" in _read(log_folder, "gateway")


def test_sin_servidor_por_defecto_no_se_escribe_archivo(log_folder):
    logs.ServerLogRouter().handle(_record(repo_root() / "atlasgeo_ai" / "tools" / "ingest.py"))
    assert not any(log_folder.iterdir())


def test_handler_del_paquete_y_raiz_no_duplican(log_folder):
    logs.setup_process_logging("gateway")
    logging.getLogger("atlasgeo_ai.builtin_mcps.lidar.server").info("una sola vez", extra={"server": "lidar"})
    assert _read(log_folder, "lidar").count("una sola vez") == 1
    assert "una sola vez" not in _read(log_folder, "gateway")


def test_setup_es_idempotente(log_folder):
    logs.setup_process_logging("gateway")
    logs.setup_process_logging("gateway")
    routers = [h for h in logging.getLogger().handlers if isinstance(h, logs.ServerLogRouter)]
    assert len(routers) == 1


def test_perfil_sin_escritura_no_revienta(log_folder, monkeypatch, capsys):
    def boom(*a, **k):
        raise PermissionError("solo lectura")

    monkeypatch.setattr(logs.Path, "mkdir", boom)
    router = logs.ServerLogRouter()
    router.handle(_record(builtin_mcps_dir() / "lidar" / "server.py", level=logging.ERROR, msg="fallo de red"))
    err = capsys.readouterr().err
    assert "sin log en archivo" in err and "fallo de red" in err


def test_system_log_guarda_la_linea_tal_cual_y_sigue_logs_path(log_folder):
    """system.log (jobs de la WebUI) va a la misma carpeta que los logs de los servidores y el linaje (LOGS_PATH)."""
    logs.write_system_line("[12:00:00] [ok] listo\n")
    assert paths.logs_dir() == log_folder
    assert (log_folder / "system.log").read_text(encoding="utf-8") == "[12:00:00] [ok] listo\n"


def test_tail_lines_lee_solo_la_cola(tmp_path):
    from atlasgeo_ai.core.fsutil import tail_lines

    log = tmp_path / "a.log"
    log.write_text("".join(f"linea {i}\n" for i in range(5000)), encoding="utf-8")
    assert tail_lines(log, 3, block=64) == ["linea 4997", "linea 4998", "linea 4999"]
    assert tail_lines(log, 0) == [] and tail_lines(tmp_path / "no.log", 5) == []
