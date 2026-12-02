/* ============================================================================
 * AtlasGeo AI WebUI — brain2d.js
 * Vista "Cerebro": el grafo de conocimiento que AtlasGeo está APRENDIENDO, en 2D al estilo
 * Obsidian y en tiempo real: cada nodo nuevo aparece con un destello. Lee /api/brain/*
 * (el gateway es otro proceso: se consulta lo nuevo cada 1.5 s con changes?since=).
 *
 * Sin librerías: un <canvas> 2D y una simulación de fuerzas propia (resortes + repulsión con
 * rejilla + gravedad). Solo se dibuja cuando algo cambia (simulación, destellos, mouse,
 * rotación): en reposo cuesta 0 de CPU/GPU. Reemplaza a 3d-force-graph (690 KB con three.js).
 * ========================================================================== */
'use strict';

const BRAIN_COLORS = {
  script: '#4be277', skill: '#89ceff', lesson: '#ffba61', error: '#ff6b6b', doc: '#c4b5fd',
  job: '#94a3b8', workspace: '#f472b6', mcp: '#38bdf8', tool: '#a3e635', report: '#fbbf24',
  note: '#fde68a', concept: '#e879f9', external: '#fb923c', workflow: '#2dd4bf', folder: '#cbd5e1',
};
const BRAIN_LABELS = {
  script: 'Scripts', skill: 'Skills', lesson: 'Lecciones', error: 'Errores', doc: 'Documentos', job: 'Trabajos',
  workspace: 'Workspaces', mcp: 'MCP', tool: 'Tools', report: 'Reportes', note: 'Notas', concept: 'Conceptos',
  external: 'Externas', workflow: 'Workflows', folder: 'Carpetas',
};

let brainTok = 0;       // se invalida al salir de la vista: un arranque asincrono viejo no debe dejar timers vivos
let brainState = null;  // { cv: BrainCanvas, nodes: Map, links: [], seq, timer, flash: Map, hidden: Set, hiddenLayers: Set, query, orbit }

const BRAIN_FLASH_NODE_MS = 2600;
const BRAIN_FLASH_LINK_MS = 4000;
const BRAIN_BIRTH_MS = 1100;          // el nodo nuevo nace como burbuja: crece con rebote y se asienta
const BRAIN_LINK_GROW_MS = 700;       // el enlace nuevo crece desde el nodo recien nacido hasta su vecino

function brainSize(n) {
  return 1.5 + Math.min(n.uses || 0, 20) * 0.6 + Math.min(n.degree || 0, 12) * 0.35;
}

// Paleta por tema: el grafo sigue el tema claro/oscuro de la WebUI (data-theme en <html>; claro por defecto).
const BRAIN_THEMES = {
  dark:  { name: 'dark',  link: 'rgba(137,206,255,.2)', linkDim: 'rgba(137,206,255,.07)', hot: 'rgba(255,255,255,.7)', fl: '255,255,255',
           ring: '#ffffff', tip: '#ffffff', sel: '#ffffff', labelBg: 'rgba(8,12,24,.78)', label: '#c9d4f0', labelHot: '#ffffff', bg: 0x10, darken: 0, baseMix: 0.55 },
  light: { name: 'light', link: 'rgba(52,72,128,.27)',  linkDim: 'rgba(52,72,128,.09)',  hot: 'rgba(20,28,66,.8)',   fl: '20,28,66',
           ring: '#243063', tip: '#3b4cc0', sel: '#0b1020', labelBg: 'rgba(255,255,255,.9)', label: '#33405f', labelHot: '#0b1020', bg: 0xee, darken: 0.3, baseMix: 0.3 },
};
const brainPalette = () => (document.documentElement.getAttribute('data-theme') === 'dark' ? BRAIN_THEMES.dark : BRAIN_THEMES.light);

function brainMix(hex, toward, amt) {          // mezcla cada canal de `hex` hacia `toward` (0-255) en la proporcion `amt`
  const n = parseInt(hex.slice(1), 16);
  const c = (v) => Math.round(v * (1 - amt) + toward * amt).toString(16).padStart(2, '0');
  return '#' + c((n >> 16) & 255) + c((n >> 8) & 255) + c(n & 255);
}

function brainDim(hex) {                       // los nodos de la capa BASE se ven atenuados frente a los aprendidos
  const pal = brainPalette();
  return brainMix(hex, pal.bg, pal.baseMix);
}

const brainKey = (l) => `${l.source}>${l.target}>${l.rel}`;

/* ------------------------------------------------------------------ motor ---- */

const SIM = { linkDist: 38, charge: 32, cutoff: 200, gravity: 0.035, decay: 0.6, alphaDecay: 0.0228, alphaMin: 0.001 };

class BrainCanvas {
  constructor(box, st, onSelect) {
    this.box = box; this.st = st; this.onSelect = onSelect;
    this.cv = document.createElement('canvas');
    this.cv.className = 'brain-cv';
    box.appendChild(this.cv);
    this.ctx = this.cv.getContext('2d');
    this.nodes = []; this.links = []; this.byId = new Map(); this.adj = [];
    this.alpha = 0; this.alphaTarget = 0;
    this.k = 1; this.tx = 0; this.ty = 0; this.rot = 0;
    this.W = 0; this.H = 0; this.dpr = 1;
    this.hover = -1; this.sel = -1; this.drag = null; this.pan = null; this.ptr = null;
    this.orbit = false; this.anim = null; this.raf = 0; this.lastT = 0; this.lastDraw = 0; this.young = false;
    this.sx = new Float32Array(0); this.sy = new Float32Array(0);
    this.match = null;                       // Set de indices que cumplen la busqueda (null = sin busqueda)
    this._colors = new Map();                // cache de colores por tema/tipo/capa
    this.themeObs = new MutationObserver(() => { this._colors.clear(); this.schedule(); });
    this.themeObs.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    this._bind();
    this.ro = new ResizeObserver(() => this.resize());
    this.ro.observe(box);
    this.resize();
  }

  /* ------------------------------------------------------------- datos ---- */

  setData(nodeMap, links) {
    const initial = this.nodes.length === 0;
    const arr = [...nodeMap.values()];
    const byId = new Map();
    arr.forEach((n, i) => { n.i = i; byId.set(n.id, i); });
    const L = [];
    for (const l of links) {
      const a = byId.get(l.source), b = byId.get(l.target);
      if (a !== undefined && b !== undefined && a !== b) L.push({ a, b, rel: l.rel, key: brainKey(l) });
    }
    const deg = new Int32Array(arr.length);
    const adj = arr.map(() => []);
    for (const l of L) { deg[l.a]++; deg[l.b]++; adj[l.a].push(l.b); adj[l.b].push(l.a); }
    for (const l of L) { l.k = 1 / Math.min(deg[l.a], deg[l.b]); l.bias = deg[l.a] / (deg[l.a] + deg[l.b]); }
    let fresh = 0;
    arr.forEach((n, i) => {
      n.degree = deg[i];
      n.r = 3 + Math.sqrt(brainSize(n)) * 1.6;
      if (n.x === undefined || n.y === undefined) {              // nodo nuevo: nace junto a un vecino (o en un anillo)
        const nb = adj[i].find(j => arr[j].x !== undefined);
        const ang = Math.random() * Math.PI * 2;
        if (nb !== undefined) { n.x = arr[nb].x + Math.cos(ang) * 14; n.y = arr[nb].y + Math.sin(ang) * 14; }
        else { const rad = 40 + Math.sqrt(arr.length) * 12 * Math.random(); n.x = Math.cos(ang) * rad; n.y = Math.sin(ang) * rad; }
        n.vx = 0; n.vy = 0; fresh++;
      }
    });
    this.nodes = arr; this.links = L; this.byId = byId; this.adj = adj;
    this.sx = new Float32Array(arr.length); this.sy = new Float32Array(arr.length);
    this._refreshMatch();
    if (this.hover >= arr.length) this.hover = -1;
    this.alpha = Math.max(this.alpha, initial ? 1 : fresh ? 0.4 : 0.2);   // arranque completo; en vivo, solo una sacudida suave
    this.schedule();
  }

  warmup(ticks) {                          // calcula el layout ANTES de dibujar: se ve ya ordenado y no gasta GPU
    for (let i = 0; i < ticks && this.alpha > SIM.alphaMin; i++) this._tick();
  }

  /* -------------------------------------------------------- simulacion ---- */

  _tick() {
    const N = this.nodes, n = N.length, a = this.alpha;
    if (!n) { this.alpha = 0; return; }
    const g = SIM.gravity * a;
    for (let i = 0; i < n; i++) { const p = N[i]; p.vx -= p.x * g; p.vy -= p.y * g; }
    for (const l of this.links) {                                       // resortes
      const s = N[l.a], t = N[l.b];
      let dx = t.x + t.vx - s.x - s.vx, dy = t.y + t.vy - s.y - s.vy;
      const d = Math.hypot(dx, dy) || 1e-6;
      const f = (d - SIM.linkDist) / d * a * l.k;
      dx *= f; dy *= f;
      t.vx -= dx * (1 - l.bias); t.vy -= dy * (1 - l.bias); s.vx += dx * l.bias; s.vy += dy * l.bias;
    }
    const cell = SIM.cutoff, grid = new Map();                          // repulsion + colision con rejilla: ~O(n)
    for (let i = 0; i < n; i++) {
      const key = (Math.floor(N[i].x / cell) + 4096) * 8192 + (Math.floor(N[i].y / cell) + 4096);
      const bucket = grid.get(key);
      if (bucket) bucket.push(i); else grid.set(key, [i]);
    }
    const cut2 = cell * cell;
    for (let i = 0; i < n; i++) {
      const p = N[i], cx = Math.floor(p.x / cell) + 4096, cy = Math.floor(p.y / cell) + 4096;
      for (let ox = -1; ox <= 1; ox++) for (let oy = -1; oy <= 1; oy++) {
        const bucket = grid.get((cx + ox) * 8192 + (cy + oy));
        if (!bucket) continue;
        for (const j of bucket) {
          if (j <= i) continue;
          const q = N[j];
          let dx = p.x - q.x, dy = p.y - q.y, d2 = dx * dx + dy * dy;
          if (d2 > cut2) continue;
          if (d2 < 1) { dx = (Math.random() - 0.5); dy = (Math.random() - 0.5); d2 = dx * dx + dy * dy + 1; }
          const w = SIM.charge * a / d2;
          p.vx += dx * w; p.vy += dy * w; q.vx -= dx * w; q.vy -= dy * w;
          const min = p.r + q.r + 2;
          if (d2 < min * min) {
            const d = Math.sqrt(d2), s = (min - d) / d * 0.5;
            p.vx += dx * s; p.vy += dy * s; q.vx -= dx * s; q.vy -= dy * s;
          }
        }
      }
    }
    for (let i = 0; i < n; i++) {
      const p = N[i];
      if (p.fx !== undefined) { p.x = p.fx; p.y = p.fy; p.vx = 0; p.vy = 0; continue; }
      p.vx *= SIM.decay; p.vy *= SIM.decay; p.x += p.vx; p.y += p.vy;
    }
    this.alpha += (this.alphaTarget - this.alpha) * SIM.alphaDecay;
  }

  /* ---------------------------------------------------------- geometria --- */

  _cs() { return [Math.cos(this.rot), Math.sin(this.rot)]; }

  toScreen(x, y) {
    const [c, s] = this._cs();
    return [this.W / 2 + this.tx + this.k * (c * x - s * y), this.H / 2 + this.ty + this.k * (s * x + c * y)];
  }

  toWorld(px, py) {
    const [c, s] = this._cs();
    const x = (px - this.W / 2 - this.tx) / this.k, y = (py - this.H / 2 - this.ty) / this.k;
    return [c * x + s * y, -s * x + c * y];
  }

  _visible(n) { return !this.st.hidden.has(n.type) && !this.st.hiddenLayers.has(n.layer); }
  _sr(n) { return Math.max(2.4, n.r * Math.sqrt(this.k)); }

  _color(p, pal) {                         // color del nodo segun tipo, capa y tema (en claro se oscurece para leerse sobre blanco)
    const key = pal.name + p.type + (p.layer === 'base' ? 'b' : '');
    let c = this._colors.get(key);
    if (!c) {
      c = BRAIN_COLORS[p.type] || '#94a3b8';
      if (pal.darken) c = brainMix(c, 0x10, pal.darken);
      if (p.layer === 'base') c = brainMix(c, pal.bg, pal.baseMix);
      this._colors.set(key, c);
    }
    return c;
  }

  pick(px, py) {
    let best = -1, bd = Infinity;
    for (let i = 0; i < this.nodes.length; i++) {
      const n = this.nodes[i];
      if (!this._visible(n)) continue;
      const [sx, sy] = this.toScreen(n.x, n.y), d = Math.hypot(sx - px, sy - py);
      if (d <= this._sr(n) + 4 && d < bd) { bd = d; best = i; }
    }
    return best;
  }

  fit(animate = true) {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity, any = false;
    for (const n of this.nodes) {
      if (!this._visible(n)) continue;
      any = true; x0 = Math.min(x0, n.x); y0 = Math.min(y0, n.y); x1 = Math.max(x1, n.x); y1 = Math.max(y1, n.y);
    }
    const k = any ? Math.max(0.25, Math.min(2.2, Math.min(this.W / (x1 - x0 + 120), this.H / (y1 - y0 + 120)))) : 1;
    const [c, s] = this._cs(), mx = (x0 + x1) / 2 || 0, my = (y0 + y1) / 2 || 0;
    this._goto(k, -k * (c * mx - s * my), -k * (s * mx + c * my), animate);
  }

  focus(id) {
    const i = this.byId.get(id);
    if (i === undefined) return;
    this.sel = i;
    const n = this.nodes[i], k = Math.max(this.k, 1.3), [c, s] = this._cs();
    this._goto(k, -k * (c * n.x - s * n.y), -k * (s * n.x + c * n.y), true);
  }

  _goto(k, tx, ty, animate) {
    if (!animate) { this.k = k; this.tx = tx; this.ty = ty; this.anim = null; this.schedule(); return; }
    this.anim = { k0: this.k, tx0: this.tx, ty0: this.ty, k1: k, tx1: tx, ty1: ty, t0: performance.now(), dur: 450 };
    this.schedule();
  }

  /* ------------------------------------------------------------ control --- */

  setOrbit(on) { this.orbit = !!on; this.schedule(); }
  setQuery() { this._refreshMatch(); this.schedule(); }
  refresh() { this.schedule(); }

  _refreshMatch() {
    const q = this.st.query;
    if (!q) { this.match = null; return; }
    this.match = new Set();
    this.nodes.forEach((n, i) => { if ((n.title + ' ' + (n.tags || []).join(' ')).toLowerCase().includes(q)) this.match.add(i); });
  }

  resize() {
    const w = this.box.clientWidth, h = this.box.clientHeight;
    if (!w || !h) return;
    const first = !this.W;
    this.dpr = Math.min(window.devicePixelRatio || 1, 2);
    this.W = w; this.H = h;
    this.cv.width = Math.round(w * this.dpr); this.cv.height = Math.round(h * this.dpr);
    if (first && this.nodes.length) this.fit(false);
    this.schedule();
  }

  destroy() {
    cancelAnimationFrame(this.raf); this.raf = 0;
    this.ro.disconnect();
    this.themeObs.disconnect();
    this.cv.remove();
  }

  /* ------------------------------------------------------------- mouse ---- */

  _bind() {
    const cv = this.cv, pos = (e) => { const r = cv.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
    cv.addEventListener('pointerdown', (e) => {
      const [px, py] = pos(e);
      cv.setPointerCapture(e.pointerId);
      const i = this.pick(px, py);
      if (i >= 0) { this.drag = { i, px, py, moved: false }; this.nodes[i].fx = this.nodes[i].x; this.nodes[i].fy = this.nodes[i].y; this.alphaTarget = 0.3; }
      else this.pan = { px, py, tx: this.tx, ty: this.ty };
      this.anim = null; this.schedule();
    });
    cv.addEventListener('pointermove', (e) => {
      const [px, py] = pos(e);
      if (this.drag) {
        const d = this.drag;
        if (Math.hypot(px - d.px, py - d.py) > 4) d.moved = true;
        const [wx, wy] = this.toWorld(px, py), n = this.nodes[d.i];
        n.fx = wx; n.fy = wy; this.alpha = Math.max(this.alpha, 0.25);
      } else if (this.pan) {
        this.tx = this.pan.tx + (px - this.pan.px); this.ty = this.pan.ty + (py - this.pan.py);
      } else { this.ptr = [px, py]; }
      this.schedule();
    });
    const up = () => {
      const d = this.drag;
      if (d) {
        const n = this.nodes[d.i];
        delete n.fx; delete n.fy; this.alphaTarget = 0;
        if (!d.moved) { this.sel = d.i; this.onSelect(n); }
      }
      this.drag = null; this.pan = null; this.schedule();
    };
    cv.addEventListener('pointerup', up);
    cv.addEventListener('pointercancel', up);
    cv.addEventListener('pointerleave', () => { this.ptr = null; if (this.hover !== -1) { this.hover = -1; this.schedule(); } });
    cv.addEventListener('wheel', (e) => {
      e.preventDefault();
      const [px, py] = pos(e), [wx, wy] = this.toWorld(px, py);
      this.k = Math.max(0.2, Math.min(6, this.k * Math.exp(-e.deltaY * 0.0015)));
      const [nx, ny] = this.toScreen(wx, wy);
      this.tx += px - nx; this.ty += py - ny; this.anim = null; this.schedule();
    }, { passive: false });
  }

  /* ------------------------------------------------------------- bucle ---- */

  schedule() { if (!this.raf) this.raf = requestAnimationFrame((t) => this._frame(t)); }

  _flashing(now) {
    const f = this.st.flash;
    this.young = false;
    if (!f.size) return false;
    let live = false;
    for (const [k, t] of f) {
      const age = now - t;
      if (age > BRAIN_FLASH_LINK_MS + 300) f.delete(k);
      else { live = true; if (age < 1700) this.young = true; }
    }
    return live;
  }

  _frame(t) {
    this.raf = 0;
    const now = Date.now(), dt = this.lastT ? Math.min(t - this.lastT, 60) : 16;
    this.lastT = t;
    const flashing = this._flashing(now);
    const simulating = this.alpha > SIM.alphaMin || this.drag;
    const interacting = this.drag || this.pan || this.anim;
    // Sin interaccion, destellos/rotacion a ~30 fps; durante el nacimiento de una burbuja (primer ~1.7 s) y con mouse o simulacion, a pleno.
    if (!interacting && !simulating && t - this.lastDraw < (this.young ? 12 : 30)) { this.schedule(); return; }
    if (simulating) this._tick();
    if (this.orbit) this.rot += dt * 0.00011;
    if (this.anim) {
      const a = this.anim, p = Math.min(1, (performance.now() - a.t0) / a.dur), e = 1 - Math.pow(1 - p, 3);
      this.k = a.k0 + (a.k1 - a.k0) * e; this.tx = a.tx0 + (a.tx1 - a.tx0) * e; this.ty = a.ty0 + (a.ty1 - a.ty0) * e;
      if (p >= 1) this.anim = null;
    }
    if (this.ptr && !this.drag && !this.pan) {
      const i = this.pick(this.ptr[0], this.ptr[1]);
      if (i !== this.hover) { this.hover = i; this.cv.style.cursor = i >= 0 ? 'pointer' : 'grab'; }
    }
    this._draw(performance.now(), now);
    this.lastDraw = t;
    if (simulating || flashing || this.orbit || this.anim || this.drag || this.pan) this.schedule();
  }

  /* ----------------------------------------------------------- dibujo ---- */

  _draw(tNow, now) {
    const ctx = this.ctx, N = this.nodes, W = this.W, H = this.H;
    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    const n = N.length;
    if (!n) return;
    const pal = brainPalette();
    const [c, s] = this._cs(), ox = W / 2 + this.tx, oy = H / 2 + this.ty, k = this.k;
    for (let i = 0; i < n; i++) { this.sx[i] = ox + k * (c * N[i].x - s * N[i].y); this.sy[i] = oy + k * (s * N[i].x + c * N[i].y); }

    const hov = this.hover, hot = hov >= 0 ? new Set([hov, ...this.adj[hov]]) : null;
    const match = this.match, flash = this.st.flash, vis = N.map(p => this._visible(p));

    // enlaces: normales (una sola pasada) y resaltados
    const m = 40;
    ctx.lineWidth = 1;
    ctx.strokeStyle = hot || match ? pal.linkDim : pal.link;
    ctx.beginPath();
    for (const l of this.links) {
      if (!vis[l.a] || !vis[l.b] || (hot && (l.a === hov || l.b === hov))) continue;
      if (flash.size) { const g0 = flash.get(l.key); if (g0 !== undefined && now - g0 < BRAIN_LINK_GROW_MS) continue; }
      const x1 = this.sx[l.a], y1 = this.sy[l.a], x2 = this.sx[l.b], y2 = this.sy[l.b];
      if ((x1 < -m && x2 < -m) || (x1 > W + m && x2 > W + m) || (y1 < -m && y2 < -m) || (y1 > H + m && y2 > H + m)) continue;
      ctx.moveTo(x1, y1); ctx.lineTo(x2, y2);
    }
    ctx.stroke();
    if (hot) {
      ctx.strokeStyle = pal.hot; ctx.lineWidth = 1.4; ctx.beginPath();
      for (const l of this.links) {
        if (!vis[l.a] || !vis[l.b] || (l.a !== hov && l.b !== hov)) continue;
        ctx.moveTo(this.sx[l.a], this.sy[l.a]); ctx.lineTo(this.sx[l.b], this.sy[l.b]);
      }
      ctx.stroke();
    }

    // enlaces nuevos: crecen desde el nodo recien nacido hasta su vecino (que "late" al recibirlos); despues viajan particulas
    const pulse = new Map();
    for (const l of this.links) {
      const t0 = flash.get(l.key);
      if (t0 === undefined || now - t0 > BRAIN_FLASH_LINK_MS || !vis[l.a] || !vis[l.b]) continue;
      const age = now - t0, fa = flash.get(N[l.a].id), fb = flash.get(N[l.b].id);
      const from = (fb !== undefined && (fa === undefined || fb > fa)) ? l.b : l.a, to = from === l.a ? l.b : l.a;
      const x1 = this.sx[from], y1 = this.sy[from], x2 = this.sx[to], y2 = this.sy[to];
      const g = Math.min(1, age / BRAIN_LINK_GROW_MS), e = 1 - Math.pow(1 - g, 3);
      const fade = age < 2500 ? 1 : Math.max(0, 1 - (age - 2500) / 1500);
      ctx.strokeStyle = `rgba(${pal.fl},${(0.85 * fade).toFixed(3)})`; ctx.lineWidth = 1.6;
      ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x1 + (x2 - x1) * e, y1 + (y2 - y1) * e); ctx.stroke();
      if (g < 1) {                                                       // burbuja en la punta del enlace que crece
        ctx.fillStyle = pal.tip;
        ctx.beginPath(); ctx.arc(x1 + (x2 - x1) * e, y1 + (y2 - y1) * e, 3.2, 0, 6.2832); ctx.fill();
      } else {
        const pu = (age - BRAIN_LINK_GROW_MS) / 600;
        if (pu < 1) pulse.set(to, Math.max(pulse.get(to) || 0, Math.sin(Math.PI * pu)));
        ctx.fillStyle = pal.tip;
        for (let q = 0; q < 3; q++) {
          const pp = ((tNow / 900) + q / 3) % 1;
          ctx.beginPath(); ctx.arc(x1 + (x2 - x1) * pp, y1 + (y2 - y1) * pp, 1.8, 0, 6.2832); ctx.fill();
        }
      }
    }

    // nodos
    const labels = [];
    for (let i = 0; i < n; i++) {
      if (!vis[i]) continue;
      const p = N[i], x = this.sx[i], y = this.sy[i], rb = this._sr(p);
      if (x < -rb - 60 || x > W + rb + 60 || y < -rb - 60 || y > H + rb + 60) continue;
      const dimmed = (hot && !hot.has(i)) || (match && !match.has(i));
      const col = this._color(p, pal);
      const f = flash.get(p.id), age = f === undefined ? Infinity : now - f;
      const base = dimmed ? 0.16 : 1;
      let r = rb;
      const pl = pulse.get(i);
      if (pl) r *= 1 + 0.4 * pl;                                         // el vecino late al recibir el enlace
      if (age < BRAIN_BIRTH_MS) {
        // BURBUJA: nace desde 0, crece con rebote elastico y se asienta; translucida, con borde brillante y reflejo
        const u = age / BRAIN_BIRTH_MS;
        r = rb * (1 - Math.pow(2, -9 * u) * Math.cos(u * Math.PI * 3.5));
        ctx.globalAlpha = base * (0.3 + 0.55 * u);
        ctx.fillStyle = col; ctx.beginPath(); ctx.arc(x, y, Math.max(0, r), 0, 6.2832); ctx.fill();
        ctx.globalAlpha = base; ctx.strokeStyle = pal.ring; ctx.lineWidth = 1.8;
        ctx.beginPath(); ctx.arc(x, y, Math.max(0, r), 0, 6.2832); ctx.stroke();
        ctx.fillStyle = 'rgba(255,255,255,.9)';
        ctx.beginPath(); ctx.arc(x - r * 0.34, y - r * 0.34, Math.max(0.8, r * 0.2), 0, 6.2832); ctx.fill();
      } else {
        ctx.globalAlpha = base; ctx.fillStyle = col;
        ctx.beginPath(); ctx.arc(x, y, r, 0, 6.2832); ctx.fill();
      }
      if (age < 2600) {                                                  // onda expansiva y burbujitas que se desprenden y suben
        const u = age / 2600;
        ctx.globalAlpha = base * (1 - u) * 0.8; ctx.strokeStyle = col; ctx.lineWidth = 2;
        ctx.beginPath(); ctx.arc(x, y, rb * (1 + u * 3.4), 0, 6.2832); ctx.stroke();
        if (age < 1900) {
          for (let b = 0; b < 5; b++) {
            const sd = ((i * 73 + b * 37) % 100) / 100, ub = (age - b * 90) / 1500;
            if (ub <= 0 || ub >= 1) continue;
            const ang = -Math.PI / 2 + (sd - 0.5) * 1.7, dist = rb * (1.1 + ub * 3.6);
            ctx.globalAlpha = base * (1 - ub) * 0.75; ctx.strokeStyle = pal.ring; ctx.lineWidth = 1;
            ctx.beginPath(); ctx.arc(x + Math.cos(ang) * dist, y + Math.sin(ang) * dist, (1.3 + sd * 2.2) * (1 - ub * 0.5), 0, 6.2832); ctx.stroke();
          }
        }
      }
      if (i === this.sel) { ctx.globalAlpha = 1; ctx.strokeStyle = pal.sel; ctx.lineWidth = 1.6; ctx.beginPath(); ctx.arc(x, y, rb + 3, 0, 6.2832); ctx.stroke(); }
      if (!dimmed && (i === hov || i === this.sel || (hot && hot.has(i)) || (match && match.has(i)) || (k >= 1.5 && p.r >= 7 && !hot && !match))) labels.push(i);
    }
    ctx.globalAlpha = 1;

    // etiquetas: prioridad (hover, seleccionado, mas grandes) y sin solaparse; a lo sumo 40 por fotograma
    if (labels.length) {
      ctx.font = '12px system-ui, -apple-system, Segoe UI, sans-serif';
      ctx.textAlign = 'center'; ctx.textBaseline = 'top';
      const prio = (i) => (i === hov ? 1e6 : i === this.sel ? 9e5 : N[i].r);
      labels.sort((a, b) => prio(b) - prio(a));
      const placed = [];
      for (const i of labels) {
        if (placed.length >= 40) break;
        const p = N[i], txt = (p.title || p.id).slice(0, 38), x = this.sx[i], y = this.sy[i] + this._sr(p) + 4;
        const w = ctx.measureText(txt).width + 8, x0 = x - w / 2;
        if (i !== hov && i !== this.sel && placed.some(r => x0 < r[0] + r[2] && x0 + w > r[0] && y < r[1] + 16 && y + 16 > r[1])) continue;
        placed.push([x0, y, w]);
        ctx.fillStyle = pal.labelBg;
        ctx.fillRect(x0, y - 1, w, 16);
        ctx.fillStyle = i === hov ? pal.labelHot : pal.label;
        ctx.fillText(txt, x, y);
      }
    }
  }
}

/* --------------------------------------------------------- integracion ---- */

function stopBrainView() {
  brainTok++;
  if (!brainState) return;
  clearInterval(brainState.timer);
  try { brainState.cv.destroy(); } catch (e) { /* noop */ }
  brainState = null;
}

async function startBrainView() {
  stopBrainView();
  const tok = brainTok;
  const box = $('#brain-graph');
  if (!box) return;
  const empty = $('#brain-empty');

  const st = { nodes: new Map(), links: [], pending: [], seq: 0, flash: new Map(), hidden: new Set(), hiddenLayers: new Set(), baseWritable: false, query: '', orbit: false, cv: null, timer: 0 };
  let data;
  try { data = await api('/api/brain/graph'); }
  catch (e) { if (tok === brainTok) box.innerHTML = '<p class="empty">' + esc(e.message) + '</p>'; return; }
  if (tok !== brainTok || !box.isConnected) return;      // el usuario ya cambio de vista
  st.seq = data.seq || 0;
  st.baseWritable = !!data.base_writable;
  st.hasBase = !!(data.stats && data.stats.layers && data.stats.layers.base);
  for (const n of (data.nodes || [])) st.nodes.set(n.id, { ...n, degree: 0 });
  for (const e of (data.edges || [])) st.links.push({ source: e.src, target: e.dst, rel: e.rel, weight: e.weight });

  box.innerHTML = '';
  st.cv = new BrainCanvas(box, st, (n) => brainSelect(n));
  brainState = st;
  st.cv.setData(st.nodes, st.links);
  st.cv.warmup(160);                     // layout calculado antes de dibujar; el asentamiento visible dura ~2 s
  st.cv.fit(false);
  brainRenderStats(data.stats);
  brainRenderLegend();
  if (empty) empty.style.display = st.nodes.size ? 'none' : 'flex';
  st.timer = setInterval(brainPoll, 1500);
}

async function brainPoll() {
  const st = brainState;
  if (!st || document.hidden) return;                   // pestaña oculta: no se consulta
  let ch;
  try { ch = await api('/api/brain/changes?since=' + st.seq); } catch (e) { return; }
  if (!brainState || brainState !== st) return;
  ch.nodes = ch.nodes || []; ch.edges = ch.edges || [];
  if (ch.nodes.length || ch.edges.length) {
    for (const n of ch.nodes) {
      const prev = st.nodes.get(n.id);
      if (prev) Object.assign(prev, n);
      else st.nodes.set(n.id, { ...n, degree: 0 });
      st.flash.set(n.id, Date.now());
    }
    for (const e of [...st.pending.splice(0), ...ch.edges]) {
      if (!st.nodes.has(e.src) || !st.nodes.has(e.dst)) { st.pending.push(e); continue; }   // el nodo llega en el siguiente poll
      const idx = st.links.findIndex(l => l.source === e.src && l.target === e.dst && l.rel === e.rel);
      if (idx >= 0) st.links[idx].weight = e.weight;
      else {
        const link = { source: e.src, target: e.dst, rel: e.rel, weight: e.weight };
        st.links.push(link);
        st.flash.set(brainKey(link), Date.now());
      }
    }
    st.seq = ch.seq;
    st.cv.setData(st.nodes, st.links);
    brainRenderLegend();
    const empty = $('#brain-empty');
    if (empty) empty.style.display = st.nodes.size ? 'none' : 'flex';
    const feed = $('#brain-feed');
    if (feed) {
      for (const n of ch.nodes.slice(-5).reverse()) {
        const li = document.createElement('div');
        li.className = 'brain-feed-item';
        li.innerHTML = `<i style="background:${BRAIN_COLORS[n.type] || '#94a3b8'}"></i><span>${esc(BRAIN_LABELS[n.type] || n.type)}</span> ${esc(n.title)}`;
        feed.prepend(li);
      }
      while (feed.children.length > 8) feed.removeChild(feed.lastChild);
    }
  }
  brainRenderStats(ch.stats);
}

function brainRenderStats(stats) {
  const el = $('#brain-stats');
  if (!el || !stats) return;
  const lay = stats.layers && Object.keys(stats.layers).length > 1
    ? ` · <span class="sub">base ${esc(stats.layers.base || 0)} + aprendizaje ${esc(stats.layers.learning || 0)}</span>` : '';
  el.innerHTML = `<b>${esc(stats.nodes)}</b> nodos · <b>${esc(stats.edges)}</b> conexiones${lay}`;
}

function brainRenderLegend() {
  const st = brainState, el = $('#brain-legend');
  if (!st || !el) return;
  const counts = {};
  st.nodes.forEach(n => { counts[n.type] = (counts[n.type] || 0) + 1; });
  const types = Object.keys(BRAIN_LABELS).filter(t => counts[t] || st.hidden.has(t));
  const layerChip = st.hasBase
    ? `<button type="button" class="brain-chip${st.hiddenLayers.has('base') ? ' off' : ''}" data-layer="base">` +
      `<i style="background:${brainDim('#89ceff')}"></i>Capa BASE</button>` : '';
  el.innerHTML = layerChip + types.map(t =>
    `<button type="button" class="brain-chip${st.hidden.has(t) ? ' off' : ''}" data-type="${t}">` +
    `<i style="background:${BRAIN_COLORS[t]}"></i>${esc(BRAIN_LABELS[t])} <b>${counts[t] || 0}</b></button>`).join('');
  el.querySelectorAll('.brain-chip').forEach(b => b.addEventListener('click', () => {
    const t = b.dataset.type, layer = b.dataset.layer;
    if (layer) { if (st.hiddenLayers.has(layer)) st.hiddenLayers.delete(layer); else st.hiddenLayers.add(layer); }
    else if (st.hidden.has(t)) st.hidden.delete(t); else st.hidden.add(t);
    st.cv.refresh();
    brainRenderLegend();
  }));
}

async function brainSelect(n) {
  const st = brainState, panel = $('#brain-detail');
  if (!st || !panel) return;
  st.cv.focus(n.id);
  panel.innerHTML = '<p class="sub">Cargando…</p>';
  try {
    const d = await api('/api/brain/node?id=' + encodeURIComponent(n.id));
    const links = (d.links || []).map(l =>
      `<button type="button" class="brain-link" data-id="${esc(l.id)}"><i style="background:${BRAIN_COLORS[l.type] || '#94a3b8'}"></i>` +
      `<span>${l.dir === 'out' ? '→' : '←'} ${esc(l.rel)}</span> ${esc(l.title)}</button>`).join('');
    panel.innerHTML =
      `<div class="brain-detail-head"><span class="brain-badge" style="background:${BRAIN_COLORS[d.type] || '#94a3b8'}">${esc(BRAIN_LABELS[d.type] || d.type)}</span>` +
      `<h3>${esc(d.title)}</h3><p class="sub">${esc(d.updated || '')}${d.uses ? ' · ' + esc(d.uses) + ' uso(s)' : ''}</p></div>` +
      ((d.tags || []).length ? `<div class="brain-tags">${d.tags.map(t => '<span>' + esc(t) + '</span>').join('')}</div>` : '') +
      `<pre class="brain-body">${esc((d.body || d.summary || '').slice(0, 6000))}</pre>` +
      (links ? `<h4>Conexiones</h4><div class="brain-links">${links}</div>` : '');
    panel.querySelectorAll('.brain-link').forEach(b => b.addEventListener('click', () => {
      const target = st.nodes.get(b.dataset.id);
      if (target) brainSelect(target);
    }));
  } catch (e) { panel.innerHTML = '<p class="empty">' + esc(e.message) + '</p>'; }
}

function bindBrainControls() {
  const q = $('#brain-search'), orbit = $('#brain-orbit'), reset = $('#brain-reset');
  if (q) q.addEventListener('input', debounce(() => {
    if (!brainState) return;
    brainState.query = q.value.trim().toLowerCase();
    brainState.cv.setQuery();
  }, 150));
  if (orbit) orbit.addEventListener('click', () => {
    if (!brainState) return;
    brainState.orbit = !brainState.orbit;
    orbit.classList.toggle('on', brainState.orbit);
    brainState.cv.setOrbit(brainState.orbit);
  });
  if (reset) reset.addEventListener('click', () => brainState && brainState.cv.fit(true));
}
