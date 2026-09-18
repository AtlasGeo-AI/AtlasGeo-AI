# ==============================================================================
# SCRIPT_ID: reporting_job_report_tests
# DESCRIPTION: Tests del reporte automatico por job (F3): contenido del reporte
#   (resumen, pasos, productos con imagen/CSV/GeoJSON, linaje), busqueda de jobs
#   en el registro de eventos, auto-reporte del JobOrchestrator, endpoint y vista
#   de la WebUI. Sin LLM ni tocar el perfil real.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de reporting.job_report"}
# DEPENDENCIES: [pytest, reporting.job_report, core.job_orchestrator]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import base64
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlas_ai.core.activity_store import ActivityStore  # noqa: E402
from atlas_ai.core.event_bus import EventBus  # noqa: E402
from atlas_ai.core.job_orchestrator import JobOrchestrator  # noqa: E402
from atlas_ai.reporting import job_report  # noqa: E402

PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def _job(tmp_path: Path) -> dict:
    (tmp_path / "ndvi.png").write_bytes(PNG_1X1)
    (tmp_path / "stats.csv").write_text("clase,area\nbosque,10\nagua,3\n", encoding="utf-8")
    (tmp_path / "zona.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": {}, "geometry": {"type": "Point", "coordinates": [-77.0, -12.0]}}]}),
        encoding="utf-8",
    )
    return {
        "id": "abc123", "name": "validar_script:ndvi", "status": "success",
        "started_at": "2026-09-18 10:00:00", "finished_at": "2026-09-18 10:00:05", "duration_s": 5.0,
        "steps": [
            {"name": "Sandbox", "status": "success", "detail": ""},
            {"name": "Persistir script", "status": "success", "detail": "ok.py"},
        ],
        "output_files": [str(tmp_path / n) for n in ("ndvi.png", "stats.csv", "zona.geojson", "borrado.tif")],
        "params": {"server": "executor"}, "sources": ["S2_B04.tif"], "error": None,
        "memory_note": "Logs/x.md",
    }


def test_build_job_report_contiene_todo(tmp_path):
    rb = job_report.build_job_report(_job(tmp_path))
    html = asyncio.run(rb.export_html(tmp_path / "r.html")).read_text(encoding="utf-8")
    assert "Resumen ejecutivo" in html and "completado" in html
    assert "Persistir script" in html                      # tabla de pasos
    assert "ndvi.png" in html and "data:image/png;base64," in html   # imagen incrustada
    assert "bosque" in html                                # vista previa del CSV
    assert "Linaje de datos" in html and "S2_B04.tif" in html
    assert "Logs/x.md" in html                             # trazabilidad


def test_pdf_se_genera_con_imagen(tmp_path):
    pytest.importorskip("reportlab")
    job = _job(tmp_path)
    path = asyncio.run(job_report.export_job_report(job, output_dir=tmp_path))
    assert path.suffix in (".pdf", ".html") and path.stat().st_size > 500
    if path.suffix == ".pdf":
        assert path.read_bytes().startswith(b"%PDF")


def test_job_con_error_lista_incidencias(tmp_path):
    job = _job(tmp_path)
    job.update(status="error", error="boom", steps=[{"name": "Sandbox", "status": "error", "detail": "boom"}])
    html = asyncio.run(job_report.build_job_report(job).export_html(tmp_path / "e.html")).read_text(encoding="utf-8")
    assert "Incidencias" in html and "con errores" in html


def _events() -> list[dict]:
    def e(n, p, ts):
        return {"name": n, "payload": p, "ts": ts}

    return [
        e("job_started", {"id": "j1", "name": "validar_script:a"}, "2026-09-18T10:00:00"),
        e("job_done", {"id": "j1", "status": "success", "output_files": ["x.png"]}, "2026-09-18T10:00:02"),
        e("job_started", {"id": "j2", "name": "reporte:demo"}, "2026-09-18T10:00:03"),
        e("job_done", {"id": "j2", "status": "success"}, "2026-09-18T10:00:04"),
    ]


def test_find_job_latest_ignora_reportes_y_busca_por_id():
    assert job_report.find_job("latest", events=_events())["id"] == "j1"
    assert job_report.find_job(None, events=_events())["id"] == "j1"
    assert job_report.find_job("j2", events=_events())["name"] == "reporte:demo"
    assert job_report.find_job("zzz", events=_events()) is None


def test_auto_reporte_al_terminar_el_job(tmp_path):
    calls: list[str] = []
    out = tmp_path / "prod.png"
    out.write_bytes(PNG_1X1)

    async def hook(job):
        calls.append(job.id)
        return str(tmp_path / "rep.pdf")

    bus = EventBus(store=ActivityStore(tmp_path / "ev.jsonl"))
    orch = JobOrchestrator(bus, report_hook=hook)

    async def fn(job):
        return {"isError": False, "output_files": [str(out)], "content": [{"type": "text", "text": "ok"}]}

    res = asyncio.run(orch.track("analisis", fn, report=True))
    assert calls and res["report_path"].endswith("rep.pdf")
    assert "reporte automático" in res["content"][-1]["text"]
    done = [json.loads(line) for line in (tmp_path / "ev.jsonl").read_text(encoding="utf-8").splitlines()][-1]
    assert done["name"] == "job_done" and done["payload"]["report_path"].endswith("rep.pdf")


def test_sin_productos_no_hay_auto_reporte(tmp_path):
    async def hook(job):  # pragma: no cover - no debe llamarse
        raise AssertionError("no debe generar reporte sin productos")

    orch = JobOrchestrator(EventBus(), report_hook=hook)

    async def fn(job):
        return {"isError": False, "content": []}

    res = asyncio.run(orch.track("nada", fn, report=True))
    assert "report_path" not in res


def _profile_with_events(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ATLAS_AI_HOME", str(tmp_path / "perfil"))
    logs = tmp_path / "perfil" / "logs"
    logs.mkdir(parents=True)
    (logs / "workflow_events.jsonl").write_text(
        "\n".join(json.dumps(e) for e in _events()) + "\n", encoding="utf-8"
    )


def test_endpoint_genera_reporte_de_un_job(tmp_path, monkeypatch):
    _profile_with_events(tmp_path, monkeypatch)
    from fastapi.testclient import TestClient

    from atlas_ai.views.webui import server

    client = TestClient(server.app)
    r = client.post("/api/reports/job", json={"job_id": "j1", "formato": "html"})
    body = r.json()
    assert r.status_code == 200 and body["ok"] and body["filename"].endswith(".html")
    assert client.get(f"/api/reports/{body['filename']}?inline=1").status_code == 200
    assert client.post("/api/reports/job", json={"job_id": "nope"}).status_code == 404
    assert client.post("/api/reports/job", json={"formato": "docx"}).status_code == 400


def test_vista_reportes_lista_jobs_con_boton(tmp_path, monkeypatch):
    _profile_with_events(tmp_path, monkeypatch)
    from atlas_ai.views.webui import registry
    from atlas_ai.views.webui import views as _v  # noqa: F401

    html = registry.render("reports", {})
    assert "data-report-job='j1'" in html and "validar_script:a" in html
    assert "reporte:demo" not in html  # los reportes no se listan como trabajos
