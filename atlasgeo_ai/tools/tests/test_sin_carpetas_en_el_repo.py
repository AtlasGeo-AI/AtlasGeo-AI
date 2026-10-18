# ==============================================================================
# SCRIPT_ID: tools_sin_carpetas_en_el_repo_tests
# DESCRIPTION: El proyecto se compila y distribuye: ninguna ruta de datos de usuario (boveda, archivos del
#   cerebro BASE) puede resolver dentro del repo, ni siquiera en modo desarrollo.
# INPUTS: {}
# OUTPUTS: {"asserts": "rutas fuera del repo"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from atlasgeo_ai import paths


def test_ni_la_boveda_ni_el_base_viven_en_el_repo(monkeypatch):
    monkeypatch.setattr(paths, "is_development_repo", lambda: True)
    repo = paths.repo_root().resolve()
    for path in (paths.obsidian_vault_dir(), paths.builtin_knowledge_dir()):
        assert not path.resolve().is_relative_to(repo), f"{path} esta dentro del repo"
