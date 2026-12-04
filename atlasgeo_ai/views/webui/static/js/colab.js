/* Pestaña Colab: un cuaderno como el de Colab sobre la maquina gratuita de Colab del usuario.
 *
 * Cada celda tiene su codigo, su boton ▶ (■ mientras corre: interrumpe) y sus salidas. Una sola maquina y un solo
 * kernel por usuario, compartidos con el LLM y los workflows: la pestaña consulta /api/colab/executions cada pocos
 * segundos; lo que ejecuta otro (el LLM, un workflow, la CLI) entra al cuaderno como una celda nueva con su etiqueta.
 * El cuaderno (celdas y la ultima ejecucion de cada una) se guarda en el navegador. El HTML de una salida (mapas,
 * tablas) va en un iframe que el servidor aisla con CSP sandbox: no ve la API ni el token de la WebUI.
 *
 * Los cuadernos se guardan en la carpeta de Drive de AtlasGeo; abrir uno trae sus celdas con las salidas guardadas.
 *
 *   AtlasColab.init(root, { api, post, toast, esc, modal, closeModal })   // pestaña Colab
 *   AtlasColab.initConfig(card, { api, post, toast, esc })               // tarjeta de Sistema > Configuracion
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
  const NOTEBOOK_SUFFIX = '.ipynb';
  const MARKDOWN = 'markdown';              // tipo de una celda de texto (las de codigo no llevan tipo)
  const isText = cell => cell.type === MARKDOWN;
  const renderMarkdown = text => (window.AtlasMarkdown ? window.AtlasMarkdown.render(text)
    : `<pre>${String(text).replace(/[&<>]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' })[c])}</pre>`);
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
    return { since: Date.now() / 1000, count: 0, cells: [], seen: [], name: '' };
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
    const missing = new Set();                // ejecuciones de celdas que ya no existen (no se vuelven a pedir)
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
      if (isText(cell)) return textView(cell);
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

    /* Celda de texto (Markdown): se ve formateada; doble clic (o ✎) para editarla, Ctrl/Shift+Enter o salir la formatea. */
    function textView(cell) {
      const el = document.createElement('div');
      el.className = 'cb-cell cb-text';
      el.dataset.cell = cell.id;
      el.innerHTML = '<div class="cb-gut"></div><div><div class="cb-tools"><span class="cb-meta">Texto</span><span class="sp"></span>' +
        '<button data-act="edit" title="Editar (doble clic)">✎</button>' +
        '<button data-act="up" title="Subir">↑</button><button data-act="down" title="Bajar">↓</button>' +
        '<button data-act="add" title="Celda de código debajo">＋</button><button data-act="del" title="Borrar celda">🗑</button></div>' +
        '<textarea class="cb-ed cb-md-ed" spellcheck="true" placeholder="Texto en Markdown: # título, **negrita**, - lista, [enlace](https://...)"></textarea>' +
        '<div class="cb-md"></div></div>';
      const editor = el.querySelector('textarea'), shown = el.querySelector('.cb-md');
      editor.value = cell.code || '';
      const view = { el, editor, sig: '' };
      views.set(cell.id, view);
      const setEditing = on => {
        el.classList.toggle('editing', on);
        if (on) { fitEditor(view); editor.focus(); } else { shown.innerHTML = renderMarkdown(editor.value) || '<span class="sub">Texto vacío: doble clic para escribir</span>'; }
      };
      view.setEditing = setEditing;
      editor.addEventListener('input', () => { cell.code = editor.value; fitEditor(view); saveNotebook(nb); });
      editor.addEventListener('keydown', e => {
        if (e.key === 'Enter' && (e.ctrlKey || e.metaKey || e.shiftKey)) { e.preventDefault(); setEditing(false); if (e.shiftKey) focusNext(cell); }
      });
      editor.addEventListener('blur', () => setEditing(false));
      shown.addEventListener('dblclick', () => setEditing(true));
      el.querySelector('.cb-tools').addEventListener('click', e => {
        const b = e.target.closest('button[data-act]');
        if (!b) return;
        if (b.dataset.act === 'edit') setEditing(true); else cellAction(cell, b.dataset.act);
      });
      setEditing(!cell.code);
      return view;
    }

    function isRunning(cell) {
      const rec = cell.exec && records.get(cell.exec);
      return !!(cell.pending || (rec && rec.status === 'running'));
    }

    function paintCell(cell) {
      const view = cellView(cell);
      if (isText(cell)) return;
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

    function focusCell(cell) {
      const v = views.get(cell.id);
      if (v && v.setEditing) v.setEditing(true); else if (v) v.editor.focus();
    }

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
      if (isText(cell)) return;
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
        if (isText(cell) || !views.get(cell.id).editor.value.trim()) continue;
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
      const fresh = new Set(recs.map(r => r.id));
      const inCells = new Set(nb.cells.map(c => c.exec).filter(Boolean));
      records = new Map([...records].filter(([id, r]) => !fresh.has(id) && (r.status === 'running' || inCells.has(id)))
        .concat(recs.map(r => [r.id, r])));
      await fetchMissing();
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

    /* Celdas cuya ejecucion no vino en la pagina del historial (celdas viejas o de un cuaderno abierto de Drive). */
    async function fetchMissing() {
      const want = nb.cells.map(c => c.exec).filter(id => id && !records.has(id) && !missing.has(id));
      await Promise.all(want.map(async id => {
        try { records.set(id, await h.api(`/api/colab/executions/${encodeURIComponent(id)}`)); } catch (e) { missing.add(id); }
      }));
    }

    /* ---------------- cuadernos: nuevo, abrir de Drive */
    const nbName = () => q('#colab-nb-name').value.trim();   // vacio: el servidor usa su nombre por defecto
    const workspace = () => q('#colab-ws').value;
    // Workspace de destino o, si falta, aviso y la barra de arriba abierta para elegirlo.
    const needWorkspace = () => {
      const ws = workspace();
      if (!ws) { q('#colab-meta').open = true; h.toast('Elige el workspace de destino en la barra de arriba', true); }
      return ws;
    };
    // Baja a <workspace>/outputs/colab lo que indica `body` (de la maquina o de Drive).
    const downloadTo = async (url, body) => {
      const ws = needWorkspace();
      if (!ws) return;
      const r = await act(url, { ...body, workspace: ws });
      if (r) h.toast('Guardado en ' + r.path);
    };

    /* Lo que se guarda del cuaderno, en orden: el texto y las celdas de codigo ya ejecutadas (su ultima ejecucion
     * terminada). Una celda de codigo sin ejecutar no va: un .ipynb guarda codigo con su resultado. */
    const doneCells = () => nb.cells.map(c => {
      if (isText(c)) return c.code && c.code.trim() ? { markdown: c.code } : null;
      const r = c.exec && records.get(c.exec);
      return r && r.status !== 'running' && r.status !== 'failed' ? { exec: r.id } : null;
    }).filter(Boolean);
    const hasRuns = () => doneCells().some(c => c.exec);

    /* Guarda en Drive el cuaderno actual. Devuelve lo guardado, { empty: true } si no hay celdas ejecutadas o null si
     * fallo (el error ya se mostro y el cuaderno sigue intacto). */
    async function saveCurrent() {
      if (!hasRuns()) return { empty: true };
      const r = await act('/api/colab/notebook/save', { cells: doneCells(), name: nbName() });
      if (r) { h.toast(`Cuaderno ${r.updated ? 'actualizado' : 'guardado'} en Drive: ${r.drive_path}`); loadDrive(); }
      return r;
    }

    function replaceNotebook(name, cells) {
      Object.assign(nb, { since: Date.now() / 1000, count: 0, cells: [], name });
      q('#colab-nb-name').value = name; paintMeta();
      (cells.length ? cells : [{ code: '' }]).forEach(c => {
        if (c.exec) markSeen(c.exec);
        if (MARKDOWN in c) addCell(c.markdown, null, { type: MARKDOWN });
        else addCell(c.code, null, c.exec ? { exec: c.exec, n: ++nb.count } : null);
      });
      saveNotebook(nb);
      refreshCells();
      loadDrive();
    }

    const modalEl = s => document.querySelector('#modal-body ' + s);

    function askNewNotebook() {
      const pending = hasRuns();
      h.modal('<h3>Nuevo cuaderno</h3>' +
        (pending ? `<p class="sub">El cuaderno actual («${h.esc(nbName() || 'sin nombre')}») se guarda antes en tu Drive.</p>` : '') +
        '<label class="sub">Nombre del cuaderno nuevo<input id="cb-new-name" style="width:100%"></label>' +
        '<label class="sub" style="display:block;margin-top:10px"><input type="checkbox" id="cb-new-restart" checked> ' +
        'Reiniciar el kernel: empezar sin las variables del cuaderno anterior (también las del LLM)</label>' +
        '<div style="display:flex;gap:8px;justify-content:flex-end;margin-top:14px">' +
        '<button class="btn sm ghost" id="cb-new-no">Cancelar</button><button class="btn sm primary" id="cb-new-yes">Crear</button></div>');
      modalEl('#cb-new-name').focus();
      modalEl('#cb-new-no').addEventListener('click', h.closeModal);
      modalEl('#cb-new-yes').addEventListener('click', async () => {
        const name = modalEl('#cb-new-name').value.trim(), restart = modalEl('#cb-new-restart').checked;
        h.closeModal();
        if (!(await saveCurrent())) return;
        if (restart && connected && !(await act('/api/colab/restart', {}, 'Kernel reiniciado'))) return;
        replaceNotebook(name, []);
        refreshStatus();
      });
    }

    async function askOpenFromDrive() {
      let files;
      try { files = ((await h.api('/api/colab/drive')).files || []).filter(f => f.path.toLowerCase().endsWith(NOTEBOOK_SUFFIX)); }
      catch (e) { h.toast(e.message, true); return; }
      h.modal('<h3>Abrir cuaderno de Drive</h3>' +
        (files.length ? '<p class="sub">Trae sus celdas con los resultados guardados. El cuaderno actual se guarda antes en tu Drive.</p>' +
          '<div class="cb-files">' + files.map(f => `<div class="cb-file"><span title="${h.esc(f.path)}">${h.esc(f.path)}</span>` +
          `<button class="btn sm" data-cb-open="${h.esc(f.path)}">Abrir</button></div>`).join('') + '</div>'
          : '<p class="sub">Aún no hay cuadernos en tu carpeta de Drive: guarda uno con «Guardar .ipynb».</p>') +
        '<div style="display:flex;justify-content:flex-end;margin-top:14px"><button class="btn sm ghost" id="cb-open-no">Cerrar</button></div>');
      modalEl('#cb-open-no').addEventListener('click', h.closeModal);
      document.querySelectorAll('#modal-body [data-cb-open]').forEach(b => b.addEventListener('click', async () => {
        h.closeModal();
        if (!(await saveCurrent())) return;
        h.toast('Abriendo ' + b.dataset.cbOpen + '…');
        const d = await act('/api/colab/notebook/open-drive', { path: b.dataset.cbOpen });
        if (d) { replaceNotebook(d.name, d.cells || []); h.toast(`Abierto: ${d.drive_path}`); }
      }));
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
      paintMeta();
    }

    /* Barra plegable de arriba: resume nombre del cuaderno y workspace sin ocupar espacio. */
    function paintMeta() {
      q('#colab-meta-name').textContent = '📓 ' + (nbName() || q('#colab-nb-name').placeholder);
      const ws = workspace();
      q('#colab-meta-ws').textContent = ws ? '· workspace ' + ws : '· sin workspace (elígelo para bajar resultados)';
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

    /* Carpeta de trabajo de la maquina, navegable: un clic en una carpeta entra; la ruta de arriba vuelve. */
    let filesPath = '';
    function paintCrumbs() {
      const parts = filesPath ? filesPath.split('/') : [];
      const crumbs = q('#colab-files-path');
      crumbs.innerHTML = `<a data-cb-dir="">${h.esc(crumbs.dataset.root)}</a>` +
        parts.map((p, i) => ` / <a data-cb-dir="${h.esc(parts.slice(0, i + 1).join('/'))}">${h.esc(p)}</a>`).join('');
      crumbs.querySelectorAll('[data-cb-dir]').forEach(a => a.addEventListener('click', () => openDir(a.dataset.cbDir)));
    }
    function openDir(path) { filesPath = path; loadFiles(); }
    async function loadFiles() {
      const box = q('#colab-files');
      paintCrumbs();
      if (!connected) { box.innerHTML = '<div class="empty">Conecta una máquina.</div>'; return; }
      try {
        let d;
        try { d = await h.api('/api/colab/files?path=' + encodeURIComponent(filesPath)); }
        catch (e) { if (!filesPath) throw e; filesPath = ''; paintCrumbs(); d = await h.api('/api/colab/files'); }  // la carpeta ya no existe
        const items = d.items || [];
        box.innerHTML = items.length ? items.map(f => `<div class="cb-file"><span title="${h.esc(f.path || f.name)}">` +
          (f.type === 'directory' ? `<a data-cb-dir="${h.esc(f.path)}">📁 ${h.esc(f.name)}</a>` : h.esc(f.name)) + '</span>' +
          `<button class="btn sm ghost" data-cb-keep="${h.esc(f.path || f.name)}" title="Guardar en Drive">☁</button>` +
          (f.type === 'directory' ? '' : `<button class="btn sm ghost" data-cb-get="${h.esc(f.path || f.name)}" title="Bajar al workspace elegido">⬇</button>`) +
          '</div>').join('') : '<div class="empty">Carpeta vacía.</div>';
        box.querySelectorAll('[data-cb-dir]').forEach(a => a.addEventListener('click', () => openDir(a.dataset.cbDir)));
        box.querySelectorAll('[data-cb-keep]').forEach(b => b.addEventListener('click', () => saveToDrive([b.dataset.cbKeep])));
        box.querySelectorAll('[data-cb-get]').forEach(b => b.addEventListener('click',
          () => downloadTo('/api/colab/download', { remote: b.dataset.cbGet })));
      } catch (e) { box.innerHTML = `<div class="empty">${h.esc(e.message)}</div>`; }
    }

    /* Carpeta de Drive: lo guardado sobrevive al apagado de la maquina. */
    const driveReport = (d, verb) => {
      const changed = (d.files || []).filter(f => f.status !== 'unchanged').length;
      const failed = d.errors || [];
      h.toast(failed.length ? `${verb} con errores: ${failed.map(e => e.path + ': ' + e.error).join(' · ')}`
        : `${verb}: ${changed || (d.files || []).length} archivo(s)`, failed.length > 0);
    };
    async function saveToDrive(paths) {
      h.toast('Guardando en Drive…');
      const d = await act('/api/colab/drive/save', { paths });
      if (d) { driveReport(d, 'Guardado en Drive'); loadDrive(); }
    }
    /* Carpeta de Drive como arbol: cada carpeta se despliega; las que el usuario oculta solo se ven con
       «Mostrar ocultas» (en Drive no cambia nada). */
    let driveData = null;
    const driveOpen = new Set();
    function driveTree(data) {
      const root = { dirs: {}, files: [] };
      const dirOf = path => path.split('/').reduce((node, part) => (node.dirs[part] = node.dirs[part] || { dirs: {}, files: [] }), root);
      (data.folders || []).forEach(dirOf);
      (data.files || []).forEach(f => {
        const cut = f.path.lastIndexOf('/');
        (cut < 0 ? root : dirOf(f.path.slice(0, cut))).files.push(f);
      });
      return root;
    }
    function paintDriveNode(node, prefix, hidden, showHidden) {
      const dirs = Object.keys(node.dirs).sort((a, b) => a.localeCompare(b)).map(name => {
        const path = prefix + name, isHidden = hidden.has(path);
        if (isHidden && !showHidden) return '';
        return `<details class="cb-dir${isHidden ? ' cb-hidden' : ''}" data-cb-path="${h.esc(path)}"${driveOpen.has(path) ? ' open' : ''}>` +
          `<summary class="cb-file"><span title="${h.esc(path)}">📁 ${h.esc(name)}</span>` +
          `<button class="btn sm ghost" data-cb-load="${h.esc(path)}" title="Copiar la carpeta a la máquina de Colab">↥</button>` +
          `<button class="btn sm ghost" data-cb-hide="${h.esc(path)}" data-cb-hidden="${isHidden ? '0' : '1'}" ` +
          `title="${isHidden ? 'Volver a mostrar en AtlasGeo' : 'Ocultar en AtlasGeo (en Drive no cambia nada)'}">` +
          `<span class="material-symbols-outlined cb-ico" aria-hidden="true">${isHidden ? 'visibility' : 'visibility_off'}</span></button></summary>` +
          `<div class="cb-dir-body">${paintDriveNode(node.dirs[name], path + '/', hidden, showHidden)}</div></details>`;
      }).join('');
      const files = node.files.map(f => `<div class="cb-file"><span title="${h.esc(f.path)}">${h.esc(f.path.split('/').pop())}</span>` +
        `<button class="btn sm ghost" data-cb-load="${h.esc(f.path)}" title="Copiar a la máquina de Colab (para usarlo en el código)">↥</button>` +
        `<button class="btn sm ghost" data-cb-dget="${h.esc(f.path)}" title="Bajar a mi PC (outputs/colab del workspace elegido)">⬇</button></div>`).join('');
      return dirs + files;
    }
    function paintDrive() {
      const box = q('#colab-drive'), data = driveData || {};
      const hidden = new Set(data.hidden || []), showHidden = q('#colab-drive-show-hidden').checked;
      q('#colab-drive-hidden-row').classList.toggle('hidden', !hidden.size);
      const html = paintDriveNode(driveTree(data), '', hidden, showHidden);
      box.innerHTML = html || '<div class="empty">Aún no guardaste nada en Drive.</div>';
      box.querySelectorAll('details[data-cb-path]').forEach(d => d.addEventListener('toggle', () => {
        if (d.open) driveOpen.add(d.dataset.cbPath); else driveOpen.delete(d.dataset.cbPath);
      }));
      box.querySelectorAll('[data-cb-hide]').forEach(b => b.addEventListener('click', async e => {
        e.preventDefault();
        const d = await act('/api/colab/drive/hidden', { path: b.dataset.cbHide, hidden: b.dataset.cbHidden === '1' });
        if (d) { driveData.hidden = d.hidden; paintDrive(); }
      }));
      box.querySelectorAll('[data-cb-load]').forEach(b => b.addEventListener('click', async e => {
        e.preventDefault();
        if (!connected) { h.toast('Conecta una máquina para copiar archivos', true); return; }
        const d = await act('/api/colab/drive/load', { paths: [b.dataset.cbLoad] });
        if (d) { driveReport(d, 'Copiado a la máquina'); loadFiles(); }
      }));
      box.querySelectorAll('[data-cb-dget]').forEach(b => b.addEventListener('click',
        () => downloadTo('/api/colab/drive/download', { path: b.dataset.cbDget })));
    }
    async function loadDrive() {
      const box = q('#colab-drive');
      box.innerHTML = '<div class="empty">Consultando Drive…</div>';
      try { driveData = await h.api('/api/colab/drive'); paintDrive(); }
      catch (e) { box.innerHTML = `<div class="empty">${h.esc(e.message)}</div>`; }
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
    q('#colab-add-text').addEventListener('click', () => focusCell(addCell('', null, { type: MARKDOWN })));
    q('#colab-add-text-bottom').addEventListener('click', () => focusCell(addCell('', null, { type: MARKDOWN })));
    q('#colab-run-all').addEventListener('click', runAll);
    q('#colab-new').addEventListener('click', askNewNotebook);
    if (window.AtlasColabGeo) AtlasColabGeo.init(root, h, { act, cells: doneCells, name: nbName, workspace, needWorkspace });
    q('#colab-open-drive').addEventListener('click', askOpenFromDrive);
    q('#colab-nb-name').value = nb.name || '';
    paintMeta();
    q('#colab-nb-name').addEventListener('input', () => { nb.name = nbName(); saveNotebook(nb); paintMeta(); });
    q('#colab-ws').addEventListener('change', paintMeta);
    let side = 'files';
    q('#colab-side-tabs').querySelectorAll('[data-side]').forEach(b => b.addEventListener('click', () => {
      side = b.dataset.side;
      q('#colab-side-tabs').querySelectorAll('[data-side]').forEach(x => x.classList.toggle('on', x === b));
      root.querySelectorAll('[data-side-pane]').forEach(p => p.classList.toggle('hidden', p.dataset.sidePane !== side));
    }));
    q('#colab-side-refresh').addEventListener('click', () => (side === 'files' ? loadFiles() : loadDrive()));
    q('#colab-drive-show-hidden').addEventListener('change', paintDrive);
    q('#colab-drive-save-all').addEventListener('click', () => {
      if (!connected) { h.toast('No hay una máquina encendida', true); return; }
      saveToDrive([]);
    });
    q('#colab-upload').addEventListener('change', async e => {
      if (e.target.files && e.target.files[0]) h.toast('Subiendo ' + e.target.files[0].name + '…');
      const d = await sendFile(e.target, '/api/colab/upload', h, 'No se pudo subir');
      if (!d) return;
      h.toast('Subido: ' + d.remote);
      loadFiles();
    });

    q('#colab-nb-save').addEventListener('click', async () => {
      const r = await saveCurrent();
      if (r && r.empty) h.toast('No hay celdas ejecutadas para guardar', true);
    });
    q('#colab-nb-drive').addEventListener('click', async () => {
      if (!hasRuns()) { h.toast('No hay celdas ejecutadas para llevar a Colab', true); return; }
      const win = window.open('', '_blank');               // se abre ya: tras la espera el navegador la bloquearia
      if (win) win.opener = null;
      const r = await saveCurrent();
      if (r && r.url && win) win.location.href = r.url;
      else if (win) win.close();
    });
    q('#colab-nb-open').addEventListener('change', async e => {
      const d = await sendFile(e.target, '/api/colab/notebook/open', h, 'No se pudo leer el cuaderno');
      if (!d) return;
      (d.cells || []).forEach(c => (MARKDOWN in c ? addCell(c.markdown, null, { type: MARKDOWN }) : addCell(c.code)));
      h.toast(`${(d.cells || []).length} celdas agregadas`);
    });

    (async () => {
      if (!nb.cells.length) addCell('');
      paintAll();
      await refreshStatus();
      await refreshCells();
      await loadMachines();
      await loadFiles();
      await loadDrive();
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
      q('#colab-drive-auto').checked = !!cfg.drive_autosave;
      q('#colab-geo-checks').checked = !!cfg.geo_checks;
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
      drive_autosave: q('#colab-drive-auto').checked, geo_checks: q('#colab-geo-checks').checked,
    }, 'Ajustes guardados'));
    refresh().then(st => { if (st && st.logged_in) checkApis(); });
  }

  window.AtlasColab = { init, initConfig, stop };
})();
