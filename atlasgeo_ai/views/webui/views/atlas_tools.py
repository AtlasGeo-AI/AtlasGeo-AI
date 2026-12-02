# ==============================================================================
# SCRIPT_ID: views_webui_atlas_tools
# DESCRIPTION: Vista "Tools AtlasGeo-AI" de la WebUI (grupo Sistema): una tarjeta por programa (QGIS, ArcGIS Pro,
#   Metashape, RustGIS) con una fila por tool (nombre, grupo, detalles en una ventana y quitar) e importar una tool desde
#   un .py en tres pasos: archivo, datos de prueba (archivo o capa de una base registrada) y probar y guardar. Datos de
#   /api/atlas-tools; la logica vive en initAtlasTools (static/js/app.js). Sin LLM.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.registry]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlasgeo_ai.views.webui.registry import view

_CSS = """
<style>
.at{display:grid;gap:18px;
  --at-qgis:#589632;--at-arcgispro:#1f6fb8;--at-metashape:#d0671f;--at-rustgis:#b4462a}
:root[data-theme="dark"] .at{--at-qgis:#8bc34a;--at-arcgispro:#5aa9ec;--at-metashape:#f2994a;--at-rustgis:#f07a57}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]) .at{
  --at-qgis:#8bc34a;--at-arcgispro:#5aa9ec;--at-metashape:#f2994a;--at-rustgis:#f07a57}}

.at-head{display:flex;gap:16px;align-items:center;justify-content:space-between;flex-wrap:wrap}
.at-head p{margin:0;color:var(--muted);font-size:13.5px;line-height:1.55;max-width:62ch}
.at-actions{display:flex;gap:8px;align-items:center}
.at-search{display:flex;align-items:center;gap:6px;background:var(--card);border:1px solid var(--line);
  border-radius:10px;padding:0 10px;height:36px;min-width:240px}
.at-search:focus-within{border-color:var(--brand);box-shadow:0 0 0 3px var(--brand-soft)}
.at-search input{border:0;background:transparent;outline:0;padding:0;height:100%;flex:1;font-size:13px;color:var(--ink)}
.at-search .material-symbols-outlined{font-size:18px;color:var(--dim)}
.at-actions .primary{display:inline-flex;align-items:center;gap:6px;height:36px}
.at-actions .primary .material-symbols-outlined{font-size:18px}

.at-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(340px,1fr));gap:14px;align-items:start}
.at-prog{--pc:var(--brand);background:var(--card);border:1px solid var(--line);border-radius:var(--r);overflow:hidden;
  box-shadow:var(--shadow-sm)}
.at-prog-head{display:flex;align-items:center;gap:12px;padding:14px 16px;
  background:color-mix(in srgb,var(--pc) 9%,var(--card));border-bottom:1px solid color-mix(in srgb,var(--pc) 22%,var(--line))}
.at-mono{width:34px;height:34px;border-radius:9px;display:grid;place-items:center;flex:none;font-weight:700;font-size:12.5px;
  letter-spacing:.02em;color:#fff;background:var(--pc)}
:root[data-theme="dark"] .at-mono{color:#10131f}
.at-prog-title{display:grid;gap:2px;min-width:0}
.at-prog-title b{font-size:14.5px;font-weight:620}
.at-prog-title span{font-size:12px;color:var(--muted)}
.at-count{margin-left:auto;font-size:12px;font-weight:600;color:color-mix(in srgb,var(--pc) 75%,var(--ink));
  background:color-mix(in srgb,var(--pc) 14%,transparent);border-radius:999px;padding:3px 10px;font-variant-numeric:tabular-nums}
.at-rows{display:grid}
.at-row{display:flex;align-items:center;gap:10px;padding:10px 10px 10px 16px;border-top:1px solid var(--line);
  transition:background .15s var(--ease)}
.at-row:first-child{border-top:0}
.at-row:hover{background:var(--card-low)}
.at-row-name{flex:1;min-width:0;display:grid;gap:3px}
.at-row-name b{font-size:13.5px;font-weight:560;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.at-group{justify-self:start;font-size:11px;font-weight:600;border-radius:999px;padding:1px 8px;
  color:color-mix(in srgb,var(--pc) 80%,var(--ink));background:color-mix(in srgb,var(--pc) 12%,transparent)}
.at-row .icon-btn{width:32px;height:32px}
.at-row .icon-btn .material-symbols-outlined{font-size:19px}
.at-row .at-del:hover{background:var(--err-soft);color:var(--err)}
.at-empty{padding:18px 16px;color:var(--muted);font-size:13px;line-height:1.55}
.at-skel{height:150px;border-radius:var(--r);background:linear-gradient(90deg,var(--card-low),var(--card-high),var(--card-low));
  background-size:200% 100%;animation:at-shimmer 1.2s linear infinite}
@keyframes at-shimmer{to{background-position:-200% 0}}
@media (prefers-reduced-motion:reduce){.at-skel{animation:none}}

/* ventanas: detalle de una tool e importar */
.at-modal h3{display:flex;align-items:center;gap:10px;margin:0 0 4px;font-size:17px}
.at-modal .at-meta{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0 14px}
.at-modal .at-meta span{font-size:11.5px;font-weight:600;border-radius:999px;padding:2px 9px;background:var(--card-high);color:var(--muted)}
.at-modal p.at-desc{margin:0 0 14px;color:var(--ink);font-size:13.5px;line-height:1.6;max-width:70ch}
.at-modal h4{font-size:12.5px;font-weight:650;color:var(--muted);margin:16px 0 8px}
.at-ptable{width:100%;border-collapse:collapse;font-size:13px}
.at-ptable th{text-align:left;font-size:11.5px;font-weight:600;color:var(--dim);padding:6px 8px;border-bottom:1px solid var(--line)}
.at-ptable td{padding:8px;border-bottom:1px solid var(--line);vertical-align:top}
.at-ptable td code{font-size:12px}
.at-req{font-size:11px;font-weight:600;color:var(--warn)}
.at-opt{font-size:11px;color:var(--dim)}
.at-code{display:block;font-family:var(--mono);font-size:12px;background:var(--card-low);border:1px solid var(--line);
  border-radius:8px;padding:10px 12px;word-break:break-word;user-select:all}
.at-file{font-family:var(--mono);font-size:11.5px;color:var(--dim);margin-top:14px;word-break:break-all}
.at-foot{display:flex;gap:8px;justify-content:flex-end;margin-top:18px}

.at-steps{display:grid;gap:18px}
.at-step{display:grid;gap:10px}
.at-step-h{display:flex;align-items:center;gap:10px;font-size:14px;font-weight:620}
.at-step-n{width:24px;height:24px;border-radius:50%;display:grid;place-items:center;font-size:12px;font-weight:700;
  background:var(--brand-soft);color:var(--brand)}
.at-step.off{opacity:.45;pointer-events:none}
.at-step-help{margin:0;color:var(--muted);font-size:12.5px;line-height:1.55}
.at-filebar{display:flex;gap:8px}
.at-filebar input{flex:1}
.at-found{display:flex;flex-wrap:wrap;align-items:center;gap:8px;font-size:13px;padding:10px 12px;border-radius:10px;
  background:var(--card-low);border:1px solid var(--line)}
.at-found select{width:auto}
.at-params{display:grid;gap:8px}
.at-param{display:grid;grid-template-columns:minmax(150px,210px) 1fr auto;gap:10px;align-items:start;padding:10px;
  border:1px solid var(--line);border-radius:10px;background:var(--card)}
.at-param-label{display:grid;gap:3px;min-width:0}
.at-param-label b{font-size:13px;font-weight:600;overflow-wrap:anywhere}
.at-param-label small code{font-size:11px}
.at-param-label small{font-size:11.5px;color:var(--dim);line-height:1.45}
.at-param-label input{font-family:var(--mono);font-size:12.5px}
.at-param-src{display:flex;gap:4px}
.at-param-src .icon-btn{width:34px;height:34px}
.at-db{grid-column:1 / -1;display:flex;flex-wrap:wrap;gap:8px;align-items:center;padding-top:8px;border-top:1px dashed var(--line)}
.at-db select{flex:1;min-width:160px}
.at-db .sub{width:100%;margin:0}
.at-banner{border-radius:10px;padding:10px 12px;font-size:13px;line-height:1.55;white-space:pre-wrap}
.at-banner.ok{background:var(--ok-soft);color:var(--ok)}
.at-banner.err{background:var(--err-soft);color:var(--err)}
.at-banner.busy{background:var(--brand-soft);color:var(--brand)}
.at-trust{display:flex;gap:8px;align-items:flex-start;font-size:13px;color:var(--muted);line-height:1.5}
@media (max-width:640px){.at-param{grid-template-columns:1fr}.at-search{min-width:0;flex:1}.at-actions{width:100%}}
</style>
"""


@view("atlastools", "Tools AtlasGeo-AI", "projects", "Tools AtlasGeo-AI",
      "Procesos reutilizables de cada programa", order=96)
def render(state: dict[str, Any]) -> str:
    return _CSS + """
<div class="at" id="atlastools-root">
  <header class="at-head">
    <div>
      <p>Procesos guardados con sus parametros para repetirlos sin volver a programarlos. Cada programa los muestra en
        su caja <b>AtlasGeo-AI</b> y Atlas los usa antes de escribir codigo nuevo.</p>
    </div>
    <div class="at-actions">
      <label class="at-search"><span class="material-symbols-outlined" aria-hidden="true">search</span>
        <input id="at-q" type="search" placeholder="Buscar tool o grupo" aria-label="Buscar tool o grupo"></label>
      <button class="icon-btn" id="at-refresh" title="Actualizar" aria-label="Actualizar">
        <span class="material-symbols-outlined">refresh</span></button>
      <button class="primary" id="at-import"><span class="material-symbols-outlined">upload_file</span>Importar tool</button>
    </div>
  </header>
  <div class="at-grid" id="at-grid"><div class="at-skel"></div><div class="at-skel"></div></div>
</div>
"""
