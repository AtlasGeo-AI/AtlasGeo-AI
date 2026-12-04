/* Pestaña Colab: un cuaderno como el de Colab sobre la maquina gratuita de Colab del usuario.
 *
 * Cada celda tiene su codigo, su boton ▶ (■ mientras corre: interrumpe) y sus salidas. Una sola maquina y un solo
 * kernel por usuario, compartidos con el LLM y los workflows: la pestaña consulta /api/colab/executions cada pocos
 * segundos; lo que ejecuta otro (el LLM, un workflow, la CLI) entra al cuaderno como una celda nueva con su etiqueta.
 * El cuaderno (celdas y la ultima ejecucion de cada una) se guarda en el navegador. El HTML de una salida (mapas,
 * tablas) va en un iframe que el servidor aisla con CSP sandbox: no ve la API ni el token de la WebUI.
 *
 *   AtlasColab.init(root, { api, post, toast, esc })        // pestaña Colab
 *   AtlasColab.initConfig(card, { api, post, toast, esc })  // tarjeta de Sistema > Configuracion
 */
(function () {
  'use strict';
  const POLL_MS = 2500;
  const POLL_RUNNING_MS = 800;
  const EXECUTIONS_PAGE = 60;               // ejecuciones que trae cada consulta del historial
  const LOGIN_POLL_MS = 3000;
  const LOGIN_POLL_TRIES = 120;             // ~6 min, lo que tarda alguien en elegir su cuenta en Google
  const STORE_KEY = 'colab-notebook';
  const SEEN_MAX = 500;                     // ejecuciones que el cuaderno recuerda (para no volver a agregarlas)
  const LINE_PX = 19;                       // alto de linea del editor (.cb-ed)
  const EDITOR_PAD_PX = 18;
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

  function renderOutputs(rec, h) {
    const outs = (rec.outputs || []).map(o => renderOutput(rec.id, o, h)).join('');
    return outs + [rec.notice, rec.message].filter(Boolean).map(t => `<pre class="stderr">${h.esc(t)}</pre>`).join('');
  }

  /* ------------------------------------------------------------ llamadas a la API */
  /* POST con aviso: devuelve la respuesta o null (el error ya se mostro). */
  function actions(h) {
    return async function act(url, body, okMsg) {
      const { ok, d } = await h.post(url, body || {});
      if (!ok) { h.toast(d.error || 'No se pudo completar', true); return null; }
      if (okMsg) h.toast(okMsg);
      return d;
    };
  }

  /* Sube el archivo elegido en un <input type=file> y lo vacia. Devuelve la respuesta o null (error ya mostrado). */
  async function sendFile(input, url, h, failMsg) {
    const file = input.files && input.files[0];
    if (!file) return null;
    const fd = new FormData();
    fd.append('file', file);
    const r = await fetch(url, { method: 'POST', body: fd });
    const d = await r.json().catch(() => ({}));
    input.value = '';
    if (!r.ok) { h.toast(d.error || failMsg, true); return null; }
    return d;
  }

  /* ------------------------------------------------------------ cuaderno guardado en el navegador */
  function loadNotebook() {
    try {
      const nb = JSON.parse(localStorage.getItem(STORE_KEY) || 'null');
      if (nb && Array.isArray(nb.cells)) {
        if (!Array.isArray(nb.seen)) {
          // cuaderno anterior a la lista de ejecuciones vistas: solo entra lo que otro ejecute desde ahora
          nb.seen = nb.cells.map(c => c.exec).filter(Boolean);
          nb.since = Date.now() / 1000;
        }
        return nb;
      }
    } catch (e) { /* cuaderno ilegible: se empieza uno nuevo */ }
    return { since: Date.now() / 1000, count: 0, cells: [], seen: [] };
  }

  function saveNotebook(nb) {
    const cells = nb.cells.map(({ pending, ...cell }) => cell);
    try { localStorage.setItem(STORE_KEY, JSON.stringify({ ...nb, cells })); } catch (e) { /* sin almacenamiento: dura la sesion */ }
  }

  const newCellId = () => 'c' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);

  /* ------------------------------------------------------------ pestaña */
  function init(root, h) {
    stop();
    const q = s => root.querySelector(s);
    const nbEl = q('#colab-nb');
    const nb = loadNotebook();
    const views = new Map();                  // id de celda -> { el, editor, sig }
    let records = new Map();                  // id de ejecucion -> registro
    let connected = false;
    const seen = new Set(nb.seen);            // toda ejecucion que ya esta (o estuvo) en una celda de este cuaderno

    function markSeen(id) {
      seen.add(id);
      nb.seen = [...seen].slice(-SEEN_MAX);
    }

    const act = actions(h);

    /* ---------------- celdas */
    function fitEditor(view) {
      const lines = Math.max(1, view.editor.value.split('\n').length);
      view.el.querySelector('.ce, .cb-ed').style.height = (lines * LINE_PX + EDITOR_PAD_PX) + 'px';
    }

    function cellView(cell) {
      let view = views.get(cell.id);
      if (view) return view;
      const el = document.createElement('div');
      el.className = 'cb-cell';
      el.dataset.cell = cell.id;
      el.innerHTML = '<div class="cb-gut"><button class="cb-play" title="Ejecutar celda (Ctrl+Enter; Shift+Enter pasa a la siguiente)">▶</button>' +
        '<span class="cb-n"></span></div><div><div class="cb-tools"><span class="cb-meta"></span><span class="sp"></span>' +
        '<button data-act="up" title="Subir">↑</button><button data-act="down" title="Bajar">↓</button>' +
        '<button data-act="add" title="Celda nueva debajo">＋</button><button data-act="del" title="Borrar celda">🗑</button></div>' +
        '<textarea class="cb-ed" spellcheck="false" placeholder="Python en tu máquina de Colab"></textarea><div class="cb-out"></div></div>';
      const editor = el.querySelector('textarea');
      editor.value = cell.code || '';
      view = { el, editor, sig: '' };
      views.set(cell.id, view);
      if (window.AtlasCode) { try { window.AtlasCode.attach(editor, { lang: 'py' }); } catch (e) { /* textarea simple */ } }
      editor.addEventListener('input', () => { cell.code = editor.value; fitEditor(view); saveNotebook(nb); });
      editor.addEventListener('keydown', e => {
        if (e.key !== 'Enter' || !(e.ctrlKey || e.metaKey || e.shiftKey)) return;
        e.preventDefault();
        runCell(cell);
        if (e.shiftKey) focusNext(cell);
      });
      el.querySelector('.cb-play').addEventListener('click', () => (isRunning(cell) ? interrupt() : runCell(cell)));
      el.querySelector('.cb-tools').addEventListener('click', e => {
        const b = e.target.closest('button[data-act]');
        if (b) cellAction(cell, b.dataset.act);
      });
      fitEditor(view);
      return view;
    }

    function isRunning(cell) {
      const rec = cell.exec && records.get(cell.exec);
      return !!(cell.pending || (rec && rec.status === 'running'));
    }

    function paintCell(cell) {
      const view = cellView(cell);
      const rec = cell.exec ? records.get(cell.exec) : null;
      const running = isRunning(cell);
      const sig = `${cell.n}|${running}|${rec ? rec.status + (rec.outputs || []).length + JSON.stringify((rec.outputs || []).slice(-1)) + (rec.message || '') : ''}`;
      if (sig === view.sig) return;
      view.sig = sig;
      view.el.classList.toggle('running', running);
      view.el.classList.toggle('error', !!rec && (rec.status === 'error' || rec.status === 'failed'));
      view.el.querySelector('.cb-play').textContent = running ? '■' : '▶';
      view.el.querySelector('.cb-n').textContent = running ? '[*]' : cell.n ? `[${cell.n}]` : '[ ]';
      const src = rec ? rec.source : cell.source;
      const when = rec && rec.started_at ? new Date(rec.started_at * 1000).toLocaleTimeString() : '';
      const dur = rec && rec.ended_at && rec.started_at ? ` · ${(rec.ended_at - rec.started_at).toFixed(1)} s` : '';
      view.el.querySelector('.cb-meta').innerHTML = (src && src !== 'user'
        ? `<span class="cb-src ${h.esc(src)}">${h.esc(SOURCE_LABEL[src] || src)}</span> ` : '') + h.esc(when + dur);
      view.el.querySelector('.cb-out').innerHTML = rec ? renderOutputs(rec, h) : '';
    }

    function paintAll() {
      nb.cells.forEach((cell, i) => {
        const { el } = cellView(cell);
        if (nbEl.children[i] !== el) nbEl.insertBefore(el, nbEl.children[i] || null);
        paintCell(cell);
      });
      for (const [id, view] of views) {
        if (!nb.cells.some(c => c.id === id)) { view.el.remove(); views.delete(id); }
      }
    }

    function addCell(code, at, extra) {
      const cell = Object.assign({ id: newCellId(), code: code || '', exec: null, n: 0 }, extra || {});
      nb.cells.splice(at == null ? nb.cells.length : at, 0, cell);
      saveNotebook(nb);
      paintAll();
      return cell;
    }

    function focusCell(cell) { const v = views.get(cell.id); if (v) v.editor.focus(); }

    function focusNext(cell) {
      const i = nb.cells.indexOf(cell);
      focusCell(nb.cells[i + 1] || addCell('', i + 1));
    }

    function cellAction(cell, action) {
      const i = nb.cells.indexOf(cell);
      if (action === 'del') nb.cells.splice(i, 1);
      else if (action === 'add') { focusCell(addCell('', i + 1)); return; }
      else {
        const j = action === 'up' ? i - 1 : i + 1;
        if (j < 0 || j >= nb.cells.length) return;
        [nb.cells[i], nb.cells[j]] = [nb.cells[j], nb.cells[i]];
      }
      saveNotebook(nb);
      paintAll();
    }

    async function runCell(cell) {
      const code = views.get(cell.id).editor.value;
      if (!code.trim() || isRunning(cell)) return;
      cell.pending = true;
      paintCell(cell);
      const d = await act('/api/colab/run', { code });
      cell.pending = false;
      if (d) {
        markSeen(d.id);
        nb.count += 1;
        Object.assign(cell, { exec: d.id, n: nb.count, source: 'user' });
        records.set(d.id, { id: d.id, status: 'running', source: 'user', outputs: [] });
        saveNotebook(nb);
        schedule(POLL_RUNNING_MS);
      }
      paintCell(cell);
    }

    async function runAll() {
      for (const cell of nb.cells.slice()) {
        if (!views.get(cell.id).editor.value.trim()) continue;
        await runCell(cell);
        while (isRunning(cell)) { await new Promise(r => setTimeout(r, POLL_RUNNING_MS)); await refreshCells(); }
        const rec = records.get(cell.exec);
        if (!rec || rec.status !== 'ok') break;            // como Colab: se detiene en la primera celda con error
      }
    }

    const interrupt = () => act('/api/colab/interrupt', {}, 'Interrumpido');

    /* ---------------- ejecuciones (propias y ajenas) */
    async function refreshCells() {
      let d;
      try { d = await h.api(`/api/colab/executions?limit=${EXECUTIONS_PAGE}`); } catch (e) { return false; }
      const recs = d.executions || [];
      records = new Map([...records].filter(([, r]) => r.status === 'running' && !recs.some(x => x.id === r.id))
        .concat(recs.map(r => [r.id, r])));
      // Lo que ejecuto otro (LLM, workflow, CLI) despues de abrir este cuaderno entra como celda nueva. Mientras una
      // celda propia espera su id no se agrega nada: su ejecucion ya puede estar en la lista y aun no se reconoceria.
      if (!nb.cells.some(c => c.pending)) {
        recs.filter(r => !seen.has(r.id) && (r.started_at || 0) >= nb.since).reverse().forEach(r => {
          markSeen(r.id);
          nb.count += 1;
          addCell(r.code || '', null, { exec: r.id, n: nb.count, source: r.source });
        });
      }
      paintAll();
      return recs.some(r => r.status === 'running');
    }

    /* ---------------- maquina (menu) */
    function paintStatus(st) {
      const chip = q('#colab-chip'), s = st.session || {};
      connected = !!s.connected;
      chip.className = 'cb-chip' + (connected ? ((s.running || []).length ? ' busy' : ' on') : '');
      q('#colab-chip-text').textContent = !st.logged_in ? 'Sin sesión' : connected ? s.accelerator : 'Conectar';
      q('#colab-drop-info').textContent = !st.logged_in ? (st.next_step || '')
        : connected ? `${s.accelerator} conectada · se apaga en ${fmtClock(s.shutdown_in_s)} sin uso` : 'Sin máquina encendida';
      q('#colab-connect').disabled = !st.logged_in || connected;
      ['#colab-stop', '#colab-restart', '#colab-interrupt'].forEach(id => { q(id).disabled = !connected; });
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

    /* ---------------- eventos */
    const drop = q('#colab-drop');
    q('#colab-chip').addEventListener('click', e => { e.stopPropagation(); drop.classList.toggle('hidden'); });
    root.addEventListener('click', e => { if (!drop.contains(e.target)) drop.classList.add('hidden'); });
    q('#colab-connect').addEventListener('click', async () => {
      q('#colab-drop-info').textContent = 'Encendiendo la máquina (hasta un minuto)…';
      q('#colab-connect').disabled = true;
      if (await act('/api/colab/connect', { accelerator: q('#colab-acc').value }, 'Máquina conectada')) await loadFiles();
      await refreshStatus();
    });
    q('#colab-stop').addEventListener('click', async () => {
      if (await act('/api/colab/stop', {}, 'Máquina desconectada')) { await refreshStatus(); await loadFiles(); }
    });
    q('#colab-interrupt').addEventListener('click', interrupt);
    q('#colab-restart').addEventListener('click', async () => {
      if (await act('/api/colab/restart', {}, 'Kernel reiniciado: las variables se borraron')) await refreshStatus();
    });
    q('#colab-add').addEventListener('click', () => focusCell(addCell('')));
    q('#colab-add-bottom').addEventListener('click', () => focusCell(addCell('')));
    q('#colab-run-all').addEventListener('click', runAll);
    q('#colab-clear').addEventListener('click', () => {
      Object.assign(nb, { since: Date.now() / 1000, count: 0, cells: [] });
      addCell('');
    });
    q('#colab-files-refresh').addEventListener('click', loadFiles);
    q('#colab-upload').addEventListener('change', async e => {
      if (e.target.files && e.target.files[0]) h.toast('Subiendo ' + e.target.files[0].name + '…');
      const d = await sendFile(e.target, '/api/colab/upload', h, 'No se pudo subir');
      if (!d) return;
      h.toast('Subido: ' + d.remote);
      loadFiles();
    });

    /* Cuadernos: las celdas ya ejecutadas (con su ultima ejecucion terminada), en el orden del cuaderno. */
    const doneIds = () => nb.cells.map(c => c.exec && records.get(c.exec))
      .filter(r => r && r.status !== 'running' && r.status !== 'failed').map(r => r.id);
    const nbName = () => q('#colab-nb-name').value.trim();   // vacio: el servidor usa su nombre por defecto
    q('#colab-nb-save').addEventListener('click', async () => {
      const ws = q('#colab-ws').value, ids = doneIds();
      if (!ws) { h.toast('Elige el workspace donde guardarlo', true); return; }
      if (!ids.length) { h.toast('No hay celdas ejecutadas para guardar', true); return; }
      const r = await act('/api/colab/notebook/save', { ids, name: nbName(), workspace: ws });
      if (r) h.toast('Cuaderno guardado: ' + r.path);
    });
    q('#colab-nb-drive').addEventListener('click', async () => {
      const ids = doneIds();
      if (!ids.length) { h.toast('No hay celdas ejecutadas para llevar a Colab', true); return; }
      const win = window.open('', '_blank');               // se abre ya: tras la espera el navegador la bloquearia
      if (win) win.opener = null;
      const r = await act('/api/colab/notebook/drive', { ids, name: nbName() }, 'Cuaderno subido a tu Drive');
      if (r && win) win.location.href = r.url;
      else if (win) win.close();
    });
    q('#colab-nb-open').addEventListener('change', async e => {
      const d = await sendFile(e.target, '/api/colab/notebook/open', h, 'No se pudo leer el cuaderno');
      if (!d) return;
      (d.cells || []).forEach(code => addCell(code));
      h.toast(`${(d.cells || []).length} celdas agregadas`);
    });

    (async () => {
      if (!nb.cells.length) addCell('');
      paintAll();
      await refreshStatus();
      await refreshCells();
      await loadMachines();
      await loadFiles();
      schedule(POLL_MS);
    })();
  }

  function stop() { clearTimeout(timer); timer = null; }

  /* ------------------------------------------------------------ configuracion */
  function initConfig(card, h) {
    const q = s => card.querySelector(s);
    const act = actions(h);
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
      for (let i = 0; i < LOGIN_POLL_TRIES; i++) {
        await new Promise(r => setTimeout(r, LOGIN_POLL_MS));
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
