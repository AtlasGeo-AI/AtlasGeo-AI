/* ============================================================================
 * AtlasAI WebUI — brain3d.js
 * Vista "Cerebro": el grafo de conocimiento que Atlas está APRENDIENDO, en 3D
 * interactivo (3d-force-graph, vendorizado en static/js/vendor) y en tiempo real:
 * cada nodo nuevo aparece con un destello. Lee /api/brain/* (el gateway es otro
 * proceso: se consulta lo nuevo cada 1.5 s con changes?since=).
 * ========================================================================== */
'use strict';

const BRAIN_COLORS = {
  script: '#4be277', skill: '#89ceff', lesson: '#ffba61', error: '#ff6b6b', doc: '#c4b5fd',
  job: '#94a3b8', workspace: '#f472b6', mcp: '#38bdf8', tool: '#a3e635', report: '#fbbf24',
  note: '#fde68a', concept: '#e879f9', external: '#fb923c',
};
const BRAIN_LABELS = {
  script: 'Scripts', skill: 'Skills', lesson: 'Lecciones', error: 'Errores', doc: 'Documentos', job: 'Trabajos',
  workspace: 'Workspaces', mcp: 'MCP', tool: 'Tools', report: 'Reportes', note: 'Notas', concept: 'Conceptos',
  external: 'Externas',
};

let brainTok = 0;       // se invalida al salir de la vista: un arranque asincrono viejo no debe dejar timers vivos
let brainState = null;   // { graph, nodes: Map, links: [], seq, timer, flash: Map, hidden: Set, query, orbit }

function brainLoadLib() {
  return new Promise((resolve, reject) => {
    if (window.ForceGraph3D) return resolve();
    const s = document.createElement('script');
    s.src = '/static/js/vendor/3d-force-graph.min.js';
    s.onload = () => resolve();
    s.onerror = () => reject(new Error('no se pudo cargar 3d-force-graph'));
    document.head.appendChild(s);
  });
}

// three.js dibuja a 60 fps aunque nada cambie (~27% de la GPU Intel). Se pausa cuando el layout se asienta y nadie
// interactua; se reanuda con el mouse, con datos nuevos, al orbitar o al filtrar.
function brainWake(st, hold = 2500) {
  if (!st || brainState !== st) return;
  if (st.paused) { st.paused = false; try { st.graph.resumeAnimation(); } catch (e) { /* noop */ } }
  clearTimeout(st.idleTimer);
  st.idleTimer = setTimeout(() => brainSettle(st), hold);
}

function brainSettle(st) {
  if (!st || brainState !== st || st.paused || st.orbit || st.engineRunning) return;   // el motor avisa al terminar
  const now = Date.now();
  for (const t of st.flash.values()) {
    if (now - t < 4300) { st.idleTimer = setTimeout(() => brainSettle(st), 800); return; }   // destello en curso
  }
  st.paused = true;
  try { st.graph.pauseAnimation(); } catch (e) { /* noop */ }
}

function stopBrainView() {
  brainTok++;
  if (!brainState) return;
  clearTimeout(brainState.idleTimer);
  clearInterval(brainState.timer);
  clearInterval(brainState.flashTimer);
  if (brainState.resizeObs) brainState.resizeObs.disconnect();
  try { brainState.graph._destructor && brainState.graph._destructor(); } catch (e) { /* noop */ }
  brainState = null;
}

function brainGraphData(st) {
  const links = [];
  for (const l of st.links) {
    const s = l.source.id || l.source, t = l.target.id || l.target;
    if (st.nodes.has(s) && st.nodes.has(t)) links.push({ source: s, target: t, rel: l.rel, weight: l.weight });
  }
  return { nodes: [...st.nodes.values()], links };
}

function brainDim(hex) {                       // los nodos de la capa BASE se ven atenuados frente a los aprendidos
  const n = parseInt(hex.slice(1), 16);
  const mix = (c) => Math.round(c * 0.45 + 0x10 * 0.55).toString(16).padStart(2, '0');
  return '#' + mix((n >> 16) & 255) + mix((n >> 8) & 255) + mix(n & 255);
}

const brainKey = (l) => `${l.source.id || l.source}>${l.target.id || l.target}>${l.rel}`;

function brainSize(n) {
  return 1.5 + Math.min(n.uses || 0, 20) * 0.6 + Math.min(n.degree || 0, 12) * 0.35;
}

async function startBrainView() {
  stopBrainView();
  const tok = brainTok;
  const box = $('#brain-3d');
  if (!box) return;
  const empty = $('#brain-empty');
  try { await brainLoadLib(); } catch (e) { box.innerHTML = '<p class="empty">' + esc(e.message) + '</p>'; return; }
  if (tok !== brainTok) return;
  if (!window.WebGLRenderingContext) { box.innerHTML = '<p class="empty">Este navegador no soporta WebGL.</p>'; return; }

  const st = { nodes: new Map(), links: [], pending: [], seq: 0, flash: new Map(), hidden: new Set(), hiddenLayers: new Set(), mode: 'production', query: '', orbit: false, angle: 0 };
  let data;
  try { data = await api('/api/brain/graph'); }
  catch (e) { if (tok === brainTok) box.innerHTML = '<p class="empty">' + esc(e.message) + '</p>'; return; }
  if (tok !== brainTok || !box.isConnected) return;      // el usuario ya cambio de vista
  st.seq = data.seq || 0;
  st.mode = data.mode;
  for (const n of (data.nodes || [])) st.nodes.set(n.id, { ...n, degree: 0 });
  for (const e of (data.edges || [])) { st.links.push({ source: e.src, target: e.dst, rel: e.rel, weight: e.weight }); }
  const deg = () => { st.nodes.forEach(n => { n.degree = 0; }); st.links.forEach(l => {
    const a = st.nodes.get(l.source.id || l.source), b = st.nodes.get(l.target.id || l.target);
    if (a) a.degree++; if (b) b.degree++; }); };
  deg();

  const graph = ForceGraph3D()(box)
    .backgroundColor('#060e20')
    .showNavInfo(false)
    .nodeId('id')
    .nodeLabel(n => `<div class="brain-tip"><b>${esc(n.title)}</b><br><span>${esc(BRAIN_LABELS[n.type] || n.type)}` +
      `${n.uses ? ' · ' + esc(n.uses) + ' uso(s)' : ''}</span></div>`)
    .nodeColor(n => {
      const f = st.flash.get(n.id);
      if (f && Date.now() - f < 2600) return '#ffffff';
      if (n.layer === 'base') return st.flash.get(n.id) ? '#ffffff' : brainDim(BRAIN_COLORS[n.type] || '#94a3b8');
      if (st.query && !(n.title + ' ' + (n.tags || []).join(' ')).toLowerCase().includes(st.query)) return '#2a3350';
      return BRAIN_COLORS[n.type] || '#94a3b8';
    })
    .nodeVal(n => {
      const f = st.flash.get(n.id);
      return brainSize(n) * (f && Date.now() - f < 2600 ? 3.2 : 1);
    })
    .nodeOpacity(0.95)
    .nodeResolution(14)
    .nodeVisibility(n => !st.hidden.has(n.type) && !st.hiddenLayers.has(n.layer))
    .linkVisibility(l => {
      const a = l.source.type ? l.source : st.nodes.get(l.source), b = l.target.type ? l.target : st.nodes.get(l.target);
      return !!a && !!b && !st.hidden.has(a.type) && !st.hidden.has(b.type) && !st.hiddenLayers.has(a.layer) && !st.hiddenLayers.has(b.layer);
    })
    .linkColor(() => 'rgba(137,206,255,0.35)')
    .linkOpacity(0.5)
    .linkWidth(l => Math.min(0.4 + (l.weight || 1) * 0.3, 2))
    .linkDirectionalParticles(l => (st.flash.get(brainKey(l)) && Date.now() - st.flash.get(brainKey(l)) < 4000) ? 4 : 0)
    .linkDirectionalParticleSpeed(0.012)
    .linkDirectionalParticleWidth(2)
    .d3VelocityDecay(0.35)
    .warmupTicks(160)                  // el layout se calcula ANTES de dibujar (sin GPU) y no se ve 15 s de simulacion en vivo
    .cooldownTicks(140)                // y el asentamiento visible dura ~2 s en vez de ~15 s
    .onEngineTick(() => { st.engineRunning = true; })
    .onEngineStop(() => { st.engineRunning = false; brainWake(st, 600); })
    .onNodeClick(n => { brainWake(st); brainSelect(n); });

  st.graph = graph;
  graph.graphData(brainGraphData(st));
  const resize = () => { graph.width(box.clientWidth).height(box.clientHeight); brainWake(st); };
  resize();
  st.resizeObs = new ResizeObserver(resize);
  st.resizeObs.observe(box);
  graph.cameraPosition({ x: 0, y: 0, z: 260 });

  brainState = st;
  let lastWake = 0;
  const wake = () => { const t = Date.now(); if (st.paused || t - lastWake > 300) { lastWake = t; brainWake(st); } };
  ['pointermove', 'pointerdown', 'wheel', 'touchstart'].forEach(ev => box.addEventListener(ev, wake, { passive: true }));
  brainWake(st, 4000);
  brainRenderStats(data.stats);
  brainRenderLegend();
  if (empty) empty.style.display = st.nodes.size ? 'none' : 'flex';

  st.timer = setInterval(brainPoll, 1500);
  st.flashTimer = setInterval(() => {                       // apaga destellos y rota la cámara
    const now = Date.now();
    let changed = false;
    st.flash.forEach((t, k) => { if (now - t > 4200) { st.flash.delete(k); changed = true; } });
    if (changed) graph.refresh();
    if (st.orbit) {
      st.angle += Math.PI / 900;
      const d = 260;
      graph.cameraPosition({ x: d * Math.sin(st.angle), z: d * Math.cos(st.angle) });
    }
  }, 60);
}

async function brainPoll() {
  const st = brainState;
  if (!st) return;
  let ch;
  try { ch = await api('/api/brain/changes?since=' + st.seq); } catch (e) { return; }
  if (!brainState || brainState !== st) return;
  ch.nodes = ch.nodes || []; ch.edges = ch.edges || [];
  if (ch.nodes.length || ch.edges.length) {
    for (const n of ch.nodes) {
      const prev = st.nodes.get(n.id);
      if (prev) Object.assign(prev, n);
      else {
        const node = { ...n, degree: 0 };
        st.nodes.set(n.id, node);
        const linked = ch.edges.find(e => e.src === n.id || e.dst === n.id);
        const anchor = linked && st.nodes.get(linked.src === n.id ? linked.dst : linked.src);
        if (anchor && anchor.x !== undefined) { node.x = anchor.x + (Math.random() - .5) * 20; node.y = anchor.y + (Math.random() - .5) * 20; node.z = anchor.z + (Math.random() - .5) * 20; }
      }
      st.flash.set(n.id, Date.now());
    }
    for (const e of [...st.pending.splice(0), ...ch.edges]) {
      if (!st.nodes.has(e.src) || !st.nodes.has(e.dst)) { st.pending.push(e); continue; }   // el nodo llega en el siguiente poll
      const idx = st.links.findIndex(l => (l.source.id || l.source) === e.src && (l.target.id || l.target) === e.dst && l.rel === e.rel);
      if (idx >= 0) st.links[idx].weight = e.weight;
      else {
        const link = { source: e.src, target: e.dst, rel: e.rel, weight: e.weight };
        st.links.push(link);
        st.flash.set(brainKey(link), Date.now());
      }
    }
    st.seq = ch.seq;
    st.nodes.forEach(n => { n.degree = 0; });
    st.links.forEach(l => {
      const a = st.nodes.get(l.source.id || l.source), b = st.nodes.get(l.target.id || l.target);
      if (a) a.degree++; if (b) b.degree++;
    });
    try { st.graph.graphData(brainGraphData(st)); st.engineRunning = true; brainWake(st); }
    catch (err) { console.warn('brain: grafo inconsistente, reconstruyendo', err); startBrainView(); return; }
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
  const layerChip = st.mode === 'development'
    ? `<button type="button" class="brain-chip${st.hiddenLayers.has('base') ? ' off' : ''}" data-layer="base">` +
      `<i style="background:${brainDim('#89ceff')}"></i>Capa BASE (desarrollo)</button>` : '';
  el.innerHTML = layerChip + types.map(t =>
    `<button type="button" class="brain-chip${st.hidden.has(t) ? ' off' : ''}" data-type="${t}">` +
    `<i style="background:${BRAIN_COLORS[t]}"></i>${esc(BRAIN_LABELS[t])} <b>${counts[t] || 0}</b></button>`).join('');
  el.querySelectorAll('.brain-chip').forEach(b => b.addEventListener('click', () => {
    const t = b.dataset.type, layer = b.dataset.layer;
    if (layer) { if (st.hiddenLayers.has(layer)) st.hiddenLayers.delete(layer); else st.hiddenLayers.add(layer); }
    else if (st.hidden.has(t)) st.hidden.delete(t); else st.hidden.add(t);
    st.graph.nodeVisibility(st.graph.nodeVisibility()).linkVisibility(st.graph.linkVisibility());
    st.graph.refresh();
    brainWake(st);
    brainRenderLegend();
  }));
}

async function brainSelect(n) {
  const st = brainState, panel = $('#brain-detail');
  if (!st || !panel) return;
  const dist = 90;
  const r = 1 + dist / Math.hypot(n.x || 1, n.y || 1, n.z || 1);
  st.graph.cameraPosition({ x: (n.x || 0) * r, y: (n.y || 0) * r, z: (n.z || 0) * r }, n, 900);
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
    brainState.graph.refresh();
    brainWake(brainState);
  }, 150));
  if (orbit) orbit.addEventListener('click', () => {
    if (!brainState) return;
    brainState.orbit = !brainState.orbit;
    orbit.classList.toggle('on', brainState.orbit);
    brainWake(brainState);
  });
  if (reset) reset.addEventListener('click', () => brainState && brainState.graph.cameraPosition({ x: 0, y: 0, z: 260 }, { x: 0, y: 0, z: 0 }, 900));
}
