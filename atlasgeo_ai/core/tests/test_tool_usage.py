# ==============================================================================
# SCRIPT_ID: core_tool_usage_tests
# DESCRIPTION: Contadores persistentes de uso por herramienta (ActivityStore).
# INPUTS: {}
# OUTPUTS: {"asserts": "acumulacion, orden, supervivencia a la rotacion y robustez"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from atlasgeo_ai.core.activity_store import ActivityStore, read_tool_usage


def _call(server, tool, ok=True, ms=100, ts="2026-10-10T10:00:00"):
    return {"name": "tool_called", "ts": ts,
            "payload": {"server": server, "tool": tool, "success": ok, "duration_ms": ms}}


def test_acumula_llamadas_fallos_y_latencia(tmp_path):
    st = ActivityStore(tmp_path / "workflow_events.jsonl")
    st.append(_call("qgis", "run_processing", ms=200))
    st.append(_call("qgis", "run_processing", ok=False, ms=400))
    st.append(_call("lidar", "classify_ground", ms=50))
    st.flush_usage()                                           # el volcado a disco es diferido
    rows = read_tool_usage(tmp_path / "workflow_events.jsonl")
    top = rows[0]
    assert (top["server"], top["tool"], top["calls"], top["ok"], top["fail"]) == ("qgis", "run_processing", 2, 1, 1)
    assert top["avg_ms"] == 300.0
    assert [r["tool"] for r in rows] == ["run_processing", "classify_ground"]   # mas usadas primero


def test_ignora_eventos_que_no_son_llamadas(tmp_path):
    st = ActivityStore(tmp_path / "workflow_events.jsonl")
    st.append({"name": "backend_up", "payload": {"server": "qgis", "tools": 5}})
    st.append({"name": "tool_started", "payload": {"server": "qgis", "tool": "x"}})
    assert read_tool_usage(tmp_path / "workflow_events.jsonl") == []


def test_los_contadores_sobreviven_a_la_rotacion_del_log(tmp_path):
    st = ActivityStore(tmp_path / "workflow_events.jsonl", max_bytes=300)
    for _ in range(40):
        st.append(_call("odm", "run_job"))
    st.flush_usage()
    assert st.path.stat().st_size < 3000                      # el JSONL roto
    assert read_tool_usage(tmp_path / "workflow_events.jsonl")[0]["calls"] == 40


def test_archivo_ausente_o_corrupto_no_lanza(tmp_path):
    p = tmp_path / "workflow_events.jsonl"
    assert read_tool_usage(p) == []
    (tmp_path / "tool_usage.json").write_text("{no es json", encoding="utf-8")
    assert read_tool_usage(p) == []
    st = ActivityStore(p)
    st.append(_call("qgis", "ping"))                           # se recupera y sigue contando
    st.flush_usage()
    assert read_tool_usage(p)[0]["calls"] == 1
