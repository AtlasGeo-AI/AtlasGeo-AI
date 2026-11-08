# ==============================================================================
# SCRIPT_ID: qgis_skills_tests
# DESCRIPTION: read_skill: sin path traversal y solo archivos .md.
# INPUTS: {}
# OUTPUTS: {"asserts": "comportamiento del MCP de QGIS"}
# DEPENDENCIES: [pytest, mcp]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from qgis_testkit import Q, run

# ---- read_skill: sin path traversal ----------------------------------------------------------------------------
def test_read_skill_rechaza_traversal_y_no_md(monkeypatch, tmp_path):
    base = tmp_path / "skills"
    base.mkdir()
    (base / "ok.md").write_text("hola", encoding="utf-8")
    (tmp_path / "secreto.md").write_text("no", encoding="utf-8")
    (tmp_path / "datos.txt").write_text("no", encoding="utf-8")
    monkeypatch.setattr(Q.skills, "PATH_SKILLS", str(base))
    monkeypatch.setattr(Q.skills, "USER_SKILLS_PATH", str(tmp_path / "vacio"))
    assert run(Q.server.read_skill("ok.md"))["instructions"] == "hola"
    for bad in ("../secreto.md", "..\\secreto.md", str(tmp_path / "secreto.md"), "../datos.txt", "ok"):
        assert "error" in run(Q.server.read_skill(bad)), bad
