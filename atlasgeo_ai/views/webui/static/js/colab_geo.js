/* Lo espacial del cuaderno de Colab (lo que Colab web no hace): enviar una capa de una base registrada, un workspace
 * o la biblioteca global como variable; ver en un mapa las capas del kernel; abrirlas en QGIS o ArcGIS Pro; el
 * informe con linaje y guardar el cuaderno como herramienta reutilizable (PARAMS).
 *
 *   AtlasColabGeo.init(root, h, nb)
 *     h:  { api, post, toast, esc, modal, closeModal, load }
 *     nb: { act, cells: () => celdas a guardar, name: () => nombre del cuaderno, workspace: () => workspace elegido }
 */
(function () {
  'use strict';
  const DB_SOURCES = { spatial_db: 'Base local (SpatiaLite, GeoPackage, Geodatabase)', postgis: 'PostGIS o Supabase' };
  const FILE_SOURCES = { workspace: 'Archivo de un workspace', biblioteca: 'Biblioteca global' };
  const KIND_LABELS = { vector: 'capa', raster: 'raster', table: 'tabla' };
  // Donde registrar cada origen cuando aun no hay ninguno (vista de la WebUI).
  const EMPTY_HINTS = { spatial_db: 'Bases de datos › Bases de datos locales', postgis: 'Bases de datos › PostGIS o Supabase',
    workspace: 'Workspaces', biblioteca: 'Datos › Biblioteca global' };
  const PROGRAMS = { qgis: 'QGIS', arcgispro: 'ArcGIS Pro' };
  const MAP_HEIGHT_PX = 420;
  const VECTOR_STYLE = { color: '#58a6ff', weight: 2, fillOpacity: 0.2 };
  const POINT_RADIUS = 5;

  function init(root, h, nb) {
    const $m = s => document.querySelector('#modal-body ' + s);
    const opts = (items, labels) => items.map(v => `<option value="${h.esc(v)}">${h.esc(labels ? labels[v] : v)}</option>`).join('');
    const buttons = (no, yes) => '<div style="display:flex;gap:8px;justify-content:flex-end;margin-top:14px">' +
      `<button class="btn sm ghost" id="cbg-no">${no}</button>` + (yes ? `<button class="btn sm primary" id="cbg-yes">${yes}</button>` : '') + '</div>';
    const field = (label, inner) => `<label class="sub" style="display:block;margin-top:8px">${label}${inner}</label>`;
    const wsSelect = (id, list, blank) => `<select id="${id}" style="width:100%">${blank ? `<option value="">${blank}</option>` : ''}` +
      list.map(w => `<option ${w === nb.workspace() ? 'selected' : ''}>${h.esc(w)}</option>`).join('') + '</select>';
    const needWorkspace = () => { const ws = nb.workspace(); if (!ws) h.toast('Elige el workspace en el panel de la derecha', true); return ws; };

    /* ---------------- 1. enviar una capa a la maquina */
    async function askSendLayer() {
      let src;
      try { src = await h.api('/api/colab/layers/sources'); } catch (e) { h.toast(e.message, true); return; }
      const kinds = { ...DB_SOURCES, ...FILE_SOURCES };
      h.modal('<h3>Enviar datos a Colab</h3><p class="sub">Una capa llega como GeoDataFrame o raster; una tabla (CSV, Excel, Parquet o tabla sin geometría de una base), como DataFrame. Entra en una celda nueva, con su origen anotado para el informe.</p>' +
        field('Origen', `<select id="cbg-kind" style="width:100%">${opts(Object.keys(kinds), kinds)}</select>`) +
        field('Base, workspace o carpeta', '<select id="cbg-name" style="width:100%"></select>') +
        field('Tabla o archivo', '<select id="cbg-item" style="width:100%"></select>') +
        `<div id="cbg-where-row">${field('Filtro (solo viaja lo que cumple; recomendado en bases grandes)', '<input id="cbg-where" style="width:100%" placeholder="departamento = \'PASCO\'">')}</div>` +
        '<div id="cbg-table-row" class="hidden">' +
          `<div id="cbg-sheet-row">${field('Hoja del Excel', '<input id="cbg-sheet" style="width:100%" placeholder="(la primera)">')}</div>` +
          field('Columnas de coordenadas (opcional: la vuelven GeoDataFrame de puntos)',
            '<div style="display:flex;gap:6px"><input id="cbg-x" placeholder="X / longitud" style="flex:1"><input id="cbg-y" placeholder="Y / latitud" style="flex:1">' +
            '<input id="cbg-crs" placeholder="EPSG:4326" style="flex:1"></div>') + '</div>' +
        field('Reproyectar al UTM del workspace', wsSelect('cbg-ws', src.workspace, 'No reproyectar (CRS de origen)')) +
        field('Nombre de la variable', '<input id="cbg-var" style="width:100%" placeholder="(el de la tabla o archivo)">') +
        buttons('Cancelar', 'Enviar'));
      const kind = $m('#cbg-kind'), name = $m('#cbg-name'), item = $m('#cbg-item');
      const fillNames = () => {
        const list = src[kind.value] || [];
        name.innerHTML = list.length ? opts(list) : `<option value="">(nada registrado: agrégalo en ${h.esc(EMPTY_HINTS[kind.value] || '')})</option>`;
        $m('#cbg-where-row').classList.toggle('hidden', !(kind.value in DB_SOURCES));
        fillItems();
      };
      const fillItems = async () => {
        item.innerHTML = '<option value="">Cargando…</option>';
        if (!name.value) { item.innerHTML = ''; return; }
        try {
          if (kind.value in DB_SOURCES) {
            const d = await h.api(`/api/colab/layers/tables?source=${encodeURIComponent(kind.value)}&name=${encodeURIComponent(name.value)}`);
            item.innerHTML = (d.tables || []).map(l => `<option value="${h.esc(l.table)}" data-schema="${h.esc(l.schema || '')}" data-kind="${l.geometry ? 'vector' : 'db-table'}">` +
              `${h.esc(l.schema && l.schema !== 'public' ? l.schema + '.' + l.table : l.table)} · ${h.esc(l.geometry || 'tabla')}</option>`).join('');
          } else {
            const d = await h.api(`/api/colab/layers/files?scope=${encodeURIComponent(kind.value)}&name=${encodeURIComponent(name.value)}`);
            item.innerHTML = (d.files || []).map(f => `<option value="${h.esc(f.path)}" data-kind="${f.kind}">${h.esc(f.label)} · ${KIND_LABELS[f.kind] || f.kind}</option>`).join('');
          }
          if (!item.options.length) item.innerHTML = '<option value="">(sin datos)</option>';
        } catch (e) { item.innerHTML = `<option value="">${h.esc(e.message)}</option>`; }
        showTableOptions();
      };
      const showTableOptions = () => {
        const chosen = item.selectedOptions[0];
        $m('#cbg-table-row').classList.toggle('hidden', !chosen || chosen.dataset.kind !== 'table');
        $m('#cbg-sheet-row').classList.toggle('hidden', !/\.xlsx?$/i.test(item.value));
      };
      item.addEventListener('change', showTableOptions);
      kind.addEventListener('change', fillNames);
      name.addEventListener('change', fillItems);
      fillNames();
      $m('#cbg-no').addEventListener('click', h.closeModal);
      $m('#cbg-yes').addEventListener('click', async () => {
        if (!item.value) { h.toast('Elige la tabla o el archivo', true); return; }
        const db = kind.value in DB_SOURCES;
        const val = s => $m(s).value.trim();
        const body = { source: db ? kind.value : 'file', name: db ? name.value : '', table: db ? item.value : '',
          schema: db ? (item.selectedOptions[0].dataset.schema || 'public') : '',
          path: db ? '' : item.value, where: db ? val('#cbg-where') : '', workspace: $m('#cbg-ws').value,
          variable: val('#cbg-var'), sheet: val('#cbg-sheet'), x: val('#cbg-x'), y: val('#cbg-y'), crs: val('#cbg-crs') };
        if ((body.x || body.y) && !(body.x && body.y && body.crs)) { h.toast('Indica las dos columnas y su sistema de coordenadas', true); return; }
        h.closeModal();
        h.toast('Enviando los datos a Colab…');
        const d = await nb.act('/api/colab/layers/send', body);
        if (d) h.toast(d.status === 'ok' ? 'Datos listos en el kernel' : 'La celda terminó con error: revísala', d.status !== 'ok');
      });
    }

    /* ---------------- 2 y 3. capas del kernel: mapa y abrir en el SIG */
    async function showMap(target) {
      h.modal(`<h3>${h.esc(target.variable || target.path)}</h3><div id="cbg-map" style="height:${MAP_HEIGHT_PX}px;border-radius:8px"></div>` +
        '<p class="sub" id="cbg-map-info">Preparando la vista…</p>' + buttons('Cerrar'));
      $m('#cbg-no').addEventListener('click', h.closeModal);
      const { ok, d } = await h.post('/api/colab/layers/preview', target);
      const info = $m('#cbg-map-info');
      if (!info) return;
      if (!ok) { info.textContent = d.error || 'No se pudo preparar la vista'; return; }
      try {
        await h.load('/static/js/aoi_picker.js', 'AtlasAoi');
        const map = await window.AtlasAoi.baseMap($m('#cbg-map'));
        if (d.kind === 'raster') {
          const bounds = L.latLngBounds(d.bounds);
          L.imageOverlay('data:image/png;base64,' + d.png, bounds, { opacity: 0.85 }).addTo(map);
          map.fitBounds(bounds);
          info.textContent = `Raster ${d.size.join(' × ')} px · ${d.bands} banda(s) · ${d.crs} · vista rápida (sin reproyectar los píxeles)`;
        } else {
          const layer = L.geoJSON(d.geojson, { style: VECTOR_STYLE, pointToLayer: (_, ll) => L.circleMarker(ll, { ...VECTOR_STYLE, radius: POINT_RADIUS }),
            onEachFeature: (f, l) => l.bindPopup(Object.entries(f.properties || {}).map(([k, v]) => `<b>${h.esc(k)}</b>: ${h.esc(v)}`).join('<br>')) }).addTo(map);
          if (layer.getBounds().isValid()) map.fitBounds(layer.getBounds(), { maxZoom: 16 });
          info.textContent = `${d.features} entidades · ${d.crs}` + (d.shown < d.features ? ` · se muestran ${d.shown}` : '') + ' · geometrías simplificadas para la vista';
        }
        setTimeout(() => map.invalidateSize(), 50);
      } catch (e) { info.textContent = e.message; }
    }

    async function openInGis(target, program) {
      const ws = needWorkspace();
      if (!ws) return;
      h.toast(`Bajando al workspace y abriendo en ${PROGRAMS[program]}…`);
      const { ok, d } = await h.post('/api/colab/layers/open-gis', { ...target, program, workspace: ws });
      h.toast(ok ? `Abierta en ${d.program}: ${d.path}` : (d.error || 'No se pudo abrir') + (d.path ? ` (archivo: ${d.path})` : ''), !ok);
    }

    async function showLayers() {
      let d;
      try { d = await h.api('/api/colab/layers'); } catch (e) { h.toast(e.message, true); return; }
      const row = (label, meta, target) => `<div class="cb-file"><span title="${h.esc(label)}">${h.esc(label)} <small class="sub">${h.esc(meta)}</small></span>` +
        `<span><button class="btn sm" data-cbg='${h.esc(JSON.stringify(target))}' data-do="map">🗺</button>` +
        Object.entries(PROGRAMS).map(([k, v]) => `<button class="btn sm ghost" data-cbg='${h.esc(JSON.stringify(target))}' data-do="${k}">${v}</button>`).join('') + '</span></div>';
      const vars = (d.variables || []).map(v => row(v.name, `${v.kind === 'vector' ? v.features + ' entidades' : v.size.join('×')} · ${v.crs || 'sin CRS'}`, { variable: v.name }));
      const files = (d.files || []).map(f => row(f.path, f.kind, { path: f.path }));
      h.modal('<h3>Capas en Colab</h3>' +
        (vars.length ? '<h4>En el kernel</h4><div class="cb-files">' + vars.join('') + '</div>' : '') +
        (files.length ? '<h4>Archivos de la carpeta de trabajo</h4><div class="cb-files">' + files.join('') + '</div>' : '') +
        (!vars.length && !files.length ? '<p class="sub">No hay capas: crea un GeoDataFrame, abre un raster con rasterio o envía una capa con «＋ Capa».</p>'
          : `<p class="sub">QGIS y ArcGIS Pro: la capa baja antes a ${h.esc(nb.workspace() || '(elige un workspace)')}/outputs/colab.</p>`) +
        buttons('Cerrar'));
      $m('#cbg-no').addEventListener('click', h.closeModal);
      document.querySelectorAll('#modal-body [data-cbg]').forEach(b => b.addEventListener('click', () => {
        const target = JSON.parse(b.dataset.cbg);
        if (b.dataset.do === 'map') showMap(target); else openInGis(target, b.dataset.do);
      }));
    }

    /* ---------------- 5. informe */
    async function askReport() {
      let src;
      try { src = await h.api('/api/colab/layers/sources'); } catch (e) { h.toast(e.message, true); return; }
      h.modal('<h3>Informe del cuaderno</h3><p class="sub">Un HTML autónomo con el texto, los resultados y el linaje de los datos; se imprime a PDF desde el navegador.</p>' +
        field('Título', `<input id="cbg-title" style="width:100%" value="${h.esc(nb.name() || 'Informe')}">`) +
        field('Workspace (se guarda en outputs/colab/informes)', wsSelect('cbg-ws', src.workspace)) +
        '<label class="sub" style="display:block;margin-top:10px"><input type="checkbox" id="cbg-code" checked> Incluir el código</label>' +
        buttons('Cancelar', 'Generar'));
      $m('#cbg-no').addEventListener('click', h.closeModal);
      $m('#cbg-yes').addEventListener('click', async () => {
        const body = { cells: nb.cells(), title: $m('#cbg-title').value.trim(), workspace: $m('#cbg-ws').value, include_code: $m('#cbg-code').checked };
        h.closeModal();
        const d = await nb.act('/api/colab/report', body);
        if (d) h.toast('Informe: ' + d.path);
      });
    }

    /* ---------------- 4. herramienta reutilizable */
    async function askTool() {
      let saved;
      try { saved = (await h.api('/api/colab/scripts')).scripts || []; } catch (e) { h.toast(e.message, true); return; }
      h.modal('<h3>Herramientas de Colab</h3>' +
        '<h4>Guardar este cuaderno como herramienta</h4><p class="sub">Se guarda una copia del código de las celdas que funcionaron en tus tools de Colab (<code>~/.atlasgeo/tools/colab</code>): borrar el cuaderno no la quita. Lo que cambia entre corridas (rutas, fechas, umbrales) debe estar en <code>PARAMS = {...}</code>. La usan tú, el LLM y los workflows.</p>' +
        field('Nombre', '<input id="cbg-sid" style="width:100%" placeholder="clasificar_por_umbral">') +
        field('Qué hace (una frase)', '<input id="cbg-desc" style="width:100%">') +
        '<div style="display:flex;justify-content:flex-end;margin-top:8px"><button class="btn sm primary" id="cbg-save">Guardar</button></div>' +
        '<h4>Ejecutar una guardada</h4>' + (saved.length
          ? field('Herramienta', `<select id="cbg-run-id" style="width:100%">${saved.map(s => `<option value="${h.esc(s.script_id)}" title="${h.esc(s.description)}">${h.esc(s.script_id)} — ${h.esc(s.description)}</option>`).join('')}</select>`) +
            field('Valores que cambian (JSON, solo los de PARAMS)', '<textarea id="cbg-params" rows="3" style="width:100%" placeholder=\'{"umbral": 0.4}\'></textarea>') +
            '<div style="display:flex;justify-content:flex-end;gap:8px;margin-top:8px"><button class="btn sm ghost" id="cbg-remove" title="Archiva su código y la quita del cerebro">Quitar</button><button class="btn sm" id="cbg-run">Ejecutar</button></div>'
          : '<p class="sub">Aún no hay herramientas de Colab guardadas.</p>') + buttons('Cerrar'));
      $m('#cbg-no').addEventListener('click', h.closeModal);
      $m('#cbg-save').addEventListener('click', async () => {
        const d = await nb.act('/api/colab/scripts/save', { cells: nb.cells(), script_id: $m('#cbg-sid').value.trim(), description: $m('#cbg-desc').value.trim() });
        if (!d) return;
        if (d.saved || d.unchanged) { h.closeModal(); h.toast(`Herramienta ${d.saved ? 'guardada' : 'sin cambios'}: ${d.script_id} (${Object.keys(d.params || {}).join(', ')})`); }
        else h.toast(d.hint || 'No se guardó', true);
      });
      const run = $m('#cbg-run');
      if (run) run.addEventListener('click', async () => {
        let params = {};
        try { params = JSON.parse($m('#cbg-params').value.trim() || '{}'); } catch (e) { h.toast('Los valores deben ser JSON: ' + e.message, true); return; }
        const scriptId = $m('#cbg-run-id').value;
        if (await nb.act('/api/colab/scripts/run', { script_id: scriptId, params })) { h.closeModal(); h.toast('Ejecutando ' + scriptId); }
      });
      const remove = $m('#cbg-remove');
      if (remove) remove.addEventListener('click', async () => {
        const scriptId = $m('#cbg-run-id').value;
        if (!window.confirm(`¿Quitar la herramienta ${scriptId}? Su código queda archivado y su referencia sale del cerebro.`)) return;
        if (await nb.act('/api/colab/scripts/remove', { script_id: scriptId })) { h.toast('Herramienta quitada: ' + scriptId); askTool(); }
      });
    }

    root.querySelector('#colab-layer-send').addEventListener('click', askSendLayer);
    root.querySelector('#colab-layers').addEventListener('click', showLayers);
    root.querySelector('#colab-report').addEventListener('click', askReport);
    root.querySelector('#colab-tool').addEventListener('click', askTool);
  }

  window.AtlasColabGeo = { init };
})();
