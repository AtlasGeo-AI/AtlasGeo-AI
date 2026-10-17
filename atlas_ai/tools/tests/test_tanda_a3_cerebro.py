# ==============================================================================
# SCRIPT_ID: tools_tanda_a3_cerebro_tests
# DESCRIPTION: Tests de la TANDA A3: indice de scripts en BASE (modo development),
#   uso de scripts atomico/por servidor/podado, contrato en .js y skill_kb.
# INPUTS: {}
# OUTPUTS: {"asserts": "knowledge, script_registry, sandbox, skill_kb"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlas_ai.executor.sandbox import check_contract_header  # noqa: E402
from atlas_ai.tools import knowledge, script_registry as reg, skill_kb  # noqa: E402


@pytest.fixture()
def perfil(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS_AI_HOME", str(tmp_path / "perfil"))
    return tmp_path


def test_register_validated_en_development_indexa_en_aprendizaje(perfil, monkeypatch):
    base = perfil / "base"
    monkeypatch.setattr(knowledge, "brain_base_dir", lambda: base)
    monkeypatch.setattr(knowledge, "get_mode", lambda: "development")
    src = perfil / "mi_script.py"
    src.write_text("print('hola')\n", encoding="utf-8")
    rep = knowledge.register_validated("mi_script", src, {"server": "executor"})
    assert rep["estado"] == "guardado" and rep["cerebro"] == "learning"      # el BASE no recibe scripts ni en desarrollo
    assert Path(rep["destino"]).is_file() and not (base / "Scripts" / "mi_script.py").exists()
    assert "mi_script" in knowledge.list_scripts("learning") and knowledge.list_scripts("base") == {}


def test_indice_corrupto_se_conserva_como_corrupt(perfil, monkeypatch):
    base = perfil / "base"
    monkeypatch.setattr(knowledge, "brain_base_dir", lambda: base)
    monkeypatch.setattr(knowledge, "get_mode", lambda: "development")
    idx = base / "Scripts" / "_indice_scripts.json"
    idx.parent.mkdir(parents=True)
    idx.write_text("{roto", encoding="utf-8")
    knowledge._register_script_index("base", "x", "p", {"a": 1})  # noqa: SLF001
    assert (idx.parent / "_indice_scripts.json.corrupt").read_text(encoding="utf-8") == "{roto"
    assert list(json.loads(idx.read_text(encoding="utf-8"))) == ["x"]


def test_uso_json_corrupto_se_renombra_y_no_se_pierde(perfil):
    path = reg.usage_path()
    path.parent.mkdir(parents=True)
    path.write_text("{no json", encoding="utf-8")
    reg.record_created("a", "executor")
    assert path.with_name(path.name + ".corrupt").read_text(encoding="utf-8") == "{no json"
    assert "a" in json.loads(path.read_text(encoding="utf-8"))["scripts"]
    assert not path.with_name(path.name + ".tmp").exists()


def test_mismo_id_en_dos_servidores_no_se_colapsa_y_reuse_pct_acota(perfil):
    reg.record_created("ndvi", "qgis")
    reg.record_created("ndvi", "gee")
    reg.record_run("ndvi", "qgis", success=True)
    reg.record_run("ndvi", "gee", success=False)
    reg.record_run("sin_crear", "executor", success=True)       # sin `created` (p. ej. del BASE)
    scripts = json.loads(reg.usage_path().read_text(encoding="utf-8"))["scripts"]
    assert len(scripts) == 3
    st = reg.learning_stats()
    assert st["scripts_created"] == 2 and st["scripts_reused"] == 2 and st["reuse_pct"] == 100.0


def test_versions_se_poda_a_las_ultimas_10(tmp_path):
    dest = tmp_path / "s.py"
    for i in range(14):
        dest.write_text(f"print({i})\n", encoding="utf-8")
        assert reg.archive_previous(dest, f"print({i + 100})\n") is not None
    kept = list((tmp_path / "_versions").glob("s.*.py"))
    assert len(kept) == reg.MAX_VERSIONS


def test_contrato_js_acepta_doble_barra_y_solo_encabezado():
    js = "\n".join(f"// {k}: x" for k in
                   ("SCRIPT_ID", "DESCRIPTION", "INPUTS", "OUTPUTS", "DEPENDENCIES", "EPSG_TARGET")) + "\nvar a = 1;\n"
    assert check_contract_header(js) == []
    suelto = "// SCRIPT_ID: x\nvar a = 1;\n// OUTPUTS: tarde\n"
    assert "OUTPUTS" in check_contract_header(suelto)         # un campo fuera del encabezado no cuenta


_SKILL = """---
name: {name}
description: {desc}
version: 1
actualizado: 2026-01-01
revisar_antes: 2027-01-01
confianza: alta
areas:
  - lidar
  - dem
---
"""


def test_parser_lista_de_bloque_y_bom():
    meta = skill_kb._parse_frontmatter("name: x\nareas:\n  - lidar\n  - dem\nsoftware: [a, b]\n")  # noqa: SLF001
    assert meta["areas"] == ["lidar", "dem"] and meta["software"] == ["a", "b"]
    assert skill_kb._as_list("a, b") == ["a", "b"]  # noqa: SLF001


def test_iter_skill_files_lee_frontmatter_largo(tmp_path):
    p = tmp_path / "larga.md"
    p.write_text(_SKILL.format(name="larga", desc="d" * 2000), encoding="utf-8-sig")
    assert skill_kb.iter_skill_files(tmp_path) == [p]
