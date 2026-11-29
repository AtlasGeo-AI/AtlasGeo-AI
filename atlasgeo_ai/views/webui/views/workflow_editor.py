# ==============================================================================
# SCRIPT_ID: views_webui_workflow_editor
# DESCRIPTION: La pestaña Workflows como una aplicacion de dibujo (al estilo draw.io): barra de menus (Archivo,
#   Editar, Ver, Receta) con el nombre de la receta, Ejecutar y Guardar, barra de iconos, panel izquierdo con buscador
#   y las herramientas por servidor (fichas que se arrastran al lienzo), el lienzo al centro, panel derecho de
#   propiedades (pestañas Receta y Parámetros) y barra de estado. Mis workflows, registrar, la carpeta y ejecutar se abren
#   en ventanas emergentes; mientras corre una receta, cada caja muestra su estado. Solo el esqueleto y los estilos: la interaccion vive en static/js/workflow_editor.js (Drawflow
#   vendorizado) y la API en routes/workflow_editor.py.
# INPUTS: {}
# OUTPUTS: {"str": "html de la aplicacion"}
# DEPENDENCIES: []
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

_CSS = """
<style>
#wfe-root [hidden]{display:none!important}
.wfa{display:grid;grid-template-rows:38px 40px 1fr 28px;height:calc(100vh - 205px);min-height:420px;
  border:1px solid var(--line);border-radius:var(--r-sm);overflow:hidden;background:var(--card);font-size:13px}
.wfa-menubar{display:flex;align-items:center;gap:4px;padding:0 10px;background:var(--card-low);border-bottom:1px solid var(--line)}
.wfa-logo{color:var(--brand);font-size:22px}
.wfa-title{font-weight:600;margin:0 10px 0 4px;max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.wfa-menu{position:relative}
.wfa-menu>button{border:0;background:transparent;color:var(--ink);padding:5px 9px;border-radius:6px;cursor:pointer}
.wfa-menu>button:hover,.wfa-menu.open>button{background:var(--brand-soft)}
.wfa-drop{position:absolute;top:calc(100% + 2px);left:0;z-index:50;min-width:230px;background:var(--card);
  border:1px solid var(--line);border-radius:8px;box-shadow:var(--shadow-lg);padding:4px;display:none}
.wfa-menu.open .wfa-drop{display:grid}
.wfa-drop button{border:0;background:transparent;color:var(--ink);text-align:left;padding:6px 10px;border-radius:6px;
  cursor:pointer;display:flex;gap:8px;align-items:center;font-size:13px}
.wfa-drop button:hover{background:var(--brand-soft)}
.wfa-drop .material-symbols-outlined{font-size:18px;color:var(--muted)}
.wfa-drop hr{border:0;border-top:1px solid var(--line);margin:4px 2px}
.wfa-drop small{color:var(--dim);padding:4px 10px;font-size:11px}
.wfa-spacer{flex:1}
.wfa-toolbar{display:flex;align-items:center;gap:2px;padding:0 8px;border-bottom:1px solid var(--line);background:var(--card)}
.wfa-tb{border:0;background:transparent;color:var(--muted);width:32px;height:30px;border-radius:6px;cursor:pointer;
  display:grid;place-items:center;position:relative}
.wfa-tb:hover{background:var(--brand-soft);color:var(--ink)}
.wfa-tb .material-symbols-outlined{font-size:20px}
.wfa-tb.wide{width:auto;padding:0 8px;font-size:12px;font-family:var(--mono)}
.wfa-sep{width:1px;height:20px;background:var(--line);margin:0 6px}
.wfa-badge{position:absolute;top:0;right:0;min-width:15px;height:15px;border-radius:8px;background:var(--err);
  color:#fff;font-size:9px;line-height:15px;text-align:center;padding:0 3px}
.wfa-body{display:grid;grid-template-columns:220px minmax(0,1fr) 310px;min-height:0}
.wfa-body.no-left{grid-template-columns:0 minmax(0,1fr) 310px}
.wfa-body.no-right{grid-template-columns:220px 1fr 0}
.wfa-body.no-left.no-right{grid-template-columns:0 1fr 0}
.wfa-left,.wfa-right{display:flex;flex-direction:column;min-height:0;overflow:hidden;background:var(--card)}
.wfa-left{border-right:1px solid var(--line)}
.wfa-right{border-left:1px solid var(--line)}
.wfa-search{margin:8px;display:flex;align-items:center;border:1px solid var(--line);border-radius:6px;padding:0 6px}
.wfa-search input{border:0;background:transparent;flex:1;height:28px;outline:none;color:var(--ink)}
.wfa-left-list{overflow:auto;flex:1;padding-bottom:10px}
.wfa-left details{border-top:1px solid var(--line)}
.wfa-left summary{cursor:pointer;padding:8px 10px;font-weight:600;display:flex;gap:6px;align-items:center}
.wfa-left summary .material-symbols-outlined{font-size:18px;color:var(--brand)}
.wfa-left summary small{color:var(--dim);font-weight:400}
.wfa-tiles{display:grid;grid-template-columns:1fr 1fr;gap:6px;padding:4px 10px 10px}
.wfe-tool{border:1px solid var(--line);border-radius:6px;padding:6px;cursor:grab;display:grid;justify-items:center;
  gap:3px;text-align:center;font-family:var(--mono);font-size:10px;line-height:1.2;word-break:break-all;background:var(--card-low)}
.wfe-tool .material-symbols-outlined{font-size:20px;color:var(--brand)}
.wfe-tool:hover{border-color:var(--brand);background:var(--brand-soft)}
.wfe-control-tiles{grid-template-columns:repeat(4,minmax(0,1fr));gap:3px;padding:3px 7px 7px}
.wfe-control-tool{min-width:0;min-height:32px;padding:3px 2px;border-radius:5px;gap:1px;font:700 9px var(--mono);line-height:1;color:var(--ink);cursor:pointer;}
.wfe-control-tool .material-symbols-outlined{font-size:15px;color:var(--brand)}
.wfa-canvas{position:relative;overflow:hidden;background:var(--bg-lowest);
  background-image:linear-gradient(var(--line) 1px,transparent 1px),linear-gradient(90deg,var(--line) 1px,transparent 1px);
  background-size:20px 20px}
.wfa-canvas #wfe-drawflow{position:absolute;inset:0}
.wfa-ptabs{display:grid;grid-template-columns:1fr 1fr;border-bottom:1px solid var(--line)}
.wfa-ptabs button{border:0;background:transparent;padding:10px;font-weight:600;cursor:pointer;color:var(--muted)}
.wfa-ptabs button.on{color:var(--ink);box-shadow:0 -2px 0 var(--brand) inset}
.wfa-pane{overflow-y:auto;overflow-x:hidden;flex:1;padding:10px 12px;display:grid;gap:10px;align-content:start}
.wfa-pane>*,.wfe-list>*,.wfe-row>*,.wfe-param>*{min-width:0}
.wfa-sec>summary{cursor:pointer;font-weight:700;font-size:12px;padding:4px 0;display:flex;gap:6px;align-items:center}
.wfa-sec>div{display:grid;gap:8px;padding:6px 0 4px}
.wfa-status{display:flex;gap:16px;align-items:center;padding:0 12px;border-top:1px solid var(--line);
  background:var(--card-low);font-size:11px;color:var(--muted)}
.wfa-status span:first-child{flex:1}
.wfe-empty{position:absolute;inset:0;display:grid;place-items:center;color:var(--muted);pointer-events:none;
  text-align:center;padding:20px;font-size:13px}
.wfe-props label{font-size:12px;color:var(--muted);display:block;margin-bottom:3px}
.wfe-props input,.wfe-props select,.wfe-props textarea{width:100%}
.wfe-props input[type=checkbox]{width:auto;margin-right:6px}
.wfe-check{display:flex;align-items:center;font-size:12px;color:var(--muted)}
.wfe-props textarea{font-family:var(--mono);font-size:12px;min-height:70px}
.wfe-param{border:1px solid var(--line);border-radius:8px;padding:8px;display:grid;gap:6px}
.wfe-step-head{display:grid;gap:3px;padding-bottom:6px;border-bottom:1px solid var(--line)}
.wfe-step-title{font-weight:700;font-size:15px}
.wfe-step-intro{font-size:12px;color:var(--ink)}
.wfe-group-title{font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
.wfe-group{border-top:1px solid var(--line);padding-top:6px}
.wfe-group>summary{cursor:pointer;font-size:12px;font-weight:700;color:var(--muted);padding:4px 0}
.wfe-group[open]>summary{margin-bottom:8px}
.wfe-group>*+*{margin-top:10px}
.wfe-f{display:grid;gap:4px;position:relative}
.wfe-f-label{display:flex;justify-content:space-between;align-items:baseline;gap:8px;font-size:12px;font-weight:600}
.wfe-f-label code{font-size:10px;color:var(--dim);font-weight:400}
.wfe-f-row{display:flex;gap:4px;align-items:flex-start}
.wfe-f-row>input,.wfe-f-row>select,.wfe-f-row>textarea{flex:1;min-width:0}
.wfe-link{flex:none;width:32px;height:32px;border:1px solid var(--line);border-radius:6px;background:var(--card-low);
  color:var(--brand);cursor:pointer;display:grid;place-items:center}
.wfe-link:hover{border-color:var(--brand)}
.wfe-link .material-symbols-outlined{font-size:18px}
.wfe-chip{display:flex;align-items:center;gap:6px;border:1px solid var(--brand);background:var(--brand-soft);
  border-radius:16px;padding:4px 6px 4px 10px;font-size:12px;font-family:var(--mono);min-width:0}
.wfe-chip span:nth-child(2){flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.wfe-chip .material-symbols-outlined{font-size:16px;color:var(--brand)}
.wfe-chip button{border:0;background:transparent;color:var(--muted);cursor:pointer;font-size:13px}
.wfe-pop{position:absolute;right:0;top:100%;z-index:30;width:250px;max-height:280px;overflow:auto;background:var(--card);
  border:1px solid var(--line);border-radius:8px;box-shadow:var(--shadow-lg);padding:6px;display:grid;gap:2px}
.wfe-pop button{border:0;background:transparent;text-align:left;padding:5px 8px;border-radius:6px;cursor:pointer;
  color:var(--ink);font-size:12px;font-family:var(--mono)}
.wfe-pop button:hover{background:var(--brand-soft)}
.wfe-pop-title{font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);padding:6px 8px 2px}
.wfe-pop-sub{font-size:11px;font-weight:700;padding:4px 8px 0}
.wfe-returns{font-size:11px;color:var(--muted);border-top:1px solid var(--line);padding-top:6px}
.wfe-param-head{display:flex;justify-content:space-between;gap:6px;align-items:center;font-family:var(--mono);font-size:12px}
.wfe-param-head select{width:auto;max-width:58%}
.wfe-req{color:var(--err)}
.wfe-src{display:flex;gap:2px;border:1px solid var(--line);border-radius:7px;padding:2px;background:var(--bg)}
.wfe-src button{flex:1;border:0;background:transparent;border-radius:5px;padding:4px 2px;font-size:11px;cursor:pointer;
  color:var(--muted);display:flex;align-items:center;justify-content:center;gap:3px;min-width:0}
.wfe-src button .material-symbols-outlined{font-size:14px}
.wfe-src button.on{background:var(--brand-soft);color:var(--ink);font-weight:700}
.wfe-src-body{display:grid;gap:5px}
.wfe-note{font-size:11px;color:var(--muted)}
.wfe-note.warn{color:var(--warn)}
.wfe-sec-box{border:1px solid var(--line);border-radius:8px;padding:8px;display:grid;gap:8px;background:var(--bg)}
.wfe-sec-box>.wfe-group-title{display:flex;align-items:center;gap:5px}
.wfe-sec-box>.wfe-group-title .material-symbols-outlined{font-size:15px;color:var(--brand)}
.wfe-combo{position:relative}
.wfe-code{width:100%;font:12px/1.5 ui-monospace,Consolas,monospace;tab-size:4;white-space:pre;resize:vertical}
.wfe-combo-list{position:absolute;left:0;right:0;top:100%;z-index:40;max-height:300px;overflow:auto;background:var(--card);
  border:1px solid var(--line);border-radius:8px;box-shadow:0 8px 24px rgba(0,0,0,.18);margin-top:2px}
.wfe-combo-list button{display:grid;width:100%;text-align:left;border:0;background:transparent;padding:6px 9px;cursor:pointer;
  border-bottom:1px solid var(--line);gap:1px}
.wfe-combo-list button:hover,.wfe-combo-list button.on{background:var(--brand-soft)}
.wfe-combo-list b{font-size:12px}
.wfe-combo-list code{font-size:10px;color:var(--brand)}
.wfe-combo-list small{font-size:10px;color:var(--muted)}
.wfe-combo-empty{padding:8px;font-size:11px;color:var(--muted)}
.wfe-ins-row{display:flex;gap:4px;flex-wrap:wrap}
.wfe-coll-row{display:flex;gap:4px;align-items:flex-start;border:1px solid var(--line);border-radius:7px;padding:4px;
  background:var(--bg);flex-wrap:wrap}
.wfe-coll-row>.wfe-cell{flex:1 1 140px;min-width:0}
.wfe-coll-row>.wfe-kv-key{flex:0 1 110px;min-width:0}
.wfe-cell>input{flex:1;min-width:0}
.wfe-cell>select{flex:0 0 34px;width:34px;padding:0 2px}
.wfe-ins-row select{flex:1;min-width:0}
.wfe-flow-notify{border-radius:22px;border-color:var(--ok);background:color-mix(in srgb,var(--ok) 12%,var(--card));min-height:60px}
.wfe-flow-timer{border-radius:22px;border-color:var(--warn);background:color-mix(in srgb,var(--warn) 12%,var(--card));min-height:60px}
.wfe-flow-stop{border-radius:50%;width:120px;height:120px;border-color:var(--err);
  background:color-mix(in srgb,var(--err) 14%,var(--card))}
.wfe-flow-shape .wfe-flow-txt{font-size:10px;color:var(--muted);max-width:150px;overflow:hidden;text-overflow:ellipsis;
  white-space:nowrap}
#wfe-drawflow .drawflow-node.wfe-control-stop{width:124px}
#wfe-drawflow .drawflow-node.wfe-st-stopped{border-color:var(--err)}
#wfe-drawflow .drawflow-node.wfe-st-stopped .wfe-flow-shape{background:color-mix(in srgb,var(--err) 30%,var(--card))}
.wfe-help{font-size:11px;color:var(--dim)}
.wfe-row{display:grid;grid-template-columns:1fr 1fr;gap:6px}
.wfe-row.wfe-for-item{grid-template-columns:minmax(0,1fr) 32px;align-items:center}
.wfe-for-item button[data-for-item-del]{width:32px;height:32px;min-height:32px;padding:0;display:grid;place-items:center;font-size:14px;line-height:1;border-radius:8px}
.wfe-list{display:grid;gap:8px}
.wfe-item{border:1px solid var(--line);border-radius:8px;padding:8px;display:grid;gap:6px}
.wfe-problems{margin:0;padding-left:18px;font-size:12px;color:var(--err);display:grid;gap:4px}
.wfe-problems li[data-goto]{cursor:pointer;text-decoration:underline dotted}
.wfe-menu{position:absolute;z-index:40;background:var(--card);border:1px solid var(--line);border-radius:8px;
  box-shadow:var(--shadow);padding:4px;min-width:170px;display:grid}
.wfe-menu button{border:0;background:transparent;text-align:left;padding:7px 10px;border-radius:7px;cursor:pointer;
  color:var(--ink);display:flex;gap:8px;align-items:center;font-size:13px}
.wfe-menu button:hover{background:var(--brand-soft)}
.wfe-menu button.danger{color:var(--err)}
.wfe-run-box{display:grid;gap:6px;font-size:12px}
.wfe-run-state{font-weight:700}
.wfe-run-box ul{margin:0;padding-left:16px;font-family:var(--mono);font-size:11px;word-break:break-all}
.wfe-run-box .err{color:var(--err)}
.wfe-dyn{border:1px dashed var(--brand);border-radius:8px;padding:6px;display:grid;gap:8px;min-width:0}
.wfe-dyn-head{display:flex;justify-content:space-between;align-items:center;font-size:12px;font-weight:700}
.wfe-out-tag{font-size:10px;color:var(--brand);margin-left:4px}
@keyframes wfe-pulse{0%,100%{box-shadow:0 0 0 2px rgba(242,178,85,.25)}50%{box-shadow:0 0 0 6px rgba(242,178,85,.12)}}
#wfe-drawflow .drawflow-node.wfe-st-running{border-color:var(--warn);animation:wfe-pulse 1.4s infinite}
#wfe-drawflow .drawflow-node.wfe-st-done,#wfe-drawflow .drawflow-node.wfe-st-reused{border-color:var(--ok)}
#wfe-drawflow .drawflow-node.wfe-st-error{border-color:var(--err);box-shadow:0 0 0 2px var(--err-soft)}
#wfe-drawflow .drawflow-node.wfe-st-cancelled,#wfe-drawflow .drawflow-node.wfe-st-skipped{opacity:.6}
#wfe-drawflow .drawflow-node.wfe-st-running:not(.wfe-control){background:color-mix(in srgb,var(--warn) 12%,var(--card));border-width:2px}
#wfe-drawflow .drawflow-node.wfe-st-running .wfe-node-head{background:color-mix(in srgb,var(--warn) 25%,var(--card))}
#wfe-drawflow .drawflow-node.wfe-st-done:not(.wfe-control),#wfe-drawflow .drawflow-node.wfe-st-reused:not(.wfe-control){background:color-mix(in srgb,var(--ok) 9%,var(--card))}
#wfe-drawflow .drawflow-node.wfe-st-done .wfe-node-head,#wfe-drawflow .drawflow-node.wfe-st-reused .wfe-node-head{background:color-mix(in srgb,var(--ok) 18%,var(--card))}
#wfe-drawflow .drawflow-node.wfe-st-error:not(.wfe-control){background:color-mix(in srgb,var(--err) 12%,var(--card))}
#wfe-drawflow .drawflow-node.wfe-st-error .wfe-node-head{background:color-mix(in srgb,var(--err) 22%,var(--card))}
.wfe-st-badge{margin-left:auto;font-size:9px;font-weight:700;letter-spacing:.04em}
/* menu de enlaces: las cajas mas atras van plegadas */
.wfe-pop-far summary{cursor:pointer;font-size:11px;color:var(--muted);padding:4px 0}
/* color del servidor MCP de cada caja y luz de estado durante la corrida */
.wfe-srv{border-left:5px solid var(--srv);border-radius:8px}
.wfe-srv .wfe-node-head .material-symbols-outlined{color:var(--srv)}
.wfe-led{width:9px;height:9px;border-radius:50%;margin-left:auto;flex:none;background:var(--outline)}
.wfe-flow-shape{position:relative}
.wfe-flow-shape .wfe-led{position:absolute;top:7px;right:7px}
#wfe-drawflow .wfe-st-running .wfe-led{background:var(--warn);box-shadow:0 0 6px 2px var(--warn);animation:wfe-blink .8s infinite}
#wfe-drawflow .wfe-st-done .wfe-led,#wfe-drawflow .wfe-st-reused .wfe-led{background:var(--ok);box-shadow:0 0 5px 1px var(--ok)}
#wfe-drawflow .wfe-st-error .wfe-led,#wfe-drawflow .wfe-st-stopped .wfe-led{background:var(--err);box-shadow:0 0 5px 1px var(--err)}
#wfe-drawflow .connection.wfe-flow-live .main-path{stroke:var(--warn);stroke-dasharray:8 6;animation:wfe-dash .7s linear infinite}
#wfe-drawflow .connection.wfe-flow-done .main-path{stroke:var(--ok)}
@keyframes wfe-blink{50%{opacity:.25}}
@keyframes wfe-dash{to{stroke-dashoffset:-14}}
@media (prefers-reduced-motion:reduce){#wfe-drawflow .wfe-st-running .wfe-led,#wfe-drawflow .connection.wfe-flow-live .main-path{animation:none}}
/* cajas del lienzo (Drawflow) */
#wfe-drawflow .drawflow-node{background:var(--card);border:1px solid var(--outline);border-radius:8px;color:var(--ink);
  width:210px;padding:0;box-shadow:var(--shadow-sm)}
#wfe-drawflow .drawflow-node.wfe-control{width:180px;background:transparent;border:0;box-shadow:none}
.wfe-flow-shape{min-height:82px;display:grid;place-content:center;justify-items:center;gap:3px;text-align:center;background:var(--brand-soft);color:var(--ink);border:2px solid var(--brand);padding:12px;font-size:12px}
.wfe-flow-shape small{font:10px var(--mono);color:var(--muted)}
.wfe-flow-if,.wfe-flow-elif{clip-path:polygon(50% 0,100% 50%,50% 100%,0 50%);width:176px;height:100px;background:color-mix(in srgb,var(--brand-soft) 78%,var(--card));}
.wfe-flow-for{border-radius:20px;border-color:var(--warn);background:color-mix(in srgb,var(--warn) 12%,var(--card))}
.wfe-flow-workspace{border-radius:8px;border-color:var(--brand);background:color-mix(in srgb,var(--brand) 13%,var(--card));clip-path:polygon(10% 0,100% 0,90% 100%,0 100%)}
.wfe-flow-script{border-radius:8px;border-color:var(--ok);background:color-mix(in srgb,var(--ok) 12%,var(--card))}
.wfe-flow-else{border-radius:6px;border-style:dashed}
.wfe-flow-and,.wfe-flow-or,.wfe-flow-xor,.wfe-flow-not{border-radius:18px;min-height:55px}
#wfe-drawflow :is(.wfe-control-if,.wfe-control-elif,.wfe-control-and,.wfe-control-or,.wfe-control-xor,.wfe-control-not) .output.output_1:after{content:'Sí';position:absolute;left:-3px;top:15px;font-size:9px;color:var(--ok)}
#wfe-drawflow :is(.wfe-control-if,.wfe-control-elif,.wfe-control-and,.wfe-control-or,.wfe-control-xor,.wfe-control-not) .output.output_2:after{content:'No';position:absolute;left:-3px;top:15px;font-size:9px;color:var(--err)}
#wfe-drawflow .wfe-control-for .output.output_1:after{content:'cuerpo';position:absolute;left:-8px;top:15px;font-size:8px;color:var(--brand)}
#wfe-drawflow .wfe-control-for .output.output_2:after{content:'salida';position:absolute;left:-8px;top:15px;font-size:8px;color:var(--muted)}
#wfe-drawflow .drawflow-node.selected{border-color:var(--brand);box-shadow:0 0 0 2px var(--brand-soft)}
#wfe-drawflow .drawflow-node.wfe-bad{border-color:var(--err);box-shadow:0 0 0 2px var(--err-soft)}
#wfe-drawflow .drawflow-node .input,#wfe-drawflow .drawflow-node .output{background:var(--card-high);
  border:2px solid var(--brand);width:14px;height:14px}
#wfe-drawflow .drawflow-node .drawflow-delete{display:none}
#wfe-drawflow .connection .main-path{stroke:var(--brand);stroke-width:2.5px}
#wfe-drawflow .connection .main-path.selected{stroke:var(--err);stroke-width:4px;filter:drop-shadow(0 0 3px var(--err-soft))}
#wfe-drawflow .drawflow-node.wfe-st-running .wfe-flow-shape{background:color-mix(in srgb,var(--warn) 30%,var(--card));border-color:var(--warn);color:var(--ink)}
#wfe-drawflow .drawflow-node.wfe-st-done .wfe-flow-shape,#wfe-drawflow .drawflow-node.wfe-st-reused .wfe-flow-shape{background:color-mix(in srgb,var(--ok) 20%,var(--card));border-color:var(--ok)}
#wfe-drawflow .drawflow-node.wfe-st-error .wfe-flow-shape{background:color-mix(in srgb,var(--err) 20%,var(--card));border-color:var(--err)}
#wfe-drawflow .drawflow-node.wfe-st-skipped .wfe-flow-shape,#wfe-drawflow .drawflow-node.wfe-st-cancelled .wfe-flow-shape{opacity:.58}
#wfe-drawflow .drawflow-delete{background:var(--err);color:#fff;border:0}
.wfe-node-head{display:flex;gap:6px;align-items:center;padding:6px 10px;background:var(--brand-soft);border-radius:8px 8px 0 0;
  font-size:10px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted)}
.wfe-node-head .material-symbols-outlined{font-size:16px;color:var(--brand)}
.wfe-node{padding:8px 10px;display:grid;gap:2px}
.wfe-node-id{font-weight:700;font-size:13px}
.wfe-node-tool{font-family:var(--mono);font-size:11px;color:var(--muted);word-break:break-all}
</style>
"""


def _item(icon: str, label: str, attrs: str) -> str:
    return f'<button {attrs}><span class="material-symbols-outlined">{icon}</span>{label}</button>'


def _menu(label: str, *items: str) -> str:
    return (f'<div class="wfa-menu"><button data-wfa-menu>{label}</button>'
            f'<div class="wfa-drop">{"".join(items)}</div></div>')


def _tb(icon: str, title: str, act: str, extra: str = "") -> str:
    return (f'<button class="wfa-tb" data-wfe-act="{act}" title="{title}">'
            f'<span class="material-symbols-outlined">{icon}</span>{extra}</button>')


_SEP = '<span class="wfa-sep"></span>'


def editor_html(templates: str = "") -> str:
    """La aplicacion de workflows. `templates`: las <template> de las ventanas que abre el menu Archivo (mis
    workflows, registrar, carpeta), que arma la vista con los datos del estado."""
    archivo = _menu(
        "Archivo",
        _item("note_add", "Nueva receta", 'data-wfe-act="new"'),
        _item("folder_open", "Abrir…", 'data-wfe-act="openfile"'),
        _item("save", "Guardar", 'data-wfe-act="save"'),
        "<hr>",
        _item("list_alt", "Mis workflows…", 'data-modal-tpl="tpl-wf-list" data-modal-title="Mis workflows" data-modal-size="wide"'),
        _item("upload_file", "Registrar workflow…", 'data-modal-tpl="tpl-wf-register" data-modal-title="Registrar workflow"'),
        _item("folder_special", "Carpeta de workflows…",
              'data-modal-tpl="tpl-wf-folder" data-modal-title="Carpeta de workflows"'))
    editar = _menu(
        "Editar",
        _item("tune", "Configurar paso", 'data-wfe-act="config"'),
        _item("content_copy", "Duplicar paso", 'data-wfe-act="duplicate"'),
        _item("delete", "Eliminar paso", 'data-wfe-act="delete"'),
        "<hr>",
        _item("fact_check", "Validar receta", 'data-wfe-act="validate"'))
    ver = _menu(
        "Ver",
        _item("zoom_in", "Acercar", 'data-wfe-act="zoom_in"'),
        _item("zoom_out", "Alejar", 'data-wfe-act="zoom_out"'),
        _item("fit_screen", "Ajustar a la vista", 'data-wfe-act="fit"'),
        _item("crop_free", "Tamaño normal (100 %)", 'data-wfe-act="zoom_reset"'),
        "<hr>",
        _item("left_panel_open", "Panel de herramientas", 'data-wfe-act="left"'),
        _item("right_panel_open", "Panel de propiedades", 'data-wfe-act="right"'))
    receta = _menu(
        "Receta",
        _item("play_arrow", "Ejecutar…", 'data-wfe-act="run"'),
        _item("stop_circle", "Cancelar ejecución", 'data-wfe-act="cancel"'),
        "<hr>",
        _item("login", "Entradas", 'data-wfe-act="inputs"'),
        _item("logout", "Salidas", 'data-wfe-act="outputs"'),
        _item("report", "Problemas", 'data-wfe-act="problems"'))
    toolbar = "".join([
        _tb("left_panel_open", "Panel de herramientas", "left"),
        '<button class="wfa-tb wide" data-wfe-act="zoom_reset" title="Tamaño normal" id="wfe-zoom">100 %</button>',
        _tb("zoom_in", "Acercar", "zoom_in"), _tb("zoom_out", "Alejar", "zoom_out"),
        _tb("fit_screen", "Ajustar a la vista", "fit"), _SEP,
        _tb("tune", "Configurar paso", "config"), _tb("content_copy", "Duplicar paso", "duplicate"),
        _tb("delete", "Eliminar paso", "delete"),
        '<button class="wfa-tb" data-wfe-act="unlink" id="wfe-unlink" title="Eliminar conexión seleccionada (primero haz clic en la línea)" aria-label="Eliminar conexión seleccionada" disabled><span class="material-symbols-outlined">link_off</span></button>', _SEP,
        _tb("login", "Entradas", "inputs"), _tb("logout", "Salidas", "outputs"),
        _tb("report", "Problemas", "problems", '<span class="wfa-badge" id="wfe-nprob" hidden></span>'),
        _tb("fact_check", "Validar", "validate"), _SEP,
        _tb("play_arrow", "Ejecutar la receta", "run"), _tb("stop_circle", "Cancelar la ejecución", "cancel"),
        '<span class="wfa-spacer"></span>',
        _tb("right_panel_open", "Panel de propiedades", "right"),
    ])
    return _CSS + f"""
<div class="wfa" id="wfe-root">
  <div class="wfa-menubar">
    <span class="material-symbols-outlined wfa-logo">account_tree</span>
    <span class="wfa-title" id="wfe-title">Receta sin título</span>
    {archivo}{editar}{ver}{receta}
    <span class="wfa-spacer"></span>
    <button class="ghost sm" data-wfe-act="run"><span class="material-symbols-outlined">play_arrow</span> Ejecutar</button>
    <button class="primary sm" data-wfe-act="save"><span class="material-symbols-outlined">save</span> Guardar</button>
  </div>
  <div class="wfa-toolbar">{toolbar}</div>
  <div class="wfa-body" id="wfe-body">
    <div class="wfa-left" id="wfe-pal">
      <label class="wfa-search"><input id="wfe-search" placeholder="Buscar herramienta…">
        <span class="material-symbols-outlined">search</span></label>
      <div class="wfa-left-list" id="wfe-palette"></div>
    </div>
    <div class="wfa-canvas" id="wfe-canvas" title="Usa la rueda del mouse para acercar o alejar">
      <div id="wfe-drawflow"></div>
      <div class="wfe-empty" id="wfe-empty">Arrastra una herramienta del panel izquierdo (o haz clic en ella).<br>
        Une la salida de una caja con la entrada de otra para usar su resultado.</div>
      <div class="wfe-menu" id="wfe-menu" hidden>
        <button data-wfe-menu="config"><span class="material-symbols-outlined">tune</span>Configurar</button>
        <button data-wfe-menu="resume"><span class="material-symbols-outlined">resume</span>Retomar desde aquí</button>
        <button data-wfe-menu="duplicate"><span class="material-symbols-outlined">content_copy</span>Duplicar</button>
        <button data-wfe-menu="delete" class="danger"><span class="material-symbols-outlined">delete</span>Eliminar</button>
      </div>
    </div>
    <div class="wfa-right wfe-props" id="wfe-right">
      <div class="wfa-ptabs"><button class="on" data-ptab="recipe">Receta</button><button data-ptab="step">Parámetros</button></div>
      <div class="wfa-pane" data-pane="recipe">
        <div><label for="wfe-name">Nombre</label><input id="wfe-name" maxlength="60" placeholder="Nombre de la receta"></div>
        <div><label for="wfe-desc">Descripción</label><input id="wfe-desc" maxlength="300" placeholder="Qué hace"></div>
        <details class="wfa-sec" id="wfe-sec-inputs" open><summary>Datos que se piden al ejecutar</summary><div id="wfe-inputs"></div></details>
        <details class="wfa-sec" id="wfe-sec-outputs" open><summary>Salidas</summary><div id="wfe-outputs"></div></details>
        <details class="wfa-sec" id="wfe-sec-problems" open><summary>Problemas</summary><div id="wfe-problems"></div></details>
        <details class="wfa-sec" id="wfe-sec-run" open><summary>Última corrida</summary><div id="wfe-run"></div></details>
      </div>
      <div class="wfa-pane" data-pane="step" hidden><div id="wfe-props" style="display:grid;gap:10px"></div></div>
    </div>
  </div>
  <div class="wfa-status"><span id="wfe-status">Cargando herramientas…</span><span id="wfe-folder"></span>
    <span id="wfe-count"></span></div>
</div>
{templates}
"""
