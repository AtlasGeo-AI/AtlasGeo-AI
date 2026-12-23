/* ============================================================================
 * AtlasGeo AI WebUI — app.js
 * Núcleo de la SPA: navegación por vistas (fragmentos servidos por
 * /api/view/{key}), jobs con consola SSE, drag&drop y búsqueda de archivos.
 * Sin framework: vanilla JS + Fetch + EventSource, fácil de escalar.
 * ========================================================================== */
'use strict';

const $ = s => document.querySelector(s);

let state = {};
let views = [];            // [{key,label,icon,title,crumb}] de /api/views
let activeJob = null, es = null, liveEs = null;

/* Token de sesion: el servidor lo inyecta en <meta name="atlasgeo-token"> y exige la cabecera X-AtlasGeo-Token en toda
 * peticion que cambia estado (POST/DELETE...). Se envuelve fetch UNA vez para cubrir api() y los fetch directos. */
(function () {
  try {
    const meta = document.querySelector('meta[name="atlasgeo-token"]');
    const token = meta ? String(meta.content || '') : '';
    const orig = window.fetch.bind(window);
    window.fetch = function (input, init) {
      try {
        const isReq = typeof Request !== 'undefined' && input instanceof Request;
        const method = String((init && init.method) || (isReq ? input.method : '') || 'GET').toUpperCase();
        const url = new URL(isReq ? input.url : String(input), location.href);
        if (token && !['GET', 'HEAD', 'OPTIONS'].includes(method) && url.origin === location.origin) {
          const h = new Headers((init && init.headers) || (isReq ? input.headers : undefined));
          h.set('X-AtlasGeo-Token', token);
          init = Object.assign({}, init, { headers: h });
        }
      } catch (e) { /* sin token: el servidor rechazara y api() mostrara el error */ }
      return orig(input, init);
    };
  } catch (e) { /* entorno sin fetch (pruebas) */ }
})();

/* localStorage puede lanzar (modo privado, datos bloqueados): la UI no debe romperse por eso. */
function lsGet(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
function lsSet(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* sin almacenamiento */ } }

/* ----------------------------- Utilidades -------------------------------- */
async function api(path, opts = {}) {
  const r = await fetch(path, opts);
  let t = {};
  try { t = await r.json(); } catch (e) { /* noop */ }
  if (!r.ok) { const e = new Error(t.error || ('HTTP ' + r.status)); e.status = r.status; throw e; }
  return t;
}
function toast(m, err) {
  const t = $('#toast');
  t.textContent = m;
  t.className = 'toast' + (err ? ' show err' : ' show');
  clearTimeout(toast._t);                           // un toast nuevo no debe ocultarse por el temporizador del anterior
  toast._t = setTimeout(() => t.classList.remove('show'), 2600);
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
function basename(p) {
  const s = String(p || '').replace(/[\\/]+$/, '');
  const i = Math.max(s.lastIndexOf('/'), s.lastIndexOf('\\'));
  return i >= 0 ? s.slice(i + 1) : s;
}
function syncPathInputs(path) {
  $('#view').querySelectorAll('input.sync-path').forEach(inp => { inp.value = path; });
  if (path && $('#view').querySelector('#lidar-canvas') && typeof lidarSelect === 'function') lidarSelect(path);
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
// Las vistas se agrupan por lo que el usuario quiere HACER (no por la tecnología): pocos grupos en la
// barra lateral y, dentro de cada uno, pestañas. Las vistas siguen siendo las del servidor
// (/api/views); una vista/MCP nueva que no esté aquí cae sola en "Otros".
// `icon` = vista cuyo icono representa al grupo.
const NAV_GROUPS = [
  { id: 'home',  label: 'Inicio',        icon: 'dashboard',  views: ['dashboard', 'workflow'] },
  { id: 'work',  label: 'Trabajo',       icon: 'workspaces', views: ['workspaces', 'files', 'documents'] },
  { id: 'data',  label: 'Datos',         icon: 'databases',  views: ['databases', 'biblioteca', 'workflows', 'workflow_editor'] },
  { id: 'rs',    label: 'Teledetección', icon: 'lidar',      views: ['lidar', 'gee', 'colab'] },
  { id: 'know',  label: 'Conocimiento',  icon: 'brain',      views: ['brain', 'skills'] },
  { id: 'infra', label: 'Sistema',       icon: 'system',     views: ['system', 'config', 'tools', 'atlastools'] },
];
// Views in nav groups that should NOT appear as tabs (hidden from tab bar)
const HIDDEN_TAB_VIEWS = new Set(['workflow_editor']);
const TAB_LABELS = {
  dashboard: 'Panel', workflow: 'Workflow en vivo', workspaces: 'Workspaces', files: 'Archivos',
  lidar: 'LiDAR', documents: 'Documentos', databases: 'Bases de datos', biblioteca: 'Biblioteca global',
  workflows: 'Workflows',
  gee: 'Earth Engine', colab: 'Colab',
  brain: 'Cerebro', skills: 'Skills',
  system: 'Sistema', config: 'Configuración', tools: 'Herramientas', atlastools: 'Tools AtlasGeo-AI',
};
let navGroups = [];        // [{id,label,icon,views:[{key,...}]}] ya resueltos contra /api/views

function resolveGroups() {
  const byKey = Object.fromEntries(views.map(v => [v.key, v]));
  const used = new Set();
  navGroups = NAV_GROUPS.map(g => {
    const vs = g.views.map(k => byKey[k]).filter(Boolean);
    vs.forEach(v => used.add(v.key));
    const rep = byKey[g.icon] || vs[0];
    return { ...g, views: vs, icon: rep ? rep.icon : '' };
  }).filter(g => g.views.length);
  const rest = views.filter(v => !used.has(v.key));
  if (rest.length) navGroups.push({ id: 'other', label: 'Otros', views: rest, icon: rest[0].icon });
}
function groupOf(key) { return navGroups.find(g => g.views.some(v => v.key === key)); }

async function buildNav() {
  views = await api('/api/views');
  resolveGroups();
  $('#nav').innerHTML = navGroups.map(g =>
    `<button class="nav-item" data-g="${esc(g.id)}" title="${esc(g.views.map(v => TAB_LABELS[v.key] || v.label).join(' · '))}">` +
    `${g.icon}<span>${esc(g.label)}</span><em class="nav-count">${g.views.length > 1 ? g.views.length : ''}</em></button>`).join('');
  document.querySelectorAll('nav .nav-item').forEach(b => b.addEventListener('click', () => {
    const g = navGroups.find(x => x.id === b.dataset.g);
    if (!g) return;
    const cur = lsGet('view');
    // vuelve a la última pestaña usada de ese grupo; si no, a la primera
    const last = lsGet('tab:' + g.id);
    const key = g.views.some(v => v.key === last) ? last : g.views[0].key;
    loadView(g.views.some(v => v.key === cur) ? cur : key);
  }));
}

// Deshace la fila «pestañas + acciones de la vista» (.tab-row) y devuelve la barra de pestañas a su sitio.
function unwrapTabRow() {
  const row = document.querySelector('.tab-row'), bar = $('#tabs');
  if (row && bar) { row.parentNode.insertBefore(bar, row); row.remove(); }
}

function renderTabs(key) {
  const bar = $('#tabs');
  if (!bar) return;
  const geeRow = document.querySelector('.gee-tabrow');       // fila creada por la vista GEE
  if (geeRow) { geeRow.parentNode.insertBefore(bar, geeRow); geeRow.remove(); }
  unwrapTabRow();
  const g = groupOf(key);
  if (!g) { bar.hidden = true; bar.innerHTML = ''; return; }
  // Filter out views that shouldn't appear as tabs
  const visibleViews = g.views.filter(v => !HIDDEN_TAB_VIEWS.has(v.key));
  if (visibleViews.length < 2) { bar.hidden = true; bar.innerHTML = ''; return; }
  bar.hidden = false;
  bar.innerHTML = visibleViews.map(v =>
    `<button class="tab${v.key === key ? ' on' : ''}" data-v="${esc(v.key)}">${esc(TAB_LABELS[v.key] || v.label)}</button>`).join('') +
    '<i class="tab-ink"></i>';
  bar.querySelectorAll('.tab').forEach(t => t.addEventListener('click', () => loadView(t.dataset.v)));
  const on = bar.querySelector('.tab.on'), ink = bar.querySelector('.tab-ink');
  if (on && ink) { ink.style.width = on.offsetWidth + 'px'; ink.style.transform = `translateX(${on.offsetLeft}px)`; }
}

function setViewMeta(key, crumb) {
  const v = views.find(x => x.key === key) || {};
  const g = groupOf(key);
  $('#view-title').textContent = v.title || key;
  $('#view-crumb').textContent = (g && g.views.length > 1 ? g.label + ' / ' : '') + (v.crumb || '');
  $('#nav').querySelectorAll('.nav-item').forEach(n => n.classList.toggle('on', !!g && n.dataset.g === g.id));
  if (g) lsSet('tab:' + g.id, key);
  renderTabs(key);
  // Config button for colab view (in tabs wrapper, same level as tabs)
  const tabsActions = document.querySelector('.tabs-actions');
  if (tabsActions) {
    tabsActions.innerHTML = key === 'colab'
      ? '<button class="btn tabs-config" data-goto="config">Configurar Colab</button>'
      : '';
  }
}

function savedView() {
  const k = lsGet('view');
  return views.some(v => v.key === k) ? k : 'dashboard';   // vistas retiradas (map, projects) -> dashboard
}

let _viewSeq = 0;                                   // la respuesta de una vista vieja no debe pisar a la elegida despues
// Enlaces internos entre pestañas (CSP sin inline): <button data-goto="databases">
document.addEventListener('click', e => {
  const b = e.target.closest && e.target.closest('[data-goto]');
  if (b) loadView(b.dataset.goto);
  // «Ver guía»: abre en una ventana emergente el <template data-guide-tpl="..."> de la vista actual.
  const g = e.target.closest && e.target.closest('[data-guide]');
  if (g) {
    const tpl = $('#view').querySelector('template[data-guide-tpl="' + g.dataset.guide + '"]');
    const pop = $('#guide-pop');
    if (tpl && pop && pop.classList.contains('open') && pop.dataset.id === g.dataset.guide) closeGuide();   // 2.º clic = cerrar
    else if (tpl) openGuide(tpl.innerHTML, g.dataset.guide);
  }
  if (e.target.closest && e.target.closest('[data-guide-close]')) closeGuide();
});
document.addEventListener('keydown', e => {
  if (e.key !== 'Escape') return;
  const pop = $('#guide-pop'), modal = $('#view') && $('#view').querySelector('#conn-modal');
  if (pop && pop.classList.contains('open')) closeGuide();
  else if (modal && !modal.hidden) setConnForm(false);
});

// Guía flotante: panel sin fondo oscuro ni desenfoque; la página principal sigue visible y usable.
function openGuide(html, id) {
  let p = $('#guide-pop');
  if (!p) {
    p = document.createElement('div');
    p.id = 'guide-pop';
    p.className = 'guide-pop';
    p.innerHTML = '<div class="gp-head"><span class="label-caps">Guía</span>' +
      '<button class="icon-btn sm" data-guide-close title="Cerrar"><span class="material-symbols-outlined">close</span></button></div>' +
      '<div class="gp-body"></div>';
    document.body.appendChild(p);
  }
  p.querySelector('.gp-body').innerHTML = html;
  p.dataset.id = id || '';
  p.classList.add('open');
  document.body.classList.add('guide-open');
}
function closeGuide() {
  const p = $('#guide-pop');
  if (p) p.classList.remove('open');
  document.body.classList.remove('guide-open');
}

// ---- PostGIS en el servidor: comprobar / instalar (requisito para migrar a Supabase) ----
async function postJson(url, body) {
  const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
  let d = {};
  try { d = await r.json(); } catch (e) { /* noop */ }
  return { ok: r.ok, d };
}
async function offerPostgisAfterJob(jobId, conn) {
  for (let i = 0; i < 20; i++) {                       // espera (hasta ~10 s) a que el job termine de guardar la conexión
    try { const j = await api('/api/jobs/' + jobId); if (j && j.status && j.status !== 'running') break; } catch (e) { break; }
    await new Promise(r => setTimeout(r, 500));
  }
  postgisCheck(conn);
}
async function postgisCheck(conn) {
  toast('Comprobando PostGIS…');
  const { ok, d } = await postJson('/api/postgis/status', { conn });
  if (!ok) { toast(d.error || 'No se pudo comprobar PostGIS', true); return; }
  if (d.installed) { toast('PostGIS ' + d.version + ' ya está instalado en «' + conn + '»'); return; }
  if (!d.available) { toast('Este servidor no ofrece la extensión PostGIS', true); return; }
  openModal(
    '<h3>Instalar PostGIS en «' + esc(conn) + '»</h3>' +
    '<p class="sub">PostGIS es un requisito para guardar y migrar datos espaciales. Se ejecutará en tu proyecto:</p>' +
    '<pre class="md">' + esc((d.sql || []).map(s => s + ';').join('\n')) + '</pre>' +
    '<div class="frow" style="margin-top:14px;grid-template-columns:auto auto 1fr">' +
    '<button class="primary" id="pg-install">Instalar PostGIS</button>' +
    '<button class="ghost" id="pg-later">Ahora no</button><span></span></div>' +
    '<p id="pg-msg" class="sub" style="margin-top:10px"></p>');
  const body = $('#modal-body');
  body.querySelector('#pg-later').addEventListener('click', closeModal);
  body.querySelector('#pg-install').addEventListener('click', async ev => {
    ev.target.disabled = true;
    body.querySelector('#pg-msg').textContent = 'Instalando…';
    const r = await postJson('/api/postgis/enable', { conn });
    if (!r.ok) { body.querySelector('#pg-msg').textContent = r.d.error || 'No se pudo instalar'; ev.target.disabled = false; return; }
    toast('PostGIS ' + r.d.version + ' instalado en «' + conn + '»');
    closeModal();
  });
}
// ---- Extensiones espaciales (lista cerrada): un botón «Instalar» por extensión, siempre tras el clic del usuario ----
async function postgisExtensions(conn) {
  const { ok, d } = await postJson('/api/postgis/extensions', { conn });
  if (!ok) { toast(d.error || 'No se pudo consultar las extensiones', true); return; }
  const rows = (d.extensions || []).map(e => {
    let state;
    if (e.installed) state = '<span class="badge ok">instalada ' + esc(e.version || '') + '</span>';
    else if (!e.available) state = '<span class="sub">el servidor no la ofrece</span>';
    else state = '<button class="primary sm" data-ext-install="' + esc(e.name) + '" title="' + esc((e.sql || []).join('; ')) + '">Instalar</button>';
    return '<tr><td><b>' + esc(e.label) + '</b><div class="sub">' + esc(e.desc) + '</div></td><td style="text-align:right">' + state + '</td></tr>';
  }).join('');
  openModal(
    '<h3>Extensiones espaciales en «' + esc(conn) + '»</h3>' +
    (d.postgis ? '' : '<p class="sub">PostGIS aún no está instalado: se instalará primero como requisito.</p>') +
    '<table><tbody>' + rows + '</tbody></table>' +
    '<p id="ext-msg" class="sub" style="margin-top:10px">Pulsa «Instalar» para ejecutar el SQL en tu servidor (pasa el cursor sobre el botón para verlo).</p>');
  const body = $('#modal-body');
  body.querySelectorAll('[data-ext-install]').forEach(btn => btn.addEventListener('click', async () => {
    const name = btn.dataset.extInstall;
    btn.disabled = true;
    body.querySelector('#ext-msg').textContent = 'Instalando ' + name + '…';
    const r = await postJson('/api/postgis/extension/enable', { conn, name });
    if (!r.ok) { body.querySelector('#ext-msg').textContent = r.d.error || 'No se pudo instalar'; btn.disabled = false; return; }
    toast(name + ' ' + r.d.version + ' instalada en «' + conn + '»');
    postgisExtensions(conn);                          // refresca el estado
  }));
}
document.addEventListener('click', e => {
  const b = e.target.closest && e.target.closest('[data-pg-check]');
  if (b) postgisCheck(b.dataset.pgCheck);
  const x = e.target.closest && e.target.closest('[data-pg-ext]');
  if (x) postgisExtensions(x.dataset.pgExt);
});

// Atajos del formulario de conexión a PostgreSQL/PostGIS (solo rellenan; nada se guarda hasta pulsar Guardar).
const DB_PRESETS = {
  local: {
    vals: { host: 'localhost', port: '5432', user: 'postgres', dbname: '' },
    ph: { name: 'ej. postgis_local', dbname: 'nombre de tu base, ej. gis' },
  },
  supabase: {
    vals: { host: '', port: '5432', user: '', dbname: 'postgres' },
    ph: { name: 'ej. supabase_prod', host: 'aws-0-us-east-1.pooler.supabase.com', user: 'postgres.abcdefghijklmnopqrst' },
  },
  remote: {
    vals: { host: '', port: '5432', user: '', dbname: '' },
    ph: { name: 'ej. cloudsql_gis', host: 'ej. 34.123.45.67 o db.miempresa.com', user: 'tu usuario', dbname: 'nombre de la base' },
  },
};
document.addEventListener('click', e => {
  const b = e.target.closest && e.target.closest('[data-db-preset]');
  if (!b) return;
  const p = DB_PRESETS[b.dataset.dbPreset];
  const form = $('#view').querySelector('form[data-kind="add-postgis"]');
  if (!p || !form) return;
  Object.entries(p.vals).forEach(([k, v]) => { const el = form.querySelector('[name="' + k + '"]'); if (el) el.value = v; });
  Object.entries(p.ph).forEach(([k, v]) => { const el = form.querySelector('[name="' + k + '"]'); if (el) el.placeholder = v; });
  const first = form.querySelector('[name="name"]');
  if (first && !first.value) first.focus();
  setDbKind(b.dataset.dbPreset);
});
// Bases de datos: pestañas Local | Remoto | Migrar. En Remoto, el tipo de servidor (PostgreSQL | Supabase | Otro) solo
// rellena el formulario y cambia la guía; NO filtra la lista (eso lo hacen los chips de abajo).
const DB_KIND_LABEL = { local: 'PostgreSQL / PostGIS', supabase: 'Supabase', remote: 'Otro servidor' };
const DB_GUIDE = { local: 'g-conn-local', supabase: 'g-conn-supabase', remote: 'g-conn-remote' };
function setDbKind(kind) {
  const v = $('#view');
  v.querySelectorAll('[data-db-preset]').forEach(x => x.classList.toggle('on', x.dataset.dbPreset === kind));
  const gb = v.querySelector('#conn-guide-btn');
  if (gb) {
    gb.dataset.guide = DB_GUIDE[kind] || DB_GUIDE.local;
    gb.textContent = 'Guía: ' + (DB_KIND_LABEL[kind] || DB_KIND_LABEL.local);
  }
  // Si la guía flotante ya está abierta, sigue al tipo elegido para que el usuario no se pierda.
  const pop = $('#guide-pop');
  if (gb && pop && pop.classList.contains('open') && /^g-conn-/.test(pop.dataset.id || '')) {
    const tpl = v.querySelector('template[data-guide-tpl="' + gb.dataset.guide + '"]');
    if (tpl) openGuide(tpl.innerHTML, gb.dataset.guide);
  }
}
// Lista de conexiones: chips Todos / Local / Supabase / Otros.
function setPgFilter(kind) {
  const v = $('#view');
  if (!['all', 'local', 'supabase', 'remote'].includes(kind)) kind = 'all';
  v.querySelectorAll('[data-pg-filter]').forEach(x => x.classList.toggle('on', x.dataset.pgFilter === kind));
  const t = v.querySelector('#tbl-pgs');
  if (t) {
    t.dataset.show = kind;
    const n = kind === 'all' ? t.querySelectorAll('tr[data-pgkind]').length : t.querySelectorAll('tr[data-pgkind="' + kind + '"]').length;
    const empty = v.querySelector('#pg-empty');
    if (empty) empty.hidden = n > 0;
    t.closest('.db-scroll').hidden = n === 0;
  }
  lsSet('pg-filter', kind);
}
function setConnForm(open) {
  const m = $('#view').querySelector('#conn-modal');
  if (!m) return;
  m.hidden = !open;
  if (open) { const n = m.querySelector('[name="name"]'); if (n) n.focus(); }
  else { const p = $('#guide-pop'); if (p && /^g-conn-/.test(p.dataset.id || '')) closeGuide(); }
}
document.addEventListener('click', e => {
  const c = e.target.closest && e.target.closest('[data-pg-filter]');
  if (c) return setPgFilter(c.dataset.pgFilter);
  if (e.target.closest && e.target.closest('[data-toggle-conn]')) return setConnForm(true);
  if (e.target.closest && e.target.closest('[data-conn-close]')) return setConnForm(false);
  // «Migrar…» en una fila: abre la pestaña Migrar con esa base ya elegida como origen.
  const m = e.target.closest && e.target.closest('[data-migrate-from]');
  if (m) {
    const src = $('#view').querySelector('#sb-source');
    if (src) {
      const name = m.dataset.migrateFrom;
      if ([...src.options].some(o => o.value === name)) {
        const q = $('#view').querySelector('[data-select-filter="#sb-source"]');
        if (q) { q.value = ''; q.dispatchEvent(new Event('input')); }
        src.value = name;
        src.dispatchEvent(new Event('change'));
      }
    }
    setDbScope('migrate');
    const mv = $('#view'); if (mv && mv.scrollIntoView) mv.scrollIntoView({ block: 'start' });
  }
});
// Bases locales: el chip de tipo activo filtra la lista Y fija qué formato ofrece el selector del único botón de carga.
const SDB_FILES_ALL = 'Bases de datos espaciales|*.sqlite;*.sqlite3;*.db;*.spatialite;*.gpkg|Todos los archivos|*.*';
const SDB_TYPES = {
  all: { title: 'Elegir bases de datos', filter: SDB_FILES_ALL, label: 'Cargar base de datos…' },
  sqlite: { title: 'Elegir SpatiaLite / SQLite', label: 'Cargar SpatiaLite / SQLite…',
            filter: 'SQLite / SpatiaLite|*.sqlite;*.sqlite3;*.db;*.spatialite|Todos los archivos|*.*' },
  gpkg: { title: 'Elegir GeoPackage', label: 'Cargar GeoPackage…',
          filter: 'GeoPackage|*.gpkg|Todos los archivos|*.*' },
  gdb: { folder: true, title: 'Elegir Geodatabase', label: 'Cargar carpeta .gdb…' },
};
function sdbActiveType() {
  const on = $('#view').querySelector('[data-db-ftype].on');
  return on ? on.dataset.dbFtype : 'all';
}
function setSdbType(kind) {
  const v = $('#view');
  if (!SDB_TYPES[kind]) kind = 'all';
  v.querySelectorAll('[data-db-ftype]').forEach(x => x.classList.toggle('on', x.dataset.dbFtype === kind));
  const t = v.querySelector('#tbl-sdb');
  if (t) {
    t.dataset.show = kind;
    const n = kind === 'all' ? t.querySelectorAll('tr[data-sdbkind]').length : t.querySelectorAll('tr[data-sdbkind="' + kind + '"]').length;
    const empty = v.querySelector('#sdb-empty');
    if (empty) empty.hidden = n > 0;
    t.closest('.db-scroll').hidden = n === 0;
  }
  const btn = v.querySelector('#sdb-load');
  if (btn) btn.textContent = SDB_TYPES[kind].label;
  lsSet('sdb-type', kind);
}
document.addEventListener('click', e => {
  const b = e.target.closest && e.target.closest('[data-db-ftype]');
  if (b) setSdbType(b.dataset.dbFtype);
});
function setDbScope(scope) {
  const v = $('#view');
  v.querySelectorAll('[data-db-scope]').forEach(x => x.classList.toggle('on', x.dataset.dbScope === scope));
  v.querySelectorAll('[data-db-pane]').forEach(x => { x.hidden = x.dataset.dbPane !== scope; });
  lsSet('db-scope', scope);
}
document.addEventListener('click', e => {
  const b = e.target.closest && e.target.closest('[data-db-scope]');
  if (b) setDbScope(b.dataset.dbScope);
});
// Configuración: los botones «Ir a» llevan a su sección.
document.addEventListener('click', e => {
  const b = e.target.closest && e.target.closest('[data-cfg-go]');
  const sec = b && $('#view').querySelector('#' + b.dataset.cfgGo);
  if (sec) sec.scrollIntoView({ behavior: 'smooth', block: 'start' });
});

async function loadView(key, silent) {
  if (!silent) closeGuide();   // una recarga silenciosa (tras un job) no debe cerrar la guía abierta
  const seq = ++_viewSeq;
  stopWorkflowPolling();
  if (typeof lidarView !== 'undefined' && lidarView) { lidarView.destroy(); lidarView = null; }
  if (typeof stopBrainView === 'function') stopBrainView();
  if (window.AtlasColab) AtlasColab.stop();
  lsSet('view', key);
  const data = await api('/api/view/' + encodeURIComponent(key));
  if (seq !== _viewSeq) return;
  $('#view').innerHTML = (data && data.html != null) ? data.html : '';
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
  consoleProgress.start();
  const stopBtn = $('#console-stop'); if (stopBtn) stopBtn.hidden = false;
  es = new EventSource('/api/jobs/' + jobId + '/stream');
  const thisEs = es;
  // Conexión perdida (servidor reiniciado, job podado o evento `error` del stream): cerrar, avisar y
  // reconsultar el estado real del job; sin esto la consola quedaba en "Ejecutando..." y LiDAR con botones bloqueados.
  es.addEventListener('error', async () => {
    if (es !== thisEs) return;                       // ya cerrado por 'done' o sustituido por otro job
    thisEs.close(); es = null;
    if (dot) dot.classList.remove('running');
    const sb = $('#console-stop'); if (sb) sb.hidden = true;
    let status = 'error', err = 'conexión perdida';
    try {
      const j = await api('/api/jobs/' + jobId);
      if (j && j.status && j.status !== 'running') { status = j.status; err = j.error || null; }
    } catch (_) { /* job inexistente o servidor caído: se queda en "conexión perdida" */ }
    if (activeJob !== jobId) return;                  // el usuario ya abrió otro job
    consoleProgress.end(status);
    if (status === 'error' && err) addLine('err', new Date().toLocaleTimeString(), '[' + err + ']', 'job');
    if (typeof lidarJobDone === 'function') lidarJobDone(status, err);
    $('#console-title').textContent = status === 'success' ? 'Completado' : (status === 'cancelled' ? 'Detenido' : 'Conexión perdida');
    $('#console-status').textContent = status === 'error' ? 'conexión perdida' : status;
    if (dot) dot.style.background = status === 'success' || status === 'cancelled' ? 'var(--brand)' : 'var(--err)';
    setTimeout(refresh, 350);
  });
  es.addEventListener('line', ev => { const d = JSON.parse(ev.data); consoleProgress.line(d.text); if (!/^\[(autodtm|productos)\] /.test(d.text || '')) addLine(d.stream, d.ts, d.text, 'job');   // JSON interno: no se muestra
      if (typeof lidarJobLine === 'function') lidarJobLine(d.text); });
  es.addEventListener('done', ev => {
    const d = JSON.parse(ev.data);
    es.close(); es = null;
    if (dot) dot.classList.remove('running');
    const sb = $('#console-stop'); if (sb) sb.hidden = true;
    consoleProgress.end(d.status);
    if (typeof lidarJobDone === 'function') lidarJobDone(d.status, d.error);
    $('#console-title').textContent = d.status === 'success' ? 'Completado' : (d.status === 'cancelled' ? 'Detenido' : 'Error');
    $('#console-status').textContent = d.status;
    if (dot) dot.style.background = d.status === 'error' ? 'var(--err)' : 'var(--brand)';
    setTimeout(refresh, 350);
    // La salida del proceso se queda en pantalla (antes se sustituía a los 0,9 s por el registro en vivo). El registro en
    // vivo se abre con el botón de terminal.
  });
}

function openLiveLog() {
  // Registro CENTRALIZADO en vivo (~/.atlasgeo/logs/*.log): la consola queda
  // abierta mostrando TODO lo que ocurre en AtlasGeo (jobs, gateway, conexiones
  // MCP, errores, advertencias, procesos que ejecuta cada MCP).
  if (es) {                                    // hay un Job en curso: solo se vuelve a mostrar su consola (no se corta su stream)
    $('#console').classList.add('open');
    document.body.classList.add('console-open');
    return;
  }
  if (liveEs) { liveEs.close(); liveEs = null; }
  $('#console').classList.add('open');
  document.body.classList.add('console-open');
  consoleProgress.hide();
  $('#console-title').textContent = 'Registro en vivo';
  $('#console-status').textContent = 'logs/*.log';
  const dot = $('#console-dot');
  if (dot) dot.style.background = 'var(--brand)';
  if (dot) dot.classList.remove('running');
  $('#console-body').innerHTML = '';
  // Cada sesión de la WebUI empieza con la consola vacía; sigue mostrando eventos nuevos.
  liveEs = new EventSource('/api/logs/stream?lines=0');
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
/* Barra de progreso de la consola. Si el proceso informa su avance («[ 37%] …», «tesela 3 de 8», «45%») la barra lo
 * muestra; si no (p. ej. un MDT que es un solo paso de PDAL), queda en movimiento con el tiempo transcurrido. */
const consoleProgress = (() => {
  let t0 = 0, timer = null, pct = null;
  const el = () => $('#console-progress');
  const fmt = s => { const m = Math.floor(s / 60), r = Math.floor(s % 60); return (m ? m + ' min ' : '') + r + ' s'; };
  function paint() {
    const box = el(); if (!box) return;
    box.classList.toggle('indet', pct == null);
    $('#console-bar').style.width = pct == null ? '' : pct + '%';
    $('#console-pct').textContent = (pct == null ? '' : pct + '% · ') + fmt((Date.now() - t0) / 1000);
  }
  function parse(text) {
    const t = String(text || '');
    let m = /\[\s*(\d{1,3})\s*%\]/.exec(t) || /(?:^|\s)(\d{1,3}(?:\.\d+)?)\s*%(?!\))/.exec(t);
    if (m) return Math.min(100, Math.round(parseFloat(m[1])));
    m = /(?:tesela|zona|bloque|lote|paso|parte|escena|archivo)s?\D{0,20}?(\d+)\s*(?:de|\/)\s*(\d+)/i.exec(t);
    if (m && +m[2] > 0 && +m[1] <= +m[2]) return Math.round(100 * (+m[1] - 1) / +m[2]);   // «3 de 8»: van 2 terminadas
    return null;
  }
  return {
    start() {
      const box = el(); if (!box) return;
      t0 = Date.now(); pct = null; box.hidden = false; box.classList.remove('done', 'fail');
      clearInterval(timer); timer = setInterval(paint, 1000); paint();
    },
    line(text) {
      if (!timer) return;
      const v = parse(text);
      if (v != null && (pct == null || v >= pct)) { pct = v; paint(); }      // nunca retrocede
    },
    end(status) {
      const box = el(); if (!box || box.hidden) return;
      clearInterval(timer); timer = null;
      const ok = status === 'success' || status === true;
      if (ok) pct = 100;
      paint();
      box.classList.remove('indet');
      box.classList.add(ok ? 'done' : 'fail');
      if (!ok && pct == null) $('#console-bar').style.width = '100%';
      $('#console-pct').textContent = (ok ? '100% · ' : (status === 'cancelled' ? 'detenido · ' : 'error · ')) + fmt((Date.now() - t0) / 1000);
    },
    hide() { clearInterval(timer); timer = null; const box = el(); if (box) box.hidden = true; },
  };
})();

/* Consola flotante: se arrastra por la cabecera, se redimensiona por la esquina y se minimiza; recuerda su sitio. */
(function bindFloatingConsole() {
  const win = $('#console'), head = $('#console-head');
  if (!win || !head) return;
  const clamp = () => {
    if (!win.style.left) return;                                   // aún en su sitio por defecto (abajo a la derecha)
    const r = win.getBoundingClientRect();
    const x = Math.min(Math.max(0, r.left), Math.max(0, window.innerWidth - Math.min(r.width, 120)));
    const y = Math.min(Math.max(0, r.top), Math.max(0, window.innerHeight - 40));
    win.style.left = x + 'px'; win.style.top = y + 'px';
  };
  const save = () => lsSet('console.box', JSON.stringify({ left: win.style.left, top: win.style.top,
    width: win.style.width, height: win.style.height, min: win.classList.contains('min') }));
  try {
    const b = JSON.parse(lsGet('console.box') || 'null');
    if (b) {
      if (b.left) Object.assign(win.style, { left: b.left, top: b.top, right: 'auto', bottom: 'auto' });
      if (b.width) win.style.width = b.width;
      if (b.height) win.style.height = b.height;
      win.classList.toggle('min', !!b.min);
    }
  } catch (e) { /* posición guardada inválida: la de por defecto */ }
  head.addEventListener('pointerdown', e => {
    if (e.button !== 0 || e.target.closest('button')) return;
    const r = win.getBoundingClientRect(), dx = e.clientX - r.left, dy = e.clientY - r.top;
    win.classList.add('dragging');
    head.setPointerCapture(e.pointerId);
    const move = ev => {
      Object.assign(win.style, { left: (ev.clientX - dx) + 'px', top: (ev.clientY - dy) + 'px', right: 'auto', bottom: 'auto' });
    };
    const up = () => {
      head.removeEventListener('pointermove', move); head.removeEventListener('pointerup', up);
      win.classList.remove('dragging'); clamp(); save();
    };
    head.addEventListener('pointermove', move); head.addEventListener('pointerup', up);
  });
  head.addEventListener('dblclick', e => { if (!e.target.closest('button')) { win.classList.toggle('min'); save(); } });
  $('#console-min').addEventListener('click', () => { win.classList.toggle('min'); save(); });
  win.addEventListener('mouseup', e => {                           // fin de redimensionar por la esquina
    if (win.classList.contains('min') || head.contains(e.target)) return;
    const r = win.getBoundingClientRect();
    if (Math.abs(r.width - win.offsetWidth) > 1) return;
    win.style.width = r.width + 'px'; win.style.height = r.height + 'px'; save();
  });
  window.addEventListener('resize', clamp);
})();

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
  // Ventana emergente genérica: button[data-modal-tpl="id"] abre el <template id> con sus formularios (job al enviar)
  $('#view').querySelectorAll('button[data-modal-tpl]').forEach(b => b.addEventListener('click', () => {
    openTemplateModal(b.dataset.modalTpl, b.dataset.modalTitle || '', b.dataset.modalSelect || '', b.dataset.modalSize || '');
  }));
  // [data-tabrow]: acciones de la vista que van en la fila de las pestañas, al borde derecho.
  const tabsBar = $('#tabs'), tabActions = $('#view').querySelector('[data-tabrow]');
  if (tabActions) unwrapTabRow();                    // al re-renderizar la vista no se duplican las acciones
  if (tabsBar && tabActions) {
    if (tabsBar.hidden) tabActions.removeAttribute('data-tabrow');
    else {
      const row = document.createElement('div');
      row.className = 'tab-row';
      tabsBar.parentNode.insertBefore(row, tabsBar);
      row.append(tabsBar, tabActions);
    }
  }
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
      if (!parent) { toast('Elige la carpeta destino con "Elegir ubicación"', true); return; }
      data.path = parent + '/' + name;
    }
    const jobRes = await startJob(kind, data);
    f.reset();
    // Primera vez que se registra un proyecto de Supabase: ofrecer instalar PostGIS (requisito para migrar).
    if (jobRes && kind === 'add-postgis' && /supabase\.(co|com)$/i.test(String(data.host || '').trim())) {
      offerPostgisAfterJob(jobRes.job_id, data.name);
    }
  }));
  $('#view').querySelectorAll('button[data-job]').forEach(b => b.addEventListener('click', async () => {
    await startJob(b.dataset.job, {
      name: b.dataset.name,
      workspace: b.dataset.workspace,
      platform: b.dataset.platform,
      active: b.dataset.active,
      path: b.dataset.path,
      decision: b.dataset.decision,
      off: b.dataset.off,
    });
  }));
  const applyPick = (el, path) => {
    const target = $('#view').querySelector(el.dataset.pick);
    if (!target) return toast('destino no encontrado', true);
    target.value = path;
    setPickLabel(el, path);
    // data-pick-name="#input": propone el nombre de la carpeta como alias (editable) si aún está vacío.
    const nameEl = el.dataset.pickName ? $('#view').querySelector(el.dataset.pickName) : null;
    if (nameEl && !nameEl.value.trim()) nameEl.value = basename(path);
  };
  $('#view').querySelectorAll('[data-pick]').forEach(el => {
    el.addEventListener('click', async () => {
      const path = await openDirPicker();
      if (path) applyPick(el, path);
    });
    acceptFolderDrop(el, path => applyPick(el, path));
  });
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
  const mapUtm = () => {                              // la zona UTM es obligatoria al registrar
    const utmEl = $('#ws-map-utm');
    const utm = utmEl ? utmEl.value.trim() : '';
    if (!utm) { toast('Indica primero la zona UTM de trabajo (ej. 18S)', true); if (utmEl) utmEl.focus(); }
    return utm;
  };
  const mapFolder = async (el, path, utm) => {
    setPickLabel(el, path);
    await startJob('add-workspace', { name: basename(path) || 'workspace', path, utm_zone: utm });
  };
  $('#view').querySelectorAll('[data-pick-map]').forEach(el => {
    el.addEventListener('click', async () => {
      const utm = mapUtm();
      if (!utm) return;
      const path = await openDirPicker();
      if (path) await mapFolder(el, path, utm);
    });
    acceptFolderDrop(el, async path => { const utm = mapUtm(); if (utm) await mapFolder(el, path, utm); });
  });
  // Cargar bases de datos espaciales locales con UN solo botón. El tipo activo (chips Todos / SpatiaLite /
  // GeoPackage / Geodatabase) decide el selector: archivos con ese filtro, o la carpeta .gdb.
  $('#view').querySelectorAll('button[data-pick-sdb]').forEach(b => b.addEventListener('click', async () => {
    const type = SDB_TYPES[sdbActiveType()] || SDB_TYPES.all;
    if (type.folder) {
      // Geodatabase de ESRI: es una CARPETA que termina en .gdb (selector de carpetas del SO)
      const path = await openDirPicker();
      if (!path) return;
      if (!/\.gdb[\\/]*$/i.test(path)) { toast('Elige la carpeta cuyo nombre termina en .gdb', true); return; }
      await startJob('add-spatial-dbs', { files: [path] });
      return;
    }
    const paths = await openFilePicker({ title: type.title, filter: type.filter, multiselect: true });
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
      const src = b.dataset.catalogSrc === 'biblioteca' ? '/api/biblioteca/' : '/api/workspace/';
      const d = await api(src + encodeURIComponent(b.dataset.catalog) + '/catalog');
      if (d.error) return toast(d.error, true);
      openModalCatalog(d);
    } catch (e) { toast(e.message, true); }
  }));
  $('#view').querySelectorAll('button[data-resume]').forEach(b => b.addEventListener('click', async () => {
    try {
      const d = await api('/api/project/' + encodeURIComponent(b.dataset.resume) + '/resume');
      if (!d.markdown) return toast('sin mapa .atlasgeo/ATLASGEO.md', true);
      openModalMd('Proyecto · ' + d.name, d.markdown);
    } catch (e) { toast(e.message, true); }
  }));
  $('#view').querySelectorAll('button[data-open]').forEach(b => b.addEventListener('click', async () => {
    await openFile(b.dataset.path);
  }));
  // Panel LiDAR: subir nuevas nubes (.las/.laz) al workspace elegido.
  const lidarUpBtn = $('#lidar-upload-btn'), lidarUpInput = $('#lidar-upload-input');
  if (lidarUpBtn && lidarUpInput) {
    lidarUpBtn.addEventListener('click', () => lidarUpInput.click());
    lidarUpInput.addEventListener('change', async () => {
      const files = Array.from(lidarUpInput.files || []);
      if (files.length) await uploadFiles(files.map(f => ({ file: f, rel: f.name })));
      lidarUpInput.value = '';
    });
  }
  $('#view').querySelectorAll('button[data-reveal]').forEach(b => b.addEventListener('click', async () => {
    await openFile(b.dataset.path, 'explorer');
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
  if ($('#view').querySelector('#doc-dropzone')) initDocuments();
  if ($('#view').querySelector('#gee-map') || $('#view').querySelector('#gee-login')) initGee();
  if ($('#view').querySelector('#colab-root') || $('#view').querySelector('#colab-config-card')) initColab();
  if ($('#view').querySelector('[data-db-scope]')) {
    const sc = lsGet('db-scope');
    setDbScope(sc === 'remote' || sc === 'migrate' ? sc : 'local');
    setDbKind('local'); setSdbType(lsGet('sdb-type')); setPgFilter(lsGet('pg-filter'));
  }
  if ($('#view').querySelector('#sb-plan')) initSupabase();
  else if ($('#view').querySelector('#sm-save')) { initMcpConnect($('#view')); initSupabaseMcp($('#view')); }   // Configuración: solo el token
  const wfeRoot = $('#view').querySelector('#wfe-root');
  if (wfeRoot) loadWorkflowEditor().then(() => window.AtlasWfe.init(wfeRoot)).catch(e => toast(e.message, true));
  if ($('#view').querySelector('#tools-root')) initTools();
  if ($('#view').querySelector('#atlastools-root')) initAtlasTools();
  if ($('#view').querySelector('#workflow-diagram')) startWorkflowPolling();
  if ($('#view').querySelector('#brain-graph')) { bindBrainControls(); startBrainView(); }
  if ($('#view').querySelector('#lidar-canvas')) bindLidarView();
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
          const sv = String(v);                    // sin interpolar en un selector: un valor con comillas lanzaba SyntaxError
          if ([...el.options].some(o => o.value === sv)) el.value = sv;
        } else {
          el.value = String(v);
        }
      }
    });
  }
  // outerHTML NO serializa `.value` asignado por JS (se perdían los valores pre-rellenados): se mueve el nodo.
  openModal('<h3>Editar ' + esc(name) + '</h3>');
  $('#modal-body').appendChild(node.firstElementChild);
  $('#modal').querySelector('form').addEventListener('submit', async e => {
    e.preventDefault();
    const kind = e.target.dataset.kind;
    const data = Object.fromEntries(new FormData(e.target));
    await startJob(kind, data);
    closeModal();
  });
}

// Rellena el formulario con el JSON `data-fill` de la opción elegida en un <select> (p. ej. la configuración
// actual del workspace): los checkbox se marcan si el valor es verdadero.
function applyOptionFill(select) {
  const opt = select.options[select.selectedIndex];
  if (!opt || !opt.dataset.fill) return;
  let values = {};
  try { values = JSON.parse(opt.dataset.fill); } catch (e) { return; }
  const form = select.form;
  for (const [key, val] of Object.entries(values)) {
    const el = form.elements[key];
    if (!el || el === select) continue;
    if (el.type === 'checkbox') el.checked = !!val;
    else el.value = String(val);
  }
}

// `preselect`: valor a elegir de entrada en el <select> con `data-fill` (p. ej. el workspace de la fila).
function openTemplateModal(id, title, preselect, size) {
  const tpl = $('#view').querySelector('template#' + CSS.escape(id));
  if (!tpl) return toast('Sin plantilla ' + id, true);
  openModal(title ? '<h3>' + esc(title) + '</h3>' : '', size);
  $('#modal-body').appendChild(tpl.content.cloneNode(true));
  $('#modal').querySelectorAll('select').forEach(sel => {
    if (![...sel.options].some(o => o.dataset.fill)) return;
    if (preselect && [...sel.options].some(o => o.value === preselect)) sel.value = preselect;
    sel.addEventListener('change', () => applyOptionFill(sel));
    applyOptionFill(sel);
  });
  // [data-pick="#input"] dentro de la ventana: elige una carpeta y la deja en ese input de la ventana.
  $('#modal').querySelectorAll('[data-pick]').forEach(el => el.addEventListener('click', async () => {
    const path = await openDirPicker();
    const target = path && $('#modal').querySelector(el.dataset.pick);
    if (!target) return;
    target.value = path;
    setPickLabel(el, path);
  }));
  // [data-pick-file="#input"] dentro de la ventana: elige un archivo y deja su ruta en ese input de la ventana.
  $('#modal').querySelectorAll('[data-pick-file]').forEach(el => el.addEventListener('click', async () => {
    const target = $('#modal').querySelector(el.dataset.pickFile);
    const paths = target && await openFilePicker({ title: el.dataset.pickLabel || 'Elegir archivo',
      filter: el.dataset.pickFilter || 'Todos los archivos|*.*', multiselect: false });
    if (!paths || !paths.length) return;
    target.value = String(paths[0]).replace(/\\/g, '/');
    setPickLabel(el, target.value);
  }));
  // Botones de accion dentro de la ventana (p. ej. Validar/Quitar de "Mis workflows")
  $('#modal').querySelectorAll('button[data-job]').forEach(b => b.addEventListener('click', async () => {
    closeModal();
    await startJob(b.dataset.job, { name: b.dataset.name, workspace: b.dataset.workspace, path: b.dataset.path });
  }));
  // "Editar" de una receta: la abre en el editor de la pestaña Workflows
  $('#modal').querySelectorAll('button[data-wfe-open]').forEach(b => b.addEventListener('click', () => {
    closeModal();
    if (window.AtlasWfe) window.AtlasWfe.open(b.dataset.wfeOpen);
  }));
  $('#modal').querySelectorAll('form[data-kind]').forEach(f => f.addEventListener('submit', async e => {
    e.preventDefault();
    await startJob(f.dataset.kind, Object.fromEntries(new FormData(f)));
    closeModal();
  }));
}

function findEditItem(kind, name) {
  const map = {
    'edit-workspace': 'workspaces',
    'edit-spatial-db': 'spatial_dbs',
    'edit-postgis': 'postgis_conns',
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
  bindSearchResults(el);       // acotado al contenedor: bindView() completo apilaba listeners en todo #view
}

function bindSearchResults(root) {
  root.querySelectorAll('button[data-open]').forEach(b => b.addEventListener('click', async () => {
    await openFile(b.dataset.open);
  }));
  root.querySelectorAll('button[data-reveal]').forEach(b => b.addEventListener('click', async () => {
    await openFile(b.dataset.reveal, 'explorer');
  }));
  bindFileActions(root);
}

/* ----------------------------- Acciones de archivos ----------------------- */
function bindFileActions(root) {
  root = root || $('#view');
  root.querySelectorAll('button[data-rename-file]').forEach(b => b.addEventListener('click', () => {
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
  root.querySelectorAll('button[data-delete-file]').forEach(b => b.addEventListener('click', () => {
    const path = b.dataset.deleteFile;
    openModal(
      '<h3>Eliminar archivo</h3>' +
      '<p class="sub">Se moverá a la papelera de AtlasGeo (~/.atlasgeo/cache/trash).</p>' +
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
// Archivos de un drop, carpetas incluidas: [{file, rel}] con `rel` relativo a lo arrastrado (conserva subcarpetas).
async function collectDroppedFiles(dataTransfer) {
  const files = [];
  const walk = async entry => {
    if (entry.isFile) {
      const file = await new Promise((res, rej) => entry.file(res, rej));
      files.push({ file, rel: (entry.fullPath || file.name).replace(/^\/+/, '') });
    } else if (entry.isDirectory) {
      const reader = entry.createReader();
      for (;;) {
        const batch = await new Promise(res => reader.readEntries(res));
        if (!batch.length) break;
        await Promise.all(batch.map(walk));
      }
    }
  };
  for (const it of Array.from(dataTransfer?.items || [])) {
    const entry = it.webkitGetAsEntry ? it.webkitGetAsEntry() : null;
    if (entry) await walk(entry);
  }
  return files;
}

function initDropzone(dz) {
  ['dragenter','dragover'].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.add('drag'); }));
  ['dragleave','drop'].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.remove('drag'); }));
  dz.addEventListener('drop', async e => {
    const files = await collectDroppedFiles(e.dataTransfer);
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

/* ----------------------- Google Earth Engine (procesar en la nube) --------- */
let _geeTimer = null;
let _geePreviewTimer = null;                          // sondeo de las vistas previas del LLM
let _geeAoi = null;                                   // selector de area (static/js/aoi_picker.js)
// Estado del editor GEE: vive fuera de la vista para que al ir a Inicio y volver no se recargue ni se pierda nada.
let _geeRunningTimer = null;
const _geeEd = { code: '', name: '', dirty: false, started: false, lastRun: '' };   // editor de Earth Engine (JavaScript)
let _geeExportsTimer = null;
function loadWorkflowEditor() {                       // modulo autonomo; carga Drawflow al abrir el Editor
  if (window.AtlasWfe) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const s = document.createElement('script');
    s.src = '/static/js/workflow_editor.js?v=clean-code-3';
    s.onload = () => resolve();
    s.onerror = () => reject(new Error('No se pudo cargar el editor de workflows'));
    document.head.appendChild(s);
  });
}

function loadModule(src, global) {                    // modulo autonomo de static/js: se carga una vez, al usarlo
  if (window[global]) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const s = document.createElement('script');
    s.src = src;
    s.onload = () => resolve();
    s.onerror = () => reject(new Error('No se pudo cargar ' + src));
    document.head.appendChild(s);
  });
}

/* Colab: modulo propio (static/js/colab.js); sirve a la pestaña y a su tarjeta de Configuración. */
async function initColab() {
  const v = $('#view');
  const helpers = { api, post: postJson, toast, esc, modal: openModal, closeModal, load: loadModule };
  try {
    await loadModule('/static/js/code_editor.js', 'AtlasCode').catch(() => null);   // sin colores el textarea sigue
    await loadModule('/static/js/markdown.js', 'AtlasMarkdown').catch(() => null);  // sin el, el texto se ve sin formato
    await loadModule('/static/js/colab_geo.js', 'AtlasColabGeo');
    await loadModule('/static/js/colab.js', 'AtlasColab');
  } catch (e) { toast(e.message, true); return; }
  const root = v.querySelector('#colab-root');
  if (root) AtlasColab.init(root, helpers);
  const card = v.querySelector('#colab-config-card');
  if (card) AtlasColab.initConfig(card, helpers);
}

function loadAoiPicker() {                            // carga Leaflet + leaflet-draw al abrir la vista GEE
  return loadModule('/static/js/aoi_picker.js', 'AtlasAoi');
}

/* ----------------------------- Supabase: migrar -------------------------- */
function initSupabase() {
  const root = $('#view');
  const q = id => root.querySelector(id);
  initMcpConnect(root);
  initSupabaseMcp(root);
  const out = q('#sb-result'), runBtn = q('#sb-run'), planBtn = q('#sb-plan');
  let planned = null;                                // parámetros del último plan: Migrar solo vale para ese
  const lines = id => Object.fromEntries((q(id).value || '').split('\n').map(l => {   // "tabla: valor" por línea
    const i = l.indexOf(':');
    return i > 0 ? [l.slice(0, i).trim(), l.slice(i + 1).trim()] : null;
  }).filter(p => p && p[1]));
  const optOf = id => { const s = q(id); return s && s.selectedOptions && s.selectedOptions[0]; };
  // Destino que entiende el backend: nombre de la conexión, ruta de un GeoPackage registrado o de uno nuevo en un workspace.
  const targetValue = () => {
    const o = optOf('#sb-target');
    if (!o) return '';
    if (o.dataset.kind === 'gpkg') return o.dataset.path || '';
    if (o.dataset.kind === 'nuevo') {                        // en cualquier carpeta: una base de datos no tiene que estar en un workspace
      const dir = (q('#sb-newgpkg-dir').value || '').trim().replace(/\\/g, '/').replace(/\/+$/, '');
      const name = (q('#sb-newgpkg-name').value || '').trim().replace(/\.gpkg$/i, '');
      if (!dir || !/^[\w\-. ]+$/.test(name)) return '';
      return dir + '/' + name + '.gpkg';
    }
    return o.value;
  };
  const params = dry => {
    const so = optOf('#sb-source'), to = optOf('#sb-target');
    return {
      where: lines('#sb-where'), columns: lines('#sb-columns'),
      source: q('#sb-source').value, target: targetValue(),
      source_schema: so && so.dataset.kind === 'servidor' ? (q('#sb-source-schema').value || 'public') : 'public',
      tables: [...root.querySelectorAll('#sb-tables-list input:checked')].map(i => i.value).join(','),
      schema: to && to.dataset.kind === 'servidor' ? q('#sb-schema').value : '',
      if_exists: q('#sb-ifexists').value, dry_run: dry,
      confirm_replace: q('#sb-ifexists').value === 'replace',
    };
  };
  const draw = rep => {
    const tablas = rep.tablas || [];
    const rows = tablas.map(t => {
      const g = t.geometria ? `${esc(t.geometria.tipo)} · SRID ${esc(t.geometria.srid)}` : 'sin geometría';
      const label = rep.dry_run ? (t.existe_en_destino ? 'ya existe en destino' : 'nueva')
                                : esc(t.estado || '') + (t.filas_en_destino != null ? ` (${t.filas_en_destino} filas)` : '');
      const cls = rep.dry_run ? (t.existe_en_destino ? 'warn' : '') : (/error|fall|fail/i.test(t.estado || '') ? 'err' : '');
      const av = (t.avisos || []).map(a => `<div class="mg-note">⚠ ${esc(a)}</div>`).join('');
      return `<tr><td>${esc(t.origen)}</td><td>${esc(t.destino)}</td><td>${t.filas}</td><td>${g}</td>` +
             `<td><span class="mg-st ${cls}">${label}</span>${av}</td></tr>`;
    }).join('');
    out.innerHTML = `<p class="mg-title">${rep.dry_run ? 'Plan' : 'Resultado'}` +
      `<span>${rep.dry_run ? 'revisa y, si todo está bien, pulsa Migrar' : 'migración terminada'}</span></p>` +
      `<div class="mg-stats"><span class="mg-stat">${esc(rep.origen)} → ${esc(String(rep.destino || '').split(/[\\/]/).pop())}</span>` +
      `<span class="mg-stat mut">${rep.esquema_destino ? 'esquema ' + esc(rep.esquema_destino) : 'GeoPackage · una capa por tabla'}</span>` +
      `<span class="mg-stat mut">${tablas.length} ${tablas.length === 1 ? 'tabla' : 'tablas'}</span>` +
      `<span class="mg-stat mut">${rep.filas_totales} filas</span></div>` +
      `<div class="db-scroll"><table><tr><th>Origen</th><th>Destino</th><th>Filas</th><th>Geometría</th><th>Estado</th></tr>${rows}</table></div>`;
  };
  // Bajo cada selector: de qué tipo es lo elegido, y solo se muestran los campos que aplican a esa combinación.
  const SRC_KIND = { archivo: 'Archivo local (SQLite / GeoPackage / Geodatabase)', servidor: 'Servidor PostgreSQL / PostGIS' };
  const DST_KIND = { servidor: 'Servidor PostgreSQL / PostGIS', gpkg: 'GeoPackage existente: se añade una capa por tabla',
                     nuevo: 'Se crea un GeoPackage nuevo (una capa por tabla)' };
  const paintKinds = () => {
    const so = optOf('#sb-source'), to = optOf('#sb-target');
    q('#sb-source-kind').textContent = so ? (SRC_KIND[so.dataset.kind] || '') : '';
    q('#sb-target-kind').textContent = to ? (DST_KIND[to.dataset.kind] || '') : '';
    q('#sb-source-schema-row').hidden = !(so && so.dataset.kind === 'servidor');
    q('#sb-newgpkg-row').hidden = !(to && to.dataset.kind === 'nuevo');
    q('#sb-schema-field').hidden = !(to && to.dataset.kind === 'servidor');       // el esquema destino solo existe en servidores
  };
  ['#sb-source', '#sb-target'].forEach(id => q(id).addEventListener('change', paintKinds));
  paintKinds();
  // Con muchas bases un <select> es incómodo: aparece un buscador que oculta las opciones que no coinciden.
  root.querySelectorAll('input[data-select-filter]').forEach(inp => {
    const sel = q(inp.dataset.selectFilter);
    if (!sel) return;
    inp.hidden = sel.options.length <= 8;
    inp.addEventListener('input', () => {
      const t = inp.value.trim().toLowerCase();
      [...sel.options].forEach(o => { o.hidden = !!t && !o.textContent.toLowerCase().includes(t); });
      if (sel.selectedOptions[0] && sel.selectedOptions[0].hidden) {
        const ok = [...sel.options].find(o => !o.hidden);
        if (ok) { sel.value = ok.value; sel.dispatchEvent(new Event('change')); }
      }
    });
  });
  const call = async dry => {
    const r = await fetch('/api/migrate', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                            body: JSON.stringify(params(dry)) });
    let d = {};
    try { d = await r.json(); } catch (e) { /* noop */ }
    return { ok: r.ok, d };
  };
  planBtn.addEventListener('click', async () => {
    runBtn.disabled = true; planned = null;
    const so = optOf('#sb-source'), to = optOf('#sb-target');
    if (!so || !so.value) { toast('Elige el origen', true); return; }
    if (!targetValue()) {
      toast(to && to.dataset.kind === 'nuevo' ? 'Elige la carpeta y escribe un nombre para el GeoPackage nuevo (letras, números, guion)' : 'Elige el destino', true);
      return;
    }
    const same = so.value === to.value && ((so.dataset.kind === 'servidor' && to.dataset.kind === 'servidor') ||
                                            (so.dataset.kind === 'archivo' && to.dataset.kind === 'gpkg'));
    if (same) { toast('El origen y el destino son la misma base: elige otro destino', true); return; }
    out.textContent = 'Calculando plan…';
    const { ok, d } = await call(true);
    if (!ok) { out.textContent = ''; toast(d.error || 'No se pudo calcular el plan', true); return; }
    planned = JSON.stringify(params(false));
    draw(d);
    if (d.postgis_en_destino === false) { showPostgisRequirement(); return; }   // «Migrar» queda deshabilitado
    runBtn.disabled = false;
  });
  const showPostgisRequirement = () => {
    out.insertAdjacentHTML('afterbegin',
      '<div class="sb-warn"><span><b>Requisito:</b> PostGIS no está instalado en el destino.</span>' +
      '<button class="primary sm" id="sb-install-pg">Instalar PostGIS</button></div>');
    out.querySelector('#sb-install-pg').addEventListener('click', async ev => {
      ev.target.disabled = true;
      ev.target.textContent = 'Instalando…';
      const r = await postJson('/api/postgis/enable', { conn: q('#sb-target').value });
      if (!r.ok) { toast(r.d.error || 'No se pudo instalar PostGIS', true); ev.target.disabled = false; ev.target.textContent = 'Instalar PostGIS'; return; }
      toast('PostGIS ' + r.d.version + ' instalado');
      planBtn.click();                                   // vuelve a calcular el plan: ya se puede migrar
    });
  };
  runBtn.addEventListener('click', async () => {
    if (!planned || planned !== JSON.stringify(params(false))) {
      toast('Vuelve a ver el plan: cambiaron los parámetros', true); runBtn.disabled = true; return;
    }
    runBtn.disabled = true; planBtn.disabled = true;
    out.textContent = 'Migrando… (puede tardar según el tamaño)';
    const { ok, d } = await call(false);
    planBtn.disabled = false;
    if (!ok) { out.textContent = ''; toast(d.error || 'La migración falló', true); return; }
    draw(d);
    toast(d.ok ? 'Migración completada' : 'Migración con errores: revisa el estado de cada tabla', !d.ok);
  });
  // Lista desplegable de tablas del origen elegido (nada marcado = todas)
  const tblBox = q('#sb-tables-list'), tblSum = q('#sb-tables-sum');
  const tblSummary = () => {
    const n = tblBox.querySelectorAll('input:checked').length, t = tblBox.querySelectorAll('input').length;
    tblSum.textContent = !t ? 'Sin tablas' : (n ? `${n} de ${t} tablas` : `Todas (${t})`);
  };
  const loadTables = async () => {
    const src = q('#sb-source').value;
    tblBox.innerHTML = ''; tblSum.textContent = 'Cargando…';
    if (!src) { tblSummary(); return; }
    const { ok, d } = await postJson('/api/migrate/tables', { source: src, source_schema: params(true).source_schema });
    if (src !== q('#sb-source').value) return;                       // el usuario cambió de origen mientras cargaba
    if (!ok) { tblSum.textContent = d.error || 'No se pudieron listar las tablas'; return; }
    tblBox.innerHTML = (d.tables || []).map(t =>
      `<label class="sb-chk"><input type="checkbox" value="${esc(t)}"> ${esc(t)}</label>`).join('');
    tblSummary();
  };
  // Si el origen es un servidor, el usuario elige también el esquema (las tablas salen de ese esquema).
  const schemaSel = q('#sb-source-schema');
  const loadSchemas = async () => {
    const so = optOf('#sb-source');
    schemaSel.innerHTML = '';
    if (!so || so.dataset.kind !== 'servidor') return;
    const src = so.value;
    const { ok, d } = await postJson('/api/migrate/schemas', { source: src });
    if (src !== q('#sb-source').value) return;
    const list = ok && d.schemas && d.schemas.length ? d.schemas : ['public'];
    schemaSel.innerHTML = list.map(s => `<option value="${esc(s)}">${esc(s)}</option>`).join('');
    schemaSel.value = list.includes('public') ? 'public' : list[0];
  };
  const loadSource = async () => { await loadSchemas(); await loadTables(); };
  q('#sb-source').addEventListener('change', loadSource);
  schemaSel.addEventListener('change', loadTables);
  tblBox.addEventListener('change', tblSummary);
  loadSource();
  ['#sb-source', '#sb-source-schema', '#sb-target', '#sb-newgpkg-dir', '#sb-newgpkg-name', '#sb-tables-list', '#sb-schema',
   '#sb-ifexists', '#sb-where', '#sb-columns'].forEach(id => {
    q(id).addEventListener('input', () => { runBtn.disabled = true; planned = null; });
    q(id).addEventListener('change', () => { runBtn.disabled = true; planned = null; });
  });
}

/* ------------- Herramientas: las tools de los MCP tal como las ve el LLM ------------- */
async function initTools() {
  const root = $('#view');
  const list = root.querySelector('#tools-list'), qbox = root.querySelector('#tools-q'), count = root.querySelector('#tools-count');
  let data = null;
  const ACCESS = { directa: ['directa', ''], atlas_call: ['atlas_call', 'warn'], solo_directa: ['solo directa', 'red'] };
  const paint = () => {
    if (!data) return;
    if (!data.online) { list.innerHTML = `<div class="card"><p class="sub">${esc(data.message || 'Gateway sin conexion.')}</p></div>`; count.textContent = ''; return; }
    const needle = (qbox.value || '').trim().toLowerCase();
    let shown = 0;
    const blocks = (data.servers || []).map(s => {
      const tools = (s.tools || []).filter(t => !needle || [t.name, s.server, t.description, (t.params || []).map(p => p.name).join(' ')]
        .join(' ').toLowerCase().includes(needle));
      shown += tools.length;
      if (!tools.length) return '';
      const rows = tools.map(t => {
        const [lbl, cls] = ACCESS[t.access] || [t.access, ''];
        const params = (t.params || []).map(p => p.required ? `<b>${esc(p.name)}*</b>` : esc(p.name)).join(', ');
        return `<div class="tl-tool"><span class="tl-name">${esc(t.name)}</span><span class="tl-tag ${cls}">${esc(lbl)}</span>` +
          (t.description ? `<p class="tl-desc">${esc(t.description)}</p>` : '') +
          (params ? `<div class="tl-params">${params}</div>` : '') +
          (t.protection ? `<div class="tl-guard">⚠ ${esc(t.protection)}</div>` : '') + '</div>';
      }).join('');
      return `<details class="tl-srv" ${needle || (data.servers || []).length <= 3 ? 'open' : ''}><summary><b>${esc(s.server)}</b>` +
        `<span class="tl-n">${tools.length} tools</span><span class="sub">${esc(s.description || '')}</span></summary>` +
        `<div class="tl-list">${rows}</div></details>`;
    }).join('');
    list.innerHTML = blocks || '<div class="card"><p class="sub">Ninguna tool coincide con el filtro.</p></div>';
    count.textContent = `${shown} de ${data.total} tools · modo ${data.mode}`;
  };
  const load = async () => {
    list.innerHTML = '<p class="sub">Cargando…</p>';
    try { data = await api('/api/gateway/tools'); } catch (e) { data = { online: false, message: 'No se pudo consultar el gateway: ' + e.message }; }
    paint();
  };
  qbox.addEventListener('input', debounce(paint, 120));
  root.querySelector('#tools-refresh').addEventListener('click', load);
  load();
}

/* ------------- Tools AtlasGeo-AI: tools reutilizables de cada programa, importarlas y quitarlas ------------- */
const AT_PROGRAMS = {
  qgis: { mono: 'QG', where: 'Caja de Processing › AtlasGeo-AI' },
  arcgispro: { mono: 'AP', where: 'Catálogo › AtlasGeo-AI.pyt' },
  metashape: { mono: 'MS', where: 'Menú AtlasGeo-AI › Tools' },
  rustgis: { mono: 'RG', where: 'Plugins › AtlasGeo-AI' },
  colab: { mono: 'CO', where: 'Pestaña Colab › Herramienta' },
};
// Tipo de parametro en palabras del usuario (las capas y archivos los marca el servidor con `data`).
const AT_KIND_LABELS = { field: 'campo', Field: 'campo', numericField: 'campo numerico', number: 'numero', Number: 'numero',
  float: 'numero', int: 'numero entero', GPDouble: 'numero', GPLong: 'numero entero', text: 'texto', str: 'texto',
  String: 'texto', GPString: 'texto', bool: 'si / no', Boolean: 'si / no', GPBoolean: 'si / no', choice: 'una opcion',
  Enum: 'una opcion' };
const atPlaceholder = (p, usesData) => {
  if (usesData) return 'ruta del archivo, o elige uno o una capa de una base';
  const kind = AT_KIND_LABELS[p.kind] || '';
  if (kind.startsWith('campo')) return 'nombre del campo, p. ej. POBTOTAL';
  if (kind.startsWith('numero')) return 'un numero';
  if (kind === 'si / no') return 'true o false';
  return 'valor';
};
const atIcon = (name) => `<span class="material-symbols-outlined" aria-hidden="true">${name}</span>`;

async function initAtlasTools() {
  const root = $('#view');
  const grid = root.querySelector('#at-grid'), qbox = root.querySelector('#at-q');
  let data = null, sources = null;
  const programLabel = server => (data.servers || {})[server] || (data.listed_only || {})[server] || server;

  /* ---- lista: una tarjeta por programa, una fila por tool ---- */
  const matches = (t, needle) => !needle || [t.display_name, t.name, t.tool_id, t.group, t.description,
    (t.parameters || []).map(p => p.name).join(' ')].join(' ').toLowerCase().includes(needle);
  const paint = () => {
    if (!data) return;
    const needle = (qbox.value || '').trim().toLowerCase();
    grid.innerHTML = Object.entries({ ...(data.servers || {}), ...(data.listed_only || {}) }).map(([server, label]) => {
      const prog = AT_PROGRAMS[server] || { mono: label.slice(0, 2).toUpperCase(), where: '' };
      const all = (data.tools || []).filter(t => t.server === server);
      const tools = all.filter(t => matches(t, needle))
        .sort((a, b) => (a.group || '').localeCompare(b.group || '') || (a.display_name || '').localeCompare(b.display_name || ''));
      const rows = tools.map(t =>
        `<div class="at-row"><div class="at-row-name"><b title="${esc(t.display_name || t.name)}">${esc(t.display_name || t.name)}</b>` +
        (t.group ? `<span class="at-group">${esc(t.group)}</span>` : '') + '</div>' +
        `<button class="icon-btn" data-at-info="${esc(server)}|${esc(t.tool_id)}" title="Detalles" aria-label="Detalles de ${esc(t.display_name || t.name)}">${atIcon('info')}</button>` +
        `<button class="icon-btn at-del" data-at-del="${esc(server)}|${esc(t.tool_id)}" title="Quitar" aria-label="Quitar ${esc(t.display_name || t.name)}">${atIcon('close')}</button></div>`
      ).join('');
      const empty = all.length
        ? 'Ninguna tool de este programa coincide con la busqueda.'
        : 'Aun no hay tools. Atlas las crea cuando un proceso se va a repetir, o importalas con «Importar tool».';
      return `<section class="at-prog" style="--pc:var(--at-${esc(server)})">` +
        `<div class="at-prog-head"><span class="at-mono">${esc(prog.mono)}</span><div class="at-prog-title">` +
        `<b>${esc(label)}</b><span>${esc(prog.where)}</span></div><span class="at-count">${all.length}</span></div>` +
        `<div class="at-rows">${rows || `<p class="at-empty">${empty}</p>`}</div></section>`;
    }).join('');
    grid.querySelectorAll('[data-at-info]').forEach(b => b.addEventListener('click', () => showDetail(...b.dataset.atInfo.split('|'))));
    grid.querySelectorAll('[data-at-del]').forEach(b => b.addEventListener('click', () => askRemove(...b.dataset.atDel.split('|'))));
  };
  const load = async () => {
    try { data = await api('/api/atlas-tools'); }
    catch (e) { grid.innerHTML = `<p class="at-empty">No se pudieron leer las tools: ${esc(e.message)}</p>`; return; }
    paint();
  };
  const findTool = (server, toolId) => (data.tools || []).find(t => t.server === server && t.tool_id === toolId);

  /* ---- detalle de una tool ---- */
  const showDetail = (server, toolId) => {
    const t = findTool(server, toolId);
    if (!t) return;
    const params = (t.parameters || []).map(p =>
      `<tr><td><code>${esc(p.name)}</code></td><td>${esc(p.type || '')}</td>` +
      `<td>${p.optional ? '<span class="at-opt">opcional</span>' : '<span class="at-req">obligatorio</span>'}</td>` +
      `<td>${esc(p.description || '')}</td></tr>`).join('');
    openModal(`<div class="at-modal"><h3>${esc(t.display_name || t.name)}</h3>` +
      `<div class="at-meta"><span>${esc(programLabel(server))}</span>` +
      (t.group ? `<span>Grupo: ${esc(t.group)}</span>` : '') + `<span>${esc(t.tool_id)}</span></div>` +
      (t.description ? `<p class="at-desc">${esc(t.description)}</p>` : '') +
      '<h4>Parametros</h4>' + (params
        ? `<table class="at-ptable"><thead><tr><th>Nombre</th><th>Tipo</th><th></th><th>Para que sirve</th></tr></thead><tbody>${params}</tbody></table>`
        : '<p class="at-opt">Sin parametros.</p>') +
      `<h4>Como la usa Atlas</h4><code class="at-code">${esc(t.run_with || '')}</code>` +
      (t.path ? `<div class="at-file">${esc(t.path)}</div>` : '') +
      `<div class="at-foot"><button class="danger sm" id="at-detail-del">${atIcon('delete')} Quitar</button>` +
      '<button class="ghost sm" id="at-detail-close">Cerrar</button></div></div>', 'wide');
    $('#at-detail-close').addEventListener('click', closeModal);
    $('#at-detail-del').addEventListener('click', () => askRemove(server, toolId));
  };

  /* ---- quitar ---- */
  const askRemove = (server, toolId) => {
    const t = findTool(server, toolId);
    if (!t) return;
    openModal(`<div class="at-modal"><h3>Quitar «${esc(t.display_name || t.name)}»</h3>` +
      `<p class="at-desc">Deja de aparecer en la caja AtlasGeo-AI de ${esc(programLabel(server))} y Atlas ` +
      'ya no la usara. Su codigo se conserva en <code>_versions/</code> por si lo necesitas.</p>' +
      '<div class="at-foot"><button class="ghost sm" id="at-rm-no">Cancelar</button>' +
      `<button class="danger sm" id="at-rm-yes">${atIcon('delete')} Quitar tool</button></div></div>`);
    $('#at-rm-no').addEventListener('click', closeModal);
    $('#at-rm-yes').addEventListener('click', async () => {
      closeModal();
      const { ok, d } = await postJson('/api/atlas-tools/remove', { tool_id: toolId, server });
      toast(ok ? `Quitada: ${t.display_name || t.name}` : (d.error || 'No se pudo quitar'), !ok);
      if (ok) load();
    });
  };

  /* ---- importar: archivo -> datos de prueba -> probar y guardar ---- */
  const loadSources = async () => {
    if (!sources) { try { sources = await api('/api/wfe/sources'); } catch (e) { sources = { spatial_db: [], postgis: [] }; } }
    return sources;
  };
  const openImport = () => {
    openModal('<div class="at-modal"><h3>Importar una tool</h3>' +
      '<p class="at-desc">Trae un <code>.py</code> que te pasaron o que escribiste. AtlasGeo lo ejecuta una vez con datos de ' +
      'prueba en su programa y solo lo guarda si funciona.</p><div class="at-steps">' +
      '<div class="at-step" id="at-s1"><div class="at-step-h"><span class="at-step-n">1</span>Archivo de la tool</div>' +
      '<p class="at-step-help">El archivo se llama como la tool, p. ej. <code>area_por_clase.py</code>.</p>' +
      '<div class="at-filebar"><input id="at-path" placeholder="Ruta del archivo .py" spellcheck="false">' +
      `<button class="ghost sm" id="at-pick">${atIcon('folder_open')} Elegir</button></div><div id="at-found"></div></div>` +
      '<div class="at-step off" id="at-s2"><div class="at-step-h"><span class="at-step-n">2</span>Datos de prueba</div>' +
      '<p class="at-step-help" id="at-s2-help"></p><div class="at-params" id="at-params"></div>' +
      '</div>' +
      '<div class="at-step off" id="at-s3"><div class="at-step-h"><span class="at-step-n">3</span>Probar y guardar</div>' +
      '<label class="at-trust"><input type="checkbox" id="at-trust"> Es codigo que correra en mi PC con mis permisos y viene de una fuente de confianza.</label>' +
      '<label class="at-trust"><input type="checkbox" id="at-over"> Si ya existe una tool con ese nombre, reemplazarla (la anterior se archiva).</label>' +
      '<div id="at-banner"></div>' +
      '<div class="at-foot"><button class="ghost sm" id="at-cancel">Cancelar</button>' +
      `<button class="primary sm" id="at-run" disabled>${atIcon('play_arrow')} Probar y guardar</button></div></div>` +
      '</div></div>', 'wide');
    const m = id => $('#modal').querySelector(id);
    let info = null;
    const banner = (text, cls) => { m('#at-banner').innerHTML = text ? `<div class="at-banner ${cls}">${esc(text)}</div>` : ''; };
    const syncRun = () => { m('#at-run').disabled = !(info && m('#at-trust').checked); };

    const paramRow = (p) => {
      const row = document.createElement('div');
      row.className = 'at-param';
      const usesData = !!p.data;
      const kind = p.data ? 'capa o archivo' : (AT_KIND_LABELS[p.kind] || p.kind);
      const hint = p.required === false
        ? `opcional${p.default !== undefined ? ' · vacio = ' + JSON.stringify(p.default) : ''}` : 'obligatorio';
      row.innerHTML = '<div class="at-param-label">' + `<b>${esc(p.label && p.label !== p.name ? p.label : p.name)}</b>` +
        (p.label && p.label !== p.name ? `<small><code>${esc(p.name)}</code></small>` : '') +
        `<small>${esc([kind, hint].filter(Boolean).join(' · '))}</small>` +
        (p.description ? `<small>${esc(p.description)}</small>` : '') + '</div>' +
        `<input class="at-val" placeholder="${esc(atPlaceholder(p, usesData))}" spellcheck="false">` +
        '<div class="at-param-src">' +
        (usesData ? `<button class="icon-btn at-src-file" type="button" title="Elegir archivo" aria-label="Elegir archivo">${atIcon('folder_open')}</button>` : '') +
        (usesData ? `<button class="icon-btn at-src-db" type="button" title="Capa de una base de datos" aria-label="Capa de una base de datos">${atIcon('database')}</button>` : '') +
        '</div>';
      row.dataset.name = p.name;
      row.dataset.required = p.required === false ? '0' : '1';
      const fileBtn = row.querySelector('.at-src-file');
      if (fileBtn) fileBtn.addEventListener('click', async () => {
        const paths = await openFilePicker({ title: 'Dato de prueba: ' + (p.label || p.name), multiselect: false });
        if (paths && paths.length) row.querySelector('.at-val').value = String(paths[0]);
      });
      const del = row.querySelector('.at-src-del');
      if (del) del.addEventListener('click', () => row.remove());
      const dbBtn = row.querySelector('.at-src-db');
      if (dbBtn) dbBtn.addEventListener('click', () => toggleDb(row));
      m('#at-params').appendChild(row);
    };

    const toggleDb = async (row) => {
      const open = row.querySelector('.at-db');
      if (open) { open.remove(); return; }
      const src = await loadSources();
      const opts = [...(src.spatial_db || []).map(n => `<option value="spatial_db|${esc(n)}">${esc(n)} · SpatiaLite/GeoPackage</option>`),
                    ...(src.postgis || []).map(n => `<option value="postgis|${esc(n)}">${esc(n)} · PostGIS</option>`)].join('');
      const panel = document.createElement('div');
      panel.className = 'at-db';
      panel.innerHTML = opts
        ? `<select class="at-db-base"><option value="">Base de datos…</option>${opts}</select>` +
          '<select class="at-db-layer" disabled><option value="">Capa…</option></select>' +
          '<button class="ghost sm at-db-use" type="button" disabled>Usar capa</button><p class="sub at-db-msg"></p>'
        : '<p class="sub">No hay bases registradas. Registralas en Datos › Bases de datos.</p>';
      row.appendChild(panel);
      if (!opts) return;
      const base = panel.querySelector('.at-db-base'), layer = panel.querySelector('.at-db-layer');
      const use = panel.querySelector('.at-db-use'), msg = panel.querySelector('.at-db-msg');
      base.addEventListener('change', async () => {
        layer.disabled = use.disabled = true;
        layer.innerHTML = '<option value="">Capa…</option>';
        if (!base.value) return;
        const [source, name] = base.value.split('|');
        msg.textContent = 'Leyendo capas…';
        try {
          const d = await api(`/api/wfe/layers?source=${encodeURIComponent(source)}&name=${encodeURIComponent(name)}`);
          layer.innerHTML += (d.layers || []).map(l => `<option value="${esc(l.table)}">${esc(l.table)}${l.type ? ' · ' + esc(l.type) : ''}</option>`).join('');
          layer.disabled = false;
          msg.textContent = (d.layers || []).length ? '' : 'Esta base no tiene capas con geometria.';
        } catch (e) { msg.textContent = 'No se pudieron leer sus capas: ' + e.message; }
      });
      layer.addEventListener('change', () => { use.disabled = !layer.value; });
      use.addEventListener('click', async () => {
        const [source, name] = base.value.split('|');
        use.disabled = true;
        msg.textContent = 'Preparando la capa para la prueba…';
        const { ok, d } = await postJson('/api/atlas-tools/test-layer', { source, name, table: layer.value,
                                                                           server: m('#at-server').value });
        if (!ok) { msg.textContent = d.error || 'No se pudo copiar la capa'; use.disabled = false; return; }
        row.querySelector('.at-val').value = d.path;
        panel.remove();
        toast(d.copied ? `Capa de prueba lista: ${d.features} entidades de ${d.source} (copia temporal, se borra al terminar)`
                       : `Capa de prueba: ${d.source} (se lee directo de la base)`);
      });
    };

    const fillParams = () => {
      m('#at-params').innerHTML = '';
      const server = m('#at-server') ? m('#at-server').value : info.server;
      const declared = info.parameters;
      if (server === 'metashape') {
        paramRow({ name: 'project', kind: 'path', data: true, label: 'Proyecto .psx', description: 'Se abre en solo lectura: no cambia.' });
        paramRow({ name: 'chunk', kind: 'text', label: 'Chunk', required: false, default: 'el activo' });
      }
      declared.forEach(paramRow);
      m('#at-s2-help').textContent = declared.length || server === 'metashape'
        ? 'La tool se ejecuta una vez con estos valores. Una capa puede venir de un archivo o de una base registrada; los opcionales vacios usan su valor por defecto.'
        : 'Esta tool no tiene parametros de entrada: se prueba tal cual.';
    };

    const inspect = async (server) => {
      const path = m('#at-path').value.trim();
      if (!path) return;
      m('#at-found').innerHTML = '<div class="at-found">Revisando el archivo…</div>';
      const { ok, d } = await postJson('/api/atlas-tools/inspect', { path, server: server || '' });
      ['#at-s2', '#at-s3'].forEach(id => m(id).classList.toggle('off', !ok));
      if (!ok) { info = null; m('#at-found').innerHTML = `<div class="at-banner err">${esc(d.error || 'No se pudo revisar el archivo')}</div>`; syncRun(); return; }
      info = d;
      const programs = Object.entries((data && data.servers) || {}).map(([k, v]) =>
        `<option value="${esc(k)}" ${k === d.server ? 'selected' : ''}>${esc(v)}</option>`).join('');
      m('#at-found').innerHTML = `<div class="at-found">${atIcon('check_circle')}<b>${esc(d.name)}</b> para ` +
        `<select id="at-server" aria-label="Programa">${programs}</select>` +
        `<span class="at-opt">${d.lines} lineas · usa ${esc(d.imports.join(', ') || 'solo Python')}</span></div>`;
      m('#at-server').addEventListener('change', e => inspect(e.target.value));
      banner('', '');
      fillParams();
      syncRun();
    };

    const collect = () => {
      const values = {}, missing = [];
      m('#at-params').querySelectorAll('.at-param').forEach(r => {
        const key = r.dataset.name, raw = r.querySelector('.at-val').value.trim();
        if (!raw) { if (r.dataset.required === '1') missing.push(key); return; }
        try { values[key] = JSON.parse(raw); } catch (e) { values[key] = raw; }
      });
      return { values, missing };
    };

    m('#at-pick').addEventListener('click', async () => {
      const paths = await openFilePicker({ title: 'Tool de AtlasGeo-AI (.py)', filter: 'Python|*.py', multiselect: false });
      if (paths && paths.length) { m('#at-path').value = String(paths[0]); inspect(); }
    });
    m('#at-path').addEventListener('change', () => inspect());
    m('#at-trust').addEventListener('change', syncRun);
    m('#at-cancel').addEventListener('click', closeModal);
    m('#at-run').addEventListener('click', async () => {
      const { values, missing } = collect();
      if (missing.length) return banner(`Falta el dato de prueba de: ${missing.join(', ')}.`, 'err');
      const run = m('#at-run');
      run.disabled = true;
      banner('Probando la tool en su programa… puede tardar si el programa se abre sin ventana.', 'busy');
      const { ok, d } = await postJson('/api/atlas-tools/import', { path: info.path, server: m('#at-server').value,
        test_parameters: values, overwrite: m('#at-over').checked, confirmed: true });
      if (!ok) { banner('No se guardo. ' + (d.error || ''), 'err'); syncRun(); return; }
      const card = d.card || {};
      banner(`Guardada: ${card.display_name || info.name}${card.group ? ' (grupo ' + card.group + ')' : ''}.` +
        (d.rustgis_notice ? '\n' + d.rustgis_notice : ''), 'ok');
      toast('Tool importada: ' + (card.display_name || info.name));
      m('#at-cancel').textContent = 'Cerrar';
      load();
    });
  };

  qbox.addEventListener('input', debounce(paint, 120));
  root.querySelector('#at-refresh').addEventListener('click', load);
  root.querySelector('#at-import').addEventListener('click', openImport);
  load();
}

/* ------------- Supabase a traves de AtlasGeo: token + proyecto ------------- */
async function initSupabaseMcp(root) {
  const q = id => root.querySelector(id);
  const msg = q('#sm-msg');
  if (!msg) return;
  const post = async (url, body) => {
    const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                 body: JSON.stringify(body || {}) });
    let d = {};
    try { d = await r.json(); } catch (e) { /* noop */ }
    return { ok: r.ok, d };
  };
  const paint = st => {
    q('#sm-ref').value = st.project_ref || '';
    q('#sm-write').checked = !!st.allow_write;
    q('#sm-token').value = '';
    msg.innerHTML = st.ready
      ? `<span class="sb-dot ok"></span>Conectado · <code>${esc(st.project_ref)}</code> · ` +
        `${st.allow_write ? 'lectura y escritura' : 'solo lectura'}`
      : '<span class="sb-dot"></span>Sin configurar' + (st.token_set ? ' · falta el ID del proyecto' : '');
  };
  const refresh = async () => { try { paint(await api('/api/supabase-mcp')); } catch (e) { msg.textContent = 'No se pudo leer el estado.'; } };
  q('#sm-save').addEventListener('click', async () => {
    const { ok, d } = await post('/api/supabase-mcp', {
      token: q('#sm-token').value, project_ref: q('#sm-ref').value, allow_write: q('#sm-write').checked });
    if (!ok) { toast(d.error || 'No se pudo guardar', true); return; }
    toast(d.reloaded ? 'Guardado y gateway recargado' : 'Guardado (se aplicará al reiniciar el gateway)');
    paint(d);
  });
  q('#sm-test').addEventListener('click', async () => {
    msg.textContent = 'Probando conexión…';
    const { ok, d } = await post('/api/supabase-mcp/test');
    if (!ok) { msg.textContent = ''; toast(d.error || 'La conexión falló', true); await refresh(); return; }
    toast(`Conexión correcta: ${d.tools} herramientas`);
    await refresh();
    msg.innerHTML += ` · ${d.tools} herramientas`;
  });
  q('#sm-clear').addEventListener('click', async () => {
    const { ok, d } = await post('/api/supabase-mcp/clear');
    toast(ok ? 'Supabase quitado de AtlasGeo' : (d.error || 'No se pudo quitar'), !ok);
    refresh();
  });
  refresh();
}

/* ------------- Supabase: pegar el JSON del MCP y configurar un cliente LLM ------------- */
async function initMcpConnect(root) {
  const q = id => root.querySelector(id);
  const sel = q('#mc-client'), msg = q('#mc-msg'), list = q('#mc-list');
  if (!sel) return;
  const post = async (url, body) => {
    const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                 body: JSON.stringify(body || {}) });
    let d = {};
    try { d = await r.json(); } catch (e) { /* noop */ }
    return { ok: r.ok, d };
  };
  const drawList = conns => {
    const rows = [];
    Object.entries(conns || {}).forEach(([name, c]) => {
      Object.entries(c.clients || {}).forEach(([client, v]) => {
        const e = v.entry || {};
        const where = e.url || e.httpUrl || e.serverUrl || (e.command ? [].concat(e.command).join(' ') : '');
        rows.push(`<tr><td><b>${esc(name)}</b></td><td>${esc(client)}</td><td><code>${esc(where)}</code></td>` +
          `<td><button class="danger sm" data-mc-del="${esc(name)}" data-mc-client="${esc(client)}">Quitar</button></td></tr>`);
      });
    });
    list.innerHTML = rows.length
      ? `<table><tr><th>Conexión</th><th>Cliente</th><th>Destino</th><th></th></tr>${rows.join('')}</table>`
      : '';
    list.querySelectorAll('[data-mc-del]').forEach(b => b.addEventListener('click', async () => {
      const { ok, d } = await post('/api/mcp-disconnect', { name: b.dataset.mcDel, client: b.dataset.mcClient });
      toast(ok ? 'Conexión quitada' : (d.error || 'No se pudo quitar'), !ok);
      refresh();
    }));
  };
  const refresh = async () => {
    try { drawList((await api('/api/mcp-connections')).connections); } catch (e) { list.textContent = ''; }
  };
  try {
    const { clients } = await api('/api/mcp-clients');
    sel.innerHTML = '<option value="">— elige tu cliente —</option>' + clients.map(c =>
      `<option value="${esc(c.name)}">${esc(c.label)}${c.installed ? '' : ' (no detectado)'}` +
      `${c.writable ? '' : ' · copia manual'}</option>`).join('');
    const saved = (typeof lsGet === 'function') ? lsGet('mc-client') : '';
    if (saved && clients.some(c => c.name === saved)) sel.value = saved;
  } catch (e) { sel.innerHTML = '<option value="">No se pudo leer la lista de clientes</option>'; }
  sel.addEventListener('change', () => { try { if (typeof lsSet === 'function') lsSet('mc-client', sel.value); } catch (e) { /* noop */ } });
  q('#mc-save').addEventListener('click', async () => {
    msg.textContent = '';
    const { ok, d } = await post('/api/mcp-connect', { client: sel.value, json: q('#mc-json').value, name: q('#mc-name').value });
    if (!ok) { toast(d.error || 'No se pudo configurar', true); msg.textContent = d.error || d.motivo || ''; return; }
    if (d.estado === 'manual') {
      msg.textContent = d.motivo || 'Este cliente no se puede escribir automáticamente: copia la configuración a mano.';
      toast('Revisa el mensaje: configuración manual', true);
    } else {
      msg.innerHTML = `<span class="sb-dot ok"></span>Listo. Reinicia tu cliente LLM para cargar el MCP.`;
      q('#mc-json').value = '';
      toast('Cliente configurado');
    }
    refresh();
  });
  refresh();
}

async function initGee() {
  if (_geeAoi) { try { _geeAoi.destroy(); } catch (e) { /* mapa ya retirado */ } _geeAoi = null; }
  const root = $('#view');
  const q = id => root.querySelector(id) || document.querySelector(id);
  // initGee sirve a DOS vistas: «Teledetección > Earth Engine» (mapa y editor) y «Sistema > Configuración»
  // (cuenta de Google, proyecto, cliente JS y repositorio). Cada una trae solo sus elementos.
  const hasMap = !!q('#gee-map'), hasConn = !!q('#gee-login');
  const tabsBar = $('#tabs');                         // el estado de GEE va en la misma fila que las pestañas
  if (tabsBar && !tabsBar.hidden && !document.querySelector('.gee-tabrow') && q('#gee-bar')) {
    const row = document.createElement('div');
    row.className = 'gee-tabrow';
    tabsBar.parentNode.insertBefore(row, tabsBar);
    row.appendChild(tabsBar); row.appendChild(q('#gee-bar'));
  }
  const post = async (url, body) => {
    const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                 body: JSON.stringify(body || {}) });
    let d = {};
    try { d = await r.json(); } catch (e) { /* noop */ }
    return { ok: r.ok, status: r.status, d };
  };
  let changingProject = false;

  /* ---------------- conexión (solo en la vista Configuración) ---------------- */
  if (hasConn) {
  const render = st => {
    const done = { login: st.logged_in, project: !!st.project, verified: st.verified };
    const order = ['login', 'project', 'verified'];
    const now = order.find(k => !done[k]);
    root.querySelectorAll('.gee-step').forEach(el => {
      const k = el.dataset.step;
      el.classList.toggle('done', !!done[k]);
      el.classList.toggle('now', k === now);
    });
    let msg;
    if (!st.installed) msg = st.next_step;
    else if (!st.logged_in) msg = st.login_pending ? 'Esperando que termines en el navegador…' : 'Conecta tu cuenta de Google para empezar.';
    else if (!st.project) msg = 'Indica el ID de tu proyecto de Google Cloud.';
    else if (!st.verified) msg = 'Verifica el proyecto para poder calcular.';
    else msg = `Conectado · proyecto <b>${esc(st.project)}</b> · <a href="#" id="gee-change-project">cambiar proyecto</a>`;
    q('#gee-status').innerHTML = st.ready ? msg : esc(msg);
    const pill = q('#gee-pill');
    if (pill) {
      pill.textContent = st.ready ? 'Conectado · ' + st.project : (st.logged_in ? 'Falta verificar' : 'Sin conexión');
      pill.className = 'badge ' + (st.ready ? 'ok' : 'off');
    }
    const inp = q('#gee-project');
    if (inp && !inp.value && st.project) inp.value = st.project;
    q('#gee-project-row').classList.toggle('hidden', st.ready && !changingProject);
    q('#gee-login').classList.toggle('hidden', st.logged_in);
    q('#gee-relogin').classList.toggle('hidden', !st.logged_in);
    q('#gee-logout').classList.toggle('hidden', !st.logged_in);
  };
  const refresh = async () => {
    try { const st = await api('/api/gee/status'); render(st); return st; }
    catch (e) { q('#gee-status').textContent = 'No se pudo leer el estado: ' + e.message; return null; }
  };
  const watchLogin = () => {                          // sondea hasta que aparezca la sesión (máx. 3 min)
    clearInterval(_geeTimer);
    const t0 = Date.now();
    _geeTimer = setInterval(async () => {
      if (!q('#gee-status') || Date.now() - t0 > 180000) { clearInterval(_geeTimer); return; }
      const st = await refresh();
      if (st && st.logged_in) { clearInterval(_geeTimer); toast('Sesión de Google iniciada'); }
    }, 2500);
  };
  const login = async force => {
    const { ok, d } = await post('/api/gee/login', { force });
    if (!ok) { toast(d.error || 'No se pudo iniciar sesión', true); return false; }
    if (d.already_logged_in) { toast('Ya hay una sesión de Google'); await refresh(); return true; }
    toast('Se abrió la página de Google en tu navegador');
    await refresh(); watchLogin();
    return true;
  };
  q('#gee-login').addEventListener('click', () => login(false));
  q('#gee-relogin').addEventListener('click', () => login(true));
  q('#gee-logout').addEventListener('click', async () => {
    const { ok, d } = await post('/api/gee/logout');
    toast(ok ? 'Sesión cerrada' : (d.error || 'Error'), !ok); refresh();
  });
  const refreshJs = async () => {
    const lbl = q('#gee-js-status'), btn = q('#gee-install-js');
    if (!lbl || !btn) return;
    try {
      const js = await api('/api/gee/js');
      lbl.textContent = js.installed ? 'Instalado' : (js.node && js.npm ? 'No instalado' : 'Falta Node.js (nodejs.org)');
      btn.classList.toggle('hidden', !!js.installed);
      btn.disabled = !(js.node && js.npm);
    } catch (e) { lbl.textContent = 'No se pudo leer el estado'; }
  };
  q('#gee-install-js').addEventListener('click', async () => {
    const btn = q('#gee-install-js'); btn.disabled = true;
    q('#gee-js-status').textContent = 'Instalando con npm… puede tardar un minuto';
    const { ok, d } = await post('/api/gee/install-js');
    toast(ok ? (d.message || 'Cliente JS instalado') : (d.error || 'No se pudo instalar'), !ok);
    await refreshJs();
  });
  refreshJs();
  q('#gee-status').addEventListener('click', e => {
    if (e.target.id === 'gee-change-project') {
      e.preventDefault(); changingProject = true; q('#gee-project-row').classList.remove('hidden');
    }
  });
  q('#gee-save-project').addEventListener('click', async () => {
    const project = q('#gee-project').value.trim();
    const s = await post('/api/gee/project', { project });
    if (!s.ok) { toast(s.d.error || 'Proyecto no válido', true); return; }
    toast('Verificando con Google…');
    const v = await post('/api/gee/verify', { project });
    toast(v.ok ? 'Earth Engine listo' : (v.d.error || 'No se pudo verificar'), !v.ok);
    if (v.ok) changingProject = false;
    refresh();
  });
  refresh().then(st => { if (st && st.login_pending) watchLogin(); });     // primer estado (y retoma un inicio de sesión a medias)
  }
  if (!hasMap) {                                      // vista Configuración: no hay mapa ni editor; solo el repositorio
    const rs = q('#gee-repo-status');
    if (rs && q('#gee-repo')) {
      const note = d => {
        if (!d.user) { rs.textContent = 'Aún no configuraste tu usuario del Code Editor.'; return; }
        const repos = d.repos ? ` · ${d.repos.length} repositorio(s): ${d.repos.join(', ')}` : '';
        rs.textContent = `Repositorio de tools: ${d.repo}${repos}${d.note ? ' · ' + d.note : ''}`;
      };
      api('/api/gee/scripts-repo').then(d => { q('#gee-repo').value = d.user || ''; note(d); }).catch(() => {});
      q('#gee-repo-save').addEventListener('click', async () => {
        const btn = q('#gee-repo-save'), label = btn.textContent;
        btn.disabled = true; btn.textContent = 'Consultando tus repositorios…';
        const { ok, d } = await post('/api/gee/scripts-repo', { user: q('#gee-repo').value });
        btn.disabled = false; btn.textContent = label;
        toast(ok ? 'Usuario guardado' : (d.error || 'No válido'), !ok);
        if (ok) { q('#gee-repo').value = d.user; note(d); }
      });
    }
    const shared = q('#gee-shared-list');
    if (shared) {                                     // repositorios que otros te compartieron (con su modo)
      const paintShared = async () => {
        let d;
        try { d = await api('/api/gee/shared-repos'); } catch (e) { shared.textContent = e.message; return; }
        const repos = d.repos || [];
        shared.innerHTML = repos.length
          ? repos.map(r => `<div style="display:flex;gap:8px;align-items:center;margin-top:4px"><code>${esc(r.repo)}</code>` +
              `<span>${r.write ? 'escritura' : 'lectura'}</span>` +
              `<button class="btn ghost" data-shared-rm="${esc(r.repo)}">Quitar</button></div>`).join('')
          : 'Aún no registraste repositorios compartidos.';
        shared.querySelectorAll('[data-shared-rm]').forEach(b => b.addEventListener('click', async () => {
          const { ok, d: res } = await post('/api/gee/shared-repos/remove', { repo: b.dataset.sharedRm });
          toast(ok ? 'Quitado ' + b.dataset.sharedRm : (res.error || 'No se pudo quitar'), !ok);
          paintShared();
        }));
      };
      q('#gee-shared-add').addEventListener('click', async () => {
        const btn = q('#gee-shared-add'), label = btn.textContent;
        btn.disabled = true; btn.textContent = 'Comprobando acceso…';
        const { ok, d } = await post('/api/gee/shared-repos', { repo: q('#gee-shared-repo').value,
                                                               write: q('#gee-shared-mode').value === 'write' });
        btn.disabled = false; btn.textContent = label;
        toast(ok ? `Registrado ${d.followed} (${d.write ? 'escritura' : 'lectura'}); scripts leídos: ${(d.tracked || {}).read || 0}`
                 : (d.error || 'No se pudo registrar'), !ok);
        if (ok) { q('#gee-shared-repo').value = ''; paintShared(); }
      });
      paintShared();
    }
    return;
  }

  /* ---------------- área de interés (mapa + archivo) + asset ---------------- */
  let haveAoi = false, aoiName = '';
  const paintAoi = aoi => {
    const info = q('#gee-region-info');
    haveAoi = !!aoi; aoiName = aoi ? (aoi.name || (aoi.kind === 'drawn' ? 'dibujada' : 'archivo')) : ''; paintActive();
    if (!aoi) { info.textContent = 'Aún no hay área activa.'; return; }
    const label = aoi.kind === 'drawn' ? 'Área dibujada' : 'Archivo ' + esc(aoi.name || '');
    const b = aoi.bbox || [];
    info.innerHTML = `<b>Área activa:</b> ${label} · ${aoi.features || 1} polígono(s)` +
      (aoi.area_km2 ? ` · ${aoi.area_km2} km²` : '') +
      (b.length === 4 ? ` · O ${b[0]}, S ${b[1]}, E ${b[2]}, N ${b[3]}` : '') +
      `<br><span class="sub">El LLM la recibe con <code>gee_status → ui_context</code>.</span>`;
  };
  let drawTimer = null;
  const wsNow = () => (q('#gee-ws-target') || {}).value || '';   // el AOI y el asset son DEL workspace elegido
  try {
    await loadAoiPicker();
    _geeAoi = await AtlasAoi.create(q('#gee-map'), {
      onAssetArea: (geometry, label) => useArea(geometry, label),   // poligono de un asset -> area activa
      onChange: geom => {
        clearTimeout(drawTimer);
        drawTimer = setTimeout(async () => {
          if (!geom) { await fetch('/api/gee/aoi?workspace=' + encodeURIComponent(wsNow()), { method: 'DELETE' }); paintAoi(null); return; }
          const { ok, d } = await post('/api/gee/aoi', { geometry: geom, workspace: q('#gee-ws-target').value, name: q('#gee-aoi-name').value.trim() });
          if (!ok) { toast(d.error || 'No se pudo guardar el área', true); return; }
          paintAoi({ kind: 'drawn', name: q('#gee-aoi-name').value.trim() || 'aoi_dibujada', bbox: d.bbox, area_km2: d.area_km2, features: d.features });
          loadWorkspaceFiles();
          toast('Área guardada en el workspace «' + d.workspace + '» y activa');
        }, 250);
      },
    });
  } catch (e) {
    q('#gee-map').innerHTML = `<div class="empty">${esc(e.message)}. Puedes cargar un archivo de polígonos.</div>`;
  }
  const useFile = (d, path) => {
    paintAoi({ kind: 'file', name: d.name, bbox: d.bbox, area_km2: d.area_km2, features: d.features, path });
    if (_geeAoi && d.geometry) _geeAoi.setReference(d.geometry);
  };
  let wsFirst = true;
  const KEEP = { ws: 'gee-map-ws', db: 'gee-map-db' };          // elecciones del mapa: duran la sesion del navegador
  const kept = key => { try { return JSON.parse(sessionStorage.getItem(key)); } catch (e) { return null; } };
  const keep = (key, val) => sessionStorage.setItem(key, JSON.stringify(val));
  let wsFiles = [];
  let localShow = 10;
  const paintLocal = () => {
    const box = q('#gee-ws-list');
    if (!box) return;
    const wsSel = (q('#gee-local-ws') || {}).value || '';
    const inWs = wsSel ? wsFiles.filter(f => f.workspace === wsSel) : wsFiles;
    const rows = pick(inWs, q('#gee-local-q').value);
    if (!wsFiles.length) { box.innerHTML = '<div class="empty">Sin assets locales.</div>'; return; }
    if (!inWs.length) { box.innerHTML = '<div class="empty">Este workspace no tiene archivos vectoriales.</div>'; return; }
    if (!rows.length) { box.innerHTML = '<div class="empty">Ningún asset coincide.</div>'; return; }
    const vis = rows.slice(0, localShow);
    box.innerHTML = vis.map(f => `<div class="gee-item" data-l-i="${wsFiles.indexOf(f)}" title="${esc(f.path)}">` +
      `<span class="ic">▱</span><span class="nm">${esc(f.name)}</span><span class="sub">${esc(f.workspace)}</span>` +
      `<button class="x" data-l-del="${wsFiles.indexOf(f)}" title="Eliminar del disco">✕</button></div>`).join('') +
      moreBtn(vis.length, rows.length) + `<p class="sub" style="margin:6px 0 0">${vis.length} de ${rows.length}</p>`;
    box.querySelectorAll('.gee-item').forEach(el => el.addEventListener('click', () => useLocal(wsFiles[+el.dataset.lI], el)));
    box.querySelectorAll('[data-l-del]').forEach(b => b.addEventListener('click', async ev => {
      ev.stopPropagation();
      const f = wsFiles[+b.dataset.lDel];
      const extra = /\.shp$/i.test(f.name) ? '\n(incluye sus archivos .dbf, .shx, .prj…)' : '';
      if (!window.confirm(`¿Eliminar ${f.name} del workspace «${f.workspace}»?${extra}\nSe borra del disco y no se puede deshacer.`)) return;
      try {
        await api('/api/gee/workspace-vectors?workspace=' + encodeURIComponent(f.workspace) + '&path=' + encodeURIComponent(f.path), { method: 'DELETE' });
        toast('Asset local eliminado');
        await loadWorkspaceFiles(); await loadCtx();
      } catch (e) { toast(e.message, true); }
    }));
    const more = box.querySelector('[data-more]');
    if (more) more.addEventListener('click', () => { localShow += 10; paintLocal(); });
  };
  q('#gee-local-q').addEventListener('input', () => { localShow = 10; paintLocal(); });
  q('#gee-local-ws').addEventListener('change', () => { localShow = 10; paintLocal(); });
  const useLocal = async (f, el) => {
    selectItem(el);
    const { ok, d } = await post('/api/gee/aoi/file', { path: f.abs_path, workspace: wsNow() || f.workspace });
    if (ok) { useFile(d, f.abs_path); toast('Área activa: ' + d.name); } else toast(d.error || 'No se pudo leer el archivo', true);
  };
  let wsRegistered = 0, wsActive = [];
  const applyWsGate = () => {                         // sin workspace elegido no se puede dibujar
    const has = !!q('#gee-ws-target').value;
    q('#gee-mp-sum').textContent = has ? q('#gee-ws-target').value : 'Elige workspace';
    if (_geeAoi) _geeAoi.setEnabled(has);
  };
  const loadWorkspaceFiles = async () => {
    try {
      const d = await api('/api/gee/workspace-vectors');
      const hint = q('#gee-ws-hint');
      const files = d.files || [];
      wsRegistered = d.registered || 0;
      wsActive = d.workspaces || [];
      wsFiles = files.map(f => ({ ...f, name: f.path.replace(/\\/g, '/').split('/').pop() })); localShow = PAGE_N;
      const lw = q('#gee-local-ws'), lwKeep = lw.value;       // combo: un workspace activo o todos
      lw.innerHTML = '<option value="">Todos los workspaces</option>' +
        (d.workspaces || []).map(n => `<option value="${esc(n)}">${esc(n)}</option>`).join('');
      lw.value = (d.workspaces || []).includes(lwKeep) ? lwKeep : '';
      paintLocal();
      hint.classList.toggle('hidden', files.length > 0);
      if (!files.length) {
        hint.textContent = (d.workspaces || []).length
          ? 'Tus workspaces activos no tienen archivos de polígonos. Agrégalos a la carpeta y reescanea el workspace, o dibuja un área.'
          : (wsRegistered > 0 ? 'Ningún workspace está activo: actívalo en Trabajo → Workspaces.'
                              : 'Aún no tienes un workspace: créalo y actívalo en Trabajo → Workspaces.');
      }
      const tgt = q('#gee-ws-target');
      const keep = tgt.value;
      tgt.innerHTML = '<option value="">Ninguno</option>' +
        (d.workspaces || []).map(n => `<option value="${esc(n)}">${esc(n)}</option>`).join('');
      if (wsFirst) {                                   // empieza en Ninguno salvo que ya se eligiera uno en esta sesion
        const chosen = kept(KEEP.ws);
        tgt.value = (d.workspaces || []).includes(chosen) ? chosen : '';
        wsFirst = false;
        applyWsGate();
        await loadCtx();
        return;
      } else if (keep) tgt.value = keep;
      applyWsGate();
    } catch (e) { /* noop */ }
  };
  q('#gee-ws-target').addEventListener('change', async () => {
    keep(KEEP.ws, q('#gee-ws-target').value);
    applyWsGate();
    if (_geeAoi) _geeAoi.clear();
    await loadCtx();                                  // cada workspace muestra SU area y SU asset
  });
  async function loadCtx() {                         // area + asset del workspace elegido (vacío si no hay)
    const ws = wsNow();
    q('#gee-asset').value = ''; paintAoi(null); paintActive();
    if (!ws) return;
    try {
      const ctx = await api('/api/gee/context?workspace=' + encodeURIComponent(ws));
      q('#gee-asset').value = ctx.asset || '';
      paintActive();
      if (ctx.aoi) {
        paintAoi(ctx.aoi);
        try {
          const { ok, d } = await post('/api/gee/aoi/file', { path: ctx.aoi.path, workspace: ws });
          if (ok && _geeAoi && d.geometry) _geeAoi.setReference(d.geometry);
        } catch (e) { /* el archivo pudo haberse borrado */ }
      }
    } catch (e) { /* sin contexto previo */ }
  }

  /* ---------------- código (editable; Run lo corre en Google y lo muestra en el visor) ---------------- */
  const editor = q('#gee-code-pre');
  let codeView = null;                                // colores y numeros de linea (static/js/code_editor.js)
  let dirty = _geeEd.dirty;                           // el usuario tocó el editor: no lo pisamos con código nuevo del LLM
  const setDirty = v => { dirty = v; _geeEd.dirty = v; };
  const syncBuf = () => { _geeEd.code = editor.value; _geeEd.name = q('#gee-script-name').value; };
  q('#gee-script-name').value = _geeEd.name;
  const paintCode = () => { editor.value = _geeEd.code || ''; };
  const openScript = s => {
    _geeEd.code = s.code;
    q('#gee-script-name').value = s.name;
    _geeEd.name = s.name; setDirty(false); paintCode();
  };
  try {
    await loadModule('/static/js/code_editor.js', 'AtlasCode');
    codeView = AtlasCode.attach(editor, { lang: 'js', onSave: () => saveScript() });
  } catch (e) { /* sin colores: el textarea sigue funcionando */ }
  editor.addEventListener('input', () => { syncBuf(); setDirty(true); });
  q('#gee-script-name').addEventListener('input', syncBuf);
  q('#gee-copy').addEventListener('click', async () => {
    try { await navigator.clipboard.writeText(editor.value); toast('Código copiado'); }
    catch (e) { toast('No se pudo copiar: selecciónalo manualmente', true); }
  });
  q('#gee-script-clear').addEventListener('click', () => {
    _geeEd.code = ''; q('#gee-script-name').value = ''; setDirty(false);
    paintCode(); syncBuf();
  });
  // código que el LLM ejecuta o ejecutó por última vez (temporal): se muestra si el editor no tiene cambios tuyos
  const showRunning = async () => {
    let d = {};
    try { d = await api('/api/gee/running'); } catch (e) { return; }
    const top = (d.running || [])[0];
    const seen = top && `${top.name}
${top.code}`;   // el mismo script corregido (otro codigo) se vuelve a mostrar
    if (!top || seen === _geeEd.lastRun || (dirty && editor.value.trim())) return;
    _geeEd.lastRun = seen;
    openScript(top);
  };
  clearInterval(_geeRunningTimer);
  _geeRunningTimer = setInterval(() => {
    if (!q('#gee-code-pre')) { clearInterval(_geeRunningTimer); return; }
    showRunning();
  }, 3000);

  /* ---------------- assets del usuario en Earth Engine (solo lectura) ---------------- */
  const ICON = { TABLE: '▱', IMAGE: '▦', IMAGE_COLLECTION: '▤', FOLDER: '▸' };
  let shownAsset = '';
  const paintActive = () => {
    const cur = q('#gee-asset').value.trim();              // lo que recibe el LLM: el area y el asset del workspace
    const parts = [aoiName && ['Área', aoiName], cur && ['Asset', cur.split('/').pop()]].filter(Boolean);
    q('#gee-asset-active').innerHTML = parts.length
      ? parts.map(([k, v]) => `<span class="gee-act-row"><span class="sub">${k}:</span> ${esc(v)}</span>`).join('')
      : 'ninguno';
    q('#gee-asset-active').title = [aoiName && 'Área: ' + aoiName, cur && 'Asset: ' + cur].filter(Boolean).join(' · ');
    q('#gee-asset-unuse').classList.toggle('hidden', !cur && !shownAsset && !haveAoi);
  };
  const selectItem = el => {
    root.querySelectorAll('.gee-item.sel').forEach(x => x.classList.remove('sel'));
    if (el) el.classList.add('sel');
  };
  const showAssetOnMap = async (id, el) => {
    if (!_geeAoi) { toast('El mapa aún no está listo', true); return; }
    selectItem(el);
    q('#gee-asset-layer-info').textContent = 'Cargando ' + id.split('/').pop() + '…';
    try {
      const d = await api('/api/gee/assets/preview?id=' + encodeURIComponent(id));
      _geeAoi.showAsset(d, id.split('/').pop());
      shownAsset = id;
      q('#gee-asset-layer-info').textContent = d.kind === 'vector'
        ? `${id.split('/').pop()}: ${d.shown} de ${d.count} geometrías` + (d.truncated ? ' (se dibujan las primeras)' : '')
        : `${id.split('/').pop()}: bandas ${(d.vis && d.vis.bands || []).join(', ')}`;
      await setActiveAsset(id);                       // lo que ves en el mapa es lo que recibe el LLM
    } catch (e) { shownAsset = ''; q('#gee-asset-layer-info').textContent = ''; toast(e.message, true); }
    paintActive();
  };
  const PAGE_N = 10;                                  // filas visibles; «Ver más» suma otras 10
  const moreBtn = (shown, total) => total > shown
    ? `<button class="btn sm gee-more" data-more>Ver más (${total - shown} restantes)</button>` : '';
  const pick = (rows, txt) => {
    const t = txt.trim().toLowerCase();
    return t ? rows.filter(r => r.name.toLowerCase().includes(t)) : rows;
  };
  let eeRows = [], eeShow = PAGE_N, eeTruncated = false;
  const paintEE = () => {
    const box = q('#gee-assets');
    const rows = pick(eeRows, q('#gee-ee-q').value);
    if (!eeRows.length) { box.innerHTML = '<div class="empty">No tienes assets en este proyecto.</div>'; return; }
    if (!rows.length) { box.innerHTML = '<div class="empty">Ningún asset coincide.</div>'; return; }
    const vis = rows.slice(0, eeShow);
    box.innerHTML = vis.map(a => `<div class="gee-item${a.usable ? '' : ' dim'}${a.id === shownAsset ? ' sel' : ''}" data-a-id="${esc(a.id)}" data-a-ok="${a.usable ? 1 : 0}" ` +
      `title="${esc(a.id)} · ${esc(a.kind)}"><span class="ic">${ICON[a.type] || '•'}</span><span class="nm">${esc(a.name)}</span>` +
      (a.type !== 'FOLDER' ? `<button class="x" data-a-del="${esc(a.id)}" title="Eliminar asset">✕</button>` : '') + '</div>').join('') +
      moreBtn(vis.length, rows.length) +
      `<p class="sub" style="margin:6px 0 0">${vis.length} de ${rows.length}` + (eeTruncated ? ' · hay más en tu cuenta: usa el buscador' : '') + '</p>';
    box.querySelectorAll('.gee-item[data-a-ok="1"]').forEach(el => el.addEventListener('click', () => showAssetOnMap(el.dataset.aId, el)));
    box.querySelectorAll('[data-a-del]').forEach(b => b.addEventListener('click', async ev => {
      ev.stopPropagation();
      if (!window.confirm('¿Eliminar el asset de Earth Engine?\n' + b.dataset.aDel + '\nNo se puede deshacer.')) return;
      try { await api('/api/gee/assets?id=' + encodeURIComponent(b.dataset.aDel), { method: 'DELETE' }); toast('Asset eliminado'); loadAssets(); }
      catch (e) { toast(e.message, true); }
    }));
    const more = box.querySelector('[data-more]');
    if (more) more.addEventListener('click', () => { eeShow += PAGE_N; paintEE(); });
  };
  const loadAssets = async () => {
    const box = q('#gee-assets');
    if (!box) return;
    box.innerHTML = '<div class="empty">Consultando Earth Engine…</div>';
    let d;
    try { d = await api('/api/gee/assets'); }
    catch (e) { box.innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
    q('#gee-assets-root').textContent = (d.roots && d.roots[0]) || '—';
    eeRows = d.assets || []; eeTruncated = !!d.truncated; eeShow = PAGE_N;
    paintEE();
  };
  q('#gee-ee-q').addEventListener('input', () => { eeShow = PAGE_N; paintEE(); });
  q('#gee-assets-refresh').addEventListener('click', loadAssets);
  const setActiveAsset = async asset => {
    if (!wsNow()) { toast('Elige un workspace (*) para dejar el asset activo para el LLM', true); paintActive(); return; }
    const { ok, d } = await post('/api/gee/asset', { asset, workspace: wsNow() });
    if (ok) q('#gee-asset').value = asset;
    else toast(d.error || 'Asset no válido', true);
    paintActive();
  };
  // Panel flotante del mapa: botones que despliegan su tarjeta (una a la vez) para no tapar el mapa.
  const mpCards = { '#gee-mp-toggle': '#gee-mp-box', '#gee-db-open': '#gee-db-pop' };
  const mpShow = card => Object.entries(mpCards).forEach(([btn, box]) => {
    const on = box === card && q(box).classList.contains('hidden');
    q(box).classList.toggle('hidden', !on);
    q(btn).classList.toggle('on', on);
  });
  q('#gee-mp-toggle').addEventListener('click', () => mpShow('#gee-mp-box'));

  // Capas del visor: vectores y rasters de los workspaces y capas de las bases registradas. Solo se ven (en memoria
  // del navegador); un poligono pasa a ser el AREA ACTIVA del workspace (la que recibe el LLM) solo si se pide.
  const useArea = async (geometry, label) => {
    const ws = wsNow();
    if (!ws) { toast('Elige primero un workspace (⚙) para guardar el área', true); mpShow('#gee-mp-box'); return; }
    const { ok, d } = await post('/api/gee/aoi', { geometry, workspace: ws, name: label });
    if (!ok) { toast(d.error || 'No se pudo usar como área', true); return; }
    _geeAoi.setReference(geometry);
    q('#gee-aoi-name').value = label;
    paintAoi({ kind: 'drawn', name: label, bbox: d.bbox, area_km2: d.area_km2, features: d.features, path: d.path });
    loadWorkspaceFiles();
    toast(`«${label}» es ahora el área activa de ${d.workspace} (${d.area_km2} km²)`);
  };
  const renderRaster = async (source, sym) => {
    const { ok, d } = await post('/api/map/raster', { ...source, ...sym });
    if (!ok) { toast(d.error || 'No se pudo dibujar el raster', true); return null; }
    return d;
  };
  let mapLayers = null;
  try {
    await loadModule('/static/js/map_layers.js', 'AtlasLayers');
    if (_geeAoi) mapLayers = AtlasLayers.create(_geeAoi.map, q('#gee-layers'), { onAoi: useArea, renderRaster });
  } catch (e) { toast(e.message, true); }

  // Vistas previas del LLM (gee_preview): aparecen solas como capas del workspace elegido. Quitar una la borra
  // del workspace; las que ya se vieron en esta pagina no se vuelven a agregar.
  const PREVIEW_POLL_MS = 5000;
  const PREVIEW_KEY = 'gee|';                          // clave de una vista previa en el panel de capas: gee|<id>
  const previewsSeen = new Set();
  // Compartir: el enlace de teselas se abre en cualquier visor XYZ mientras no caduque; se calcula con tu proyecto.
  const sharePreview = async p => {
    const until = new Date(p.expires * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    try {
      await navigator.clipboard.writeText(p.tile_url);
      toast(`Enlace copiado · válido hasta las ${until} · se abre como XYZ Tiles · usa tu proyecto de GEE`);
    } catch (e) { toast('No se pudo copiar el enlace: ' + e.message, true); }
  };
  const syncPreviews = async () => {
    const ws = wsNow();
    if (!mapLayers || !ws) return;
    let d;
    try { d = await api('/api/gee/previews?workspace=' + encodeURIComponent(ws)); } catch (e) { return; }
    const live = new Set((d.previews || []).map(p => p.id));
    previewsSeen.forEach(id => {                       // reemplazada por otra corrida, quitada o caducada
      if (!live.has(id)) { previewsSeen.delete(id); mapLayers.remove(PREVIEW_KEY + id); }
    });
    const fresh = (d.previews || []).filter(p => !previewsSeen.has(p.id)).reverse();   // la mas nueva queda arriba
    fresh.forEach((p, i) => {
      previewsSeen.add(p.id);
      mapLayers.addTiles(PREVIEW_KEY + p.id, p.name, p.tile_url, p.bounds, p.vis, {
        fit: i === fresh.length - 1,
        nativeScale: p.native_scale_m,
        onShare: () => sharePreview(p),
        onRemove: () => fetch(`/api/gee/previews?workspace=${encodeURIComponent(ws)}&id=${encodeURIComponent(p.id)}`,
                              { method: 'DELETE' }),
      });
    });
    if (fresh.length) toast(fresh.length === 1 ? `Vista previa en el mapa: ${fresh[0].name}` : `${fresh.length} vistas previas en el mapa`);
  };
  clearInterval(_geePreviewTimer);
  _geePreviewTimer = setInterval(() => {
    if (!q('#gee-map')) { clearInterval(_geePreviewTimer); return; }   // se salio de la vista
    syncPreviews();
  }, PREVIEW_POLL_MS);
  syncPreviews();
  q('#gee-ws-target').addEventListener('change', syncPreviews);   // las vistas previas son de cada workspace

  // Inspector: con ⓘ activo, un clic en el mapa muestra el valor de cada capa visible en ese punto: las vistas
  // previas se consultan a Google (a la resolucion del producto), los rasters se leen del archivo y los vectores dan
  // sus atributos. Nada se descarga.
  let inspecting = false;
  const fmtValue = v => {                              // enteros exactos (clases, fechas); decimales a 6 cifras
    if (v == null) return 'sin dato';
    if (typeof v !== 'number') return esc(String(v));
    return Number.isInteger(v) ? String(v) : String(Number(v.toPrecision(6)));
  };
  const valueRows = values => {                       // una linea si el punto no tiene dato en ninguna banda
    const rows = Object.entries(values || {});
    return rows.some(([, v]) => v != null) ? rows.map(([b, v]) => `<b>${esc(b)}</b>: ${fmtValue(v)}`).join('<br>')
      : '<span class="sub">sin dato</span>';
  };
  const inspectAt = async e => {
    const { lat, lng } = e.latlng;
    const hits = mapLayers.takeHits(), targets = mapLayers.inspectables();
    const box = document.createElement('div');
    box.className = 'ml-inspector';
    box.innerHTML = `<span class="sub">${lat.toFixed(5)}, ${lng.toFixed(5)}</span>` +
      (targets.length ? '<div class="ml-pending sub">Consultando…</div>' : '') +
      (targets.length || hits.length ? '' : '<div class="sub">No hay capas visibles en este punto.</div>');
    hits.forEach(h => {
      const s = document.createElement('div');
      s.innerHTML = `<b>${esc(h.name)}</b><br>`;
      s.append(h.node());
      box.append(s);
    });
    const popup = L.popup({ maxWidth: 320 }).setLatLng(e.latlng).setContent(box).openOn(_geeAoi.map);
    if (!targets.length) return;
    const tiles = targets.filter(t => t.kind === 'tiles'), rasters = targets.filter(t => t.kind === 'raster');
    const [gee, ...read] = await Promise.all([
      tiles.length ? post('/api/gee/inspect', { workspace: wsNow(), lat, lon: lng,
                                                ids: tiles.map(t => t.key.slice(PREVIEW_KEY.length)) }) : null,
      ...rasters.map(t => post('/api/map/inspect', { ...t.source, lat, lon: lng })),
    ]);
    const fromFile = Object.fromEntries(rasters.map((t, i) => [t.key, read[i]]));
    const section = t => {
      if (t.kind === 'tiles') {
        const id = t.key.slice(PREVIEW_KEY.length);
        if (!gee.ok) return `✗ ${esc(gee.d.error || 'Earth Engine no respondio')}`;
        const missing = (gee.d.missing || {})[id];
        return missing ? `<span class="sub">${esc(missing)}</span>` : valueRows((gee.d.values || {})[id]);
      }
      const r = fromFile[t.key];
      if (!r.ok) return `✗ ${esc(r.d.error || 'no se pudo leer')}`;
      return r.d.inside ? valueRows(r.d.values) : '<span class="sub">fuera del raster</span>';
    };
    const pending = box.querySelector('.ml-pending');
    if (pending) pending.outerHTML = targets.map(t => `<div><b>${esc(t.name)}</b><br>${section(t)}</div>`).join('');
    popup.update();                                    // crecio con los valores: se reubica para que entre en el mapa
  };
  q('#gee-inspect').addEventListener('click', e => {
    inspecting = !inspecting;
    e.currentTarget.classList.toggle('on', inspecting);
    if (_geeAoi) _geeAoi.map.getContainer().classList.toggle('ml-inspect', inspecting);
  });
  if (_geeAoi) _geeAoi.map.on('click', e => { if (inspecting && mapLayers) inspectAt(e); });

  // Ventana "+ Capa": origen (un workspace o una base registrada) -> capa. Recuerda la ultima eleccion.
  const ORIGIN = { ws: 'ws', spatial_db: 'spatial_db', postgis: 'postgis' };
  const ITEM = { vector: 'v', raster: 'r', table: 't' };
  const splitVal = v => { const i = v.indexOf('|'); return [v.slice(0, i), v.slice(i + 1)]; };
  const pickedItem = () => {
    const [kind, rest] = splitVal(q('#gee-db-table').value || '|');
    return { kind, rest };
  };
  const dbNote = () => {
    const { kind } = pickedItem(), origin = splitVal(q('#gee-db-src').value || '|')[0];
    q('#gee-db-where-box').classList.toggle('hidden', kind === ITEM.raster);
    q('#gee-db-note').textContent = kind === ITEM.raster
      ? 'Se ve una imagen reducida al tamaño de la pantalla; la simbología se ajusta con 🎨.'
      : origin === ORIGIN.ws ? 'Se trae el archivo completo (máx. 5000 entidades).'
        : 'Sin filtro se trae lo visible en el mapa (máx. 5000).';
  };
  const dbTables = async () => {
    const [origin, name] = splitVal(q('#gee-db-src').value || '|'), sel = q('#gee-db-table');
    sel.innerHTML = '<option value="">Cargando…</option>';
    try {
      if (origin === ORIGIN.ws) {
        const d = await api('/api/map/workspace-layers?workspace=' + encodeURIComponent(name));
        const group = (label, rows, kind) => rows.length ? `<optgroup label="${label}">` + rows.map(r =>
          `<option value="${kind}|${esc(JSON.stringify(r))}">${esc(r.label)}</option>`).join('') + '</optgroup>' : '';
        sel.innerHTML = group('Vectores', d.vectors || [], ITEM.vector) + group('Rasters', d.rasters || [], ITEM.raster)
          || '<option value="">El workspace no tiene vectores ni rasters</option>';
      } else {
        const d = await api(`/api/wfe/layers?source=${encodeURIComponent(origin)}&name=${encodeURIComponent(name)}`);
        sel.innerHTML = (d.layers || []).map(l => `<option value="${ITEM.table}|${esc(l.table)}">${esc(l.table)}${l.type ? ' · ' + esc(l.type) : ''}</option>`).join('')
          || '<option value="">Sin capas con geometría</option>';
      }
      const last = kept(KEEP.db) || {};
      if (last.src === q('#gee-db-src').value && [...sel.options].some(o => o.value === last.item)) sel.value = last.item;
    } catch (e) { sel.innerHTML = `<option value="">${esc(e.message)}</option>`; }
    dbNote();
  };
  q('#gee-db-src').addEventListener('change', dbTables);
  q('#gee-db-table').addEventListener('change', dbNote);
  q('#gee-db-cancel').addEventListener('click', () => mpShow(null));
  q('#gee-db-open').addEventListener('click', async () => {
    if (!mapLayers) { toast('El mapa aún no está listo', true); return; }
    if (!q('#gee-db-pop').classList.contains('hidden')) { mpShow(null); return; }
    const d = await api('/api/wfe/sources').catch(() => ({}));
    const opt = (value, label) => `<option value="${esc(value)}">${esc(label)}</option>`;
    const wsOpts = wsActive.map(n => opt(`${ORIGIN.ws}|${n}`, n));
    const dbOpts = [...(d.spatial_db || []).map(n => opt(`${ORIGIN.spatial_db}|${n}`, `${n} (local)`)),
                    ...(d.postgis || []).map(n => opt(`${ORIGIN.postgis}|${n}`, `${n} (remota)`))];
    if (!wsOpts.length && !dbOpts.length) { toast('No hay workspaces activos ni bases registradas', true); return; }
    q('#gee-db-src').innerHTML = (wsOpts.length ? `<optgroup label="Workspaces">${wsOpts.join('')}</optgroup>` : '') +
      (dbOpts.length ? `<optgroup label="Bases de datos">${dbOpts.join('')}</optgroup>` : '');
    const last = kept(KEEP.db) || {}, src = q('#gee-db-src');
    if ([...src.options].some(o => o.value === last.src)) src.value = last.src;
    else if (wsNow() && [...src.options].some(o => o.value === `${ORIGIN.ws}|${wsNow()}`)) src.value = `${ORIGIN.ws}|${wsNow()}`;
    q('#gee-db-where').value = last.where || '';
    mpShow('#gee-db-pop');
    dbTables();
  });
  const addFromDb = async (origin, name, table, where) => {
    const b = _geeAoi.map.getBounds(), clamp = (v, lim) => Math.max(-lim, Math.min(lim, v));
    const bbox = where ? null : [clamp(b.getWest(), 180), clamp(b.getSouth(), 90), clamp(b.getEast(), 180), clamp(b.getNorth(), 90)];
    const { ok, d } = await post('/api/db/layer-geojson', { source: origin, name, table, where, bbox });
    if (!ok) { toast(d.error || 'No se pudo leer la capa', true); return false; }
    if (!d.features) { toast(where ? `Ninguna entidad de ${table} cumple ${where}` : `No hay entidades de ${table} en la vista actual del mapa`, true); return false; }
    const label = (where.match(/'([^']+)'/) || [])[1] || table;      // nombre del area: el valor filtrado
    mapLayers.addVector(table, d.geojson, { key: `${name}|${table}`, label, fit: !!where });
    toast(`${table}: ${d.features} entidades` + (d.truncated ? ` (se muestran las primeras ${d.limit}; acerca el mapa o filtra)` : ''));
    return true;
  };
  const addFromWorkspace = async (ws, kind, item, where) => {
    if (kind === ITEM.raster) {
      const d = await renderRaster({ workspace: ws, path: item.path }, {});
      if (!d) return false;
      mapLayers.addRaster(`${ws}|${item.path}`, d, { workspace: ws, path: item.path });
      return true;
    }
    const { ok, d } = await post('/api/map/vector', { workspace: ws, path: item.path, layer: item.layer, where });
    if (!ok) { toast(d.error || 'No se pudo leer el vector', true); return false; }
    if (!d.features) { toast('El vector no tiene entidades' + (where ? ` que cumplan ${where}` : ''), true); return false; }
    const label = (where.match(/'([^']+)'/) || [])[1] || d.table;
    mapLayers.addVector(item.label, d.geojson, { key: `${ws}|${item.path}|${item.layer}`, label, fit: true });
    toast(`${d.table}: ${d.features} entidades` + (d.truncated ? ` (se muestran las primeras ${d.limit})` : ''));
    return true;
  };
  q('#gee-db-add').addEventListener('click', async () => {
    const [origin, name] = splitVal(q('#gee-db-src').value || '|'), { kind, rest } = pickedItem();
    if (!kind) return;
    const where = kind === ITEM.raster ? '' : q('#gee-db-where').value.trim(), btn = q('#gee-db-add');
    btn.disabled = true;
    try {
      const done = origin === ORIGIN.ws ? await addFromWorkspace(name, kind, JSON.parse(rest), where)
                                        : await addFromDb(origin, name, rest, where);
      if (!done) return;
      keep(KEEP.db, { src: q('#gee-db-src').value, item: q('#gee-db-table').value, where });
      mpShow(null);
    } finally { btn.disabled = false; }
  });

  q('#gee-asset-unuse').addEventListener('click', async () => {
    if (_geeAoi) { _geeAoi.clearAsset(); _geeAoi.clear(); }                    // capa del asset y area dibujada/archivo
    shownAsset = ''; selectItem(null);
    q('#gee-asset-layer-info').textContent = '';
    if (haveAoi) { await fetch('/api/gee/aoi?workspace=' + encodeURIComponent(wsNow()), { method: 'DELETE' }); paintAoi(null); }
    if (q('#gee-asset').value) await setActiveAsset('');
    paintActive();
  });

  /* ---- pestañas del panel izquierdo: Earth Engine / Assets locales / Subir ---- */
  const showSide = which => {
    ['ee', 'local', 'upload'].forEach(t => q('#gee-side-' + t).classList.toggle('hidden', t !== which));
    root.querySelectorAll('[data-gee-side]').forEach(b => b.classList.toggle('on', b.dataset.geeSide === which));
  };
  root.querySelectorAll('[data-gee-side]').forEach(b => b.addEventListener('click', () => showSide(b.dataset.geeSide)));
  showSide('ee');

  /* ---- panel izquierdo: Scripts / Assets (y Locales / GEE dentro de Scripts) ---- */
  const showLeft = which => {
    if (which !== 'scripts') which = 'assets';
    q('#gee-left-assets').classList.toggle('hidden', which !== 'assets');
    q('#gee-left-scripts').classList.toggle('hidden', which !== 'scripts');
    root.querySelectorAll('[data-gee-left]').forEach(b => b.classList.toggle('on', b.dataset.geeLeft === which));
    lsSet('gee-left-tab', which);
  };
  root.querySelectorAll('[data-gee-left]').forEach(b => b.addEventListener('click', () => showLeft(b.dataset.geeLeft)));
  showLeft(lsGet('gee-left-tab'));

  /* ---- scripts del Code Editor de Google (repositorio git; el repositorio se configura en Sistema > Configuración) ---- */
  let repoCurrent = '';
  const REPO_OPEN_KEY = 'gee-repo-open';
  // Como en el Code Editor: cada repositorio (users/<u>/<repo>) desplegable con sus scripts; se recuerda cual estaba abierto.
  const loadRepo = async () => {
    const box = q('#gee-repo-list');
    if (!box) return;
    if (!repoCurrent.trim()) { box.innerHTML = '<div class="empty">Configura tu usuario del Code Editor en Sistema › Configuración › Earth Engine.</div>'; return; }
    box.innerHTML = '<div class="empty">Consultando Google…</div>';
    let d;
    try { d = await api('/api/gee/scripts-repo/list'); } catch (e) { box.innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
    const repos = d.repos || [], rows = d.scripts || [];
    if (!repos.length) { box.innerHTML = '<div class="empty">No tienes repositorios en el Code Editor.</div>'; return; }
    let open;
    try { open = new Set(JSON.parse(lsGet(REPO_OPEN_KEY) || '[]')); } catch (e) { open = new Set(); }
    // Arbol como en el Code Editor: repositorio > carpetas > subcarpetas > scripts, todo desplegable.
    const tree = paths => {
      const root = { dirs: {}, files: [] };
      paths.forEach(s => {
        const parts = s.path.split('/');
        let node = root;
        parts.slice(0, -1).forEach(p => { node = node.dirs[p] = node.dirs[p] || { dirs: {}, files: [] }; });
        node.files.push({ name: parts[parts.length - 1], ref: s.ref });
      });
      return root;
    };
    const count = node => node.files.length + Object.values(node.dirs).reduce((n, d) => n + count(d), 0);
    const branch = (node, key, tools) =>
      Object.keys(node.dirs).sort().map(name => {
        const k = key + '/' + name, d = node.dirs[name];
        return `<details class="fold gee-repo gee-dir" data-repo="${esc(k)}"${open.has(k) ? ' open' : ''}>` +
          `<summary><span class="nm">${esc(name)}</span><span class="sub">${count(d)}</span></summary>${branch(d, k, tools)}</details>`;
      }).join('') +
      node.files.map(f => `<div class="gee-item" data-r-open="${esc(f.ref)}" title="${esc(f.ref)}">` +
        `<span class="ic tag">${tools ? 'TOOL' : 'JS'}</span><span class="nm">${esc(f.name)}</span></div>`).join('');
    box.innerHTML = repos.map(r => {
      const mine = rows.filter(s => s.repo === r.repo);
      const kind = r.tools ? 'tools de AtlasGeo-AI' : r.followed ? `compartido contigo · ${r.write ? 'escritura' : 'solo lectura'}` : 'tus análisis';
      const items = mine.length ? branch(tree(mine), r.repo, r.tools) : '<div class="empty">Sin scripts</div>';
      return `<details class="fold gee-repo" data-repo="${esc(r.repo)}"${open.has(r.repo) ? ' open' : ''}>` +
        `<summary title="${esc(kind)}"><span class="nm">${esc(r.repo)}</span><span class="sub">${mine.length}</span></summary>${items}</details>`;
    }).join('');
    box.querySelectorAll('details.gee-repo').forEach(dt => dt.addEventListener('toggle', () => {
      dt.open ? open.add(dt.dataset.repo) : open.delete(dt.dataset.repo);
      lsSet(REPO_OPEN_KEY, JSON.stringify([...open]));
    }));
    box.querySelectorAll('[data-r-open]').forEach(b => b.addEventListener('click', async () => {
      try {
        selectItem(b);
        const s = await api('/api/gee/scripts-repo/list?path=' + encodeURIComponent(b.dataset.rOpen));
        openScript({ name: s.ref, lang: 'js', code: s.code });
        dirty = true; toast('Abierto en el editor. 💾 Guardar (o Ctrl+S) guarda tus cambios en el Code Editor.');
      } catch (e) { toast(e.message, true); }
    }));
  };
  const repoNote = r => {
    repoCurrent = r || '';
    q('#gee-repo-name').textContent = r || 'Code Editor de Google';
  };
  api('/api/gee/scripts-repo').then(d => { repoNote(d.repo); if (d.repo) loadRepo(); }).catch(() => {});
  q('#gee-repo-refresh').addEventListener('click', loadRepo);
  // Run del editor: el codigo corre sobre el area activa del workspace del visor, con los PARAMS de su cabecera.
  // Vista previa: cada resultado de EXPORT aparece en el mapa (temporal). Descargar: a outputs/gee. Exportar: a Drive.
  const runOut = q('#gee-run-out');
  const RUN_BUSY = { preview: 'Ejecutando…', export: 'Descargando…', drive: 'Exportando a Drive…' };
  const runEditor = async (mode, btn) => {
    syncBuf();
    if (!wsNow()) { toast('Elige el workspace en el visor del mapa (⚙)', true); return; }
    const label = btn.textContent;
    btn.disabled = true; btn.textContent = RUN_BUSY[mode];
    showXTab('console'); runOut.textContent = 'Corriendo en Google…';
    const { ok, d } = await post('/api/gee/run', { workspace: wsNow(), code: editor.value, lang: 'js', mode,
                                                   name: q('#gee-script-name').value.trim() });
    btn.disabled = false; btn.textContent = label;
    const lines = [d.stdout || ''];
    (d.layers || []).forEach(l => lines.push(l.error ? `✗ ${l.name}: ${l.error}` : l.skipped ? `– ${l.name}: ${l.skipped}`
                                                     : `✓ ${l.name} en el mapa`));
    const files = (d.export || {}).files || (d.export ? { [d.export.name || 'EXPORT']: d.export } : {});
    Object.entries(files).forEach(([k, f]) => lines.push(f.error ? `✗ ${k}: ${f.error}` : `✓ ${k}: ${f.path || `tarea en ${f.destination} (ver Exportaciones)`}`));
    if (!ok) lines.push('✗ ' + (d.error || 'No se pudo ejecutar'));
    runOut.textContent = lines.filter(Boolean).join('\n');
    if (ok && mode === 'preview') { syncPreviews(); toast('Vista previa en el mapa'); }
    if (ok && mode === 'export') { toast('Descargado'); loadExports(false); }
    if (ok && mode === 'drive') { toast('Exportando a tu Drive: sigue su estado en Exportaciones'); loadExports(false); }
    if (!ok) toast('✗ ' + (d.error || 'No se pudo ejecutar'), true);
  };
  q('#gee-run').addEventListener('click', e => runEditor('preview', e.currentTarget));
  q('#gee-run-export').addEventListener('click', e => runEditor('export', e.currentTarget));
  q('#gee-run-drive').addEventListener('click', e => runEditor('drive', e.currentTarget));

  // Guardar (como Save del Code Editor): crea el script en repo/carpeta/nombre o lo reemplaza si ya existe.
  const saveScript = async () => {
    syncBuf();
    const name = q('#gee-script-name').value.trim(), btn = q('#gee-script-save');
    if (btn.disabled) return;
    if (!name.includes('/') || !editor.value.trim()) { toast('Indica dónde guardarlo (repo/carpeta/nombre) y el código', true); return; }
    const label = btn.textContent;
    btn.disabled = true; btn.textContent = 'Guardando…';
    const { ok, d } = await post('/api/gee/scripts-repo/push', { name, code: editor.value, overwrite: true });
    btn.disabled = false; btn.textContent = label;
    toast(ok ? '✓ Guardado en ' + d.ref : '✗ ' + (d.error || 'No se pudo guardar'), !ok);
    if (ok) { setDirty(false); loadRepo(); }
    loadExports(false);
  };
  q('#gee-script-save').addEventListener('click', saveScript);

  /* ---- subir un asset (vector o GeoTIFF) ---- */
  let picked = [];
  const showPicked = () => {
    q('#gee-asset-picked').textContent = picked.length ? picked.map(f => f.name).join(', ') : '';
  };
  const addPicked = fl => { picked = picked.concat(Array.from(fl || [])); showPicked(); };
  const dz = q('#gee-asset-drop'), fin = q('#gee-asset-files');
  ['dragenter', 'dragover'].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.add('drag'); }));
  ['dragleave', 'drop'].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.remove('drag'); }));
  dz.addEventListener('drop', e => addPicked(e.dataTransfer.files));
  dz.addEventListener('click', () => fin.click());
  fin.addEventListener('change', () => { addPicked(fin.files); fin.value = ''; });
  q('#gee-asset-send').addEventListener('click', async () => {
    const files = picked.slice();
    const msg = q('#gee-asset-msg');
    if (!files.length) { msg.textContent = 'Suelta o elige un archivo.'; return; }
    const fd = new FormData();
    files.forEach(f => fd.append('files', f));
    fd.append('name', q('#gee-asset-name').value.trim());
    fd.append('bucket', q('#gee-asset-bucket').value.trim());
    msg.textContent = 'Subiendo…';
    toast('Subiendo a Earth Engine…');
    let d;
    try { d = await api('/api/gee/assets/upload', { method: 'POST', body: fd }); }
    catch (e) { msg.textContent = '✗ ' + e.message; toast('No se pudo subir: ' + e.message, true); return; }
    picked = []; showPicked();
    msg.textContent = `⏳ Tarea ${d.task_id} en Google → ${d.asset_id}`;
    toast('Subida iniciada: ' + d.asset_id.split('/').pop() + '. Sigue el estado en Tareas.');
    showXTab('tasks'); loadExports(true);
    const poll = async () => {
      if (!q('#gee-asset-msg')) return;
      let t;
      try { t = await api('/api/gee/assets/task/' + encodeURIComponent(d.task_id)); } catch (e) { setTimeout(poll, 8000); return; }
      if (t.state === 'COMPLETED') { msg.textContent = `✓ Listo: ${d.asset_id}`; toast('✓ Asset listo: ' + d.asset_id.split('/').pop()); loadAssets(); loadExports(true); return; }
      if (t.state === 'FAILED' || t.state === 'CANCELLED') { msg.textContent = `✗ ${t.state}: ${t.error || ''}`; toast('✗ Falló la subida del asset: ' + (t.error || t.state), true); loadExports(true); return; }
      setTimeout(poll, 5000);
    };
    setTimeout(poll, 4000);
  });

  /* ---------------- exportaciones a Drive (tareas que siguen en Google) ---------------- */
  const fmtT = s => s == null ? '' : (s >= 3600 ? Math.floor(s / 3600) + ' h ' + Math.round(s % 3600 / 60) + ' min'
    : s >= 60 ? Math.floor(s / 60) + ' min ' + Math.round(s % 60) + ' s' : Math.round(s) + ' s');
  const fmtWhen = iso => {                                // fecha y hora local de cuando se lanzo la tarea
    const t = iso ? new Date(iso) : null;
    if (!t || isNaN(t)) return '';
    const p = n => String(n).padStart(2, '0');
    return `${p(t.getDate())}/${p(t.getMonth() + 1)}/${t.getFullYear()} ${p(t.getHours())}:${p(t.getMinutes())}`;
  };
  const EXP_ROW_PX = { tasks: 52, drive: 27 }, EXP_PAGER_PX = 40;   // alto aproximado de cada fila y del paginador
  const expPageSize = box => Math.max(3, Math.floor((box.clientHeight - EXP_PAGER_PX) / (EXP_ROW_PX[expTab] || EXP_ROW_PX.tasks)));
  const X_TABS = ['console', 'tasks', 'drive'];        // Consola (salida del Run del editor), Tareas y Drive
  let expPage = 0, expTab = 'tasks', lastExports = {};
  const showXTab = which => {
    expTab = X_TABS.includes(which) ? which : 'tasks'; expPage = 0;
    root.querySelectorAll('[data-gee-xtab]').forEach(b => b.classList.toggle('on', b.dataset.geeXtab === expTab));
    const onConsole = expTab === 'console';
    q('#gee-exports').hidden = onConsole;
    q('#gee-run-out').hidden = !onConsole;
    q('#gee-exports-refresh').hidden = onConsole;
    if (!onConsole) drawExports(lastExports);
  };
  const drawExports = d => {
    lastExports = d;
    const box = q('#gee-exports');
    if (!box) return false;
    const everything = d.exports || [];
    const all = expTab === 'drive'
      ? everything.filter(e => e.kind === 'export' && e.state === 'COMPLETED')
      : everything;
    const warn = d.warning ? `<p class="sub">⚠ ${esc(d.warning)}</p>` : '';
    if (!all.length) {
      box.innerHTML = warn + (expTab === 'drive'
        ? '<p class="empty">Aún no hay archivos exportados a tu Drive.</p>'
        : '<p class="empty">Sin tareas. Aquí verás las exportaciones, las subidas de assets y de scripts.</p>');
      return false;
    }
    const size = expPageSize(box), pages = Math.ceil(all.length / size);
    expPage = Math.min(expPage, pages - 1);
    const rows = all.slice(expPage * size, (expPage + 1) * size);
    box.innerHTML = warn + rows.map(e => {
      if (expTab === 'drive') {
        return `<div class="gee-item" style="cursor:default" title="${esc(e.task_id)}"><span class="ic">▤</span>` +
          `<span class="nm">${esc((e.description || e.task_id).replace(/\.tif$/i, ''))}.tif</span>` +
          `<span class="sub">${esc(e.folder || '')}</span></div>`;
      }
      const tone = e.state === 'COMPLETED' ? 'ok' : (e.active ? 'no' : 'off');
      const mark = e.active ? '⏳ ' : (e.state === 'COMPLETED' ? '✓ ' : '✗ ');
      return `<div style="padding:6px 4px;border-bottom:1px solid var(--line,#30363d)" title="${esc(e.task_id)}">` +
        `<div style="display:flex;gap:8px;align-items:center"><span class="nm" style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(e.description || e.task_id)}</span>` +
        `<span class="badge ${tone}">${mark}${esc(e.label)}</span></div>` +
        `<div class="sub" style="font-size:11px">${esc(e.kind_label || '')}${e.elapsed_s != null ? ' · ' + esc(fmtT(e.elapsed_s)) : ''}` +
        `${fmtWhen(e.started_at) ? ' · 🕒 ' + esc(fmtWhen(e.started_at)) : ''}` +
        `${e.folder ? ' · ' + esc(e.folder) : ''}</div>` + (e.error ? `<div class="sub">⚠ ${esc(e.error)}</div>` : '') + '</div>';
    }).join('') +
      (pages > 1 ? `<p class="sub" style="display:flex;gap:8px;align-items:center;margin-top:8px">` +
        `<button class="btn sm" id="gee-exp-prev"${expPage === 0 ? ' disabled' : ''}>‹</button>` +
        `<span>${expPage + 1} / ${pages} · ${all.length}</span>` +
        `<button class="btn sm" id="gee-exp-next"${expPage >= pages - 1 ? ' disabled' : ''}>›</button></p>` : '');
    const go = n => { expPage += n; drawExports(lastExports); };
    const prev = q('#gee-exp-prev'), next = q('#gee-exp-next');
    if (prev) prev.addEventListener('click', () => go(-1));
    if (next) next.addEventListener('click', () => go(1));
    return everything.some(e => e.active);
  };
  const loadExports = async (refreshEe, sync) => {
    try { return drawExports(await api('/api/gee/exports?refresh=' + (refreshEe ? 1 : 0) + '&sync=' + (sync ? 1 : 0))); }
    catch (e) { return false; }
  };
  root.querySelectorAll('[data-gee-xtab]').forEach(b => b.addEventListener('click', () => showXTab(b.dataset.geeXtab)));
  q('#gee-exports-refresh').addEventListener('click', () => loadExports(true, true));
  showXTab('tasks');
  clearInterval(_geeExportsTimer);
  _geeExportsTimer = setInterval(async () => {        // mientras haya una tarea en curso, consulta a Earth Engine
    if (!q('#gee-exports')) { clearInterval(_geeExportsTimer); return; }
    await loadExports(true);
  }, 8000);
  loadExports(true, true);

  paintCode();
  let st = null;                                   // la conexión se configura en Sistema > Configuración; aquí solo se lee su estado
  try { st = await api('/api/gee/status'); } catch (e) { /* sin estado: se queda «Sin conexión» */ }
  const pill = q('#gee-pill');
  if (pill && st) {
    pill.textContent = st.ready ? 'Conectado · ' + st.project : (st.logged_in ? 'Falta verificar' : 'Sin conexión');
    pill.className = 'badge ' + (st.ready ? 'ok' : 'off');
  }
  loadWorkspaceFiles(); _geeEd.started = true;
  if (st && st.ready) loadAssets();
  else q('#gee-assets').innerHTML = '<div class="empty">Conecta Google Earth Engine en Sistema › Configuración para ver tus assets.</div>';
}

/* ----------------------- Documentos -> Markdown (MarkItDown) --------------- */
const DOC_DESTINO_LABEL = { markdown: 'Markdown', skill: 'skill', destilado: 'cerebro de aprendizaje (destilado)' };

function docResultHtml(r) {
  if (!r.ok) {
    const lines = (r.revision_lines || []).map(l => '<div class="mono">' + esc(l) + '</div>').join('');
    return '<div class="doc-res err"><span class="material-symbols-outlined">error</span><div><b>' + esc(r.file) +
      '</b><div class="sub">' + esc(r.error) + '</div>' + (lines ? '<div class="doc-rev">' + lines + '</div>' : '') + '</div></div>';
  }
  const destino = r.destino === 'skill'
    ? (r.actualizada ? 'skill «' + r.skill + '» actualizada (reemplazó a la anterior)' : 'skill «' + r.skill + '» nueva')
    : (DOC_DESTINO_LABEL[r.destino] || 'Docs del cerebro');
  const parts = [esc(destino),
                 esc(String(r.caracteres)) + ' caracteres (≈ ' + esc(String(r.tokens_aprox)) + ' tokens)'];
  if (r.destino === 'destilado') {
    parts.push('conservó ' + esc(String(r.bloques_conservados)) + ' de ' + esc(String(r.bloques_totales)) +
               ' bloques (' + Math.round((r.ratio || 0) * 100) + '%)');
  }
  if (r.enlaces) parts.push(esc(String(r.enlaces)) + ' conexión(es) con otros documentos');
  return '<div class="doc-res ok"><span class="material-symbols-outlined">check_circle</span><div><b>' + esc(r.file) +
    '</b><div class="sub">' + parts.join(' · ') + '</div>' + (r.path ? '<code>' + esc(r.path) + '</code>' : '') + '</div></div>';
}

async function initDocuments() {
  const dz = $('#doc-dropzone'), input = $('#doc-input'), folderInput = $('#doc-folder-input'), out = $('#doc-results');
  const destRow = $('#doc-destino-row');
  const accepted = new Set(input.accept.split(',').map(x => x.trim().toLowerCase()));
  const ext = name => { const i = name.lastIndexOf('.'); return i < 0 ? '' : name.slice(i).toLowerCase(); };
  const hidden = rel => rel.split('/').some(p => p.startsWith('.'));
  const modo = () => (document.querySelector('input[name="doc-modo"]:checked') || {}).value || 'convertir';
  document.querySelectorAll('input[name="doc-modo"]').forEach(r => r.addEventListener('change', () => {
    if (destRow) destRow.classList.toggle('hidden', modo() !== 'cerebro');
    const fr = $('#doc-foco-row'); if (fr) fr.classList.toggle('hidden', modo() !== 'destilar');
  }));
  // items: [{file, rel}]. De una carpeta solo se envía lo que MarkItDown lee; lo demás se cuenta como omitido.
  const send = async items => {
    const valid = items.filter(x => accepted.has(ext(x.rel)) && !hidden(x.rel));
    const skipped = items.length - valid.length;
    if (!valid.length) { toast('Ningún archivo admitido' + (skipped ? ' (' + skipped + ' omitidos)' : ''), true); return; }
    const fd = new FormData();
    valid.forEach(x => fd.append('files', x.file, x.rel));
    fd.append('modo', modo());
    fd.append('destino', ($('#doc-destino') || {}).value || 'auto');
    fd.append('foco', ($('#doc-foco') || {}).value || '');
    fd.append('allow_risky', ($('#doc-allow-risky') || {}).checked ? 'true' : 'false');
    out.innerHTML = '<div class="doc-res"><span class="material-symbols-outlined spin">progress_activity</span><div>Convirtiendo ' +
      valid.length + ' documento(s) en tu equipo…</div></div>';
    try {
      const d = await api('/api/documents/upload', { method: 'POST', body: fd });
      if (d.error) throw new Error(d.error);
      const okN = d.results.filter(r => r.ok).length;
      const summary = '<div class="doc-sum"><b>' + okN + ' de ' + d.results.length + '</b> procesado(s)' +
        (skipped ? ' · ' + skipped + ' omitido(s) por formato o carpeta oculta' : '') + '</div>';
      out.innerHTML = summary + d.results.map(docResultHtml).join('');
      toast(d.ok ? 'Documentos procesados' : 'Algunos documentos no se guardaron', !d.ok);
      loadDocList();
    } catch (e) { out.innerHTML = ''; toast(e.message, true); }
  };
  ['dragenter', 'dragover'].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.add('drag'); }));
  ['dragleave', 'drop'].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.remove('drag'); }));
  dz.addEventListener('drop', async e => send(await collectDroppedFiles(e.dataTransfer)));
  dz.addEventListener('click', e => {
    if (e.target.closest('#doc-pick-folder')) { e.stopPropagation(); folderInput.click(); return; }
    input.click();
  });
  const bind = (inp, rel) => inp.addEventListener('change', () => {
    const fs = Array.from(inp.files || []).map(f => ({ file: f, rel: rel(f) }));
    inp.value = '';
    send(fs);
  });
  bind(input, f => f.name);
  bind(folderInput, f => f.webkitRelativePath || f.name);
  loadDocList();
}
async function loadDocList() {
  const box = $('#doc-list'); if (!box) return;
  try {
    const d = await api('/api/documents');
    const docs = d.documents || [];
    box.innerHTML = docs.length
      ? '<table><thead><tr><th>Documento</th><th class="num">Tamaño</th><th></th></tr></thead><tbody>' +
        docs.map(x => '<tr><td><a href="#" data-doc="' + esc(x.filename) + '">' + esc(x.filename) + '</a></td>' +
          '<td class="num">' + Math.round(x.size / 1024) + ' KB</td>' +
          '<td class="num"><button class="btn sm" data-doc-btn="' + esc(x.filename) + '">Ver</button></td></tr>').join('') +
        '</tbody></table>'
      : '<div class="empty">Aún no hay documentos convertidos.</div>';
    box.querySelectorAll('button[data-doc-btn]').forEach(b => b.addEventListener('click', () => {
      const a = box.querySelector('a[data-doc="' + b.dataset.docBtn.replace(/"/g, '\\"') + '"]'); if (a) a.click();
    }));
    box.querySelectorAll('a[data-doc]').forEach(a => a.addEventListener('click', async ev => {
      ev.preventDefault();
      const r = await fetch('/api/documents/' + encodeURIComponent(a.dataset.doc));
      openModalMd(a.dataset.doc, (await r.text()).slice(0, 60000));
    }));
  } catch (e) { box.innerHTML = '<div class="empty">No se pudo cargar la lista.</div>'; }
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
  try { state = await api('/api/state'); await loadView(savedView(), 'silent'); }
  catch (e) { toast('No se pudo refrescar estado', true); }
}
function bindChips() {
  const el = $('#chips'); if (!el) return;
  const s = state.system || {};
  el.innerHTML =
    `<span class="chip ${s.uv ? 'ok' : 'no'}">uv ${s.uv ? 'ok' : 'no'}</span>` +
    `<span class="chip ${s.git ? 'ok' : 'no'}">git ${s.git ? 'ok' : 'no'}</span>`;
}

/* ----------------------------- Modal ------------------------------------- */
// size 'wide': ventana ancha para listados (p. ej. "Mis workflows"); sin size, el ancho normal.
function openModal(inner, size) {
  $('#modal-body').innerHTML = inner;
  $('#modal .modal-card').classList.toggle('modal-wide', size === 'wide');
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
    // Biblioteca: tipo detectado, CRS y resolucion (los workspaces no los traen y la columna queda vacia).
    const geo = f => [f.subtipo, f.software, f.crs, f.res ? f.res[0] + ' m' : '', f.geo_error ? '⚠ ' + f.geo_error : '']
      .filter(Boolean).join(' · ');
    html += '<table><tr><th>Archivo</th><th>Bytes</th><th>Info</th></tr>' +
      info.files.map(f => '<tr><td><code>' + esc(f.path) + '</code></td><td>' + f.size + '</td><td>' + esc(geo(f)) +
        '</td></tr>').join('') + '</table>';
  }
  openModal(html);
}

/* ----------------------------- Selector de carpetas ---------------------- */
async function openFilePicker(opts = {}) {
  // Diálogo NATIVO de archivos del SO abierto por el backend (/api/pick-files),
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
        initial_dir: opts.initialDir || '',
      }),
    });
  } catch (e) { r = { error: e.message }; }
  if (r.paths) return r.paths;
  if (r.error === 'unsupported') { toast('Este equipo no tiene selector nativo de archivos (instala zenity o kdialog en Linux)', true); return null; }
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
  // La contraseña del archivo nunca llega al navegador: solo una referencia (conn_ref) que el servidor
  // resuelve al registrar la conexión.
  const form = $('#view').querySelector('form[data-kind="add-postgis"]');
  if (form) {
    let ref = form.querySelector('input[name="conn_ref"]');
    if (!ref) { ref = document.createElement('input'); ref.type = 'hidden'; ref.name = 'conn_ref'; form.appendChild(ref); }
    ref.value = f.conn_ref || '';
    const pw = form.querySelector('[name="password"]');
    if (pw) pw.placeholder = f.password_set ? 'contraseña tomada del archivo (déjala vacía)' : 'contraseña (opcional)';
  }
}

// Soltar una CARPETA del Explorador sobre `el`: el navegador solo da su nombre y su contenido (nunca la ruta), así que
// el backend la busca por nombre y la confirma con una muestra de lo que contiene. Varias coincidencias -> elegir.
function acceptFolderDrop(el, onPath) {
  const off = () => el.classList.remove('drag');
  el.addEventListener('dragover', e => { e.preventDefault(); el.classList.add('drag'); });
  el.addEventListener('dragleave', off);
  el.addEventListener('drop', async e => {
    e.preventDefault();
    off();
    const item = e.dataTransfer && e.dataTransfer.items && e.dataTransfer.items[0];
    const entry = item && item.webkitGetAsEntry ? item.webkitGetAsEntry() : null;
    if (!entry || !entry.isDirectory) return toast('Suelta una carpeta (no un archivo)', true);
    const children = await new Promise(res => entry.createReader().readEntries(es => res(es.slice(0, 20).map(x => x.name)),
                                                                                () => res([])));
    toast(`Buscando la carpeta «${entry.name}» en tu equipo…`);
    let r = {};
    try {
      r = await api('/api/locate-dir', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                         body: JSON.stringify({ name: entry.name, children }) });
    } catch (err) { return toast(err.message, true); }
    const paths = r.paths || [];
    if (!paths.length) return toast(`No encontré «${entry.name}» en tu equipo: usa el botón para elegirla`, true);
    const path = paths.length === 1 ? paths[0] : await chooseAmong(entry.name, paths);
    if (path) await onPath(path);
  });
}

function chooseAmong(name, paths) {
  return new Promise(resolve => {
    openModal(`<h3>Elegir carpeta</h3><p class="sub">Hay varias carpetas «${esc(name)}» con ese contenido. ¿Cuál es?</p>
      <div class="pick-list">${paths.map((p, i) => `<button class="ghost" data-i="${i}">${esc(p)}</button>`).join('')}</div>`);
    $('#modal-body').querySelectorAll('button[data-i]').forEach(b => b.addEventListener('click', () => {
      closeModal();
      resolve(paths[Number(b.dataset.i)]);
    }));
  });
}

async function openDirPicker() {
  // Diálogo NATIVO del SO abierto por el backend (/api/pick-dir): el mismo
  // tipo de ventana que usa el dropzone de Archivos, pero devolviendo la ruta
  // absoluta real. El navegador (input file) nunca entrega rutas del sistema.
  let r = {};
  try {
    r = await api('/api/pick-dir', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title: 'Elegir carpeta' }),
    });
  } catch (e) { r = { error: e.message, status: e.status }; }
  if (r.path) return String(r.path).replace(/\\/g, '/');
  if (!r.error && r.cancelled) return null;
  // Ya hay un diálogo nativo abierto: el backend lo trae al frente; nunca se abre el navegador web encima.
  if (r.status === 409) { toast(r.error, true); return null; }
  return pickDirBrowser(); // SO sin diálogo nativo o si el diálogo nativo falla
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
  const saved = savedView();
  await loadView(saved, 'silent');
  state = await api('/api/state');
  bindChips();
  // la consola de registro ya no se abre sola (tapaba el contenido): botón de terminal o al lanzar un job
  initGlobalSearch();
  startTelemetry();
  startWorkflowEvents();
});

/* ------------------- Avisos de las recetas (WebUI + Windows) ------------------- */
// Los bloques Notify, las recetas detenidas y las que fallan avisan aunque el editor no este abierto: un toast
// aqui y una notificacion del sistema (Windows) si el usuario la permitio.
function askNotifications() {
  try {
    if ('Notification' in window && Notification.permission === 'default') Notification.requestPermission();
  } catch (e) { /* navegador sin notificaciones */ }
}

function startWorkflowEvents() {
  const KIND = { notify: 'Aviso', stopped: 'Detenida', error: 'Con error' };
  let since = Date.now() / 1000;
  const tick = async () => {
    let d;
    try { d = await api('/api/wfe/events?since=' + since); } catch (e) { return; }
    (d.events || []).forEach(ev => {
      const title = `${ev.workflow} · ${KIND[ev.kind] || ev.kind}`;
      toast(title + (ev.message ? ': ' + ev.message : ''), ev.kind === 'error');
      try {
        if ('Notification' in window && Notification.permission === 'granted') {
          new Notification('AtlasGeo · ' + title, { body: ev.message || '', tag: ev.job_id + ':' + ev.at });
        }
      } catch (e) { /* notificacion del sistema opcional */ }
      since = Math.max(since, ev.at);
    });
  };
  setInterval(tick, 4000);
}

/* ----------------------------- Telemetría -------------------------------- */
async function startTelemetry() {
  // Refresco del topbar: CPU / MEM desde /api/telemetry (sin psutil: stdlib).
  // Los pills de telemetría tienen la estructura <i class="dot"></i><span class="txt">…</span>;
  // el setter actualiza solo el .txt para no borrar el dot "live".
  const set = (id, v) => { const el = $(id); if (!el) return; const t = el.querySelector('.txt'); (t || el).textContent = v; };
  const tick = async () => {
    const t0 = performance.now();
    let d = {}, up = true;
    try { d = await api('/api/telemetry'); } catch (e) { up = false; /* topbar opcional */ }
    const lat = Math.round(performance.now() - t0);
    const dot = $('#side-dot'), sub = $('#side-gw-sub');
    if (dot) dot.className = 'side-foot-dot ' + (!up ? 'err' : lat < 400 ? 'ok' : 'warn');
    if (sub) sub.textContent = up ? 'en línea · ' + lat + ' ms' : 'sin respuesta';
    set('#tel-cpu', 'CPU ' + (d.cpu != null ? d.cpu + '%' : '--'));
    set('#tel-mem', 'RAM ' + (d.mem_used != null ? (d.mem_total != null
      ? d.mem_used + ' / ' + d.mem_total + ' GB' : d.mem_used + ' GB') : '--'));
    const latEl = $('#tel-lat');
    set('#tel-lat', lat + ' ms');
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
$('#console-stop').addEventListener('click', async () => {
  if (!activeJob) return;
  try { await api('/api/jobs/' + activeJob + '/cancel', { method: 'POST' }); toast('Deteniendo…'); }
  catch (e) { toast(e.message, true); }
});
$('#console-close').addEventListener('click', () => {
  $('#console').classList.remove('open');
  if (!es) consoleProgress.hide();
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

let flowView = null;

function stopWorkflowPolling() {
  if (workflowTimer) { clearInterval(workflowTimer); workflowTimer = null; }
  if (flowView) { flowView.destroy(); flowView = null; }
}

function startWorkflowPolling() {
  stopWorkflowPolling();
  const LOCAL = '__local__';
  const label = (n) => (n === LOCAL ? 'gateway·local' : n);

  const renderDiagram = (d) => {
    const box = $('#view').querySelector('#workflow-diagram');
    if (!box) { stopWorkflowPolling(); return; }
    if (!flowView || flowView.box !== box) { if (flowView) flowView.destroy(); flowView = new FlowView(box); }
    flowView.update(d);
  };

  const KILLABLE = ['envi', 'qgis', 'metashape', 'arcgispro'];
  const renderRunning = (d) => {
    const el = $('#view').querySelector('#workflow-running');
    if (!el) return;
    const rows = d.running || [];
    if (!rows.length) { el.innerHTML = '<p class="empty">Nada en ejecución ahora.</p>'; return; }
    el.innerHTML = rows.map(r =>
      `<div class="wf-run"><span class="wf-dot"></span><b>${esc(r.tool)}</b> ` +
      `<span class="sub">en ${esc(label(r.server))} · ${Math.round(r.elapsed_s)}s` +
      `${(r.arg_keys || []).length ? ' · args: ' + esc(r.arg_keys.join(', ')) : ''}</span> ` +
      (r.detail ? `<code class="wf-detail" style="display:block;margin:4px 0 2px 18px;white-space:pre-wrap;word-break:break-word;opacity:.85">${esc(r.detail)}</code>` : '') +
      `<button class="btn sm" data-wf-cancel="${esc(r.call_id || '')}" data-wf-server="${esc(r.server || '')}">Descartar</button>` +
      (KILLABLE.includes(r.server) ? ` <button class="btn sm danger" data-wf-kill="${esc(r.server)}">Matar ${esc(r.server)}</button>` : '') +
      `</div>`
    ).join('') + '<div style="margin-top:8px"><button class="btn sm" data-wf-cancel-all>Limpiar todo</button></div>';
    const post = async (url, body) => {
      try {
        const res = await api(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
        if (res.error) throw new Error(res.error);
        return res;
      } catch (e) { toast(e.message, true); return null; }
    };
    el.querySelectorAll('button[data-wf-cancel]').forEach(b => b.addEventListener('click', async () => {
      const cid = b.dataset.wfCancel;
      if (await post('/api/running/cancel', { call_id: cid, server: cid ? '' : b.dataset.wfServer })) toast('Llamada descartada');
    }));
    el.querySelectorAll('button[data-wf-kill]').forEach(b => b.addEventListener('click', async () => {
      if (!window.confirm('¿Matar ' + b.dataset.wfKill + '? Se cerrará el programa y se perderá lo no guardado.')) return;
      const r = await post('/api/processes/kill', { software: b.dataset.wfKill, confirm: true });
      if (r) toast('Cerrado: ' + ((r.killed || []).join(', ') || 'no estaba en ejecución'));
    }));
    const all = el.querySelector('button[data-wf-cancel-all]');
    if (all) all.addEventListener('click', async () => { if (await post('/api/running/cancel', {})) toast('Lista limpiada'); });
  };

  const jobHtml = (j) => {
    const steps = (j.steps || []).map(s =>
      `<span class="wf-step wf-${esc(s.status)}" title="${esc(s.detail || '')}">${esc(s.name)}</span>`
    ).join('<span class="wf-arrow">›</span>');
    const dur = j.duration_s != null ? ` · ${j.duration_s}s` : '';
    return `<div class="wf-job"><div><b>${esc(j.name)}</b> <span class="wf-badge wf-${esc(j.status)}">${esc(j.status)}</span>` +
      `<span class="sub"> ${esc(j.started_at || '')}${dur}</span></div>` +
      `<div class="wf-steps">${steps || '<span class="sub">sin pasos</span>'}</div>` +
      `${j.error ? `<div class="sub t-err">${esc(j.error)}</div>` : ''}</div>`;
  };
  const renderJobs = (d) => {
    const el = $('#view').querySelector('#workflow-jobs');
    if (!el) return;
    const jobs = d.jobs || [];
    if (!jobs.length) { el.innerHTML = '<p class="empty">Sin jobs todavía (validar scripts, etc.).</p>'; return; }
    const open = el.querySelector('details') && el.querySelector('details').open;
    const head = jobs.slice(0, 5).map(jobHtml).join('');
    const rest = jobs.slice(5);
    el.innerHTML = head + (rest.length
      ? `<details class="more"${open ? ' open' : ''}><summary>Ver ${rest.length} más</summary>${rest.map(jobHtml).join('')}</details>` : '');
  };

  let stats = null;
  const renderStats = (d) => {
    const el = $('#view').querySelector('#workflow-stats');
    if (!el) return;
    if (!stats || stats.root !== el) stats = new GatewayStats(el);
    stats.update(d);
  };

  let busy = false;                                   // sin solapar consultas si el servidor tarda mas de 1 s
  const tick = async () => {
    if (busy) return;
    busy = true;
    try {
      let d;
      try { d = await api('/api/gateway/activity'); } catch (e) { return; }
      if (!d || workflowTimer === null) return;      // se salio de la vista mientras llegaba la respuesta
      renderDiagram(d);
      renderRunning(d);
      renderStats(d);
      renderJobs(d);
    } finally { busy = false; }
  };
  workflowTimer = setInterval(tick, 1000);
  tick();
}
