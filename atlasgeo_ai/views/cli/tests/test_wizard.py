# ==============================================================================
# SCRIPT_ID: views_cli_wizard_tests
# DESCRIPTION: Asistente `atlasgeo init`: checklist, datos opcionales (Enter omite), --default sin preguntas,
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

from atlasgeo_ai.views.cli import ux, wizard  # noqa: E402

SC = {
    "python": "3.12.1", "uv": "uv",
    "clients": {"claude": {"bin_detected": True, "configured": False},
                "cursor": {"bin_detected": False}},
    "postgres": {"instalado": False}, "qgis": True, "arcgis": {"instalado": False}, "arcgis_addin": False,
    "metashape": None, "envi": False, "pdal": False, "gpu": False, "spatialite": True, "gee_pkg": True,
    "gee_login": False, "gee_project": "", "supabase": False, "profile": True, "docs": False,
    "git": "git", "rustgis": {"instalado": False},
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
    assert plan.selected == ["spatialite"] and plan.clients == ["claude"]


def _n(key):
    """Numero (1-based) de un componente en el checklist, para no depender del orden."""
    return str([k for k, _n_, _d in wizard.COMPONENTS].index(key) + 1)


def test_enter_omite_todos_los_datos(monkeypatch):
    # checklist: marca supabase y gee; luego Enter en cada dato
    feed(monkeypatch, [f"{_n('supabase')} {_n('gee')}", "", "", "", ""])
    plan = wizard.ask_plan(SC, default=False)
    assert {"supabase", "gee"} <= set(plan.selected)
    assert plan.clients == ["claude"] and plan.sb_ref == "" and plan.sb_token == "" and plan.gee_project == ""


def test_supabase_valida_id_y_pide_token_oculto(monkeypatch):
    feed(monkeypatch, [_n("supabase"), "", "", "abcdefghijklmnopqrst"])
    plan = wizard.ask_plan(SC, default=False)
    assert plan.sb_ref == "abcdefghijklmnopqrst" and plan.sb_token == "TOKEN-SECRETO"


def test_pendientes_con_comando_y_sin_secretos(monkeypatch, capsys):
    monkeypatch.setattr(wizard, "_base", lambda res, plan, sc: res.add("Perfil", "x", "ok"))
    plan = wizard.Plan(selected=["supabase"], sb_ref="", sb_token="TOKEN-SECRETO")
    res = wizard.execute(plan, SC)
    wizard.show_result(res)
    out = capsys.readouterr().out
    assert "TOKEN-SECRETO" not in out
    assert "atlasgeo supabase connect" in out and "atlasgeo ui" in out
    assert any(r[0] == "Supabase" and r[2] == "warn" for r in res.rows)


def test_un_componente_roto_no_corta_el_asistente(monkeypatch):
    monkeypatch.setattr(wizard, "_base", lambda res, plan, sc: None)
    monkeypatch.setattr(wizard, "_spatialite", lambda res: (_ for _ in ()).throw(RuntimeError("red")))
    monkeypatch.setattr(wizard, "_envi", lambda res: res.add("Extensión de ENVI", "ok", "ok"))
    res = wizard.execute(wizard.Plan(selected=["spatialite", "envi"]), SC)
    labels = {r[0]: r[2] for r in res.rows}
    assert labels["SpatiaLite"] == "err" and labels["Extensión de ENVI"] == "ok"
    assert (wizard.QGIS_PLUGIN, wizard.QGIS_PLUGIN_HINT) in res.pending    # QGIS detectado: el plugin se instala en QGIS


def test_escaneo_por_secciones(capsys):
    wizard.show_scan(SC)
    out = capsys.readouterr().out
    orden = [out.index(t) for t in ("1 · Software GIS", "2 · Clientes LLM", "3 · Herramientas necesarias",
                                    "4 · Nube y servicios", "5 · Piezas de AtlasGeo")]
    assert orden == sorted(orden)
    for etiqueta in ("QGIS", "Metashape", "PDAL", "claude", "uv", "Supabase", "Add-in de ArcGIS Pro"):
        assert etiqueta in out


def test_arcgis_instala_addin(monkeypatch):
    from atlasgeo_ai.commands import arcgis_cmd
    from atlasgeo_ai.tools import installer

    monkeypatch.setattr(installer, "_configure_arcgis_pro", lambda: {"instalado": True})
    monkeypatch.setattr(arcgis_cmd, "install", lambda: {"ok": True, "variant": "net8"})
    res = wizard.Result()
    wizard._arcgis(res)
    assert res.rows[0][2] == "ok" and "add-in" in res.rows[0][1]
    assert any("ArcGIS Pro" in n for n, _ in res.pending)


def test_envi_detectado_instala_la_extension_en_default(monkeypatch):
    def boom(*_a):
        raise AssertionError("no debe preguntar en --default")
    monkeypatch.setattr(builtins, "input", boom)
    plan = wizard.ask_plan({**SC, "envi": True}, default=True)
    assert "envi" in plan.selected
    assert "envi" not in wizard.ask_plan(SC, default=True).selected       # sin ENVI no se toca nada


def test_envi_instala_extension(monkeypatch):
    from atlasgeo_ai.commands import envi_cmd

    monkeypatch.setattr(envi_cmd, "install", lambda: {"ok": True, "installed_to": "x/atlasgeo_bridge.sav"})
    res = wizard.Result()
    wizard._envi(res)
    assert res.rows[0] == ("Extensión de ENVI", "instalada", "ok")
    assert any("AtlasGeo Bridge" in c for _n, c in res.pending)


def test_envi_abierto_deja_la_extension_pendiente_con_su_comando(monkeypatch):
    from atlasgeo_ai.commands import envi_cmd

    monkeypatch.setattr(envi_cmd, "install", lambda: {"ok": False, "error": "archivo en uso (¿ENVI abierto?)"})
    res = wizard.Result()
    wizard._envi(res)
    assert res.rows[0][2] == "warn"
    assert any("atlasgeo envi install-extension" in c for _n, c in res.pending)


def test_escaneo_muestra_la_extension_de_envi(capsys):
    wizard.show_scan({**SC, "envi": True, "envi_ext": False})
    out = capsys.readouterr().out
    assert "Extensión de ENVI" in out and "se instalará" in out


def test_rustgis_detectado_se_registra(monkeypatch):
    from atlasgeo_ai.tools import installer

    monkeypatch.setattr(installer, "_configure_rustgis", lambda: {"instalado": True, "cli_path": "x"})
    res = wizard.Result()
    wizard._rustgis(res)
    assert ("RustGIS", "rustgis-cli registrado", "ok") in res.rows


def test_rustgis_ausente_queda_pendiente(monkeypatch):
    from atlasgeo_ai.tools import installer

    monkeypatch.setattr(installer, "_configure_rustgis", lambda: {"instalado": False})
    res = wizard.Result()
    wizard._rustgis(res)
    assert res.rows[0][2] == "warn" and res.pending
