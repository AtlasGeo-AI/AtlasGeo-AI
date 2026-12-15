/* Selector de area de interes (AOI) sobre un mapa Leaflet.
 *
 * Modulo autonomo (sin dependencias de GEE ni de AtlasGeo): dibuja rectangulos/poligonos y muestra
 * una geometria externa (archivo cargado). Solo habla en GeoJSON WGS84, asi que se puede copiar tal cual.
 *
 *   const aoi = await AtlasAoi.create(elemento, { onChange: geom => ... });
 *   aoi.setReference(geojson)   // muestra un archivo cargado (no editable) y encuadra
 *   aoi.setRectangle([w, s, e, n])
 *   aoi.clear(); aoi.getGeometry();   // geometria dibujada o null
 *   aoi.setEnabled(false)            // oculta la barra de dibujo
 *   aoi.showAsset(datos, nombre)     // capa de un asset de GEE; con opts.onAssetArea sus poligonos ofrecen
 *                                    // "Usar como area" (onAssetArea(geometria, nombre))
 *
 * Carga Leaflet y leaflet-draw (vendorizados) solo al crear el primer mapa.
 */
(function () {
  'use strict';
  const BASE = '/static/js/vendor/';
  const POLYGONS = ['Polygon', 'MultiPolygon'];
  const MAX_PROPS = 12;                                // atributos que muestra la ventana de un poligono
  const escHtml = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);

  function loadCss(href) {
    return new Promise(resolve => {
      const l = document.createElement('link');
      l.rel = 'stylesheet'; l.href = href; l.onload = l.onerror = () => resolve();
      document.head.appendChild(l);
    });
  }
  function loadJs(src) {
    return new Promise((resolve, reject) => {
      const s = document.createElement('script');
      s.src = src; s.onload = () => resolve();
      s.onerror = () => reject(new Error('No se pudo cargar ' + src));
      document.head.appendChild(s);
    });
  }
  let _leaflet = null, _draw = null;
  function leaflet() {
    if (!_leaflet) {
      _leaflet = (async () => {
        if (!window.L) { await loadCss(BASE + 'leaflet.css'); await loadJs(BASE + 'leaflet.js'); }
      })().catch(e => { _leaflet = null; throw e; });
    }
    return _leaflet;
  }
  function deps() {
    if (!_draw) {
      _draw = (async () => {
        await leaflet();
        if (!(L.Control && L.Control.Draw)) { await loadCss(BASE + 'leaflet.draw.css'); await loadJs(BASE + 'leaflet.draw.js'); }
      })().catch(e => { _draw = null; throw e; });
    }
    return _draw;
  }

  /* Mapa con el callejero de fondo (sin herramientas de dibujo): lo usan create() y otras vistas (Colab). */
  async function baseMap(el) {
    await leaflet();
    const map = L.map(el, { center: [0, 0], zoom: 2 });   // vista mundial: cada vista centra luego en su AOI
    // La WebUI envía `Referrer-Policy: no-referrer`; OpenStreetMap exige un Referer en su política de uso y
    // responde «Access blocked 403» sin él. Las teselas piden SOLO el origen (http://127.0.0.1:puerto/), nada de rutas.
    const REF = 'strict-origin-when-cross-origin';
    const osm = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',
      { maxZoom: 19, attribution: '© OpenStreetMap', referrerPolicy: REF }).addTo(map);
    // Si el servidor de OSM rechaza igualmente (IP bloqueada, red corporativa...), cambia solo a Esri (sin clave).
    let tileErrors = 0, fellBack = false;
    osm.on('tileload', () => { tileErrors = 0; });
    osm.on('tileerror', () => {
      if (fellBack || ++tileErrors < 4) return;
      fellBack = true;
      map.removeLayer(osm);
      L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}', {
        maxZoom: 19, referrerPolicy: REF, attribution: 'Tiles © Esri',
      }).addTo(map);
    });
    return map;
  }

  async function create(el, opts) {
    opts = opts || {};
    await deps();
    const map = await baseMap(el);
    const drawn = new L.FeatureGroup().addTo(map);
    const ref = new L.FeatureGroup().addTo(map);
    const overlay = new L.FeatureGroup().addTo(map);      // assets de GEE: no los tocan clear() ni el dibujo
    const style = { color: '#58a6ff', weight: 2, fillOpacity: 0.15 };

    const drawControl = new L.Control.Draw({
      position: 'topleft',
      draw: { polygon: { shapeOptions: style, allowIntersection: false }, rectangle: { shapeOptions: style },
              polyline: false, circle: false, marker: false, circlemarker: false },
      edit: { featureGroup: drawn },
    });
    map.addControl(drawControl);

    const geometry = () => {
      const layers = drawn.getLayers();
      if (!layers.length) return null;
      return layers[0].toGeoJSON().geometry;
    };
    const emit = () => { if (opts.onChange) opts.onChange(geometry()); };

    let enabled = true;
    map.on(L.Draw.Event.CREATED, e => {
      if (!enabled) return;
      drawn.clearLayers(); ref.clearLayers();           // una sola area a la vez
      drawn.addLayer(e.layer); emit();
    });
    map.on(L.Draw.Event.EDITED, emit);
    map.on(L.Draw.Event.DELETED, emit);

    // Ventana de un elemento del asset: sus atributos y, si es un poligono, "Usar como area".
    const assetPopup = (f, name) => {
      const div = document.createElement('div');
      div.innerHTML = Object.entries(f.properties || {}).slice(0, MAX_PROPS)
        .map(([k, v]) => `<b>${escHtml(k)}</b>: ${escHtml(v)}`).join('<br>') || escHtml(name || 'Asset');
      if (opts.onAssetArea && POLYGONS.includes((f.geometry || {}).type)) {
        const b = document.createElement('button');
        b.className = 'btn sm'; b.style.marginTop = '6px'; b.textContent = 'Usar como área';
        b.title = 'Lo guarda como área activa del workspace: el LLM la usa como AOI';
        b.addEventListener('click', () => { map.closePopup(); opts.onAssetArea(f.geometry, name || 'asset'); });
        div.append(document.createElement('br'), b);
      }
      return div;
    };

    const api = {
      map,
      getGeometry: geometry,
      clear() { drawn.clearLayers(); ref.clearLayers(); emit(); },
      setReference(geojson) {                            // archivo cargado: se ve, no se edita
        drawn.clearLayers(); ref.clearLayers();
        if (!geojson) return;
        const g = L.geoJSON(geojson, { style: { color: '#f0883e', weight: 2, fillOpacity: 0.15 } }).addTo(ref);
        try { map.fitBounds(g.getBounds(), { padding: [20, 20] }); } catch (e) { /* vacio */ }
      },
      showAsset(d, name) {                               // capa de un asset de GEE: se ve, no se edita
        overlay.clearLayers();
        if (d.kind === 'vector') {
          L.geoJSON(d.geojson, { style: { color: '#d29922', weight: 2, fillOpacity: 0.2 },
                                 pointToLayer: (f, ll) => L.circleMarker(ll, { radius: 5, color: '#d29922' }),
                                 onEachFeature: (f, lyr) => lyr.bindPopup(() => assetPopup(f, name)) }).addTo(overlay);
        } else if (d.kind === 'raster') {
          L.tileLayer(d.tile_url, { maxZoom: 19, attribution: 'Google Earth Engine' }).addTo(overlay);
        }
        const b = d.bbox;
        if (b && b.length === 4 && b.every(isFinite)) map.fitBounds([[b[1], b[0]], [b[3], b[2]]], { padding: [20, 20] });
      },
      clearAsset() { overlay.clearLayers(); },
      setRectangle(b) {                                  // [oeste, sur, este, norte]
        drawn.clearLayers(); ref.clearLayers();
        if (!b || b.length !== 4 || b.some(v => !isFinite(v))) return;
        const r = L.rectangle([[b[1], b[0]], [b[3], b[2]]], style);
        drawn.addLayer(r);
        map.fitBounds(r.getBounds(), { padding: [20, 20] });
      },
      setEnabled(on) {                                   // sin destino donde guardar no se dibuja
        enabled = !!on;
        const box = drawControl._container;
        if (box) box.style.display = enabled ? '' : 'none';
        if (!enabled) {
          try { drawControl._toolbars.draw.disable(); } catch (e) { /* sin herramienta activa */ }
        }
      },
      resize() { map.invalidateSize(); },
      destroy() { map.remove(); },
    };
    setTimeout(() => map.invalidateSize(), 150);
    return api;
  }

  window.AtlasAoi = { create, baseMap };
})();
