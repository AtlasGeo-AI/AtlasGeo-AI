/* ============================================================================
 * AtlasAI WebUI — app.js
 * Núcleo de la SPA: navegación por vistas (fragmentos servidos por
 * /api/view/{key}), jobs con consola SSE, drag&drop y búsqueda de archivos.
 * Sin framework: vanilla JS + Fetch + EventSource, fácil de escalar.
 * ========================================================================== */
'use strict';

const $ = s => document.querySelector(s);

let state = {};
let views = [];            // [{key,label,icon,title,crumb}] de /api/views
let activeJob = null, es = null, liveEs = null;
let lidarPreviewData = null;   // última respuesta de /api/lidar/preview (vista LiDAR)

/* ----------------------------- Utilidades -------------------------------- */
async function api(path, opts = {}) {
  const r = await fetch(path, opts);
  let t = {};
  try { t = await r.json(); } catch (e) { /* noop */ }
  if (!r.ok) throw new Error(t.error || ('HTTP ' + r.status));
  return t;
}
function toast(m, err) {
  const t = $('#toast');
  t.textContent = m;
  t.className = 'toast' + (err ? ' show err' : ' show');
  setTimeout(() => t.classList.remove('show'), 2600);
}
function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g,
    c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
function fmtBytes(n) {
  if (n == null) return '-';
  const u = ['B','KB','MB','GB','TB']; let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return n.toFixed(i ? 1 : 0) + ' ' + u[i];
}
function debounce(fn, ms) {
  let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}
const triggerLidarPreview = debounce(path => loadLidarPreview(path), 350);
function basename(p) {
  const s = String(p || '').replace(/[\\/]+$/, '');
  const i = Math.max(s.lastIndexOf('/'), s.lastIndexOf('\\'));
  return i >= 0 ? s.slice(i + 1) : s;
}
function syncPathInputs(path) {
  $('#view').querySelectorAll('input.sync-path').forEach(inp => { inp.value = path; });
  const lidarCanvas = $('#view').querySelector('#lidar-preview-canvas');
  if (lidarCanvas && path) triggerLidarPreview(path);
}
function setPickLabel(el, path) {
  if (!el) return;
  const fallback = el.dataset.pickLabel || 'Elegir carpeta';
  const big = el.querySelector('.big');
  const small = el.querySelector('small');
  if (big) big.textContent = path ? basename(path) : fallback;
  if (small) small.textContent = path ? path : 'haz clic para buscar en tu computador';
}

/* ----------------------------- Navegación -------------------------------- */
async function buildNav() {
  views = await api('/api/views');
  $('#nav').innerHTML = views.map(v =>
    `<button class="nav-item" data-v="${esc(v.key)}">${v.icon}<span>${esc(v.label)}</span></button>`).join('');
  document.querySelectorAll('nav .nav-item').forEach(b => b.addEventListener('click', () => {
    loadView(b.dataset.v);
  }));
}

function setViewMeta(key, crumb) {
  const v = views.find(x => x.key === key) || {};
  $('#view-title').textContent = v.title || key;
  $('#view-crumb').textContent = v.crumb || '';
  $('#nav').querySelectorAll('.nav-item').forEach(n => n.classList.toggle('on', n.dataset.v === key));
}

async function loadView(key, silent) {
  stopWorkflowPolling();
  if (typeof stopBrainView === 'function') stopBrainView();
  localStorage.setItem('view', key);
  const data = await api('/api/view/' + key);
  $('#view').innerHTML = data.html;
  setViewMeta(key);
  bindView();
  if (!silent) { try { state = await api('/api/state'); bindChips(); } catch (e) {} }
}

/* ----------------------------- Consola / jobs ---------------------------- */
async function startJob(kind, params = {}) {
  try {
    const res = await api('/api/action', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ kind, ...params }),
    });
    openConsole(res.job_id);
    return res;
  } catch (e) { toast(e.message, true); return null; }
}

function openConsole(jobId) {
  if (liveEs) { liveEs.close(); liveEs = null; }
  $('#console').classList.add('open');
  document.body.classList.add('console-open');
  $('#console-title').textContent = 'Ejecutando...';
  $('#console-status').textContent = 'job ' + jobId;
  const dot = $('#console-dot');
  if (dot) { dot.style.background = 'var(--brand)'; dot.classList.add('running'); }
  $('#console-body').innerHTML = '';
  if (es) es.close();
  activeJob = jobId;
  es = new EventSource('/api/jobs/' + jobId + '/stream');
  es.addEventListener('line', ev => { const d = JSON.parse(ev.data); addLine(d.stream, d.ts, d.text, 'job'); });
  es.addEventListener('done', ev => {
    const d = JSON.parse(ev.data);
    es.close(); es = null;
    if (dot) dot.classList.remove('running');
    $('#console-title').textContent = d.status === 'success' ? 'Completado' : 'Error';
    $('#console-status').textContent = d.status;
    if (dot) dot.style.background = d.status === 'error' ? 'var(--err)' : 'var(--brand)';
    setTimeout(refresh, 350);
    setTimeout(openLiveLog, 900); // vuelve al registro en vivo
  });
}

function openLiveLog() {
  // Registro CENTRALIZADO en vivo (~/.atlasai/logs/*.log): la consola queda
  // abierta mostrando TODO lo que ocurre en Atlas (jobs, gateway, conexiones
  // MCP, errores, advertencias, procesos que ejecuta cada MCP).
  if (es) { es.close(); es = null; }
  if (liveEs) { liveEs.close(); liveEs = null; }
  $('#console').classList.add('open');
  document.body.classList.add('console-open');
  $('#console-title').textContent = 'Registro en vivo';
  $('#console-status').textContent = 'logs/*.log';
  const dot = $('#console-dot');
  if (dot) dot.style.background = 'var(--brand)';
  if (dot) dot.classList.remove('running');
  $('#console-body').innerHTML = '';
  liveEs = new EventSource('/api/logs/stream?lines=60');
  liveEs.addEventListener('line', ev => {
    const d = JSON.parse(ev.data);
    addLine(d.level || 'out', d.ts, d.text, d.src || '');
  });
  liveEs.onerror = () => { if (liveEs) liveEs.close(); liveEs = null; };
}
function addLine(level, ts, text, src) {
  const body = $('#console-body');
  const cls = ['sys','ok','warn','err','cmd','out','info','debug','mcp'].includes(level) ? level : 'out';
  const div = document.createElement('div');
  div.className = 'ln ' + cls;
  const lvl = (cls === 'out' || cls === 'cmd') ? '' : `<span class="lvl ${esc(cls)}">${esc(cls)}</span>`;
  const source = src ? `<span class="src">[${esc(src)}]</span>` : '';
  div.innerHTML = `<span class="ts">${esc(ts || '')}</span>${source}${lvl}${esc(text || '')}`;
  body.appendChild(div);
  body.scrollTop = body.scrollHeight;
}
function toggleConsole() {
  const c = $('#console');
  c.classList.toggle('open');
  document.body.classList.toggle('console-open', c.classList.contains('open'));
}

/* ----------------------------- Bind de la vista --------------------------- */
function bindView() {
  // Filtros en vivo por tabla (input[data-filter] -> selector de la tabla)
  $('#view').querySelectorAll('input[data-filter]').forEach(inp => {
    inp.addEventListener('input', debounce(() => applyFilter(inp), 150));
  });
  // Botones de edición: abren el modal con la plantilla data-edit-tpl de la vista
  $('#view').querySelectorAll('button[data-edit]').forEach(b => b.addEventListener('click', async () => {
    openEditModal(b.dataset.edit, b.dataset.editName);
  }));
  $('#view').querySelectorAll('form[data-kind]').forEach(f => f.addEventListener('submit', async e => {
    e.preventDefault();
    const kind = f.dataset.kind;
    const data = Object.fromEntries(new FormData(f));
    if (!data.name && data.path) {
      data.name = basename(data.path); // nombre derivado de la carpeta elegida
    }
    if (f.dataset.createWorkspace) {
      const parent = String(data.path || '').trim().replace(/[\\/]+$/, '');
      const name = String(data.name || '').trim();
      if (!parent) { toast('Elige la carpeta destino con "Elegir…"', true); return; }
      data.path = parent + '/' + name;
    }
    await startJob(kind, data);
    f.reset();
  }));
  $('#view').querySelectorAll('button[data-job]').forEach(b => b.addEventListener('click', async () => {
    await startJob(b.dataset.job, {
      name: b.dataset.name,
      workspace: b.dataset.workspace,
      platform: b.dataset.platform,
      active: b.dataset.active,
      path: b.dataset.path,
    });
  }));
  $('#view').querySelectorAll('[data-pick]').forEach(el => el.addEventListener('click', async () => {
    const target = $('#view').querySelector(el.dataset.pick);
    if (!target) return toast('destino no encontrado', true);
    const path = await openDirPicker();
    if (path) {
      target.value = path;
      setPickLabel(el, path);
    }
  }));
  // Selector de UN archivo (ruta absoluta real) hacia un input de texto —
  // p.ej. la vista LiDAR para elegir un .las/.laz. Todos los inputs con la
  // clase 'sync-path' dentro de la vista quedan sincronizados con la ruta
  // elegida (o tecleada a mano), incluso si viven dentro de <form> distintos.
  $('#view').querySelectorAll('input.sync-path').forEach(inp => inp.addEventListener('input', () => {
    syncPathInputs(inp.value);
  }));
  $('#view').querySelectorAll('[data-pick-file]').forEach(el => el.addEventListener('click', async () => {
    const target = $('#view').querySelector(el.dataset.pickFile);
    if (!target) return toast('destino no encontrado', true);
    const paths = await openFilePicker({
      title: el.dataset.pickLabel || 'Elegir archivo',
      filter: el.dataset.pickFilter || 'Todos los archivos|*.*',
      multiselect: false,
    });
    if (!paths || !paths.length) return;
    const path = String(paths[0]).replace(/\\/g, '/');
    target.value = path;
    syncPathInputs(path);
  }));
  $('#view').querySelectorAll('[data-pick-map]').forEach(el => el.addEventListener('click', async () => {
    const path = await openDirPicker();
    if (!path) return;
    setPickLabel(el, path);
    const name = basename(path) || 'workspace';
    await startJob('add-workspace', { name, path });
  }));
  // Cargar archivos de BD espacial (uno o varios) desde Windows
  $('#view').querySelectorAll('button[data-pick-dbs]').forEach(b => b.addEventListener('click', async () => {
    const paths = await openFilePicker({
      title: b.dataset.pickLabel || 'Elegir archivos de BD',
      filter: 'Bases de datos espaciales|*.sqlite;*.sqlite3;*.db;*.gpkg;*.gdb;*.spatialite|Todos los archivos|*.*',
      multiselect: true,
    });
    if (!paths || !paths.length) return;
    await startJob('add-spatial-dbs', { files: paths });
  }));
  // PostGIS: Explorar carpeta — detecta tipo (BD local / .pgpass / .ini)
  $('#view').querySelectorAll('button[data-pick-conn]').forEach(b => b.addEventListener('click', async () => {
    const paths = await openFilePicker({
      title: b.dataset.pickLabel || 'Explorar carpeta',
      filter: 'Archivos de conexión y BDs|*.pgpass;*.ini;*.conf;*.cfg;*.txt;*.sqlite;*.sqlite3;*.db;*.gpkg;*.gdb;*.spatialite|Todos los archivos|*.*',
      multiselect: true,
    });
    if (!paths || !paths.length) return;
    const dbRe = /\.(sqlite|sqlite3|db|gpkg|gdb|spatialite)$/i;
    const dbs = paths.filter(p => dbRe.test(p));
    if (dbs.length) await startJob('add-spatial-dbs', { files: dbs });
    for (const p of paths.filter(x => !dbRe.test(x))) {
      let d;
      try {
        d = await api('/api/parse-conn', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ path: p }),
        });
      } catch (e) { toast(e.message, true); continue; }
      if (d.error) { toast(d.error, true); continue; }
      fillPostgisForm(d.fields);
      toast('Conexión cargada de ' + basename(p) + ' — revisa y pulsa "Registrar conexión"');
    }
  }));
  $('#view').querySelectorAll('button[data-catalog]').forEach(b => b.addEventListener('click', async () => {
    try {
      const d = await api('/api/workspace/' + encodeURIComponent(b.dataset.catalog) + '/catalog');
      if (d.error) return toast(d.error, true);
      openModalCatalog(d);
    } catch (e) { toast(e.message, true); }
  }));
  $('#view').querySelectorAll('button[data-resume]').forEach(b => b.addEventListener('click', async () => {
    try {
      const d = await api('/api/project/' + encodeURIComponent(b.dataset.resume) + '/resume');
      if (!d.markdown) return toast('sin mapa .atlas/ATLAS.md', true);
      openModalMd('Proyecto · ' + d.name, d.markdown);
    } catch (e) { toast(e.message, true); }
  }));
  $('#view').querySelectorAll('button[data-open]').forEach(b => b.addEventListener('click', async () => {
    await openFile(b.dataset.path);
  }));
  // Panel LiDAR: elegir una nube del workspace y subir nuevas (.las/.laz) al workspace elegido.
  $('#view').querySelectorAll('button[data-lidar-use]').forEach(b => b.addEventListener('click', () => {
    syncPathInputs(b.dataset.lidarUse);
    toast('Nube seleccionada: ' + basename(b.dataset.lidarUse));
  }));
  const lidarUpBtn = $('#lidar-upload-btn'), lidarUpInput = $('#lidar-upload-input');
  if (lidarUpBtn && lidarUpInput) {
    lidarUpBtn.addEventListener('click', () => lidarUpInput.click());
    lidarUpInput.addEventListener('change', async () => {
      const files = Array.from(lidarUpInput.files || []);
      if (files.length) await uploadFiles(files.map(f => ({ file: f, rel: f.name })));
      lidarUpInput.value = '';
    });
  }
  $('#view').querySelectorAll('button[data-report-job]').forEach(b => b.addEventListener('click', async () => {
    b.disabled = true;
    const label = b.textContent;
    b.textContent = 'Generando…';
    try {
      const d = await api('/api/reports/job', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ job_id: b.dataset.reportJob, formato: b.dataset.formato || 'pdf' }),
      });
      if (d.error) throw new Error(d.error);
      toast('Reporte generado: ' + d.filename);
      window.open('/api/reports/' + encodeURIComponent(d.filename) + '?inline=1', '_blank');
      await refresh();
    } catch (e) { toast(e.message, true); b.disabled = false; b.textContent = label; }
  }));
  $('#view').querySelectorAll('button[data-reveal]').forEach(b => b.addEventListener('click', async () => {
    await openFile(b.dataset.path, 'explorer');
  }));
  $('#view').querySelectorAll('button[data-graph-open]').forEach(b => b.addEventListener('click', () => {
    window.open('/api/graph', '_blank');
  }));
  // Drag & drop zone de la vista Archivos (subida real de archivos/carpetas)
  const dz = $('#view').querySelector('#dropzone');
  if (dz) initDropzone(dz);
  const sbox = $('#view').querySelector('#files-search');
  if (sbox) {
    sbox.addEventListener('input', debounce(() => searchFiles(), 250));
    const wsel = $('#view').querySelector('#files-workspace');
    if (wsel) wsel.addEventListener('change', () => searchFiles());
  }
  bindFileActions();
  if ($('#view').querySelector('#workflow-diagram')) startWorkflowPolling();
  if ($('#view').querySelector('#brain-3d')) { bindBrainControls(); startBrainView(); }
  const lidarApplyBtn = $('#view').querySelector('#lidar-apply-checks');
  if (lidarApplyBtn) lidarApplyBtn.addEventListener('click', () => applyLidarCheckboxFilter());
}

/* ----------------------------- LiDAR: previsualización + filtro por clase - */
// Paleta fija razonable por clase ASPRS (clase 2 = suelo -> verde, clase 1 =
// sin clasificar -> gris); cualquier otra clase que aparezca (no prevista)
// recibe un color determinista por hash, para que nunca falte color.
const LIDAR_CLASS_COLORS = {
  0: '#9aa4b2', 1: '#9aa4b2', 2: '#4be277', 3: '#8bd17c', 4: '#4f9d5d',
  5: '#2f6b3a', 6: '#ffba61', 7: '#ffb4ab', 9: '#89ceff', 17: '#c792ea', 18: '#ff6b6b',
};
function lidarClassColor(cls) {
  const n = Number(cls);
  if (LIDAR_CLASS_COLORS[n]) return LIDAR_CLASS_COLORS[n];
  let h = 0;
  const s = String(cls);
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0;
  return 'hsl(' + (h % 360) + ',65%,55%)';
}

async function loadLidarPreview(path) {
  const canvas = $('#view').querySelector('#lidar-preview-canvas');
  if (!canvas || !path) return;
  const empty = $('#view').querySelector('#lidar-preview-empty');
  const checksBox = $('#view').querySelector('#lidar-class-checks');
  const applyBtn = $('#view').querySelector('#lidar-apply-checks');
  if (empty) { empty.hidden = false; empty.textContent = 'Cargando previsualización…'; }
  canvas.hidden = true;
  if (applyBtn) applyBtn.disabled = true;
  try {
    const d = await api('/api/lidar/preview', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path }),
    });
    lidarPreviewData = d;
    if (empty) empty.hidden = true;
    canvas.hidden = false;
    renderLidarCheckboxes(d.classification_counts);
    drawLidarPreview(canvas, d.points, lidarCheckedClasses());
    if (applyBtn) applyBtn.disabled = false;
    toast('Previsualización LiDAR: ' + d.sample_size + '/' + d.total_points + ' puntos' +
      (d.sampled ? ' (submuestreado)' : ''));
  } catch (e) {
    lidarPreviewData = null;
    canvas.hidden = true;
    if (empty) { empty.hidden = false; empty.textContent = 'No se pudo previsualizar: ' + e.message; }
    if (checksBox) checksBox.innerHTML = '';
    toast(e.message, true);
  }
}

function renderLidarCheckboxes(counts) {
  const box = $('#view').querySelector('#lidar-class-checks');
  if (!box) return;
  const entries = Object.entries(counts || {}).sort((a, b) => Number(a[0]) - Number(b[0]));
  box.innerHTML = entries.map(([cls, n]) => `
    <label class="lidar-class-chip">
      <input type="checkbox" value="${esc(cls)}" checked data-lidar-class-check>
      <i class="sw" style="background:${lidarClassColor(cls)}"></i>
      <span>clase ${esc(cls)} · ${Number(n).toLocaleString()} pts</span>
    </label>`).join('');
  box.querySelectorAll('[data-lidar-class-check]').forEach(cb => cb.addEventListener('change', () => {
    const canvas = $('#view').querySelector('#lidar-preview-canvas');
    if (canvas && lidarPreviewData) drawLidarPreview(canvas, lidarPreviewData.points, lidarCheckedClasses());
  }));
}

function lidarCheckedClasses() {
  const boxes = $('#view').querySelectorAll('[data-lidar-class-check]:checked');
  return new Set(Array.from(boxes).map(cb => Number(cb.value)));
}

function drawLidarPreview(canvas, points, checkedSet) {
  const ctx = canvas.getContext('2d');
  const w = canvas.width, h = canvas.height;
  ctx.fillStyle = '#0b1326';
  ctx.fillRect(0, 0, w, h);
  if (!points || !points.length) return;
  const pad = 8;
  for (const pt of points) {
    const cls = pt[2];
    if (checkedSet && checkedSet.size && !checkedSet.has(cls)) continue;
    const px = pad + pt[0] * (w - 2 * pad);
    const py = h - pad - pt[1] * (h - 2 * pad); // Y invertido: origen abajo-izquierda (convención SIG)
    ctx.fillStyle = lidarClassColor(cls);
    ctx.fillRect(px, py, 1.6, 1.6);
  }
}

async function applyLidarCheckboxFilter() {
  const pathInput = $('#view').querySelector('#lidar-path');
  const path = pathInput ? pathInput.value.trim() : '';
  if (!path) return toast('Elige un archivo .las/.laz primero', true);
  const checked = Array.from($('#view').querySelectorAll('[data-lidar-class-check]:checked')).map(cb => cb.value);
  if (!checked.length) return toast('Marca al menos una clase para conservar', true);
  const outputInput = $('#view').querySelector('#lidar-filter-output');
  const params = { path, keep_classifications: checked.join(',') };
  const out = outputInput ? outputInput.value.trim() : '';
  if (out) params.output_path = out;
  await startJob('lidar-filter-points', params);
}

/* ----------------------------- Búsqueda / apertura ------------------------ */
function applyFilter(inp) {
  const table = $('#view').querySelector(inp.dataset.filter);
  if (!table) return;
  const q = inp.value.trim().toLowerCase();
  table.querySelectorAll('tr').forEach((tr, i) => {
    if (i === 0) return; // cabecera
    tr.style.display = (!q || tr.textContent.toLowerCase().includes(q)) ? '' : 'none';
  });
}

/* ----------------------------- Edición (modal) ---------------------------- */
function openEditModal(kind, name) {
  const tpl = $('#view').querySelector('template[data-edit-tpl="' + kind + '"]');
  if (!tpl) return toast('Sin plantilla de edición para ' + kind, true);
  const node = tpl.content.cloneNode(true);
  const form = node.querySelector('form');
  if (form) form.dataset.name = name || '';
  // Pre-rellena el nombre actual
  form.querySelectorAll('[data-edit-field="new_name"]').forEach(el => { el.value = name || ''; });
  // Pre-rellena el resto de campos según el item en state
  const item = findEditItem(kind, name);
  if (item) {
    form.querySelectorAll('[data-edit-field]').forEach(el => {
      const key = el.dataset.editField;
      if (key === 'new_name') return;
      const v = item[key];
      if (v != null) {
        if (el.tagName === 'SELECT') {
          const opt = el.querySelector('option[value="' + String(v) + '"]');
          if (opt) el.value = String(v);
        } else {
          el.value = String(v);
        }
      }
    });
  }
  const html = '<h3>Editar ' + esc(name) + '</h3>' + node.firstElementChild.outerHTML;
  openModal(html);
  $('#modal').querySelector('form').addEventListener('submit', async e => {
    e.preventDefault();
    const kind = e.target.dataset.kind;
    const data = Object.fromEntries(new FormData(e.target));
    await startJob(kind, data);
    closeModal();
  });
}

function findEditItem(kind, name) {
  const map = {
    'edit-workspace': 'workspaces',
    'edit-mcp': 'mcps',
    'edit-skill': 'skills',
    'edit-spatial-db': 'spatial_dbs',
    'edit-postgis': 'postgis_conns',
    'edit-project': 'projects',
  };
  const arr = state[map[kind]] || [];
  return arr.find(x => String(x.name) === String(name));
}

async function searchFiles() {
  const q = $('#files-search').value.trim();
  const ws = ($('#files-workspace') || {}).value || '';
  const el = $('#files-results');
  if (!q && !ws) { el.innerHTML = '<div class="empty">Escribe un término o elige un workspace para buscar.</div>'; return; }
  const d = await api('/api/search?q=' + encodeURIComponent(q) + '&workspace=' + encodeURIComponent(ws));
  if (d.error) { el.innerHTML = '<div class="empty">' + esc(d.error) + '</div>'; return; }
  if (!d.files.length) { el.innerHTML = '<div class="empty">Sin resultados.</div>'; return; }
  el.innerHTML = `<table><tr><th>Archivo</th><th>Tamaño</th><th>Workspace</th><th>Acciones</th></tr>` +
    d.files.map(f => `<tr>
      <td><code>${esc(f.path)}</code></td><td>${fmtBytes(f.size)}</td>
      <td>${esc(f.workspace || '-')}</td>
      <td><div class="row-actions">
        <button class="ghost sm" data-open="${esc(f.abs_path)}">Abrir</button>
        <button class="ghost sm" data-reveal="${esc(f.abs_path)}">En Explorador</button>
        <button class="ghost sm" data-rename-file="${esc(f.abs_path)}">Renombrar</button>
        <button class="danger sm" data-delete-file="${esc(f.abs_path)}">Eliminar</button>
      </div></td></tr>`).join('') + '</table>';
  bindView();
}

/* ----------------------------- Acciones de archivos ----------------------- */
function bindFileActions() {
  $('#view').querySelectorAll('button[data-rename-file]').forEach(b => b.addEventListener('click', () => {
    const path = b.dataset.renameFile;
    const base = basename(path);
    openModal(
      '<h3>Renombrar archivo</h3>' +
      '<form id="file-rename-form">' +
      '<input type="hidden" name="path" value="' + esc(path) + '">' +
      '<input name="new_name" value="' + esc(base) + '" placeholder="nuevo nombre" required>' +
      '<button class="primary">Renombrar</button></form>'
    );
    $('#file-rename-form').addEventListener('submit', async e => {
      e.preventDefault();
      const data = Object.fromEntries(new FormData(e.target));
      closeModal();
      await startJob('rename-file', data);
    });
  }));
  $('#view').querySelectorAll('button[data-delete-file]').forEach(b => b.addEventListener('click', () => {
    const path = b.dataset.deleteFile;
    openModal(
      '<h3>Eliminar archivo</h3>' +
      '<p class="sub">Se moverá a la papelera de Atlas (~/.atlasai/trash).</p>' +
      '<form id="file-delete-form">' +
      '<input type="hidden" name="path" value="' + esc(path) + '">' +
      '<button class="danger">Mover a la papelera</button></form>'
    );
    $('#file-delete-form').addEventListener('submit', async e => {
      e.preventDefault();
      const data = Object.fromEntries(new FormData(e.target));
      closeModal();
      await startJob('delete-file', data);
    });
  }));
}

async function openFile(path, mode) {
  try {
    const d = await api('/api/open', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path, mode: mode || 'open' }),
    });
    if (d.error) return toast(d.error, true);
    toast(d.message || 'abierto');
  } catch (e) { toast(e.message, true); }
}

/* ----------------------------- Drag & drop ------------------------------- */
function initDropzone(dz) {
  ['dragenter','dragover'].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.add('drag'); }));
  ['dragleave','drop'].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.remove('drag'); }));
  dz.addEventListener('drop', async e => {
    const items = Array.from(e.dataTransfer?.items || []);
    const files = [];
    const walk = async entry => {
      if (entry.isFile) {
        const file = await new Promise((res, rej) => entry.file(res, rej));
        const rel = file.webkitRelativePath || file.name;
        files.push({ file, rel });
      } else if (entry.isDirectory) {
        const reader = entry.createReader();
        let done = false;
        while (!done) {
          const batch = await new Promise((res) => reader.readEntries(res));
          if (!batch.length) { done = true; break; }
          await Promise.all(batch.map(walk));
        }
      }
    };
    for (const it of items) {
      const entry = it.webkitGetAsEntry ? it.webkitGetAsEntry() : null;
      if (entry) await walk(entry);
    }
    if (!files.length) { toast('No se pudieron leer los archivos', true); return; }
    await uploadFiles(files);
  });
  dz.addEventListener('click', e => {
    // Dos modos de selección: archivos sueltos o una carpeta completa.
    if (e.target.closest && e.target.closest('#pick-folder-btn')) {
      e.stopPropagation();
      if (folderInput) folderInput.click();
      return;
    }
    if (e.target.closest && e.target.closest('#pick-files-btn')) {
      e.stopPropagation();
      if (filesInput) filesInput.click();
      return;
    }
    if (filesInput) filesInput.click(); // clic neutro → archivos
  });
  const container = dz.parentElement;
  const filesInput = container.querySelector('#pick-files-input');
  const folderInput = container.querySelector('#pick-folder-input');
  const bindSel = (inp, rel) => {
    if (!inp) return;
    inp.addEventListener('change', async () => {
      const files = Array.from(inp.files).map(f => ({ file: f, rel: rel(f) }));
      inp.value = '';
      await uploadFiles(files);
    });
  };
  bindSel(filesInput, f => f.name);
  bindSel(folderInput, f => f.webkitRelativePath || f.name);
}

async function uploadFiles(items) {
  const bar = $('#upload-bar'), body = $('#upload-body');
  if (bar) bar.classList.remove('hidden');
  const sel = $('#drop-workspace');
  const workspace = sel ? sel.value : '';
  if (!workspace) { toast('Primero elige un workspace destino', true); return; }
  const fd = new FormData();
  fd.append('workspace', workspace);
  const rels = [];
  items.filter(x => x.rel).forEach(x => {
    fd.append('files', x.file);
    rels.push(x.rel.replace(/\\/g, '/'));
  });
  fd.append('rels', JSON.stringify(rels));
  try {
    if (body) body.innerHTML = '<span class="sub">Subiendo ' + rels.length + ' archivo(s)…</span>';
    const d = await api('/api/upload', { method: 'POST', body: fd });
    if (d.error) throw new Error(d.error);
    const ing = d.ingested || [];
    const okIng = ing.filter(r => r.ok), badIng = ing.filter(r => !r.ok);
    let html = '<span class="sub">' + esc('Subidos ' + d.saved + ' archivo(s) a ' + d.workspace) + '</span>';
    if (ing.length) {
      html += '<div style="margin-top:8px">' + okIng.map(r =>
        '<div class="sub">📄 ' + esc(r.file) + ' → <b>' + esc(r.destino === 'skill' ? 'skill' : 'Docs del cerebro') +
        '</b>' + (r.clasificado_auto ? ' (clasificado automáticamente)' : '') + '</div>').join('') +
        badIng.map(r => '<div class="sub" style="color:#dc2626">✗ ' + esc(r.file) + ': ' + esc(r.error) + '</div>').join('') + '</div>';
    }
    if (body) body.innerHTML = html;
    toast('Subidos ' + d.saved + ' archivo(s) a "' + d.workspace + '"' + (okIng.length ? ' · ' + okIng.length + ' documento(s) convertido(s) a .md' : ''));
    window.setTimeout(async () => { if (body && !ing.length) body.innerHTML = ''; await refresh(); }, ing.length ? 6000 : 900);
  } catch (e) {
    if (body) body.innerHTML = '';
    toast(e.message, true);
  }
}

/* ----------------------------- Estado / chips ---------------------------- */
async function refresh() {
  try { state = await api('/api/state'); await loadView(localStorage.getItem('view') || 'dashboard', 'silent'); }
  catch (e) { toast('No se pudo refrescar estado', true); }
}
function bindChips() {
  const el = $('#chips'); if (!el) return;
  const g = state.graphify || {}, s = state.system || {}, ext = state.external_notes || [];
  el.innerHTML =
    `<span class="chip ${s.uv ? 'ok' : 'no'}">uv ${s.uv ? 'ok' : 'no'}</span>` +
    `<span class="chip ${g.available ? 'ok' : 'no'}">graphify ${g.available ? 'ok' : 'no'}</span>` +
    `<span class="chip ${s.git ? 'ok' : 'no'}">git ${s.git ? 'ok' : 'no'}</span>` +
    `<span class="chip ${ext.length ? 'ok' : 'no'}">notas externas ${ext.length || 'no'}</span>`;
}

/* ----------------------------- Modal ------------------------------------- */
function openModal(inner) {
  $('#modal-body').innerHTML = inner;
  $('#modal').classList.add('open');
}
function closeModal() {
  $('#modal').classList.remove('open');
}
function openModalMd(title, md) {
  openModal('<h3>' + esc(title) + '</h3><pre class="md">' + esc(md) + '</pre>');
}
function openModalCatalog(d) {
  if (!d.catalog) return toast('sin catálogo', true);
  let html = '<h3>Catálogo · ' + esc(d.workspace) + '</h3>';
  for (const [cat, info] of Object.entries(d.catalog)) {
    html += '<h4 style="margin:12px 0 6px;color:var(--brand2)">' + esc(cat) + ' (' + info.total + ')</h4>';
    if (!info.files.length) { html += '<p class="sub">vacío</p>'; continue; }
    html += '<table><tr><th>Archivo</th><th>Bytes</th></tr>' +
      info.files.map(f => '<tr><td><code>' + esc(f.path) + '</code></td><td>' + f.size + '</td></tr>').join('') + '</table>';
  }
  openModal(html);
}

/* ----------------------------- Selector de carpetas ---------------------- */
async function openFilePicker(opts = {}) {
  // Diálogo NATIVO de archivos de Windows abierto por el backend (/api/pick-files),
  // con multiselección y filtro por extensión. Devuelve rutas absolutas o null.
  let r = {};
  try {
    r = await api('/api/pick-files', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        title: opts.title || 'Elegir archivos',
        filter: opts.filter || 'Todos los archivos|*.*',
        multiselect: opts.multiselect !== false,
      }),
    });
  } catch (e) { r = { error: e.message }; }
  if (r.paths) return r.paths;
  if (r.error === 'unsupported') { toast('El selector de archivos solo está disponible en Windows', true); return null; }
  if (r.error) { toast(r.error, true); return null; }
  return null;
}

function fillPostgisForm(f) {
  const set = (name, val) => {
    const el = $('#view').querySelector('[name="' + name + '"]');
    if (el && val) el.value = val;
  };
  set('name', '');
  set('dbname', f.dbname);
  set('host', f.host);
  set('port', f.port);
  set('user', f.user);
  set('password', f.password);
}

async function openDirPicker() {
  // Diálogo NATIVO de Windows abierto por el backend (/api/pick-dir): el mismo
  // tipo de ventana que usa el dropzone de Archivos, pero devolviendo la ruta
  // absoluta real. El navegador (input file) nunca entrega rutas del sistema.
  let r = {};
  try {
    r = await api('/api/pick-dir', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title: 'Elegir carpeta' }),
    });
  } catch (e) { r = { error: e.message }; }
  if (r.path) return String(r.path).replace(/\\/g, '/');
  if (!r.error && r.cancelled) return null;
  return pickDirBrowser(); // macOS/Linux o si el diálogo nativo no responde
}

function pickDirBrowser() {
  const body = $('#modal-body');
  let current = '';
  let resolvePick = null;
  const done = value => { closeModal(); if (resolvePick) resolvePick(value); resolvePick = null; };

  const load = async path => {
    const q = path ? ('?path=' + encodeURIComponent(path)) : '';
    let d;
    try { d = await api('/api/dirs' + q); }
    catch (e) { toast(e.message, true); return; }
    if (d.error) { toast(d.error, true); return; }
    current = d.path;
    const title = d.quick ? 'Este equipo' : 'Elegir carpeta';
    const crumb = d.quick ? 'Acceso rápido · Documentos, Descargas, Escritorio…' : esc(current);
    const up = d.parent && d.parent !== d.path
      ? '<button class="dir-item" data-p="' + esc(d.parent) + '">↑ subir</button>' : '';
    const items = (d.dirs || []).map(x =>
      '<button class="dir-item" data-p="' + esc(x.path) + '">📁 ' + esc(x.name) + '</button>').join('');
    const newRow = '<div class="dir-new"><input id="dir-new-name" placeholder="nueva carpeta aquí…" autocomplete="off">' +
      '<button class="ghost sm" id="dir-create">Crear</button></div>';
    openModal(
      '<h3>' + title + '</h3>' +
      '<div class="dir-crumb">' + crumb + '</div>' +
      '<div class="dir-list">' + up + items +
      ((d.dirs && d.dirs.length) ? '' : '<div class="empty">Sin subcarpetas.</div>') + '</div>' +
      newRow +
      '<div style="display:flex;gap:8px;justify-content:flex-end;margin-top:12px">' +
      '<button class="ghost sm" id="dir-cancel">Cancelar</button>' +
      '<button class="primary sm" id="dir-here">Usar esta carpeta</button></div>');

    $('#dir-create').addEventListener('click', async () => {
      const name = $('#dir-new-name').value.trim();
      if (!name) { toast('escribe un nombre de carpeta', true); return; }
      try {
        const r = await api('/api/dirs/mkdir', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ path: current, name }),
        });
        if (r.error) return toast(r.error, true);
        load(current);
      } catch (e) { toast(e.message, true); }
    });
    $('#dir-new-name').addEventListener('keydown', e => {
      if (e.key === 'Enter') $('#dir-create').click();
    });
    $('#dir-here').addEventListener('click', () => done(current));
    $('#dir-cancel').addEventListener('click', () => done(null));
    body.querySelectorAll('.dir-item').forEach(b => b.addEventListener('click', () => load(b.dataset.p)));
  };

  return new Promise(resolve => { resolvePick = resolve; load(''); });
}

/* ----------------------------- Bootstrap --------------------------------- */
document.addEventListener('DOMContentLoaded', async () => {
  await buildNav();
  const saved = localStorage.getItem('view') || 'dashboard';
  await loadView(saved, 'silent');
  state = await api('/api/state');
  bindChips();
  openLiveLog(); // consola abierta con el registro en vivo desde el inicio
  initGlobalSearch();
  startTelemetry();
});

/* ----------------------------- Telemetría -------------------------------- */
async function startTelemetry() {
  // Refresco del topbar: CPU / MEM desde /api/telemetry (sin psutil: stdlib).
  // Los pills de telemetría tienen la estructura <i class="dot"></i><span class="txt">…</span>;
  // el setter actualiza solo el .txt para no borrar el dot "live".
  const set = (id, v) => { const el = $(id); if (!el) return; const t = el.querySelector('.txt'); (t || el).textContent = v; };
  const tick = async () => {
    const t0 = performance.now();
    let d = {};
    try { d = await api('/api/telemetry'); } catch (e) { /* topbar opcional */ }
    const lat = Math.round(performance.now() - t0);
    set('#tel-cpu', 'CPU: ' + (d.cpu != null ? d.cpu + '%' : '--'));
    set('#tel-mem', 'MEM: ' + (d.mem_used != null ? (d.mem_total != null
      ? d.mem_used + ' / ' + d.mem_total + ' GB' : d.mem_used + ' GB') : '--'));
    const latEl = $('#tel-lat');
    set('#tel-lat', 'LAT: ' + lat + ' ms');
    if (latEl) latEl.className = 'tel ' + (lat < 120 ? 'ok' : lat < 400 ? 'warn' : 'err');
  };
  tick();
  setInterval(tick, 5000);
}

/* ----------------------------- Búsqueda global --------------------------- */
function initGlobalSearch() {
  const input = $('#global-search');
  const drop = $('#search-drop');
  if (!input || !drop) return;

  const search = debounce(async () => {
    const q = input.value.trim();
    if (!q) { drop.hidden = true; drop.innerHTML = ''; return; }
    let html = '<div class="s-empty">Buscando…</div>';
    drop.innerHTML = html; drop.hidden = false;
    try {
      const d = await api('/api/search?q=' + encodeURIComponent(q));
      const files = (d.files || []).slice(0, 12);
      if (!files.length) { html = '<div class="s-empty">Sin resultados.</div>'; }
      else {
        html = files.map(f =>
          `<button class="s-item" data-open="${esc(f.abs_path)}"><span class="i">${fmtBytes(f.size)}</span>${esc(f.path)}</button>`
        ).join('');
      }
    } catch (e) { html = '<div class="s-empty">' + esc(e.message) + '</div>'; }
    drop.innerHTML = html; drop.hidden = false;
    drop.querySelectorAll('.s-item').forEach(b => b.addEventListener('click', async () => {
      await openFile(b.dataset.open);
      drop.hidden = true; input.value = '';
    }));
  }, 250);

  input.addEventListener('input', search);
  input.addEventListener('keydown', e => {
    if (e.key === 'Enter') { loadView('files'); drop.hidden = true; }
  });
  document.addEventListener('click', e => {
    if (!e.target.closest('.search-wrap')) { drop.hidden = true; }
  });
}

$('#refresh').addEventListener('click', async () => { await refresh(); toast('Estado actualizado'); });
$('#log-btn').addEventListener('click', () => openLiveLog());
$('#console-close').addEventListener('click', () => {
  $('#console').classList.remove('open');
  document.body.classList.remove('console-open');
  if (liveEs) { liveEs.close(); liveEs = null; }
});
$('#modal-close').addEventListener('click', () => $('#modal').classList.remove('open'));
$('#modal').addEventListener('click', e => { if (e.target === $('#modal')) $('#modal').classList.remove('open'); });

/* ----------------------------- Workflow en vivo --------------------------- */
// Vista "Workflow" (F1): diagrama LLM -> Gateway -> backends MCP alimentado por
// polling de /api/gateway/activity, que lee el JSONL de eventos del gateway (el
// gateway corre en otro proceso; ver core/activity_store.py). Muestra llamadas
// EN EJECUCIÓN (pulso + punto viajando + herramienta y tiempo), actividad
// reciente y jobs con sus pasos. El timer se para al salir de la vista.
let workflowTimer = null;

function stopWorkflowPolling() {
  if (workflowTimer) { clearInterval(workflowTimer); workflowTimer = null; }
}

function startWorkflowPolling() {
  stopWorkflowPolling();
  const LOCAL = '__local__';
  const label = (n) => (n === LOCAL ? 'gateway·local' : n);

  const recentServers = (activity) => {
    const now = Date.now();
    const recent = { ok: new Set(), fail: new Set() };
    for (const a of activity) {
      const t = Date.parse(a.ts.replace(' ', 'T'));
      if (isNaN(t) || now - t > 6000) continue;
      recent[a.state === 'ok' ? 'ok' : 'fail'].add(a.server);
    }
    return recent;
  };

  const renderDiagram = (d) => {
    const box = $('#view').querySelector('#workflow-diagram');
    if (!box) { stopWorkflowPolling(); return; }
    const names = Object.keys(d.backends).sort();
    if (!names.length) { box.innerHTML = ''; return; }
    const recent = recentServers(d.activity);
    const running = {};
    for (const r of (d.running || [])) (running[r.server] = running[r.server] || []).push(r);

    const W = Math.max(600, names.length * 140), H = 250;
    const gx = W / 2, gy = 78, ny = 190;
    const step = W / (names.length + 1);
    const busy = Object.keys(running).length > 0;
    let svg = `<svg viewBox="0 0 ${W} ${H}" width="100%" style="max-width:${W}px;display:block;margin:0 auto" xmlns="http://www.w3.org/2000/svg">`;
    svg += `<line x1="${gx}" y1="20" x2="${gx}" y2="${gy - 22}" stroke="var(--accent,#2c6e49)" stroke-width="2"${busy ? ' class="wf-flow"' : ''}/>`;
    svg += `<text x="${gx}" y="13" text-anchor="middle" font-size="11" fill="currentColor">LLM</text>`;
    svg += `<circle cx="${gx}" cy="${gy}" r="22" fill="var(--card,#fff)" stroke="var(--accent,#2c6e49)" stroke-width="2.5"/>`;
    if (busy) svg += `<circle cx="${gx}" cy="${gy}" r="22" fill="none" stroke="var(--accent,#2c6e49)" stroke-width="2"><animate attributeName="r" from="22" to="34" dur="1.4s" repeatCount="indefinite"/><animate attributeName="opacity" from=".7" to="0" dur="1.4s" repeatCount="indefinite"/></circle>`;
    svg += `<text x="${gx}" y="${gy + 4}" text-anchor="middle" font-size="10" fill="currentColor">Gateway</text>`;

    names.forEach((name, i) => {
      const x = step * (i + 1);
      const info = d.backends[name];
      const up = info.status === 'up';
      const run = running[name];
      const isOk = recent.ok.has(name), isFail = recent.fail.has(name);
      const color = !up ? '#dc2626' : (run ? '#f59e0b' : (isFail ? '#dc2626' : '#16a34a'));
      const edge = run ? '#f59e0b' : (isFail ? '#dc2626' : (isOk ? '#16a34a' : '#9ca3af'));
      const lineCls = run ? ' class="wf-flow"' : ((isOk || isFail) ? ' class="wf-pulse"' : '');
      const path = `M${gx},${gy + 22} L${x},${ny - 20}`;
      svg += `<path d="${path}" fill="none" stroke="${edge}" stroke-width="${run ? 3 : 1.6}"${lineCls}/>`;
      if (run) {
        svg += `<circle r="4.5" fill="#f59e0b"><animateMotion dur="1.1s" repeatCount="indefinite" path="${path}"/></circle>`;
        svg += `<circle cx="${x}" cy="${ny}" r="20" fill="none" stroke="#f59e0b" stroke-width="2"><animate attributeName="r" from="20" to="32" dur="1.2s" repeatCount="indefinite"/><animate attributeName="opacity" from=".8" to="0" dur="1.2s" repeatCount="indefinite"/></circle>`;
      }
      svg += `<circle cx="${x}" cy="${ny}" r="20" fill="var(--card,#fff)" stroke="${color}" stroke-width="2.5"/>`;
      svg += `<text x="${x}" y="${ny + 4}" text-anchor="middle" font-size="10" fill="currentColor">${info.tools || (name === LOCAL ? 'λ' : 0)}</text>`;
      svg += `<text x="${x}" y="${ny + 36}" text-anchor="middle" font-size="10.5" font-weight="600" fill="currentColor">${esc(label(name))}</text>`;
      if (run) {
        const r0 = run[0];
        svg += `<text x="${x}" y="${ny + 49}" text-anchor="middle" font-size="9.5" fill="#b45309">${esc(r0.tool)}${run.length > 1 ? ' +' + (run.length - 1) : ''} · ${Math.round(r0.elapsed_s)}s</text>`;
      } else if (!up) {
        svg += `<text x="${x}" y="${ny + 49}" text-anchor="middle" font-size="9.5" fill="#dc2626">caído</text>`;
      }
    });
    svg += `</svg>`;
    box.innerHTML = svg;
  };

  const renderRunning = (d) => {
    const el = $('#view').querySelector('#workflow-running');
    if (!el) return;
    const rows = d.running || [];
    if (!rows.length) { el.innerHTML = '<p class="empty">Nada en ejecución ahora.</p>'; return; }
    el.innerHTML = rows.map(r =>
      `<div class="wf-run"><span class="wf-dot"></span><b>${esc(r.tool)}</b> ` +
      `<span class="sub">en ${esc(label(r.server))} · ${Math.round(r.elapsed_s)}s` +
      `${(r.arg_keys || []).length ? ' · args: ' + esc(r.arg_keys.join(', ')) : ''}</span></div>`
    ).join('');
  };

  const renderJobs = (d) => {
    const el = $('#view').querySelector('#workflow-jobs');
    if (!el) return;
    const jobs = d.jobs || [];
    if (!jobs.length) { el.innerHTML = '<p class="empty">Sin jobs todavía (validar scripts, generar reportes...).</p>'; return; }
    el.innerHTML = jobs.map(j => {
      const steps = (j.steps || []).map(s =>
        `<span class="wf-step wf-${esc(s.status)}" title="${esc(s.detail || '')}">${esc(s.name)}</span>`
      ).join('<span class="wf-arrow">›</span>');
      const dur = j.duration_s != null ? ` · ${j.duration_s}s` : '';
      return `<div class="wf-job"><div><b>${esc(j.name)}</b> <span class="wf-badge wf-${esc(j.status)}">${esc(j.status)}</span>` +
        `<span class="sub"> ${esc(j.started_at || '')}${dur}</span></div>` +
        `<div class="wf-steps">${steps || '<span class="sub">sin pasos</span>'}</div>` +
        `${j.error ? `<div class="sub" style="color:#dc2626">${esc(j.error)}</div>` : ''}</div>`;
    }).join('');
  };

  const renderActivity = (d) => {
    const el = $('#view').querySelector('#workflow-activity');
    if (!el) return;
    if (!d.activity.length) { el.innerHTML = '<p class="empty">Sin llamadas registradas todavía.</p>'; return; }
    const rows = d.activity.map(a => {
      const mark = a.state === 'ok' ? '✓' : (a.state === 'circuito abierto' ? '⛔' : '✗');
      return `<tr><td>${esc(a.ts)}</td><td>${esc(a.tool)}</td><td>${esc(label(a.server))}</td>` +
        `<td>${mark} ${esc(a.state)}</td><td>${Math.round(a.duration_ms)} ms</td></tr>`;
    }).join('');
    el.innerHTML = `<table><thead><tr><th>Hora</th><th>Tool</th><th>Backend</th><th>Estado</th><th>Latencia</th></tr></thead><tbody>${rows}</tbody></table>`;
  };

  const tick = async () => {
    let d;
    try { d = await api('/api/gateway/activity'); } catch (e) { return; }
    renderDiagram(d);
    renderRunning(d);
    renderJobs(d);
    renderActivity(d);
  };
  tick();
  workflowTimer = setInterval(tick, 1500);
}