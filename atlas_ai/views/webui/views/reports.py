# ==============================================================================
# SCRIPT_ID: views_webui_reports
# DESCRIPTION: Vista "Reportes" (F3): lista los reportes generados
#   (~/.atlasai/reports/) con descarga y vista previa, y los trabajos recientes
#   del gateway con un boton para generar su reporte profesional AUTOMATICO
#   (sin LLM, cero tokens). El gateway corre en otro proceso: los jobs se leen
#   del registro de eventos (core/activity_store.py).
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.helpers, registry, tools.gateway_activity, paths]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from datetime import datetime
from typing import Any

from atlas_ai.paths import reports_dir
from atlas_ai.tools.gateway_activity import gateway_activity
from atlas_ai.views.webui.helpers import empty, esc
from atlas_ai.views.webui.registry import view


def _human_size(n: int) -> str:
    return f"{n / 1024:.0f} KB" if n < 1024 * 1024 else f"{n / 1024 / 1024:.1f} MB"


def _reports_html() -> str:
    d = reports_dir()
    items = []
    if d.exists():
        items = sorted(
            (p for p in d.iterdir() if p.is_file() and p.suffix.lower() in (".pdf", ".html")),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )[:40]
    if not items:
        return empty("Aún no hay reportes. Genera uno desde un trabajo de la lista de abajo.")
    rows = "".join(
        f"<tr><td>{esc(p.name)}</td><td>{esc(p.suffix.lstrip('.').upper())}</td>"
        f"<td>{_human_size(p.stat().st_size)}</td>"
        f"<td>{datetime.fromtimestamp(p.stat().st_mtime):%Y-%m-%d %H:%M}</td>"
        f"<td><a class='btn' href='/api/reports/{esc(p.name)}?inline=1' target='_blank'>Ver</a> "
        f"<a class='btn' href='/api/reports/{esc(p.name)}'>Descargar</a></td></tr>"
        for p in items
    )
    return (
        "<table><thead><tr><th>Archivo</th><th>Tipo</th><th>Tamaño</th><th>Fecha</th><th></th></tr></thead>"
        f"<tbody>{rows}</tbody></table>"
    )


def _jobs_html() -> str:
    jobs = [j for j in gateway_activity().get("jobs", []) if not str(j.get("name", "")).startswith("reporte")]
    if not jobs:
        return empty("Sin trabajos registrados todavía (arranca el gateway y ejecuta algo).")
    rows = "".join(
        f"<tr><td>{esc(j['name'])}</td><td><span class='wf-badge wf-{esc(j['status'])}'>{esc(j['status'])}</span></td>"
        f"<td>{esc(j.get('started_at') or '')}</td><td>{len(j.get('output_files') or [])}</td>"
        f"<td><button class='btn' data-report-job='{esc(j['id'])}' data-formato='pdf'>Reporte PDF</button> "
        f"<button class='btn' data-report-job='{esc(j['id'])}' data-formato='html'>HTML</button></td></tr>"
        for j in jobs[:15]
    )
    return (
        "<table><thead><tr><th>Trabajo</th><th>Estado</th><th>Inicio</th><th>Productos</th><th></th></tr></thead>"
        f"<tbody>{rows}</tbody></table>"
    )


@view("reports", "Reportes", "reports", "Reportes profesionales",
      "Reportes automáticos de tus trabajos, sin gastar tokens", order=66)
def render(state: dict[str, Any]) -> str:
    return f"""
<div class="card" style="margin-bottom:16px">
  <h3>Trabajos recientes</h3>
  <p class="sub">Un clic genera el reporte con resumen, pasos, productos (imágenes, mapas, tablas) y
    linaje. Lo arma el sistema desde el registro — el LLM no redacta nada.</p>
  {_jobs_html()}
</div>
<div class="card">
  <h3>Reportes generados</h3>
  <p class="sub">Se guardan en <code>~/.atlasai/reports/</code>.</p>
  {_reports_html()}
</div>
"""
