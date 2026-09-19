/* ============================================================================
 * AtlasAI WebUI — flow.js
 * Diagrama VIVO de la vista Workflow: LLM -> Gateway -> MCP. Cada MCP es una
 * tarjeta con su emblema; los enlaces son haces de luz con paquetes que viajan
 * mientras se ejecuta una tool (ida: ámbar) y al terminar (vuelta: verde/rojo).
 * La estructura se construye una vez (por conjunto de backends) y cada consulta
 * de /api/gateway/activity solo actualiza estados y dispara paquetes: así las
 * animaciones no se cortan al refrescar. Emblemas propios (SVG), sin logos de marca.
 * ========================================================================== */
'use strict';

const FLOW_COLORS = { idle: '#5b7aa6', run: '#ffba61', ok: '#4be277', fail: '#ff6b6b', down: '#6b7280' };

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
  }

  destroy() { this.timers.forEach(clearTimeout); this.timers.clear(); }

  label(n) { return n === '__local__' ? 'gateway·local' : n; }

  build(names) {
    const W = 850, slot = 78, H = Math.max(380, names.length * slot + 60);
    const lx = 90, gx = 350, sx = 560, cy = H / 2;
    const cardW = 250, cardH = 58;
    this.geo = { W, H, lx, gx, sx, cy, cardW, cardH, ys: {} };
    let defs = `
      <defs>
        <filter id="fglow" x="-60%" y="-60%" width="220%" height="220%"><feGaussianBlur stdDeviation="4" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
        <filter id="fsoft" x="-80%" y="-80%" width="260%" height="260%"><feGaussianBlur stdDeviation="9"/></filter>
        <linearGradient id="fcard" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#1c2540"/><stop offset="1" stop-color="#121a2e"/></linearGradient>
        <radialGradient id="fhub" cx=".5" cy=".5" r=".5"><stop offset="0" stop-color="#1f3a5f"/><stop offset="1" stop-color="#0f1a30"/></radialGradient>
        <pattern id="fgrid" width="32" height="32" patternUnits="userSpaceOnUse"><path d="M32 0H0V32" fill="none" stroke="rgba(137,206,255,.05)" stroke-width="1"/></pattern>
      </defs>`;
    let body = `<rect width="${W}" height="${H}" fill="url(#fgrid)"/>`;

    // enlaces (visibles + rutas invisibles de vuelta para los paquetes)
    const lg = `M${lx + 46},${cy} L${gx - 62},${cy}`, gl = `M${gx - 62},${cy} L${lx + 46},${cy}`;
    body += `<path id="e-lg" d="${lg}" class="flow-beam" data-edge="llm"/><path id="e-gl" d="${gl}" fill="none" stroke="none"/>`;
    names.forEach((name, i) => {
      const y = names.length === 1 ? cy : 60 + i * slot + cardH / 2 - 8 + (H - 60 - names.length * slot) / 2;
      this.geo.ys[name] = y;
      const out = `M${gx + 62},${cy} C${gx + 150},${cy} ${sx - 90},${y} ${sx},${y}`;
      const back = `M${sx},${y} C${sx - 90},${y} ${gx + 150},${cy} ${gx + 62},${cy}`;
      body += `<path id="e-g-${i}" d="${out}" class="flow-beam" data-edge="${i}"/><path id="e-b-${i}" d="${back}" fill="none" stroke="none"/>`;
    });

    // LLM
    body += `<g class="flow-llm" transform="translate(${lx},${cy})">
      <circle r="46" class="flow-llm-halo" filter="url(#fsoft)"/>
      <circle r="40" fill="url(#fhub)" stroke="#89ceff" stroke-width="2"/>
      <g transform="translate(-14,-22) scale(1.15)" class="flow-glyph" stroke="#89ceff">${FLOW_GLYPHS.llm}</g>
      <text y="30" text-anchor="middle" class="flow-t1">LLM</text></g>`;

    // Gateway (hexágono con anillo giratorio)
    const hex = (r) => [0, 1, 2, 3, 4, 5].map(k => `${(Math.cos(Math.PI / 3 * k + Math.PI / 6) * r).toFixed(1)},${(Math.sin(Math.PI / 3 * k + Math.PI / 6) * r).toFixed(1)}`).join(' ');
    body += `<g class="flow-hub" transform="translate(${gx},${cy})">
      <polygon points="${hex(66)}" class="flow-hub-halo" filter="url(#fsoft)"/>
      <polygon points="${hex(70)}" class="flow-hub-ring"/>
      <polygon points="${hex(58)}" fill="url(#fhub)" stroke="#4be277" stroke-width="2.2"/>
      <text y="-4" text-anchor="middle" class="flow-t1">GATEWAY</text>
      <text y="14" text-anchor="middle" class="flow-t3" id="flow-hub-sub">Atlas</text></g>`;

    // MCP
    names.forEach((name, i) => {
      const y = this.geo.ys[name], kind = flowKind(name), accent = FLOW_ACCENT[kind];
      body += `<g class="fnode idle" id="n-${i}" transform="translate(${sx},${y - cardH / 2})" style="--acc:${accent}">
        <rect width="${cardW}" height="${cardH}" rx="14" class="fnode-halo" filter="url(#fsoft)"/>
        <rect width="${cardW}" height="${cardH}" rx="14" class="fnode-card"/>
        <rect x="10" y="10" width="38" height="38" rx="10" class="fnode-badge"/>
        <g transform="translate(17,17) scale(.88)" class="flow-glyph" stroke="${accent}">${FLOW_GLYPHS[kind]}</g>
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

    this.box.innerHTML = `<svg viewBox="0 0 ${W} ${H}" class="flow-svg" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Flujo LLM, gateway y MCP">${defs}${body}${streams}</svg>` +
      `<div class="flow-legend"><span><i style="background:${FLOW_COLORS.run}"></i>ejecutando</span><span><i style="background:${FLOW_COLORS.ok}"></i>respuesta ok</span><span><i style="background:${FLOW_COLORS.fail}"></i>error</span><span><i style="background:${FLOW_COLORS.down}"></i>caído</span></div>`;
    this.svg = this.box.querySelector('svg');
    this.names = names;
    this.state = {};
  }

  shot(pathIds, color, delayStep = 0.95) {
    const layer = this.svg.querySelector('#flow-shots');
    pathIds.forEach((pid, idx) => {
      const c = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
      c.setAttribute('r', '6'); c.setAttribute('fill', color); c.setAttribute('filter', 'url(#fglow)');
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

  update(d) {
    const names = Object.keys(d.backends || {}).sort();
    if (!names.length) { this.box.innerHTML = ''; this.key = ''; return; }
    const key = names.join('|');
    if (key !== this.key) { this.build(names); this.key = key; this.seen = null; }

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
      let st = info.status === 'down' ? 'down' : (run ? 'run' : (fl && fl.until > now ? fl.state : 'idle'));
      if (run) anyRun = true;
      totalCalls += (info.calls && info.calls.total) || 0;
      const g = this.svg.querySelector('#n-' + i);
      if (g && this.state[name] !== st) { g.setAttribute('class', 'fnode ' + st); this.state[name] = st; }
      const sub = this.svg.querySelector('#ns-' + i);
      if (sub) {
        let txt;
        if (run) txt = `${run[0].tool}${run.length > 1 ? ' +' + (run.length - 1) : ''} · ${Math.round(run[0].elapsed_s)}s`;
        else if (st === 'down') txt = 'caído';
        else txt = `${info.tools || 0} tools` + (info.calls ? ` · ${info.calls.total} llamadas` : '');
        if (sub.textContent !== txt) sub.textContent = txt;
      }
      const edge = this.svg.querySelector(`#e-g-${i}`);
      if (edge) edge.setAttribute('class', 'flow-beam ' + st);
      this.svg.querySelectorAll(`[data-s="${i}"]`).forEach(c => { c.style.display = run ? '' : 'none'; });
    });
    this.svg.querySelectorAll('[data-s="llm"]').forEach(c => { c.style.display = anyRun ? '' : 'none'; });
    const lg = this.svg.querySelector('#e-lg');
    if (lg) lg.setAttribute('class', 'flow-beam ' + (anyRun ? 'run' : 'idle'));
    const hub = this.svg.querySelector('.flow-hub');
    if (hub) hub.classList.toggle('busy', anyRun);
    const llm = this.svg.querySelector('.flow-llm');
    if (llm) llm.classList.toggle('busy', anyRun);
    const hs = this.svg.querySelector('#flow-hub-sub');
    if (hs) hs.textContent = anyRun ? 'activo' : (totalCalls ? totalCalls + ' llamadas' : 'listo');
  }
}
