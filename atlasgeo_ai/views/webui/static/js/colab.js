/* Pestaña Colab: Python en la maquina gratuita de Colab del usuario, con salidas como en Colab.
 *
 * Una sola maquina y un solo kernel por usuario, compartidos con el LLM y los workflows: la pestaña consulta
 * /api/colab/executions cada pocos segundos y dibuja cada ejecucion (de quien sea) como una celda con su codigo y
 * sus salidas. El HTML de una salida (mapas folium, tablas) se muestra en un iframe que el servidor aisla con CSP
 * sandbox: no ve la API ni el token de la WebUI.
 *
 *   AtlasColab.init(root, { api, post, toast, esc })        // pestaña Colab
 *   AtlasColab.initConfig(card, { api, post, toast, esc })  // tarjeta de Sistema > Configuracion
 */
(function () {
  'use strict';
  const POLL_MS = 2500;
  const POLL_RUNNING_MS = 800;
  const SOURCE_LABEL = { user: 'Tú', llm: 'LLM', workflow: 'Workflow' };
  let timer = null;

  function fmtClock(s) {
    const m = Math.floor(s / 60), r = Math.round(s % 60);
    return m ? `${m} min` : `${r} s`;
  }

  /* ------------------------------------------------------------ salidas */
  function renderOutput(execId, out, h) {
    const fileUrl = name => `/api/colab/executions/${encodeURIComponent(execId)}/files/${encodeURIComponent(name)}`;
    switch (out.kind) {
      case 'stream':
        return `<pre class="${out.name === 'stderr' ? 'stderr' : ''}">${h.esc(out.text)}</pre>`;
      case 'error':
        return `<pre class="err">${h.esc((out.traceback && out.traceback.length ? out.traceback.join('\n')
          : `${out.ename}: ${out.evalue}`))}</pre>`;
      case 'image':
        return `<img alt="figura" loading="lazy" src="${fileUrl(out.file)}">`;
      case 'html':
        return `<iframe sandbox="allow-scripts allow-popups" loading="lazy" src="${fileUrl(out.file)}"></iframe>`;
      default:
        return `<pre>${h.esc(out.text || '')}</pre>`;
    }
  }

  function renderCell(rec, h) {
    const when = rec.started_at ? new Date(rec.started_at * 1000).toLocaleTimeString() : '';
    const dur = rec.ended_at && rec.started_at ? ` · ${(rec.ended_at - rec.started_at).toFixed(1)} s` : '';
    const state = rec.status === 'running' ? 'ejecutando…' : rec.status === 'ok' ? 'listo'
      : rec.status === 'error' ? 'error' : 'falló';
    const outs = (rec.outputs || []).map(o => renderOutput(rec.id, o, h)).join('');
    const extra = [rec.notice, rec.message].filter(Boolean).map(t => `<pre class="stderr">${h.esc(t)}</pre>`).join('');
    return `<div class="cb-head"><span class="cb-src ${h.esc(rec.source)}">${h.esc(SOURCE_LABEL[rec.source] || rec.source)}</span>` +
      `<span>${h.esc(when)}${h.esc(dur)}</span><span class="sp"></span><span>${h.esc(state)}</span>` +
      `<button class="btn sm ghost" data-cb-reuse title="Copiar el código al editor">↥</button></div>` +
      `<details><summary class="sub">código</summary><pre class="cb-code">${h.esc(rec.code || '')}</pre></details>` +
      `<div class="cb-out">${outs}${extra}</div>`;
  }

  /* ------------------------------------------------------------ pestaña */
  function init(root, h) {
    stop();
    const q = s => root.querySelector(s);
    const cells = q('#colab-cells');
    const editor = q('#colab-code');
    const seen = new Map();                   // id -> firma del ultimo dibujo (no repinta iframes que no cambiaron)
    let hiddenBefore = 0;                     // «Limpiar vista»: oculta lo anterior a este instante
    let connected = false;

    if (window.AtlasCode) { try { window.AtlasCode.attach(editor, { lang: 'py' }); } catch (e) { /* textarea simple */ } }
    editor.addEventListener('keydown', e => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); run(); } });

    async function act(url, body, okMsg) {
      const { ok, d } = await h.post(url, body || {});
      if (!ok) { h.toast(d.error || 'No se pudo completar', true); return null; }
      if (okMsg) h.toast(okMsg);
      return d;
    }

    function paintStatus(st) {
      const chip = q('#colab-chip'), txt = q('#colab-chip-text'), s = st.session || {};
      connected = !!s.connected;
      chip.className = 'cb-chip' + (connected ? ((s.running || []).length ? ' busy' : ' on') : '');
      txt.textContent = !st.logged_in ? 'Sin sesión de Google'
        : connected ? `${s.accelerator} conectada${(s.running || []).length ? ' · ejecutando' : ''}` : 'Sin máquina';
      q('#colab-idle-info').textContent = connected ? `se apaga en ${fmtClock(s.shutdown_in_s)} sin uso` : '';
      q('#colab-connect').disabled = !st.logged_in || connected;
      q('#colab-stop').disabled = !connected;
      const prob = q('#colab-problem');
      prob.classList.toggle('hidden', !!st.logged_in && !!st.project);
      prob.textContent = st.next_step || '';
      const ws = q('#colab-ws'), keep = ws.value;
      ws.innerHTML = '<option value="">Elige un workspace</option>' +
        (st.workspaces || []).map(n => `<option value="${h.esc(n)}">${h.esc(n)}</option>`).join('');
      ws.value = (st.workspaces || []).includes(keep) ? keep : '';
    }

    async function loadMachines() {
      try {
        const d = await h.api('/api/colab/machines');
        const sel = q('#colab-acc'), keep = sel.value || 'CPU';
        sel.innerHTML = (d.eligible || ['CPU']).map(a => `<option value="${h.esc(a)}">${h.esc(a)}</option>`).join('');
        sel.value = (d.eligible || []).includes(keep) ? keep : 'CPU';
      } catch (e) { /* sin sesion o sin API: queda CPU; el problema lo explica el estado */ }
    }

    async function refreshStatus() {
      try { paintStatus(await h.api('/api/colab/status')); } catch (e) { q('#colab-chip-text').textContent = e.message; }
    }

    async function refreshCells() {
      let d;
      try { d = await h.api('/api/colab/executions?limit=40'); } catch (e) { return false; }
      const recs = (d.executions || []).filter(r => (r.started_at || 0) >= hiddenBefore).reverse();
      if (!recs.length) {
        cells.innerHTML = '<div class="empty">Aquí salen las ejecuciones: las tuyas, las del LLM y las de los workflows.</div>';
        seen.clear();
        return false;
      }
      cells.querySelector('.empty')?.remove();
      for (const rec of recs) {
        const sig = `${rec.status}:${(rec.outputs || []).length}:${rec.ended_at || ''}:${JSON.stringify((rec.outputs || []).slice(-1))}`;
        let el = cells.querySelector(`[data-exec="${CSS.escape(rec.id)}"]`);
        if (!el) {
          el = document.createElement('div');
          el.dataset.exec = rec.id;
          cells.appendChild(el);
        }
        if (seen.get(rec.id) !== sig) {
          const open = el.querySelector('details')?.open;
          el.className = `cb-cell ${rec.status}`;
          el.innerHTML = renderCell(rec, h);
          if (open) el.querySelector('details').open = true;
          el.querySelector('[data-cb-reuse]').addEventListener('click', () => { editor.value = rec.code || ''; editor.focus(); });
          seen.set(rec.id, sig);
        }
      }
      return recs.some(r => r.status === 'running');
    }

    async function loadFiles() {
      const box = q('#colab-files');
      if (!connected) { box.innerHTML = '<div class="empty">Conecta una máquina.</div>'; return; }
      try {
        const d = await h.api('/api/colab/files');
        const items = d.items || [];
        box.innerHTML = items.length ? items.map(f => `<div class="cb-file"><span title="${h.esc(f.path || f.name)}">` +
          `${f.type === 'directory' ? '📁 ' : ''}${h.esc(f.name)}</span>` +
          (f.type === 'directory' ? '' : `<button class="btn sm ghost" data-cb-get="${h.esc(f.name)}" title="Bajar al workspace elegido">⬇</button>`) +
          '</div>').join('') : '<div class="empty">Carpeta vacía.</div>';
        box.querySelectorAll('[data-cb-get]').forEach(b => b.addEventListener('click', async () => {
          const ws = q('#colab-ws').value;
          if (!ws) { h.toast('Elige el workspace de destino', true); return; }
          const r = await act('/api/colab/download', { remote: b.dataset.cbGet, workspace: ws });
          if (r) h.toast('Guardado en ' + r.path);
        }));
      } catch (e) { box.innerHTML = `<div class="empty">${h.esc(e.message)}</div>`; }
    }

    async function run() {
      const code = editor.value;
      if (!code.trim()) { h.toast('Escribe código para ejecutar', true); return; }
      const d = await act('/api/colab/run', { code });
      if (d) schedule(POLL_RUNNING_MS);
    }

    async function tick() {
      timer = null;
      if (!document.body.contains(root)) return;           // se cambio de pestaña: deja de consultar
      await refreshStatus();
      const running = await refreshCells();
      schedule(running ? POLL_RUNNING_MS : POLL_MS);
    }

    function schedule(ms) {
      clearTimeout(timer);
      timer = setTimeout(tick, ms);
    }

    q('#colab-run').addEventListener('click', run);
    q('#colab-connect').addEventListener('click', async () => {
      q('#colab-chip-text').textContent = 'Encendiendo la máquina (hasta un minuto)…';
      q('#colab-connect').disabled = true;
      if (await act('/api/colab/connect', { accelerator: q('#colab-acc').value }, 'Máquina conectada')) await loadFiles();
      await refreshStatus();
    });
    q('#colab-stop').addEventListener('click', async () => {
      if (await act('/api/colab/stop', {}, 'Máquina detenida')) { await refreshStatus(); await loadFiles(); }
    });
    q('#colab-interrupt').addEventListener('click', () => act('/api/colab/interrupt', {}, 'Interrumpido'));
    q('#colab-restart').addEventListener('click', async () => {
      if (await act('/api/colab/restart', {}, 'Kernel reiniciado: las variables se borraron')) await refreshStatus();
    });
    q('#colab-clear-view').addEventListener('click', () => {
      hiddenBefore = Date.now() / 1000;
      seen.clear();
      cells.innerHTML = '';
      refreshCells();
    });
    q('#colab-files-refresh').addEventListener('click', loadFiles);

    /* Cuadernos: las ejecuciones visibles, en el orden en que se ven, son las celdas. */
    const visibleIds = () => [...cells.querySelectorAll('[data-exec]')]
      .filter(el => !el.classList.contains('running') && !el.classList.contains('failed')).map(el => el.dataset.exec);
    const nbName = () => q('#colab-nb-name').value.trim() || 'colab';
    q('#colab-nb-save').addEventListener('click', async () => {
      const ws = q('#colab-ws').value, ids = visibleIds();
      if (!ws) { h.toast('Elige el workspace donde guardarlo', true); return; }
      if (!ids.length) { h.toast('No hay ejecuciones terminadas para guardar', true); return; }
      const r = await act('/api/colab/notebook/save', { ids, name: nbName(), workspace: ws });
      if (r) h.toast('Cuaderno guardado: ' + r.path);
    });
    q('#colab-nb-drive').addEventListener('click', async () => {
      const ids = visibleIds();
      if (!ids.length) { h.toast('No hay ejecuciones terminadas para llevar a Colab', true); return; }
      const win = window.open('', '_blank');               // se abre ya: tras la espera el navegador la bloquearia
      if (win) win.opener = null;
      const r = await act('/api/colab/notebook/drive', { ids, name: nbName() }, 'Cuaderno subido a tu Drive');
      if (r && win) win.location.href = r.url;
      else if (win) win.close();
    });
    q('#colab-nb-open').addEventListener('change', async e => {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      const fd = new FormData();
      fd.append('file', file);
      const r = await fetch('/api/colab/notebook/open', { method: 'POST', body: fd });
      const d = await r.json().catch(() => ({}));
      e.target.value = '';
      if (!r.ok) { h.toast(d.error || 'No se pudo leer el cuaderno', true); return; }
      editor.value = (d.cells || []).join('\n\n# %%\n');
      h.toast(`${(d.cells || []).length} celdas en el editor`);
    });
    q('#colab-upload').addEventListener('change', async e => {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      const fd = new FormData();
      fd.append('file', file);
      h.toast('Subiendo ' + file.name + '…');
      const r = await fetch('/api/colab/upload', { method: 'POST', body: fd });
      const d = await r.json().catch(() => ({}));
      e.target.value = '';
      if (!r.ok) { h.toast(d.error || 'No se pudo subir', true); return; }
      h.toast('Subido: ' + d.remote);
      loadFiles();
    });

    (async () => {
      await refreshStatus();
      await loadMachines();
      await refreshCells();
      await loadFiles();
      schedule(POLL_MS);
    })();
  }

  function stop() { clearTimeout(timer); timer = null; }

  /* ------------------------------------------------------------ configuracion */
  function initConfig(card, h) {
    const q = s => card.querySelector(s);
    async function act(url, body, okMsg) {
      const { ok, d } = await h.post(url, body || {});
      if (!ok) { h.toast(d.error || 'No se pudo completar', true); return null; }
      if (okMsg) h.toast(okMsg);
      return d;
    }
    async function refresh() {
      let st;
      try { st = await h.api('/api/colab/status'); } catch (e) { q('#colab-cfg-status').textContent = e.message; return null; }
      q('#colab-cfg-status').textContent = st.logged_in
        ? `Sesión iniciada${st.account ? ' como ' + st.account : ''} · proyecto ${st.project || '(falta)'}`
        : st.login_pending ? 'Esperando que termines de iniciar sesión en la ventana de Google…' : st.next_step;
      q('#colab-login').disabled = st.logged_in;
      q('#colab-logout').disabled = !st.logged_in;
      q('#colab-enable-api').disabled = !st.logged_in;
      const cfg = st.settings || {};
      if (document.activeElement !== q('#colab-project')) q('#colab-project').value = cfg.quota_project || '';
      q('#colab-idle').value = cfg.idle_minutes;
      q('#colab-llm-acc').checked = !!cfg.llm_accelerators;
      return st;
    }
    async function checkApis() {
      try {
        const d = await h.api('/api/colab/services');
        q('#colab-api-status').textContent = Object.entries(d.services || {})
          .map(([k, v]) => `${k.split('.')[0]}: ${v === 'ENABLED' ? 'habilitada' : 'sin habilitar'}`).join(' · ');
      } catch (e) { q('#colab-api-status').textContent = e.message; }
    }
    async function waitLogin() {
      for (let i = 0; i < 120; i++) {                       // hasta ~6 min, lo que tarda alguien en elegir su cuenta
        await new Promise(r => setTimeout(r, 3000));
        if (!document.body.contains(card)) return;
        const st = await refresh();
        if (st && st.logged_in) { h.toast('Sesión de Colab iniciada'); checkApis(); return; }
      }
    }
    const login = async force => { if (await act('/api/colab/login', { force }, 'Se abrió la página de Google en tu navegador')) waitLogin(); };
    q('#colab-login').addEventListener('click', () => login(false));
    q('#colab-relogin').addEventListener('click', () => login(true));
    q('#colab-logout').addEventListener('click', async () => { if (await act('/api/colab/logout', {}, 'Sesión cerrada')) refresh(); });
    q('#colab-project-save').addEventListener('click', async () => {
      if (await act('/api/colab/config', { quota_project: q('#colab-project').value.trim() }, 'Proyecto guardado')) { refresh(); checkApis(); }
    });
    q('#colab-enable-api').addEventListener('click', async () => {
      q('#colab-api-status').textContent = 'Habilitando…';
      if (await act('/api/colab/enable-api', {}, 'APIs habilitadas')) checkApis();
    });
    q('#colab-machine-save').addEventListener('click', () => act('/api/colab/config', {
      idle_minutes: Number(q('#colab-idle').value), llm_accelerators: q('#colab-llm-acc').checked,
    }, 'Ajustes guardados'));
    refresh().then(st => { if (st && st.logged_in) checkApis(); });
  }

  window.AtlasColab = { init, initConfig, stop };
})();
