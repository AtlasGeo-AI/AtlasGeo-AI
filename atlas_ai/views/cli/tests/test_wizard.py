# ==============================================================================
# SCRIPT_ID: views_cli_wizard_tests
# DESCRIPTION: Asistente `atlas-ai init`: checklist, datos opcionales (Enter omite), --default sin preguntas,
#   secretos nunca impresos y pendientes con su comando.
# INPUTS: {}
# OUTPUTS: {"asserts": "plan, resultado, salida"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import builtins
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from atlas_ai.views.cli import ux, wizard  # noqa: E402

SC = {
    "python": "3.12.1", "uv": "uv", "graphify": None,
    "clients": {"claude": {"bin_detected": True, "configured": False},
                "cursor": {"bin_detected": False}},
    "postgres": {"instalado": False}, "qgis": True, "arcgis": {"instalado": False},
    "pdal": False, "gee_pkg": True,
}


def feed(monkeypatch, answers):
    it = iter(answers)
    monkeypatch.setattr(builtins, "input", lambda *_a: next(it, ""))
    monkeypatch.setattr("getpass.getpass", lambda *_a: "TOKEN-SECRETO")


def test_checklist_alterna_y_enter_acepta(monkeypatch):
    items = [("a", "A", "d", True), ("b", "B", "d", True), ("c", "C", "d", False)]
    feed(monkeypatch, [""])
    assert ux.checklist("t", items) == ["a", "b"]
    feed(monkeypatch, ["2 3", ""])
    assert ux.checklist("t", items) == ["a", "c"]
    feed(monkeypatch, ["nada", ""])
    assert ux.checklist("t", items) == []


def test_default_no_pregunta(monkeypatch):
    def boom(*_a):
        raise AssertionError("no debe preguntar en --default")
    monkeypatch.setattr(builtins, "input", boom)
    plan = wizard.ask_plan(SC, default=True)
    assert plan.selected == ["graphify", "spatialite"] and plan.clients == ["claude"]


def test_enter_omite_todos_los_datos(monkeypatch):
    # checklist: marca supabase(6) y gee(7); luego Enter en cada dato
    feed(monkeypatch, ["6 7", "", "", "", ""])
    plan = wizard.ask_plan(SC, default=False)
    assert {"supabase", "gee"} <= set(plan.selected)
    assert plan.clients == ["claude"] and plan.sb_ref == "" and plan.sb_token == "" and plan.gee_project == ""


def test_supabase_valida_id_y_pide_token_oculto(monkeypatch):
    feed(monkeypatch, ["6", "", "", "abcdefghijklmnopqrst"])
    plan = wizard.ask_plan(SC, default=False)
    assert plan.sb_ref == "abcdefghijklmnopqrst" and plan.sb_token == "TOKEN-SECRETO"


def test_pendientes_con_comando_y_sin_secretos(monkeypatch, capsys):
    monkeypatch.setattr(wizard, "_base", lambda res, plan, sc: res.add("Perfil", "x", "ok"))
    plan = wizard.Plan(selected=["supabase"], sb_ref="", sb_token="TOKEN-SECRETO")
    res = wizard.execute(plan, SC)
    wizard.show_result(res)
    out = capsys.readouterr().out
    assert "TOKEN-SECRETO" not in out
    assert "atlas-ai supabase connect" in out and "atlas-ai ui" in out
    assert any(r[0] == "Supabase" and r[2] == "warn" for r in res.rows)


def test_un_componente_roto_no_corta_el_asistente(monkeypatch):
    monkeypatch.setattr(wizard, "_base", lambda res, plan, sc: None)
    monkeypatch.setattr(wizard, "_spatialite", lambda res: (_ for _ in ()).throw(RuntimeError("red")))
    monkeypatch.setattr(wizard, "_qgis", lambda res: res.add("Plugin de QGIS", "ok", "ok"))
    res = wizard.execute(wizard.Plan(selected=["spatialite", "qgis"]), SC)
    labels = {r[0]: r[2] for r in res.rows}
    assert labels["SpatiaLite"] == "err" and labels["Plugin de QGIS"] == "ok"
