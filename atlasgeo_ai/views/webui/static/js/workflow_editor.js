/* Editor visual de recetas de AtlasGeo (.atlas.json).
 *
 * Cada paso de la receta es una caja del lienzo (Drawflow, vendorizado). Una linea de A a B significa que B va
 * despues de A; al usar en B el resultado de A (`${steps.A.<campo>}`) la linea se crea sola. Las posiciones se
 * guardan en la llave `layout` de la receta (el ejecutor la ignora). Al estilo de draw.io: barra de menus y de
 * iconos arriba, herramientas por servidor a la izquierda (fichas que se arrastran), el lienzo al centro y el panel
 * de propiedades a la derecha (pestaña Receta, o Paso al seleccionar una caja). Si la vista se vuelve a pintar
 * (p. ej. al terminar un job), el lienzo se recupera tal como estaba. Los parametros de un algoritmo de QGIS, una
 * tarea de ENVI o una herramienta de GeoLibre se piden al programa conectado y se muestran como formulario. La receta
 * se ejecuta desde aqui (en el gateway) y cada caja muestra su avance. Usa las funciones globales de app.js:
 * api, esc, toast, openModal, closeModal y `state` (workspaces).
 *
 *   AtlasWfe.init(document.getElementById('wfe-root'));  AtlasWfe.open('<receta>')
 */
(function () {
  'use strict';
  const VENDOR = '/static/js/vendor/drawflow/';
  const REF_STEP = /^\$\{steps\.([^.}]+)\.([^}]+)\}$/;
  const REF_INPUT = /^\$\{inputs\.([^}]+)\}$/;
  const AUTO_DX = 290, AUTO_DY = 130;            // separacion de las cajas al acomodar una receta sin posiciones

  let depsP = null;
  function loadDeps() {
    if (window.Drawflow) return Promise.resolve();
    if (!depsP) {
      depsP = new Promise((resolve, reject) => {
        const l = document.createElement('link');
        l.rel = 'stylesheet'; l.href = VENDOR + 'drawflow.min.css';
        document.head.appendChild(l);
        const s = document.createElement('script');
        s.src = VENDOR + 'drawflow.min.js';
        s.onload = () => resolve();
        s.onerror = () => { depsP = null; reject(new Error('No se pudo cargar el lienzo del editor')); };
        document.head.appendChild(s);
      });
    }
    return depsP;
  }

  // Estado del editor (una sola instancia: la vista se vuelve a crear al entrar).
  const S = { root: null, ed: null, tools: {}, servers: [], nodes: {}, inputs: {}, outputs: {}, current: '',
    problems: [], pane: 'recipe', selected: null, menuNid: null, dirty: false, timer: null, order: [],
    details: {}, job: null, poll: null, open: {}, linking: false, livePoll: null, liveSession: '', liveRevision: 0,
    validationRevision: 0, liveProblems: [],
    lastValidationKey: '', lastConsoleKey: '', lastConsoleStepStates: {},
    srcMode: {}, sources: null, dbLayers: {}, dbFields: {}, dbPick: {}, pendingLink: {}, algoSeq: 0, algoTimer: null,
    seenEvents: 0, notifiedJob: {}, folder: '', stamp: '', syncTimer: null, published: '', externalWarned: '',
    wfSoftware: {} };
  // Parametros tecnicos: van en "Avanzado", no en la lista principal.
  // Como mostrar cada campo lo decide el catalogo del gateway (gateway/workflow_fields.py): ui y link por campo.
  const isLinkable = spec => !(spec && spec.ui) && ((spec && spec.link) || 'all') === 'all';
  const TERMINAL = ['done', 'error', 'cancelled', 'stopped'];
  const LIVE_STALE_S = 600;            // una edicion en vivo sin cambios en 10 min se considera abandonada
  const SYNC_MS = 3000;                // publicar lo abierto al LLM y vigilar cambios del archivo
  // Bloques de control de la paleta: [tipo, icono, nombre, ayuda]. Las decisiones (Switch, AND, OR, XOR, NOT) tienen
  // dos salidas: «Sí» si se cumple y «No» si no; sin «No» unido, la receta se detiene y avisa.
  const STOP_HELP = ' Si no se cumple y «No» está libre, la receta se detiene y te avisa.';
  const CONTROLS = [
    ['if', 'call_split', 'Switch', 'Una condición: sigue por «Sí» o por «No».' + STOP_HELP],
    ['and', 'join_inner', 'AND', 'Sí cuando se cumplen TODAS sus condiciones.' + STOP_HELP],
    ['or', 'join_full', 'OR', 'Sí cuando se cumple AL MENOS UNA de sus condiciones.' + STOP_HELP],
    ['xor', 'join', 'XOR', 'Sí cuando se cumple EXACTAMENTE UNA de sus condiciones.' + STOP_HELP],
    ['not', 'do_not_disturb_on', 'NOT', 'Sí cuando su condición NO se cumple.' + STOP_HELP],
    ['for', 'repeat', 'For', 'Repite el cuerpo N veces o una vez por cada ruta seleccionada; resume validaciones al salir.'],
    ['notify', 'notifications', 'Notify', 'Te avisa en AtlasGeo y en Windows con el mensaje que escribas.'],
    ['timer', 'timer', 'Timer', 'Espera un tiempo, hasta una hora del día o hasta que aparezca un archivo antes de seguir.'],
    ['workspace', 'folder', 'Workspace', 'Copia un artefacto al workspace elegido para entregarlo a otro MCP.'],
    ['script', 'code', 'Script', 'Ejecuta tu propio Python (escrito o de un archivo .py) en el sandbox, tras la revisión de seguridad.'],
    ['stop', 'block', 'Stop', 'Termina la receta como «Detenida» y te avisa con el motivo.'],
  ];
  // elif/else ya no estan en la paleta (el «No» de un Switch los reemplaza); las recetas que los usan siguen abriendo.
  // Nombres de las cajas de control: en ingles, como en el codigo (for, stop...).
  const CONTROL_LABEL = { if: 'Switch', elif: 'Elif', else: 'Else', for: 'For', workspace: 'Workspace', script: 'Script', and: 'AND', or: 'OR',
    xor: 'XOR', not: 'NOT', notify: 'Notify', stop: 'Stop', timer: 'Timer' };
  const CONTROL_ICON = { ...Object.fromEntries(CONTROLS.map(c => [c[0], c[1]])), elif: 'alt_route', else: 'subdirectory_arrow_right' };
  const CONTROL_OUTPUTS = { else: 1, notify: 1, stop: 0, workspace: 1, script: 1, timer: 1 }; // las demas son bifurcaciones
  // Caja Timer: unidades de la espera (se guarda en segundos) y tope por defecto al esperar un archivo.
  const TIMER_UNITS = [['s', 'segundos', 1], ['min', 'minutos', 60], ['h', 'horas', 3600]];
  const TIMER_DEFAULT = { mode: 'duration', seconds: 300 };
  const TIMER_FILE_TIMEOUT_MIN = 60;
  // Campos de una caja que pueden llevar referencias ${...} a otros pasos.
  const refFields = s => [s.arguments, s.code, s.artifact, s.items, s.timer];
  const MULTI = ['and', 'or', 'xor'];                                 // varias condiciones, una por linea
  // Parametros que reciben datos (capa, raster, archivo de entrada): se eligen como Archivo/Base/Resultado/Valor.
  const DATA_INPUT = /^(input|inputs|input_path|input_file|in_path|in_file|path|region|aoi|raster|layer|dem|las_path|vector|mask|source|src|in_features|in_raster|in_dataset|image|overlay|clip|boundary|intersects)$/i;
  // Filtro del explorador de archivos: el tipo pedido y, como alternativa, todos los archivos.
  const fileFilter = (label, patterns) => `${label}|${patterns}|Todos los archivos|*.*`;
  const GEO_FILTER = fileFilter('Datos geoespaciales', '*.geojson;*.json;*.shp;*.gpkg;*.kml;*.kmz;*.tif;*.tiff;*.img;*.vrt;*.las;*.laz;*.sqlite');
  const SCRIPT_FILTER = fileFilter('Python', '*.py');            // caja Script (solo Python)
  const RECIPE_FILTER = fileFilter('Recetas de AtlasGeo', '*.atlas.json');
  const CRS_MODES = [['workspace', 'Del workspace (UTM)'], ['input', 'Del archivo de entrada'],
    ['previous', 'Del resultado anterior'], ['manual', 'Manual (EPSG o zona UTM)']];
  const ICONS = { qgis: 'map', arcgispro: 'public', envi: 'satellite_alt', metashape: 'photo_camera',
    gee: 'cloud', colab: 'data_object', remote_sensing: 'travel_explore', lidar: 'scatter_plot', postgis: 'database', rustgis: 'layers',
    __local__: 'hub' };
  const srvLabel = srv => (srv === '__local__' ? 'AtlasGeo' : srv);
  const iconOf = srv => ICONS[srv] || 'extension';
  // Color de cada servidor MCP en las cajas; uno sin color fijo recibe un tono estable derivado de su nombre.
  const SERVER_COLORS = { qgis: '#589632', arcgispro: '#2c7ac9', rustgis: '#e0752d', gee: '#1a9e8f', envi: '#7b4fc4',
    metashape: '#c43c4f', lidar: '#8a6d3b', postgis: '#336791', remote_sensing: '#c49a1a',
    spatialite: '#5f7d8c', __local__: '#6b7280' };
  const HUE_SPAN = 360;
  function colorOf(srv) {
    if (!srv) return SERVER_COLORS.__local__;
    if (SERVER_COLORS[srv]) return SERVER_COLORS[srv];
    let h = 0;
    for (const ch of srv) h = (h * 31 + ch.charCodeAt(0)) % HUE_SPAN;
    return `hsl(${h} 55% 45%)`;
  }
  const $ = sel => S.root.querySelector(sel);

  /* ------------------------------- catalogo ------------------------------ */
  async function loadCatalog() {
    let d;
    try { d = await api('/api/wfe/catalog'); } catch (e) { d = { online: false, servers: [], message: e.message }; }
    S.tools = {}; S.servers = d.servers || [];
    S.servers.forEach(s => s.tools.forEach(t => { S.tools[t.name] = { ...t, server: s.server }; }));
    const n = Object.keys(S.tools).length;
    status(d.online ? `${n} herramientas de procesamiento disponibles.`
      : (d.message || 'Sin gateway.') + (n ? ` (${n} herramientas en la copia guardada)` : ''), !d.online);
    renderPalette();
  }

  function renderPalette() {
    const q = ($('#wfe-search').value || '').trim().toLowerCase();
    const controls = `<details open><summary><span class="material-symbols-outlined">account_tree</span>Control de flujo</summary><div class="wfa-tiles wfe-control-tiles" style="grid-template-columns:repeat(4,minmax(0,1fr));gap:3px;padding:3px 7px 7px">
      ${CONTROLS.map(([kind, icon, label, help]) =>
        `<button class="wfe-tool wfe-control-tool" data-control="${kind}" title="${esc(label + ': ' + help)}" style="grid-column:auto;position:static;min-width:0;width:100%;height:40px;min-height:40px;padding:2px;gap:1px;font-size:9px;line-height:1.1"><span class="material-symbols-outlined" style="font-size:15px">${icon}</span>${esc(label)}</button>`).join('')}
      </div></details>`;
    const html = controls + S.servers.map((s, i) => {
      // palette=false: herramienta del asistente (consultas, cerebro, estado); no se ofrece para nuevas cajas.
      const items = s.tools.filter(t => t.palette !== false && (!q || t.name.includes(q) || (t.description || '').toLowerCase().includes(q)));
      if (!items.length) return '';
      return `<details ${q || i === 0 ? 'open' : ''}><summary><span class="material-symbols-outlined" style="color:${colorOf(s.server)}">${iconOf(s.server)}</span>
        ${esc(srvLabel(s.server))} <small>(${items.length})</small></summary><div class="wfa-tiles">${items.map(t =>
        `<div class="wfe-tool" draggable="true" data-tool="${esc(t.name)}" title="${esc(t.name + ' — ' + (t.description || ''))}">
          <span class="material-symbols-outlined">${iconOf(s.server)}</span>${esc(t.name.replace(/^(rustgis|gee|metashape)_/, ''))}</div>`
      ).join('')}</div></details>`;
    }).join('');
    $('#wfe-palette').innerHTML = html || '<p class="wfe-help" style="padding:10px">Sin herramientas.</p>';
  }

  function status(msg, warn) {
    const el = $('#wfe-status');
    el.textContent = msg;
    el.style.color = warn ? 'var(--warn)' : '';
  }

  function logToConsole(level, text, openOnIssue) {
    if (typeof addLine !== 'function' || !text) return;
    if (openOnIssue) {
      const box = $('#console');
      if (box) { box.classList.add('open'); document.body.classList.add('console-open'); }
      const title = $('#console-title');
      if (title) title.textContent = level === 'err' ? 'Error en workflow' : 'Aviso de workflow';
      const statusEl = $('#console-status');
      if (statusEl) statusEl.textContent = S.current || 'workflow';
      const dot = $('#console-dot');
      if (dot) { dot.classList.remove('running'); dot.style.background = level === 'err' ? 'var(--err)' : 'var(--brand)'; }
    }
    addLine(level, new Date().toLocaleTimeString(), text, 'workflow');
  }

  /* -------------------------------- pasos -------------------------------- */
  function uniqueId(base) {
    let id = String(base || 'paso').toLowerCase().replace(/^(rustgis|gee|metashape|qgis|arcgis)_/, '')
      .replace(/[^a-z0-9_]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 30) || 'paso';
    if (!/^[a-z]/.test(id)) id = 'p_' + id;
    const used = new Set(Object.values(S.nodes).map(s => s.id));
    if (!used.has(id)) return id;
    let n = 2;
    while (used.has(`${id}_${n}`)) n++;
    return `${id}_${n}`;
  }

  function nodeHtml(step) {
    if (step.control) {
      const k = step.control;
      const detail = k === 'for' ? (Array.isArray(step.items) ? `${step.items.length} rutas` : `${step.count || 1} veces`)
        : k === 'workspace' ? (step.workspace || '')
          : k === 'script' ? `Python${step.file ? ' · ' + String(step.file).split(/[\\/]/).pop() : ''}`
        : ['notify', 'stop'].includes(k) ? (step.message || '')
        : k === 'timer' ? timerText(step.timer)
          : Array.isArray(step.expression) ? step.expression.map(exprText).join(` ${k} `)
            : step.expression !== undefined && step.expression !== null ? exprText(step.expression) : '';
      return `<div class="wfe-flow-shape wfe-flow-${esc(k)}"><span class="wfe-led"></span><span class="material-symbols-outlined">${CONTROL_ICON[k] || 'account_tree'}</span>
        <b>${esc(CONTROL_LABEL[k] || k)}</b>${detail ? `<span class="wfe-flow-txt" title="${esc(detail)}">${esc(detail)}</span>` : ''}<small>${esc(step.id)}</small></div>`;
    }
    const srv = step.server || (S.tools[step.tool] || {}).server || '';
    return `<div class="wfe-srv" style="--srv:${colorOf(srv)}"><div class="wfe-node-head"><span class="material-symbols-outlined">${iconOf(srv)}</span>${esc(srvLabel(srv) || 'herramienta')}<span class="wfe-led"></span></div>
      <div class="wfe-node"><div class="wfe-node-id">${esc(step.id)}</div><div class="wfe-node-tool">${esc(step.tool)}</div></div></div>`;
  }

  function addStep(tool, x, y, step) {
    const meta = S.tools[tool] || {};
    // Caja nueva: el CRS empieza siendo el del workspace (el mismo que usa el ejecutor si la caja no define uno).
    const s = step || { id: uniqueId(tool), tool, server: meta.server && meta.server !== '__local__' ? meta.server : '',
      arguments: tool === DBX_TOOL ? { source: 'spatial_db' } : {}, wait: true, crs: { mode: 'workspace' } };
    if (!step) suggestOutputs(s, meta);
    const nid = S.ed.addNode('step', 1, 1, Math.round(x), Math.round(y), 'wfe-step', {}, nodeHtml(s));
    S.nodes[nid] = s;
    emptyHint();
    return nid;
  }

  // Salidas que la caja propone al crearse (`suggest` del catalogo): dentro del workspace, con el id de la caja.
  function suggestOutputs(step, meta) {
    const props = (meta.schema && meta.schema.properties) || {};
    Object.entries(props).forEach(([n, sp]) => {
      if (sp.suggest && (step.arguments[n] === undefined || step.arguments[n] === '')) {
        step.arguments[n] = sp.suggest.replace('{id}', step.id);
      }
    });
  }

  function addControl(kind, x, y, source) {
    const id = source?.id || uniqueId(CONTROL_LABEL[kind] ? kind : 'bloque');
    const c = source || { id, tool: 'atlas_control', control: kind, arguments: {}, wait: true,
      ...(kind === 'for' ? { count: 2 } : {}), ...(kind === 'script' ? { language: 'py', code: '' } : {}),
      ...(kind === 'workspace' ? { workspace: '', artifact: '', filename: '' } : {}), ...(['if', 'elif', 'not'].includes(kind) ? { expression: '' } : {}),
      ...(MULTI.includes(kind) ? { expression: [] } : {}),
      ...(kind === 'notify' ? { message: 'Terminó ${workspace.name}' } : {}), ...(kind === 'stop' ? { message: '' } : {}),
      ...(kind === 'timer' ? { timer: { ...TIMER_DEFAULT } } : {}) };
    const outputs = kind in CONTROL_OUTPUTS ? CONTROL_OUTPUTS[kind] : 2;
    const nid = S.ed.addNode('control', 1, outputs, Math.round(x), Math.round(y), `wfe-control wfe-control-${kind}`, {}, nodeHtml(c));
    S.nodes[nid] = c; emptyHint(); changed(); return nid;
  }

  // Espera en segundos -> [cantidad, unidad] con la unidad mas grande que la divide exacta (300 -> [5, 'min']).
  function timerParts(seconds) {
    const total = Number(seconds) || TIMER_DEFAULT.seconds;
    const unit = [...TIMER_UNITS].reverse().find(([, , factor]) => total % factor === 0) || TIMER_UNITS[0];
    return [total / unit[2], unit[0]];
  }

  function timerText(timer) {
    const t = timer || {};
    if (t.mode === 'until') return t.time ? `hasta las ${t.time}` : '';
    if (t.mode === 'file') return t.path ? `archivo ${String(t.path).split(/[\\/]/).pop()}` : '';
    const [amount, unit] = timerParts(t.seconds);
    return `${amount} ${unit}`;
  }

  // Expresion declarativa ({"AND": [...]}, {"GTE": [a, b]}...) como texto, igual que recipes.condition_text.
  const TXT_OPS = { EQ: '==', NE: '!=', GT: '>', GTE: '>=', LT: '<', LTE: '<=' };
  function exprText(e) {
    if (typeof e === 'string') return e;
    if (typeof e === 'boolean') return String(e);
    if (!e || typeof e !== 'object' || Object.keys(e).length !== 1) return JSON.stringify(e);
    const [op, args] = Object.entries(e)[0];
    const val = v => (typeof v === 'string' && v.startsWith('${') ? v : JSON.stringify(v));
    const grouped = a => (a && typeof a === 'object' && ('AND' in a || 'OR' in a || 'XOR' in a) ? `(${exprText(a)})` : exprText(a));
    if (['AND', 'OR', 'XOR'].includes(op) && Array.isArray(args)) return args.map(grouped).join(` ${op.toLowerCase()} `);
    if (op === 'NOT') return 'not ' + grouped(args);
    if (op === 'TRUTHY') return val(args);
    if (TXT_OPS[op] && Array.isArray(args) && args.length === 2) return `${val(args[0])} ${TXT_OPS[op]} ${val(args[1])}`;
    return JSON.stringify(e);
  }

  function refreshNode(nid) {
    const el = S.root.querySelector(`#node-${nid} .drawflow_content_node`);
    if (el && S.nodes[nid]) el.innerHTML = nodeHtml(S.nodes[nid]);
  }

  function nidOf(stepId) {
    return Object.keys(S.nodes).find(k => S.nodes[k].id === stepId);
  }

  function link(srcNid, dstNid, output='output_1') {
    if (!srcNid || !dstNid || srcNid === dstNid) return;
    const out = (S.ed.getNodeFromId(srcNid).outputs[output] || { connections: [] }).connections;
    if (out.some(c => String(c.node) === String(dstNid))) return;
    S.linking = true;                                         // conexion por una referencia: no autoenlazar
    try { S.ed.addConnection(srcNid, dstNid, output, 'input_1'); } finally { S.linking = false; }
  }

  // Una caja usa un dato de otra (`${steps.X...}`): solo se dibuja la linea si X no esta ya antes en el flujo; las
  // lineas son la secuencia de trabajo, no cada dato que una caja lee de las anteriores.
  function linkRef(srcNid, dstNid) {
    if (!srcNid || !dstNid || String(srcNid) === String(dstNid) || ancestors(dstNid).includes(String(srcNid))) return;
    link(srcNid, dstNid);
  }

  function emptyHint() {
    const n = Object.keys(S.nodes).length;
    $('#wfe-empty').hidden = n > 0;
    $('#wfe-count').textContent = n === 1 ? '1 paso' : n + ' pasos';
  }

  function canvasPos(clientX, clientY) {
    const r = S.ed.precanvas.getBoundingClientRect();
    return { x: (clientX - r.x) / S.ed.zoom, y: (clientY - r.y) / S.ed.zoom };
  }

  /* ----------------------- referencias y renombres ----------------------- */
  function walk(value, fn) {
    if (typeof value === 'string') return fn(value);
    if (Array.isArray(value)) return value.map(v => walk(v, fn));
    if (value && typeof value === 'object') {
      const o = {};
      Object.entries(value).forEach(([k, v]) => { o[k] = walk(v, fn); });
      return o;
    }
    return value;
  }

  function renameRefs(kind, oldName, newName) {
    const from = '${' + kind + '.' + oldName;
    const to = '${' + kind + '.' + newName;
    const fix = v => v.split(from + '.').join(to + '.').split(from + '}').join(to + '}');
    Object.values(S.nodes).forEach(s => {
      s.arguments = walk(s.arguments, fix);
      s.code = walk(s.code, fix);
      s.artifact = walk(s.artifact, fix);
      s.items = walk(s.items, fix);
      s.timer = walk(s.timer, fix);
    });
    Object.keys(S.outputs).forEach(k => { S.outputs[k] = walk(S.outputs[k], fix); });
  }

  function stepRefs(value, out = new Set()) {
    walk(value, v => { (v.match(/\$\{steps\.([^.}]+)\./g) || []).forEach(m => out.add(m.slice(8, -1))); return v; });
    return out;
  }

  // Cajas conectadas ANTES de `nid` (siguiendo las lineas hacia atras), de la mas cercana a la mas lejana.
  function ancestors(nid) {
    const seen = new Set(), order = [], queue = [String(nid)];
    while (queue.length) {
      const cur = queue.shift();
      let node = null;
      try { node = S.ed.getNodeFromId(cur); } catch (e) { node = null; }
      Object.values((node && node.inputs) || {}).forEach(inp => (inp.connections || []).forEach(c => {
        const src = String(c.node);
        if (!seen.has(src) && S.nodes[src]) { seen.add(src); order.push(src); queue.push(src); }
      }));
    }
    return order;
  }

  // Cajas alcanzables desde una salida de `nid` (output_1 = cuerpo de un For, output_2 = al terminar); desde
  // ahi se siguen todas las salidas.
  function reachFrom(nid, port) {
    const outputsOf = id => {
      try { return S.ed.getNodeFromId(id).outputs || {}; } catch (e) { return {}; }
    };
    const seen = new Set(), queue = [];
    const visit = conns => (conns || []).forEach(c => {
      const dst = String(c.node);
      if (!seen.has(dst)) { seen.add(dst); queue.push(dst); }
    });
    visit((outputsOf(String(nid))[port] || {}).connections);
    while (queue.length) Object.values(outputsOf(queue.shift())).forEach(o => visit(o.connections));
    return seen;
  }

  // For cuyo cuerpo contiene a `nid` (o null): dentro del cuerpo valen ${loop.item}, ${loop.index} y ${loop.count}.
  function loopOf(nid) {
    nid = String(nid);
    return ancestors(nid).find(k => {
      if (S.nodes[k]?.control !== 'for') return false;
      const exit = reachFrom(k, 'output_2');
      return reachFrom(k, 'output_1').has(nid) && !exit.has(nid);
    }) || null;
  }

  const LOOP_REFS = [['${loop.item}', 'Archivo de esta vuelta'], ['${loop.index}', 'Número de vuelta (desde 0)'],
    ['${loop.count}', 'Total de vueltas']];
  const loopRefsOf = nid => (nid && loopOf(nid) ? LOOP_REFS : []);
  // Resultados de las cajas anteriores; el resumen del For que contiene a `nid` aun no existe dentro de su cuerpo.
  const upstreamOf = nid => { const loop = nid ? loopOf(nid) : null; return ancestors(nid).filter(k => k !== loop); };

  // Lo que devuelve una caja (campos de su herramienta; el resultado de un bloque de control).
  function fieldsOf(step) {
    if (step.control === 'for') return ['iterations', 'count', 'items', 'valid_items', 'invalid_items', 'unvalidated_items', 'valid_count', 'invalid_count', 'processed_count', 'all_valid', 'any_valid', 'results'];
    if (step.control === 'script') return ['path', 'output_path', 'stdout', 'produced_files'];
    if (step.control === 'workspace') return ['path', 'paths', 'workspace', 'source'];
    if (['if', 'elif', 'and', 'or', 'xor', 'not'].includes(step.control)) {
      // Una decision pasa lo que entra en ella: la ruta de cada caja (paths.<caja>), las que pasaron y las que no.
      return [...directSources(nidOf(step.id)).map(id => 'paths.' + id), 'passed', 'failed', 'result'];
    }
    if (step.control) return step.control === 'else' ? ['result'] : [];
    return algorithmFieldsOf(step, bandFieldsOf(step, exportFieldsOf(step, (S.tools[step.tool] || {}).fields || [])));
  }

  // Cajas cuyo algoritmo decide sus salidas: una por cada salida del algoritmo elegido (OUTPUT, OUTPUT_RASTER...).
  function algorithmFieldsOf(step, fields) {
    const meta = S.tools[step.tool] || {}, dyn = meta.dynamic, template = meta.algorithm_outputs;
    if (!template || !dyn) return fields;
    const det = S.details[step.tool + ':' + step.arguments[dyn.id_arg]];
    const outs = det && det.params ? det.params.filter(p => p.output).map(p => p.ref || template.replace('{name}', p.name)) : [];
    if (!outs.length) return fields;
    const generic = template.replace('{name}', 'OUTPUT');
    return [...outs, ...fields.filter(f => f !== generic && !outs.includes(f))];
  }

  // Descargas de un catalogo STAC: una ruta por banda (assets.red.output_path...), con las bandas de la busqueda de
  // la que toma los datos: las elegidas en ella o, si no eligio, las que publica su coleccion (loadStacBands).
  // La busqueda STAC de la que toma los datos una caja: por su referencia o, si aun no la tiene, por la linea.
  function stacSearchOf(step) {
    const sid = [...stepRefs(step.arguments)].find(id => (S.nodes[nidOf(id)] || {}).tool === 'search_stac');
    if (sid) return S.nodes[nidOf(sid)];
    const k = ancestors(nidOf(step.id) || '').find(n => (S.nodes[n] || {}).tool === 'search_stac');
    return k ? S.nodes[k] : null;
  }

  // Campo de la propia caja con las bandas elegidas para bajar.
  const OWN_BANDS = { download_assets: 'bands', download_scene: 'assets' };

  function bandsOf(step) {
    const own = getArg(step, OWN_BANDS[step.tool] || '');
    if (Array.isArray(own) && own.filter(Boolean).length) return own.filter(Boolean);
    const search = stacSearchOf(step);
    if (!search) return [];
    const chosen = getArg(search, 'assets');
    if (Array.isArray(chosen) && chosen.filter(Boolean).length) return chosen.filter(Boolean);
    return (S.stacBands || {})[String(getArg(search, 'collection') || '')] || [];
  }

  function bandFieldsOf(step, fields) {
    const template = (S.tools[step.tool] || {}).band_outputs;
    if (!template) return fields;
    const bands = bandsOf(step);
    if (!bands.length) return fields;
    const parent = template.split('.')[0];
    return [...bands.map(b => template.replace('{band}', b)), ...fields.filter(f => f !== parent)];
  }

  async function loadStacBands(nid) {
    S.stacBands = S.stacBands || {};
    let changed = false;
    for (const k of [String(nid), ...ancestors(nid)]) {
      const st = S.nodes[k];
      if (!st || !(S.tools[st.tool] || {}).band_outputs) continue;
      const search = stacSearchOf(st);
      const col = search ? String(getArg(search, 'collection') || '') : '';
      if (!col || S.stacBands[col]) continue;
      try {
        const d = await api('/api/wfe/lookup?kind=stac_asset&q=&collection=' + encodeURIComponent(col));
        S.stacBands[col] = (d.items || []).map(i => i.id);
        changed = S.stacBands[col].length > 0 || changed;
      } catch (e) { S.stacBands[col] = []; }
    }
    return changed;
  }

  // Cajas unidas directamente a la entrada de `nid` (sus ids de paso).
  function directSources(nid) {
    let node = null;
    try { node = nid ? S.ed.getNodeFromId(nid) : null; } catch (e) { node = null; }
    const ids = [];
    Object.values((node && node.inputs) || {}).forEach(inp => (inp.connections || []).forEach(c => {
      const st = S.nodes[String(c.node)];
      if (st && !ids.includes(st.id)) ids.push(st.id);
    }));
    return ids;
  }

  function routeOptions(nid) {
    // El selector de FOR EACH puede añadir la dependencia por referencia; no exige
    // que el usuario dibuje primero una conexión en el lienzo.
    const descendants = new Set(), queue = [String(nid)];
    while (queue.length) {
      const cur = queue.shift();
      let node = null;
      try { node = S.ed.getNodeFromId(cur); } catch (e) { node = null; }
      Object.values((node && node.outputs) || {}).forEach(output => (output.connections || []).forEach(c => {
        const dst = String(c.node);
        if (!descendants.has(dst) && S.nodes[dst]) { descendants.add(dst); queue.push(dst); }
      }));
    }
    const seen = new Set(), options = [];
    Object.keys(S.nodes).filter(k => k !== String(nid) && !descendants.has(k)).forEach(k => {
      const step = S.nodes[k];
      const fields = [...fieldsOf(step)];
      fields.filter(field => /(path|gpkg|file|paths|valid_items|invalid_items)$/i.test(field.split('.').pop()))
        .forEach(field => {
          const ref = '${steps.' + step.id + '.' + field + '}';
          if (!seen.has(ref)) { seen.add(ref); options.push([ref, step.id + ' → ' + field]); }
        });
    });
    return options;
  }

  // Referencias que puede usar una caja: entradas, workspace y SOLO los resultados de las cajas conectadas antes.
  // Cajas que entregan datos justo antes de `nid`: se atraviesan las de control que solo dejan pasar el flujo
  // (Switch, AND, Notify...); un For cuenta como caja anterior solo para lo que va despues de el, no para su cuerpo.
  const DATA_CONTROLS = new Set(['script', 'workspace', 'for']);
  function nearestSources(nid) {
    const loop = loopOf(nid), seen = new Set([String(nid)]), found = [];
    const walk = cur => directSources(cur).forEach(sid => {
      const k = nidOf(sid);
      if (!k || seen.has(k)) return;
      seen.add(k);
      const st = S.nodes[k];
      const passThrough = st.control && (!DATA_CONTROLS.has(st.control) || k === loop);
      if (passThrough) walk(k); else found.push(k);
    });
    walk(String(nid));
    return found;
  }

  const refsOfStep = k => fieldsOf(S.nodes[k]).map(f => ['${steps.' + S.nodes[k].id + '.' + f + '}', S.nodes[k].id + ' → ' + f]);

  // Lo que puede usar una caja, en grupos: su vuelta del For, la caja anterior y, aparte, las cajas mas atras.
  function refGroups(nid) {
    const groups = [];
    const loopRefs = loopRefsOf(nid);
    if (loopRefs.length) groups.push({ title: 'For (esta vuelta)', refs: loopRefs });
    const near = nid ? nearestSources(nid) : [];
    near.forEach(k => groups.push({ title: 'Caja anterior: ' + S.nodes[k].id, step: k, refs: refsOfStep(k) }));
    const far = (nid ? upstreamOf(nid) : Object.keys(S.nodes)).filter(k => !near.includes(k));
    const farRefs = far.flatMap(refsOfStep);
    if (farRefs.length) groups.push({ title: 'Cajas más atrás', far: true, refs: farRefs });
    return groups;
  }

  const optionsHtml = (groups, cur) => groups.filter(g => g.refs.length).map(g => `<optgroup label="${esc(g.title)}">${
    g.refs.map(([v, l]) => `<option value="${esc(v)}" ${v === cur ? 'selected' : ''}>${esc(l)}</option>`).join('')}</optgroup>`).join('');

  // Condiciones listas para un Switch segun lo que devuelve la caja anterior (cantidad, lista, ruta o verdadero/falso).
  const COND_RULES = [
    [/(^|\.)(count|iterations|valid_count|processed_count|scenes_used|shown|size|total)$/, ref => `${ref} >= 1`, 'hay al menos 1'],
    [/(^|\.)(loaded|layersAdded|items|paths|files|scenes|added|layers|valid_items|passed|task_ids)$/, ref => ref, 'no está vacío'],
    [/(^|\.)(path|output_path|OUTPUT|gpkg)$/, ref => `${ref} != ""`, 'generó el archivo'],
    [/(^|\.)(ok|valid|is_valid|all_valid|any_valid|result)$/, ref => ref, 'es verdadero'],
  ];
  function conditionSuggestions(nid) {
    return nearestSources(nid).flatMap(k => fieldsOf(S.nodes[k]).flatMap(f => {
      const rule = COND_RULES.find(([re]) => re.test(f));
      if (!rule) return [];
      const ref = '${steps.' + S.nodes[k].id + '.' + f + '}';
      return [[rule[1](ref), `${S.nodes[k].id}: ${f} ${rule[2]}`]];
    }));
  }

  function refOptions(nid) {
    const opts = [['${workspace.path}', 'carpeta del workspace'], ['${workspace.name}', 'nombre del workspace'],
      ['${workspace.epsg}', 'EPSG del workspace']];
    Object.keys(S.inputs).forEach(n => opts.push(['${inputs.' + n + '}', 'dato ' + n]));
    return [{ title: 'Entradas y workspace', refs: opts }, ...refGroups(nid)];
  }

  function refSelect(exceptNid, target) {
    return `<select data-ref-insert="${esc(target)}"><option value="">Insertar referencia…</option>${
      optionsHtml(refOptions(exceptNid))}</select>`;
  }

  function insertAtCursor(el, text) {
    const a = el.selectionStart ?? el.value.length, b = el.selectionEnd ?? el.value.length;
    el.value = el.value.slice(0, a) + text + el.value.slice(b);
    el.dispatchEvent(new Event('input', { bubbles: true }));
  }

  /* ------------------------------ formularios ----------------------------- */
  const LOOKUP_DELAY_MS = 300;
  const EXPORT_PREFIX = 'export_';              // campos de la seccion Exportar de una caja de codigo
  // Cajas que ejecutan codigo: de donde sale el codigo (una sola fuente) y que archivos acepta cada programa.
  const CODE_SOURCES = [['code', 'edit', 'Escribir'], ['code_file', 'folder_open', 'Cargar archivo'],
    ['script_id', 'inventory_2', 'Script guardado']];
  const LOOKUP_HINTS = {
    gee_collection: 'Escribe: sentinel, landsat, modis… (colección de GEE)',
    gee_source: 'Escribe: srtm, dem, landcover… (imagen o tabla de GEE)',
    gee_band: 'Escribe o elige una banda de la colección',
    stac_collection: 'Escribe: sentinel, landsat, hls, modis, dem… (sensor del catálogo STAC)',
    stac_asset: 'Escribe o elige una banda: red, nir, scl…',
    asprs_class: 'Elige una clase: 2 suelo, 6 edificio, 7 ruido…',
    lidar_model: 'Elige uno de tus modelos entrenados',
    postgis_conn: 'Elige una conexión registrada',
    postgis_table: 'Escribe o elige una tabla de la conexión',
    spatial_db: 'Elige una base registrada',
    spatial_table: 'Escribe o elige una tabla de la base',
    any_db: 'Elige una base o una conexión',
    generated_script: 'Escribe para buscar tus scripts validados',
    workflow_name: 'Escribe para buscar tus workflows',
  };

  function kindOf(spec) {
    if (!spec) return 'string';
    if (Array.isArray(spec.enum)) return 'enum';
    let t = spec.type;
    if (!t && Array.isArray(spec.anyOf)) t = (spec.anyOf.find(x => x.type && x.type !== 'null') || {}).type;
    if (Array.isArray(t)) t = t.find(x => x !== 'null');
    return ['boolean', 'integer', 'number', 'object', 'array'].includes(t) ? t : 'string';
  }

  function labelOf(name, spec) {
    if (spec && spec.title && spec.title !== name) return spec.title;          // nombre claro dado por el catalogo
    const d = String((spec && spec.description) || '').split(/[.(\n]/)[0].trim();
    if (d && d.length <= 48) return d.charAt(0).toUpperCase() + d.slice(1);
    return name.replace(/_/g, ' ').replace(/^./, c => c.toUpperCase());
  }

  function refLabel(v) {
    let m = REF_INPUT.exec(v);
    if (m) return 'Entrada: ' + m[1];
    m = REF_STEP.exec(v);
    if (m) return m[1] + ' → ' + m[2];
    const loop = LOOP_REFS.find(([ref]) => ref === v);
    if (loop) return 'For: ' + loop[1].toLowerCase();
    return v === '${workspace.path}' ? 'Carpeta del workspace' : v;
  }

  const toHex = rgb => '#' + rgb.slice(0, 3).map(n => Math.max(0, Math.min(255, Number(n) || 0)).toString(16).padStart(2, '0')).join('');
  const fromHex = hex => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));

  function editorHtml(kind, spec, v, key) {
    const id = 'wfe-v-' + key.replace(/\W/g, '_');
    if (spec && spec.color) {                                  // [r, g, b]: selector de color, vacio = el por defecto
      const set = Array.isArray(v) && v.length >= 3;
      return `<div class="wfe-f-row"><input type="color" data-color id="${id}" value="${set ? toHex(v) : '#000000'}">
        <span class="wfe-help">${set ? esc(v.join(', ')) : 'por defecto'}</span>
        ${set ? '<button class="ghost sm" data-color-clear title="Volver al color por defecto">✕</button>' : ''}</div>`;
    }
    const d = spec ? spec.default : undefined;
    const def = d !== undefined && d !== null && d !== '' ? 'por defecto: ' + (typeof d === 'string' ? d : JSON.stringify(d)) : '';
    if (key === 'target_workspace') {                          // workspace de destino: lista de los registrados
      const wss = (typeof state !== 'undefined' && state.workspaces) || [];
      return `<select data-val id="${id}"><option value="">El de la ejecución</option>${wss.map(w =>
        `<option value="${esc(JSON.stringify(w.name))}" ${w.name === v ? 'selected' : ''}>${esc(w.name)}</option>`).join('')}</select>`;
    }
    if (spec && spec.lookup && kind === 'string') {            // lista larga (p. ej. colecciones de GEE): buscador
      const txt = v === undefined ? '' : String(v);
      return `<div class="wfe-combo"><input data-val data-lookup="${esc(spec.lookup)}" data-lookup-from="${esc(spec.lookup_from || '')}" id="${id}" value="${esc(txt)}"
        placeholder="${esc(LOOKUP_HINTS[spec.lookup] || def || 'Escribe para buscar…')}" autocomplete="off">
        <div class="wfe-combo-list" hidden></div></div>`;
    }
    if (spec && spec.ui === 'code') {                          // codigo: area de texto (o un archivo en code_file)
      const txt = v === undefined ? '' : String(v);
      return `<textarea data-val id="${id}" class="wfe-code" rows="10" spellcheck="false"
        placeholder="Escribe el código o deja esto vacío y usa un archivo en «code_file»">${esc(txt)}</textarea>`;
    }
    if (kind === 'enum') {
      const labels = (spec && spec.labels) || {};
      return `<select data-val id="${id}"><option value="">${esc(def || '—')}</option>${spec.enum.map(o =>
        `<option value="${esc(JSON.stringify(o))}" ${JSON.stringify(o) === JSON.stringify(v) ? 'selected' : ''}>${esc(String(labels[o] ?? o))}</option>`).join('')}</select>`;
    }
    if (kind === 'boolean') {
      return `<select data-val id="${id}"><option value="">${esc(def || '—')}</option>
        <option value="true" ${v === true ? 'selected' : ''}>sí</option><option value="false" ${v === false ? 'selected' : ''}>no</option></select>`;
    }
    if (kind === 'object' || kind === 'array') {
      const txt = v === undefined ? '' : (typeof v === 'string' ? v : JSON.stringify(v, null, 2));
      return `<textarea data-val id="${id}" placeholder="${esc(def || (kind === 'array' ? '[ … ]' : '{ … }'))}">${esc(txt)}</textarea>`;
    }
    const txt = v === undefined ? '' : (typeof v === 'string' ? v : JSON.stringify(v));
    return `<input data-val id="${id}" value="${esc(txt)}" placeholder="${esc(def)}">`;
  }

  // Un parametro = un campo; el boton de enlace usa una entrada de la receta o el resultado de otro paso.
  function fieldHtml(nid, step, key, spec, required, output) {
    const kind = kindOf(spec);
    const v = getArg(step, key);
    const name = key.includes('/') ? key.split('/')[1] : key;
    const label = labelOf(name, spec);
    const linked = kind !== 'object' && kind !== 'array' && typeof v === 'string' && /^\$\{[^}]+\}$/.test(v.trim());
    const body = linked
      ? `<div class="wfe-chip"><span class="material-symbols-outlined">link</span><span>${esc(refLabel(v.trim()))}</span>
          <button data-unlink title="Quitar el enlace">✕</button></div>`
      : `<div class="wfe-f-row">${editorHtml(kind, spec, v, key)}${spec && spec.file
          ? `<button class="ghost sm" data-pick-file="${esc(spec.file)}" title="Elegir archivo"><span class="material-symbols-outlined">folder_open</span></button>` : ''}${linkButtonHtml(spec)}</div>`;
    const desc = spec && spec.description && String(spec.description).trim() !== label ? spec.description : '';
    return `<div class="wfe-f" data-p="${esc(key)}" data-kind="${kind}">
      <div class="wfe-f-label"><span>${esc(label)}${required ? '<span class="wfe-req"> *</span>' : ''}${
        output ? '<span class="wfe-out-tag">salida</span>' : ''}</span><code>${esc(name)}</code></div>
      ${body}${desc ? `<div class="wfe-help">${esc(desc)}</div>` : ''}<div class="wfe-pop" hidden></div></div>`;
  }

  // Clip de un campo: datos -> resultado de otra caja o entrada de la receta; opcion cerrada -> solo entrada; codigo -> nada.
  function linkButtonHtml(spec) {
    const mode = (spec && spec.link) || 'all';
    if (mode === 'none') return '';
    const title = mode === 'inputs' ? 'Preguntarlo al ejecutar (entrada de la receta)'
      : 'Usar una entrada de la receta o el resultado de otro paso';
    return `<button class="wfe-link" data-linkpick data-linkmode="${esc(mode)}" title="${esc(title)}">
      <span class="material-symbols-outlined">link</span></button>`;
  }

  // De donde sale el codigo de la caja: escrito aqui, un archivo (se lee al ejecutar) o un script guardado.
  function codeModeOf(nid, step, props) {
    const chosen = S.codeMode && S.codeMode[nid];
    if (chosen && props[chosen]) return chosen;
    return CODE_SOURCES.map(([k]) => k).find(k => props[k] && getArg(step, k)) || 'code';
  }

  function codeSourceHtml(nid, step, props) {
    const mode = codeModeOf(nid, step, props);
    const tabs = CODE_SOURCES.filter(([k]) => props[k]).map(([k, icon, label]) =>
      `<button data-code-src="${k}" class="${k === mode ? 'on' : ''}"><span class="material-symbols-outlined">${icon}</span>${label}</button>`).join('');
    // code_file usa su propio boton (Buscar el archivo), que ademas ajusta el lenguaje: sin el boton generico.
    let body = fieldHtml(nid, step, mode, mode === 'code_file' ? { ...props[mode], file: '' } : props[mode], true);
    if (mode === 'code_file') {
      body += `<button class="ghost sm" data-code-browse><span class="material-symbols-outlined">folder_open</span> Buscar el archivo</button>
        <div class="wfe-note">Se lee al ejecutar: si editas el archivo, la receta usa su versión actual.</div>`;
    }
    return `<div class="wfe-sec-box"><div class="wfe-group-title"><span class="material-symbols-outlined">code</span>Código<span class="wfe-req"> *</span></div>
      <div class="wfe-src">${tabs}</div>${body}</div>`;
  }

  function setCodeMode(mode) {
    const nid = S.selected, step = S.nodes[nid];
    if (!step) return;
    S.codeMode = S.codeMode || {};
    S.codeMode[nid] = mode;
    CODE_SOURCES.forEach(([k]) => { if (k !== mode) setArg(step, k, undefined); });   // una sola fuente de codigo
    changed(); renderProps();
  }

  // Caja de codigo que exporta un diccionario: un enlace por archivo (export.files.<clave>.output_path) en vez del
  // objeto entero, que no es una ruta. Las claves se leen del codigo del paso (loadExportKeys).
  const EXPORT_TOOLS = new Set(['gee_run_code']);
  const EXPORT_FILES = 'export.files';
  const EXPORT_SINGLE = ['export.output_path', 'export.task_id', 'export.asset_id'];

  function exportFieldsOf(step, fields) {
    if (!EXPORT_TOOLS.has(step.tool)) return fields;
    const keys = (S.exportKeys || {})[step.id] || [];
    const rest = fields.filter(f => f !== EXPORT_FILES && !(keys.length && EXPORT_SINGLE.includes(f)));
    return [...(keys.length ? ['export.count'] : []), ...keys.map(k => `${EXPORT_FILES}.${k}.output_path`), ...rest];
  }

  async function loadExportKeys(nid) {
    S.exportKeys = S.exportKeys || {};
    S.exportSrc = S.exportSrc || {};
    let changed = false;
    for (const k of ancestors(nid)) {
      const st = S.nodes[k];
      if (!st || !EXPORT_TOOLS.has(st.tool)) continue;
      const body = { code: getArg(st, 'code') || '', code_file: getArg(st, 'code_file') || '', script_id: getArg(st, 'script_id') || '' };
      const sig = JSON.stringify(body);
      if (S.exportSrc[st.id] === sig) continue;
      let keys = [];
      try {
        keys = (await api('/api/wfe/export_keys', { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: sig })).keys || [];
      } catch (e) { keys = []; }
      S.exportSrc[st.id] = sig;
      if (JSON.stringify(keys) !== JSON.stringify(S.exportKeys[st.id] || [])) { S.exportKeys[st.id] = keys; changed = true; }
    }
    return changed;
  }

  function linkPopHtml(nid, key, mode) {
    const name = key.includes('/') ? key.split('/')[1] : key;
    if (mode === 'inputs') {
      return `<div class="wfe-pop-title">Pedirlo al ejecutar</div>
        <button data-newinput="${esc(name)}">＋ Preguntar «${esc(name)}» al ejecutar</button>`;
    }
    const opt = (v, label) => `<button data-linkopt="${esc(v)}">${esc(label)}</button>`;
    const field = ref => ref.split('.').slice(2).join('.').replace(/\}$/, '');
    const groupHtml = g => {
      // Herramienta sin campos conocidos: se escribe el campo de su resultado (p. ej. path).
      if (g.step && !g.refs.length) {
        return S.nodes[g.step].control ? '' : `<div class="wfe-pop-title">${esc(g.title)}</div>
          <input data-customfield="${esc(S.nodes[g.step].id)}" placeholder="campo del resultado, p. ej. path">`;
      }
      const buttons = g.refs.map(([v, label]) => opt(v, g.step ? field(v) : label)).join('');
      return g.far ? `<details class="wfe-pop-far"><summary>${esc(g.title)}</summary>${buttons}</details>`
        : `<div class="wfe-pop-title">${esc(g.title)}</div>${buttons}`;
    };
    const steps = refGroups(nid).map(groupHtml).join('');
    return `${steps || '<div class="wfe-help">Une una caja anterior con esta para usar su resultado.</div>'}
      <div class="wfe-pop-title">Pedirlo al ejecutar</div>
      <button data-newinput="${esc(name)}">＋ Preguntar «${esc(name)}» al ejecutar</button>
      ${/path|dir|folder|output|file|destin/i.test(name) && !/^workspace$/i.test(name)
        ? `<div class="wfe-pop-title">Workspace</div>${opt('${workspace.path}', 'Carpeta del workspace')}` : ''}`;
  }

  /* ----------------------- entradas de datos de una caja ----------------------- */
  function isDataInput(key, spec, detail) {
    if (detail) return !!detail.input;
    if (spec && (spec.file || spec.output)) return false;    // salida o archivo puntual: un campo de ruta
    if (spec && (spec.polygon || spec.input)) return true;   // poligono (bbox) o dato marcado por el catalogo
    const name = key.includes('/') ? key.split('/')[1] : key;
    return DATA_INPUT.test(name) && !['object', 'array', 'boolean', 'integer', 'number'].includes(kindOf(spec));
  }

  const isPathText = v => typeof v === 'string' && !v.includes('${') && /[\\/]/.test(v) && /\.[A-Za-z0-9]{2,7}$/.test(v.trim());

  // Modo actual de una entrada de datos segun su valor: file | db | result | value.
  function sourceOf(v) {
    if (typeof v === 'string') {
      const mi = REF_INPUT.exec(v.trim());
      if (mi) {
        const sp = S.inputs[mi[1]] || {};
        return sp.type === 'layer' && sp.default && typeof sp.default === 'object' ? 'db' : 'file';
      }
      if (REF_STEP.test(v.trim())) return 'result';
      if (isPathText(v)) return 'file';
    }
    return v === undefined ? null : 'value';
  }

  function inputNameFor(step, key) {
    const base = (step.id + '_' + (key.includes('/') ? key.split('/')[1] : key)).toLowerCase()
      .replace(/[^a-z0-9_]+/g, '_').replace(/^[^a-z]+/, '').slice(0, 50) || 'dato';
    return base;
  }

  function dataFieldHtml(nid, step, key, spec, required) {
    const v = getArg(step, key);
    const name = key.includes('/') ? key.split('/')[1] : key;
    const label = labelOf(name, spec);
    const ups = upstreamOf(nid);
    const mode = S.srcMode[nid + '|' + key] || sourceOf(v) || (ups.length ? 'result' : 'file');
    const tabs = [['file', 'description', 'Archivo'], ['db', 'database', 'Base de datos'],
      ['result', 'link', 'Resultado'], ['value', 'edit', 'Valor']].filter(([m]) => !spec || !spec.sources || spec.sources.includes(m)).map(([m, icon, t]) =>
      `<button data-src="${m}" class="${m === mode ? 'on' : ''}" title="${esc(t)}"><span class="material-symbols-outlined">${icon}</span>${t}</button>`).join('');
    let body = '';
    const inRef = typeof v === 'string' ? REF_INPUT.exec(v.trim()) : null;
    const inSpec = inRef ? S.inputs[inRef[1]] || {} : {};
    if (mode === 'file') {
      const path = inRef ? (inSpec.type !== 'layer' || typeof inSpec.default === 'string' ? (inSpec.default || '') : '')
        : isPathText(v) ? v : '';
      body = `<div class="wfe-f-row"><input data-file value="${esc(path)}" placeholder="Ruta del GeoJSON, SHP, GPKG, TIF…">
        <button class="ghost sm" data-browse data-filter="${esc((spec && spec.filter) || '')}" title="Elegir archivo"><span class="material-symbols-outlined">folder_open</span></button></div>
        <div class="wfe-note">Se puede cambiar al ejecutar${inRef ? ` (dato «${esc(inRef[1])}»)` : ''}.</div>`;
    } else if (mode === 'db') {
      const d = inSpec.type === 'layer' && inSpec.default && typeof inSpec.default === 'object' ? inSpec.default : {};
      const src = d.source || S.dbPick.source || 'spatial_db';
      const dbName = d.db || d.conn || '';
      const dbs = (S.sources && S.sources[src]) || [];
      const layers = S.dbLayers[src + ':' + dbName] || [];
      body = `<div class="wfe-row"><select data-db="source"><option value="spatial_db" ${src === 'spatial_db' ? 'selected' : ''}>SpatiaLite / GeoPackage</option>
          <option value="postgis" ${src === 'postgis' ? 'selected' : ''}>PostGIS</option></select>
        <select data-db="name"><option value="">${S.sources ? (dbs.length ? 'Elige la base…' : 'Sin bases registradas') : 'Cargando…'}</option>${
          dbs.map(n => `<option ${n === dbName ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select></div>
        <select data-db="table"><option value="">${dbName ? (layers.length ? 'Elige la tabla o capa…' : 'Cargando capas…') : 'Primero la base'}</option>${
          layers.map(l => `<option value="${esc(l.table)}" ${l.table === d.table ? 'selected' : ''}>${esc(l.table)}${l.type ? ' · ' + esc(l.type) : ''}</option>`).join('')}
          ${d.table && !layers.some(l => l.table === d.table) ? `<option selected>${esc(d.table)}</option>` : ''}</select>
        <input data-db="where" value="${esc(d.where || '')}" placeholder="Filtro (opcional), p. ej. distrito = 'Yanacancha'">
        <div class="wfe-note">Solo ese subconjunto se copia a <code>outputs/inputs/</code> del workspace (reproyectado a su UTM) antes de empezar; la base no se toca.</div>`;
    } else if (mode === 'result') {
      const groups = refGroups(nid), opts = groups.flatMap(g => g.refs.map(([o]) => o));
      const cur = typeof v === 'string' && REF_STEP.test(v.trim()) ? v.trim() : '';
      body = opts.length ? `<select data-result><option value="">Elige el resultado…</option>${optionsHtml(groups, cur)}
        ${cur && !opts.includes(cur) ? `<option value="${esc(cur)}" selected>${esc(refLabel(cur))} (no conectado)</option>` : ''}</select>`
        : '<div class="wfe-note warn">Une una caja anterior con esta para usar su resultado.</div>';
    } else {
      const raw = v === undefined || (typeof v === 'string' && /^\$\{/.test(v.trim())) ? '' : v;
      body = `<div class="wfe-f-row">${editorHtml(kindOf(spec), spec, raw === '' ? undefined : raw, key)}</div>`;
    }
    const desc = spec && spec.description && String(spec.description).trim() !== label ? spec.description : '';
    return `<div class="wfe-f wfe-data" data-p="${esc(key)}" data-kind="${kindOf(spec)}">
      <div class="wfe-f-label"><span>${esc(label)}${required ? '<span class="wfe-req"> *</span>' : ''}</span><code>${esc(name)}</code></div>
      <div class="wfe-src">${tabs}</div><div class="wfe-src-body">${body}</div>
      ${desc ? `<div class="wfe-help">${esc(desc)}</div>` : ''}</div>`;
  }

  /* ------------- listas y objetos sin JSON: filas con valor, resultado o archivo ------------- */
  const PATHY = /path|file|folder|dir|raster|layer|input|output|gpkg|tif/i;

  // Una celda: texto + «usar resultado» (cajas conectadas antes) + explorador si es una ruta.
  function cellHtml(nid, field, value, pathy, lookup) {
    const v = value === undefined || value === null ? '' : (typeof value === 'string' ? value : JSON.stringify(value));
    const groups = refGroups(nid);
    const input = lookup                              // lista larga (bandas de la coleccion): buscador en la fila
      ? `<div class="wfe-combo"><input data-cell="${esc(field)}" data-lookup="${esc(lookup)}" value="${esc(v)}"
          placeholder="${esc(LOOKUP_HINTS[lookup] || 'Escribe para buscar…')}" autocomplete="off"><div class="wfe-combo-list" hidden></div></div>`
      : `<input data-cell="${esc(field)}" value="${esc(v)}" placeholder="${esc(field)}">`;
    return `<div class="wfe-f-row wfe-cell">${input}
      ${groups.some(g => g.refs.length) ? `<select data-cell-ref title="Usar el resultado de una caja conectada antes"><option value="">↤</option>${
        optionsHtml(groups)}</select>` : ''}
      ${pathy ? '<button class="ghost sm" data-cell-browse title="Elegir archivo"><span class="material-symbols-outlined">folder_open</span></button>' : ''}</div>`;
  }

  // Tipo de editor para un objeto o lista segun su esquema (null = solo JSON en Avanzado).
  function collectionKind(step, key, spec) {
    const meta = S.tools[step.tool] || {};
    const fields = (meta.list_items || {})[key] || (spec && spec.items && spec.items.properties && Object.keys(spec.items.properties));
    const kind = kindOf(spec);
    if (kind === 'array' && fields && fields.length) return { kind: 'list', fields };
    if (kind === 'array' && spec && spec.items && ['string', 'number', 'integer'].includes(spec.items.type)) return { kind: 'plist' };
    if (kind === 'object') return { kind: 'kv' };
    return null;
  }

  function collectionHtml(nid, step, key, spec, required, coll, label) {
    const name = key.includes('/') ? key.split('/')[1] : key;
    const v = getArg(step, key);
    let rows = '';
    if (coll.kind === 'list') {
      const items = Array.isArray(v) ? v : [];
      rows = items.map((it, i) => `<div class="wfe-coll-row" data-i="${i}">${coll.fields.map(f =>
        cellHtml(nid, f, (it || {})[f], PATHY.test(f))).join('')}<button class="ghost sm" data-coll-del title="Quitar">✕</button></div>`).join('');
    } else if (coll.kind === 'plist') {
      rows = (Array.isArray(v) ? v : []).map((it, i) => `<div class="wfe-coll-row" data-i="${i}">${
        cellHtml(nid, '__value', it, PATHY.test(name), spec && spec.lookup)}<button class="ghost sm" data-coll-del title="Quitar">✕</button></div>`).join('');
    } else {
      const obj = v && typeof v === 'object' && !Array.isArray(v) ? v : {};
      rows = Object.entries(obj).map(([k, val], i) => `<div class="wfe-coll-row" data-i="${i}">
        <input class="wfe-kv-key" data-cell="__key" value="${esc(k)}" placeholder="parámetro">${
        cellHtml(nid, '__value', val, PATHY.test(k))}<button class="ghost sm" data-coll-del title="Quitar">✕</button></div>`).join('');
    }
    const add = { list: '＋ Agregar', plist: '＋ Agregar', kv: '＋ Parámetro' }[coll.kind];
    const desc = spec && spec.description ? `<div class="wfe-help">${esc(spec.description)}</div>` : '';
    return `<div class="wfe-f wfe-coll" data-p="${esc(key)}" data-coll="${coll.kind}" data-fields="${esc(JSON.stringify(coll.fields || []))}">
      <div class="wfe-f-label"><span>${esc(label || labelOf(name, spec))}${required ? '<span class="wfe-req"> *</span>' : ''}</span><code>${esc(name)}</code></div>
      ${rows || '<div class="wfe-note">Vacío.</div>'}<button class="ghost sm" data-coll-add>${add}</button>${desc}</div>`;
  }

  // Valor escrito en una fila nombre/valor: numero, verdadero/falso o texto (las referencias quedan como texto).
  function looseValue(raw) {
    const t = unquote(String(raw).trim());
    if (/^-?\d+(\.\d+)?$/.test(t)) return Number(t);
    if (t === 'true' || t === 'false') return t === 'true';
    return t;
  }

  // Lee las filas del editor y guarda el arreglo u objeto en el argumento de la caja.
  function readCollection(box) {
    const kind = box.dataset.coll, fields = JSON.parse(box.dataset.fields || '[]');
    const rows = [...box.querySelectorAll(':scope > .wfe-coll-row')];
    const cell = (row, f) => (row.querySelector(`[data-cell="${f}"]`) || {}).value || '';
    if (kind === 'list') {
      return rows.map(r => Object.fromEntries(fields.map(f => [f, unquote(cell(r, f).trim())]).filter(([, x]) => x !== '')));
    }
    if (kind === 'plist') return rows.map(r => looseValue(cell(r, '__value')));
    const out = {};
    rows.forEach(r => { const k = cell(r, '__key').trim(); if (k) out[k] = looseValue(cell(r, '__value')); });
    return out;
  }

  function addCollectionRow(box) {
    const step = S.nodes[S.selected], key = box.dataset.p, cur = getArg(step, key);
    if (box.dataset.coll === 'kv') {
      const obj = cur && typeof cur === 'object' && !Array.isArray(cur) ? { ...cur } : {};
      let name = 'parametro';
      for (let i = 2; name in obj; i++) name = 'parametro_' + i;
      obj[name] = '';
      setArg(step, key, obj);
    } else {
      setArg(step, key, [...(Array.isArray(cur) ? cur : []), box.dataset.coll === 'list' ? {} : '']);
    }
    changed();
    renderProps();
  }

  function saveCollection(box, rerender) {
    const step = S.nodes[S.selected];
    const value = readCollection(box);
    const empty = Array.isArray(value) ? !value.length : !Object.keys(value).length;
    setArg(step, box.dataset.p, empty ? undefined : value);
    stepRefs(getArg(step, box.dataset.p)).forEach(id => linkRef(nidOf(id), S.selected));
    changed();
    if (rerender) renderProps();
  }

  /* ---------------- caja «Cargar desde base de datos» (db_extract_layer) ---------------- */
  const DBX_TOOL = 'db_extract_layer';
  const DBX_KEYS = new Set(['source', 'db', 'conn', 'schema', 'table', 'where']);
  const WHERE_EQ = /^"((?:[^"]|"")+)" = '((?:[^']|'')*)'$/;          // filtro armado por el formulario

  async function loadFields(source, name, table) {
    const k = [source, name, table].join(':');
    if (!name || !table || S.dbFields[k]) return;
    S.dbFields[k] = [];
    try {
      S.dbFields[k] = (await api('/api/wfe/fields?source=' + encodeURIComponent(source) + '&name=' +
        encodeURIComponent(name) + '&table=' + encodeURIComponent(table))).fields || [];
    } catch (e) { toast(e.message, true); }
    renderProps();
  }

  function dbxBase(a) {
    const source = a.source || 'spatial_db';
    return { source, name: (source === 'postgis' ? a.conn : a.db) || '' };
  }

  function prefetchDbx(step) {
    const { source, name } = dbxBase(step.arguments);
    loadSources();
    loadLayers(source, name);
    loadFields(source, name, step.arguments.table);
  }

  function dbxHtml(step) {
    const a = step.arguments, { source, name } = dbxBase(a);
    const dbs = (S.sources && S.sources[source]) || [];
    const layers = S.dbLayers[source + ':' + name] || [];
    const fields = S.dbFields[[source, name, a.table].join(':')] || [];
    const where = String(a.where || ''), m = WHERE_EQ.exec(where);
    const field = m ? m[1].replace(/""/g, '"') : '', value = m ? m[2].replace(/''/g, "'") : '';
    const opt = (v, cur, label) => `<option value="${esc(v)}" ${v === cur ? 'selected' : ''}>${esc(label || v)}</option>`;
    return `<div class="wfe-sec-box"><div class="wfe-group-title"><span class="material-symbols-outlined">database</span>Base de datos<span class="wfe-req"> *</span></div>
      <div class="wfe-row"><select data-dbx="source">${opt('spatial_db', source, 'Local: SpatiaLite / GeoPackage')}${opt('postgis', source, 'Remota: PostGIS / Supabase')}</select>
        <select data-dbx="name"><option value="">${S.sources ? (dbs.length ? 'Elige la base…' : 'Sin bases registradas') : 'Cargando…'}</option>${dbs.map(d => opt(d, name)).join('')}</select></div>
      <select data-dbx="table"><option value="">${name ? (layers.length ? 'Elige la tabla o capa…' : 'Cargando capas…') : 'Primero la base'}</option>${
        layers.map(l => opt(l.table, a.table, l.table + (l.type ? ' · ' + l.type : ''))).join('')}${a.table && !layers.some(l => l.table === a.table) ? opt(a.table, a.table) : ''}</select>
      <div class="wfe-group-title">Filtrar una zona (opcional)</div>
      <div class="wfe-row"><select data-dbx="field"><option value="">Campo…</option>${fields.map(f => opt(f, field)).join('')}${field && !fields.includes(field) ? opt(field, field) : ''}</select>
        <input data-dbx="value" value="${esc(value)}" placeholder="Valor, p. ej. OXAPAMPA"></div>
      ${where && !m ? `<div class="wfe-note">Filtro SQL propio: <code>${esc(where)}</code> (en Avanzado).</div>` : ''}
      <div class="wfe-note">Solo ese subconjunto se guarda en <code>outputs/</code> del workspace con el que ejecutes la receta, en su UTM. La base no se toca.</div></div>`;
  }

  function onDbxField(t) {
    const step = S.nodes[S.selected], a = step.arguments, f = t.dataset.dbx;
    if (f === 'source') { ['db', 'conn', 'table', 'where'].forEach(k => delete a[k]); a.source = t.value; }
    else if (f === 'name') {
      ['db', 'conn', 'table', 'where'].forEach(k => delete a[k]);
      if (t.value) a[dbxBase(a).source === 'postgis' ? 'conn' : 'db'] = t.value;
    } else if (f === 'table') { delete a.where; if (t.value) a.table = t.value; else delete a.table; }
    else if (f === 'where') { if (t.value.trim()) a.where = t.value.trim(); else delete a.where; }
    else {                                                      // campo = valor -> WHERE "CAMPO" = 'valor'
      const box = t.closest('.wfe-sec-box');
      const field = box.querySelector('[data-dbx="field"]').value, value = box.querySelector('[data-dbx="value"]').value;
      if (field && value !== '') a.where = `"${field.replace(/"/g, '""')}" = '${value.replace(/'/g, "''")}'`;
      else delete a.where;
    }
    changed();
    prefetchDbx(step);
    renderProps();
  }

  /* ------------------------------ CRS de la caja ------------------------------ */
  function parseEpsg(raw) {
    const t = String(raw || '').trim().toLowerCase().replace(/^epsg:/, '').replace(/\s+/g, '');
    if (/^\d{4,6}$/.test(t)) return Number(t);
    const m = /^(\d{1,2})(s|sur|south|n|norte|north)$/.exec(t);
    if (m && +m[1] >= 1 && +m[1] <= 60) return (m[2].startsWith('s') ? 32700 : 32600) + Number(m[1]);
    return null;
  }

  // Sin `crs` en la caja el ejecutor usa el del workspace, respetando un CRS que la receta ya le puso a la herramienta.
  function crsHtml(step) {
    const crs = step.crs || null;
    const mode = crs ? crs.mode : 'workspace';
    const meta = S.tools[step.tool] || {};
    const fixed = !crs && meta.crs_arg && step.arguments[meta.crs_arg];
    const how = fixed ? `Esta caja ya fija «${esc(meta.crs_arg)}» = ${esc(step.arguments[meta.crs_arg])}; elige un modo para cambiarlo.`
      : meta.crs_arg ? `Se le pasa a la herramienta en «${esc(meta.crs_arg)}».`
        : 'Las entradas en otro CRS se reproyectan solas a <code>outputs/_crs/</code> antes de ejecutar.';
    return `<div class="wfe-sec-box"><div class="wfe-group-title"><span class="material-symbols-outlined">public</span>CRS<span class="wfe-req"> *</span></div>
      <select data-crs="mode">${CRS_MODES.map(([m, t]) =>
        `<option value="${m}" ${m === mode ? 'selected' : ''}>${t}${!crs && m === 'workspace' ? ' — por defecto' : ''}</option>`).join('')}</select>
      ${mode === 'manual' ? `<input data-crs="epsg" value="${esc(crs.epsg || '')}" placeholder="32718, EPSG:32718 o 18S">
        ${crs.epsg ? `<div class="wfe-note">EPSG:${esc(crs.epsg)}</div>` : '<div class="wfe-note warn">Escribe el EPSG o la zona UTM.</div>'}` : ''}
      <div class="wfe-note">${how}</div></div>`;
  }

  /* --------------------------- algoritmo de la caja --------------------------- */
  function algorithmHtml(step, dyn) {
    const id = step.arguments[dyn.id_arg] || '';
    const group = dyn.group_arg ? step.arguments[dyn.group_arg] || '' : '';
    const shown = group && id ? group + '.' + id : id;
    const title = { run_processing: 'Algoritmo de QGIS', run_envi_task: 'Tarea de ENVI',
      rustgis_run_tool: 'Herramienta de GeoLibre (RustGIS)', rustgis_run_command: 'Comando de RustGIS',
      run_arcpy_tool: 'Herramienta de ArcGIS Pro (arcpy)' }[step.tool] || step.tool;
    const hint = step.tool === 'rustgis_run_command' ? 'Busca: export, addData, layer…' : 'Busca: polygon, clip, ndvi, buffer…';
    return `<div class="wfe-sec-box"><div class="wfe-group-title"><span class="material-symbols-outlined">manage_search</span>${esc(title)}<span class="wfe-req"> *</span></div>
      <div class="wfe-combo"><input data-algo value="${esc(shown)}" placeholder="${esc(hint)}" autocomplete="off">
        <div class="wfe-combo-list" hidden></div></div>
      ${id ? '' : '<div class="wfe-note warn">Elígelo de la lista (es un nombre fijo, no el resultado de otra caja).</div>'}</div>`;
  }

  async function searchAlgorithms(box, tool, q) {
    const list = box.querySelector('.wfe-combo-list');
    const seq = (S.algoSeq = (S.algoSeq || 0) + 1);
    list.hidden = false;
    list.innerHTML = '<div class="wfe-combo-empty">Buscando…</div>';
    let d;
    try { d = await api('/api/wfe/algorithms?tool=' + encodeURIComponent(tool) + '&q=' + encodeURIComponent(q)); }
    catch (e) { d = { items: [], message: e.message }; }
    if (seq !== S.algoSeq || !box.isConnected) return;
    const items = d.items || [];
    list.innerHTML = (d.online === false ? `<div class="wfe-combo-empty">${esc(d.message || 'Programa cerrado.')}</div>` : '') +
      (items.map(i => `<button data-algo-pick="${esc(i.id)}" data-algo-group="${esc(i.group || '')}">
        <b>${esc(i.title || i.id)}</b><code>${esc(i.id)}</code>${i.description ? `<small>${esc(i.description)}</small>` : ''}</button>`).join('')
        || (d.online === false ? '' : '<div class="wfe-combo-empty">Sin coincidencias: prueba otra palabra (en inglés suele ir mejor).</div>'));
  }

  // Opciones de un campo con buscador. Las bandas dependen de la coleccion elegida en la misma caja.
  async function searchLookup(input) {
    const combo = input.closest('.wfe-combo'), list = combo && combo.querySelector('.wfe-combo-list');
    if (!list) return;
    const step = S.nodes[S.selected];
    const seq = (S.lookupSeq = (S.lookupSeq || 0) + 1);
    const from = input.dataset.lookupFrom;               // p. ej. la tabla se busca en la conexion elegida
    const search = step && !from && !getArg(step, 'collection') ? stacSearchOf(step) : null;   // descargas: su busqueda
    const collection = !step ? '' : from ? String(getArg(step, from) || '')
      : String(getArg(step, 'collection') || (search && getArg(search, 'collection')) || '');
    list.hidden = false;
    list.innerHTML = '<div class="wfe-combo-empty">Buscando… (la primera vez arma el catálogo, puede tardar cerca de un minuto)</div>';
    let d;
    try {
      d = await api('/api/wfe/lookup?kind=' + encodeURIComponent(input.dataset.lookup) + '&q=' +
        encodeURIComponent(input.value.trim()) + '&collection=' + encodeURIComponent(collection));
    } catch (e) { d = { items: [], message: e.message }; }
    if (seq !== S.lookupSeq || !input.isConnected) return;
    const items = d.items || [];
    list.innerHTML = items.map(i => `<button data-lookup-pick="${esc(i.id)}"${i.set ? ` data-lookup-set="${esc(JSON.stringify(i.set))}"` : ''}${
      i.software ? ` data-lookup-software="${esc(i.software)}" data-lookup-software-label="${esc(i.group || i.software)}"` : ''}><b>${esc(i.title || i.id)}</b><code>${esc(i.id)}</code>${
      i.description || i.group ? `<small>${esc([i.group, i.description].filter(Boolean).join(' · '))}</small>` : ''}</button>`).join('')
      || `<div class="wfe-combo-empty">${esc(d.message || 'Sin coincidencias: prueba otra palabra (en inglés suele ir mejor).')}</div>`;
  }

  // Opcion del buscador `kind` que corresponde a un archivo elegido (null si no hay: lo avisa).
  async function lookupFile(kind, file) {
    let d;
    try {
      d = await api('/api/wfe/lookup?kind=' + encodeURIComponent(kind) + '&q=' + encodeURIComponent(file));
    } catch (e) { d = { items: [], message: e.message }; }
    const hit = (d.items || [])[0];
    if (!hit) toast(d.message || 'Ese archivo no está en la lista.', true);
    if (hit && hit.software) S.wfSoftware[hit.id] = { id: hit.software, label: hit.group || hit.software };
    return hit ? hit.id : null;
  }

  function pickAlgorithm(nid, ident, group) {
    const step = S.nodes[nid], dyn = (S.tools[step.tool] || {}).dynamic;
    if (!step || !dyn) return;
    if (dyn.group_arg) {
      const dot = ident.indexOf('.');
      step.arguments[dyn.group_arg] = group || ident.slice(0, dot);
      step.arguments[dyn.id_arg] = dot >= 0 ? ident.slice(dot + 1) : ident;
    } else {
      step.arguments[dyn.id_arg] = ident;
    }
    refreshNode(nid);
    changed();
    renderProps();
    if (dyn.describe) describe(nid, false);
  }

  function insertSelect(nid, target) {
    return `<div class="wfe-ins-row"><select data-ref-insert="${esc(target)}"><option value="">Insertar un dato…</option>${
      optionsHtml(refOptions(nid))}</select></div>`;
  }

  function suggestSelect(nid, target) {
    const items = conditionSuggestions(nid);
    if (!items.length) return '';
    return `<div class="wfe-ins-row"><select data-ref-insert="${esc(target)}"><option value="">Condición sugerida…</option>${
      items.map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join('')}</select></div>`;
  }

  // workflow_run: programa del workflow elegido ({id, label}); null si aun no hay workflow, false si no se sabe
  // (una referencia ${...} o un workflow que ya no esta registrado). Se consulta una vez al buscador de workflows.
  function workflowSoftware(step, props) {
    const field = Object.keys(props).find(k => props[k].lookup === 'workflow_name');
    const name = field && step.arguments[field];
    if (typeof name !== 'string' || !name.trim()) return null;
    if (stepRefs(name).size || name.includes('${')) return false;
    if (name in S.wfSoftware) return S.wfSoftware[name];
    S.wfSoftware[name] = false;
    api('/api/wfe/lookup?kind=workflow_name&q=' + encodeURIComponent(name)).then(d => {
      const hit = (d.items || []).find(i => i.id === name);
      if (!hit || !hit.software) return;
      S.wfSoftware[name] = { id: hit.software, label: hit.group || hit.software };
      if (S.nodes[S.selected] === step) renderProps();
    }).catch(() => { /* sin buscador: se muestran todos los campos del programa desconocido */ });
    return false;
  }

  // Un campo con `software` se muestra si ya tiene valor, si es del programa del workflow elegido o si el programa
  // no se puede saber (entonces se muestran todos para no esconder lo que la receta necesita).
  function showsForSoftware(step, name, spec, software) {
    if (step.arguments[name] !== undefined && step.arguments[name] !== '') return true;
    if (software === null) return false;
    return software === false || spec.software.includes(software.id);
  }

  function renderControl(nid, step) {
    const k = step.control;
    const help = (CONTROLS.find(c => c[0] === k) || [])[3] || '';
    let body = '';
    if (['if', 'elif', 'and', 'or', 'xor', 'not'].includes(k)) {
      const multi = MULTI.includes(k);
      const exprs = step.expression === undefined || step.expression === null ? []
        : Array.isArray(step.expression) ? step.expression : [step.expression];
      const text = multi ? exprs.map(exprText).join('\n') : exprs.map(exprText).join('');
      const rule = { and: 'Se cumple cuando se cumplen TODAS.', or: 'Se cumple cuando se cumple AL MENOS UNA.',
        xor: 'Se cumple cuando se cumple EXACTAMENTE UNA.', not: 'Se cumple cuando esta condición NO se cumple.' }[k] || '';
      body = `<div><label>${multi ? 'Condiciones (una por línea)' : 'Condición'}</label>
        <textarea id="wfe-cond" data-control-field="expression" rows="${multi ? 4 : 3}" placeholder="${multi
          ? '\${steps.ndvi.scenes_used} >= 3\n\${steps.check.issues} == []' : '\${steps.ndvi.scenes_used} >= 3'}">${esc(text)}</textarea>
        ${suggestSelect(nid, 'wfe-cond')}
        ${insertSelect(nid, 'wfe-cond')}
        ${rule ? `<div class="wfe-note"><b>${esc(rule)}</b></div>` : ''}
        <div class="wfe-help">Compara con <code>==  !=  &gt;  &gt;=  &lt;  &lt;=</code>${multi ? '' : '; también puedes unir con <code>and</code>, <code>or</code>, <code>xor</code>, <code>not</code> y paréntesis'}.
        Los textos van entre comillas (<code>'Lima'</code>); una lista vacía es <code>[]</code>. Un dato solo se cumple si es verdadero.</div></div>
        <div class="wfe-note">Salida «Sí»: se cumple. Salida «No»: no se cumple. Si dejas «No» sin unir y no se cumple, la receta se detiene y te avisa.</div>`;
    } else if (k === 'script') {
      const mode = scriptMode(nid, step);
      const example = "out = OUTPUTS + '/resultado.gpkg'\n# ... tu proceso con ARGS['capa'] ...\nprint(json.dumps({'path': out}))";
      body = `${step.language === 'js' ? '<div class="wfe-note warn">Esta caja era JavaScript, que ya no se admite: reescríbela en Python.</div>' : ''}
        <div class="wfe-src">${[['code', 'edit', 'Escribir'], ['file', 'description', 'Cargar archivo']].map(([m, icon, t]) =>
          `<button data-script-src="${m}" class="${m === mode ? 'on' : ''}"><span class="material-symbols-outlined">${icon}</span>${t}</button>`).join('')}</div>
        ${mode === 'file'
          ? `<div class="wfe-f-row"><input data-control-field="file" value="${esc(step.file || '')}" placeholder="Ruta del script .py">
              <button class="ghost sm" data-script-browse title="Elegir script"><span class="material-symbols-outlined">folder_open</span></button></div>
             <div class="wfe-note">Se lee al ejecutar: si editas el archivo, la receta usa su versión actual.</div>`
          : `<textarea data-control-field="code" rows="10" spellcheck="false" placeholder="${esc(example)}">${esc(step.code || '')}</textarea>`}
        ${collectionHtml(nid, step, '', { type: 'object', description: 'Cada valor puede ser el resultado de una caja conectada antes (↤) o un archivo (📁).' },
          false, { kind: 'kv' }, 'Datos para el script')}
        <div class="wfe-help">En el script ya existen <code>ARGS</code> (estos datos), <code>WORKSPACE</code> (nombre, ruta, EPSG) y
          <code>OUTPUTS</code> (carpeta outputs del workspace). Si la última línea que imprime es un JSON
          (<code>print(json.dumps({"path": ...}))</code>), sus campos son el resultado de la caja para las siguientes.
          Antes de correr pasa la revisión de seguridad (sin comandos del sistema, procesos ni <code>eval</code>) y corre en el
          sandbox de AtlasGeo, con tope de tiempo.</div>`;
    } else if (k === 'workspace') {
      const wss = (typeof state !== 'undefined' && state.workspaces) || [];
      // Salidas de cajas conectadas antes cuyo campo es una ruta (`${steps.x.path}` -> «path»).
      const picks = refOptions(nid).flatMap(g => g.refs).filter(([v]) => v.startsWith('${steps.') &&
        /(path|output|gpkg|file|paths|valid_items)$/i.test(v.slice(v.lastIndexOf('.') + 1, -1)));
      body = `<div><label>Workspace de destino</label><select data-control-field="workspace"><option value="">Seleccionar…</option>${wss.map(w => `<option value="${esc(w.name)}" ${w.name === step.workspace ? 'selected' : ''}>${esc(w.name)}</option>`).join('')}</select>
        <label>Archivo que se transfiere</label><select data-control-field="artifact"><option value="">Seleccionar salida de un paso conectado…</option>${picks.map(([v, l]) => `<option value="${esc(v)}" ${v === step.artifact ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>
        <label>Nombre en destino (opcional)</label><input data-control-field="filename" value="${esc(step.filename || '')}" placeholder="Conservar nombre original">
        <div class="wfe-help">Copia el artefacto al workspace elegido. Conecta la salida a la siguiente herramienta y usa el campo <code>path</code> de esta caja como entrada.</div></div>`;
    } else if (k === 'timer') {
      const t = step.timer || TIMER_DEFAULT, mode = t.mode || TIMER_DEFAULT.mode;
      const opt = (v, label, cur) => `<option value="${v}" ${v === cur ? 'selected' : ''}>${label}</option>`;
      const [amount, unit] = timerParts(t.seconds);
      const fields = mode === 'until'
        ? `<label>Hora (reloj de este equipo)</label><input type="time" data-control-field="timerTime" value="${esc(t.time || '')}">
           <div class="wfe-help">Si esa hora ya pasó hoy, espera hasta mañana a esa hora.</div>`
        : mode === 'file'
          ? `<label>Archivo que se espera</label><input id="wfe-timer-path" data-control-field="timerPath" value="${esc(t.path || '')}"
               placeholder="Ruta del archivo o \${steps.paso.output_path}">
             ${insertSelect(nid, 'wfe-timer-path')}
             <label>Tope (minutos)</label><input type="number" min="1" max="1440" data-control-field="timerTimeout"
               value="${esc(t.timeout_min || TIMER_FILE_TIMEOUT_MIN)}">
             <div class="wfe-help">Sigue cuando el archivo existe y su tamaño deja de cambiar (terminó de escribirse).
               Si no aparece antes del tope, la caja falla.</div>`
          : `<label>Esperar</label><div class="wfe-f-row"><input type="number" min="1" data-control-field="timerAmount" value="${esc(amount)}">
               <select data-control-field="timerUnit">${TIMER_UNITS.map(([v, label]) => opt(v, label, unit)).join('')}</select></div>`;
      body = `<div><label>Modo</label><select data-control-field="timerMode">${opt('duration', 'Esperar un tiempo', mode)}
          ${opt('until', 'Esperar hasta una hora', mode)}${opt('file', 'Esperar a que aparezca un archivo', mode)}</select>
        ${fields}</div>
        <div class="wfe-note">Máximo 24 h. Mientras espera puedes cancelar la receta; su resultado <code>waited_s</code> dice cuánto esperó.</div>`;
    } else if (k === 'notify' || k === 'stop') {
      body = `<div><label>${k === 'notify' ? 'Mensaje del aviso' : 'Motivo (se muestra al detener)'}</label>
        <textarea id="wfe-msg" data-control-field="message" rows="3" placeholder="${k === 'notify'
          ? 'Terminó el NDVI: ${steps.ndvi.output_path}' : 'Hay menos de 3 escenas sin nubes'}">${esc(step.message || '')}</textarea>
        ${insertSelect(nid, 'wfe-msg')}</div>
        <div class="wfe-note">${k === 'notify' ? 'Sale en AtlasGeo y como notificación de Windows (permite las notificaciones del navegador la primera vez).'
          : 'La receta termina con estado «Detenida» (no es un error) y te avisa en AtlasGeo y en Windows.'}</div>`;
    } else if (k === 'for') {
      const each = Array.isArray(step.items);
      const picks = routeOptions(nid);
      const items = (step.items || []).map((value, index) => `<div class="wfe-row wfe-for-item"><select data-control-field="item" data-item-index="${index}">
        <option value="">Seleccionar ruta…</option>${picks.map(([v, label]) => `<option value="${esc(v)}" ${v === value ? 'selected' : ''}>${esc(label)}</option>`).join('')}</select>
        <button class="danger sm" data-for-item-del="${index}" title="Quitar elemento">×</button></div>`).join('');
      body = `<div><label>Modo</label><select data-control-field="forMode"><option value="count" ${each ? '' : 'selected'}>Repetir un número de veces</option>
        <option value="each" ${each ? 'selected' : ''}>Por cada ruta de salida</option></select>
        ${each ? `<label>Rutas a validar (una vuelta por ruta)</label>${items || '<div class="wfe-note warn">Añade las salidas de NDVI, NBR, NDWI u otros pasos.</div>'}
          <button class="ghost sm" data-for-item-add>+ Añadir ruta</button>
          <div class="wfe-help">Dentro del cuerpo usa <code>\${loop.item}</code> como ruta y <code>\${loop.index}</code> como índice. El For resume <code>valid_count</code>, <code>invalid_count</code>, <code>all_valid</code> y <code>any_valid</code>.</div>`
          : `<label>Veces</label><input data-control-field="count" type="number" min="1" max="100" value="${esc(step.count || 1)}">
            <div class="wfe-help">Las cajas unidas a «cuerpo» se repiten; luego sigue por «salida».</div>`}</div>`;
    } else {
      body = '<div class="wfe-note">Únelo a la salida «No» de una Condición; sigue cuando ninguna se cumplió.</div>';
    }
    return `<div class="wfe-step-head"><div class="wfe-step-title">${esc(CONTROL_LABEL[k] || k)}</div>
        <div class="wfe-step-intro">${esc(help)}</div></div>${body}
      <details class="wfe-group" data-g="adv" ${S.open.adv ? 'open' : ''}><summary>Avanzado</summary>
        <div><label>Id del bloque</label><input data-control-field="id" value="${esc(step.id)}"></div></details>`;
  }

  function renderStep() {
    const nid = S.selected;
    const step = nid && S.nodes[nid];
    if (!step) return '<p class="wfe-help">Selecciona una caja del lienzo para ver sus parámetros.</p>';
    if (step.control) return renderControl(nid, step);
    const meta = S.tools[step.tool];
    const schema = (meta && meta.schema) || null;
    const props = (schema && schema.properties) || {};
    const req = new Set((schema && schema.required) || []);
    const dyn = meta && meta.dynamic;
    const skip = new Set(dyn ? [dyn.id_arg, dyn.object_arg, dyn.group_arg].filter(Boolean) : []);
    if (meta && meta.crs_arg) skip.add(meta.crs_arg);                 // lo maneja la seccion CRS
    const data = [], main = [], opt = [], tech = [], exp = [];
    if (step.tool === DBX_TOOL) {                                    // base, tabla y filtro con listas
      DBX_KEYS.forEach(k => skip.add(k));
      data.push(dbxHtml(step));
      tech.push(`<div><label>Filtro SQL propio (WHERE)</label><input data-dbx="where" value="${esc(step.arguments.where || '')}"
        placeholder="NOMBDIST = 'OXAPAMPA' AND ..."></div>`);
    }
    if (props.code && props.code.ui === 'code') {                    // caja de codigo: su codigo va primero
      main.push(codeSourceHtml(nid, step, props));
      CODE_SOURCES.forEach(([k]) => skip.add(k));
    }
    const software = workflowSoftware(step, props);
    if (software && software.label) main.push(`<div class="wfe-note">Programa: <b>${esc(software.label)}</b></div>`);
    Object.entries(props).forEach(([n, sp]) => {
      if (skip.has(n)) return;
      const required = req.has(n);
      if (sp.ui === 'hidden') return;                           // lo maneja la receta (workspace, confirmaciones...)
      if (sp.software && !showsForSoftware(step, n, sp, software)) return;
      if (sp.ui === 'advanced') { tech.push(fieldHtml(nid, step, n, sp, required)); return; }
      if (n.startsWith(EXPORT_PREFIX)) { exp.push(fieldHtml(nid, step, n, sp, required)); return; }
      if (isDataInput(n, sp)) { data.push(dataFieldHtml(nid, step, n, sp, required)); return; }
      const kind = kindOf(sp);
      if (sp.color) { (required ? main : opt).push(fieldHtml(nid, step, n, sp, required)); return; }
      if (kind === 'object' || kind === 'array') {              // listas y objetos: filas; su JSON, en Avanzado
        const coll = collectionKind(step, n, sp);           // con filas no se repite su JSON en Avanzado
        if (coll) (required ? main : opt).push(collectionHtml(nid, step, n, sp, required, coll));
        else tech.push(fieldHtml(nid, step, n, sp, required));
        return;
      }
      (required ? main : opt).push(fieldHtml(nid, step, n, sp, required));
    });
    if (exp.length) {                                                   // caja de codigo: exportar su resultado
      main.push(`<div class="wfe-sec-box"><div class="wfe-group-title"><span class="material-symbols-outlined">download</span>Exportar resultado (opcional)</div>
        <div class="wfe-help">Llena el destino para exportar lo que el script deja en <code>EXPORT</code>; vacío = el script exporta por su cuenta o no exporta.</div>
        ${exp.join('')}</div>`);
    }
    let dynNote = '';
    if (dyn) {
      const id = step.arguments[dyn.id_arg];
      const det = id && dyn.describe ? S.details[step.tool + ':' + id] : null;
      if (det && det.params) {
        det.params.forEach(pr => {
          const key = dyn.object_arg + '/' + pr.name, sp = specOf(pr);
          if (pr.input) data.push(dataFieldHtml(nid, step, key, sp, pr.required));
          else (pr.required ? main : opt).push(fieldHtml(nid, step, key, sp, pr.required, pr.output));
        });
      } else if (id) {
        if (dyn.describe && det && det.loading) dynNote = '<p class="wfe-help">Consultando los parámetros…</p>';
        else if (dyn.describe) {
          dynNote = `<div class="wfe-help">${det && det.error ? esc(det.error) + '<br>' : ''}
            <button class="ghost sm" data-describe>Cargar los parámetros de ${esc(id)}</button></div>`;
        }
        // Sin la lista de parametros del programa: filas nombre / valor (cada valor, un resultado o un archivo).
        main.push(collectionHtml(nid, step, dyn.object_arg, { type: 'object', description: '' }, false, { kind: 'kv' }));
      }
      tech.push(`<div class="wfe-f"><div class="wfe-f-label"><span>Todos los parámetros (JSON)</span><code>${esc(dyn.object_arg)}</code></div>
        <textarea data-objjson="${esc(dyn.object_arg)}" rows="4">${esc(JSON.stringify(step.arguments[dyn.object_arg] || {}, null, 2))}</textarea></div>`);
    }
    const extra = schema ? Object.keys(step.arguments).filter(k => !(k in props)) : Object.keys(step.arguments);
    if (!schema || extra.length) {
      tech.push(`<div class="wfe-f"><div class="wfe-f-label"><span>${schema ? 'Otros argumentos' : 'Argumentos'} (JSON)</span></div>
        <textarea data-extra>${esc(JSON.stringify(Object.fromEntries(extra.map(k => [k, step.arguments[k]])), null, 2))}</textarea>
        ${schema ? '' : '<div class="wfe-help">Herramienta no disponible en el gateway: edita sus argumentos como JSON.</div>'}</div>`);
    }
    const intro = meta ? String(meta.description || '').split(/(?<=\.)\s/)[0].slice(0, 160) : 'Herramienta no disponible en el gateway';
    const returns = meta && meta.fields && meta.fields.length
      ? `<div class="wfe-returns"><b>Devuelve:</b> ${meta.fields.map(esc).join(', ')}</div>` : '';
    const grp = (g, title, items, open) => items.length ? `<details class="wfe-group" data-g="${g}" ${(S.open[g] ?? open) ? 'open' : ''}>
      <summary>${title} (${items.length})</summary>${items.join('')}</details>` : '';
    return `<div class="wfe-step-head"><div class="wfe-step-title">${esc(step.id)}</div>
        <div class="wfe-step-intro">${esc(intro)}</div>
        <div class="wfe-help">${esc(step.tool)} · ${esc(srvLabel(step.server || (meta && meta.server) || ''))}</div></div>
      ${dyn && dyn.search ? algorithmHtml(step, dyn) : ''}${dynNote}
      ${data.length ? `<div class="wfe-group-title">Datos de entrada</div>${data.join('')}` : ''}
      ${crsHtml(step)}
      ${main.length ? `<div class="wfe-group-title">Obligatorios</div>${main.join('')}` : ''}
      ${grp('opt', 'Opcionales', opt, !main.length && !data.length)}
      <details class="wfe-group" data-g="adv" ${S.open.adv ? 'open' : ''}><summary>Avanzado</summary>
        <div><label>Id de la caja</label><input data-step="id" value="${esc(step.id)}" maxlength="40"></div>
        <div><label>Descripción</label><input data-step="description" value="${esc(step.description || '')}" maxlength="300"></div>
        <div class="wfe-row">
          <label class="wfe-check"><input type="checkbox" data-step="wait" ${step.wait !== false ? 'checked' : ''}> esperar el job</label>
          <div><label>Tope (min)</label><input data-step="timeout_min" type="number" min="1" value="${esc(step.timeout_min ?? '')}"></div>
        </div>${tech.join('')}</details>
      ${returns}`;
  }

  function specOf(p) {
    return { type: p.type, default: p.default, description: p.description,
      ...(Array.isArray(p.choices) && p.choices.length ? { enum: p.choices } : {}), ...(p.lookup ? { lookup: p.lookup } : {}),
      ...(p.link ? { link: p.link } : {}) };
  }

  async function describe(nid, quiet) {
    const step = S.nodes[nid], meta = step && S.tools[step.tool], dyn = meta && meta.dynamic;
    const id = dyn && dyn.describe && step.arguments[dyn.id_arg];
    if (!id) return;
    const key = step.tool + ':' + id;
    if (S.details[key] && (S.details[key].params || S.details[key].loading)) return;
    S.details[key] = { loading: true };
    if (S.selected === nid) renderProps();
    try {
      S.details[key] = await api('/api/wfe/describe', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ tool: step.tool, id }) });
    } catch (e) {
      S.details[key] = { error: e.message };
      if (!quiet) toast(e.message, true);
    }
    const waiting = S.pendingLink[nid];                       // se unio antes de conocer sus parametros
    if (waiting && S.details[key] && S.details[key].params) { delete S.pendingLink[nid]; autoLink(waiting, nid); changed(); }
    if (S.selected === nid) renderProps();
  }

  // Salidas del algoritmo de las cajas anteriores (run_processing...): se piden sus parametros aunque no se hayan
  // abierto, para nombrar cada salida en los menus de esta caja.
  async function loadAlgorithmOutputs(nid) {
    const pending = ancestors(nid).filter(k => {
      const st = S.nodes[k], meta = st && S.tools[st.tool], dyn = meta && meta.dynamic;
      return meta && meta.algorithm_outputs && dyn && dyn.describe && st.arguments[dyn.id_arg]
        && !S.details[st.tool + ':' + st.arguments[dyn.id_arg]];
    });
    await Promise.all(pending.map(k => describe(k, true)));
    return pending.length > 0;
  }

  function layerSummary(d) {
    if (!d || typeof d !== 'object') return String(d ?? '');
    return `${d.source === 'postgis' ? 'PostGIS ' + (d.conn || '') : 'Base ' + (d.db || '')} · ${d.table || '?'}${d.where ? ' · ' + d.where : ''}`;
  }

  // Los datos se eligen en cada caja (Archivo / Base de datos); aqui solo se listan con la caja que los usa.
  function renderInputs() {
    const users = n => Object.entries(S.nodes).filter(([, s]) => JSON.stringify(s.arguments).includes('${inputs.' + n + '}'));
    const rows = Object.entries(S.inputs).map(([n, sp]) => {
      const used = users(n);
      const value = sp.default === undefined ? 'obligatorio al ejecutar' : sp.type === 'layer' ? layerSummary(sp.default)
        : typeof sp.default === 'string' ? sp.default : JSON.stringify(sp.default);
      return `<div class="wfe-item" data-in="${esc(n)}"><div class="wfe-row"><b>${esc(n)}</b><small>${esc(sp.type)}</small></div>
        <div class="wfe-note" title="${esc(value)}" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(value)}</div>
        <div class="wfe-ins-row">${used.map(([nid, s]) => `<button class="ghost sm" data-goto="${esc(nid)}">${esc(s.id)}</button>`).join('')
          || '<span class="wfe-note warn">Ninguna caja lo usa (se quita al guardar).</span>'}</div></div>`;
    }).join('');
    return `<p class="wfe-help">Los archivos y bases que eliges en cada caja. Al ejecutar puedes cambiarlos sin editar la receta.</p>
      <div class="wfe-list">${rows || '<p class="wfe-help">Aún no hay datos de entrada.</p>'}</div>`;
  }

  function renderOutputs() {
    const rows = Object.entries(S.outputs).map(([n, v], i) => `<div class="wfe-item" data-out="${esc(n)}">
      <input data-out-f="name" value="${esc(n)}" placeholder="nombre">
      <input data-out-f="value" id="wfe-out-${i}" value="${esc(typeof v === 'string' ? v : JSON.stringify(v))}" placeholder="\${steps.<id>.<campo>}">
      ${refSelect(null, 'wfe-out-' + i)}<button class="danger sm" data-out-del>Quitar</button></div>`).join('');
    return `<p class="wfe-help">Los productos finales que muestra el job al terminar.</p>
      <div class="wfe-list">${rows}</div><button class="ghost sm" data-out-add>+ Salida</button>`;
  }

  function problemNode(p) {
    const m = /paso (\d+)/.exec(p);
    return m ? S.order[Number(m[1]) - 1] : null;
  }

  function renderProblems() {
    if (!S.problems.length) return '<p class="wfe-help">Sin problemas.</p>';
    return `<ul class="wfe-problems">${S.problems.map(p => {
      const nid = problemNode(p);
      return `<li ${nid ? `data-goto="${esc(nid)}" title="Configurar este paso"` : ''}>${esc(p)}</li>`;
    }).join('')}</ul>`;
  }

  function renderProps() {
    const box = $('#wfe-props'), pane = box.parentElement;
    box.querySelectorAll('details[data-g]').forEach(d => { S.open[d.dataset.g] = d.open; });
    const top = pane.scrollTop;
    box.innerHTML = renderStep();
    pane.scrollTop = top;
    $('#wfe-inputs').innerHTML = renderInputs();
    $('#wfe-outputs').innerHTML = renderOutputs();
    $('#wfe-problems').innerHTML = renderProblems();
    const nid = S.selected;                          // nombres de EXPORT de las cajas de codigo anteriores
    if (nid) {
      Promise.all([loadExportKeys(nid), loadStacBands(nid), loadAlgorithmOutputs(nid)]).then(results => {
        if (results.some(Boolean) && S.selected === nid) renderProps();
      });
    }
  }

  function showPane(pane) {
    S.pane = pane;
    S.root.querySelectorAll('[data-ptab]').forEach(b => b.classList.toggle('on', b.dataset.ptab === pane));
    S.root.querySelectorAll('[data-pane]').forEach(el => { el.hidden = el.dataset.pane !== pane; });
    $('#wfe-body').classList.remove('no-right');
  }

  function configure(nid) {
    S.selected = String(nid);
    hideMenu();
    renderProps();
    showPane('step');
    describe(S.selected, true);
    prefetchDb(S.selected);
    if (S.nodes[S.selected] && S.nodes[S.selected].tool === DBX_TOOL) prefetchDbx(S.nodes[S.selected]);
  }

  function showSection(id) {
    showPane('recipe');
    const sec = $('#wfe-sec-' + id);
    sec.open = true;
    sec.scrollIntoView({ block: 'nearest' });
  }

  function hideMenu() { $('#wfe-menu').hidden = true; S.menuNid = null; }

  function closeMenus() { S.root.querySelectorAll('.wfa-menu.open').forEach(m => m.classList.remove('open')); }

  function showMenu(nid, clientX, clientY) {
    const r = $('#wfe-canvas').getBoundingClientRect(), menu = $('#wfe-menu');
    S.menuNid = String(nid);
    menu.hidden = false;
    const x = Math.min(clientX - r.x, r.width - menu.offsetWidth - 8);
    const y = Math.min(clientY - r.y, r.height - menu.offsetHeight - 8);
    menu.style.left = x + 'px'; menu.style.top = y + 'px';
  }

  function duplicate(nid) {
    const s = S.nodes[nid];
    if (!s) return;
    const n = S.ed.getNodeFromId(nid);
    const copy = JSON.parse(JSON.stringify(s));
    copy.id = uniqueId(s.id);
    addStep(s.tool, n.pos_x + 40, n.pos_y + 40, copy);
    changed();
  }

  function setTitle() {
    $('#wfe-title').textContent = ($('#wfe-name').value.trim() || 'Receta sin título') + (S.dirty ? ' •' : '');
  }

  function newRecipe() {
    if (S.dirty && !window.confirm('Hay cambios sin guardar. ¿Descartarlos?')) return;
    loadRecipe({}, '');
    loadLastRun('');
  }

  /* --------------------------- edicion de campos -------------------------- */
  // Ruta pegada desde el explorador de Windows ("Copiar como ruta de acceso" la pone entre comillas).
  function unquote(raw) {
    const m = /^(["'])(.*)\1$/s.exec(String(raw).trim());
    return m ? m[2].trim() : raw;
  }

  function parseValue(kind, raw) {
    raw = unquote(raw);
    if (raw === '') return undefined;
    if (kind === 'enum') { try { return JSON.parse(raw); } catch (e) { return raw; } }
    if (kind === 'boolean') return raw === 'true';
    if (kind === 'integer' || kind === 'number') {
      if (/^\$\{/.test(raw)) return raw;
      const n = Number(raw);
      return Number.isFinite(n) ? (kind === 'integer' ? Math.trunc(n) : n) : raw;
    }
    if (kind === 'object' || kind === 'array') { return JSON.parse(raw); }
    return raw;
  }

  function getArg(step, name) {
    if (name === '') return step.arguments;
    const [a, b] = name.split('/');
    return b === undefined ? step.arguments[a] : (step.arguments[a] || {})[b];
  }

  function setArg(step, name, value) {
    if (name === '') { step.arguments = value || {}; return; }
    const [a, b] = name.split('/');
    if (b === undefined) {
      if (value === undefined) delete step.arguments[a]; else step.arguments[a] = value;
      return;
    }
    const obj = (step.arguments[a] && typeof step.arguments[a] === 'object') ? step.arguments[a] : {};
    if (value === undefined) delete obj[b]; else obj[b] = value;
    step.arguments[a] = obj;
  }

  function onFieldChange(block, isChange) {
    const nid = S.selected, step = S.nodes[nid];
    const el = block.querySelector('[data-val]');
    if (!step || !el) return;
    const key = block.dataset.p;
    try {
      setArg(step, key, parseValue(block.dataset.kind, el.value.trim()));
      el.style.borderColor = '';
    } catch (e) {
      el.style.borderColor = 'var(--err)';                    // JSON a medio escribir: no se guarda aun
      return;
    }
    stepRefs(getArg(step, key)).forEach(id => linkRef(nidOf(id), nid));
    const dyn = (S.tools[step.tool] || {}).dynamic;
    if (isChange && dyn && key === dyn.id_arg) describe(nid, true);
    changed();
  }

  function applyLink(block, value) {
    const nid = S.selected, step = S.nodes[nid];
    const kind = block.dataset.kind;
    if (kind === 'object' || kind === 'array') {              // dentro de un JSON: se inserta donde esta el cursor
      insertAtCursor(block.querySelector('[data-val]'), JSON.stringify(value));
      return;
    }
    setArg(step, block.dataset.p, value);
    stepRefs(value).forEach(id => linkRef(nidOf(id), nid));
    changed(); renderProps();
  }

  function newInputFor(block, base) {
    const kind = block.dataset.kind;
    let n = String(base || 'entrada').replace(/[^A-Za-z0-9_]/g, '_').replace(/^[^A-Za-z]+/, '') || 'entrada';
    const root = n;
    for (let i = 2; S.inputs[n]; i++) n = root + '_' + i;
    const type = ['number', 'integer', 'boolean', 'object', 'array'].includes(kind) ? kind
      : /path|file|input|layer|raster|dem|aoi|region|output|dir/i.test(root) ? 'path' : 'string';
    const cur = getArg(S.nodes[S.selected], block.dataset.p);
    S.inputs[n] = cur === undefined || (typeof cur === 'string' && cur.includes('${')) ? { type } : { type, default: cur };
    applyLink(block, '${inputs.' + n + '}');
    toast(`«${n}» se pedirá al ejecutar (su valor por defecto es el actual)`);
  }

  // Al unir A -> B: la primera entrada de datos vacia de B toma el resultado principal de A (si no hay entradas de
  // datos, el primer parametro obligatorio de texto). Si B aun no conoce sus parametros, se enlaza al cargarlos.
  function autoLink(src, dst) {
    const a = S.nodes[src], b = S.nodes[dst];
    const field = a && fieldsOf(a)[0];
    const meta = b && S.tools[b.tool];
    if (!field || !meta || b.control || stepRefs(b.arguments).has(a.id)) return;
    const rule = (meta.link_from || {})[a.tool];
    if (rule) {                                       // la caja sabe que tomar de esta otra
      const filled = Object.entries(rule).filter(([k]) => getArg(b, k) === undefined || getArg(b, k) === '');
      const props = (meta.schema && meta.schema.properties) || {};
      filled.forEach(([k, f]) => {
        const copied = f.startsWith('=') ? getArg(a, f.slice(1)) : undefined;     // valor de la caja anterior
        if (f.startsWith('=') && (copied === undefined || copied === '')) return;
        const ref = f.startsWith('=') ? copied : '${steps.' + a.id + '.' + f + '}';
        setArg(b, k, kindOf(props[k]) === 'array' && !Array.isArray(ref) ? [ref] : ref);
        delete S.srcMode[dst + '|' + k];
      });
      if (filled.length) toast(`«${b.id}» toma de ${a.id}: ${filled.map(([k]) => k).join(', ')}`);
      if (S.selected === dst) renderProps();
      return;
    }
    const props = (meta.schema && meta.schema.properties) || {};
    const dyn = meta.dynamic;
    const skip = new Set(dyn ? [dyn.id_arg, dyn.object_arg, dyn.group_arg].filter(Boolean) : []);
    const statics = Object.entries(props).filter(([n, sp]) => !skip.has(n) && isLinkable(sp));
    const det = dyn && dyn.describe && S.details[b.tool + ':' + b.arguments[dyn.id_arg]];
    if (dyn && dyn.describe && !(det && det.params)) {                // parametros aun desconocidos
      S.pendingLink[dst] = src;
      if (b.arguments[dyn.id_arg]) describe(dst, true);
      return;
    }
    const dynParams = det && det.params ? det.params.filter(pr => !pr.output).map(pr => [dyn.object_arg + '/' + pr.name, specOf(pr), pr]) : [];
    const empty = ([k]) => getArg(b, k) === undefined || getArg(b, k) === '';
    const target = dynParams.find(([k, , pr]) => pr.input && empty([k]))
      || statics.map(([n, sp]) => [n, sp]).find(([n, sp]) => isDataInput(n, sp) && empty([n]))
      || dynParams.find(([k, sp, pr]) => pr.required && kindOf(sp) === 'string' && empty([k]))
      || statics.find(([n, sp]) => (meta.schema.required || []).includes(n) && kindOf(sp) === 'string' && empty([n]));
    if (!target) return;
    setArg(b, target[0], '${steps.' + a.id + '.' + field + '}');
    delete S.srcMode[dst + '|' + target[0]];
    toast(`«${b.id}» reutiliza el resultado de ${a.id} (${field}) en ${target[0].split('/').pop()}`);
    if (S.selected === dst) renderProps();
  }

  /* ---------------- datos de entrada: archivo, base de datos o resultado ---------------- */
  // El dato se guarda como una entrada de la receta (asi se puede cambiar al ejecutar) y la caja la referencia.
  function setDataInput(block, type, value) {
    const nid = S.selected, step = S.nodes[nid], key = block.dataset.p;
    const cur = getArg(step, key);
    const m = typeof cur === 'string' ? REF_INPUT.exec(cur.trim()) : null;
    let name = m ? m[1] : inputNameFor(step, key);
    if (!m) { const root = name; for (let i = 2; S.inputs[name]; i++) name = root + '_' + i; }
    const spec = { ...(S.inputs[name] || {}), type };
    if (value === undefined || value === '') delete spec.default; else spec.default = value;
    S.inputs[name] = spec;
    setArg(step, key, '${inputs.' + name + '}');
    delete S.srcMode[nid + '|' + key];
    changed();
  }

  function layerSpecOf(step, key) {
    const cur = getArg(step, key);
    const m = typeof cur === 'string' ? REF_INPUT.exec(cur.trim()) : null;
    const d = m && S.inputs[m[1]] && S.inputs[m[1]].default;
    return d && typeof d === 'object' ? { ...d } : null;
  }

  async function loadSources() {
    if (S.sources) return;
    try { S.sources = await api('/api/wfe/sources'); } catch (e) { S.sources = { spatial_db: [], postgis: [] }; toast(e.message, true); }
    renderProps();
  }

  async function loadLayers(source, name) {
    const k = source + ':' + name;
    if (!name || S.dbLayers[k]) return;
    S.dbLayers[k] = [];
    try { S.dbLayers[k] = (await api('/api/wfe/layers?source=' + encodeURIComponent(source) + '&name=' + encodeURIComponent(name))).layers || []; }
    catch (e) { toast(e.message, true); }
    renderProps();
  }

  // Al abrir una caja con datos de una base: trae la lista de bases y las capas de la elegida.
  function prefetchDb(nid) {
    const step = S.nodes[nid];
    if (!step) return;
    const layerRefs = JSON.stringify(step.arguments).match(/\$\{inputs\.([^}]+)\}/g) || [];
    layerRefs.forEach(r => {
      const sp = S.inputs[r.slice(9, -1)];
      if (sp && sp.type === 'layer' && sp.default && typeof sp.default === 'object') {
        loadSources();
        loadLayers(sp.default.source, sp.default.db || sp.default.conn);
      }
    });
  }

  async function onDbField(block, field, value) {
    const step = S.nodes[S.selected], key = block.dataset.p;
    const spec = layerSpecOf(step, key) || { source: S.dbPick.source || 'spatial_db' };
    if (field === 'source') {
      S.dbPick.source = value;
      ['db', 'conn', 'table'].forEach(k => delete spec[k]);
      spec.source = value;
    } else if (field === 'name') {
      ['db', 'conn', 'table'].forEach(k => delete spec[k]);
      if (value) spec[spec.source === 'postgis' ? 'conn' : 'db'] = value;
    } else if (field === 'table') {
      if (value) spec.table = value; else delete spec.table;
    } else if (field === 'where') {
      if (value.trim()) spec.where = value.trim(); else delete spec.where;
    }
    setDataInput(block, 'layer', spec);
    renderProps();
    if (field === 'name' && value) loadLayers(spec.source, value);
  }

  // Caja Script: «Escribir» o «Cargar archivo» (el modo elegido manda aunque aun no haya archivo).
  function scriptMode(nid, step) {
    return S.srcMode[nid + '|script'] || (step.file ? 'file' : 'code');
  }

  function setScriptMode(mode) {
    const c = S.nodes[S.selected];
    S.srcMode[S.selected + '|script'] = mode;
    if (mode === 'file') delete c.code; else delete c.file;     // una receta lleva el codigo O el archivo
    refreshNode(S.selected); changed(); renderProps();
  }

  function onCrsField(t) {
    const step = S.nodes[S.selected];
    if (t.dataset.crs === 'mode') {
      step.crs = { mode: t.value, ...(t.value === 'manual' && step.crs && step.crs.epsg ? { epsg: step.crs.epsg } : {}) };
    } else {
      const n = parseEpsg(t.value);
      if (n === null) { toast('EPSG no válido: usa 32718, EPSG:32718 o una zona como 18S', true); return; }
      step.crs = { mode: 'manual', epsg: n };
    }
    changed(); renderProps();
  }

  function bindProps() {
    const box = $('#wfe-right');
    box.addEventListener('input', e => handleProp(e, false));
    box.addEventListener('change', e => handleProp(e, true));
    box.addEventListener('focusin', e => {
      const t = e.target;
      if (t.matches('[data-algo]')) searchAlgorithms(t.closest('.wfe-combo'), S.nodes[S.selected].tool, '');
      if (t.matches('[data-lookup]')) searchLookup(t);
    });
    box.addEventListener('input', e => {
      const t = e.target;
      if (!t.matches('[data-lookup]')) return;
      clearTimeout(S.lookupTimer);
      S.lookupTimer = setTimeout(() => searchLookup(t), LOOKUP_DELAY_MS);
    });
    box.addEventListener('keydown', e => {
      const t = e.target;
      if (t.matches('[data-algo]') && e.key === 'Enter' && t.value.trim()) { e.preventDefault(); pickAlgorithm(S.selected, t.value.trim(), ''); }
    });
    // mousedown: elegir de la lista antes de que el buscador pierda el foco.
    box.addEventListener('mousedown', e => {
      const option = e.target.closest('[data-lookup-pick]');
      if (option) {
        e.preventDefault();
        const input = option.closest('.wfe-combo').querySelector('[data-lookup]');
        input.value = option.dataset.lookupPick;
        option.closest('.wfe-combo-list').hidden = true;
        if (option.dataset.lookupSoftware) {           // workflow_run: sus campos dependen del programa
          S.wfSoftware[input.value] = { id: option.dataset.lookupSoftware, label: option.dataset.lookupSoftwareLabel };
        }
        input.dispatchEvent(new Event('change', { bubbles: true }));
        if (option.dataset.lookupSoftware) renderProps();
        const extra = option.dataset.lookupSet ? JSON.parse(option.dataset.lookupSet) : null;
        const step = S.nodes[S.selected];
        if (extra && step) {                            // p. ej. el catalogo STAC donde esta esa coleccion
          Object.entries(extra).forEach(([k, v]) => setArg(step, k, v));
          changed(); renderProps();
        }
        return;
      }
      const pick = e.target.closest('[data-algo-pick]');
      if (!pick) return;
      e.preventDefault();
      pickAlgorithm(S.selected, pick.dataset.algoPick, pick.dataset.algoGroup);
    });
    box.addEventListener('click', e => {
      const t = e.target;
      if (!t.closest('.wfe-combo')) box.querySelectorAll('.wfe-combo-list').forEach(l => { l.hidden = true; });
      const goto = t.closest('[data-goto]');
      if (goto && S.nodes[goto.dataset.goto]) { configure(goto.dataset.goto); return; }
      const block = t.closest('.wfe-f');
      const srcBtn = t.closest('[data-src]');
      if (srcBtn && block) {
        S.srcMode[S.selected + '|' + block.dataset.p] = srcBtn.dataset.src;
        if (srcBtn.dataset.src === 'db') {
          loadSources();
          const spec = layerSpecOf(S.nodes[S.selected], block.dataset.p);
          if (spec) loadLayers(spec.source, spec.db || spec.conn);
        }
        renderProps();
        return;
      }
      const codeSrc = t.closest('[data-code-src]');
      if (codeSrc) { setCodeMode(codeSrc.dataset.codeSrc); return; }
      if (t.closest('[data-code-browse]')) {
        const step = S.nodes[S.selected];
        const codeFile = (((S.tools[step.tool] || {}).schema || {}).properties || {}).code_file || {};
        openFilePicker({ title: 'Elegir el script', filter: codeFile.file || fileFilter('Scripts', '*.*'), multiselect: false })
          .then(paths => {
            if (!paths || !paths.length) return;
            const file = String(paths[0]).replace(/\\/g, '/');
            setArg(step, 'code_file', file);
            if (step.tool === 'gee_run_code') setArg(step, 'lang', /\.js$/i.test(file) ? 'js' : 'py');
            changed(); renderProps();
          });
        return;
      }
      const scriptSrc = t.closest('[data-script-src]');
      if (scriptSrc) { setScriptMode(scriptSrc.dataset.scriptSrc); return; }
      if (t.closest('[data-script-browse]')) {
        openFilePicker({ title: 'Elegir script', filter: SCRIPT_FILTER, multiselect: false }).then(paths => {
          if (!paths || !paths.length) return;
          const c = S.nodes[S.selected];
          c.file = String(paths[0]).replace(/\\/g, '/');
          c.language = 'py';
          refreshNode(S.selected); changed(); renderProps();
        });
        return;
      }
      const colorBlock = t.closest('[data-color-clear]') && t.closest('[data-p]');
      if (colorBlock) {                                          // color por defecto: se quita el valor
        setArg(S.nodes[S.selected], colorBlock.dataset.p, undefined);
        changed(); renderProps();
        return;
      }
      const coll = t.closest('.wfe-coll');
      if (coll && t.closest('[data-coll-add]')) { addCollectionRow(coll); return; }
      if (coll && t.closest('[data-coll-del]')) { t.closest('.wfe-coll-row').remove(); saveCollection(coll, true); return; }
      if (coll && t.closest('[data-cell-browse]')) {
        const input = t.closest('.wfe-cell').querySelector('[data-cell]');
        openFilePicker({ title: 'Elegir archivo', filter: GEO_FILTER, multiselect: false }).then(paths => {
          if (!paths || !paths.length) return;
          input.value = String(paths[0]).replace(/\\/g, '/');
          saveCollection(coll, false);
        });
        return;
      }
      if (t.closest('[data-pick-file]') && block) {           // archivo puntual (modelo, proyecto, CSV...)
        const lookup = block.querySelector('[data-lookup]');
        openFilePicker({ title: 'Elegir archivo', filter: t.closest('[data-pick-file]').dataset.pickFile, multiselect: false })
          .then(async paths => {
            if (!paths || !paths.length) return;
            const step = S.nodes[S.selected], file = String(paths[0]).replace(/\\/g, '/');
            // Campo con buscador (p. ej. el script validado): el archivo se traduce a su opcion del buscador.
            const value = lookup ? await lookupFile(lookup.dataset.lookup, file) : file;
            if (value === null || S.nodes[S.selected] !== step) return;
            setArg(step, block.dataset.p, value);
            changed(); renderProps();
          });
        return;
      }
      if (t.closest('[data-browse]') && block) {
        const filter = t.closest('[data-browse]').dataset.filter || GEO_FILTER;
        openFilePicker({ title: 'Elegir el archivo de entrada', filter, multiselect: false }).then(paths => {
          if (!paths || !paths.length) return;
          setDataInput(block, 'path', String(paths[0]).replace(/\\/g, '/'));
          renderProps();
        });
        return;
      }
      if (t.closest('[data-linkpick]') && block) {
        const pop = block.querySelector('.wfe-pop');
        const show = pop.hidden;
        $('#wfe-props').querySelectorAll('.wfe-pop').forEach(x => { x.hidden = true; });
        if (show) {
          const nid = S.selected, p = block.dataset.p, mode = t.closest('[data-linkpick]').dataset.linkmode;
          pop.innerHTML = linkPopHtml(nid, p, mode);
          pop.hidden = false;
          loadExportKeys(nid).then(changed => {        // por si el codigo cambio desde que se abrio la caja
            if (changed && !pop.hidden && S.selected === nid) pop.innerHTML = linkPopHtml(nid, p, mode);
          });
        }
        return;
      }
      if (t.closest('[data-linkopt]') && block) { applyLink(block, t.closest('[data-linkopt]').dataset.linkopt); return; }
      if (t.closest('[data-newinput]') && block) { newInputFor(block, t.closest('[data-newinput]').dataset.newinput); return; }
      if (t.closest('[data-unlink]') && block) {
        setArg(S.nodes[S.selected], block.dataset.p, undefined);
        changed(); renderProps();
        return;
      }
      if (t.matches('[data-describe]')) { const k = S.nodes[S.selected]; if (k) { delete S.details[k.tool + ':' + k.arguments[(S.tools[k.tool].dynamic || {}).id_arg]]; describe(S.selected, false); } return; }
      if (t.matches('[data-run-resume]')) { runDialog(Number(t.dataset.runResume)); return; }
      if (t.matches('[data-run-cancel]')) { cancelRun(); return; }
      if (t.matches('[data-out-add]')) {
        let n = 'resultado', i = 2;
        while (n in S.outputs) n = 'resultado_' + i++;
        S.outputs[n] = '';
        changed(); renderProps();
      } else if (t.matches('[data-out-del]')) {
        delete S.outputs[t.closest('[data-out]').dataset.out];
        changed(); renderProps();
      } else if (t.matches('[data-for-item-add]')) {
        const step = S.nodes[S.selected];
        step.items = [...(step.items || []), ''];
        refreshNode(S.selected);
        changed(); renderProps();
      } else if (t.matches('[data-for-item-del]')) {
        const step = S.nodes[S.selected];
        const previous = step.items.slice();
        step.items.splice(Number(t.dataset.forItemDel), 1);
        pruneForItemLinks(S.selected, step, previous);
        refreshNode(S.selected);
        changed(); renderProps();
      }
    });
  }

  function handleProp(e, isChange) {
    const t = e.target;
    if (t.matches('[data-ref-insert]')) {
      if (!isChange || !t.value) return;
      const target = S.root.querySelector('#' + CSS.escape(t.dataset.refInsert));
      if (target) insertAtCursor(target, t.value);
      t.value = '';
      return;
    }
    const block = t.closest('.wfe-f');
    if (t.matches('[data-algo]')) {
      if (isChange) return;
      clearTimeout(S.algoTimer);
      const combo = t.closest('.wfe-combo'), tool = S.nodes[S.selected].tool, q = t.value.trim();
      S.algoTimer = setTimeout(() => searchAlgorithms(combo, tool, q), 300);
      return;
    }
    if (t.matches('[data-crs]')) { if (isChange) onCrsField(t); return; }
    if (t.matches('[data-dbx]')) { if (isChange) onDbxField(t); return; }
    if (t.matches('[data-customfield]')) {                     // campo escrito del resultado de una caja anterior
      const field = t.value.trim().replace(/^\.+/, '');
      if (isChange && field && block) applyLink(block, '${steps.' + t.dataset.customfield + '.' + field + '}');
      return;
    }
    const coll = t.closest('.wfe-coll');
    if (coll && t.matches('[data-cell-ref]')) {                // usar el resultado de una caja anterior
      if (!isChange || !t.value) return;
      t.closest('.wfe-cell').querySelector('[data-cell]').value = t.value;
      saveCollection(coll, true);
      return;
    }
    if (coll && t.matches('[data-cell]')) { saveCollection(coll, isChange); return; }
    if (block && t.matches('[data-file]')) {
      if (isChange) { setDataInput(block, 'path', unquote(t.value.trim()).replace(/\\/g, '/') || undefined); renderProps(); }
      return;
    }
    if (block && t.matches('[data-db]')) { if (isChange) onDbField(block, t.dataset.db, t.value); return; }
    if (block && t.matches('[data-result]')) {
      if (!isChange) return;
      setArg(S.nodes[S.selected], block.dataset.p, t.value || undefined);
      delete S.srcMode[S.selected + '|' + block.dataset.p];
      changed(); renderProps();
      return;
    }
    if (block && block.dataset.p && t.matches('[data-color]')) {
      if (!isChange) return;
      setArg(S.nodes[S.selected], block.dataset.p, fromHex(t.value));
      changed(); renderProps();
      return;
    }
    if (block && block.dataset.p && t.matches('[data-val]')) {
      onFieldChange(block, isChange);
      return;
    }
    if (t.matches('[data-objjson]')) {                         // se guarda al escribir o insertar un dato
      const step = S.nodes[S.selected];
      try {
        step.arguments[t.dataset.objjson] = JSON.parse(t.value || '{}');
        t.style.borderColor = '';
        stepRefs(step.arguments).forEach(id => linkRef(nidOf(id), S.selected));
        changed();
        if (isChange) renderProps();
      } catch (err) { t.style.borderColor = 'var(--err)'; }     // JSON a medio escribir: aun no se guarda
      return;
    }
    if (t.matches('[data-extra]')) {
      const step = S.nodes[S.selected];
      try {
        const obj = JSON.parse(t.value || '{}');
        const props = ((S.tools[step.tool] || {}).schema || {}).properties;
        if (props) Object.keys(step.arguments).filter(k => !(k in props)).forEach(k => delete step.arguments[k]);
        else step.arguments = {};
        Object.assign(step.arguments, obj);
        t.style.borderColor = '';
        changed();
      } catch (err) { t.style.borderColor = 'var(--err)'; }
      return;
    }
    if (t.dataset.step) return onStepField(t, isChange);
    if (t.dataset.controlField) {
      const c = S.nodes[S.selected], f = t.dataset.controlField;
      if (f === 'id') {
        if (!isChange) return;
        const nv = t.value.trim();
        if (!/^[a-z][a-z0-9_]{0,39}$/.test(nv) || (nv !== c.id && Object.values(S.nodes).some(s => s.id === nv))) {
          toast('Id: minúsculas, números y _ (empieza con letra), sin repetir', true); t.value = c.id; return;
        }
        renameRefs('steps', c.id, nv);
        c.id = nv;
      } else if (f === 'count') {
        const n = Number(t.value); if (Number.isInteger(n) && n >= 1 && n <= 100) c.count = n;
      } else if (f === 'forMode') {
        if (t.value === 'each') { c.items = c.items || ['']; delete c.count; }
        else { delete c.items; c.count = c.count || 2; }
        refreshNode(S.selected); changed(); renderProps(); return;
      } else if (f === 'item') {
        const index = Number(t.dataset.itemIndex);
        const previous = c.items.slice();
        c.items[index] = t.value;
        pruneForItemLinks(S.selected, c, previous);
        stepRefs(t.value).forEach(id => linkRef(nidOf(id), S.selected));
      } else if (f === 'message') {
        c.message = t.value;
        stepRefs(c.message).forEach(id => linkRef(nidOf(id), S.selected));
      } else if (['workspace', 'artifact', 'filename', 'file'].includes(f)) {
        c[f] = t.value;
        if (f === 'artifact') stepRefs(c.artifact).forEach(id => linkRef(nidOf(id), S.selected));
        refreshNode(S.selected); changed(); renderProps(); return;
      } else if (f.startsWith('timer')) {
        if (!onTimerField(c, f, t, isChange)) return;
      } else if (f === 'code') {
        c.code = t.value;
      } else {
        // Texto: el gateway lo valida y lo convierte. AND/OR/XOR: una condicion por linea.
        c.expression = MULTI.includes(c.control) ? t.value.split('\n').map(x => x.trim()).filter(Boolean) : t.value.trim();
        stepRefs(c.expression).forEach(id => linkRef(nidOf(id), S.selected));
      }
      refreshNode(S.selected); changed(); return;
    }
    if (t.dataset.outF) return onOutputField(t, isChange);
  }

  // Campos de la caja Timer. Devuelve false cuando ya redibujo el panel (cambio de modo) o el valor no es valido.
  function onTimerField(c, f, t, isChange) {
    const timer = c.timer || { ...TIMER_DEFAULT };
    if (f === 'timerMode') {
      c.timer = t.value === 'until' ? { mode: 'until', time: '' }
        : t.value === 'file' ? { mode: 'file', path: '', timeout_min: TIMER_FILE_TIMEOUT_MIN } : { ...TIMER_DEFAULT };
      refreshNode(S.selected); changed(); renderProps(); return false;
    }
    if (f === 'timerAmount' || f === 'timerUnit') {
      const row = t.closest('.wfe-f-row');
      const amount = Number(row.querySelector('[data-control-field="timerAmount"]').value);
      const unit = row.querySelector('[data-control-field="timerUnit"]').value;
      if (!(amount > 0)) return false;
      timer.seconds = amount * (TIMER_UNITS.find(([v]) => v === unit) || TIMER_UNITS[0])[2];
    } else if (f === 'timerTime') {
      timer.time = t.value;
    } else if (f === 'timerPath') {
      timer.path = t.value;
      if (isChange) stepRefs(timer.path).forEach(id => linkRef(nidOf(id), S.selected));
    } else if (f === 'timerTimeout') {
      const minutes = Number(t.value);
      if (!(minutes > 0)) return false;
      timer.timeout_min = minutes;
    }
    c.timer = timer;
    return true;
  }

  function pruneForItemLinks(targetNid, step, previousItems) {
    const currentRefs = stepRefs([...refFields(step), step.message, step.expression]);
    const removedRefs = [...stepRefs(previousItems)].filter(id => !currentRefs.has(id));
    removedRefs.forEach(id => {
      const sourceNid = nidOf(id);
      if (!sourceNid) return;
      try {
        const output = S.ed.getNodeFromId(sourceNid).outputs.output_1;
        if (output?.connections?.some(c => String(c.node) === String(targetNid))) {
          S.ed.removeSingleConnection(sourceNid, targetNid, 'output_1', 'input_1');
        }
      } catch (_) { /* el origen pudo borrarse en el mismo cambio */ }
    });
  }

  function onStepField(t, isChange) {
    const nid = S.selected, step = S.nodes[nid];
    const f = t.dataset.step;
    if (f === 'id') {
      if (!isChange) return;
      const nv = t.value.trim();
      if (!/^[a-z][a-z0-9_]{0,39}$/.test(nv)) { toast('Id: minúsculas, números y _ (empieza con letra)', true); t.value = step.id; return; }
      if (nv !== step.id && Object.values(S.nodes).some(s => s.id === nv)) { toast('Ya hay un paso con ese id', true); t.value = step.id; return; }
      renameRefs('steps', step.id, nv);
      step.id = nv;
    } else if (f === 'wait') {
      step.wait = t.checked;
    } else if (f === 'timeout_min') {
      const n = Number(t.value);
      if (t.value && n > 0) step.timeout_min = n; else delete step.timeout_min;
    } else if (f === 'when') {
      try { const v = t.value.trim() ? JSON.parse(t.value) : ''; if (v === '') delete step.when; else step.when = v; t.setCustomValidity(''); }
      catch (_) { t.setCustomValidity('Escribe una expresión JSON válida'); }
    } else if (f === 'repeat') {
      const n = Number(t.value); if (Number.isInteger(n) && n >= 1 && n <= 100) step.repeat = n;
    } else {
      if (t.value.trim()) step.description = t.value.trim(); else delete step.description;
    }
    refreshNode(nid);
    changed();
  }

  function onOutputField(t, isChange) {
    const item = t.closest('[data-out]');
    const name = item.dataset.out;
    if (t.dataset.outF === 'value') {
      S.outputs[name] = t.value;
      changed();
    } else if (isChange) {
      const nv = t.value.trim();
      if (!nv || (nv !== name && nv in S.outputs)) { toast('Nombre de salida vacío o repetido', true); t.value = name; return; }
      const rebuilt = {};
      Object.entries(S.outputs).forEach(([k, v]) => { rebuilt[k === name ? nv : k] = v; });
      S.outputs = rebuilt;
      changed(); renderProps();
    }
  }

  /* -------------------------- receta <-> lienzo -------------------------- */
  function buildRecipe() {
    const data = S.ed.export().drawflow.Home.data;
    const nids = Object.keys(S.nodes);
    const pos = nid => (data[nid] ? [data[nid].pos_x, data[nid].pos_y] : [0, 0]);
    const deps = {}, links = [];
    nids.forEach(n => { deps[n] = new Set(); });
    nids.forEach(n => {
      Object.entries((data[n] && data[n].outputs) || {}).forEach(([port, output]) => (output.connections || []).forEach(c => {
        const dst = String(c.node);
        if (deps[dst]) { deps[dst].add(n); links.push([S.nodes[n].id, S.nodes[dst].id, port]); }
      }));
      stepRefs(refFields(S.nodes[n])).forEach(id => { const src = nidOf(id); if (src && src !== n) deps[n].add(src); });
    });
    const done = new Set(), order = [];
    while (order.length < nids.length) {
      const ready = nids.filter(n => !done.has(n) && [...deps[n]].every(d => done.has(d)));
      const pool = ready.length ? ready : nids.filter(n => !done.has(n));       // ciclo: lo marca la validacion
      pool.sort((a, b) => pos(a)[0] - pos(b)[0] || pos(a)[1] - pos(b)[1]);
      done.add(pool[0]); order.push(pool[0]);
    }
    S.order = order;
    const steps = order.map(n => {
      const s = S.nodes[n];
      const out = { id: s.id, tool: s.tool };
      if (s.control) {
        out.control = s.control;
        if (s.expression !== undefined && s.expression !== null) out.expression = s.expression;
        if (s.control === 'for' && !Array.isArray(s.items)) out.count = s.count || 1;
        if (s.control === 'for' && Array.isArray(s.items)) out.items = s.items;
        if (s.message !== undefined) out.message = s.message;
        if (s.control === 'timer') out.timer = s.timer;
        for (const key of ['language', 'code', 'file', 'artifact', 'workspace', 'filename'])
          if (s[key] !== undefined && s[key] !== '') out[key] = s[key];
      }
      if (s.server) out.server = s.server;
      if (s.description) out.description = s.description;
      out.arguments = s.arguments;
      if (s.wait === false) out.wait = false;
      if (s.timeout_min) out.timeout_min = s.timeout_min;
      if (s.when !== undefined) out.when = s.when;
      if (s.repeat > 1) out.repeat = s.repeat;
      if (s.crs) out.crs = s.crs;
      return out;
    });
    const nodes = {};
    order.forEach(n => { nodes[S.nodes[n].id] = { x: Math.round(pos(n)[0]), y: Math.round(pos(n)[1]) }; });
    const recipe = { steps, layout: { nodes, links } };
    const desc = $('#wfe-desc').value.trim();
    if (desc) recipe.description = desc;
    // Solo los datos que alguna caja (o salida) usa: los que se quitaron de las cajas no se piden al ejecutar.
    const used = JSON.stringify([steps, S.outputs]);
    const inputs = Object.fromEntries(Object.entries(S.inputs).filter(([n]) => used.includes('${inputs.' + n + '}')));
    if (Object.keys(inputs).length) recipe.inputs = inputs;
    if (Object.keys(S.outputs).length) recipe.outputs = S.outputs;
    return recipe;
  }

  function clearCanvas() {
    S.ed.clear();
    S.nodes = {}; S.inputs = {}; S.outputs = {}; S.selected = null; S.problems = []; S.dirty = false;
    S.srcMode = {}; S.pendingLink = {};
    emptyHint();
  }

  function loadRecipe(recipe, name) {
    S.validationRevision++;
    S.liveProblems = [];
    clearCanvas();
    if ((name || '') !== S.current) S.stamp = '';            // otra receta: su huella la fija quien la abre
    S.live = false;
    S.current = name || '';
    $('#wfe-name').value = name || '';
    $('#wfe-name').disabled = !!name;
    $('#wfe-desc').value = recipe.description || '';
    S.inputs = JSON.parse(JSON.stringify(recipe.inputs || {}));
    S.outputs = JSON.parse(JSON.stringify(recipe.outputs || {}));
    const layout = recipe.layout || {};
    const placed = (layout.nodes || {});
    const auto = autoLayout(recipe.steps || [], layout.links);
    (recipe.steps || []).forEach((st, i) => {
      const p = placed[st.id] || auto[i];
      const step = { id: st.id, tool: st.tool, control: st.control, expression: st.expression, count: st.count, items: st.items ? [...st.items] : undefined,
        message: st.message, server: st.control ? '' : (st.server || ''), language: st.language, code: st.code, file: st.file,
        artifact: st.artifact, timer: st.timer ? { ...st.timer } : undefined,
        workspace: st.workspace, filename: st.filename, description: st.description,
        arguments: JSON.parse(JSON.stringify(st.arguments || {})), wait: st.wait !== false, timeout_min: st.timeout_min,
        when: st.when, repeat: st.repeat, crs: st.crs ? { ...st.crs } : undefined };
      if(st.control) addControl(st.control,p.x,p.y,step); else addStep(st.tool, p.x, p.y, step);
    });
    const pairs = Array.isArray(layout.links) ? layout.links : [];
    pairs.forEach(([a, b, port]) => link(nidOf(a), nidOf(b), port || 'output_1'));
    Object.entries(S.nodes).forEach(([n, s]) => stepRefs(refFields(s)).forEach(id => linkRef(nidOf(id), n)));
    S.dirty = false;
    S.selected = null;
    renderProps();
    showPane('recipe');
    setTitle();
    fitView();
    validate();
  }

  // Sin posiciones guardadas: cada paso a la derecha de los que necesita (nivel) y, en un mismo nivel, uno bajo otro.
  function autoLayout(steps, links) {
    const level = {}, row = {};
    const deps = id => {
      const st = steps.find(x => x.id === id) || {};
      const out = stepRefs(st.arguments || {});
      (Array.isArray(links) ? links : []).forEach(([a, b]) => { if (b === id) out.add(a); });
      return out;
    };
    steps.forEach(st => {
      const lv = Math.max(-1, ...[...deps(st.id)].map(d => (d in level ? level[d] : -1))) + 1;
      level[st.id] = lv;
      row[lv] = (row[lv] || 0) + 1;
      st._row = row[lv] - 1;
    });
    return steps.map(st => {
      const pos = { x: 40 + level[st.id] * AUTO_DX, y: 50 + st._row * AUTO_DY };
      delete st._row;
      return pos;
    });
  }

  // Encuadra todas las cajas: zoom (sin agrandar mas del 100 %) y desplazamiento del lienzo de Drawflow.
  function fitView() {
    const ed = S.ed, data = ed.export().drawflow.Home.data, ids = Object.keys(data);
    const W = $('#wfe-canvas').clientWidth, H = $('#wfe-canvas').clientHeight;
    if (!ids.length || !W || !H) { ed.zoom_reset(); return; }
    let minx = Infinity, miny = Infinity, maxx = -Infinity, maxy = -Infinity;
    ids.forEach(id => {
      const el = S.root.querySelector('#node-' + id);
      const w = el ? el.offsetWidth : 210, h = el ? el.offsetHeight : 80;
      minx = Math.min(minx, data[id].pos_x); miny = Math.min(miny, data[id].pos_y);
      maxx = Math.max(maxx, data[id].pos_x + w); maxy = Math.max(maxy, data[id].pos_y + h);
    });
    const z = Math.max(0.35, Math.min(1, (W - 80) / (maxx - minx), (H - 80) / (maxy - miny)));
    const cx = ed.precanvas.clientWidth / 2, cy = ed.precanvas.clientHeight / 2;   // Drawflow escala desde el centro
    ed.zoom = z; ed.zoom_last_value = z;
    const left = Math.max(40, (W - (maxx - minx) * z) / 2), top = Math.max(40, (H - (maxy - miny) * z) / 2);   // centrado
    ed.canvas_x = left - cx - (minx - cx) * z;
    ed.canvas_y = top - cy - (miny - cy) * z;
    ed.precanvas.style.transform = `translate(${ed.canvas_x}px, ${ed.canvas_y}px) scale(${z})`;
    $('#wfe-zoom').textContent = Math.round(z * 100) + ' %';
  }

  async function openRecipe(name) {
    if (!name) { loadRecipe({}, ''); return; }
    try {
      const d = await api('/api/wfe/recipe?name=' + encodeURIComponent(name));
      loadRecipe(d.recipe || {}, name);
      S.stamp = d.stamp || '';
      loadLastRun(name);
    } catch (e) { toast(e.message, true); }
  }

  // Carpeta de workflows (para abrir el dialogo del sistema ahi y mostrarla en la barra de estado).
  async function loadRecipeList() {
    let d = { recipes: [] };
    try { d = await api('/api/wfe/recipes'); } catch (e) { /* sin carpeta */ }
    S.folder = d.carpeta || '';
    $('#wfe-folder').textContent = d.carpeta ? 'Carpeta: ' + d.carpeta : '';
    if (!d.carpeta) status('Aún no hay carpeta de workflows: configúrala en Archivo → Carpeta de workflows para poder guardar.', true);
  }

  /* ------------------------------ ejecutar ------------------------------ */
  function coerceInput(type, raw) {
    raw = unquote(raw);
    if (raw === '') return undefined;
    if (type === 'number' || type === 'integer') { const n = Number(raw); return Number.isFinite(n) ? n : raw; }
    if (type === 'boolean') return raw === 'true';
    if (type === 'object' || type === 'array') return JSON.parse(raw);
    return raw;
  }

  async function runDialog(fromStep) {
    if (!Object.keys(S.nodes).length) { toast('La receta no tiene pasos', true); return; }
    if ((!S.current || S.dirty) && !(await save())) return;
    const wss = (typeof state !== 'undefined' && state.workspaces) || [];
    if (!wss.length) { toast('No hay workspaces: crea uno en Trabajo → Workspaces', true); return; }
    const pick = wss.find(w => w.active) || wss[0];
    const recipeInputs = buildRecipe().inputs || {};
    const inputs = Object.entries(recipeInputs).map(([n, sp]) => {
      const help = sp.description ? `<div class="wfe-help">${esc(sp.description)}</div>` : '';
      if (sp.type === 'layer' && sp.default && typeof sp.default === 'object') {
        return `<div><label>${esc(n)} <small>(base de datos)</small></label><div class="wfe-note">${esc(layerSummary(sp.default))}</div>
          <div class="wfe-help">Se extrae al workspace al empezar. Cámbialo en su caja.</div>${help}</div>`;
      }
      const file = sp.type === 'path' || sp.type === 'layer';
      const value = sp.default === undefined ? '' : (typeof sp.default === 'string' ? sp.default : JSON.stringify(sp.default));
      return `<div><label>${esc(n)} <small>(${esc(file ? 'archivo' : sp.type)})</small></label>
        <div class="wfe-f-row"><input name="in:${esc(n)}" data-type="${esc(sp.type)}" value="${esc(value)}"
          placeholder="${sp.default === undefined ? 'obligatorio' : ''}">${file
          ? `<button type="button" class="ghost sm" data-run-browse="${esc(n)}" title="Elegir archivo"><span class="material-symbols-outlined">folder_open</span></button>` : ''}</div>${help}</div>`;
    }).join('');
    openModal(`<h3>Ejecutar · ${esc(S.current)}</h3>
      <form id="wfe-run-form" class="wfe-props" style="display:grid;gap:10px;margin-top:10px">
        <div><label>Workspace</label><select name="workspace">${wss.map(w =>
          `<option ${w.name === pick.name ? 'selected' : ''}>${esc(w.name)}</option>`).join('')}</select></div>
        ${inputs || '<p class="wfe-help">La receta no tiene entradas.</p>'}
        <label class="wfe-check"><input type="checkbox" name="confirm_overwrite"> reemplazar las salidas que ya existan</label>
        ${fromStep > 1 ? `<p class="wfe-help">Retoma desde el paso ${fromStep}: reutiliza lo que ya salió bien en la corrida anterior.</p>` : ''}
        <button class="primary">Ejecutar</button>
      </form>`);
    const form = document.getElementById('wfe-run-form');
    form.addEventListener('keydown', e => e.stopPropagation());
    form.addEventListener('click', async e => {
      const b = e.target.closest('[data-run-browse]');
      if (!b) return;
      const paths = await openFilePicker({ title: 'Elegir el archivo de entrada', filter: GEO_FILTER, multiselect: false });
      if (paths && paths.length) form.querySelector(`[name="in:${CSS.escape(b.dataset.runBrowse)}"]`).value = String(paths[0]).replace(/\\/g, '/');
    });
    form.addEventListener('submit', async e => {
      e.preventDefault();
      askNotifications();                                        // gesto del usuario: el navegador permite pedirlo
      const parameters = {};
      try {
        form.querySelectorAll('[name^="in:"]').forEach(el => {
          const v = coerceInput(el.dataset.type, el.value.trim());
          if (v !== undefined) parameters[el.name.slice(3)] = v;
        });
      } catch (err) { toast('Una entrada no es JSON válido', true); return; }
      const body = { name: S.current, workspace: form.workspace.value, parameters,
        confirm_overwrite: form.confirm_overwrite.checked, ...(fromStep > 1 ? { from_step: fromStep } : {}) };
      try {
        const res = await api('/api/wfe/run', { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body) });
        closeModal();
        toast('Receta en ejecución en ' + body.workspace);
        watchJob(res.job_id);
      } catch (err) { toast(err.message, true); logToConsole('err', `Error al ejecutar workflow: ${err.message}`, true); }
    });
  }

  function watchJob(jobId) {
    clearInterval(S.poll);
    S.job = { job_id: jobId, state: 'running' };
    S.lastConsoleKey = '';
    S.lastConsoleStepStates = {};
    const tick = async () => {
      if (!document.contains(S.root)) { clearInterval(S.poll); return; }
      try { applyJob(await api('/api/wfe/job?id=' + encodeURIComponent(jobId))); } catch (e) { /* reintenta */ }
      if (S.job && TERMINAL.includes(S.job.state)) clearInterval(S.poll);
    };
    tick();
    S.poll = setInterval(tick, 2000);
  }

  function clearRunMarks() {
    Object.keys(S.nodes).forEach(n => {
      const el = S.root.querySelector('#node-' + n);
      if (el) el.className = el.className.replace(/\bwfe-st-\w+/g, '').trim();
    });
    S.root.querySelectorAll('#wfe-drawflow .connection').forEach(c => c.classList.remove(...Object.values(FLOW_CLASS)));
  }

  // Lineas de la corrida: fluyen hacia la caja que esta trabajando y quedan verdes por donde ya paso el flujo.
  const FLOW_CLASS = { running: 'wfe-flow-live', done: 'wfe-flow-done', reused: 'wfe-flow-done' };
  function markFlow(nid, status) {
    const cls = FLOW_CLASS[status];
    if (cls) S.root.querySelectorAll(`#wfe-drawflow .connection.node_in_node-${nid}`).forEach(c => c.classList.add(cls));
  }

  const STATE_TXT = { running: 'En ejecución', done: 'Terminada', error: 'Con error', cancelled: 'Cancelada',
    stopped: 'Detenida', unknown: 'Desconocido' };

  function applyJob(job) {
    S.job = job;
    clearRunMarks();
    (job.steps || []).forEach(st => {
      const el = S.root.querySelector('#node-' + nidOf(st.id));
      if (el && st.status && st.status !== 'pending') {
        el.classList.add('wfe-st-' + st.status);
        markFlow(nidOf(st.id), st.status);
      }
    });
    const jobState = job.state || 'unknown';
    const why = job.error || (jobState === 'stopped' ? job.message : '');
    (job.steps || []).forEach(st => {
      const prev = S.lastConsoleStepStates[st.id];
      if (st.status && st.status !== prev) {
        S.lastConsoleStepStates[st.id] = st.status;
        if (st.status === 'error') logToConsole('err', `Paso ${st.id} falló: ${st.error || 'error sin detalle'}`, true);
        else if (st.status === 'stopped') logToConsole('warn', `Paso ${st.id} detenido${st.detail ? ': ' + st.detail : ''}`, true);
      }
    });
    if (jobState === 'running') status(`Ejecutando ${job.stage || ''} · ${Math.round(job.percent || 0)} %`);
    else {
      status(`Última corrida: ${STATE_TXT[jobState] || jobState}${why ? ' — ' + why : ''}`, ['error', 'stopped'].includes(jobState));
      const key = `${job.job_id || ''}:${jobState}:${why}`;
      if (key !== S.lastConsoleKey) {
        S.lastConsoleKey = key;
        if (jobState === 'error') logToConsole('err', `Corrida ${job.job_id || ''} con error${why ? ': ' + why : ''}`, true);
        else if (jobState === 'stopped') logToConsole('warn', `Corrida ${job.job_id || ''} detenida${why ? ': ' + why : ''}`, true);
      }
    }
    const products = Object.entries(job.products || {});
    const notes = (job.notifications || []).filter(n => n.kind === 'notify');
    $('#wfe-run').innerHTML = `<div class="wfe-run-box">
      <div class="wfe-run-state">${esc(STATE_TXT[jobState] || jobState)} <small>(${esc(job.job_id || '')})</small></div>
      ${jobState === 'running' ? `<div>${esc(job.stage || '')}</div><button class="ghost sm" data-run-cancel>Cancelar</button>` : ''}
      ${job.error ? `<div class="err">${esc(job.error)}</div>` : ''}
      ${jobState === 'stopped' && job.message ? `<div class="err">Detenida: ${esc(job.message)}</div>` : ''}
      ${notes.length ? `<div>Avisos:</div><ul>${notes.map(n => `<li>${esc(n.message || '')}</li>`).join('')}</ul>` : ''}
      ${jobState === 'error' && job.paso_fallido ? `<button class="ghost sm" data-run-resume="${esc(job.paso_fallido)}">Retomar desde el paso ${esc(job.paso_fallido)}</button>` : ''}
      ${products.length ? `<div>Productos:</div><ul>${products.map(([k, v]) => `<li><b>${esc(k)}</b>: ${esc(typeof v === 'string' ? v : JSON.stringify(v))}</li>`).join('')}</ul>` : ''}
    </div>`;
  }

  async function cancelRun() {
    if (!S.job || TERMINAL.includes(S.job.state)) { toast('No hay una ejecución en curso', true); return; }
    try {
      await api('/api/wfe/cancel', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: S.job.job_id }) });
      toast('Cancelando…');
    } catch (e) { toast(e.message, true); logToConsole('err', `Error al cancelar workflow: ${e.message}`, true); }
  }

  async function loadLastRun(name) {
    clearInterval(S.poll);
    S.job = null;
    S.lastConsoleKey = '';
    S.lastConsoleStepStates = {};
    $('#wfe-run').innerHTML = '<p class="wfe-help">Aún no se ejecutó.</p>';
    if (!name) return;
    try {
      const d = await api('/api/wfe/last?name=' + encodeURIComponent(name));
      if (!d.job) return;
      applyJob(d.job);
      if (d.job.state === 'running') watchJob(d.job.job_id);
    } catch (e) { /* sin corrida previa */ }
  }

  /* ------------------------- validar y guardar --------------------------- */
  function changed() {
    S.validationRevision++;
    S.liveProblems = [];
    S.dirty = true;
    setTitle();
    clearTimeout(S.timer);
    S.timer = setTimeout(validate, 450);
  }

  async function validate() {
    if (!S.ed) return;
    const revision = ++S.validationRevision;
    const recipe = buildRecipe();
    let probs = [];
    if (recipe.steps.length) {
      try { probs = (await api('/api/wfe/validate', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ recipe }) })).problemas || []; } catch (e) { probs = [e.message]; }
    }
    if (revision !== S.validationRevision || !S.root?.isConnected) return;
    probs = [...probs, ...S.liveProblems];
    S.problems = probs;
    const bad = new Set();
    probs.forEach(p => { const nid = problemNode(p); if (nid) bad.add(nid); });
    Object.keys(S.nodes).forEach(n => {
      const el = S.root.querySelector('#node-' + n);
      if (el) el.classList.toggle('wfe-bad', bad.has(n));
    });
    const badge = $('#wfe-nprob');
    badge.textContent = probs.length;
    badge.hidden = !probs.length;
    $('#wfe-problems').innerHTML = renderProblems();
    const vKey = probs.join('\n');
    if (probs.length && vKey !== S.lastValidationKey) {
      S.lastValidationKey = vKey;
      probs.forEach(p => logToConsole('err', p, true));
    } else if (!probs.length) {
      S.lastValidationKey = '';
    }
  }

  async function pollLiveDraft() {
    if (!S.root || !S.ed) return;
    if (!S.root.isConnected) { clearInterval(S.livePoll); S.livePoll = null; return; }
    try {
      const data = await api('/api/wfe/live');
      const live = data.session;
      if (!live || !live.recipe) return;
      const following = live.session_id === S.liveSession;
      // Solo se sigue una edicion EN CURSO: una sesion guardada, terminada o abandonada no vuelve a pisar lo que el
      // usuario guardo despues (al reabrir la WebUI o reiniciar el gateway).
      if (!following && (live.status !== 'editing' || Date.now() / 1000 - Number(live.updated_at || 0) > LIVE_STALE_S)) return;
      if (following && Number(live.revision || 0) <= S.liveRevision) return;
      // El LLM edita la receta que esta abierta: partio de lo que se ve (con sus cambios), asi que se aplica.
      const mine = live.name === (S.current || $('#wfe-name').value.trim());
      if (S.dirty && !mine) {
        status(`Borrador MCP “${live.name}” disponible; cambios locales conservados.`, true);
        return;
      }
      S.liveSession = live.session_id;
      S.liveRevision = Number(live.revision || 0);
      loadRecipe(live.recipe, live.name);
      S.live = live.status === 'editing';
      if (live.status === 'saved' && live.result && live.result.stamp) S.stamp = live.result.stamp;
      S.dirty = live.status === 'editing';                // lo del LLM aun no esta guardado
      setTitle();
      S.liveProblems = Array.isArray(live.problems) ? live.problems : [];
      validate();
      status(`Edición MCP en vivo · ${live.recipe.steps?.length || 0} pasos · ${live.status === 'saved' ? 'guardada' : 'actualizando'}`);
    } catch (_) { /* endpoint no disponible en versiones anteriores del servidor */ }
  }

  function startLivePolling() {
    startSync();
    clearInterval(S.livePoll);
    pollLiveDraft();
    S.livePoll = setInterval(pollLiveDraft, 700);
  }

  // `force`: el usuario eligio sobrescribir una receta que cambio fuera del editor.
  async function save(force) {
    const name = $('#wfe-name').value.trim();
    if (!name) { toast('Ponle un nombre a la receta', true); $('#wfe-name').focus(); showPane('recipe'); return false; }
    if (!Object.keys(S.nodes).length) { toast('La receta no tiene pasos', true); return false; }
    const expected = !force && name === S.current && S.stamp ? S.stamp : null;
    try {
      const res = await api('/api/wfe/save', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, recipe: buildRecipe(), expected_stamp: expected }) });
      S.current = name; S.dirty = false; S.stamp = res.stamp || '';
      $('#wfe-name').disabled = true;
      setTitle();
      toast(res.problemas && res.problemas.length ? `Guardada con ${res.problemas.length} problema(s)` : 'Receta guardada');
      await loadRecipeList();
      validate();
      publishEditor(true);
      return true;
    } catch (e) {
      if (e.status === 409) { conflictDialog(name); return false; }
      toast(e.message, true); logToConsole('err', `Error al guardar workflow: ${e.message}`, true); return false;
    }
  }

  // El archivo cambio fuera del editor (el LLM u otra ventana) y aqui hay cambios: el usuario decide.
  function conflictDialog(name) {
    openModal(`<h3>«${esc(name)}» cambió fuera del editor</h3>
      <p class="wfe-help" style="margin:10px 0">Alguien (el LLM u otra ventana) guardó otra versión mientras la tenías abierta.</p>
      <div class="wfe-row"><button class="ghost" id="wfe-conflict-reload">Recargar la del archivo (pierdo mis cambios)</button>
        <button class="danger" id="wfe-conflict-overwrite">Sobrescribir con lo que veo</button></div>`);
    document.getElementById('wfe-conflict-reload').onclick = async () => { closeModal(); S.dirty = false; await openRecipe(name); };
    document.getElementById('wfe-conflict-overwrite').onclick = async () => { closeModal(); await save(true); };
  }

  /* -------- el editor y el LLM comparten la receta abierta; el archivo se vigila -------- */
  // Publica lo abierto (con cambios sin guardar) para que el LLM lo edite en vivo (workflow_canvas).
  async function publishEditor(force) {
    if (!S.ed) return;
    // Un lienzo nuevo, aun sin nombre, tambien esta abierto: el LLM puede armar ahi una receta en vivo.
    const name = S.current || $('#wfe-name').value.trim();
    const recipe = buildRecipe();
    const key = JSON.stringify([name, S.dirty, recipe]);
    if (!force && key === S.published && Date.now() - (S.publishedAt || 0) < 10000) return;
    try {
      await api('/api/wfe/editor-state', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, recipe, dirty: S.dirty, stamp: S.stamp }) });
      S.published = key; S.publishedAt = Date.now();
    } catch (_) { /* servidor anterior sin esta ruta */ }
  }

  // Si el archivo cambio fuera del editor: sin cambios aqui se recarga solo; con cambios se avisa (y al guardar se pregunta).
  async function watchFile() {
    if (!S.current || !S.stamp || S.live) return;
    let d;
    try { d = await api('/api/wfe/stamp?name=' + encodeURIComponent(S.current)); } catch (_) { return; }
    if (!d.stamp || d.stamp === S.stamp) return;
    if (!S.dirty) {
      await openRecipe(S.current);
      status(`«${S.current}» se recargó: cambió fuera del editor.`);
    } else if (S.externalWarned !== d.stamp) {
      S.externalWarned = d.stamp;
      status(`«${S.current}» cambió fuera del editor; al guardar te preguntaré si recargar o sobrescribir.`, true);
    }
  }

  function startSync() {
    clearInterval(S.syncTimer);
    S.syncTimer = setInterval(() => {
      if (!S.root || !S.root.isConnected) { clearInterval(S.syncTimer); return; }
      publishEditor(false);
      watchFile();
    }, SYNC_MS);
  }

  /* ---------------- lineas: rodean las cajas y salen por el lado mas directo ---------------- */
  // Drawflow pide la forma de cada linea a createCurvature(x1, y1, x2, y2); se reemplaza por un camino en angulo
  // recto que evita las demas cajas (A* sobre una rejilla de carriles alrededor de ellas, penalizando los quiebres).
  const ROUTE = { margin: 14, stub: 18, bend: 40, radius: 8, gap: 30, portTol: 22 };
  const SIDES = { R: [1, 0], L: [-1, 0], T: [0, -1], B: [0, 1] };

  function nodeRects(ed) {
    const pre = ed.precanvas.getBoundingClientRect(), z = ed.zoom || 1;
    return [...ed.precanvas.querySelectorAll('.drawflow-node')].map(el => {
      const r = el.getBoundingClientRect();
      const x = (r.x - pre.x) / z, y = (r.y - pre.y) / z;
      return { id: el.id, x, y, w: el.offsetWidth, h: el.offsetHeight, r: x + el.offsetWidth, b: y + el.offsetHeight,
        outputs: el.querySelectorAll('.output').length };
    });
  }

  // Caja a la que pertenece un punto de conexion: salida = borde derecho, entrada = borde izquierdo.
  function rectAtPort(rects, px, py, edge) {
    return rects.find(n => Math.abs((edge === 'R' ? n.r : n.x) - px) <= ROUTE.portTol && py >= n.y - 4 && py <= n.b + 4);
  }

  function anchor(n, side, py) {
    if (side === 'R') return [n.r, py];
    if (side === 'L') return [n.x, py];
    return [n.x + n.w / 2, side === 'T' ? n.y : n.b];
  }

  // Lado por el que sale y entra la linea segun donde esta una caja respecto de la otra.
  function pickSides(src, dst) {
    const exitFixed = src.outputs > 1;                 // si/no: cada rama sale de su propio punto
    if (dst.x >= src.r + ROUTE.gap) return ['R', 'L'];
    if (dst.y >= src.b + ROUTE.gap) return [exitFixed ? 'R' : 'B', 'T'];
    if (dst.b <= src.y - ROUTE.gap) return [exitFixed ? 'R' : 'T', 'B'];
    return ['R', 'L'];
  }

  const inside = (o, x, y) => x > o.x && x < o.r && y > o.y && y < o.b;
  function crosses(o, x1, y1, x2, y2) {             // segmento horizontal o vertical que entra en el rectangulo
    if (y1 === y2) return y1 > o.y && y1 < o.b && Math.max(x1, x2) > o.x && Math.min(x1, x2) < o.r;
    return x1 > o.x && x1 < o.r && Math.max(y1, y2) > o.y && Math.min(y1, y2) < o.b;
  }

  function astar(start, goal, obstacles) {
    const m = ROUTE.margin;
    const xs = [...new Set([start[0], goal[0], ...obstacles.flatMap(o => [o.x - m, o.r + m])])].sort((a, b) => a - b);
    const ys = [...new Set([start[1], goal[1], ...obstacles.flatMap(o => [o.y - m, o.b + m])])].sort((a, b) => a - b);
    const blocked = (x, y) => obstacles.some(o => inside(o, x, y));
    const NO_DIR = 4;
    const key = (i, j, d) => (i * ys.length + j) * 5 + d;
    const si = xs.indexOf(start[0]), sj = ys.indexOf(start[1]), gi = xs.indexOf(goal[0]), gj = ys.indexOf(goal[1]);
    const h = (i, j) => Math.abs(xs[i] - xs[gi]) + Math.abs(ys[j] - ys[gj]);
    const dirs = [[1, 0], [-1, 0], [0, 1], [0, -1]];
    const open = [[h(si, sj), 0, si, sj, NO_DIR]], best = new Map([[key(si, sj, NO_DIR), 0]]), prev = new Map();
    while (open.length) {
      let k = 0;
      for (let q = 1; q < open.length; q++) if (open[q][0] < open[k][0]) k = q;
      const [, g, i, j, d] = open.splice(k, 1)[0];
      if (i === gi && j === gj) {
        const pts = [[xs[i], ys[j]]];
        let cur = key(i, j, d);
        while (prev.has(cur)) { const p = prev.get(cur); pts.push([xs[p[0]], ys[p[1]]]); cur = key(p[0], p[1], p[2]); }
        return pts.reverse();
      }
      if (g > (best.get(key(i, j, d)) ?? Infinity)) continue;
      dirs.forEach(([di, dj], nd) => {
        const ni = i + di, nj = j + dj;
        if (ni < 0 || nj < 0 || ni >= xs.length || nj >= ys.length) return;
        const x1 = xs[i], y1 = ys[j], x2 = xs[ni], y2 = ys[nj];
        if (blocked(x2, y2) || obstacles.some(o => crosses(o, x1, y1, x2, y2))) return;
        const ng = g + Math.abs(x2 - x1) + Math.abs(y2 - y1) + (d !== NO_DIR && d !== nd ? ROUTE.bend : 0);
        const nk = key(ni, nj, nd);
        if (ng >= (best.get(nk) ?? Infinity)) return;
        best.set(nk, ng); prev.set(nk, [i, j, d]);
        open.push([ng + h(ni, nj), ng, ni, nj, nd]);
      });
    }
    return null;
  }

  // Quita puntos repetidos o alineados y redondea las esquinas.
  function pathOf(points) {
    const pts = points.filter((p, k) => k === 0 || p[0] !== points[k - 1][0] || p[1] !== points[k - 1][1])
      .filter((p, k, a) => k === 0 || k === a.length - 1 ||
        !((a[k - 1][0] === p[0] && p[0] === a[k + 1][0]) || (a[k - 1][1] === p[1] && p[1] === a[k + 1][1])));
    let d = `M ${pts[0][0]} ${pts[0][1]}`;
    for (let k = 1; k < pts.length; k++) {
      const [x, y] = pts[k];
      if (k === pts.length - 1) { d += ` L ${x} ${y}`; break; }
      const [px, py] = pts[k - 1], [nx, ny] = pts[k + 1];
      const r = Math.min(ROUTE.radius, Math.hypot(x - px, y - py) / 2, Math.hypot(nx - x, ny - y) / 2);
      const ax = x - Math.sign(x - px) * r, ay = y - Math.sign(y - py) * r;
      const bx = x + Math.sign(nx - x) * r, by = y + Math.sign(ny - y) * r;
      d += ` L ${ax} ${ay} Q ${x} ${y} ${bx} ${by}`;
    }
    return d;
  }

  const stubOf = ([x, y], side) => [x + SIDES[side][0] * ROUTE.stub, y + SIDES[side][1] * ROUTE.stub];

  function routeLine(ed, x1, y1, x2, y2) {
    const rects = nodeRects(ed);
    const src = rectAtPort(rects, x1, y1, 'R');
    const dst = rectAtPort(rects, x2, y2, 'L');
    if (!src || !dst || src === dst) {                         // linea que se esta arrastrando: codo simple
      const mx = Math.max(x1 + ROUTE.stub, (x1 + x2) / 2);
      return pathOf([[x1, y1], [mx, y1], [mx, y2], [x2, y2]]);
    }
    const [sOut, sIn] = pickSides(src, dst);
    const a = anchor(src, sOut, y1), b = anchor(dst, sIn, y2);
    const sa = stubOf(a, sOut), sb = stubOf(b, sIn);
    const pts = astar(sa, sb, rects.map(n => ({ x: n.x, y: n.y, r: n.r, b: n.b })));
    return pathOf([a, ...(pts || [sa, [sb[0], sa[1]], sb]), b]);
  }

  // Soltar la linea en cualquier parte de una caja la conecta a su entrada (no solo en el punto izquierdo).
  function connectAnywhere(ed, canvas) {
    canvas.addEventListener('mouseup', e => {
      if (!ed.connection || !ed.ele_selected || e.target.closest('.input')) return;
      const dst = e.target.closest('.drawflow-node'), src = ed.ele_selected.closest('.drawflow-node');
      const output = [...ed.ele_selected.classList].find(c => /^output_\d+$/.test(c));
      if (!dst || !src || dst === src || !output || !dst.querySelector('.input_1')) return;
      setTimeout(() => ed.addConnection(src.id.slice(5), dst.id.slice(5), output, 'input_1'), 0);
    }, true);
  }

  function refreshLines(ed) {
    ed.precanvas.querySelectorAll('.drawflow-node').forEach(el => ed.updateConnectionNodes(el.id));
  }

  function installRouting(ed, canvas) {
    ed.createCurvature = (x1, y1, x2, y2) => routeLine(ed, x1, y1, x2, y2);
    connectAnywhere(ed, canvas);
    let frame = 0;
    const later = () => { if (!frame) frame = requestAnimationFrame(() => { frame = 0; refreshLines(ed); }); };
    ed.on('mouseMove', () => { if (ed.drag) later(); });          // al mover una caja, se recalculan todas
    ed.on('nodeMoved', later);
    ed.on('nodeRemoved', later);
    ed.on('connectionCreated', later);
    return later;
  }

  /* -------------------------------- inicio ------------------------------- */
  async function init(root) {
    // La vista se vuelve a pintar tras cada job: se guarda lo que habia en el lienzo anterior para recuperarlo.
    const prev = S.ed && S.root && S.root !== root
      ? { recipe: buildRecipe(), name: S.current, draftName: $('#wfe-name').value, dirty: S.dirty } : null;
    S.root = root;
    try { await loadDeps(); } catch (e) { status(e.message, true); return; }
    S.ed = new window.Drawflow(root.querySelector('#wfe-drawflow'));
    S.ed.reroute = false;
    S.ed.start();
    S.refreshLines = installRouting(S.ed, root.querySelector('#wfe-drawflow'));
    S.nodes = {};
    S.ed.on('nodeRemoved', id => {
      id = String(id);
      delete S.nodes[id];
      if (S.selected === id) { S.selected = null; renderProps(); showPane('recipe'); }
      emptyHint(); changed();
    });
    S.ed.on('nodeSelected', id => configure(id));
    S.ed.on('nodeUnselected', () => { S.selected = null; renderProps(); showPane('recipe'); });
    S.ed.on('connectionCreated', c => {
      if (!S.linking) autoLink(String(c.output_id), String(c.input_id));
      changed();
      if (S.selected === String(c.input_id)) renderProps();
    });
    S.ed.on('connectionSelected', () => { $('#wfe-unlink').disabled = false; });
    S.ed.on('connectionRemoved', () => { $('#wfe-unlink').disabled = true; changed(); });
    S.ed.on('nodeMoved', () => { S.dirty = true; setTitle(); });
    S.ed.on('zoom', z => { $('#wfe-zoom').textContent = Math.round(z * 100) + ' %'; });

    const canvas = root.querySelector('#wfe-drawflow');
    canvas.addEventListener('wheel', e => {
      e.preventDefault();
      if (e.deltaY < 0) S.ed.zoom_in();
      else if (e.deltaY > 0) S.ed.zoom_out();
    }, { passive: false });
    const nodeIdOf = el => { const n = el && el.closest('.drawflow-node'); return n ? n.id.replace('node-', '') : null; };
    canvas.addEventListener('dblclick', e => { const nid = nodeIdOf(e.target); if (nid) configure(nid); });
    canvas.addEventListener('contextmenu', e => {
      const nid = nodeIdOf(e.target);
      if (!nid) { hideMenu(); return; }
      e.preventDefault();
      showMenu(nid, e.clientX, e.clientY);
    });
    root.querySelector('#wfe-menu').addEventListener('click', e => {
      const b = e.target.closest('[data-wfe-menu]');
      const nid = S.menuNid;
      if (!b || !nid) return;
      hideMenu();
      if (b.dataset.wfeMenu === 'config') configure(nid);
      else if (b.dataset.wfeMenu === 'resume') { buildRecipe(); runDialog(S.order.indexOf(nid) + 1); }
      else if (b.dataset.wfeMenu === 'duplicate') duplicate(nid);
      else if (b.dataset.wfeMenu === 'delete') S.ed.removeNodeId('node-' + nid);
    });
    // Menus de la barra superior: clic abre/cierra; un clic fuera o en una opcion los cierra.
    root.querySelectorAll('[data-wfa-menu]').forEach(b => b.addEventListener('click', e => {
      e.stopPropagation();
      const menu = b.parentElement, open = menu.classList.contains('open');
      closeMenus();
      if (!open) menu.classList.add('open');
    }));
    root.addEventListener('click', e => {
      if (!e.target.closest('#wfe-menu')) hideMenu();
      if (!e.target.closest('.wfa-menu') || e.target.closest('.wfa-drop button')) closeMenus();
    });
    root.querySelectorAll('[data-ptab]').forEach(b => b.addEventListener('click', () => showPane(b.dataset.ptab)));
    root.querySelectorAll('[data-wfe-act]').forEach(b => b.addEventListener('click', async () => {
      const act = b.dataset.wfeAct, nid = S.selected;
      if (act === 'left' || act === 'right') $('#wfe-body').classList.toggle('no-' + act);
      else if (act === 'unlink') { if (!b.disabled) S.ed.removeConnection(); }
      else if (act === 'new') newRecipe();
      else if (act === 'save') save();
      else if (act === 'openfile') openFromFile();
      else if (act === 'validate') { await validate(); showSection('problems'); }
      else if (act === 'zoom_in') S.ed.zoom_in();
      else if (act === 'zoom_out') S.ed.zoom_out();
      else if (act === 'zoom_reset') S.ed.zoom_reset();
      else if (act === 'fit') fitView();
      else if (act === 'run') runDialog(1);
      else if (act === 'cancel') cancelRun();
      else if (act === 'inputs' || act === 'outputs' || act === 'problems') showSection(act);
      else if (!nid || !S.nodes[nid]) toast('Selecciona primero una caja del lienzo', true);
      else if (act === 'config') configure(nid);
      else if (act === 'duplicate') duplicate(nid);
      else if (act === 'delete') S.ed.removeNodeId('node-' + nid);
    }));
    canvas.addEventListener('dragover', e => e.preventDefault());
    canvas.addEventListener('drop', e => {
      e.preventDefault();
      const tool = e.dataTransfer.getData('text/plain');
      if (!tool) return;
      const p = canvasPos(e.clientX, e.clientY);
      configure(addStep(tool, p.x - 100, p.y - 30));
      changed();
    });
    const pal = root.querySelector('#wfe-palette');
    pal.addEventListener('dragstart', e => {
      const t = e.target.closest('[data-tool]');
      if (t) e.dataTransfer.setData('text/plain', t.dataset.tool);
    });
    pal.addEventListener('click', e => {
      const c=e.target.closest('[data-control]');
      if (c) {
        if (['notify', 'stop'].includes(c.dataset.control) && typeof askNotifications === 'function') askNotifications();
        const r = canvas.getBoundingClientRect(), n = Object.keys(S.nodes).length;
        const p = canvasPos(r.x + r.width / 2 + (n % 5) * 18, r.y + r.height / 2 + (n % 5) * 18);
        configure(addControl(c.dataset.control, p.x - 90, p.y - 45));
        return;
      }
      const t = e.target.closest('[data-tool]');
      if (!t) return;
      const r = canvas.getBoundingClientRect();
      const n = Object.keys(S.nodes).length;
      const p = canvasPos(r.x + r.width / 2 + (n % 5) * 18, r.y + r.height / 2 + (n % 5) * 18);
      configure(addStep(t.dataset.tool, p.x - 100, p.y - 30));
      changed();
    });
    root.querySelector('#wfe-search').addEventListener('input', renderPalette);
    root.querySelector('#wfe-desc').addEventListener('input', () => { S.dirty = true; setTitle(); });
    root.querySelector('#wfe-name').addEventListener('input', () => { S.dirty = true; setTitle(); });
    // Drawflow borra la caja seleccionada con Supr escuchando en todo el documento: escribir en los paneles no debe.
    root.querySelectorAll('#wfe-right, .wfa-menubar, #wfe-pal').forEach(el => el.addEventListener('keydown', e => {
      if (e.key === 'Escape') closeMenus();
      e.stopPropagation();
    }));
    bindProps();
    renderProps();
    await loadCatalog();
    if (prev) {
      await loadRecipeList();
      loadRecipe(prev.recipe, prev.name);
      loadLastRun(prev.name);
      if (!prev.name) $('#wfe-name').value = prev.draftName;
      S.dirty = prev.dirty;
      setTitle();
      startLivePolling();
      return;
    }
    await loadRecipeList();
    loadRecipe({}, '');
    loadLastRun('');
    startLivePolling();
  }

  async function open(name) {
    if (!S.ed) return;
    if (S.dirty && name !== S.current && !window.confirm('Hay cambios sin guardar. ¿Descartarlos?')) return;
    await loadRecipeList();
    await openRecipe(name);
  }

  // Archivo -> Abrir: dialogo del sistema en la carpeta de recetas (atlas) de la carpeta de workflows.
  async function openFromFile() {
    if (S.dirty && !window.confirm('Hay cambios sin guardar. ¿Descartarlos?')) return;
    const paths = await openFilePicker({ title: 'Abrir receta de AtlasGeo', multiselect: false,
      filter: RECIPE_FILTER, initialDir: S.folder ? S.folder + '/atlas' : '' });
    if (!paths || !paths.length) return;
    try {
      const d = await api('/api/wfe/open', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                              body: JSON.stringify({ path: paths[0] }) });
      S.dirty = false;
      loadRecipe(d.recipe || {}, d.nombre);
      S.stamp = d.stamp || '';
      loadLastRun(d.nombre);
      status(`Abierta «${d.nombre}» · ${paths[0]}`);
    } catch (e) { toast(e.message, true); }
  }

  window.AtlasWfe = { init, open };
})();
