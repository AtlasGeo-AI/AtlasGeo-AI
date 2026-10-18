# ==============================================================================
# SCRIPT_ID: gateway_vault_archive_tests
# DESCRIPTION: Tests de VaultManager.archive_old_logs (Fase 8.1): comprime logs
#   .md antiguos de una boveda de prueba (tmp_path, nunca la real del repo) a
#   un .zip, borra los originales solo tras verificar integridad, actualiza el
#   indice sin dejar wikilinks rotos y es idempotente. Sin LLM.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de archive_old_logs"}
# DEPENDENCIES: [pytest, gateway.vault]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import asyncio
import logging
import os
import sys
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.gateway.vault import VaultManager  # noqa: E402


def _make_vault(tmp_path: Path) -> VaultManager:
    vault_dir = tmp_path / "vault_prueba"
    vm = VaultManager(logging.getLogger("test_vault_archive"), str(vault_dir))
    vm.ensure_structure()
    return vm


def _age_file(path: Path, days: int) -> None:
    old = time.time() - days * 86400
    os.utime(path, (old, old))


def test_archive_old_logs_comprime_y_borra(tmp_path: Path):
    vm = _make_vault(tmp_path)
    logs_dir = vm.logs_dir

    old_note = logs_dir / "20250101_000000_ejecucion_vieja.md"
    old_note.write_text("# ejecucion vieja\n\ncontenido de prueba\n", encoding="utf-8")
    _age_file(old_note, days=45)

    recent_note = logs_dir / "20990101_000000_ejecucion_reciente.md"
    recent_note.write_text("# ejecucion reciente\n\nno debe archivarse\n", encoding="utf-8")

    vm._append_index("logs", f"- [[{old_note.stem}]] — vieja (ok)")
    vm._append_index("logs", f"- [[{recent_note.stem}]] — reciente (ok)")

    count = asyncio.run(vm.archive_old_logs(older_than_days=30))

    assert count == 1
    assert not old_note.exists()
    assert recent_note.exists()

    archive_dir = logs_dir / "_archivo"
    zips = list(archive_dir.glob("*.zip"))
    assert len(zips) == 1
    with zipfile.ZipFile(zips[0]) as zf:
        assert zf.testzip() is None
        assert old_note.name in zf.namelist()

    index_text = vm._index_path("logs").read_text(encoding="utf-8")
    assert f"[[{old_note.stem}]]" not in index_text
    assert f"[[{recent_note.stem}]]" in index_text
    assert "Archivado" in index_text


def test_archive_old_logs_idempotente_sin_candidatos(tmp_path: Path):
    vm = _make_vault(tmp_path)
    # Sin ningun .md viejo en Logs/: no debe fallar ni crear nada.
    assert asyncio.run(vm.archive_old_logs(older_than_days=30)) == 0
    assert not (vm.logs_dir / "_archivo").exists()

    # Segunda corrida tras archivar: ya no hay candidatos -> tambien 0.
    note = vm.logs_dir / "20250101_000000_otra.md"
    note.write_text("# otra\n\nx\n", encoding="utf-8")
    _age_file(note, days=60)
    assert asyncio.run(vm.archive_old_logs(older_than_days=30)) == 1
    assert asyncio.run(vm.archive_old_logs(older_than_days=30)) == 0


def test_archive_old_logs_nunca_toca_memoria_ni_scripts(tmp_path: Path):
    vm = _make_vault(tmp_path)
    mem_note = vm.memoria_dir / "leccion.md"
    mem_note.write_text("# leccion\n\nno tocar\n", encoding="utf-8")
    _age_file(mem_note, days=90)

    asyncio.run(vm.archive_old_logs(older_than_days=30))

    assert mem_note.exists()
