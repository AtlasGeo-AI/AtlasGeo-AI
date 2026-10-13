# ==============================================================================
# SCRIPT_ID: atlas_ai_reporting_pdf_report
# DESCRIPTION: Motor de reportes encadenable (builder pattern) para que el
#   agente entregue reportes ejecutivos/cartográficos autónomos (Fase 3). El
#   motor SIEMPRE construye internamente un documento HTML/CSS (cero
#   dependencias nuevas, export_html() siempre funciona). export_pdf() intenta
#   `weasyprint` (CSS->PDF) y si falla (import o render) cae a `reportlab`
#   (Platypus, construido a partir de los mismos bloques, no del HTML). Si
#   ninguno está disponible/funcional, lanza ReportingDependencyError con
#   instrucciones accionables — nunca un crash críptico.
# INPUTS: {"title": "str", "template": "str default|cartographic"}
# OUTPUTS: {"Path": "ruta del .html o .pdf generado en atlas_ai.paths.reports_dir()"}
# DEPENDENCIES: [weasyprint (opcional), reportlab (opcional)]
# EPSG_TARGET: n/a (reportes no georreferenciados; add_map documenta límites)
# ==============================================================================

from __future__ import annotations

import asyncio
import base64
import contextlib
import html as html_lib
import json
import math
import os
from datetime import datetime
from pathlib import Path
from typing import Any

TEMPLATES: tuple[str, ...] = ("default", "cartographic")
_IMAGE_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
_MAX_IMAGE_BYTES = 4 * 1024 * 1024
_MAX_TABLE_ROWS = 5000        # una tabla mayor revienta el PDF (memoria/tiempo): se trunca con aviso
_MAX_PDF_CELL_CHARS = 1000    # reportlab: celda gigante = LayoutError ("too large")
_MAX_PDF_SCRIPT_CHARS = 60_000
_MAX_WALK_DEPTH = 12          # profundidad maxima de coordenadas GeoJSON (anidamiento hostil)
_KNOWN_EXT = (".html", ".htm", ".pdf")


def _force_ext(path: Path, ext: str) -> Path:
    """Fuerza la extension sin truncar el nombre: `reporte v1.2` -> `reporte v1.2.pdf`
    (with_suffix lo habria convertido en `reporte v1.pdf`, pisando otro archivo)."""
    suffix = path.suffix.lower()
    if suffix == ext:
        return path
    if suffix in _KNOWN_EXT:
        return path.with_suffix(ext)
    return path.with_name(path.name + ext)


def _cell(value: Any) -> str:
    text = str(value)
    return text if len(text) <= _MAX_PDF_CELL_CHARS else text[:_MAX_PDF_CELL_CHARS] + "…"

# Caché del import de weasyprint: si falla (no instalado o sin GTK/Pango nativos) el
# fallo se recuerda y no se reintenta el import pesado en cada exportación.
_WEASY_STATE: dict[str, Any] = {"module": None, "error": None}


def _weasyprint_module() -> Any:
    if _WEASY_STATE["error"] is not None:
        raise ImportError(_WEASY_STATE["error"])
    if _WEASY_STATE["module"] is None:
        try:
            import weasyprint  # noqa: PLC0415
        except (ImportError, OSError) as exc:   # OSError: faltan librerías nativas
            _WEASY_STATE["error"] = f"{type(exc).__name__}: {exc}"
            raise
        _WEASY_STATE["module"] = weasyprint
    return _WEASY_STATE["module"]


_JS_ESCAPES = {
    "<": "\\u003c",
    ">": "\\u003e",
    "&": "\\u0026",
    "\u2028": "\\u2028",
    "\u2029": "\\u2029",
}


def _js_json(obj: Any) -> str:
    """``json.dumps`` seguro para incrustar dentro de un ``<script>`` HTML.

    Escapa ``<``, ``>``, ``&`` (evita cerrar el script con ``</script>`` o abrir
    ``<!--``) y los separadores U+2028/U+2029 (terminadores de línea de JS). El
    resultado sigue siendo JSON válido y JS equivalente.
    """
    text = json.dumps(obj, ensure_ascii=False, default=str)
    for ch, esc in _JS_ESCAPES.items():
        text = text.replace(ch, esc)
    return text


class ReportingDependencyError(RuntimeError):
    """Ningún motor de renderizado PDF está disponible o funcional.

    Se lanza cuando tanto weasyprint como reportlab fallan (no instalados, o
    weasyprint sin sus librerías nativas GTK/Pango en Windows). El mensaje
    incluye instrucciones de instalación accionables para ambos motores.
    """


class ReportTemplateError(ValueError):
    """Nombre de template desconocido (usa uno de TEMPLATES)."""


def _geojson_summary(geojson: dict[str, Any]) -> dict[str, Any]:
    """Resumen textual de un GeoJSON: nº de features, tipos de geometría, bbox.

    Usado tanto en el fallback PDF (weasyprint no ejecuta JS, así que un mapa
    Leaflet embebido no se renderiza) como en el motor reportlab.
    """
    if not isinstance(geojson, dict):
        return {"feature_count": 0, "geom_types": [], "bbox": None}
    gtype = geojson.get("type")
    if gtype == "FeatureCollection":
        features = geojson.get("features") or []
        if not isinstance(features, list):
            features = []
    elif gtype == "Feature":
        features = [geojson]
    elif gtype in (
        "Point", "MultiPoint", "LineString", "MultiLineString",
        "Polygon", "MultiPolygon", "GeometryCollection",
    ):
        features = [{"type": "Feature", "geometry": geojson, "properties": {}}]
    else:
        features = []

    geom_types: set[str] = set()
    xs: list[float] = []
    ys: list[float] = []

    def _num(v: Any) -> bool:
        return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)

    def _walk(coords: Any, depth: int = 0) -> None:
        # Entrada hostil: strings (recursion infinita sobre "a"), listas de 1 numero,
        # None, dicts o anidamiento extremo no deben tumbar el reporte.
        if depth > _MAX_WALK_DEPTH or not isinstance(coords, (list, tuple)) or not coords:
            return
        if _num(coords[0]):
            if len(coords) >= 2 and _num(coords[1]):
                xs.append(float(coords[0]))
                ys.append(float(coords[1]))
            return
        for c in coords:
            _walk(c, depth + 1)

    def _geom(geom: Any, depth: int = 0) -> None:
        if not isinstance(geom, dict) or depth > _MAX_WALK_DEPTH:
            return
        gt = geom.get("type")
        if isinstance(gt, str) and gt:
            geom_types.add(gt)
        _walk(geom.get("coordinates"))
        subs = geom.get("geometries")
        if isinstance(subs, list):
            for sub in subs:
                _geom(sub, depth + 1)

    for feat in features:
        if isinstance(feat, dict):
            _geom(feat.get("geometry"))

    bbox = [min(xs), min(ys), max(xs), max(ys)] if xs and ys else None
    return {"feature_count": len(features), "geom_types": sorted(geom_types), "bbox": bbox}


BASE_CSS = """
:root { --accent: #2c6e49; --ink: #1f2937; --muted: #6b7280; --border: #e5e7eb; }
* { box-sizing: border-box; }
body { font-family: 'Segoe UI', Arial, sans-serif; color: var(--ink); margin: 0; padding: 0 2.2cm 1cm 2.2cm; }
@page { size: A4; margin: 2cm 2cm 2.4cm 2cm;
  @bottom-center { content: "AtlasAI \\00B7 P\\00E1gina " counter(page) " de " counter(pages); font-size: 9px; color: #888888; }
}
.cover { text-align: center; padding: 3.2cm 0 1.6cm 0; border-bottom: 3px solid var(--accent); margin-bottom: 1cm; }
.cover h1 { font-size: 26px; color: var(--accent); margin: 0 0 .3cm 0; }
.cover .meta { color: var(--muted); font-size: 12px; }
.index { margin-bottom: 1cm; }
.index h2 { font-size: 13px; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); margin-bottom: .2cm; }
.index ol { padding-left: 1.1cm; margin: 0; }
section.block { margin-bottom: .9cm; page-break-inside: avoid; }
section.block h2 { color: var(--accent); border-bottom: 1px solid var(--border); padding-bottom: .1cm; font-size: 17px; }
table.report-table { width: 100%; border-collapse: collapse; margin-top: .3cm; font-size: 10.5px; }
table.report-table th { background: var(--accent); color: white; text-align: left; padding: .18cm .3cm; }
table.report-table td { border-bottom: 1px solid var(--border); padding: .18cm .3cm; }
table.report-table tr:nth-child(even) td { background: #f7f8f9; }
.map-summary, .chart-summary { background: #f3f4f6; padding: .3cm .5cm; border-radius: 4px; font-size: 11px; color: var(--muted); margin-bottom: .25cm; }
.lineage-block dl { display: grid; grid-template-columns: max-content 1fr; gap: .12cm .5cm; font-size: 11px; margin: .2cm 0; }
.lineage-block dt { font-weight: 600; color: var(--muted); }
pre.script-block { background: #0f172a; color: #e2e8f0; padding: .35cm; border-radius: 4px; overflow-x: auto; font-size: 9.5px; white-space: pre-wrap; }
.image-block figure { margin: .3cm 0; text-align: center; }
.image-block img { max-width: 100%; max-height: 14cm; border: 1px solid var(--border); border-radius: 4px; }
.image-block figcaption { font-size: 10px; color: var(--muted); margin-top: .12cm; }
.footer-note { margin-top: 1.2cm; padding-top: .25cm; border-top: 1px solid var(--border); font-size: 9px; color: var(--muted); text-align: center; }
"""

CARTOGRAPHIC_CSS = """
.featured-map { margin-bottom: 1.1cm; }
.featured-map h2 { font-size: 21px; }
.featured-map div[id^='atlasai-map-'] { min-height: 480px; }
"""


class ReportBuilder:
    """Motor de reportes encadenable (builder) pensado para uso autónomo por un LLM.

    Construye internamente una secuencia ordenada de bloques (secciones, mapas,
    tablas, gráficos, linaje) y renderiza esa misma secuencia de dos formas
    independientes:

    - export_html(): SIEMPRE funciona (cero dependencias nuevas). Mapas se
      embeben como GeoJSON en un mapa Leaflet interactivo (CDN) y gráficos con
      Chart.js (CDN).
    - export_pdf(): intenta `weasyprint` (CSS->PDF) sobre una variante
      "PDF-safe" del mismo HTML (sin JS, ya que WeasyPrint no ejecuta
      JavaScript); si weasyprint no está instalado o falla (p.ej. faltan las
      librerías nativas GTK/Pango en Windows), cae a `reportlab` construyendo
      el PDF directamente desde los bloques (no desde el HTML). Si ambos
      fallan, lanza ReportingDependencyError con instrucciones de instalación.

    LIMITACIÓN DE MAPAS EN PDF: add_map() incrusta un mapa Leaflet real solo
    en export_html(). En export_pdf() (ambos motores) se incluye en su lugar
    un resumen textual/tabular del GeoJSON (bbox, nº de features, tipos de
    geometría) — no un mapa renderizado. Igual para add_chart(): en PDF se
    incluye una tabla de valores en vez de un gráfico Chart.js renderizado.
    """

    def __init__(self, title: str, template: str = "default") -> None:
        if template not in TEMPLATES:
            raise ReportTemplateError(
                f"template desconocido: {template!r} (usa uno de: {', '.join(TEMPLATES)})"
            )
        self.title = title
        self.template = template
        self.generated_at = datetime.now()
        self._blocks: list[dict[str, Any]] = []

    # ------------------------------------------------------------- Builder API

    def add_section(self, heading: str, body: str) -> "ReportBuilder":
        """Agrega una sección de texto libre (párrafos separados por '\\n\\n')."""
        self._blocks.append({
            "type": "section",
            "heading": "" if heading is None else str(heading),
            "body": "" if body is None else str(body),
        })
        return self

    def add_map(self, geojson_or_path: str | dict[str, Any], title: str = "") -> "ReportBuilder":
        """Agrega un mapa a partir de GeoJSON (dict, string JSON, o ruta a archivo .geojson).

        Ver limitación de renderizado en PDF en el docstring de la clase.
        """
        geojson = self._load_geojson(geojson_or_path)
        summary = _geojson_summary(geojson)
        self._blocks.append(
            {"type": "map", "title": title or "Mapa", "geojson": geojson, "summary": summary}
        )
        return self

    def add_table(self, rows: list[dict[str, Any]], headers: list[str] | None = None) -> "ReportBuilder":
        """Agrega una tabla. Si headers es None, se infiere de las claves de la primera fila."""
        rows = list(rows or [])
        norm: list[dict[str, Any]] = []
        for r in rows:
            if isinstance(r, dict):
                norm.append(r)
            elif isinstance(r, (list, tuple)):
                names = list(headers) if headers is not None else [f"col{i + 1}" for i in range(len(r))]
                norm.append(dict(zip(names, r)))
            else:
                norm.append({"valor": r})
        extra = max(0, len(norm) - _MAX_TABLE_ROWS)
        norm = norm[:_MAX_TABLE_ROWS]
        if headers is None:
            headers = list(norm[0].keys()) if norm else []
        self._blocks.append({
            "type": "table", "rows": norm, "headers": [str(h) for h in headers], "truncated": extra,
        })
        return self

    def add_chart(self, chart_type: str, data: dict[str, Any]) -> "ReportBuilder":
        """Agrega un gráfico. `data` sigue el formato de Chart.js:
        {"labels": [...], "datasets": [{"label": str, "data": [...]}, ...]}.
        En PDF se renderiza como tabla de valores (ver docstring de la clase).
        """
        if not isinstance(data, dict):
            data = {}
        # datasets/labels mal formados (strings, None, elementos no-dict) -> se descartan.
        labels = data.get("labels")
        datasets = data.get("datasets")
        data = {
            **data,
            "labels": list(labels) if isinstance(labels, (list, tuple)) else [],
            "datasets": [d for d in (datasets if isinstance(datasets, (list, tuple)) else []) if isinstance(d, dict)],
        }
        self._blocks.append({"type": "chart", "chart_type": str(chart_type), "data": data})
        return self

    def add_image(self, path: str | Path, caption: str = "") -> "ReportBuilder":
        """Agrega una imagen (PNG/JPG, máx. 4 MB) incrustada en el reporte, p. ej.
        el mapa exportado por QGIS/ArcGIS o un raster renderizado. Si el archivo no
        existe o es demasiado grande se ignora sin romper el reporte."""
        p = Path(path)
        if p.suffix.lower() not in _IMAGE_MIME or not p.is_file() or p.stat().st_size > _MAX_IMAGE_BYTES:
            return self
        self._blocks.append({"type": "image", "path": str(p), "caption": caption or p.name})
        return self

    def add_lineage(
        self,
        sources: list[str] | None = None,
        params: dict[str, Any] | None = None,
        script: str | None = None,
        duration_seconds: float | None = None,
    ) -> "ReportBuilder":
        """Agrega una sección de linaje (mismo espíritu que VaultManager.log_execution):
        fuentes, parámetros aplicados, script/consulta exacta y duración."""
        if isinstance(sources, (str, os.PathLike)):
            sources = [sources]
        try:
            duration = None if duration_seconds is None else float(duration_seconds)
        except (TypeError, ValueError):
            duration = None
        self._blocks.append(
            {
                "type": "lineage",
                "sources": [str(s) for s in (sources or [])],
                "params": params if isinstance(params, dict) else ({"valor": params} if params else {}),
                "script": None if script is None else str(script),
                "duration_seconds": duration,
            }
        )
        return self

    # ------------------------------------------------------------- Export API

    async def export_html(self, output_path: str | Path) -> Path:
        """Escribe el reporte como HTML autocontenido (mapas/gráficos interactivos vía CDN)."""
        path = _force_ext(Path(output_path), ".html")
        content = self._build_html(for_pdf=False)

        def _write() -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")

        await asyncio.to_thread(_write)
        return path

    async def export_pdf(self, output_path: str | Path) -> Path:
        """Genera el PDF: intenta weasyprint, luego reportlab. Ver docstring de la clase
        para la limitación de mapas/gráficos en PDF.

        Lanza ReportingDependencyError si ningún motor está disponible/funcional.
        """
        path = _force_ext(Path(output_path), ".pdf")
        content = self._build_html(for_pdf=True)
        # Se renderiza a un temporal y se publica con os.replace: un fallo a medias
        # (disco lleno, motor que revienta) no deja un PDF corrupto en `path` ni
        # pisa un reporte anterior valido.
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")

        def _write_weasyprint() -> None:
            weasyprint = _weasyprint_module()

            path.parent.mkdir(parents=True, exist_ok=True)
            weasyprint.HTML(string=content, base_url=str(path.parent)).write_pdf(str(tmp))

        def _publish() -> None:
            try:
                os.replace(tmp, path)
            except OSError as exc:  # p. ej. PDF abierto en el visor (Windows)
                raise ReportingDependencyError(
                    f"No se pudo guardar el PDF en '{path}': {exc}. "
                    "Cierra el archivo si está abierto en otro programa y reintenta."
                ) from exc

        try:
            try:
                await asyncio.to_thread(_write_weasyprint)
            except Exception as weasy_exc:  # noqa: BLE001 - fallback intencional
                try:
                    await asyncio.to_thread(self._write_reportlab, tmp)
                except Exception as report_exc:  # noqa: BLE001
                    raise ReportingDependencyError(
                        "No se pudo generar el PDF: instala weasyprint o reportlab en el entorno "
                        "de AtlasAI.\n"
                        "  pip install weasyprint   (requiere GTK/Pango nativos en Windows)\n"
                        "  pip install reportlab    (puro Python, recomendado en Windows)\n"
                        f"weasyprint -> {type(weasy_exc).__name__}: {weasy_exc}\n"
                        f"reportlab  -> {type(report_exc).__name__}: {report_exc}"
                    ) from report_exc
            await asyncio.to_thread(_publish)
            return path
        finally:
            with contextlib.suppress(OSError):
                tmp.unlink(missing_ok=True)

    # ------------------------------------------------------------- GeoJSON

    @staticmethod
    def _load_geojson(geojson_or_path: str | dict[str, Any]) -> dict[str, Any]:
        if isinstance(geojson_or_path, dict):
            return geojson_or_path
        text = str(geojson_or_path)
        candidate = Path(text)
        try:
            if len(text) < 4096 and candidate.is_file():
                text = candidate.read_text(encoding="utf-8")
        except (OSError, ValueError):  # ruta invalida / bytes nulos / sin permisos
            pass
        try:
            parsed = json.loads(text)
        except (json.JSONDecodeError, RecursionError) as exc:
            raise ValueError(
                "geojson_or_path no es un GeoJSON válido ni una ruta de archivo existente: "
                f"{exc}"
            ) from exc
        if not isinstance(parsed, dict):
            raise ValueError("geojson_or_path debe ser un objeto GeoJSON (dict), no una lista o valor suelto")
        return parsed

    # ------------------------------------------------------------- HTML build

    def _head(self, for_pdf: bool, has_maps: bool, has_charts: bool) -> str:
        """Cabecera HTML.

        AVISO (CDN): el HTML interactivo (no el PDF) carga Leaflet y Chart.js desde
        unpkg/jsDelivr SIN integridad de subrecurso (SRI) y los mosaicos desde
        openstreetmap.org: abrir el informe contacta a esos terceros y depende de su
        integridad. Para entornos sensibles hay que vendorizar los scripts junto al
        informe o añadir ``integrity=`` con el hash de la versión fijada.
        """
        leaflet = ""
        if has_maps and not for_pdf:
            leaflet = (
                '<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />\n'
                '<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>'
            )
        chartjs = ""
        if has_charts and not for_pdf:
            chartjs = '<script src="https://cdn.jsdelivr.net/npm/chart.js@4"></script>'
        extra_css = CARTOGRAPHIC_CSS if self.template == "cartographic" else ""
        return (
            "<!DOCTYPE html>\n<html lang=\"es\">\n<head>\n<meta charset=\"utf-8\" />\n"
            f"<title>{html_lib.escape(self.title)}</title>\n{leaflet}\n{chartjs}\n"
            f"<style>{BASE_CSS}\n{extra_css}</style>\n</head>\n<body class=\"tpl-{self.template}\">"
        )

    def _cover(self) -> str:
        return (
            '<div class="cover">'
            f"<h1>{html_lib.escape(self.title)}</h1>"
            f'<div class="meta">Generado por AtlasAI &middot; '
            f'{self.generated_at.strftime("%Y-%m-%d %H:%M")} &middot; plantilla: '
            f"{html_lib.escape(self.template)}</div>"
            "</div>"
        )

    @staticmethod
    def _index(blocks: list[dict[str, Any]]) -> str:
        entries: list[str] = []
        for b in blocks:
            t = b["type"]
            if t == "section":
                entries.append(b["heading"])
            elif t == "map":
                entries.append(b.get("title") or "Mapa")
            elif t == "table":
                entries.append("Tabla")
            elif t == "chart":
                entries.append(f"Gráfico: {b['chart_type']}")
            elif t == "image":
                entries.append(b.get("caption") or "Imagen")
            elif t == "lineage":
                entries.append("Linaje de datos")
        if not entries:
            return ""
        items = "".join(f"<li>{html_lib.escape(e)}</li>" for e in entries)
        return f'<div class="index"><h2>Índice</h2><ol>{items}</ol></div>'

    def _footer(self) -> str:
        return (
            '<div class="footer-note">Reporte generado autónomamente por AtlasAI &middot; '
            f'{self.generated_at.strftime("%Y-%m-%d %H:%M")}</div>'
        )

    @staticmethod
    def _render_image(block: dict[str, Any]) -> str:
        path = Path(block["path"])
        try:
            data = base64.b64encode(path.read_bytes()).decode("ascii")
        except OSError:  # la imagen desaparecio entre add_image y la exportacion
            return ""
        mime = _IMAGE_MIME[path.suffix.lower()]
        return (
            '<section class="block image-block"><figure>'
            f'<img src="data:{mime};base64,{data}" alt="{html_lib.escape(block["caption"])}" />'
            f"<figcaption>{html_lib.escape(block['caption'])}</figcaption></figure></section>"
        )

    def _render_section(self, block: dict[str, Any]) -> str:
        heading = html_lib.escape(block["heading"])
        paragraphs = [p for p in str(block["body"]).split("\n\n") if p.strip()]
        body_html = "".join(
            f"<p>{html_lib.escape(p).replace(chr(10), '<br/>')}</p>" for p in paragraphs
        ) or "<p></p>"
        return f'<section class="block section-block"><h2>{heading}</h2>{body_html}</section>'

    def _render_map(self, block: dict[str, Any], idx: int, for_pdf: bool, featured: bool = False) -> str:
        title = html_lib.escape(block["title"])
        wrapper = " featured-map" if featured else ""
        if for_pdf:
            s = block["summary"]
            bbox = s["bbox"]
            bbox_txt = ", ".join(f"{v:.5f}" for v in bbox) if bbox else "n/d"
            body = (
                '<div class="map-summary">'
                "<strong>Resumen geoespacial</strong> (usa export_html() para mapa interactivo "
                "real — WeasyPrint no ejecuta JavaScript):<br/>"
                f"Features: {s['feature_count']} &middot; "
                f"Tipos de geometría: {html_lib.escape(', '.join(s['geom_types']) or 'n/d')} &middot; "
                f"BBox (minX, minY, maxX, maxY): {bbox_txt}"
                "</div>"
            )
        else:
            geojson_json = _js_json(block["geojson"])
            map_id = f"atlasai-map-{idx}"
            # Nota: los literales sin prefijo f no interpretan '{'/'}', así que las
            # llaves de la plantilla de tiles de Leaflet ({s}/{z}/{x}/{y}) van sin
            # duplicar (duplicarlas + un .replace() global podría fusionar llaves de
            # cierre reales del IIFE, p.ej. "...;}" + "})();" -> "...;})();").
            body = (
                f'<div id="{map_id}" style="height:400px;border-radius:4px;"></div>'
                "<script>(function(){"
                f'var m=L.map("{map_id}");'
                'L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",'
                '{attribution:"&copy; OpenStreetMap"}).addTo(m);'
                f"var gj=L.geoJSON({geojson_json}).addTo(m);"
                "try{m.fitBounds(gj.getBounds());}catch(e){m.setView([0,0],2);}"
                "})();</script>"
            )
        return f'<section class="block map-block{wrapper}"><h2>{title}</h2>{body}</section>'

    @staticmethod
    def _render_table(block: dict[str, Any]) -> str:
        headers = block["headers"]
        rows = block["rows"]
        thead = "".join(f"<th>{html_lib.escape(str(h))}</th>" for h in headers)
        trs = []
        for row in rows:
            tds = "".join(f"<td>{html_lib.escape(str(row.get(h, '')))}</td>" for h in headers)
            trs.append(f"<tr>{tds}</tr>")
        note = ""
        if block.get("truncated"):
            note = (f'<p class="chart-summary">Tabla truncada: se omitieron {block["truncated"]} '
                    f"fila(s) por encima del máximo de {_MAX_TABLE_ROWS}.</p>")
        return (
            '<section class="block table-block">'
            f'<table class="report-table"><thead><tr>{thead}</tr></thead>'
            f'<tbody>{"".join(trs)}</tbody></table>{note}</section>'
        )

    @staticmethod
    def _render_chart(block: dict[str, Any], idx: int, for_pdf: bool) -> str:
        chart_type = html_lib.escape(str(block["chart_type"]))
        data = block["data"] or {}
        labels = data.get("labels", [])
        datasets = data.get("datasets", [])
        if for_pdf or not labels or not datasets:
            headers = ["etiqueta"] + [
                html_lib.escape(str(ds.get("label", f"serie {i + 1}"))) for i, ds in enumerate(datasets)
            ]
            rows_html = []
            for row_i, label in enumerate(labels):
                cells = [html_lib.escape(str(label))]
                for ds in datasets:
                    vals = ds.get("data", [])
                    vals = vals if isinstance(vals, (list, tuple)) else []
                    cells.append(html_lib.escape(str(vals[row_i])) if row_i < len(vals) else "")
                rows_html.append("<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
            table = (
                f'<table class="report-table"><thead><tr>{"".join(f"<th>{h}</th>" for h in headers)}</tr>'
                f'</thead><tbody>{"".join(rows_html)}</tbody></table>'
            )
            body = f'<div class="chart-summary">Representación tabular del gráfico ({chart_type}):</div>{table}'
        else:
            chart_id = f"atlasai-chart-{idx}"
            config = _js_json({"type": block["chart_type"], "data": data})
            body = (
                f'<canvas id="{chart_id}" height="280"></canvas>'
                f'<script>new Chart(document.getElementById("{chart_id}"), {config});</script>'
            )
        return f'<section class="block chart-block"><h2>Gráfico: {chart_type}</h2>{body}</section>'

    @staticmethod
    def _render_lineage(block: dict[str, Any]) -> str:
        parts = ['<section class="block lineage-block"><h2>Linaje de datos</h2>']
        if block["sources"]:
            items = "".join(f"<li>{html_lib.escape(str(s))}</li>" for s in block["sources"])
            parts.append(f"<strong>Fuentes</strong><ul>{items}</ul>")
        if block["params"]:
            dl = "".join(
                f"<dt>{html_lib.escape(str(k))}</dt>"
                f"<dd>{html_lib.escape(json.dumps(v, ensure_ascii=False, default=str))}</dd>"
                for k, v in block["params"].items()
            )
            parts.append(f"<strong>Parámetros</strong><dl>{dl}</dl>")
        if block["script"]:
            parts.append(
                f'<strong>Script / consulta exacta</strong><pre class="script-block">'
                f'{html_lib.escape(block["script"])}</pre>'
            )
        if block["duration_seconds"] is not None:
            parts.append(f"<p><strong>Duración:</strong> {block['duration_seconds']:.2f} s</p>")
        parts.append("</section>")
        return "".join(parts)

    def _build_html(self, for_pdf: bool = False) -> str:
        blocks = list(self._blocks)
        has_maps = any(b["type"] == "map" for b in blocks)
        has_charts = any(b["type"] == "chart" for b in blocks)

        featured_map: dict[str, Any] | None = None
        if self.template == "cartographic":
            for i, b in enumerate(blocks):
                if b["type"] == "map":
                    featured_map = blocks.pop(i)
                    break

        parts = [self._head(for_pdf, has_maps, has_charts), self._cover()]
        if featured_map is not None:
            parts.append(self._render_map(featured_map, 0, for_pdf, featured=True))
        parts.append(self._index(([featured_map] if featured_map is not None else []) + blocks))

        for idx, block in enumerate(blocks, start=1):
            btype = block["type"]
            if btype == "section":
                parts.append(self._render_section(block))
            elif btype == "map":
                parts.append(self._render_map(block, idx, for_pdf))
            elif btype == "table":
                parts.append(self._render_table(block))
            elif btype == "chart":
                parts.append(self._render_chart(block, idx, for_pdf))
            elif btype == "image":
                parts.append(self._render_image(block))
            elif btype == "lineage":
                parts.append(self._render_lineage(block))

        parts.append(self._footer())
        parts.append("</body></html>")
        return "\n".join(parts)

    # ------------------------------------------------------------- reportlab fallback

    def _write_reportlab(self, path: Path) -> None:
        """Construye el PDF directamente desde self._blocks (no desde el HTML).

        Fallback usado cuando weasyprint no está disponible o falla (p.ej. sin
        GTK/Pango nativos en Windows). reportlab es puro Python.
        """
        from reportlab.lib import colors  # noqa: PLC0415
        from reportlab.lib.pagesizes import A4  # noqa: PLC0415
        from reportlab.lib.styles import getSampleStyleSheet  # noqa: PLC0415
        from reportlab.lib.units import cm  # noqa: PLC0415
        from reportlab.platypus import (  # noqa: PLC0415
            Image,
            Paragraph,
            SimpleDocTemplate,
            Spacer,
            Table,
            TableStyle,
        )

        from reportlab.lib.styles import ParagraphStyle  # noqa: PLC0415
        from reportlab.platypus import HRFlowable  # noqa: PLC0415

        path.parent.mkdir(parents=True, exist_ok=True)
        styles = getSampleStyleSheet()
        brand = colors.HexColor("#2c6e49")
        styles.add(ParagraphStyle("AtlasTitle", parent=styles["Title"], textColor=brand,
                                  fontSize=22, leading=26, alignment=0, spaceAfter=6))
        styles["Heading2"].textColor = brand
        styles["Heading2"].spaceBefore = 12
        story: list[Any] = [
            Paragraph(html_lib.escape(self.title), styles["AtlasTitle"]),
            HRFlowable(width="100%", thickness=1.5, color=brand, spaceAfter=6),
            Paragraph(
                f"Generado por AtlasAI &middot; {self.generated_at.strftime('%Y-%m-%d %H:%M')} "
                f"&middot; plantilla: {html_lib.escape(self.template)}",
                styles["Normal"],
            ),
            Spacer(1, 0.8 * cm),
        ]

        table_header_style = TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2c6e49")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cccccc")),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f3f4f6")]),
            ]
        )

        for block in self._blocks:
            btype = block["type"]
            if btype == "section":
                story.append(Paragraph(html_lib.escape(block["heading"]), styles["Heading2"]))
                for para in block["body"].split("\n\n"):
                    if para.strip():
                        story.append(
                            Paragraph(html_lib.escape(para).replace("\n", "<br/>"), styles["Normal"])
                        )
                story.append(Spacer(1, 0.4 * cm))
            elif btype == "map":
                s = block["summary"]
                bbox = s["bbox"]
                bbox_txt = ", ".join(f"{v:.5f}" for v in bbox) if bbox else "n/d"
                story.append(Paragraph(html_lib.escape(block["title"]), styles["Heading2"]))
                story.append(
                    Paragraph(
                        "Resumen geoespacial (usa export_html() para mapa interactivo real): "
                        f"{s['feature_count']} features &middot; "
                        f"tipos: {html_lib.escape(', '.join(s['geom_types']) or 'n/d')} &middot; "
                        f"bbox: {bbox_txt}",
                        styles["Normal"],
                    )
                )
                story.append(Spacer(1, 0.4 * cm))
            elif btype == "table":
                headers = block["headers"]
                data = [[_cell(h) for h in headers]] + [
                    [_cell(row.get(h, "")) for h in headers] for row in block["rows"]
                ]
                if not headers:
                    continue  # Table([[]]) lanza IndexError en reportlab
                tbl = Table(data, repeatRows=1)
                tbl.setStyle(table_header_style)
                story.append(tbl)
                story.append(Spacer(1, 0.4 * cm))
            elif btype == "chart":
                data = block["data"] or {}
                labels = data.get("labels", [])
                datasets = data.get("datasets", [])
                story.append(
                    Paragraph(f"Gráfico: {html_lib.escape(str(block['chart_type']))}", styles["Heading2"])
                )
                if labels and datasets:
                    headers = ["etiqueta"] + [
                        _cell(ds.get("label", f"serie {i + 1}")) for i, ds in enumerate(datasets)
                    ]
                    rows = []
                    for i, label in enumerate(labels):
                        row = [_cell(label)]
                        for ds in datasets:
                            vals = ds.get("data", [])
                            vals = vals if isinstance(vals, (list, tuple)) else []
                            row.append(_cell(vals[i]) if i < len(vals) else "")
                        rows.append(row)
                    tbl = Table([headers] + rows, repeatRows=1)
                    tbl.setStyle(table_header_style)
                    story.append(tbl)
                story.append(Spacer(1, 0.4 * cm))
            elif btype == "image":
                from reportlab.lib.utils import ImageReader  # noqa: PLC0415

                try:
                    iw, ih = ImageReader(block["path"]).getSize()
                    if iw <= 0 or ih <= 0:
                        raise ValueError("imagen sin dimensiones")
                    width = min(16 * cm, iw)
                    img = Image(block["path"], width=width, height=width * ih / iw)
                except Exception:  # noqa: BLE001 - imagen corrupta/borrada: se omite, el reporte sigue
                    story.append(Paragraph(
                        f"[imagen no disponible: {html_lib.escape(block['caption'])}]", styles["Italic"]))
                    continue
                story.append(img)
                story.append(Paragraph(html_lib.escape(block["caption"]), styles["Italic"]))
                story.append(Spacer(1, 0.4 * cm))
            elif btype == "lineage":
                story.append(Paragraph("Linaje de datos", styles["Heading2"]))
                if block["sources"]:
                    story.append(
                        Paragraph(
                            "<b>Fuentes:</b> " + ", ".join(html_lib.escape(str(s)) for s in block["sources"]),
                            styles["Normal"],
                        )
                    )
                if block["params"]:
                    params_txt = "; ".join(
                        f"{k}={json.dumps(v, ensure_ascii=False, default=str)}" for k, v in block["params"].items()
                    )
                    story.append(
                        Paragraph(f"<b>Parámetros:</b> {html_lib.escape(params_txt)}", styles["Normal"])
                    )
                if block["script"]:
                    story.append(Paragraph("<b>Script / consulta exacta:</b>", styles["Normal"]))
                    script_txt = block["script"]
                    if len(script_txt) > _MAX_PDF_SCRIPT_CHARS:
                        script_txt = script_txt[:_MAX_PDF_SCRIPT_CHARS] + "\n... (script truncado en el PDF)"
                    escaped_script = html_lib.escape(script_txt).replace("\n", "<br/>")
                    story.append(Paragraph(escaped_script, styles["Code"]))
                if block["duration_seconds"] is not None:
                    story.append(
                        Paragraph(f"<b>Duración:</b> {block['duration_seconds']:.2f} s", styles["Normal"])
                    )
                story.append(Spacer(1, 0.4 * cm))

        title = self.title

        def _page_footer(canvas: Any, doc_: Any) -> None:
            canvas.saveState()
            canvas.setFont("Helvetica", 8)
            canvas.setFillColor(colors.HexColor("#6b7280"))
            canvas.drawString(2 * cm, 1.2 * cm, f"AtlasAI · {title[:70]}")
            canvas.drawRightString(A4[0] - 2 * cm, 1.2 * cm, f"Página {doc_.page}")
            canvas.restoreState()

        doc = SimpleDocTemplate(str(path), pagesize=A4, title=self.title, author="AtlasAI")
        doc.build(story, onFirstPage=_page_footer, onLaterPages=_page_footer)
