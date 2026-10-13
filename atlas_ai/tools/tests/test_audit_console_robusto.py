# ==============================================================================
# SCRIPT_ID: tools_console_audit_robusto_tests
# DESCRIPTION: Auditoria del motor de jobs de la WebUI (tools/console.py):
#   subprocesos huerfanos al cancelar, lineas de salida enormes y emit() desde
#   hilos. Sin red, sin LLM; subprocesos = el propio interprete de Python.
# INPUTS: {}
# OUTPUTS: {"asserts": "cancelar un job mata su subproceso"}
# DEPENDENCIES: [pytest, atlas_ai.tools.console]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import sys
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from atlas_ai.tools import console  # noqa: E402


@pytest.fixture(autouse=True)
def _perfil_aislado(tmp_path, monkeypatch):
    """Job.emit escribe en <perfil>/logs/system.log: nunca el ~/.atlasai real."""
    monkeypatch.setenv("ATLAS_AI_HOME", str(tmp_path / "perfil"))


def test_exec_cancelado_mata_el_subproceso(tmp_path):
    latido = tmp_path / "latido con espacio.txt"
    script = tmp_path / "hijo.py"
    script.write_text(
        "import sys, time\n"
        "p = sys.argv[1]\n"
        "print('arranco', flush=True)\n"
        "while True:\n"
        "    open(p, 'w').write(str(time.time()))\n"
        "    time.sleep(0.05)\n",
        encoding="utf-8",
    )

    async def main():
        job = console.Job("t", "t")
        task = asyncio.create_task(console._exec([sys.executable, str(script), str(latido)], None, job))
        for _ in range(100):
            if latido.exists():
                break
            await asyncio.sleep(0.05)
        assert latido.exists()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(main())
    time.sleep(0.3)
    antes = latido.read_text()
    time.sleep(0.6)
    assert latido.read_text() == antes, "el subproceso siguio escribiendo: quedo huerfano"


def test_exec_linea_enorme_sin_salto_no_aborta_el_job(tmp_path):
    codigo = (
        "import sys\n"
        "sys.stdout.write('x' * 300000)\n"
        "sys.stdout.write('\\n')\n"
        "print('fin ok')\n"
    )

    async def main():
        job = console.Job("t", "t")
        rc = await asyncio.wait_for(console._exec([sys.executable, "-c", codigo], None, job), timeout=30)
        return rc, job

    rc, job = asyncio.run(main())
    assert rc == 0
    textos = [r["text"] for r in job.lines]
    assert any("fin ok" in t for t in textos)
    assert any("demasiado larga" in t for t in textos)


def test_exec_comando_inexistente_lanza_oserror_manejable(tmp_path):
    async def main():
        job = console.Job("t", "t")
        await console._exec([str(tmp_path / "no_existe.exe")], None, job)

    with pytest.raises(OSError):
        asyncio.run(main())


def test_emit_desde_hilos_numera_sin_duplicados(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS_AI_HOME", str(tmp_path / "home"))
    job = console.Job("t", "t")

    def trabajador():
        for i in range(200):
            job.emit("out", f"l{i}")

    hilos = [threading.Thread(target=trabajador) for _ in range(8)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    ns = [r["n"] for r in job.lines]
    assert len(ns) == len(set(ns))  # el deque conserva las ultimas 500, todas con n unico
    assert job._seq == 1600
