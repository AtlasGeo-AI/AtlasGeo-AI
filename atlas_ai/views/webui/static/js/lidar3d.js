/* ============================================================================
 * AtlasAI WebUI — lidar3d.js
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

const lidarGlobal = { current: localStorage.getItem('lidar.current') || '', pendingOut: '', cache: new Map(),
                      cam: { yaw: -0.7, pitch: 0.75, dist: 2.6 }, mode: 'class', zx: 2 };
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

class LidarViewer {
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.hidden = new Set();
    this.orbit = false;
    this.dirty = true;
    this.data = null;
    this.classRgb = {};
    this.raf = requestAnimationFrame(this.loop.bind(this));
    this.bind();
  }

  destroy() { cancelAnimationFrame(this.raf); this.ro && this.ro.disconnect(); }

  bind() {
    const c = this.canvas, cam = lidarGlobal.cam;
    let drag = null;
    c.addEventListener('pointerdown', e => { drag = { x: e.clientX, y: e.clientY }; c.setPointerCapture(e.pointerId); this.orbit = false; this.syncOrbitBtn(); });
    c.addEventListener('pointermove', e => {
      if (!drag) return;
      cam.yaw -= (e.clientX - drag.x) * 0.008;
      cam.pitch = Math.min(Math.max(cam.pitch + (e.clientY - drag.y) * 0.008, -0.05), 1.55);
      drag = { x: e.clientX, y: e.clientY }; this.dirty = true;
    });
    const end = () => { drag = null; };
    c.addEventListener('pointerup', end); c.addEventListener('pointercancel', end);
    c.addEventListener('wheel', e => {
      e.preventDefault();
      cam.dist = Math.min(Math.max(cam.dist * (e.deltaY > 0 ? 1.1 : 0.9), 0.8), 8); this.dirty = true;
    }, { passive: false });
    c.addEventListener('dblclick', () => this.reset());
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

  reset() { Object.assign(lidarGlobal.cam, { yaw: -0.7, pitch: 0.75, dist: 2.6 }); this.dirty = true; }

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
    for (let i = 0; i < buf.length; i += 4) { buf[i] = 6; buf[i + 1] = 14; buf[i + 2] = 32; buf[i + 3] = 255; }
    if (!this.data) { ctx.putImageData(img, 0, 0); return; }
    zbuf.fill(1e9);
    const cam = lidarGlobal.cam, zx = lidarGlobal.zx * this.sz;
    const cy = Math.cos(cam.yaw), sy = Math.sin(cam.yaw), cp = Math.cos(cam.pitch), sp = Math.sin(cam.pitch);
    const f = Math.min(W, H) * 0.95 * (1 / cam.dist) * 3.4, cx = W / 2, cyy = H / 2;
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
      const scale = f / depth;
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
  }));
  const orbit = $('#lidar-orbit');
  orbit.addEventListener('click', () => { lidarView.orbit = !lidarView.orbit; lidarView.syncOrbitBtn(); });
  $('#lidar-top').addEventListener('click', () => { Object.assign(G.cam, { pitch: 1.55, yaw: 0 }); lidarView.dirty = true; });
  const zx = $('#lidar-zx');
  zx.textContent = 'Z×' + G.zx;
  zx.addEventListener('click', () => { G.zx = G.zx >= 4 ? 1 : G.zx + 1; zx.textContent = 'Z×' + G.zx; lidarView.dirty = true; });
  $('#lidar-mode').querySelectorAll('button').forEach(x => x.classList.toggle('on', x.dataset.mode === G.mode));

  document.querySelectorAll('[data-lidar-job]').forEach(b => b.addEventListener('click', () => lidarRunJob(b)));
  const keep = $('#lidar-keep');
  if (keep) keep.addEventListener('click', () => {
    if (!G.current) return;
    const vis = Object.keys((lidarView.data || {}).classification_counts || {}).filter(c => !lidarView.hidden.has(Number(c)));
    if (!vis.length) return toast('No hay clases visibles', true);
    lidarPending(G.current, '_filtered');
    startJob('lidar-filter-points', { path: G.current, keep_classifications: vis.join(',') });
  });

  const refresh = $('#lidar-refresh');
  if (refresh) refresh.addEventListener('click', () => lidarRefreshFiles(true));
  lidarRefreshFiles(false);
  clearInterval(G.filesTimer);
  G.filesTimer = setInterval(() => { if ($('#lidar-canvas')) lidarRefreshFiles(false); else clearInterval(G.filesTimer); }, 5000);

  if (G.current) lidarSelect(G.current, true);
}

async function lidarRefreshFiles(manual) {
  const sel = $('#lidar-select');
  if (!sel) return;
  let d;
  try { d = await api('/api/lidar/files'); } catch (e) { if (manual) toast(e.message, true); return; }
  const known = new Set([...sel.querySelectorAll('option')].map(o => o.value).filter(Boolean));
  const fresh = d.files.filter(f => !known.has(f.path));
  const cur = lidarGlobal.current;
  if (!fresh.length && !(known.size !== d.files.length && d.files.length)) { if (manual) toast('Lista al día'); return; }
  const by = {};
  d.files.forEach(f => { (by[f.workspace] = by[f.workspace] || []).push(f); });
  sel.innerHTML = '<option value="">Elige una nube…</option>' + Object.keys(by).map(ws =>
    `<optgroup label="${esc(ws)}">` + by[ws].map(f => `<option value="${esc(f.path)}">${esc(f.name)}</option>`).join('') + '</optgroup>').join('');
  if (cur && !d.files.some(f => f.path === cur)) {
    const o = document.createElement('option'); o.value = cur; o.textContent = basename(cur); sel.appendChild(o);
  }
  sel.value = cur || '';
  if (fresh.length && known.size) toast(fresh.length === 1 ? 'Nube nueva: ' + fresh[0].name : fresh.length + ' nubes nuevas');
}

function lidarPending(path, suffix) {
  const m = /^(.*?)(\.[^./\\]+)?$/.exec(path);
  lidarGlobal.pendingOut = suffix ? (m[1] + suffix + (m[2] || '.las')) : '';
}

function lidarJobDone(ok) {
  const G = lidarGlobal;
  if (ok && G.pendingOut) { G.current = G.pendingOut; localStorage.setItem('lidar.current', G.current); G.cache.delete(G.current); }
  G.pendingOut = '';
}

function lidarRunJob(btn) {
  const G = lidarGlobal;
  if (!G.current) return toast('Elige una nube primero', true);
  const params = JSON.parse(btn.dataset.params || '{}');
  const res = ($('#lidar-res') || {}).value, cell = ($('#lidar-cell') || {}).value;
  if (res) { params.resolution = res; }
  if (cell) { params.cell_size = cell; }
  lidarPending(G.current, btn.dataset.suffix || '');
  startJob(btn.dataset.lidarJob, { path: G.current, ...params });
}

async function lidarSelect(path, quiet) {
  const G = lidarGlobal;
  G.current = path || '';
  localStorage.setItem('lidar.current', G.current);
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
  if (!G.current) { enable(false); if (empty) { empty.style.display = 'flex'; empty.textContent = 'Elige o sube una nube de puntos'; } return; }
  enable(true);
  if (empty) { empty.style.display = 'flex'; empty.textContent = 'Cargando nube…'; }
  try {
    let d = G.cache.get(G.current);
    if (!d) {
      d = await api('/api/lidar/preview', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: G.current, max_points: LIDAR_MAX_POINTS }) });
      G.cache.set(G.current, d);
    }
    if (G.current !== path && path) return;               // el usuario ya eligió otra
    if (!lidarView) return;
    lidarView.hidden = new Set();
    lidarView.setData(d);
    if (empty) empty.style.display = 'none';
    if (meta) meta.textContent = `${basename(G.current)} · ${Number(d.total_points).toLocaleString()} pts` + (d.sampled ? ` · muestra ${Number(d.sample_size).toLocaleString()}` : '');
    lidarLegend(d.classification_counts);
    if (!quiet) toast('Nube cargada');
  } catch (e) {
    lidarView && (lidarView.data = null, lidarView.dirty = true);
    if (empty) { empty.style.display = 'flex'; empty.textContent = 'No se pudo cargar: ' + e.message; }
    if (meta) meta.textContent = '';
  }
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
