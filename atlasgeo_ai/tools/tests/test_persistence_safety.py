# ==============================================================================
# SCRIPT_ID: tools_persistence_safety_tests
# DESCRIPTION: Tanda A (perdida de datos): config_store atomico/lock/JSON corrupto,
#   clients (.bak, JSON invalido, TOML, CRLF), JobRunner (poda), raiz de workspace
#   protegida y exit code del CLI.
# INPUTS: {}
# OUTPUTS: {"asserts": "config_store, clients, console, views.cli.main"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.tools import clients, config_store, console  # noqa: E402
from atlasgeo_ai.tools.config_store import AtlasConfig, ConfigCorruptError  # noqa: E402


@pytest.fixture()
def profile(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlasgeo_config.json")
    monkeypatch.setattr(config_store, "WORKSPACES_PATH", tmp_path / "perfil" / "workspace" / "workspaces.json")
    return tmp_path


# ------------------------------------------------------------- config_store

def test_save_es_atomico_y_no_deja_tmp(profile):
    cfg = AtlasConfig()
    cfg.add_postgis_conn("pg", host="h", port=5433)
    d = cfg.path.parent
    assert json.loads(cfg.path.read_text(encoding="utf-8"))["postgis_conns"]["pg"]["port"] == 5433
    assert not list(d.glob("*.tmp"))


def test_json_truncado_no_se_sobrescribe_con_defaults(profile):
    cfg = AtlasConfig()
    cfg.add_postgis_conn("pg", host="h")
    good = cfg.path.read_text(encoding="utf-8")
    cfg.path.write_text(good[: len(good) // 2], encoding="utf-8")   # archivo truncado
    with pytest.raises(ConfigCorruptError):
        cfg.load()
    # el original queda apartado como .corrupt-<ts> con su contenido (no se perdio)
    kept = list(cfg.path.parent.glob("atlasgeo_config.json.corrupt-*"))
    assert kept and kept[0].read_text(encoding="utf-8") == good[: len(good) // 2]
    # la instancia que fallo al leer se niega a guardar defaults encima
    with pytest.raises(ConfigCorruptError):
        cfg.save(config_store.copy.deepcopy(config_store.DEFAULT_CONFIG))
    # mutadores tampoco escriben sobre un archivo corrupto
    cfg.path.write_text("{", encoding="utf-8")
    with pytest.raises(ConfigCorruptError):
        AtlasConfig().add_spatial_db("x", path=str(profile / "a.sqlite"))


def test_workspaces_corrupto_se_aparta_y_avisa(profile):
    reg = config_store.WORKSPACES_PATH
    reg.parent.mkdir(parents=True)
    reg.write_text('{"workspaces": {"a": ', encoding="utf-8")
    with pytest.raises(ConfigCorruptError):
        AtlasConfig().register_workspace("b", path="x", slug="b", counts={})
    assert list(reg.parent.glob("workspaces.json.corrupt-*"))


def test_file_lock_es_reentrante(profile):
    p = profile / "x.json"
    with config_store.file_lock(p):
        with config_store.file_lock(p):
            config_store.atomic_write_text(p, "{}")
    assert p.read_text(encoding="utf-8") == "{}"


# ------------------------------------------------------------------ clients

PAYLOAD = {"mcpServers": {"atlasgeo-gateway": {"command": "atlasgeo-gateway", "args": []}}}


def test_json_invalido_en_una_linea_aborta_sin_tocar(tmp_path):
    f = tmp_path / "mcp.json"
    f.write_text('{"mcpServers": {"otro": ', encoding="utf-8")
    with pytest.raises(ValueError):
        clients._write_json(f, PAYLOAD)
    assert f.read_text(encoding="utf-8") == '{"mcpServers": {"otro": '
    assert not (tmp_path / "mcp.json.bak").exists()


def test_write_json_crea_bak_y_preserva_crlf(tmp_path):
    f = tmp_path / "mcp.json"
    original = '{\r\n  "mcpServers": {\r\n    "otro": {"command": "x"}\r\n  }\r\n}\r\n'
    f.write_bytes(original.encode("utf-8"))
    clients._write_json(f, PAYLOAD)
    assert (tmp_path / "mcp.json.bak").read_bytes() == original.encode("utf-8")
    raw = f.read_bytes()
    assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")
    data = json.loads(raw.decode("utf-8"))
    assert "atlasgeo-gateway" in data["mcpServers"] and "otro" in data["mcpServers"]


def test_toml_invalido_aborta_antes_de_escribir(tmp_path):
    f = tmp_path / "config.toml"
    f.write_text("[model\nbroken = ", encoding="utf-8")
    with pytest.raises(ValueError):
        clients._write_toml(f, PAYLOAD)
    assert f.read_text(encoding="utf-8") == "[model\nbroken = "


def test_toml_valido_conserva_resto_y_crlf(tmp_path):
    import tomllib

    f = tmp_path / "config.toml"
    f.write_bytes(b'model = "x"\r\n[mcp_servers.otro]\r\ncommand = "y"\r\n')
    clients._write_toml(f, PAYLOAD)
    raw = f.read_bytes()
    assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")
    data = tomllib.loads(raw.decode("utf-8"))
    assert data["model"] == "x" and "otro" in data["mcp_servers"] and "atlasgeo-gateway" in data["mcp_servers"]
    assert (tmp_path / "config.toml.bak").exists()


# ----------------------------------------------------------------- console

def test_poda_de_jobs_no_descarta_los_en_ejecucion(monkeypatch):
    async def run():
        runner = console.JobRunner()
        runner._max = 2
        gate = asyncio.Event()

        async def slow(job, p):
            await gate.wait()

        async def fast(job, p):
            return None

        monkeypatch.setitem(console.HANDLERS, "t-slow", slow)
        monkeypatch.setitem(console.HANDLERS, "t-fast", fast)
        slow_ids = [runner.start("t-slow") for _ in range(3)]
        for _ in range(4):
            runner.start("t-fast")
            await asyncio.sleep(0.01)
        assert all(runner.get(i) is not None and runner.get(i).status == "running" for i in slow_ids)
        assert len(runner._tasks) >= 3
        gate.set()
        await asyncio.sleep(0.05)

    asyncio.run(run())


def test_no_se_puede_borrar_ni_renombrar_la_raiz_del_workspace(profile, tmp_path):
    root = tmp_path / "ws"
    (root / "sub").mkdir(parents=True)
    f = root / "sub" / "a.txt"
    f.write_text("x", encoding="utf-8")
    AtlasConfig().register_workspace("ws", path=str(root), slug="ws", counts={})
    assert console._within_workspace(f, allow_root=False)
    assert not console._within_workspace(root, allow_root=False)
    assert console._within_workspace(root)            # lectura de la raiz sigue permitida
    job = console.Job("delete-file", "t")
    with pytest.raises(SystemExit):
        asyncio.run(console.h_delete_file(job, {"path": str(root)}))
    with pytest.raises(SystemExit):
        asyncio.run(console.h_rename_file(job, {"path": str(root), "new_name": "otro"}))
    assert root.exists()


def test_papelera_no_sobrescribe(profile, tmp_path):
    for i in range(2):
        f = tmp_path / f"d{i}" / "mapa.txt"
        f.parent.mkdir()
        f.write_text(f"v{i}", encoding="utf-8")
        console._move_to_trash(f)
    from atlasgeo_ai.paths import trash_dir

    trash = trash_dir()
    contents = sorted(p.read_text(encoding="utf-8") for p in trash.iterdir())
    assert contents == ["v0", "v1"]


# --------------------------------------------------------------------- CLI

def test_cli_propaga_exit_code(monkeypatch):
    pytest.importorskip("fastapi")
    from atlasgeo_ai.views.cli import main as cli_main

    def boom(_args):
        raise SystemExit(1)

    monkeypatch.setattr(cli_main, "_cmd_doctor", boom)
    with pytest.raises(SystemExit) as ei:
        cli_main._run_command("doctor", object())
    assert ei.value.code == 1

    def msg(_args):
        raise SystemExit("fallo claro")

    monkeypatch.setattr(cli_main, "_cmd_doctor", msg)
    with pytest.raises(SystemExit) as ei:
        cli_main._run_command("doctor", object())
    assert ei.value.code == 1

    monkeypatch.setattr(cli_main, "_cmd_doctor", lambda a: None)
    cli_main._run_command("doctor", object())     # sin excepcion
