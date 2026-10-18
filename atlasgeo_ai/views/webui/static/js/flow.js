/* ============================================================================
 * AtlasGeo AI WebUI — flow.js
 * Diagrama VIVO de la vista Workflow: LLM -> Gateway -> MCP. Cada MCP es una
 * tarjeta con su emblema; los enlaces son haces de luz con paquetes que viajan
 * mientras se ejecuta una tool (ida: ámbar) y al terminar (vuelta: verde/rojo).
 * La estructura se construye una vez (por conjunto de backends) y cada consulta
 * de /api/gateway/activity solo actualiza estados y dispara paquetes: así las
 * animaciones no se cortan al refrescar. Emblemas propios (SVG), sin logos de marca.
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
  odm:       '<circle cx="6" cy="6" r="2.5"/><circle cx="18" cy="6" r="2.5"/><circle cx="6" cy="18" r="2.5"/><circle cx="18" cy="18" r="2.5"/><rect x="9.5" y="9.5" width="5" height="5" rx="1"/><path d="m8 8 2 2m6-2-2 2m-6 8 2-2m6 2-2-2"/>',
  local:     '<path d="M13 2 4 14h7l-1 8 9-12h-7l1-8Z"/>',
  plug:      '<path d="M9 2v6M15 2v6M6 8h12v3a6 6 0 0 1-12 0V8ZM12 17v5"/>',
  llm:       '<path d="M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8L12 3Z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8L19 15Z"/>',
};
const FLOW_ACCENT = {
  qgis: '#7bd88f', arcgis: '#5eb0ff', lidar: '#c4b5fd', postgis: '#6ea8fe', spatialite: '#7dd3fc',
  metashape: '#f0abfc', remote: '#fbbf24', odm: '#fb923c', local: '#4be277', plug: '#94a3b8',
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
  if (n.includes('odm')) return 'odm';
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

  destroy() { this.timers.forEach(clearTimeout); this.timers.clear(); }

  label(n) { return n === '__local__' ? 'gateway·local' : n; }

  // ---- posiciones (arrastrables, guardadas por nombre en localStorage) ----
  loadPos() {
    try { return JSON.parse(localStorage.getItem('flow:pos2') || '{}') || {}; } catch (e) { return {}; }
  }
  savePos() {
    try { localStorage.setItem('flow:pos2', JSON.stringify(this.saved)); } catch (e) { /* noop */ }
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
  applyPaths(name) {
    const set = (id, d) => { const el = this.q('#' + id); if (el) el.setAttribute('d', d); };
    if (name === undefined) {            // todo (se movio el hub)
      const l = this.llmPaths(); set('e-lg', l.go); set('e-gl', l.back);
      this.names.forEach((nm, i) => { const q = this.linkPaths(nm); set('e-g-' + i, q.out); set('e-b-' + i, q.back); });
    } else if (name === '__llm__') {
      const l = this.llmPaths(); set('e-lg', l.go); set('e-gl', l.back);
    } else {
      const i = this.names.indexOf(name), q = this.linkPaths(name);
      set('e-g-' + i, q.out); set('e-b-' + i, q.back);
    }
  }

  build(names, entering) {
    const split = names.length > 6;                         // muchos backends: mitad a cada lado del hub
    const rows = split ? Math.ceil(names.length / 2) : names.length;
    const W = split ? 1100 : 850, slot = split ? 72 : 78;
    const H = split ? Math.max(420, rows * slot + 150) : Math.max(380, names.length * slot + 60);
    const lx = split ? W / 2 : 90, gx = split ? W / 2 : 350, sx = 560, cy = split ? H / 2 + 40 : H / 2;
    const cardW = 250, cardH = 58;
    this.saved = this.loadPos();
    const clampX = (x) => Math.max(8, Math.min(W - cardW - 8, x));
    const clampY = (y) => Math.max(8, Math.min(H - cardH - 8, y));
    const nodes = {};
    names.forEach((name, i) => {
      let x = sx, dy;
      if (split) {
        const left = i >= rows, k = left ? i - rows : i;
        x = left ? 24 : W - cardW - 24;
        dy = 130 + k * slot + (H - 130 - rows * slot) / 2 - 8;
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
        <filter id="fglow" x="-60%" y="-60%" width="220%" height="220%"><feGaussianBlur stdDeviation="4" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
        <filter id="fsoft" x="-80%" y="-80%" width="260%" height="260%"><feGaussianBlur stdDeviation="9"/></filter>
        <linearGradient id="fcard" x1="0" y1="0" x2="1" y2="1"><stop offset="0" style="stop-color:var(--f-card-a)"/><stop offset="1" style="stop-color:var(--f-card-b)"/></linearGradient>
        <radialGradient id="fhub" cx=".5" cy=".5" r=".5"><stop offset="0" style="stop-color:var(--f-hub-a)"/><stop offset="1" style="stop-color:var(--f-hub-b)"/></radialGradient>
        <pattern id="fgrid" width="32" height="32" patternUnits="userSpaceOnUse"><path d="M32 0H0V32" fill="none" style="stroke:var(--f-grid)" stroke-width="1"/></pattern>
      </defs>`;
    let fx = `<rect width="${W}" height="${H}" fill="url(#fgrid)"/>`;   // capa inferior: lo que anima sin parar
    let body = '';                                                          // capa superior: tarjetas (estaticas)

    // enlaces (visibles + rutas invisibles de vuelta para los paquetes)
    const lp = this.llmPaths();
    fx += `<path id="e-lg" d="${lp.go}" class="flow-beam" data-edge="llm"/><path id="e-gl" d="${lp.back}" fill="none" stroke="none"/>`;
    names.forEach((name, i) => {
      const q = this.linkPaths(name);
      fx += `<path id="e-g-${i}" d="${q.out}" class="flow-beam" data-edge="${i}"/><path id="e-b-${i}" d="${q.back}" fill="none" stroke="none"/>`;
    });

    // LLM
    body += `<g class="flow-llm fdrag" data-drag="__llm__" transform="translate(${g.llm.x},${g.llm.y})">
      <circle r="46" class="flow-llm-halo" filter="url(#fsoft)"/>
      <circle r="40" fill="url(#fhub)" style="stroke:var(--f-llm)" stroke-width="2"/>
      <g transform="translate(-14,-22) scale(1.15)" class="flow-glyph" style="stroke:var(--f-llm)">${FLOW_GLYPHS.llm}</g>
      <title id="flow-llm-tip">Cliente LLM</title>
      <text y="30" text-anchor="middle" class="flow-t1" id="flow-llm-name">LLM</text>
      <text y="45" text-anchor="middle" class="flow-t3" id="flow-llm-more"></text></g>`;

    // Gateway (hexágono con anillo giratorio)
    const hex = (r) => [0, 1, 2, 3, 4, 5].map(k => `${(Math.cos(Math.PI / 3 * k + Math.PI / 6) * r).toFixed(1)},${(Math.sin(Math.PI / 3 * k + Math.PI / 6) * r).toFixed(1)}`).join(' ');
    body += `<g class="flow-hub fdrag" data-drag="__hub__" transform="translate(${g.hub.x},${g.hub.y})">
      <polygon points="${hex(66)}" class="flow-hub-halo" filter="url(#fsoft)"/>
      <polygon points="${hex(70)}" class="flow-hub-ring"/>
      <polygon points="${hex(58)}" fill="url(#fhub)" style="stroke:var(--f-hubline)" stroke-width="2.2"/>
      <text y="-4" text-anchor="middle" class="flow-t1">GATEWAY</text>
      <text y="14" text-anchor="middle" class="flow-t3" id="flow-hub-sub">AtlasGeo</text></g>`;

    // MCP
    names.forEach((name, i) => {
      const n = nodes[name], kind = flowKind(name), accent = FLOW_ACCENT[kind], icon = this.iconFor(name);
      const enter = entering && entering.has(name) ? ' enter' : '';
      body += `<g class="fnode idle fdrag${enter}" data-drag="${esc(name)}" id="n-${i}" transform="translate(${n.x},${n.y})" style="--acc:${accent}">
        <rect width="${cardW}" height="${cardH}" rx="14" class="fnode-halo" filter="url(#fsoft)"/>
        <rect width="${cardW}" height="${cardH}" rx="14" class="fnode-card"/>
        ${icon ? `<rect x="10" y="10" width="38" height="38" rx="10" class="fnode-badge has-icon"/>
        <image href="${esc(icon)}" x="15" y="15" width="28" height="28" preserveAspectRatio="xMidYMid meet"/>` : `<rect x="10" y="10" width="38" height="38" rx="10" class="fnode-badge"/>
        <g transform="translate(17,17) scale(.88)" class="flow-glyph" stroke="${accent}">${FLOW_GLYPHS[kind]}</g>`}
        <text x="60" y="26" class="flow-t1 fnode-name">${esc(this.label(name))}</text>
        <text x="60" y="44" class="flow-t3 fnode-sub" id="ns-${i}">…</text>
        <circle cx="${cardW - 16}" cy="16" r="4.5" class="fnode-led"/></g>`;
    });

    // paquetes en bucle (mientras hay ejecución) + capa de paquetes puntuales
    let streams = `<g id="flow-streams">`;
    streams += ['0s', '.5s'].map(b => `<circle r="4.5" class="flow-pk run" data-s="llm" filter="url(#fglow)"><animateMotion dur="1s" begin="${b}" repeatCount="indefinite"><mpath href="#e-lg"/></animateMotion></circle>`).join('');
    names.forEach((n, i) => {
      streams += ['0s', '.45s', '.9s'].map(b => `<circle r="4.5" class="flow-pk run" data-s="${i}" filter="url(#fglow)"><animateMotion dur="1.35s" begin="${b}" repeatCount="indefinite"><mpath href="#e-g-${i}"/></animateMotion></circle>`).join('');
    });
    streams += `</g><g id="flow-shots"></g>`;

    this.box.innerHTML =
      `<div class="flow-tools"><span class="flow-hint">Arrastra cualquier nodo · un MCP nuevo aparece solo</span>` +
      `<button class="ghost sm" data-flow="reset" title="Volver a la disposición automática">Reordenar</button></div>` +
      `<div class="flow-stack">` +
      `<svg viewBox="0 0 ${W} ${H}" class="flow-svg flow-fx" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">${defs}${fx}${streams}</svg>` +
      `<svg viewBox="0 0 ${W} ${H}" class="flow-svg flow-cards" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Flujo LLM, gateway y MCP">${body}</svg></div>` +
      `<div class="flow-legend"><span><i style="background:${FLOW_COLORS.run}"></i>ejecutando</span><span><i style="background:${FLOW_COLORS.ok}"></i>respuesta ok</span><span><i style="background:${FLOW_COLORS.fail}"></i>error</span><span><i style="background:${FLOW_COLORS.down}"></i>caído</span></div>`;
    this.svg = this.box.querySelector('.flow-cards');    // la capa superior recibe el mouse (arrastre)
    this.fx = this.box.querySelector('.flow-fx');
    this.names = names;
    this.state = {};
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

  shot(pathIds, color, delayStep = 0.95) {
    const layer = this.q('#flow-shots');
    pathIds.forEach((pid, idx) => {
      const c = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
      c.setAttribute('r', '6'); c.style.fill = color; c.setAttribute('filter', 'url(#fglow)');
      c.setAttribute('class', 'flow-pk shot'); c.style.visibility = 'hidden';
      const m = document.createElementNS('http://www.w3.org/2000/svg', 'animateMotion');
      m.setAttribute('dur', delayStep + 's'); m.setAttribute('begin', 'indefinite'); m.setAttribute('fill', 'freeze');
      const mp = document.createElementNS('http://www.w3.org/2000/svg', 'mpath');
      mp.setAttribute('href', '#' + pid); m.appendChild(mp); c.appendChild(m); layer.appendChild(c);
      const t1 = setTimeout(() => { c.style.visibility = 'visible'; try { m.beginElement(); } catch (e) { /* noop */ } }, idx * delayStep * 1000);
      const t2 = setTimeout(() => { c.remove(); this.timers.delete(t1); this.timers.delete(t2); }, (idx + 1) * delayStep * 1000 + 200);
      this.timers.add(t1); this.timers.add(t2);
    });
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
      this.seen.add(s);
      const t = Date.parse(String(a.ts).replace(' ', 'T'));
      if (firstPass && (isNaN(t) || now - t > 4000)) continue;
      const i = this.names.indexOf(a.server);
      if (i < 0) continue;
      const okc = a.state === 'ok' ? FLOW_COLORS.ok : FLOW_COLORS.fail;
      this.shot([`e-b-${i}`, 'e-gl'], okc);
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
      const edge = this.q(`#e-g-${i}`);
      if (edge) edge.setAttribute('class', 'flow-beam ' + st);
      this.qa(`[data-s="${i}"]`).forEach(c => { c.style.display = run ? '' : 'none'; });
    });
    this.qa('[data-s="llm"]').forEach(c => { c.style.display = anyRun ? '' : 'none'; });
    const lg = this.q('#e-lg');
    if (lg) lg.setAttribute('class', 'flow-beam ' + (anyRun ? 'run' : 'idle'));
    const hub = this.q('.flow-hub');
    if (hub) hub.classList.toggle('busy', anyRun);
    const llm = this.q('.flow-llm');
    if (llm) llm.classList.toggle('busy', anyRun);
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
