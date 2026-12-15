/* ============================================================================
 * AtlasGeo AI WebUI — flow.js
 * Diagrama VIVO de la vista Workflow: LLM -> Gateway -> MCP. Cada MCP es una
 * tarjeta con su emblema; los enlaces son haces de luz con paquetes que viajan
 * mientras se ejecuta una tool (ida: ámbar) y al terminar (vuelta: verde/rojo).
 * Las tarjetas son un SVG estático (arrastrable); TODO lo que anima (haces, paquetes,
 * halos, LEDs, anillo del hub) se dibuja en UN canvas 2D encima, sin filtros SVG: los
 * brillos son sprites de degradado radial. El bucle se pausa con la pestaña oculta o
 * fuera de pantalla y baja de fps en reposo. La estructura se construye una vez (por
 * conjunto de backends) y cada consulta de /api/gateway/activity solo actualiza estados
 * y dispara paquetes. Emblemas propios (SVG), sin logos de marca.
 * ========================================================================== */
'use strict';

// variables CSS (definidas por tema en theme.css): el diagrama cambia de claro a oscuro al instante
const FLOW_COLORS = { idle: 'var(--f-idle)', run: 'var(--f-run)', ok: 'var(--f-ok)', fail: 'var(--f-fail)', down: '#6b7280' };

// Glifos 24x24 (trazos) por tipo de MCP.
const FLOW_GLYPHS = {
  qgis:      '<path d="M12 3 3 8l9 5 9-5-9-5Z"/><path d="m3 12 9 5 9-5"/><path d="m3 16 9 5 9-5"/>',
  arcgis:    '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18"/>',
  lidar:     '<circle cx="6" cy="17" r="1.2"/><circle cx="10" cy="12" r="1.2"/><circle cx="14" cy="15" r="1.2"/><circle cx="18" cy="8" r="1.2"/><circle cx="8" cy="7" r="1.2"/><circle cx="16" cy="19" r="1.2"/><circle cx="12" cy="5" r="1.2"/>',
  postgis:   '<ellipse cx="12" cy="6" rx="7" ry="3"/><path d="M5 6v12c0 1.7 3.1 3 7 3s7-1.3 7-3V6"/><path d="M5 12c0 1.7 3.1 3 7 3s7-1.3 7-3"/>',
  spatialite:'<ellipse cx="12" cy="6" rx="7" ry="3"/><path d="M5 6v12c0 1.7 3.1 3 7 3s7-1.3 7-3V6"/><path d="M9 13l3 3 4-6"/>',
  metashape: '<path d="m12 3 8 4.5v9L12 21l-8-4.5v-9L12 3Z"/><path d="m4 7.5 8 4.5 8-4.5M12 12v9"/>',
  remote:    '<rect x="9" y="9" width="6" height="6" rx="1"/><path d="M3 12l4-2v4l-4-2ZM21 12l-4-2v4l4-2ZM12 3v4M12 17v4"/>',
  local:     '<path d="M13 2 4 14h7l-1 8 9-12h-7l1-8Z"/>',
  plug:      '<path d="M9 2v6M15 2v6M6 8h12v3a6 6 0 0 1-12 0V8ZM12 17v5"/>',
  llm:       '<path d="M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8L12 3Z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8L19 15Z"/>',
};
const FLOW_ACCENT = {
  qgis: '#7bd88f', arcgis: '#5eb0ff', lidar: '#c4b5fd', postgis: '#6ea8fe', spatialite: '#7dd3fc',
  metashape: '#f0abfc', remote: '#fbbf24', local: '#4be277', plug: '#94a3b8',
};

function flowKind(name) {
  const n = String(name || '').toLowerCase();
  if (n === '__local__' || n.includes('local')) return 'local';
  if (n.includes('qgis')) return 'qgis';
  if (n.includes('arcgis') || n.includes('arcpy')) return 'arcgis';
  if (n.includes('lidar')) return 'lidar';
  if (n.includes('postgis') || n.includes('postgres')) return 'postgis';
  if (n.includes('spatialite') || n.includes('sqlite')) return 'spatialite';
  if (n.includes('metashape')) return 'metashape';
  if (n.includes('remote') || n.includes('sentinel') || n.includes('stac')) return 'remote';
  return 'plug';
}

class FlowView {
  constructor(box) {
    this.box = box;
    this.key = '';
    this.seen = null;            // firmas de actividad ya animadas
    this.state = {};             // server -> estado pintado
    this.timers = new Set();
    this.icons = null;           // iconos que puso el usuario en static/img/mcp (nombre -> url); null = aun sin cargar
    this.edgeSt = {};            // indice de backend -> estado del haz (idle/run/ok/fail/down)
    this.shots = [];             // paquetes puntuales de vuelta {i, kind, t0}
    this.anyRun = false;
    this.alive = true;
    this.raf = 0;
    this.last = 0;
    this.inView = true;
    this.colT = -1e9;
    this.col = null;
    this.sprites = new Map();
    this.rgbaCache = new Map();
    this.fb = (now) => this.frame(now);
    this.onVis = () => this.kick();
  }

  iconFor(name) {
    const ic = this.icons || {}, k = String(name).toLowerCase();
    return ic[k] || ic[k.replace(/^_+|_+$/g, '')] || null;
  }

  async loadIcons() {
    this.icons = {};
    try { this.icons = (await api('/api/flow/icons')) || {}; } catch (e) { return; }
    if (Object.keys(this.icons).length && this.names && this.names.length) this.build(this.names, null);   // reconstruye con los iconos
  }

  destroy() {
    this.alive = false;
    if (this.raf) cancelAnimationFrame(this.raf);
    this.raf = 0;
    if (this.ro) this.ro.disconnect();
    if (this.io) this.io.disconnect();
    document.removeEventListener('visibilitychange', this.onVis);
    this.timers.forEach(clearTimeout); this.timers.clear();
  }

  label(n) { return n === '__local__' ? 'gateway·local' : n; }

  // ---- posiciones (arrastrables, guardadas en localStorage para un conjunto de backends) ----
  // Si aparece o desaparece un backend, la disposicion guardada ya no vale y vuelve la automatica.
  loadPos(names) {
    try {
      const stored = JSON.parse(localStorage.getItem('flow:pos3') || '{}') || {};
      return stored.layout === names.join('|') && stored.pos ? stored.pos : {};
    } catch (e) { return {}; }
  }
  savePos() {
    try {
      localStorage.setItem('flow:pos3', JSON.stringify({ layout: (this.names || []).join('|'), pos: this.saved }));
      localStorage.removeItem('flow:pos2');
    } catch (e) { /* noop */ }
  }
  linkPaths(name) {
    const g = this.geo, h = g.hub, n = g.nodes[name], cy = n.y + g.cardH / 2;
    const side = (n.x + g.cardW / 2) < h.x ? -1 : 1;       // -1: nodo a la izquierda del hub
    const x0 = h.x + side * 62, x1 = side > 0 ? n.x : n.x + g.cardW;
    return {
      out: `M${x0},${h.y} C${x0 + side * 88},${h.y} ${x1 - side * 90},${cy} ${x1},${cy}`,
      back: `M${x1},${cy} C${x1 - side * 90},${cy} ${x0 + side * 88},${h.y} ${x0},${h.y}`,
    };
  }
  llmPaths() {
    const g = this.geo, l = g.llm, h = g.hub;
    const dx = h.x - l.x, dy = h.y - l.y;
    if (Math.abs(dy) > Math.abs(dx) * 0.6) {                // LLM encima/debajo del hub
      const s = dy >= 0 ? 1 : -1;
      const a = `${l.x},${l.y + 46 * s}`, b = `${h.x},${h.y - 70 * s}`;
      return { go: `M${a} L${b}`, back: `M${b} L${a}` };
    }
    const s = dx >= 0 ? 1 : -1;
    const a = `${l.x + 46 * s},${l.y}`, b = `${h.x - 62 * s},${h.y}`;
    return { go: `M${a} L${b}`, back: `M${b} L${a}` };
  }
  // Convierte "M x,y C ..." / "M x,y L ..." en puntos de control (recta = Bezier con control en la recta).
  parsePts(d) {
    const n = d.match(/-?\d+(?:\.\d+)?/g).map(Number);
    if (n.length >= 8) return n.slice(0, 8);
    const [x0, y0, x1, y1] = n;
    return [x0, y0, x0 + (x1 - x0) / 3, y0 + (y1 - y0) / 3, x0 + 2 * (x1 - x0) / 3, y0 + 2 * (y1 - y0) / 3, x1, y1];
  }

  // Recalcula rutas del canvas y la mascara que deja fuera tarjetas/hub/LLM (el canvas va encima del SVG).
  rebuildGeo() {
    const g = this.geo, names = this.names;
    const lp = this.llmPaths();
    this.lg = { path: new Path2D(lp.go), pts: this.parsePts(lp.go), back: this.parsePts(lp.back) };
    this.eg = names.map(nm => {
      const q = this.linkPaths(nm);
      return { path: new Path2D(q.out), pts: this.parsePts(q.out), back: this.parsePts(q.back) };
    });
    const clip = new Path2D();
    clip.rect(0, 0, g.W, g.H);
    names.forEach(nm => {
      const n = g.nodes[nm];
      if (clip.roundRect) clip.roundRect(n.x, n.y, g.cardW, g.cardH, 14); else clip.rect(n.x, n.y, g.cardW, g.cardH);
    });
    clip.moveTo(g.llm.x + 41, g.llm.y); clip.arc(g.llm.x, g.llm.y, 41, 0, Math.PI * 2);
    for (let k = 0; k < 6; k++) {
      const a = Math.PI / 3 * k + Math.PI / 6, x = g.hub.x + Math.cos(a) * 59, y = g.hub.y + Math.sin(a) * 59;
      if (k === 0) clip.moveTo(x, y); else clip.lineTo(x, y);
    }
    clip.closePath();
    this.clip = clip;
  }
  applyPaths() { this.rebuildGeo(); }

  build(names, entering) {
    const split = names.length > 6;                         // muchos backends: mitad a cada lado del hub
    const rows = split ? Math.ceil(names.length / 2) : names.length;
    const W = split ? 1100 : 850, slot = split ? 72 : 78;
    const H = split ? Math.max(420, rows * slot + 150) : Math.max(380, names.length * slot + 60);
    const lx = split ? W / 2 : 90, gx = split ? W / 2 : 350, sx = 560, cy = split ? H / 2 + 40 : H / 2;
    const cardW = 250, cardH = 58;
    this.saved = this.loadPos(names);
    const clampX = (x) => Math.max(8, Math.min(W - cardW - 8, x));
    const clampY = (y) => Math.max(8, Math.min(H - cardH - 8, y));
    const nodes = {};
    names.forEach((name, i) => {
      let x = sx, dy;
      if (split) {
        const left = i >= rows, k = left ? i - rows : i;
        const column = left ? names.length - rows : rows;    // cada lado se centra con sus propias tarjetas
        x = left ? 24 : W - cardW - 24;
        dy = 130 + k * slot + (H - 130 - column * slot) / 2 - 8;
      } else {
        dy = names.length === 1 ? cy - cardH / 2 : 60 + i * slot + (H - 60 - names.length * slot) / 2 - 8;
      }
      const sv = this.saved['n:' + name];
      nodes[name] = sv ? { x: clampX(sv.x), y: clampY(sv.y) } : { x, y: dy };
    });
    const sl = this.saved.llm, sh = this.saved.hub;
    this.geo = {
      W, H, cardW, cardH, nodes,
      llm: sl ? { x: Math.max(50, Math.min(W - 50, sl.x)), y: Math.max(50, Math.min(H - 50, sl.y)) } : { x: lx, y: split ? 62 : cy },
      hub: sh ? { x: Math.max(80, Math.min(W - 80, sh.x)), y: Math.max(80, Math.min(H - 80, sh.y)) } : { x: gx, y: cy },
    };
    const g = this.geo;
    let defs = `
      <defs>
        <linearGradient id="fcard" x1="0" y1="0" x2="1" y2="1"><stop offset="0" style="stop-color:var(--f-card-a)"/><stop offset="1" style="stop-color:var(--f-card-b)"/></linearGradient>
        <radialGradient id="fhub" cx=".5" cy=".5" r=".5"><stop offset="0" style="stop-color:var(--f-hub-a)"/><stop offset="1" style="stop-color:var(--f-hub-b)"/></radialGradient>
        <pattern id="fgrid" width="32" height="32" patternUnits="userSpaceOnUse"><path d="M32 0H0V32" fill="none" style="stroke:var(--f-grid)" stroke-width="1"/></pattern>
      </defs>`;
    let body = `<rect width="${W}" height="${H}" fill="url(#fgrid)"/>`;     // cuadricula estatica; tarjetas encima

    // LLM
    body += `<g class="flow-llm fdrag" data-drag="__llm__" transform="translate(${g.llm.x},${g.llm.y})">
      <circle r="40" fill="url(#fhub)" style="stroke:var(--f-llm)" stroke-width="2"/>
      <g transform="translate(-14,-22) scale(1.15)" class="flow-glyph" style="stroke:var(--f-llm)">${FLOW_GLYPHS.llm}</g>
      <title id="flow-llm-tip">Cliente LLM</title>
      <text y="30" text-anchor="middle" class="flow-t1" id="flow-llm-name">LLM</text>
      <text y="45" text-anchor="middle" class="flow-t3" id="flow-llm-more"></text></g>`;

    // Gateway (hexágono con anillo giratorio)
    const hex = (r) => [0, 1, 2, 3, 4, 5].map(k => `${(Math.cos(Math.PI / 3 * k + Math.PI / 6) * r).toFixed(1)},${(Math.sin(Math.PI / 3 * k + Math.PI / 6) * r).toFixed(1)}`).join(' ');
    body += `<g class="flow-hub fdrag" data-drag="__hub__" transform="translate(${g.hub.x},${g.hub.y})">
      <polygon points="${hex(58)}" fill="url(#fhub)" style="stroke:var(--f-hubline)" stroke-width="2.2"/>
      <text y="-4" text-anchor="middle" class="flow-t1">GATEWAY</text>
      <text y="14" text-anchor="middle" class="flow-t3" id="flow-hub-sub">AtlasGeo</text></g>`;

    // MCP
    names.forEach((name, i) => {
      const n = nodes[name], kind = flowKind(name), accent = FLOW_ACCENT[kind], icon = this.iconFor(name);
      const enter = entering && entering.has(name) ? ' enter' : '';
      body += `<g class="fnode idle fdrag${enter}" data-drag="${esc(name)}" id="n-${i}" transform="translate(${n.x},${n.y})" style="--acc:${accent}">
        <rect width="${cardW}" height="${cardH}" rx="14" class="fnode-card"/>
        ${icon ? `<rect x="10" y="10" width="38" height="38" rx="10" class="fnode-badge has-icon"/>
        <image href="${esc(icon)}" x="15" y="15" width="28" height="28" preserveAspectRatio="xMidYMid meet"/>` : `<rect x="10" y="10" width="38" height="38" rx="10" class="fnode-badge"/>
        <g transform="translate(17,17) scale(.88)" class="flow-glyph" stroke="${accent}">${FLOW_GLYPHS[kind]}</g>`}
        <text x="60" y="26" class="flow-t1 fnode-name">${esc(this.label(name))}</text>
        <text x="60" y="44" class="flow-t3 fnode-sub" id="ns-${i}">…</text></g>`;
    });

    this.box.innerHTML =
      `<div class="flow-tools"><span class="flow-hint">Arrastra cualquier nodo · un MCP nuevo aparece solo</span>` +
      `<button class="ghost sm" data-flow="reset" title="Volver a la disposición automática">Reordenar</button></div>` +
      `<div class="flow-stack">` +
      `<svg viewBox="0 0 ${W} ${H}" class="flow-svg flow-cards" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Flujo LLM, gateway y MCP">${defs}${body}</svg>` +
      `<canvas class="flow-fx" aria-hidden="true"></canvas></div>` +
      `<div class="flow-legend"><span><i style="background:${FLOW_COLORS.run}"></i>ejecutando</span><span><i style="background:${FLOW_COLORS.ok}"></i>respuesta ok</span><span><i style="background:${FLOW_COLORS.fail}"></i>error</span><span><i style="background:${FLOW_COLORS.down}"></i>caído</span></div>`;
    this.svg = this.box.querySelector('.flow-cards');    // la capa superior recibe el mouse (arrastre)
    this.names = names;
    this.state = {};
    this.edgeSt = {};
    this.shots = [];
    this.rebuildGeo();
    this.initCanvas();
    this.bindDrag();
    const rb = this.box.querySelector('[data-flow="reset"]');
    if (rb) rb.addEventListener('click', () => {
      this.saved = {}; this.savePos(); this.build(names, null); this.seen = null;
    });
  }

  bindDrag() {
    const svg = this.svg, g = this.geo;
    let cur = null;
    const toSvg = (e) => {
      const m = svg.getScreenCTM();
      if (!m) return { x: 0, y: 0 };
      const pt = svg.createSVGPoint(); pt.x = e.clientX; pt.y = e.clientY;
      return pt.matrixTransform(m.inverse());
    };
    svg.addEventListener('pointerdown', (e) => {
      const el = e.target.closest('.fdrag');
      if (!el) return;
      const id = el.dataset.drag, p = toSvg(e);
      const pos = id === '__llm__' ? g.llm : id === '__hub__' ? g.hub : g.nodes[id];
      if (!pos) return;
      cur = { id, el, dx: p.x - pos.x, dy: p.y - pos.y, pos };
      el.classList.add('dragging');
      try { svg.setPointerCapture(e.pointerId); } catch (err) { /* noop */ }
      e.preventDefault();
    });
    svg.addEventListener('pointermove', (e) => {
      if (!cur) return;
      const p = toSvg(e);
      let x = p.x - cur.dx, y = p.y - cur.dy;
      if (cur.id === '__llm__') { x = Math.max(50, Math.min(g.W - 50, x)); y = Math.max(50, Math.min(g.H - 50, y)); }
      else if (cur.id === '__hub__') { x = Math.max(80, Math.min(g.W - 80, x)); y = Math.max(80, Math.min(g.H - 80, y)); }
      else { x = Math.max(8, Math.min(g.W - g.cardW - 8, x)); y = Math.max(8, Math.min(g.H - g.cardH - 8, y)); }
      cur.pos.x = x; cur.pos.y = y;
      cur.el.setAttribute('transform', `translate(${x},${y})`);
      this.applyPaths(cur.id === '__hub__' ? undefined : cur.id);
    });
    const end = (e) => {
      if (!cur) return;
      cur.el.classList.remove('dragging');
      const key = cur.id === '__llm__' ? 'llm' : cur.id === '__hub__' ? 'hub' : 'n:' + cur.id;
      this.saved[key] = { x: Math.round(cur.pos.x), y: Math.round(cur.pos.y) };
      this.savePos();
      try { svg.releasePointerCapture(e.pointerId); } catch (err) { /* noop */ }
      cur = null;
    };
    svg.addEventListener('pointerup', end);
    svg.addEventListener('pointercancel', end);
  }

  // Paquete de vuelta: primero por el enlace del backend i y luego por el del LLM.
  shot(i, kind) {
    if (this.shots.length > 40) this.shots.shift();
    this.shots.push({ i, kind, t0: performance.now() / 1000 });
    this.kick();
  }

  // ---------------------------------------------------------------- canvas ----
  initCanvas() {
    this.cv = this.box.querySelector('canvas.flow-fx');
    if (!this.cv) return;
    this.cx = this.cv.getContext('2d');
    const stack = this.box.querySelector('.flow-stack');
    if (this.ro) this.ro.disconnect();
    if (this.io) this.io.disconnect();
    if (typeof ResizeObserver !== 'undefined') { this.ro = new ResizeObserver(() => this.resize()); this.ro.observe(stack); }
    if (typeof IntersectionObserver !== 'undefined') {
      this.io = new IntersectionObserver((en) => { this.inView = en[en.length - 1].isIntersecting; this.kick(); });
      this.io.observe(stack);
    }
    document.removeEventListener('visibilitychange', this.onVis);
    document.addEventListener('visibilitychange', this.onVis);
    this.col = null;
    this.resize();
    this.kick();
  }

  // Replica el "meet" del SVG (mismo viewBox): la escena W x H centrada y escalada dentro de la caja.
  resize() {
    const cv = this.cv, g = this.geo;
    if (!cv || !g) return;
    const cw = cv.clientWidth, ch = cv.clientHeight;
    if (!cw || !ch) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    cv.width = Math.round(cw * dpr); cv.height = Math.round(ch * dpr);
    const s = Math.min(cw / g.W, ch / g.H);
    this.tf = [dpr * s, 0, 0, dpr * s, dpr * (cw - g.W * s) / 2, dpr * (ch - g.H * s) / 2];
    this.last = 0;
    this.kick();
  }

  kick() {
    if (this.alive && !this.raf && this.cv) this.raf = requestAnimationFrame(this.fb);
  }

  frame(now) {
    this.raf = 0;
    if (!this.alive || !this.cv || !this.cv.isConnected) return;
    if (document.hidden || !this.inView) return;           // pausado: kick() lo reanuda al volver
    const hot = this.anyRun || this.shots.length > 0;
    if (now - this.last >= (hot ? 40 : 100)) {             // ~25 fps con actividad, ~10 en reposo
      this.last = now;
      this.draw(performance.now() / 1000);
    }
    this.raf = requestAnimationFrame(this.fb);
  }

  colors() {
    const cs = getComputedStyle(this.box), v = (n, d) => cs.getPropertyValue(n).trim() || d;
    return {
      beam: v('--f-beam', '#3b5a86'), idle: v('--f-idle', '#4a5aa8'), run: v('--f-run', '#ffba61'),
      ok: v('--f-ok', '#4be277'), fail: v('--f-fail', '#ff6b6b'), warn: v('--warn', '#ffba61'),
      brand: v('--brand', '#4be277'), ring: v('--f-ring', 'rgba(143,165,255,.55)'), down: '#6b7280',
    };
  }

  // Color CSS -> rgba(r,g,b,a) (los degradados con 'transparent' dejan un halo gris).
  rgba(color, a) {
    const key = color + '|' + a;
    let out = this.rgbaCache.get(key);
    if (out) return out;
    if (!this.tmp) this.tmp = document.createElement('canvas').getContext('2d');
    const c = this.tmp;
    c.fillStyle = '#000'; c.fillStyle = color;
    const f = c.fillStyle;
    let r = 0, gg = 0, b = 0, al = 1;
    if (f[0] === '#') { r = parseInt(f.slice(1, 3), 16); gg = parseInt(f.slice(3, 5), 16); b = parseInt(f.slice(5, 7), 16); }
    else { const m = f.match(/[\d.]+/g) || []; r = +m[0]; gg = +m[1]; b = +m[2]; al = m[3] === undefined ? 1 : +m[3]; }
    out = `rgba(${r},${gg},${b},${(a * al).toFixed(3)})`;
    this.rgbaCache.set(key, out);
    return out;
  }

  // Brillo de los paquetes: sprite de degradado radial, creado una vez por color.
  sprite(color) {
    let sp = this.sprites.get(color);
    if (sp) return sp;
    sp = document.createElement('canvas'); sp.width = sp.height = 64;
    const c = sp.getContext('2d'), gr = c.createRadialGradient(32, 32, 0, 32, 32, 32);
    gr.addColorStop(0, this.rgba(color, .95)); gr.addColorStop(.35, this.rgba(color, .45)); gr.addColorStop(1, this.rgba(color, 0));
    c.fillStyle = gr; c.fillRect(0, 0, 64, 64);
    this.sprites.set(color, sp);
    return sp;
  }

  bez(p, u) {
    const v = 1 - u, a = v * v * v, b = 3 * v * v * u, c = 3 * v * u * u, d = u * u * u;
    return [a * p[0] + b * p[2] + c * p[4] + d * p[6], a * p[1] + b * p[3] + c * p[5] + d * p[7]];
  }

  packet(p, u, color) {
    const ctx = this.cx, [x, y] = this.bez(p, u);
    ctx.drawImage(this.sprite(color), x - 14, y - 14, 28, 28);
    ctx.fillStyle = color; ctx.beginPath(); ctx.arc(x, y, 4.5, 0, Math.PI * 2); ctx.fill();
  }

  glow(cx, cy, rx, ry, color, a) {                          // halo elíptico (equivale al blur de antes)
    const ctx = this.cx;
    ctx.save(); ctx.translate(cx, cy); ctx.scale(rx / ry, 1);
    const gr = ctx.createRadialGradient(0, 0, ry * .45, 0, 0, ry);
    gr.addColorStop(0, this.rgba(color, a)); gr.addColorStop(1, this.rgba(color, 0));
    ctx.fillStyle = gr; ctx.beginPath(); ctx.arc(0, 0, ry, 0, Math.PI * 2); ctx.fill();
    ctx.restore();
  }

  beam(path, st, t) {
    const ctx = this.cx, C = this.col;
    let color = C.beam, w = 1.6, al = .55, dash = [6, 8], speed = 28 / 2.4;
    if (st === 'run') { color = C.warn; w = 2.6; al = 1; dash = [10, 6]; speed = 40; }
    else if (st === 'ok') { color = C.brand; w = 2.2; al = .95; }
    else if (st === 'fail') { color = '#ff6b6b'; w = 2.2; al = .95; }
    else if (st === 'down') { color = C.down; al = .3; speed = 0; }
    ctx.setLineDash(dash); ctx.lineDashOffset = -t * speed;
    if (st === 'run' || st === 'ok' || st === 'fail') {       // resplandor: mismo trazo, mas ancho y tenue
      ctx.globalAlpha = .22; ctx.strokeStyle = color; ctx.lineWidth = w + 6; ctx.stroke(path);
    }
    ctx.globalAlpha = al; ctx.strokeStyle = color; ctx.lineWidth = w; ctx.stroke(path);
    ctx.globalAlpha = 1;
  }

  draw(t) {
    const ctx = this.cx, g = this.geo;
    if (!ctx || !g || !this.tf) return;
    if (!this.col || t - this.colT > 1) {                    // el tema puede cambiar: se relee cada segundo
      const prev = this.col, nc = this.colors();
      if (prev && (prev.run !== nc.run || prev.brand !== nc.brand)) { this.sprites.clear(); this.rgbaCache.clear(); }
      this.col = nc; this.colT = t;
    }
    const C = this.col, names = this.names, run = this.anyRun;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, this.cv.width, this.cv.height);
    ctx.setTransform(...this.tf);

    ctx.save();
    ctx.clip(this.clip, 'evenodd');                          // nada se pinta sobre tarjetas, hub o LLM

    // halos
    const breath = (period, lo, hi) => lo + (hi - lo) * (.5 + .5 * Math.cos(t / period * Math.PI * 2));
    this.glow(g.llm.x, g.llm.y, 64, 64, '#89ceff', run ? breath(1.4, .15, .4) : .16);
    this.glow(g.hub.x, g.hub.y, 92, 92, C.brand, run ? breath(1.2, .15, .4) : .14);
    names.forEach((nm, i) => {
      const st = this.edgeSt[i], n = g.nodes[nm];
      if (st !== 'run' && st !== 'ok' && st !== 'fail') return;
      this.glow(n.x + g.cardW / 2, n.y + g.cardH / 2, g.cardW / 2 + 26, g.cardH / 2 + 26,
        st === 'run' ? C.run : st === 'ok' ? C.ok : C.fail, st === 'run' ? breath(1.1, .15, .55) : .4);
    });

    // haces
    this.beam(this.lg.path, run ? 'run' : 'idle', t);
    names.forEach((nm, i) => this.beam(this.eg[i].path, this.edgeSt[i] || 'idle', t));

    // paquetes de ida mientras hay ejecucion
    if (run) for (const off of [0, .5]) this.packet(this.lg.pts, (t + off) % 1, C.warn);
    names.forEach((nm, i) => {
      if (this.edgeSt[i] !== 'run') return;
      for (const off of [0, .45, .9]) this.packet(this.eg[i].pts, ((t + off) % 1.35) / 1.35, C.warn);
    });

    // paquetes de vuelta (verde ok / rojo error): backend -> hub -> LLM
    const STEP = .95;
    this.shots = this.shots.filter(sh => t - sh.t0 < STEP * 2);
    for (const sh of this.shots) {
      const e = t - sh.t0, color = sh.kind === 'ok' ? C.ok : C.fail;
      const seg = e < STEP ? this.eg[sh.i] : this.lg;
      if (seg) this.packet(seg.back, (e % STEP) / STEP, color);
    }
    ctx.restore();

    // LEDs de cada nodo y anillo del hub (sobre las tarjetas)
    ctx.setLineDash([]);
    names.forEach((nm, i) => {
      const st = this.edgeSt[i] || 'idle', n = g.nodes[nm];
      const col = st === 'run' ? C.run : st === 'ok' ? C.ok : st === 'fail' ? C.fail : st === 'down' ? C.down : C.idle;
      ctx.globalAlpha = (st === 'run' || st === 'idle') ? breath(1.4, .35, 1) : 1;
      ctx.fillStyle = col; ctx.beginPath(); ctx.arc(n.x + g.cardW - 16, n.y + 16, 4.5, 0, Math.PI * 2); ctx.fill();
    });
    ctx.globalAlpha = 1;
    ctx.save();
    ctx.translate(g.hub.x, g.hub.y); ctx.rotate(t / (run ? 2.2 : 8) * Math.PI * 2);
    ctx.setLineDash([14, 10]); ctx.lineWidth = 1.5; ctx.strokeStyle = run ? C.warn : C.ring;
    ctx.beginPath();
    for (let k = 0; k < 6; k++) {
      const a = Math.PI / 3 * k + Math.PI / 6, x = Math.cos(a) * 70, y = Math.sin(a) * 70;
      if (k === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }
    ctx.closePath(); ctx.stroke();
    ctx.restore();
  }

  q(sel) { return this.box.querySelector(sel); }
  qa(sel) { return this.box.querySelectorAll(sel); }

  update(d) {
    if (this.icons === null) this.loadIcons();
    const names = Object.keys(d.backends || {}).sort();
    if (!names.length) { this.box.innerHTML = ''; this.key = ''; return; }
    const key = names.join('|');
    if (key !== this.key) {
      const prev = this.key ? new Set(this.key.split('|')) : null;
      const fresh = prev ? new Set(names.filter(n => !prev.has(n))) : null;
      this.build(names, fresh);
      this.key = key; this.seen = null;
      if (fresh && fresh.size && typeof toast === 'function') toast('Nuevo MCP conectado: ' + [...fresh].join(', '));
    }

    const running = {};
    for (const r of (d.running || [])) (running[r.server] = running[r.server] || []).push(r);
    const now = Date.now();
    const act = d.activity || [];
    const sig = (a) => `${a.ts}|${a.tool}|${a.server}|${a.state}`;
    const firstPass = this.seen === null;
    if (firstPass) this.seen = new Set();

    // paquetes de vuelta para lo terminado desde el último tick
    for (const a of act) {
      const s = sig(a);
      if (this.seen.has(s)) continue;
      if (this.seen.size > 500) this.seen = new Set(act.map(sig));   // evita que crezca sin limite
      this.seen.add(s);
      const t = Date.parse(String(a.ts).replace(' ', 'T'));
      if (firstPass && (isNaN(t) || now - t > 4000)) continue;
      const i = this.names.indexOf(a.server);
      if (i < 0) continue;
      this.shot(i, a.state === 'ok' ? 'ok' : 'fail');
      this.flashes = this.flashes || {};
      this.flashes[a.server] = { until: now + 2600, state: a.state === 'ok' ? 'ok' : 'fail' };
    }

    let anyRun = false, totalCalls = 0;
    this.names.forEach((name, i) => {
      const info = d.backends[name] || {};
      const run = running[name];
      const fl = this.flashes && this.flashes[name];
      let st = (info.status === 'down' || info.status === 'unconfigured') ? 'down' : (run ? 'run' : (fl && fl.until > now ? fl.state : 'idle'));
      if (run) anyRun = true;
      totalCalls += (info.calls && info.calls.total) || 0;
      const g = this.q('#n-' + i);
      if (g && this.state[name] !== st) { g.classList.remove('idle', 'run', 'ok', 'fail', 'down'); g.classList.add(st); this.state[name] = st; }
      const sub = this.q('#ns-' + i);
      if (sub) {
        let txt;
        if (run) txt = `${run[0].tool}${run.length > 1 ? ' +' + (run.length - 1) : ''} · ${Math.round(run[0].elapsed_s)}s`;
        else if (info.status === 'unconfigured') txt = 'sin configurar';
        else if (st === 'down') txt = 'caído';
        else if (!info.tools && !info.calls) txt = 'listo';
        else txt = `${info.tools || 0} tools` + (info.calls ? ` · ${info.calls.total} llamadas` : '');
        if (sub.textContent !== txt) sub.textContent = txt;
      }
      this.edgeSt[i] = st;
    });
    this.anyRun = anyRun;
    this.kick();
    const nRun = (d.running || []).length;
    const hs = this.q('#flow-hub-sub');
    if (hs) hs.textContent = nRun > 1 ? nRun + ' en paralelo' : (anyRun ? 'activo' : (totalCalls ? totalCalls + ' llamadas' : 'listo'));

    // Cliente(s) LLM conectado(s): un solo nodo con el nombre del primero y "+N más" si hay mas (no un circulo por cliente)
    const cl = d.clients || [];
    const nm = this.q('#flow-llm-name'), more = this.q('#flow-llm-more'), tip = this.q('#flow-llm-tip');
    if (nm) {
      const first = cl.length ? String(cl[0].name) : 'LLM';
      const t1 = first.length > 16 ? first.slice(0, 15) + '…' : first;
      const t2 = cl.length > 1 ? '+' + (cl.length - 1) + ' más' : '';
      if (nm.textContent !== t1) nm.textContent = t1;
      if (more && more.textContent !== t2) more.textContent = t2;
      const tt = cl.length ? cl.map(x => x.name + (x.sessions > 1 ? ' ×' + x.sessions : '') + (x.running ? ' · ' + x.running + ' en curso' : '')).join('\n') : 'Sin cliente LLM conectado';
      if (tip && tip.textContent !== tt) tip.textContent = tt;
    }
  }
}
