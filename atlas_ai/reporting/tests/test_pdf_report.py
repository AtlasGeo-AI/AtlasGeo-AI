# ==============================================================================
# SCRIPT_ID: atlas_ai_reporting_tests
# DESCRIPTION: Tests del motor de reportes (Fase 3): export_html siempre
#   funciona sin dependencias nuevas; export_pdf degrada de weasyprint a
#   reportlab o lanza ReportingDependencyError con mensaje accionable.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de ReportBuilder (secciones, mapa, tabla, gráfico, linaje)"}
# DEPENDENCIES: [pytest, atlas_ai.reporting]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlas_ai.reporting import ReportBuilder, ReportTemplateError  # noqa: E402
from atlas_ai.reporting.pdf_report import _geojson_summary  # noqa: E402

GEOJSON_SAMPLE = {
    "type": "FeatureCollection",
    "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-75.2, -10.05]}, "properties": {}},
        {
            "type": "Feature",
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[-75.3, -10.1], [-75.1, -10.1], [-75.1, -10.0], [-75.3, -10.0], [-75.3, -10.1]]],
            },
            "properties": {},
        },
    ],
}


def test_invalid_template_raises():
    try:
        ReportBuilder("x", template="no_existe")
        assert False, "debía lanzar ReportTemplateError"
    except ReportTemplateError:
        pass


def test_geojson_summary_bbox_and_types():
    summary = _geojson_summary(GEOJSON_SAMPLE)
    assert summary["feature_count"] == 2
    assert summary["geom_types"] == ["Point", "Polygon"]
    assert summary["bbox"][0] == -75.3 and summary["bbox"][2] == -75.1


def test_builder_is_chainable_and_default_template():
    b = ReportBuilder("Reporte")
    result = (
        b.add_section("Intro", "Texto\n\nSegundo párrafo")
        .add_table(rows=[{"a": 1, "b": 2}])
        .add_chart("bar", {"labels": ["x"], "datasets": [{"label": "s1", "data": [1]}]})
        .add_lineage(sources=["a.tif"], params={"k": 1}, script="SELECT 1;", duration_seconds=1.5)
    )
    assert result is b
    assert len(b._blocks) == 4


def test_export_html_always_works(tmp_path: Path):
    b = (
        ReportBuilder("Reporte de prueba", template="cartographic")
        .add_section("Resumen", "Contenido de prueba.")
        .add_map(GEOJSON_SAMPLE, title="Área")
        .add_table(rows=[{"col1": "v1", "col2": "v2"}])
        .add_chart("bar", {"labels": ["Ene"], "datasets": [{"label": "s", "data": [1]}]})
        .add_lineage(sources=["src.tif"], params={"p": 1}, script="SELECT 1;", duration_seconds=2.0)
    )
    out = asyncio.run(b.export_html(tmp_path / "reporte"))
    assert out.suffix == ".html"
    assert out.exists()
    content = out.read_text(encoding="utf-8")
    assert "Reporte de prueba" in content
    assert "<html" in content.lower()
    assert "L.geoJSON(" in content  # mapa interactivo embebido
    assert "new Chart(" in content  # gráfico interactivo embebido
    assert "featured-map" in content  # template cartographic destaca el mapa


def test_export_html_default_template_no_map_no_leaflet_script(tmp_path: Path):
    b = ReportBuilder("Sin mapa").add_section("A", "b")
    out = asyncio.run(b.export_html(tmp_path / "reporte2"))
    content = out.read_text(encoding="utf-8")
    assert "leaflet" not in content.lower()
    assert "chart.js" not in content.lower()


def test_add_map_accepts_geojson_string_and_dict(tmp_path: Path):
    b = ReportBuilder("Mapa")
    b.add_map(json.dumps(GEOJSON_SAMPLE), title="Desde string")
    assert b._blocks[0]["summary"]["feature_count"] == 2


def test_export_pdf_produces_valid_pdf_or_raises_actionable_error(tmp_path: Path):
    """export_pdf debe generar un PDF real (weasyprint o su fallback reportlab)
    o lanzar ReportingDependencyError con instrucciones — nunca un crash críptico."""
    from atlas_ai.reporting import ReportingDependencyError

    b = (
        ReportBuilder("Reporte PDF", template="default")
        .add_section("Sección", "Texto de prueba.")
        .add_map(GEOJSON_SAMPLE, title="Área")
        .add_table(rows=[{"a": 1}])
        .add_lineage(sources=["x.tif"], duration_seconds=1.0)
    )
    try:
        out = asyncio.run(b.export_pdf(tmp_path / "reporte"))
        assert out.suffix == ".pdf"
        assert out.exists()
        assert out.read_bytes()[:5] == b"%PDF-"
    except ReportingDependencyError as exc:
        assert "weasyprint" in str(exc) and "reportlab" in str(exc)
