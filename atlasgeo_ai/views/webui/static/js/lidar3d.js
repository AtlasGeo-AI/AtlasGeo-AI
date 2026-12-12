/* ============================================================================
 * AtlasGeo AI WebUI — lidar3d.js
 * Visor 3D LIGERO de la nube de puntos (vista LiDAR). No dibuja millones de
 * puntos: pide al servidor una muestra (<= 60 000) y la proyecta a mano sobre un
 * <canvas> 2D con z-buffer (sin WebGL ni librerías). Rotar = arrastrar; zoom =
 * rueda; doble clic = reencuadrar. Color por clase ASPRS o por altura. Los botones
 * de la derecha lanzan Jobs (clasificar, DTM, CHM...) y, al terminar, el visor
 * pasa solo al archivo nuevo.
 * ========================================================================== */
'use strict';

const LIDAR_CLASS_COLORS = {
  0: '#9aa4b2', 1: '#9aa4b2', 2: '#c69c6d', 3: '#8bd17c', 4: '#4be277', 5: '#1f9d55',
  6: '#ffba61', 7: '#ff6b6b', 9: '#89ceff', 17: '#c792ea', 18: '#ff6b6b',
};
const LIDAR_CLASS_NAMES = {
  0: 'Sin clasif.', 1: 'Sin clasif.', 2: 'Suelo', 3: 'Veg. baja', 4: 'Veg. media', 5: 'Veg. alta',
  6: 'Edificio', 7: 'Ruido', 9: 'Agua', 17: 'Puente', 18: 'Ruido alto',
};
const LIDAR_MAX_POINTS = 60000;

const lidarGlobal = { current: (() => { try { return localStorage.getItem('lidar.current') || ''; } catch (e) { return ''; } })(), pendingOut: '', cache: new Map(),
                      cam: { yaw: -0.7, pitch: 0.75, dist: 2.6, panx: 0, pany: 0 }, mode: 'class', zx: 2 };
let lidarView = null;

function lidarClassColor(cls) {
  const n = Number(cls);
  if (LIDAR_CLASS_COLORS[n]) return LIDAR_CLASS_COLORS[n];
  let h = 0;
  for (const ch of String(cls)) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return `hsl(${h % 360},65%,55%)`;
}

function lidarRgb(css) {
  const c = document.createElement('canvas'); c.width = c.height = 1;
  const g = c.getContext('2d'); g.fillStyle = css; g.fillRect(0, 0, 1, 1);
  const d = g.getImageData(0, 0, 1, 1).data;
  return [d[0], d[1], d[2]];
}

function lidarHeightRamp() {
  const stops = [[0, [43, 80, 170]], [.25, [60, 170, 200]], [.5, [90, 200, 110]], [.75, [240, 210, 80]], [1, [230, 90, 70]]];
  const out = new Uint8ClampedArray(256 * 3);
  for (let i = 0; i < 256; i++) {
    const t = i / 255;
    let k = 0; while (k < stops.length - 2 && t > stops[k + 1][0]) k++;
    const [t0, c0] = stops[k], [t1, c1] = stops[k + 1];
    const u = Math.min(Math.max((t - t0) / (t1 - t0), 0), 1);
    for (let j = 0; j < 3; j++) out[i * 3 + j] = c0[j] + (c1[j] - c0[j]) * u;
  }
  return out;
}
const LIDAR_RAMP = lidarHeightRamp();

// El marco del visor sigue el tema claro/oscuro (data-theme en <html>; claro por defecto). `bg` es el fondo del canvas (RGB).
const LIDAR_THEMES = {
  dark:  { bg: [6, 14, 32],     cBg: 'rgba(6,14,32,0.65)',     cLine: 'rgba(154,164,178,0.7)', cArm: 'rgba(154,164,178,0.8)', cE: '#c9d1dc' },
  light: { bg: [238, 242, 252], cBg: 'rgba(255,255,255,0.8)',  cLine: 'rgba(70,84,120,0.55)',  cArm: 'rgba(70,84,120,0.8)',   cE: '#33405f' },
};
const lidarPalette = () => (document.documentElement.getAttribute('data-theme') === 'dark' ? LIDAR_THEMES.dark : LIDAR_THEMES.light);

class LidarViewer {
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.hidden = new Set();
    this.orbit = false;
    this.ortho = false;
    this.act = null;
    this.dirty = true;
    this.data = null;
    this.classRgb = {};
    this.raf = requestAnimationFrame(this.loop.bind(this));
    this.themeObs = new MutationObserver(() => { this.dirty = true; });
    this.themeObs.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    this.bind();
  }

  destroy() { cancelAnimationFrame(this.raf); this.ro && this.ro.disconnect(); this.themeObs && this.themeObs.disconnect(); }

  bind() {
    const c = this.canvas, cam = lidarGlobal.cam;
    let drag = null;
    const local = e => { const r = c.getBoundingClientRect(); return [(e.clientX - r.left) * c.width / r.width, (e.clientY - r.top) * c.height / r.height]; };
    // Mover la nube (como QGIS): botón derecho/central, Mayús+clic, o clic izquierdo en planta (fuera del modo Zonas).
    c.addEventListener('pointerdown', e => {
      const p = local(e), k = this.compass;
      if (k && e.button === 0 && Math.hypot(p[0] - k.x, p[1] - k.y) <= k.r) { cam.yaw = 0; this.dirty = true; return; }   // clic en la brújula: norte arriba
      const pan = e.button === 1 || e.button === 2 || e.shiftKey || (this.ortho && !lidarZoneActive());
      drag = { x: e.clientX, y: e.clientY, pan }; c.setPointerCapture(e.pointerId);
      if (pan) { c.style.cursor = 'grabbing'; return; }
      if (lidarZoneActive()) { lidarZoneDown(this, p); return; }
      this.orbit = false; this.syncOrbitBtn();
    });
    c.addEventListener('pointermove', e => {
      if (drag && drag.pan) {
        const r = c.getBoundingClientRect();
        cam.panx += (e.clientX - drag.x) * c.width / r.width; cam.pany += (e.clientY - drag.y) * c.height / r.height;
        drag.x = e.clientX; drag.y = e.clientY; this.dirty = true; return;
      }
      if (lidarZoneActive()) { lidarZoneMove(this, local(e), !!drag); return; }
      if (!drag) return;
      cam.yaw -= (e.clientX - drag.x) * 0.008;
      cam.pitch = Math.min(Math.max(cam.pitch + (e.clientY - drag.y) * 0.008, -0.05), 1.55);
      drag = { x: e.clientX, y: e.clientY, pan: false }; this.dirty = true;
    });
    const end = () => {
      const wasPan = drag && drag.pan;
      drag = null;
      if (wasPan) { c.style.cursor = ''; return; }
      if (lidarZoneActive()) lidarZoneUp(this);
    };
    c.addEventListener('pointerup', end); c.addEventListener('pointercancel', end);
    c.addEventListener('contextmenu', e => e.preventDefault());
    c.addEventListener('wheel', e => {
      e.preventDefault();
      const old = cam.dist, p = local(e);
      cam.dist = Math.min(Math.max(old * (e.deltaY > 0 ? 1.1 : 0.9), 0.8), 8);
      // el zoom se acerca al puntero: el punto bajo el cursor no se mueve
      const k = Math.pow(old / cam.dist, this.ortho ? 2 : 1), ox = p[0] - c.width / 2, oy = p[1] - c.height / 2;
      cam.panx = ox - (ox - cam.panx) * k; cam.pany = oy - (oy - cam.pany) * k;
      this.dirty = true;
    }, { passive: false });
    c.addEventListener('dblclick', () => this.orient());
    this.ro = new ResizeObserver(() => { this.resize(); });
    this.ro.observe(c.parentElement);
    this.resize();
  }

  syncOrbitBtn() { const b = $('#lidar-orbit'); if (b) b.classList.toggle('on', this.orbit); }

  resize() {
    const p = this.canvas.parentElement, dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.max(p.clientWidth, 200), h = Math.max(p.clientHeight, 200);
    this.canvas.width = Math.round(w * dpr); this.canvas.height = Math.round(h * dpr);
    this.canvas.style.width = w + 'px'; this.canvas.style.height = h + 'px';
    this.zbuf = new Float32Array(this.canvas.width * this.canvas.height);
    this.img = this.ctx.createImageData(this.canvas.width, this.canvas.height);
    this.dirty = true;
  }

  reset() { Object.assign(lidarGlobal.cam, { yaw: -0.7, pitch: 0.75, dist: 2.6, panx: 0, pany: 0 }); this.dirty = true; }

  /* Reorientar: encuadra la nube y pone el norte arriba (en planta se conserva la vista cenital). */
  orient() {
    if (this.ortho) Object.assign(lidarGlobal.cam, { yaw: 0, pitch: Math.PI / 2, dist: 2.6, panx: 0, pany: 0 });
    else this.reset();
    this.dirty = true;
  }

  /* Brújula: la flecha roja «N» apunta al norte proyectado según la rotación actual; clic = norte arriba. */
  drawCompass() {
    const { ctx, canvas } = this, cam = lidarGlobal.cam;
    const k = canvas.width / (canvas.clientWidth || canvas.width), r = 30 * k;
    const x = canvas.width - r - 16 * k, y = r + 56 * k;           // debajo de la barra del flujo por zonas
    this.compass = { x, y, r };
    const sp = Math.sin(cam.pitch), dir = (vx, vy) => {           // vector unitario en pantalla + cuánto se ve (0..1)
      const l = Math.hypot(vx, vy) || 1e-9;
      return [vx / l, -vy / l, Math.min(l, 1)];
    };
    const n = dir(-Math.sin(cam.yaw), Math.cos(cam.yaw) * sp);
    const e = dir(Math.cos(cam.yaw), Math.sin(cam.yaw) * sp);
    const pal = lidarPalette();
    ctx.save();
    ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.fillStyle = pal.cBg; ctx.fill();
    ctx.lineWidth = 1.5 * k; ctx.strokeStyle = pal.cLine; ctx.stroke();
    ctx.lineCap = 'round'; ctx.font = `bold ${Math.round(12 * k)}px sans-serif`; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    const arm = (v, len, col, w) => {
      ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x + v[0] * len * Math.max(v[2], 0.3), y + v[1] * len * Math.max(v[2], 0.3));
      ctx.strokeStyle = col; ctx.lineWidth = w * k; ctx.stroke();
    };
    arm([-n[0], -n[1], n[2]], r * 0.55, pal.cArm, 2);                 // sur
    arm(e, r * 0.6, pal.cArm, 2);                                      // este
    arm(n, r * 0.7, '#ff4d4d', 3.5);                                                  // norte
    const m = Math.max(n[2], 0.3);
    ctx.fillStyle = '#ff4d4d'; ctx.fillText('N', x + n[0] * (r * 0.7 * m + 8 * k), y + n[1] * (r * 0.7 * m + 8 * k));
    ctx.fillStyle = pal.cE; ctx.fillText('E', x + e[0] * (r * 0.6 * Math.max(e[2], 0.3) + 8 * k), y + e[1] * (r * 0.6 * Math.max(e[2], 0.3) + 8 * k));
    ctx.restore();
  }

  setData(d) {
    const n = d.points.length;
    const ex = d.extent || { x: 1, y: 1, z: 1 };
    const big = Math.max(ex.x, ex.y, 1e-9);
    this.sx = ex.x / big; this.sy = ex.y / big; this.sz = Math.min(ex.z / big, 1.5);
    this.px = new Float32Array(n); this.py = new Float32Array(n); this.pz = new Float32Array(n);
    this.pc = new Uint8Array(n); this.ph = new Uint8Array(n);
    for (let i = 0; i < n; i++) {
      const p = d.points[i];
      this.px[i] = (p[0] - 0.5) * this.sx; this.py[i] = (p[1] - 0.5) * this.sy; this.pz[i] = p[3] || 0;
      this.pc[i] = Math.min(p[2], 255); this.ph[i] = Math.round((p[3] || 0) * 255);
    }
    this.n = n; this.data = d;
    for (const cls of Object.keys(d.classification_counts || {})) this.classRgb[cls] = lidarRgb(lidarClassColor(cls));
    this.dirty = true;
  }

  loop() {
    this.raf = requestAnimationFrame(this.loop.bind(this));
    if (this.orbit) { lidarGlobal.cam.yaw += 0.006; this.dirty = true; }
    if (this.dirty) { this.dirty = false; this.draw(); }
  }

  draw() {
    const { canvas, ctx, img, zbuf } = this;
    const W = canvas.width, H = canvas.height;
    const buf = img.data;
    const bg = lidarPalette().bg;
    for (let i = 0; i < buf.length; i += 4) { buf[i] = bg[0]; buf[i + 1] = bg[1]; buf[i + 2] = bg[2]; buf[i + 3] = 255; }
    if (!this.data) { ctx.putImageData(img, 0, 0); return; }
    zbuf.fill(1e9);
    const cam = lidarGlobal.cam, zx = lidarGlobal.zx * this.sz;
    const cy = Math.cos(cam.yaw), sy = Math.sin(cam.yaw), cp = Math.cos(cam.pitch), sp = Math.sin(cam.pitch);
    const f = Math.min(W, H) * 0.95 * (1 / cam.dist) * 3.4, cx = W / 2 + cam.panx, cyy = H / 2 + cam.pany;
    const byHeight = lidarGlobal.mode === 'height';
    const size = Math.max(2, Math.round(W / 420));
    const zc = this.sz * lidarGlobal.zx / 2;
    for (let i = 0; i < this.n; i++) {
      const cls = this.pc[i];
      if (this.hidden.has(cls)) continue;
      const x = this.px[i], y = this.py[i], z = this.pz[i] * zx - zc;
      const x1 = x * cy - y * sy, y1 = x * sy + y * cy;            // giro alrededor de Z
      const y2 = y1 * sp + z * cp, z2 = y1 * cp - z * sp;          // inclinación
      const depth = cam.dist + z2;
      if (depth < 0.2) continue;
      const scale = this.ortho ? f / cam.dist : f / depth;
      const sx = Math.round(cx + x1 * scale), sy2 = Math.round(cyy - y2 * scale);
      if (sx < 0 || sy2 < 0 || sx >= W - size || sy2 >= H - size) continue;
      let r, g, b;
      if (byHeight) { const h = this.ph[i] * 3; r = LIDAR_RAMP[h]; g = LIDAR_RAMP[h + 1]; b = LIDAR_RAMP[h + 2]; }
      else { const c = this.classRgb[cls] || [154, 164, 178]; r = c[0]; g = c[1]; b = c[2]; }
      const shade = Math.min(Math.max(1.25 - depth * 0.18, 0.55), 1.15);
      r = Math.min(255, r * shade); g = Math.min(255, g * shade); b = Math.min(255, b * shade);
      for (let dy = 0; dy < size; dy++) {
        let o = (sy2 + dy) * W + sx;
        for (let dx = 0; dx < size; dx++, o++) {
          if (depth < zbuf[o]) { zbuf[o] = depth; const q = o * 4; buf[q] = r; buf[q + 1] = g; buf[q + 2] = b; }
        }
      }
    }
    ctx.putImageData(img, 0, 0);
    this.drawZones();
    this.drawCompass();
  }
}

/* ------------------------------ Vista LiDAR ------------------------------ */
function bindLidarView() {
  if (lidarView) { lidarView.destroy(); lidarView = null; }
  const canvas = $('#lidar-canvas');
  if (!canvas) return;
  lidarView = new LidarViewer(canvas);
  const G = lidarGlobal;

  const sel = $('#lidar-select');
  if (sel) sel.addEventListener('change', () => lidarSelect(sel.value));
  $('#lidar-mode').querySelectorAll('button').forEach(b => b.addEventListener('click', () => {
    G.mode = b.dataset.mode; lidarView.dirty = true;
    $('#lidar-mode').querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b));
    lidarZBar();
  }));
  const orbit = $('#lidar-orbit');
  orbit.addEventListener('click', () => { if (lidarZoneActive()) return; lidarView.orbit = !lidarView.orbit; lidarView.syncOrbitBtn(); });
  $('#lidar-top').addEventListener('click', () => { Object.assign(G.cam, { pitch: 1.55, yaw: 0, panx: 0, pany: 0 }); lidarView.dirty = true; });
  $('#lidar-orient').addEventListener('click', () => { lidarView.orbit = false; lidarView.syncOrbitBtn(); lidarView.orient(); });
  const zx = $('#lidar-zx');
  zx.textContent = 'Z×' + G.zx;
  zx.addEventListener('click', () => { G.zx = G.zx >= 8 ? 1 : G.zx * 2; zx.textContent = 'Z×' + G.zx; lidarView.dirty = true; });
  $('#lidar-mode').querySelectorAll('button').forEach(x => x.classList.toggle('on', x.dataset.mode === G.mode));

  document.querySelectorAll('[data-lidar-job]').forEach(b => b.addEventListener('click', () => lidarRunJob(b)));
  const keep = $('#lidar-keep');
  if (keep) keep.addEventListener('click', async () => {
    if (!G.current) return;
    const vis = Object.keys((lidarView.data || {}).classification_counts || {}).filter(c => !lidarView.hidden.has(Number(c)));
    if (!vis.length) return toast('No hay clases visibles', true);
    const out = await lidarSavePath(G.current, '_filtered');       // directo al workspace (nombre único)
    if (!out) return;
    startJob('lidar-filter-points', { path: G.current, keep_classifications: vis.join(','), output_path: out });
  });

  bindLidarStage();
  bindLidarZones();
  bindLidarAuto();
  const refresh = $('#lidar-refresh');
  if (refresh) refresh.addEventListener('click', () => lidarRefreshFiles(true));
  const wsSel = $('#drop-workspace');                      // solo workspaces ACTIVOS
  if (wsSel) {
    try {
      const saved = localStorage.getItem('atlasgeo.lidar.ws');
      if (saved && [...wsSel.options].some(o => o.value === saved)) wsSel.value = saved;
    } catch (e) { /* sin almacenamiento */ }
    wsSel.addEventListener('change', () => {
      try { localStorage.setItem('atlasgeo.lidar.ws', wsSel.value); } catch (e) { /* noop */ }
      lidarRefreshFiles(false, true);
    });
  }
  lidarRefreshFiles(false, true);
  clearInterval(G.filesTimer);
  G.filesTimer = setInterval(() => { if ($('#lidar-canvas')) lidarRefreshFiles(false); else clearInterval(G.filesTimer); }, 5000);

  if (G.current) lidarSelect(G.current, true);
}

async function lidarRefreshFiles(manual, force) {
  const sel = $('#lidar-select');
  if (!sel) return;
  const wsEl = $('#drop-workspace');
  if (!wsEl) {                                             // sin workspaces activos no hay nubes que mostrar
    lidarGlobal.trainFiles = []; lidarRenderTrainList();
    sel.innerHTML = '<option value="">Activa un workspace para empezar</option>';
    return;
  }
  let d;
  const wsAsked = wsEl.value;
  try { d = await api('/api/lidar/files?workspace=' + encodeURIComponent(wsAsked)); }
  catch (e) { if (manual) toast(e.message, true); return; }
  if (!d || !Array.isArray(d.files)) return;                 // respuesta de error / sin lista
  if (wsEl.value !== wsAsked) return;                         // se cambio de workspace mientras llegaba: respuesta vieja
  lidarGlobal.trainFiles = d.files; lidarRenderTrainList();
  const known = new Set([...sel.querySelectorAll('option')].map(o => o.value).filter(Boolean));
  const fresh = d.files.filter(f => !known.has(f.path));
  const cur = lidarGlobal.current;
  if (!force && !fresh.length && !(known.size !== d.files.length && d.files.length)) { if (manual) toast('Lista al día'); return; }
  const by = {};
  d.files.forEach(f => { (by[f.workspace] = by[f.workspace] || []).push(f); });
  sel.innerHTML = `<option value="">${d.files.length ? 'Elige una nube…' : 'Sin nubes en este workspace: sube un .las/.laz'}</option>` + Object.keys(by).map(ws =>
    `<optgroup label="${esc(ws)}">` + by[ws].map(f => `<option value="${esc(f.path)}">${esc(f.name)}</option>`).join('') + '</optgroup>').join('');
  if (cur && !d.files.some(f => f.path === cur) && lidarIsStaged(cur)) {   // solo resultados en vista previa
    const o = document.createElement('option'); o.value = cur; o.textContent = basename(cur); sel.appendChild(o);
  }
  sel.value = cur || '';
  if (!force && fresh.length && known.size) toast(fresh.length === 1 ? 'Nube nueva: ' + fresh[0].name : fresh.length + ' nubes nuevas');
}

async function lidarPending(path, suffix, stage, ext) {
  if (stage && suffix) {                       // el servidor dice dónde quedará en la vista previa
    try {
      const r = await lidarPost('/api/lidar/stage-path', { path, suffix, ext: ext || '' });
      lidarGlobal.pendingOut = r.path; return;
    } catch (e) { toast(e.message, true); }
  }
  const m = /^(.*?)(\.[^./\\]+)?$/.exec(path);
  lidarGlobal.pendingOut = suffix ? (m[1] + suffix + (m[2] || '.las')) : '';
}

function lidarJobDone(status, error) {
  const G = lidarGlobal;
  if (G.autoBusy) { G.autoBusy = false; if (status === 'error' || status === 'cancelled') lidarAutoReport(status === 'error' ? 'El MDT automático falló (revisa la consola)' : 'Detenido'); }
  const zone = G.zoneRunning, src = lidarSource();
  if (zone) {
    G.zoneRunning = false; G.zoneJob = '';
    lidarZonesOf(src).forEach(z => {
      if (G.runNames.has(z.name) && (z.status === 'pendiente' || z.status === 'procesando')) z.status = status === 'error' ? 'error' : 'detenida';
    });
    if (status === 'error') { lidarZoneMsg(error || 'El proceso falló (revisa la consola)'); toast(error || 'El proceso falló', true); }
    G.runNames = new Set();
  }
  // éxito, o zonas detenidas con al menos una terminada (el archivo parcial existe): el visor pasa al resultado
  const usable = status === true || status === 'success' || (status === 'cancelled' && zone && G.zoneDone > 0);
  if (usable && G.pendingOut) {
    if (/\.(las|laz)$/i.test(G.pendingOut)) G.resultOf.set(src, G.pendingOut);   // un MDT/DSM no reemplaza a la nube clasificada
    if (!lidarIsStaged(G.pendingOut) && G.pendingOut !== src) G.origin.set(G.pendingOut, src);
    G.current = G.pendingOut; try { localStorage.setItem('lidar.current', G.current); } catch (e) { /* sin almacenamiento */ } G.cache.delete(G.current);
  }
  G.pendingOut = '';
  lidarRenderZones();
  lidarUpdateResultToggle();
}

const lidarRes = () => (($('#lidar-res') || {}).value || '').trim() || '1.0';

/* Método elegido en el paso 2: 'cal' (suelo calibrado + MDT/DSM) o 'ml' (machine learning, clases). */
function lidarMethod() { return (($('#lidar-method .on') || {}).dataset || {}).method || 'cal'; }

function lidarSetMethod(m) {
  document.querySelectorAll('#lidar-method button').forEach(b => b.classList.toggle('on', b.dataset.method === m));
  document.querySelectorAll('[data-method-panel]').forEach(el => { el.hidden = el.dataset.methodPanel !== m; });
  try { localStorage.setItem('lidar.method', m); } catch (e) { /* sin almacenamiento */ }
}

/* Clasificar zonas con el método elegido: Calibrado (suelo) o Machine Learning (suelo, edificios, vegetación).
 * Los productos (MDT, DSM, CHM, vegetación) se generan después desde la nube clasificada, con cualquiera de los dos. */
function lidarProcess(list) {
  const G = lidarGlobal, src = lidarSource();
  if (!src) return toast('Elige una nube primero', true);
  if (lidarMethod() === 'ml') { G.products = null; lidarRenderProducts(); return lidarZonesRun(list); }
  if (!G.auto || G.auto.source !== src) return toast('Primero calibra: marca una zona representativa y pulsa «Calibrar en zona»', true);
  G.products = null; lidarRenderProducts();
  lidarZonesRun(list, {
    method: 'ground-auto', params: JSON.stringify(G.auto.best), resolution: lidarRes(),
    mdt: '0', dsm: '0', keep_top: '1',                 // solo clasifica; MDT/DSM/CHM se piden después (paso 4)
    full: ($('#lidar-opt-full') || {}).checked ? '1' : '0',
    complete: (($('#lidar-opt-complete') || { checked: true }).checked) ? '1' : '0',   // ruido, edificios y vegetación
  });
}

/* Selector Nube / MDT / DSM (aparece al procesar zonas; se puede usar mientras avanza) */
function lidarRenderProducts() {
  const G = lidarGlobal, box = $('#lidar-products');
  if (!box) return;
  const pr = G.products;
  if (!pr || pr.source !== lidarSource()) { box.hidden = true; box.innerHTML = ''; return; }
  const items = [['Nube', pr.cloud], ['MDT', pr.mdt], ['DSM', pr.dsm]].filter(x => x[1]);
  box.hidden = false;
  box.innerHTML = items.map(([n, path]) => `<button type="button" data-path="${esc(path)}" class="${G.current === path ? 'on' : ''}">${n}</button>`).join('');
  box.querySelectorAll('button').forEach(b => b.addEventListener('click', () => lidarSelect(b.dataset.path, true)));
}

/* Divide la nube en una cuadrícula de zonas (solo donde hay puntos, según la muestra del visor) */
function lidarZoneGrid() {
  const G = lidarGlobal, view = lidarView;
  if (G.zoneRunning) return;
  if (!view || !view.data || !view.data.bbox) return toast('Carga una nube primero', true);
  if (G.current !== lidarSource()) return toast('Vuelve al original («Original») para dividir en zonas', true);
  const { min, max } = view.data.bbox, W = max[0] - min[0], H = max[1] - min[1];
  let size = Number((($('#lidar-zone-size') || {}).value || '').replace(',', '.'));
  if (!(size > 0)) size = Math.max(20, Math.round(Math.sqrt(W * H / 30) / 10) * 10 || 20);
  const nx = Math.max(1, Math.ceil(W / size)), ny = Math.max(1, Math.ceil(H / size));
  if (nx * ny > 400) return toast(`Serían ${nx * ny} zonas: usa un tamaño mayor`, true);
  const occ = new Set();
  for (const p of view.data.points) occ.add(Math.min(nx - 1, Math.floor(p[0] * W / size)) * ny + Math.min(ny - 1, Math.floor(p[1] * H / size)));
  const list = lidarZonesNow();
  let n = list.reduce((m, z) => Math.max(m, Number((/^Zona (\d+)$/.exec(z.name) || [])[1] || 0)), 0), made = 0;
  for (let i = 0; i < nx; i++) for (let j = 0; j < ny; j++) {
    if (!occ.has(i * ny + j)) continue;
    const bb = [min[0] + i * size, min[1] + j * size, Math.min(min[0] + (i + 1) * size, max[0]), Math.min(min[1] + (j + 1) * size, max[1])]
      .map(v => Math.round(v * 100) / 100);
    if (list.some(z => zoneOverlaps(bb, z.bbox))) continue;
    list.push({ name: 'Zona ' + (++n), bbox: bb, status: 'pendiente', sel: false }); made++;
  }
  lidarRenderZones();
  if (made) lidarSetZoneMode(true);                                  // las zonas se ven sobre la nube en planta
  toast(made ? `${made} zonas de ${size} m creadas` : 'No se crearon zonas nuevas (ya hay zonas encima)', !made);
}

/* MDT automático: calibra en la zona marcada (validación cruzada, sin puntos de control) y genera el MDT completo. */
function lidarAutoReport(lines) {
  lidarGlobal.autoLines = lines || null;                       // la vista se redibuja al terminar un Job: se restaura al volver a enlazarla
  const box = $('#lidar-auto-report');
  if (!box) return;
  box.hidden = !lines;
  box.innerHTML = lines ? (Array.isArray(lines) ? lines : [lines]).map(esc).join('<br>') : '';
}

function lidarAutoData(d) {
  const G = lidarGlobal;
  if (d.calibration) {
    const c = d.calibration, m = c.best_metrics || {}, pr = c.profile || {};
    G.auto = { source: lidarSource(), best: { ...c.best, _profile: c.profile } };   // el perfil permite adaptar cada tesela
    lidarAutoReport([`Terreno: ${pr.label} (pendiente mediana ${pr.slope_p50_deg}°, P90 ${pr.slope_p90_deg}°, relieve ${pr.relief_m} m)`,
      `Elegida: ${c.best.name}`,
      `RMSE ${m.rmse} m · P95 ${m.p95} m · cobertura ${m.cover_pct}% (de ${c.table.length} probadas)`,
      'Listo: marca las zonas a procesar y pulsa «Procesar marcadas».']);
  } else if (d.qc) {
    const q = d.qc;
    lidarAutoReport([`MDT listo · RMSE ${q.rmse_m} m · P95 ${q.p95_m} m (validación cruzada interna)`,
      `Picos eliminados ${Number(q.spikes_removed).toLocaleString()} · huecos rellenados ${q.filled_pct}% · suavizado ${q.smooth_sigma_cells} celdas`,
      q.consensus ? `Consenso SMRF/CSF: coinciden ${q.consensus.agree_pct}% · discrepan ${q.consensus.disagree_pct}% (fuerte ${q.consensus.disagree_big_pct}%)` : 'Sin contraste entre métodos.',
      q.tiles_to_review.length ? `Revisar teselas: ${q.tiles_to_review.join(', ')} (poco suelo o vegetación densa)` : 'Sin teselas sospechosas.']);
  }
}

function bindLidarAuto() {
  const G = lidarGlobal;
  if (G.autoLines) lidarAutoReport(G.autoLines);
  const on = (id, fn) => { const b = $(id); if (b) b.addEventListener('click', fn); };
  const res = () => (($('#lidar-res') || {}).value || '').trim() || '1.0';
  on('#lidar-auto-cal', async () => {
    const src = lidarSource();
    if (!src) return toast('Elige una nube primero', true);
    if (G.current !== src) return toast('Vuelve al original («Original») para elegir la zona de calibración', true);
    const zs = lidarZonesNow(), z = zs.filter(q => q.sel)[0] || zs[zs.length - 1];
    if (!z) return toast('Activa «Zonas» y dibuja un rectángulo pequeño (≈200×200 m) sobre terreno representativo', true);
    G.pendingOut = ''; G.auto = null; G.autoBusy = true; lidarAutoReport('0% · Calibrando en la zona marcada…');
    await startJob('lidar-auto-dtm', { path: src, bbox: z.bbox.join(','), calibrate_only: '1', resolution: res() });
  });
  on('#lidar-auto-run', async () => {
    const src = lidarSource();
    if (!src) return toast('Elige una nube primero', true);
    const extra = G.auto && G.auto.source === src ? { params: JSON.stringify(G.auto.best) } : {};
    if (!extra.params) lidarAutoReport('Sin calibración: se calibra sola en una ventana automática (mejor: usa «Calibrar en zona»).');
    G.autoBusy = true; lidarAutoReport('0% · Iniciando el MDT automático…');
    const out = await lidarSavePath(src, '_mdt_auto', '.tif');          // el MDT se guarda directamente en el workspace
    if (!out) { G.autoBusy = false; lidarAutoReport(null); return; }
    await startJob('lidar-auto-dtm', { path: src, output_path: out, resolution: (($('#lidar-prod-res') || {}).value || '').trim() || res(), ...extra });
  });
}

/* Nube sobre la que trabajan los botones: la que se ve, o —si se está viendo un MDT/DSM— el resultado clasificado (o el original). */
function lidarWorkCloud() {
  const G = lidarGlobal;
  if (/\.(las|laz)$/i.test(G.current || '')) {
    // viendo el ORIGINAL pero ya clasificado en este flujo: los productos salen del resultado (el original no trae suelo y es enorme)
    const res = G.current === lidarSource() ? G.resultOf.get(G.current) : '';
    return res || G.current;
  }
  return G.resultOf.get(lidarSource()) || lidarSource() || G.current;
}

const lidarIsStaged = p => /[\\/]vista_previa_lidar[\\/][^\\/]+$/i.test(p || '');   // vista previa: dentro del workspace

/* Productos: su ruta DIRECTA en el workspace (nombre único, nunca pisa nada). Deja pendingOut listo para abrirlo al terminar. */
async function lidarSavePath(cloud, suffix, ext) {
  try {
    const r = await lidarPost('/api/lidar/stage-path', { path: cloud, suffix, ext: ext || '', save: true });
    lidarGlobal.pendingOut = r.path; return r.path;
  } catch (e) { toast(e.message, true); return ''; }
}

/* Si la nube clasificada sigue en la vista previa (el usuario no pulsó Guardar/Descargar/Descartar) y se pide un
 * producto, se guarda antes en el workspace: el producto sale de la nube guardada y la clasificación no se pierde. */
async function lidarSaveWorkCloud(cloud) {
  const G = lidarGlobal;
  if (!lidarIsStaged(cloud)) return cloud;
  const src = lidarSource();
  try {
    const r = await lidarPost('/api/lidar/commit', { path: cloud });
    G.cache.delete(cloud);
    if (src && src !== cloud) { G.resultOf.set(src, r.path); G.origin.set(r.path, src); }
    if (G.products && G.products.cloud === cloud) G.products.cloud = r.path;
    if (G.current === cloud) { G.current = r.path; try { localStorage.setItem('lidar.current', G.current); } catch (e) { /* sin almacenamiento */ } }
    lidarStageBar(null);
    toast('Nube clasificada guardada en ' + (r.workspace || 'el workspace') + ': ' + basename(r.path));
    lidarRefreshFiles(false);
    return r.path;
  } catch (e) { toast('No se pudo guardar la nube clasificada: ' + e.message, true); return ''; }
}

async function lidarRunJob(btn) {
  const G = lidarGlobal;
  if (!G.current) return toast('Elige una nube primero', true);
  const params = JSON.parse(btn.dataset.params || '{}');
  const save = params.save === '1';
  delete params.save;
  const cloud = save ? await lidarSaveWorkCloud(lidarWorkCloud()) : lidarWorkCloud();
  if (!cloud) return;
  const res = ($('#lidar-prod-res') || {}).value, cell = ($('#lidar-cell') || {}).value;
  if (res) { params.resolution = res; }
  if (cell) { params.cell_size = cell; }
  if (btn.dataset.lidarJob === 'lidar-classify-ml') {
    params.model = ($('#lidar-model') || {}).value || 'auto';
    params.device = lidarDevice();
    const nm = (($('#lidar-model-name') || {}).value || '').trim();
    if (nm && params.model === 'auto') params.save_model = nm;
  }
  if (btn.dataset.lidarJob === 'lidar-generate-dem') {
    // clases desactivadas en la leyenda = fuera de la superficie (p. ej. dejar solo Suelo para un MDT limpio)
    const counts = Object.keys((lidarView && lidarView.data || {}).classification_counts || {});
    const vis = counts.filter(c => !lidarView.hidden.has(Number(c)));
    if (lidarView && lidarView.hidden.size && !vis.length) return toast('No hay clases visibles', true);
    if (lidarView && lidarView.hidden.size) params.classes = vis.join(',');
  }
  const raster = btn.dataset.lidarJob === 'lidar-generate-dem' || btn.dataset.lidarJob === 'lidar-chm';
  if (raster && !(($('#lidar-prod-clean') || {}).checked)) params.clean = '0';       // por defecto se alisan las huellas de edificios
  if (raster && !(($('#lidar-prod-fill') || { checked: true }).checked)) params.fill_gaps = '0';   // por defecto, huecos en suave
  { const cs = (($('#lidar-clean-slope') || {}).value || '').trim(); if (raster && cs) params.clean_slope = cs; }   // pendiente máx. donde se corrige
  if (raster && (($('#lidar-prod-tiled') || {}).checked)) {      // opcional: menos RAM, con diferencias mínimas en los bordes
    params.tiled = '1';
    params.tile_size = (($('#lidar-tile-size') || {}).value || '').trim() || '500';
  }
  if (save) {
    const out = await lidarSavePath(cloud, btn.dataset.suffix || '', raster ? '.tif' : '');
    if (!out) return;
    params.output_path = out;
  } else {
    await lidarPending(cloud, btn.dataset.suffix || '', params.stage === '1', raster ? '.tif' : '');
    // la vista previa reserva un nombre unico: el Job escribe justo ahi (otra corrida no lo pisa)
    if (params.stage === '1' && lidarIsStaged(lidarGlobal.pendingOut)) params.output_path = lidarGlobal.pendingOut;
  }
  startJob(btn.dataset.lidarJob, { path: cloud, ...params });
}

/* Barra de vista previa: el resultado de clasificar se ve ANTES de guardarse. */
function lidarStageBar(d) {
  const bar = $('#lidar-stagebar');
  if (bar) bar.hidden = !(d && d.staged);
}

async function lidarPost(url, body) {
  return api(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
}

function bindLidarStage() {
  const G = lidarGlobal;
  const on = (id, fn) => { const b = $(id); if (b) b.addEventListener('click', fn); };
  on('#lidar-commit', async () => {
    try {
      const r = await lidarPost('/api/lidar/commit', { path: G.current });
      G.cache.delete(G.current);
      let extra = 0;
      const pr = G.products;
      if (pr && [pr.cloud, pr.mdt, pr.dsm].includes(G.current)) {            // guarda también el resto de productos de la corrida
        for (const other of [pr.cloud, pr.mdt, pr.dsm]) {
          if (!other || other === G.current) continue;
          try { await lidarPost('/api/lidar/commit', { path: other }); extra++; } catch (e) { /* ese producto no existe */ }
        }
        G.products = null;
      }
      toast('Guardado en ' + (r.workspace || 'el workspace') + ': ' + basename(r.path) + (extra ? ` (+${extra} producto${extra > 1 ? 's' : ''})` : ''));
      await lidarRefreshFiles(false);
      lidarSelect(r.path, true);
    } catch (e) { toast(e.message, true); }
  });
  on('#lidar-download', () => {
    const a = document.createElement('a');
    a.href = '/api/lidar/download?path=' + encodeURIComponent(G.current);
    a.download = basename(G.current);
    document.body.appendChild(a); a.click(); a.remove();
  });
  on('#lidar-discard', async () => {
    try {
      const r = await lidarPost('/api/lidar/discard', { path: G.current });
      G.cache.delete(G.current);
      const pr = G.products;
      if (pr && [pr.cloud, pr.mdt, pr.dsm].includes(G.current)) {
        for (const other of [pr.cloud, pr.mdt, pr.dsm]) {
          if (other && other !== G.current) { try { await lidarPost('/api/lidar/discard', { path: other }); } catch (e) { /* no existía */ } }
        }
        G.products = null; lidarRenderProducts();
      }
      if (r.source) G.resultOf.delete(r.source);
      lidarSelect(r.source || '', true);
      toast('Vista previa descartada');
    } catch (e) { toast(e.message, true); }
  });
  on('#lidar-train', async () => {
    const name = (($('#lidar-model-name') || {}).value || '').trim();
    const paths = [...(G.trainSel || [])];
    if (!paths.length) return toast('Marca al menos una nube ya clasificada', true);
    if (!name) return toast('Escribe un nombre para el modelo', true);
    const replace = !!(($('#lidar-train-replace') || {}).checked);
    await startJob('lidar-train-model', { paths, name, device: lidarDevice(), replace });
    G.trainedName = name;                       // al terminar, el selector de «Clasificar» queda en este modelo
  });
  const mn = $('#lidar-model-name');             // la vista se repinta al terminar un Job: el nombre se recuerda
  if (mn) {
    try { mn.value = localStorage.getItem('lidar.modelName') || mn.value; } catch (e) { /* sin almacenamiento */ }
    mn.addEventListener('input', () => { try { localStorage.setItem('lidar.modelName', mn.value); } catch (e) { /* sin almacenamiento */ } lidarModelInfo(); });
  }
  lidarLoadModels();
}

function lidarRenderTrainList() {
  const G = lidarGlobal, box = $('#lidar-train-files');
  if (!box) return;
  G.trainSel = G.trainSel || new Set();
  const files = (G.trainFiles || []).filter(f => /\.la[sz]$/i.test(f.path));
  box.innerHTML = files.length ? files.map(f => `<label class="lopt"><input type="checkbox" data-train="${esc(f.path)}"${G.trainSel.has(f.path) ? ' checked' : ''}> ${esc(f.name)}</label>`).join('')
    : '<div class="zempty">No hay nubes en los workspaces.</div>';
  box.querySelectorAll('input[data-train]').forEach(c => c.addEventListener('change', () => {
    c.checked ? G.trainSel.add(c.dataset.train) : G.trainSel.delete(c.dataset.train);
    lidarTrainBtn();
  }));
  lidarTrainBtn();
}

function lidarTrainBtn() {
  const b = $('#lidar-train'); if (b) b.disabled = !(lidarGlobal.trainSel && lidarGlobal.trainSel.size);
}

function lidarModelInfo() {
  const G = lidarGlobal, dl = $('#lidar-model-names'), info = $('#lidar-model-info');
  const models = (G.models || []).filter(m => !m.error);
  if (dl) dl.innerHTML = models.map(m => `<option value="${esc(m.name)}">`).join('');
  if (!info) return;
  const nm = (($('#lidar-model-name') || {}).value || '').trim();
  const m = models.find(x => x.name === nm);
  info.textContent = m ? `El modelo «${nm}» ya existe (${m.n_clouds || 1} nube(s), ${(m.n_train || 0).toLocaleString()} puntos de muestra${m.macro_f1 ? ', F1 ' + m.macro_f1 : ''}): las nubes marcadas se le AÑADIRÁN.`
    : (nm ? `Se creará un modelo nuevo «${nm}».` : '');
}

async function lidarLoadModels() {
  const sel = $('#lidar-model');
  if (!sel) return;
  try {
    const d = await api('/api/lidar/models');
    const keep = sel.value;
    sel.innerHTML = '<option value="auto">Auto (sin modelo: entrena en cada zona, no se guarda)</option>' +
      d.models.filter(m => !m.error).map(m => `<option value="${esc(m.name)}">${esc(m.name)}` +
        (m.macro_f1 ? ` · F1 ${m.macro_f1}` : '') + (m.spacing_m ? '' : ' · reentrenar (no guarda la densidad)') + '</option>').join('');
    // Prioridad: el elegido ahora > el recordado (localStorage) > el modelo entrenado más reciente > Auto
    let saved = ''; try { saved = localStorage.getItem('lidar.model') || ''; } catch (e) { /* sin almacenamiento */ }
    const has = v => v && [...sel.options].some(o => o.value === v);
    const newest = d.models.filter(m => !m.error).sort((a, b) => String(b.created || '').localeCompare(String(a.created || '')))[0];
    const want = (has(lidarGlobal.trainedName) && lidarGlobal.trainedName) || (has(keep) && keep !== 'auto' && keep) || (has(saved) && saved) || (newest && newest.name) || 'auto';
    sel.value = has(want) ? want : 'auto';
    if (has(lidarGlobal.trainedName)) lidarGlobal.trainedName = '';   // se conserva hasta que el modelo exista (el Job aún puede estar corriendo)
    if (!sel.dataset.bound) {
      sel.dataset.bound = '1';
      sel.addEventListener('change', () => { try { localStorage.setItem('lidar.model', sel.value); } catch (e) { /* sin almacenamiento */ } });
    }
    if (d.error) { const b = $('[data-lidar-job="lidar-classify-ml"]'); if (b) b.title = d.error; }
    lidarGlobal.models = d.models || []; lidarModelInfo();
    const note = $('#lidar-device-note');
    if (note && d.gpu) note.textContent = d.gpu.available ? `GPU lista: ${d.gpu.name} (${d.gpu.free_mb} MB libres)` : `Se usará la CPU/RAM del equipo — ${d.gpu.reason || 'sin GPU'}`;
  } catch (e) { /* sin modelos: queda solo "Auto" */ }
}

async function lidarSelect(path, quiet) {
  const G = lidarGlobal;
  G.current = path || '';
  try { localStorage.setItem('lidar.current', G.current); } catch (e) { /* sin almacenamiento */ }
  const sel = $('#lidar-select');
  if (sel && sel.value !== G.current) {
    if (![...sel.options].some(o => o.value === G.current) && G.current) {
      const o = document.createElement('option'); o.value = G.current; o.textContent = basename(G.current); sel.appendChild(o);
    }
    sel.value = G.current;
  }
  const hid = $('#lidar-path'); if (hid) hid.value = G.current;
  document.querySelectorAll('#view input.sync-path').forEach(i => { i.value = G.current; });
  const empty = $('#lidar-empty'), meta = $('#lidar-meta');
  const enable = (on) => document.querySelectorAll('[data-lidar-job],#lidar-keep').forEach(b => { b.disabled = !on; });
  let live = false;
  const isDem = /\.tiff?$/i.test(G.current);
  lidarStageBar(null);
  if (!G.current) G.source = '';
  lidarRenderZones();
  if (!G.current) { enable(false); lidarZBar(); if (empty) { empty.style.display = 'flex'; empty.textContent = 'Elige o sube una nube de puntos'; } return; }
  enable(!isDem);                                   // los Jobs trabajan sobre nubes, no sobre el raster
  if (empty) { empty.style.display = 'flex'; empty.textContent = isDem ? 'Cargando superficie…' : 'Cargando nube…'; }
  try {
    // Job de zonas en curso: «Resultado» muestra el avance parcial (instantánea ligera), sin esperar al final
    live = !!(G.zoneRunning && G.pendingOut && G.current === G.pendingOut);
    let d = (live || isDem) ? null : G.cache.get(G.current);
    if (!d) {
      if (lidarView) { lidarView.data = null; lidarView.dirty = true; lidarZBar(); }   // no dejar dibujada la nube anterior mientras carga
      d = await api(live ? '/api/lidar/live-preview' : (isDem ? '/api/lidar/dem-preview' : '/api/lidar/preview'), { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: G.current, max_points: LIDAR_MAX_POINTS }) });
      if (!live && !isDem) {
        G.cache.set(G.current, d);
        while (G.cache.size > 4) G.cache.delete(G.cache.keys().next().value);   // cada nube trae hasta 60 000 puntos: no acumular
      }
    }
    if (G.current !== path && path) return;               // el usuario ya eligió otra
    if (!lidarView) return;
    lidarView.hidden = new Set();
    lidarView.setData(d);
    if (empty) empty.style.display = 'none';
    if (d.dem) {
      G.mode = 'height';                              // el relieve se lee por altura
      $('#lidar-mode').querySelectorAll('button').forEach(x => x.classList.toggle('on', x.dataset.mode === 'height'));
    }
    if (meta) meta.textContent = d.dem ? `${basename(G.current)} · ${d.extent.z_min.toFixed(2)} – ${d.extent.z_max.toFixed(2)} m (desnivel ${d.extent.z.toFixed(2)} m) · vista reducida ${d.grid[0]}×${d.grid[1]}; el .tif guardado es completo`
      : d.live ? `${basename(G.current)} · avance parcial (se actualiza tras cada zona)`
      : `${basename(G.current)} · ${Number(d.total_points).toLocaleString()} pts` + (d.sampled ? ` · muestra ${Number(d.sample_size).toLocaleString()}` : '');
    lidarLegend(d.classification_counts);
    lidarZBar();
    // lo guardado en el workspace desde este flujo (nube clasificada, MDT, DSM...) sigue ligado a su original
    G.source = d.live ? (d.source || G.source) : (d.staged ? (d.source || G.current) : (G.origin.get(G.current) || G.current));
    lidarStageBar(d);
    lidarRenderZones();
    lidarUpdateResultToggle();
    lidarRenderProducts();
    if (!quiet) toast(d.staged ? 'Vista previa lista: revisa y guarda o descarta' : 'Nube cargada');
  } catch (e) {
    if (live || (isDem && G.zoneRunning)) { toast(live ? e.message : 'Aún no hay MDT/DSM: termina la primera zona', true); return lidarSelect(lidarSource(), true); }   // aún sin zonas terminadas: vuelve al original
    lidarView && (lidarView.data = null, lidarView.dirty = true);
    lidarZBar();
    if (empty) { empty.style.display = 'flex'; empty.textContent = 'No se pudo cargar: ' + e.message; }
    if (meta) meta.textContent = '';
  }
}

/* Barra de altitud de la vista «Altura»: la misma rampa de colores que el visor, de la cota mínima a la máxima. */
function lidarZBar() {
  const bar = $('#lidar-zbar'), ticks = $('#lidar-zbar-ticks');
  if (!bar || !ticks) return;
  const ex = lidarView && lidarView.data && lidarView.data.extent;
  const show = lidarGlobal.mode === 'height' && ex && Number.isFinite(ex.z_min) && Number.isFinite(ex.z_max);
  bar.hidden = !show;
  if (!show) return;
  const span = ex.z_max - ex.z_min, dec = span < 10 ? 2 : span < 100 ? 1 : 0;
  ticks.innerHTML = [1, 0.75, 0.5, 0.25, 0].map(t => `<span>${(ex.z_min + span * t).toFixed(dec)} m</span>`).join('');
}

function lidarLegend(counts) {
  const box = $('#lidar-legend');
  if (!box || !lidarView) return;
  const entries = Object.entries(counts || {}).sort((a, b) => Number(a[0]) - Number(b[0]));
  box.innerHTML = entries.map(([cls, n]) =>
    `<button type="button" class="lchip2" data-cls="${esc(cls)}"><i style="background:${lidarClassColor(cls)}"></i>` +
    `${esc(LIDAR_CLASS_NAMES[cls] || 'Clase ' + cls)} <b>${Number(n).toLocaleString()}</b></button>`).join('');
  box.querySelectorAll('.lchip2').forEach(b => b.addEventListener('click', () => {
    const c = Number(b.dataset.cls);
    if (lidarView.hidden.has(c)) lidarView.hidden.delete(c); else lidarView.hidden.add(c);
    b.classList.toggle('off', lidarView.hidden.has(c));
    lidarView.dirty = true;
  }));
}

/* ------------------------------ Zonas (nubes grandes) ------------------------------
 * "Zonas" pasa el visor a planta ortogonal. Arrastrar en vacío DIBUJA un rectángulo (nombre automático
 * «Zona N»); arrastrar dentro de uno lo MUEVE y arrastrar su borde lo REDIMENSIONA. Al acercarse a otra zona
 * (o al borde de la nube) se PEGA sola, y nunca quedan traslapadas. Se marcan las zonas a procesar (o ▶ una sola,
 * o «pendientes» para el resto en automático); cada corrida se ACUMULA en el mismo resultado. Todo se procesa
 * con ML de a una zona (RAM = una zona). «Detener» para tras la etapa en curso y conserva lo terminado. */
Object.assign(lidarGlobal, { zones: new Map(), zoneMode: false, zoneJob: '', zoneRunning: false, zoneDone: 0,
                             runNames: new Set(), source: '', resultOf: new Map(), origin: new Map() });
const ZONE_COLORS = { pendiente: '#ffba61', procesando: '#ff8a3d', hecho: '#4be277', error: '#ff6b6b', 'vacía': '#9aa4b2', detenida: '#ff6b6b' };
const ZEPS = 1e-6;

function lidarSource() { return lidarGlobal.source || lidarGlobal.current; }
function lidarZonesOf(path) {
  const G = lidarGlobal;
  if (!G.zones.has(path)) G.zones.set(path, []);
  return G.zones.get(path);
}
const lidarZonesNow = () => lidarZonesOf(lidarSource());

/* pantalla (px del canvas) <-> coordenadas reales, solo válido en planta ortogonal */
LidarViewer.prototype.orthoScale = function () {
  const W = this.canvas.width, H = this.canvas.height, cam = lidarGlobal.cam;
  return Math.min(W, H) * 0.95 * (1 / cam.dist) * 3.4 / cam.dist;
};
LidarViewer.prototype.screenToReal = function (px, py) {
  const d = this.data; if (!d || !d.bbox) return null;
  const sc = this.orthoScale();
  const cam = lidarGlobal.cam;
  const n0 = ((px - this.canvas.width / 2 - cam.panx) / sc) / this.sx + 0.5;
  const n1 = ((this.canvas.height / 2 + cam.pany - py) / sc) / this.sy + 0.5;
  const { min, max } = d.bbox;
  return [min[0] + n0 * (max[0] - min[0]), min[1] + n1 * (max[1] - min[1])];
};
LidarViewer.prototype.realToScreen = function (x, y) {
  const { min, max } = this.data.bbox, sc = this.orthoScale();
  const n0 = (x - min[0]) / ((max[0] - min[0]) || 1), n1 = (y - min[1]) / ((max[1] - min[1]) || 1);
  const cam = lidarGlobal.cam;
  return [this.canvas.width / 2 + cam.panx + (n0 - 0.5) * this.sx * sc, this.canvas.height / 2 + cam.pany - (n1 - 0.5) * this.sy * sc];
};
LidarViewer.prototype.metersPerPx = function () {
  const { min, max } = this.data.bbox;
  return ((max[0] - min[0]) || 1) / (this.sx * this.orthoScale());
};
LidarViewer.prototype.drawZones = function () {
  const G = lidarGlobal;
  if (!lidarZoneActive() || !this.data || !this.data.bbox) return;
  const ctx = this.ctx, dpr = this.canvas.width / (this.canvas.clientWidth || this.canvas.width);
  ctx.save();
  ctx.font = `600 ${Math.round(12 * dpr)}px sans-serif`; ctx.textBaseline = 'top';
  const paint = (bb, color, label, dash, fill, thick) => {
    const a = this.realToScreen(bb[0], bb[1]), b = this.realToScreen(bb[2], bb[3]);
    const x = Math.min(a[0], b[0]), y = Math.min(a[1], b[1]), w = Math.abs(a[0] - b[0]), h = Math.abs(a[1] - b[1]);
    ctx.setLineDash(dash ? [6 * dpr, 4 * dpr] : []); ctx.lineWidth = (thick ? 3 : 2) * dpr; ctx.strokeStyle = color;
    if (fill) { ctx.fillStyle = color + '33'; ctx.fillRect(x, y, w, h); }
    ctx.strokeRect(x, y, w, h);
    if (label) { ctx.fillStyle = color; ctx.fillText(label, x + 5 * dpr, y + 4 * dpr); }
  };
  const act = this.act;
  for (const z of lidarZonesNow()) {
    const editing = act && act.zone === z && act.preview;
    paint(editing ? act.preview : z.bbox, editing ? '#89ceff' : (ZONE_COLORS[z.status] || '#ffba61'), z.name, !!editing,
          z.status === 'hecho' || z.status === 'procesando', z.sel);
  }
  if (act && act.mode === 'draw' && act.preview) paint(act.preview, '#89ceff', '', true, false, false);
  ctx.restore();
};

/* ---- geometría: pegado (snap) y anti-traslape. bbox = [x0, y0, x1, y1] en coordenadas reales ---- */
function zoneOverlapExt(a, b) { return { w: Math.min(a[2], b[2]) - Math.max(a[0], b[0]), h: Math.min(a[3], b[3]) - Math.max(a[1], b[1]) }; }
function zoneOverlaps(a, b) { const o = zoneOverlapExt(a, b); return o.w > ZEPS && o.h > ZEPS; }

function zoneSnap(view, box, moving, ignore) {
  const thr = 10 * view.metersPerPx(), bb = view.data.bbox;              // 10 px de imán
  const xs = [bb.min[0], bb.max[0]], ys = [bb.min[1], bb.max[1]];
  lidarZonesNow().forEach(z => { if (z !== ignore) { xs.push(z.bbox[0], z.bbox[2]); ys.push(z.bbox[1], z.bbox[3]); } });
  const near = (v) => { let d = null; for (const c of (v.list)) { const k = c - v.at; if (Math.abs(k) <= thr && (d === null || Math.abs(k) < Math.abs(d))) d = k; } return d; };
  const b = box.slice();
  if (moving.shift) {                                                    // mover: se desplaza entero, mismo tamaño
    const pick = (a, c) => (a === null ? c : (c === null ? a : (Math.abs(a) <= Math.abs(c) ? a : c)));
    const dx = pick(near({ at: b[0], list: xs }), near({ at: b[2], list: xs }));
    const dy = pick(near({ at: b[1], list: ys }), near({ at: b[3], list: ys }));
    if (dx !== null) { b[0] += dx; b[2] += dx; }
    if (dy !== null) { b[1] += dy; b[3] += dy; }
    return b;
  }
  if (moving.l) { const d = near({ at: b[0], list: xs }); if (d !== null) b[0] += d; }
  if (moving.r) { const d = near({ at: b[2], list: xs }); if (d !== null) b[2] += d; }
  if (moving.b) { const d = near({ at: b[1], list: ys }); if (d !== null) b[1] += d; }
  if (moving.t) { const d = near({ at: b[3], list: ys }); if (d !== null) b[3] += d; }
  return b;
}

/* Deja `box` sin traslape: mover = empuja fuera por el eje de menor penetración; dibujar/redimensionar = recorta
 * la arista que se está moviendo. Devuelve null si no hay forma (se revierte). */
function zoneResolve(view, box, moving, ignore) {
  const bb = view.data.bbox;
  const others = lidarZonesNow().filter(z => z !== ignore).map(z => z.bbox);
  let b = box.slice();
  if (moving.shift) {                                                    // que no se salga de la nube
    const w = b[2] - b[0], h = b[3] - b[1];
    b[0] = Math.min(Math.max(b[0], bb.min[0]), bb.max[0] - w); b[2] = b[0] + w;
    b[1] = Math.min(Math.max(b[1], bb.min[1]), bb.max[1] - h); b[3] = b[1] + h;
  } else {
    b[0] = Math.max(b[0], bb.min[0]); b[1] = Math.max(b[1], bb.min[1]); b[2] = Math.min(b[2], bb.max[0]); b[3] = Math.min(b[3], bb.max[1]);
  }
  for (let i = 0; i < 8; i++) {
    const o = others.find(q => zoneOverlaps(b, q));
    if (!o) return (b[2] - b[0] >= 1 && b[3] - b[1] >= 1) ? b : null;
    const ov = zoneOverlapExt(b, o);
    if (moving.shift) {
      const cx = (b[0] + b[2]) / 2, cy = (b[1] + b[3]) / 2, ox = (o[0] + o[2]) / 2, oy = (o[1] + o[3]) / 2;
      if (ov.w < ov.h) { const d = cx < ox ? -ov.w : ov.w; b[0] += d; b[2] += d; }
      else { const d = cy < oy ? -ov.h : ov.h; b[1] += d; b[3] += d; }
      if (b[0] < bb.min[0] - ZEPS || b[2] > bb.max[0] + ZEPS || b[1] < bb.min[1] - ZEPS || b[3] > bb.max[1] + ZEPS) return null;
    } else {
      const opts = [];
      if (moving.l && o[2] < b[2]) opts.push([ov.w, 0, o[2]]);
      if (moving.r && o[0] > b[0]) opts.push([ov.w, 2, o[0]]);
      if (moving.b && o[3] < b[3]) opts.push([ov.h, 1, o[3]]);
      if (moving.t && o[1] > b[1]) opts.push([ov.h, 3, o[1]]);
      if (!opts.length) return null;
      opts.sort((p, q) => p[0] - q[0]);
      b[opts[0][1]] = opts[0][2];
    }
  }
  return null;
}

/* ---- interacción con el mouse (coordenadas del canvas en px) ---- */
function zoneHit(view, p) {
  const tol = 7 * (view.canvas.width / (view.canvas.clientWidth || view.canvas.width));
  const zs = lidarZonesNow();
  for (let i = zs.length - 1; i >= 0; i--) {
    const bb = zs[i].bbox, a = view.realToScreen(bb[0], bb[1]), c = view.realToScreen(bb[2], bb[3]);
    const x0 = Math.min(a[0], c[0]), x1 = Math.max(a[0], c[0]), yt = Math.min(a[1], c[1]), yb = Math.max(a[1], c[1]);
    if (p[0] < x0 - tol || p[0] > x1 + tol || p[1] < yt - tol || p[1] > yb + tol) continue;
    const edges = { l: Math.abs(p[0] - x0) <= tol, r: Math.abs(p[0] - x1) <= tol, t: Math.abs(p[1] - yt) <= tol, b: Math.abs(p[1] - yb) <= tol };
    // pantalla: yt (arriba) = y1 real = arista 't'; yb (abajo) = y0 real = arista 'b'
    return { zone: zs[i], edges, edge: edges.l || edges.r || edges.t || edges.b };
  }
  return null;
}

function lidarZoneDown(view, p) {
  const G = lidarGlobal;
  if (G.zoneRunning || !view.data) return;
  if (G.current !== lidarSource()) return toast('Estás viendo el resultado: pulsa «Original» para dibujar o mover zonas', true);
  const hit = zoneHit(view, p), real = view.screenToReal(p[0], p[1]);
  if (hit) view.act = { mode: hit.edge ? 'resize' : 'move', zone: hit.zone, edges: hit.edges, start: real, orig: hit.zone.bbox.slice() };
  else view.act = { mode: 'draw', start: real, p0: p };
}

function lidarZoneMove(view, p, down) {
  if (!view.data) return;
  const a = view.act;
  if (!down || !a) {                                                    // solo cursor
    const h = !lidarGlobal.zoneRunning ? zoneHit(view, p) : null;
    let cur = 'crosshair';
    if (h) {
      const e = h.edges;
      cur = !h.edge ? 'move' : ((e.l || e.r) && (e.t || e.b)) ? ((e.l && e.t) || (e.r && e.b) ? 'nwse-resize' : 'nesw-resize') : (e.l || e.r) ? 'ew-resize' : 'ns-resize';
    }
    view.canvas.style.cursor = cur;
    return;
  }
  const r = view.screenToReal(p[0], p[1]);
  if (!r) return;
  const dx = r[0] - a.start[0], dy = r[1] - a.start[1];
  let b, moving;
  if (a.mode === 'move') { b = [a.orig[0] + dx, a.orig[1] + dy, a.orig[2] + dx, a.orig[3] + dy]; moving = { shift: true }; }
  else if (a.mode === 'resize') {
    b = a.orig.slice(); moving = a.edges;
    if (moving.l) b[0] = Math.min(a.orig[0] + dx, a.orig[2] - 1);
    if (moving.r) b[2] = Math.max(a.orig[2] + dx, a.orig[0] + 1);
    if (moving.b) b[1] = Math.min(a.orig[1] + dy, a.orig[3] - 1);
    if (moving.t) b[3] = Math.max(a.orig[3] + dy, a.orig[1] + 1);
  } else { b = [Math.min(a.start[0], r[0]), Math.min(a.start[1], r[1]), Math.max(a.start[0], r[0]), Math.max(a.start[1], r[1])]; moving = { l: 1, r: 1, b: 1, t: 1 }; a.moved = Math.hypot(p[0] - a.p0[0], p[1] - a.p0[1]) > 8; }
  a.preview = zoneSnap(view, b, moving, a.zone);
  a.moving = moving; a.dirtyMove = true;
  view.dirty = true;
}

function lidarZoneUp(view) {
  const a = view.act; view.act = null; view.dirty = true;
  if (!a || !a.preview || (a.mode === 'draw' && !a.moved)) return;
  const b = zoneResolve(view, a.preview, a.moving, a.zone);
  if (!b) { if (a.mode !== 'draw') toast('No cabe sin traslapar: se mantuvo la posición'); return; }
  const r2 = b.map(v => Math.round(v * 100) / 100);
  if (a.mode === 'draw') lidarZoneAdd(r2);
  else { a.zone.bbox = r2; if (a.zone.status === 'hecho' || a.zone.status === 'error' || a.zone.status === 'detenida') a.zone.status = 'pendiente'; lidarRenderZones(); }
}

function lidarZoneAdd(bbox) {
  const list = lidarZonesNow();
  const n = list.reduce((m, z) => Math.max(m, Number((/^Zona (\d+)$/.exec(z.name) || [])[1] || 0)), 0) + 1;
  list.push({ name: 'Zona ' + n, bbox, status: 'pendiente', sel: false });
  lidarRenderZones();
}

function lidarRenderZones() {
  const G = lidarGlobal, box = $('#lidar-zone-list');
  if (!box) return;
  const list = lidarZonesNow(), busy = G.zoneRunning;
  $('#lidar-zone-count').textContent = list.length;
  box.innerHTML = list.length ? list.map((z, i) => {
    const w = Math.round(z.bbox[2] - z.bbox[0]), h = Math.round(z.bbox[3] - z.bbox[1]);
    return `<div class="lzone ${esc(z.status)}"><input type="checkbox" data-zsel="${i}" ${z.sel ? 'checked' : ''} ${busy ? 'disabled' : ''} title="Marcar para procesar">` +
      `<input data-zi="${i}" value="${esc(z.name)}" ${busy ? 'disabled' : ''}>` +
      `<small>${w}×${h} m</small><span class="zst">${esc(z.status)}</span>` +
      `<button data-zrun="${i}" title="Procesar solo esta zona" ${busy ? 'disabled' : ''}>▶</button>` +
      `<button data-zdel="${i}" title="Quitar" ${busy ? 'disabled' : ''}>×</button></div>`;
  }).join('') : '<div class="zempty">Para nubes grandes: activa «Zonas» en el visor y arrastra para dibujar rectángulos. Arrástralos para moverlos (se pegan solos a los vecinos), márcalos y procésalos.</div>';
  box.querySelectorAll('input[data-zsel]').forEach(c => c.addEventListener('change', () => { list[Number(c.dataset.zsel)].sel = c.checked; lidarRenderZones(); }));
  box.querySelectorAll('input[data-zi]').forEach(inp => inp.addEventListener('change', () => {
    const z = list[Number(inp.dataset.zi)]; let v = inp.value.trim();
    if (v) { let n = v, k = 2; while (list.some(q => q !== z && q.name === n)) n = `${v} (${k++})`; z.name = n; }
    lidarRenderZones();
  }));
  box.querySelectorAll('button[data-zdel]').forEach(b => b.addEventListener('click', () => { list.splice(Number(b.dataset.zdel), 1); lidarRenderZones(); }));
  box.querySelectorAll('button[data-zrun]').forEach(b => b.addEventListener('click', () => lidarProcess([list[Number(b.dataset.zrun)]])));
  const marked = list.filter(z => z.sel), pending = list.filter(z => z.status !== 'hecho');
  const set = (id, fn) => { const el = $(id); if (el) fn(el); };
  set('#lidar-zone-run', el => { el.textContent = `Procesar marcadas (${marked.length})`; el.disabled = busy || !marked.length; el.hidden = busy; });
  set('#lidar-zone-pending', el => { el.textContent = `Procesar pendientes (${pending.length})`; el.disabled = busy || !pending.length; el.hidden = busy; });
  set('#lidar-zone-stop', el => { el.hidden = !busy; });
  set('#lidar-zone-all', el => { el.textContent = marked.length === list.length && list.length ? 'Desmarcar todas' : 'Marcar todas'; el.disabled = busy || !list.length; });
  set('#lidar-zone-clear', el => { el.disabled = busy; });
  if (lidarView) lidarView.dirty = true;
}

function lidarZoneMsg(text) {
  const el = $('#lidar-zone-msg'); if (!el) return;
  el.hidden = !text; el.textContent = text || '';
}

/* «Dibujando zonas» solo aplica sobre el ORIGINAL (planta fija). Al ver un resultado el visor es 3D libre:
 * rotar, mover y zoom. */
function lidarZoneActive() { const G = lidarGlobal; return !!G.zoneMode && G.current === lidarSource(); }

function lidarSyncView() {
  const G = lidarGlobal;
  if (!lidarView) return;
  const want = lidarZoneActive();
  if (want && !lidarView.ortho) {
    if (Math.abs(G.cam.pitch - Math.PI / 2) > 1e-6) G.camSaved = { ...G.cam };
    Object.assign(G.cam, { pitch: Math.PI / 2, yaw: 0 }); lidarView.orbit = false; lidarView.syncOrbitBtn();
  } else if (!want && lidarView.ortho) {
    if (G.camSaved) Object.assign(G.cam, G.camSaved);
    lidarView.canvas.style.cursor = '';
  }
  lidarView.ortho = want; lidarView.dirty = true;
}

function lidarSetZoneMode(on) {
  const G = lidarGlobal;
  G.zoneMode = on;
  const t = $('#lidar-zones-toggle'); if (t) t.classList.toggle('on', on);
  const stage = $('#lidar-stage'); if (stage) stage.classList.toggle('zoning', on);
  lidarSyncView();
  if (on && G.current && G.current !== lidarSource()) lidarSelect(lidarSource(), true);    // dibujar siempre sobre el original
}

function lidarDevice() { return ($('#lidar-device') || {}).value || 'auto'; }

async function lidarZonesRun(list, extra) {
  const G = lidarGlobal, src = lidarSource();
  if (G.zoneRunning) return;
  if (!src || !list.length) return toast('Nada que procesar: marca zonas (o usa ▶ / «pendientes»)', true);
  list.forEach(z => { z.status = 'pendiente'; });
  G.runNames = new Set(list.map(z => z.name)); G.zoneDone = 0; lidarZoneMsg('');
  if (extra && extra.method === 'ground-auto') { G.autoBusy = true; lidarAutoReport('0% · Iniciando el procesamiento por zonas…'); }
  // directo al workspace: la primera corrida crea un archivo con nombre único; las siguientes sobre la misma nube
  // ACUMULAN en ese mismo archivo (las zonas ya hechas se conservan). Un resultado antiguo en la vista previa también sirve.
  const prev = G.resultOf.get(src);
  const out = prev && /\.(las|laz)$/i.test(prev) ? prev
    : await lidarSavePath(src, extra && extra.method === 'ground-auto' ? '_suelo_zonas' : '_zonas_ml');
  if (!out) { list.forEach(z => { z.status = 'pendiente'; }); G.runNames = new Set(); lidarRenderZones(); return; }
  G.pendingOut = out;
  const res = await startJob('lidar-classify-zones', {
    path: src, output_path: out, model: ($('#lidar-model') || {}).value || 'auto', device: lidarDevice(),
    zones: JSON.stringify(list.map(z => ({ name: z.name, bbox: z.bbox }))), ...(extra || {}),
  });
  if (!res) { G.runNames = new Set(); return; }
  G.zoneJob = res.job_id; G.zoneRunning = true; lidarRenderZones(); lidarUpdateResultToggle();
}

function bindLidarZones() {
  const G = lidarGlobal;
  const on = (id, fn) => { const b = $(id); if (b) b.addEventListener('click', fn); };
  on('#lidar-zones-toggle', () => lidarSetZoneMode(!G.zoneMode));
  document.querySelectorAll('#lidar-method button').forEach(b => b.addEventListener('click', () => lidarSetMethod(b.dataset.method)));
  let m0 = 'cal'; try { m0 = localStorage.getItem('lidar.method') || 'cal'; } catch (e) { /* sin almacenamiento */ }
  lidarSetMethod(m0 === 'ml' ? 'ml' : 'cal');
  on('#lidar-zone-clear', () => { if (G.zoneRunning) return; G.zones.set(lidarSource(), []); lidarRenderZones(); });
  on('#lidar-zone-reset', async () => {
    if (G.zoneRunning) return toast('Detén el proceso antes de reiniciar', true);
    const src = lidarSource(), res = G.resultOf.get(src);
    try {
      // solo se borra lo que está en la vista previa; lo guardado en el workspace se conserva (la próxima corrida crea otro)
      if (res && lidarIsStaged(res)) { await lidarPost('/api/lidar/discard', { path: res }); G.cache.delete(res); }
      const pr = G.products;
      if (pr) {
        for (const other of [pr.cloud, pr.mdt, pr.dsm]) {
          if (other && other !== res && lidarIsStaged(other)) { try { await lidarPost('/api/lidar/discard', { path: other }); } catch (e) { /* no existía */ } }
        }
        G.products = null; lidarRenderProducts();
      }
    } catch (e) { return toast(e.message, true); }
    if (res && !lidarIsStaged(res)) toast('El resultado anterior queda guardado en el workspace: ' + basename(res));
    G.resultOf.delete(src); G.zoneDone = 0;
    lidarZonesOf(src).forEach(z => { z.status = 'pendiente'; });
    lidarZoneMsg('');
    await lidarSelect(src, true);
    if (!res || lidarIsStaged(res)) toast('Resultado descartado: zonas pendientes');
  });
  on('#lidar-zone-all',() => { const l = lidarZonesNow(), all = l.length && l.every(z => z.sel); l.forEach(z => { z.sel = !all; }); lidarRenderZones(); });
  on('#lidar-zone-run', () => lidarProcess(lidarZonesNow().filter(z => z.sel)));
  on('#lidar-zone-grid', lidarZoneGrid);
  on('#lidar-zone-pending', () => lidarProcess(lidarZonesNow().filter(z => z.status !== 'hecho')));
  on('#lidar-zone-stop', async () => {
    if (!G.zoneJob) return;
    try { await lidarPost('/api/jobs/' + G.zoneJob + '/cancel', {}); toast('Deteniendo… termina la etapa en curso'); }
    catch (e) { toast(e.message, true); }
  });
  on('#lidar-result-toggle', () => {
    const src = lidarSource(), res = lidarResultPath();
    if (!res) return;
    lidarSelect(G.current === res ? src : res, true);
  });
  lidarSetZoneMode(G.zoneMode);
  lidarRenderZones();
}

/* Resultado a mostrar: el terminado, o (con un Job de zonas en curso) el avance parcial. */
function lidarResultPath() {
  const G = lidarGlobal;
  return G.resultOf.get(lidarSource()) || (G.zoneRunning && G.pendingOut ? G.pendingOut : '');
}

function lidarUpdateResultToggle() {
  const G = lidarGlobal, b = $('#lidar-result-toggle');
  if (!b) return;
  const res = lidarResultPath();
  b.hidden = !res;
  if (res) b.textContent = G.current === res ? 'Original' : 'Resultado';
}

/* estado por zona a partir de las líneas del Job: "[zona Zona 1] hecho · ..." */
function lidarJobLine(text) {
  const pr = /^\[productos\] (\{.*\})$/.exec(text || '');
  if (pr) { try { lidarGlobal.products = { ...JSON.parse(pr[1]), source: lidarSource() }; lidarRenderProducts(); } catch (e) { /* ignora */ } return; }
  const pm = /^\[\s*(\d+)%\]\s*(.*)$/.exec(text || '');
  if (pm && lidarGlobal.autoBusy) lidarAutoReport(`${pm[1]}% · ${pm[2]}`);
  const am = /^\[autodtm\] (\{.*\})$/.exec(text || '');
  if (am) { try { lidarAutoData(JSON.parse(am[1])); } catch (e) { /* línea truncada: se ignora */ } return; }
  const m = /^\[zona (.+?)\] (procesando|hecho|error|vacía|cancelada)(.*)$/.exec(text || '');
  if (!m) return;
  const z = lidarZonesNow().find(q => q.name === m[1]);
  if (!z) return;
  z.status = m[2] === 'cancelada' ? 'detenida' : m[2];
  if (m[2] === 'hecho') {
    lidarGlobal.zoneDone++;
    const G = lidarGlobal;
    const pr = G.products, viewing = G.current === G.pendingOut || (pr && (G.current === pr.mdt || G.current === pr.dsm));
    if (G.zoneRunning && viewing) setTimeout(() => lidarSelect(G.current, true), 600);   // refresca el avance
  }
  if (m[2] === 'error') lidarZoneMsg(`${z.name}: ${m[3].replace(/^ · /, '')}`);
  lidarRenderZones();
}
