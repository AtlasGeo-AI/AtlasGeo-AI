# ==============================================================================
# SCRIPT_ID: tools_auditoria_seguridad_tests
# DESCRIPTION: Auditoria de seguridad/robustez de atlasgeo_ai/tools: PIDs reciclados y
#   registro corrupto, uv sync en el cwd correcto,
#   configs de clientes LLM malformadas y config_store concurrente/corrupta.
# INPUTS: {}
# OUTPUTS: {"asserts": "process_control, clients, config_store"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.tools import clients, config_store, installer  # noqa: E402
from atlasgeo_ai.tools import process_control as pc  # noqa: E402


# ------------------------------------------------------------ process_control

@pytest.mark.skipif(not sys.platform.startswith("win"), reason="taskkill")
def test_pid_reciclado_no_se_mata(tmp_path):
    reg = tmp_path / "p.json"
    pc.register_pid("qgis", 4242, "qgis-bin.exe", registry=reg)
    calls: list = []

    def run(cmd, **kw):
        calls.append(cmd)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    res = pc.kill_software("qgis", run=run, registry=reg, is_recycled=lambda pid, ts: True)
    assert calls == [] and res["not_running"] == ["pid 4242"]
    assert pc.registered_pids("qgis", registry=reg) == []


def test_registro_corrupto_no_lanza_ni_acepta_pids_invalidos(tmp_path):
    reg = tmp_path / "p.json"
    reg.write_text(json.dumps({"qgis": [{"pid": "abc", "ts": "x"}, {"pid": True, "ts": 9e18},
                                        {"pid": 0, "ts": 9e18}, "basura", None,
                                        {"pid": 1, "ts": 9e18}],
                               "envi": "no-es-lista", "otro": 5}), encoding="utf-8")
    assert pc.registered_pids("qgis", registry=reg) == []
    pc.register_pid("qgis", True, registry=reg)     # bool = PID 1: rechazado
    pc.register_pid("qgis", 1, registry=reg)
    assert pc.registered_pids("qgis", registry=reg) == []
    reg.write_text("{ no json", encoding="utf-8")
    assert pc.registered_pids("qgis", registry=reg) == []


def test_registro_concurrente_no_pierde_pids(tmp_path):
    reg = tmp_path / "p.json"
    ths = [threading.Thread(target=pc.register_pid, args=("qgis", 100 + i, "x"), kwargs={"registry": reg})
           for i in range(20)]
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    assert sorted(pc.registered_pids("qgis", registry=reg)) == list(range(100, 120))


@pytest.mark.parametrize("name,unsafe", [
    ("../x.dll", True), ("a/../../x", True), ("/abs/x", True), ("C:\\x", True), ("a\\..\\b", True),
    ("sub/mod_spatialite.dll", False),
])
def test_miembros_de_archivo_inseguros(name, unsafe):
    assert installer._unsafe_member(name) is unsafe


# ------------------------------------------------------------------ clients

_CONFIGS_MALAS = [
    b"{", b"[]", b'{"mcpServers": []}', b'{"mcpServers": null}', b'{\n"mcpServers": {\n',
    b"\xff\xfe{\x00}\x00", b"\xef\xbb\xbf{}", b'{"mcpServers": {"a": }}', b"\n\n\n",
    b'{\n  "mcpServers": "x"\n}\n', b"null", b"{" * 5000, b'{"a":1}\n' * 2,
]


@pytest.mark.parametrize("contenido", _CONFIGS_MALAS)
def test_config_cliente_malformada_nunca_se_corrompe(contenido, tmp_path):
    p = tmp_path / "cfg.json"
    p.write_bytes(contenido)
    payload = clients.build_client_payload("claude")
    try:
        clients.write_client_config("claude", payload, p)
    except (ValueError, OSError):
        assert p.read_bytes() == contenido        # error controlado: archivo intacto
        return
    try:
        json.loads(contenido.decode("utf-8-sig"))
    except Exception:  # noqa: BLE001 - el original no era JSON estricto (JSONC/ajeno): no se exige
        return
    json.loads(p.read_bytes().decode("utf-8"))


# --------------------------------------------------------------- config_store

def test_config_con_secciones_de_tipo_incorrecto_no_revienta(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"skills": [], "postgis_conns": "x", "spatial_dbs": 3}), encoding="utf-8")
    cfg = config_store.AtlasConfig(p)
    for fn in (cfg.list_skills, cfg.list_postgis_conns, cfg.list_spatial_dbs):
        try:
            fn()
        except config_store.ConfigCorruptError:
            pass


def test_escrituras_concurrentes_de_config_no_pierden_datos(tmp_path):
    p = tmp_path / "c.json"
    errores: list[Exception] = []

    def w(i):
        try:
            config_store.AtlasConfig(p).register_skill(f"s{i}", path=str(tmp_path), active=True)
        except Exception as exc:  # noqa: BLE001
            errores.append(exc)

    ths = [threading.Thread(target=w, args=(i,)) for i in range(12)]
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    assert not errores
    assert len(config_store.AtlasConfig(p).list_skills()) == 12


def test_persist_reusable_sanea_el_nombre_del_servidor(tmp_path):
    from atlasgeo_ai.tools import script_registry

    root = tmp_path / "scripts"
    res = script_registry.persist_reusable(
        "print('hola mundo desde una plantilla unica 123')\n", "demo", "../..\\fuera", "d",
        runtime_root=root, register=False,
    )
    assert Path(res["path"]).resolve().is_relative_to(root.resolve())
    assert not (tmp_path / "fuera").exists()
