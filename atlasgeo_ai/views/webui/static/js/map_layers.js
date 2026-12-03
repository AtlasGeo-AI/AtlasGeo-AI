/* Panel de capas de un mapa Leaflet: encender/apagar, transparencia, orden, zoom, quitar y simbologia simple.
 *
 * Modulo autonomo (solo necesita Leaflet cargado). Cada capa vive en su propio "pane", asi el orden y la
 * transparencia funcionan igual para vectores y rasters. Todo queda en memoria del navegador: al quitar una
 * capa se libera.
 *
 *   const layers = AtlasLayers.create(map, caja, {
 *     onAoi: (geometria, nombre) => ...,              // boton AOI / "Usar como area" de los poligonos
 *     renderRaster: (fuente, simbologia) => Promise<datos>,   // vuelve a pedir el PNG con otra simbologia
 *   });
 *   layers.addVector(nombre, geojson, { label, fit });
 *   layers.addRaster(nombre, datos, fuente);          // datos = respuesta de /api/map/raster
 *   layers.addTiles(clave, nombre, url, bounds, leyenda, { onRemove, onShare, nativeScale });   // teselas (vista previa de GEE)
 *   layers.inspectables();   // rasters y teselas visibles (de arriba abajo), para el inspector
 *   layers.takeHits();       // poligonos/puntos tocados por el ultimo clic: [{ name, node() }]
 */
(function () {
  'use strict';
  const PANE_BASE = 300;           // por debajo de las capas del area (overlayPane = 400): el AOI siempre arriba
  const MAX_CATEGORIES = 12;       // valores distintos con color propio; el resto va como "otros"
  const CATEGORY_COLORS = ['#e41a1c', '#377eb8', '#4daf4a', '#984ea3', '#ff7f00', '#ffff33', '#a65628', '#f781bf',
                           '#66c2a5', '#fc8d62', '#8da0cb', '#e78ac3'];
  const OTHERS_COLOR = '#999999';
  const DEFAULT_COLORS = ['#a371f7', '#3fb950', '#f0883e', '#58a6ff', '#db61a2', '#d29922'];
  const POLYGONAL = ['Polygon', 'MultiPolygon'];
  const MAX_TILE_ZOOM = 19;
  const HIT_WINDOW_MS = 500;       // el clic en un vector llega justo antes que el del mapa
  const ZOOM0_M_PER_PX = 156543.03392;  // metros por pixel de una tesela a zoom 0 en el ecuador (Web Mercator)
  const PALETTE_CSS = {            // gradiente de la leyenda (mismos tramos que tools/raster_preview.py)
    gris: ['#000000', '#ffffff'],
    vegetacion: ['#a50026', '#f46d43', '#fee08b', '#a6d96a', '#1a9850', '#004529'],
    agua: ['#f7fbff', '#9ecae1', '#4292c6', '#08519c', '#08306b'],
    terreno: ['#1a9641', '#a6d96a', '#ffffbf', '#fdae61', '#8c510a', '#ffffff'],
    calor: ['#000004', '#51127c', '#b73779', '#fc8961', '#fcfdbf'],
    divergente: ['#2166ac', '#92c5de', '#f7f7f7', '#f4a582', '#b2182b'],
  };

  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const polygonsOf = geojson => (geojson.features || []).filter(f => POLYGONAL.includes((f.geometry || {}).type));
  const mergePolygons = feats => {                 // varios poligonos -> un MultiPolygon (el area es su conjunto)
    const parts = feats.flatMap(f => f.geometry.type === 'Polygon' ? [f.geometry.coordinates] : f.geometry.coordinates);
    return parts.length === 1 ? { type: 'Polygon', coordinates: parts[0] } : { type: 'MultiPolygon', coordinates: parts };
  };

  function create(map, box, opts) {
    opts = opts || {};
    const layers = [];               // [0] = la de arriba
    let seq = 0;
    let hits = [];

    const pane = id => {
      const name = 'ml-' + id;
      if (!map.getPane(name)) map.createPane(name);
      return name;
    };
    const applyPanes = () => layers.forEach((l, i) => {
      const el = map.getPane(l.pane);
      el.style.zIndex = String(PANE_BASE + layers.length - i);
      el.style.opacity = String(l.opacity);
      el.style.display = l.visible ? '' : 'none';
    });

    /* ---------- vectores ---------- */
    const categories = (geojson, field) => {
      const counts = {};
      (geojson.features || []).forEach(f => { const v = String((f.properties || {})[field]); counts[v] = (counts[v] || 0) + 1; });
      const top = Object.keys(counts).sort((a, b) => counts[b] - counts[a]).slice(0, MAX_CATEGORIES);
      const colors = {};
      top.sort().forEach((v, i) => { colors[v] = CATEGORY_COLORS[i % CATEGORY_COLORS.length]; });
      return { colors, others: Object.keys(counts).length > top.length };
    };
    const colorOf = (l, f) => {
      if (!l.style.field) return l.style.color;
      return l.cats.colors[String((f.properties || {})[l.style.field])] || OTHERS_COLOR;
    };
    const restyle = l => {
      l.cats = l.style.field ? categories(l.geojson, l.style.field) : { colors: {}, others: false };
      l.leaflet.setStyle(f => {
        const c = colorOf(l, f);
        return { color: c, weight: l.style.weight, fillColor: c, fillOpacity: l.style.fill };
      });
    };
    const popupFor = (l, f) => {
      const div = document.createElement('div');
      div.innerHTML = Object.entries(f.properties || {}).slice(0, 12)
        .map(([k, v]) => `<b>${esc(k)}</b>: ${esc(v)}`).join('<br>') || esc(l.name);
      if (opts.onAoi && POLYGONAL.includes((f.geometry || {}).type)) {
        const b = document.createElement('button');
        b.className = 'btn sm'; b.style.marginTop = '6px'; b.textContent = 'Usar como área';
        b.title = 'Lo guarda como área activa del workspace: el LLM la usa como AOI';
        b.addEventListener('click', () => { map.closePopup(); opts.onAoi(f.geometry, l.label); });
        div.append(document.createElement('br'), b);
      }
      return div;
    };
    const fields = geojson => {
      const first = (geojson.features || []).find(f => f.properties) || {};
      return Object.keys(first.properties || {});
    };

    function addVector(name, geojson, o) {
      o = o || {};
      remove(o.key || name);
      const id = ++seq;
      const l = { id, key: o.key || name, name, kind: 'vector', label: o.label || name, geojson, pane: pane(id),
                  opacity: 1, visible: true, open: false,
                  style: { color: DEFAULT_COLORS[(id - 1) % DEFAULT_COLORS.length], weight: 1.5, fill: 0.15, field: '' },
                  cats: { colors: {}, others: false } };
      l.leaflet = L.geoJSON(geojson, {
        pane: l.pane,
        pointToLayer: (f, ll) => L.circleMarker(ll, { radius: 4, pane: l.pane }),
        onEachFeature: (f, lyr) => {
          lyr.bindPopup(() => popupFor(l, f));
          lyr.on('click', () => hits.push({ t: Date.now(), name: l.label, node: () => popupFor(l, f) }));
        },
      }).addTo(map);
      restyle(l);
      layers.unshift(l);
      applyPanes(); paint();
      if (o.fit) zoomTo(l);
      return l;
    }

    /* ---------- rasters ---------- */
    function addRaster(name, data, source) {
      remove(name);
      const id = ++seq;
      const l = { id, key: name, name, kind: 'raster', label: name, source, pane: pane(id), opacity: 1, visible: true,
                  open: false, data };
      l.bounds = data.bounds;
      // className: al acercar, el navegador estira la imagen; ml-pixel mantiene cada pixel como un cuadro nitido
      l.leaflet = L.imageOverlay(data.image, data.bounds, { pane: l.pane, interactive: false, className: 'ml-pixel' }).addTo(map);
      layers.unshift(l);
      applyPanes(); paint();
      zoomTo(l);
      return l;
    }
    /* ---------- teselas (p. ej. vista previa de Earth Engine) ---------- */
    // Zoom cuyo pixel de tesela ya es igual o mas fino que el del producto: mas cerca no hay informacion nueva, solo
    // se amplian esas teselas (sin pedirle a Earth Engine que recalcule todo el analisis a un pixel de centimetros).
    function nativeZoom(scale, bounds) {
      if (!(scale > 0) || !bounds) return MAX_TILE_ZOOM;
      const lat = (bounds[0][0] + bounds[1][0]) / 2 * Math.PI / 180;
      const z = Math.ceil(Math.log2(ZOOM0_M_PER_PX * Math.cos(lat) / scale));
      return Math.max(0, Math.min(MAX_TILE_ZOOM, z));
    }

    function addTiles(key, name, url, bounds, legend, o) {
      o = o || {};
      remove(key);
      const id = ++seq;
      const l = { id, key, name, kind: 'tiles', label: name, pane: pane(id), opacity: 1, visible: true, open: false,
                  bounds, legend: legend || {}, onRemove: o.onRemove, onShare: o.onShare };
      l.leaflet = L.tileLayer(url, { pane: l.pane, maxZoom: MAX_TILE_ZOOM, maxNativeZoom: nativeZoom(o.nativeScale, bounds),
                                     className: 'ml-pixel', attribution: 'Google Earth Engine' }).addTo(map);
      layers.unshift(l);
      applyPanes(); paint();
      if (o.fit) zoomTo(l);
      return l;
    }

    async function rerender(l, sym) {
      if (!opts.renderRaster) return;
      const data = await opts.renderRaster(l.source, sym);
      if (!data) return;
      l.data = data;
      l.leaflet.setUrl(data.image);
      l.leaflet.setBounds(L.latLngBounds(data.bounds));
      l.bounds = data.bounds;
      paint();
    }

    /* ---------- comunes ---------- */
    function zoomTo(l) {
      try { map.fitBounds(l.bounds || l.leaflet.getBounds(), { padding: [20, 20] }); }
      catch (e) { /* capa sin extension */ }
    }
    function remove(key) {
      const i = layers.findIndex(l => l.key === key);
      if (i < 0) return;
      const [gone] = layers.splice(i, 1);
      map.removeLayer(gone.leaflet);                   // libera la memoria de la capa en el navegador
      if (gone.onRemove) gone.onRemove();
      applyPanes(); paint();
    }
    const move = (l, step) => {
      const i = layers.indexOf(l), j = i + step;
      if (j < 0 || j >= layers.length) return;
      [layers[i], layers[j]] = [layers[j], layers[i]];
      applyPanes(); paint();
    };

    const legendVector = l => !l.style.field ? '' :
      '<div class="ml-legend">' + Object.entries(l.cats.colors).map(([v, c]) =>
        `<span><i style="background:${c}"></i>${esc(v)}</span>`).join('') +
      (l.cats.others ? `<span><i style="background:${OTHERS_COLOR}"></i>otros</span>` : '') + '</div>';
    const styleVector = l => `
      <label>Color<input type="color" data-k="color" value="${l.style.color}"${l.style.field ? ' disabled' : ''}></label>
      <label>Grosor<input type="number" data-k="weight" min="0" max="10" step="0.5" value="${l.style.weight}"></label>
      <label>Relleno<input type="range" data-k="fill" min="0" max="1" step="0.05" value="${l.style.fill}"></label>
      <label>Colorear por<select data-k="field"><option value="">— un solo color —</option>` +
      fields(l.geojson).map(f => `<option${f === l.style.field ? ' selected' : ''}>${esc(f)}</option>`).join('') +
      `</select></label>${legendVector(l)}`;
    const styleRaster = l => {
      const d = l.data, n = d.band_count || 1, rgb = (d.bands || []).length === 3;
      const bandSel = (k, v) => `<select data-r="${k}">` +
        Array.from({ length: n }, (_, i) => `<option${i + 1 === v ? ' selected' : ''}>${i + 1}</option>`).join('') + '</select>';
      const stops = PALETTE_CSS[d.palette] || PALETTE_CSS.gris;
      return `
      <label>Tipo<select data-r="mode"><option value="1">Una banda</option>${n >= 3 ? `<option value="3"${rgb ? ' selected' : ''}>RGB</option>` : ''}</select></label>
      <div class="ml-bands">${rgb ? 'R ' + bandSel('b0', d.bands[0]) + ' G ' + bandSel('b1', d.bands[1]) + ' B ' + bandSel('b2', d.bands[2])
                                 : 'Banda ' + bandSel('b0', (d.bands || [1])[0])}</div>
      ${rgb ? '' : `<label>Paleta<select data-r="palette">${(d.palettes || Object.keys(PALETTE_CSS)).map(p =>
        `<option${p === d.palette ? ' selected' : ''}>${esc(p)}</option>`).join('')}</select></label>
      <div class="ml-ramp" style="background:linear-gradient(90deg,${stops.join(',')})"></div>`}
      <div class="ml-minmax"><input data-r="vmin" type="number" step="any" value="${d.vmin}" title="Mínimo">
        <input data-r="vmax" type="number" step="any" value="${d.vmax}" title="Máximo"></div>
      <div class="ml-acts"><button class="btn sm ghost" data-r="auto" title="Mínimo y máximo de los percentiles 2-98">Auto</button>
        <button class="btn sm" data-r="apply">Aplicar</button></div>`;
    };

    const styleTiles = l => {                         // leyenda de solo lectura (la simbologia la fijo GEE)
      const v = l.legend, bands = v.bands || [];
      const ramp = v.palette && v.palette.length
        ? `<div class="ml-ramp" style="background:linear-gradient(90deg,${v.palette.join(',')})"></div>` : '';
      const fmt = x => (typeof x === 'number' ? Number(x.toPrecision(4)) : '');
      return `<span class="gee-mpnote">${bands.length === 3 ? 'RGB ' : ''}${esc(bands.join(', '))}</span>${ramp}` +
        (v.min != null ? `<div class="ml-minmax"><span>${fmt(v.min)}</span><span style="margin-left:auto">${fmt(v.max)}</span></div>` : '') +
        '<span class="gee-mpnote">Vista previa de Earth Engine: caduca en unas horas.</span>';
    };

    function paint() {
      box.classList.toggle('hidden', !layers.length);
      box.innerHTML = layers.map((l, i) => `
        <div class="ml-row" data-id="${l.id}">
          <div class="ml-head">
            <input type="checkbox" data-a="vis"${l.visible ? ' checked' : ''} title="Mostrar u ocultar">
            <span class="ml-name" title="${esc(l.name)}">${esc(l.name.split(/[\\/]/).pop())}</span>
            <button class="ml-b" data-a="zoom" title="Acercar a la capa">⌖</button>
            <button class="ml-b" data-a="up" title="Subir"${i === 0 ? ' disabled' : ''}>▲</button>
            <button class="ml-b" data-a="down" title="Bajar"${i === layers.length - 1 ? ' disabled' : ''}>▼</button>
            <button class="ml-b${l.open ? ' on' : ''}" data-a="style" title="Simbología y transparencia">🎨</button>
            ${l.onShare ? '<button class="ml-b" data-a="share" title="Copiar enlace para compartir (temporal)">🔗</button>' : ''}
            ${l.kind === 'vector' && opts.onAoi && polygonsOf(l.geojson).length
              ? '<button class="ml-b" data-a="aoi" title="Usar sus polígonos como área activa (AOI del LLM)">AOI</button>' : ''}
            <button class="ml-b" data-a="rm" title="Quitar del mapa">✕</button>
          </div>
          ${l.open ? `<div class="ml-style">
            <label>Transparencia<input type="range" data-a="opacity" min="0" max="1" step="0.05" value="${l.opacity}"></label>
            ${l.kind === 'vector' ? styleVector(l) : l.kind === 'tiles' ? styleTiles(l) : styleRaster(l)}</div>` : ''}
        </div>`).join('');
      box.querySelectorAll('.ml-row').forEach(row => bind(row, layers.find(l => l.id === Number(row.dataset.id))));
    }

    function bind(row, l) {
      const on = (sel, ev, fn) => row.querySelectorAll(sel).forEach(el => el.addEventListener(ev, () => fn(el)));
      on('[data-a="vis"]', 'change', el => { l.visible = el.checked; applyPanes(); });
      on('[data-a="zoom"]', 'click', () => zoomTo(l));
      on('[data-a="up"]', 'click', () => move(l, -1));
      on('[data-a="down"]', 'click', () => move(l, 1));
      on('[data-a="style"]', 'click', () => { l.open = !l.open; paint(); });
      on('[data-a="rm"]', 'click', () => remove(l.key));
      on('[data-a="share"]', 'click', () => l.onShare());
      on('[data-a="aoi"]', 'click', () => opts.onAoi(mergePolygons(polygonsOf(l.geojson)), l.label));
      on('[data-a="opacity"]', 'input', el => { l.opacity = Number(el.value); applyPanes(); });
      if (l.kind === 'tiles') return;
      if (l.kind === 'vector') {
        on('[data-k]', 'change', el => {
          const k = el.dataset.k;
          l.style[k] = k === 'color' || k === 'field' ? el.value : Number(el.value);
          restyle(l);
          if (k === 'field') paint();
        });
        on('input[data-k="fill"]', 'input', el => { l.style.fill = Number(el.value); restyle(l); });
        return;
      }
      const val = k => (row.querySelector(`[data-r="${k}"]`) || {}).value;
      const sym = auto => {
        const mode = Number(val('mode') || 1);
        const bands = mode === 3 ? [val('b0'), val('b1'), val('b2')].map(Number) : [Number(val('b0') || 1)];
        return { bands, palette: val('palette') || l.data.palette, vmin: auto ? null : val('vmin'), vmax: auto ? null : val('vmax') };
      };
      on('[data-r="mode"]', 'change', el => {          // cambiar de tipo: bandas por defecto y min/max automaticos
        const rgb = el.value === '3';
        rerender(l, { bands: rgb ? [1, 2, 3] : [1], palette: l.data.palette || 'gris', vmin: null, vmax: null });
      });
      on('[data-r="palette"]', 'change', () => rerender(l, sym(false)));
      on('[data-r="auto"]', 'click', () => rerender(l, sym(true)));
      on('[data-r="apply"]', 'click', () => rerender(l, sym(false)));
    }

    const inspectables = () => layers.filter(l => l.visible && (l.kind === 'raster' || l.kind === 'tiles'))
      .map(l => ({ kind: l.kind, key: l.key, name: l.label, source: l.source }));
    const takeHits = () => {
      const now = Date.now(), out = hits.filter(h => now - h.t < HIT_WINDOW_MS);
      hits = [];
      return out;
    };

    return { addVector, addRaster, addTiles, remove, inspectables, takeHits, count: () => layers.length,
             has: key => layers.some(l => l.key === key) };
  }

  window.AtlasLayers = { create };
})();
