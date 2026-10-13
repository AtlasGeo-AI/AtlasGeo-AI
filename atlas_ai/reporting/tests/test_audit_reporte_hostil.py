# ==============================================================================
# SCRIPT_ID: reporting_audit_hostil_tests
# DESCRIPTION: Auditoria de pdf_report con contenido hostil o malformado
#   (GeoJSON con strings/coordenadas rotas, linaje no serializable, tablas
#   enormes, nombres con puntos, fallos de escritura). Un reporte jamas debe
#   lanzar una excepcion cruda ni dejar un PDF a medias.
# INPUTS: {}
# OUTPUTS: {"asserts": "robustez del ReportBuilder"}
# DEPENDENCIES: [pytest, atlas_ai.reporting.pdf_report]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import datetime
from pathlib import Path

import pytest

from atlas_ai.reporting import pdf_report
from atlas_ai.reporting.pdf_report import (
    ReportBuilder,
    ReportingDependencyError,
    _geojson_summary,
)


def _run(coro):
    return asyncio.run(coro)


def test_geojson_summary_con_coordenadas_hostiles_no_recursa_ni_lanza():
    hostil = {
        "type": "FeatureCollection",
        "features": [
            "no soy un feature",
            None,
            {"type": "Feature", "geometry": "texto"},
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": "abc"}},
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [5]}},
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [float("nan"), 1]}},
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": ["1", "2"]}},
            {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[1, 2], [3, 4]]}},
        ],
    }
    s = _geojson_summary(hostil)
    assert s["bbox"] == [1.0, 2.0, 3.0, 4.0]
    assert "LineString" in s["geom_types"]


def test_geojson_anidamiento_extremo_no_revienta_la_pila():
    coords: list = [1, 2]
    for _ in range(5000):
        coords = [coords]
    s = _geojson_summary({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": coords}})
    assert s["feature_count"] == 1  # sin RecursionError; la profundidad se acota


def test_geojson_summary_no_dict():
    assert _geojson_summary([1, 2, 3])["feature_count"] == 0  # type: ignore[arg-type]


def test_add_map_rechaza_json_que_no_es_objeto():
    with pytest.raises(ValueError):
        ReportBuilder("t").add_map("[1, 2, 3]")
    with pytest.raises(ValueError):
        ReportBuilder("t").add_map("esto no es json ni una ruta\x00")


def test_html_escapa_script_en_titulo_y_geojson():
    b = ReportBuilder("</title><script>alert(1)</script>")
    b.add_section("<img src=x onerror=alert(1)>", "<script>evil()</script>")
    b.add_map({"type": "Feature", "properties": {"n": "</script><script>alert(2)</script>"},
               "geometry": {"type": "Point", "coordinates": [1, 2]}}, "mapa </h2>")
    html = b._build_html(for_pdf=False)
    assert "<script>alert(1)" not in html
    assert "</script><script>alert(2)" not in html
    assert "onerror=alert(1)>" not in html.replace("&lt;img src=x onerror=alert(1)&gt;", "")


def test_lineage_y_tablas_malformadas_exportan_html_y_pdf(tmp_path):
    b = ReportBuilder("Hostil")
    b.add_section(None, {"a": 1})  # type: ignore[arg-type]
    b.add_lineage(
        sources=[Path("C:/datos con espacio/año/ñandú.tif")],  # type: ignore[list-item]
        params={"fecha": datetime.date(2026, 1, 1), "ruta": Path("x"), "s": {1, 2}},
        script="SELECT 1;" * 10,
        duration_seconds="no numero",  # type: ignore[arg-type]
    )
    b.add_table([["a", 1], ("b", 2), "suelta", {"k": "v"}], headers=["col", "num"])
    b.add_table([])
    b.add_chart("bar", {"labels": "abc", "datasets": ["x", {"label": "ok", "data": "no-lista"}]})
    b.add_chart("line", None)  # type: ignore[arg-type]
    html = _run(b.export_html(tmp_path / "rep"))
    assert html.exists() and html.suffix == ".html"
    pdf = _run(b.export_pdf(tmp_path / "rep"))
    assert pdf.read_bytes()[:4] == b"%PDF"
    assert not list(tmp_path.glob(".*.tmp"))


def test_tabla_enorme_se_trunca_con_aviso(tmp_path):
    b = ReportBuilder("Grande")
    b.add_table([{"i": i} for i in range(pdf_report._MAX_TABLE_ROWS + 25)])
    html = b._build_html(for_pdf=False)
    assert "Tabla truncada" in html and "25 fila" in html
    assert html.count("<tr>") <= pdf_report._MAX_TABLE_ROWS + 2


def test_nombre_con_puntos_no_se_trunca(tmp_path):
    b = ReportBuilder("Puntos").add_section("h", "b")
    html = _run(b.export_html(tmp_path / "reporte v1.2"))
    assert html.name == "reporte v1.2.html"
    pdf = _run(b.export_pdf(tmp_path / "reporte v1.2"))
    assert pdf.name == "reporte v1.2.pdf"
    # un .html explicito sigue cambiando a .pdf
    assert _run(b.export_pdf(tmp_path / "otro.html")).name == "otro.pdf"


def test_ruta_con_unicode_y_espacios(tmp_path):
    destino = tmp_path / "carpeta con ñ y espacios" / "informe año"
    b = ReportBuilder("Ünïcode ✓").add_section("Sección", "Texto con acentos áéíóú y ñ")
    pdf = _run(b.export_pdf(destino))
    assert pdf.exists() and pdf.parent.name == "carpeta con ñ y espacios"


def test_fallo_de_ambos_motores_no_deja_pdf_ni_pisa_el_anterior(tmp_path, monkeypatch):
    destino = tmp_path / "rep.pdf"
    destino.write_bytes(b"%PDF-ANTERIOR-VALIDO")

    def _weasy():
        raise ImportError("sin weasyprint")

    def _reportlab(self, path):
        Path(path).write_bytes(b"%PDF-A-MEDIAS")  # escribe algo y luego revienta
        raise OSError("disco lleno")

    monkeypatch.setattr(pdf_report, "_weasyprint_module", _weasy)
    monkeypatch.setattr(ReportBuilder, "_write_reportlab", _reportlab)
    with pytest.raises(ReportingDependencyError):
        _run(ReportBuilder("x").add_section("a", "b").export_pdf(destino))
    assert destino.read_bytes() == b"%PDF-ANTERIOR-VALIDO"
    assert not list(tmp_path.glob(".*.tmp"))


def test_pdf_abierto_en_otro_programa_da_error_accionable(tmp_path, monkeypatch):
    def _weasy():
        raise ImportError("sin weasyprint")

    monkeypatch.setattr(pdf_report, "_weasyprint_module", _weasy)

    def _replace(src, dst):
        raise PermissionError(13, "El proceso no tiene acceso al archivo")

    monkeypatch.setattr(pdf_report.os, "replace", _replace)
    with pytest.raises(ReportingDependencyError, match="Cierra el archivo"):
        _run(ReportBuilder("x").add_section("a", "b").export_pdf(tmp_path / "rep.pdf"))
    assert not list(tmp_path.glob(".*.tmp"))


def test_imagen_corrupta_o_borrada_no_rompe_el_reporte(tmp_path):
    falsa = tmp_path / "falsa.png"
    falsa.write_bytes(b"esto no es un png")
    efimera = tmp_path / "efimera.png"
    efimera.write_bytes(b"x")
    b = ReportBuilder("Imagenes").add_section("s", "b")
    b.add_image(falsa, "corrupta")
    b.add_image(efimera, "desaparece")
    efimera.unlink()  # borrada entre add_image y la exportacion
    assert _run(b.export_html(tmp_path / "i")).exists()
    pdf = _run(b.export_pdf(tmp_path / "i"))
    assert pdf.read_bytes()[:4] == b"%PDF"
