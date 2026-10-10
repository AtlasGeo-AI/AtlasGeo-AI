/* ============================================================================
 * AtlasAI WebUI — ui.js
 * Efectos transversales (sin tocar las vistas): foco de luz que sigue al cursor
 * en tarjetas, onda al pulsar botones, contadores animados en los KPI y atajo
 * "/" para buscar. Respeta prefers-reduced-motion.
 * ========================================================================== */
'use strict';
(function () {
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  // Foco por cursor (delegado: sirve para tarjetas que aparecen después)
  document.addEventListener('pointermove', (e) => {
    const c = e.target.closest && e.target.closest('.card,.kpi');
    if (!c) return;
    const r = c.getBoundingClientRect();
    c.style.setProperty('--mx', (e.clientX - r.left) + 'px');
    c.style.setProperty('--my', (e.clientY - r.top) + 'px');
  }, { passive: true });

  // Onda al pulsar
  document.addEventListener('pointerdown', (e) => {
    if (reduce) return;
    const b = e.target.closest && e.target.closest('button.primary,button.ghost,button.danger,button.wide');
    if (!b) return;
    const r = b.getBoundingClientRect(), d = Math.max(r.width, r.height);
    const s = document.createElement('span');
    s.className = 'ripple';
    s.style.cssText = `width:${d}px;height:${d}px;left:${e.clientX - r.left - d / 2}px;top:${e.clientY - r.top - d / 2}px`;
    if (getComputedStyle(b).position === 'static') b.style.position = 'relative';
    b.style.overflow = 'hidden';
    b.appendChild(s);
    setTimeout(() => s.remove(), 650);
  });

  // Contadores: 0 -> valor en los KPI numéricos
  function countUp(el) {
    const raw = el.textContent.trim();
    const m = raw.match(/^(-?\d+(?:[.,]\d+)?)(.*)$/);
    if (!m || el.dataset.counted) return;
    el.dataset.counted = '1';
    const to = parseFloat(m[1].replace(',', '.')), suf = m[2], dec = /[.,]\d/.test(m[1]) ? 1 : 0;
    if (!isFinite(to) || to === 0) return;
    const t0 = performance.now(), dur = 700;
    (function step(t) {
      const k = Math.min(1, (t - t0) / dur), v = to * (1 - Math.pow(1 - k, 3));
      el.textContent = v.toFixed(dec) + suf;
      if (k < 1) requestAnimationFrame(step); else el.textContent = raw;
    })(t0);
  }
  // LiDAR: la barra lateral larga pasa a pasos tipo acordeón (uno abierto a la vez)
  function enhanceLidar(root) {
    const tools = root.querySelector('.lidar-tools');
    if (!tools || tools.dataset.acc) return;
    tools.dataset.acc = '1';
    const secs = [];
    let cur = null;
    [...tools.children].forEach((k) => {
      if (k.classList.contains('lstep')) { cur = { head: k, body: [] }; secs.push(cur); }
      else if (k.matches('details.lidar-more')) { cur = null; }
      else if (cur) cur.body.push(k);
    });
    secs.forEach((s, i) => {
      const wrap = document.createElement('section');
      wrap.className = 'lacc' + (i === 0 ? ' open' : '');
      const body = document.createElement('div');
      body.className = 'lacc-body';
      s.head.parentNode.insertBefore(wrap, s.head);
      wrap.appendChild(s.head); wrap.appendChild(body);
      s.body.forEach((b) => body.appendChild(b));
      s.head.classList.add('lacc-head');
      s.head.setAttribute('role', 'button'); s.head.tabIndex = 0;
      const help = document.createElement('button');
      help.type = 'button'; help.className = 'lacc-help'; help.title = 'Mostrar / ocultar ayuda'; help.textContent = '?';
      s.head.appendChild(help);
      const toggle = (e) => {
        if (e.target.closest('.lacc-help')) { wrap.classList.toggle('help'); return; }
        const open = !wrap.classList.contains('open');
        tools.querySelectorAll('.lacc.open').forEach((x) => { if (x !== wrap) x.classList.remove('open'); });
        wrap.classList.toggle('open', open);
        if (open) wrap.scrollIntoView({ block: 'nearest', behavior: reduce ? 'auto' : 'smooth' });
      };
      s.head.addEventListener('click', toggle);
      s.head.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggle(e); } });
    });
  }

  const view = document.getElementById('view');
  if (view) {
    new MutationObserver(() => {
      if (!reduce) view.querySelectorAll('.kpi .n').forEach(countUp);
      enhanceLidar(view);
    }).observe(view, { childList: true, subtree: true });
  }

  // Perfil de MCPs: los checkboxes alimentan el campo `names` del formulario use-mcps
  function syncMcpProfile(form) {
    const boxes = [...form.querySelectorAll('.mcp-pick input[type=checkbox]')];
    const on = boxes.filter((b) => b.checked).map((b) => b.value);
    form.querySelector('input[name=names]').value = (on.length === boxes.length || !on.length) ? 'all' : on.join(',');
  }
  document.addEventListener('change', (e) => {
    const f = e.target.closest && e.target.closest('.mcp-profile');
    if (f) syncMcpProfile(f);
  });
  document.addEventListener('click', (e) => {
    const b = e.target.closest && e.target.closest('[data-mcp-all]');
    if (!b) return;
    const f = b.closest('.mcp-profile');
    f.querySelectorAll('.mcp-pick input[type=checkbox]').forEach((c) => { c.checked = true; });
    syncMcpProfile(f);
  });

  // Atajo "/" -> buscar
  document.addEventListener('keydown', (e) => {
    if (e.key !== '/' || /INPUT|TEXTAREA|SELECT/.test((e.target.tagName || ''))) return;
    const i = document.getElementById('global-search');
    if (i) { e.preventDefault(); i.focus(); }
  });

  // La barra de pestañas recoloca su "tinta" al cambiar el tamaño de la ventana
  window.addEventListener('resize', () => {
    const bar = document.getElementById('tabs');
    const on = bar && bar.querySelector('.tab.on'), ink = bar && bar.querySelector('.tab-ink');
    if (on && ink) { ink.style.width = on.offsetWidth + 'px'; ink.style.transform = `translateX(${on.offsetLeft}px)`; }
  });
})();
