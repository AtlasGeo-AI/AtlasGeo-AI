# ==============================================================================
# SCRIPT_ID: envi_bridge_tests
# DESCRIPTION: Tests del puente con ENVI (extension AtlasGeo Bridge) sin ENVI real: plantilla IDL, descubrimiento
#   por latido, eleccion de sesion (conectado / lanzado / otra instancia), timeout que no mata tu ENVI,
#   envi_close_session y el comando `atlasgeo envi`.
# INPUTS: {}
# OUTPUTS: {"asserts": "AtlasGeo usa tu ventana de ENVI y nunca la cierra"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from atlasgeo_ai.builtin_mcps.envi.ops import session_ops  # noqa: E402
from atlasgeo_ai.builtin_mcps.envi.session import bridge, manager, procs  # noqa: E402


@pytest.fixture()
def buzon(tmp_path, monkeypatch):
    d = tmp_path / "envi_bridge"
    d.mkdir()
    monkeypatch.setenv("ATLASGEO_ENVI_BRIDGE_DIR", str(d))
    return d


def _anunciar(d: Path, age: float = 0.0, owner: str = "extension") -> None:
    (d / "bridge.json").write_text(json.dumps({"bridge_version": bridge.BRIDGE_VERSION, "owner": owner}), encoding="utf-8")
    hb = d / "heartbeat"
    hb.write_text("1", encoding="utf-8")
    t = time.time() - age
    os.utime(hb, (t, t))


# ----------------------------- plantilla IDL -----------------------------

def test_extension_funciona_en_envi_runtime():
    """El ENVI normal (idlrt -novm envi_rt.sav) no compila .pro ni tiene librerias como JSON_PARSE/STRSPLIT, y no
    entrega eventos de widget a la extension: probado en ENVI 5.6. Solo EXECUTE + Timer.Set + rutinas del sistema."""
    src = "\n".join(line.split(";", 1)[0] if line.lstrip().startswith(";") else line
                    for line in bridge.SOURCE.read_text(encoding="utf-8").splitlines())   # sin comentarios
    assert "dsp_*.txt" in src and "req_*.txt" in src
    assert "Timer.Set" in src and "widget_control" not in src and "xmanager" not in src
    assert "execute(" in src and "resolve_routine" not in src
    for lib in ("json_parse", "strsplit", "path_sep"):
        assert lib not in src.lower()
    assert "pro atlasgeo_bridge_extensions_init" in src and "e.AddExtension" in src
    assert ".cancel" in src                                # pedidos abandonados por timeout no se ejecutan
    assert "ATLASGEO_ENVI_BRIDGE_DIR" in src               # la ruta viaja por entorno, no dentro del codigo


def test_la_rutina_con_el_nombre_del_archivo_va_al_final():
    """IDL compila un .pro hasta la rutina que se llama como el archivo: lo de despues no existiria."""
    pros = [line.split()[1].rstrip(",") for line in bridge.SOURCE.read_text(encoding="utf-8").splitlines()
            if line.startswith("pro ")]
    assert pros[-1] == "atlasgeo_bridge"


def test_version_igual_en_python_y_en_idl():
    assert f"return, '{bridge.BRIDGE_VERSION}'" in bridge.SOURCE.read_text(encoding="utf-8")


def test_sav_compilado_existe_y_es_mas_nuevo_que_el_pro():
    """Si cambias atlasgeo_bridge.pro recompila: python atlasgeo_ai/builtin_mcps/envi/bridge/build.py"""
    assert bridge.SAV.is_file() and bridge.SAV.read_bytes()[:2] == b"SR"     # firma de SAVE de IDL
    assert bridge.SAV.stat().st_mtime >= bridge.SOURCE.stat().st_mtime - 2


# ----------------------------- descubrimiento -----------------------------

def test_estado_none_alive_stale(buzon):
    assert bridge.state()["state"] == "none"
    _anunciar(buzon)
    st = bridge.state()
    assert st["state"] == "alive" and st["owner"] == "extension"
    _anunciar(buzon, age=bridge.FRESH_S + 5)
    assert bridge.state()["state"] == "stale"
    (buzon / "bridge.json").write_text("{roto", encoding="utf-8")
    assert bridge.state()["state"] == "none"


def test_bridge_json_sin_latido_es_stale(buzon):
    (buzon / "bridge.json").write_text("{}", encoding="utf-8")
    assert bridge.state() == {"state": "stale", "age_s": None}


# ----------------------------- eleccion de sesion -----------------------------

def _sin_lanzar(monkeypatch):
    lanzados = []
    monkeypatch.setattr(manager.Session, "_launch", lambda self, exe, t: lanzados.append(exe) or None)
    return lanzados


def test_con_tu_envi_conectado_no_se_abre_otro(buzon, monkeypatch):
    _anunciar(buzon)
    lanzados = _sin_lanzar(monkeypatch)
    monkeypatch.setattr(procs, "running", lambda names=procs.ENVI_PROCS, exclude=None: [{"name": "idlrt.exe", "pid": 8}])
    s = manager.Session()
    assert s.ensure(Path("idlrt.exe")) is None and lanzados == []
    assert s.mode() == "conectado"


def test_latido_fresco_sin_envi_corriendo_no_cuenta(buzon, monkeypatch):
    """ENVI recien cerrado (o matado): su ultimo latido aun es reciente, pero no queda ningun IDL -> se abre otro."""
    _anunciar(buzon)
    lanzados = _sin_lanzar(monkeypatch)
    monkeypatch.setattr(procs, "running", lambda names=procs.ENVI_PROCS, exclude=None: [])
    assert manager.Session().ensure(Path("idlrt.exe")) is None
    assert lanzados == [Path("idlrt.exe")] and bridge.state()["state"] == "none"


def test_envi_abierto_sin_puente_pide_instalar_la_extension(buzon, monkeypatch):
    lanzados = _sin_lanzar(monkeypatch)
    monkeypatch.setattr(procs, "running", lambda names=procs.ENVI_PROCS, exclude=None: [{"name": "idlrt.exe", "pid": 77}])
    err = manager.Session().ensure(Path("idlrt.exe"))
    assert err and "sin AtlasGeo Bridge" in err and "install-extension" in err and "77" in err
    assert lanzados == []


def test_envi_con_puente_ocupado_no_abre_otro(buzon, monkeypatch):
    _anunciar(buzon, age=60)
    lanzados = _sin_lanzar(monkeypatch)
    monkeypatch.setattr(procs, "running", lambda names=procs.ENVI_PROCS, exclude=None: [{"name": "idlrt.exe", "pid": 5}])
    err = manager.Session().ensure(Path("idlrt.exe"))
    assert err and "ocupado" in err and lanzados == []


def test_sin_envi_abierto_se_lanza_uno(buzon, monkeypatch):
    _anunciar(buzon, age=600)        # anuncio viejo de una sesion ya cerrada
    lanzados = _sin_lanzar(monkeypatch)
    monkeypatch.setattr(procs, "running", lambda names=procs.ENVI_PROCS, exclude=None: [])
    assert manager.Session().ensure(Path("idlrt.exe")) is None
    assert lanzados == [Path("idlrt.exe")]


# ----------------------------- pedidos y timeout -----------------------------

def test_pedido_devuelve_lineas_del_out(buzon, monkeypatch):
    _anunciar(buzon)
    s = manager.Session()
    box = buzon / "box"

    real_replace = os.replace

    def replace_y_responder(src, dst):
        real_replace(src, dst)
        Path(dst).with_suffix(".out").write_text("OUT\tx\t1\nDONE\n", encoding="utf-8")

    monkeypatch.setattr(manager.os, "replace", replace_y_responder)
    assert s.request("req_a", "printf, u, 1\n", 5.0) == ["OUT\tx\t1", "DONE"]
    assert not (box / "req_a.out").exists()


def test_timeout_en_tu_envi_no_lo_mata_y_marca_el_pedido(buzon, monkeypatch):
    _anunciar(buzon)
    matados = []
    monkeypatch.setattr(procs, "kill_tree", lambda p: matados.append(p))
    monkeypatch.setattr(procs, "running", lambda names=procs.ENVI_PROCS, exclude=None: [{"name": "idlrt.exe", "pid": 3}])
    res = manager.Session().request("req_b", "pro req_b, e, u\nend\n", 0.3)
    assert isinstance(res, str) and "sigue ocupado" in res and "no se cerro" in res
    assert (buzon / "box" / "req_b.cancel").is_file() and matados == []


def test_resultado_tardio_de_un_pedido_abandonado_se_descarta(buzon):
    box = buzon / "box"
    box.mkdir()
    (box / "req_c.cancel").write_text("", encoding="utf-8")
    (box / "req_c.out").write_text("DONE\n", encoding="utf-8")
    manager.Session._sweep(box)
    assert not (box / "req_c.out").exists() and not (box / "req_c.cancel").exists()


def test_tu_envi_cerrado_durante_el_pedido(buzon, monkeypatch):
    monkeypatch.setattr(manager, "_CLOSED_CHECK_S", 0.0)
    monkeypatch.setattr(procs, "running", lambda names=procs.ENVI_PROCS, exclude=None: [])
    assert manager.Session().request("req_d", "pro req_d, e, u\nend\n", 5.0) == manager.CLOSED_MSG


# ----------------------------- cerrar -----------------------------

def test_close_session_no_cierra_tu_envi(buzon, monkeypatch):
    _anunciar(buzon)
    monkeypatch.setattr(manager, "SESSION", manager.Session())
    res = session_ops.close_session_impl()
    assert res["closed"] is False and res["session_mode"] == "conectado" and "no la cierra" in res["note"]
    assert (buzon / "bridge.json").is_file()


def test_close_session_cierra_el_envi_que_abrio_atlasgeo(buzon, monkeypatch):
    _anunciar(buzon, owner="atlasgeo")

    class P:
        pid = 9

        def poll(self):
            return None

    matados = []
    monkeypatch.setattr(procs, "kill_tree", lambda p: matados.append(p.pid))
    s = manager.Session()
    s.proc = P()  # type: ignore[assignment]
    monkeypatch.setattr(manager, "SESSION", s)
    res = session_ops.close_session_impl()
    assert res["closed"] is True and res["session_mode"] == "lanzado" and matados == [9]
    assert not (buzon / "bridge.json").exists()


# ----------------------------- CLI `atlasgeo envi` -----------------------------

@pytest.fixture()
def envi_falso(tmp_path, monkeypatch, buzon):
    from atlasgeo_ai.builtin_mcps.envi.core import install

    exe = tmp_path / "Harris" / "ENVI56" / "IDL88" / "bin" / "bin.x86_64" / "idlrt.exe"
    monkeypatch.setattr(install, "find_exe", lambda: exe)
    monkeypatch.delenv("ENVI_HOME", raising=False)
    ext = tmp_path / "home" / ".idl" / "envi" / "extensions5_6"
    monkeypatch.setenv("ENVI_USER_EXTENSIONS_DIR", str(ext))
    return ext


def test_install_status_uninstall_extension(envi_falso, buzon):
    from atlasgeo_ai.commands import envi_cmd

    envi_falso.mkdir(parents=True)
    (envi_falso / "atlasgeo_bridge.pro").write_text("; v1\n", encoding="utf-8")   # version .pro antigua
    r = envi_cmd.install()
    assert r["ok"] and Path(r["installed_to"]) == envi_falso / "atlasgeo_bridge.sav"
    assert (envi_falso / "atlasgeo_bridge.sav").read_bytes() == bridge.SAV.read_bytes()
    assert not (envi_falso / "atlasgeo_bridge.pro").exists() and (buzon / "box").is_dir()

    st = envi_cmd.status()
    assert st["extension_installed"] and st["extension_current"] and "extension_hint" not in st
    assert st["envi_version"] == "5.6" and st["bridge_alive"] is False
    _anunciar(buzon)
    assert envi_cmd.status()["bridge_alive"] is True

    assert envi_cmd.uninstall()["removed"] is True
    assert envi_cmd.uninstall()["removed"] is False


def test_status_avisa_si_la_extension_es_de_otra_version(envi_falso):
    from atlasgeo_ai.commands import envi_cmd

    envi_falso.mkdir(parents=True)
    (envi_falso / "atlasgeo_bridge.sav").write_bytes(b"SR viejo")
    st = envi_cmd.status()
    assert st["extension_current"] is False and "install-extension" in st["extension_hint"]


def test_parser_tiene_el_comando_envi():
    from atlasgeo_ai.views.cli.parser import build_parser

    args = build_parser().parse_args(["envi", "install-extension"])
    assert args.command == "envi" and args.action == "install-extension"
