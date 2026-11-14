/* ============================================================================
 * AtlasGeo AI WebUI — ui.js
 * Efectos transversales (sin tocar las vistas): selector de tema claro/oscuro,
 * onda al pulsar botones, contadores animados en los KPI y atajo "/" para
 * buscar. Respeta prefers-reduced-motion.
 * ========================================================================== */
'use strict';
(function () {
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  // Tema claro / oscuro: botón de la barra superior; la elección se recuerda (theme-init.js la aplica al cargar).
  function applyThemeIcon() {
    const t = document.documentElement.getAttribute('data-theme');
    const ico = document.getElementById('theme-ico');
    if (ico) ico.textContent = t === 'dark' ? 'light_mode' : 'dark_mode';
  }
  applyThemeIcon();
  document.addEventListener('click', (e) => {
    const b = e.target.closest && e.target.closest('#theme-btn');
    if (!b) return;
    const next = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    document.documentElement.classList.add('theme-fade');
    document.documentElement.setAttribute('data-theme', next);
    try { localStorage.setItem('theme', next); } catch (err) { /* sin almacenamiento */ }
    applyThemeIcon();
    setTimeout(() => document.documentElement.classList.remove('theme-fade'), 400);
  });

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
  // LiDAR: el flujo por zonas pasa a una barra compacta DENTRO del visor (arriba a la derecha); cada paso (Zonas, Método,
  // Clasificar, Productos, Avanzado) se abre como menú flotante, uno a la vez, y el visor ocupa todo el ancho.
  const closeLidarMenus = () => document.querySelectorAll('.lidar-flow .lacc.open').forEach((x) => x.classList.remove('open'));
  // El chip de PDAL va en la fila de pestañas (LiDAR / Earth Engine), en el extremo derecho
  function placeLidarChip() {
    const chip = document.querySelector('.lidar-app > .lidar-pdal'), tabs = document.getElementById('tabs');
    if (!chip || !tabs || !tabs.offsetHeight) return;
    // Se mide dónde cae con top/right = 0 y se corrige la diferencia: el bloque contenedor real puede no ser
    // el offsetParent (las vistas entran con una animación que crea su propio contexto).
    chip.style.top = '0px'; chip.style.right = '0px';
    const c = chip.getBoundingClientRect(), t = tabs.getBoundingClientRect(), app = chip.parentElement.getBoundingClientRect();
    chip.style.top = Math.round(t.top + (t.height - c.height) / 2 - c.top) + 'px';
    chip.style.right = Math.round(c.right - app.right) + 'px';
  }
  window.addEventListener('resize', placeLidarChip);
  document.addEventListener('animationend', (e) => { if (e.target.id === 'view' || e.target.closest?.('#view')) placeLidarChip(); });
  function enhanceLidar(root) {
    const tools = root.querySelector('.lidar-tools');
    if (!tools || tools.dataset.acc) return;
    tools.dataset.acc = '1';
    const app = tools.closest('.lidar-app'), stage = root.querySelector('.lidar-stage');
    if (stage) stage.appendChild(tools);
    tools.classList.add('lidar-flow');
    const chip = tools.querySelector('.lidar-tools-head .lchip');
    if (chip && app) {
      const tabs = document.getElementById('tabs');
      if (tabs && tabs.offsetHeight) {
        chip.classList.add('lidar-pdal'); app.appendChild(chip);
        requestAnimationFrame(placeLidarChip);
        if (document.fonts) document.fonts.ready.then(placeLidarChip);   // la cabecera cambia de alto al cargar las fuentes
      }
      else { const bar = app.querySelector('.lidar-bar'); if (bar) bar.appendChild(chip); }   // sin pestañas: al final de la barra de archivos
    }
    const secs = [];
    let cur = null;
    [...tools.children].forEach((k) => {
      if (k.classList.contains('lstep')) { cur = { head: k, body: [] }; secs.push(cur); }
      else if (k.matches('details.lidar-more')) {             // «Avanzado» pasa a ser un paso más de la barra
        const head = document.createElement('div');
        head.className = 'lstep';
        head.innerHTML = '<span>+</span> Avanzado';
        const body = [...k.children].filter((c) => c.tagName !== 'SUMMARY');
        k.replaceWith(head);
        secs.push({ head, body }); cur = null;
      }
      else if (cur) cur.body.push(k);
    });
    secs.forEach((s, i) => {
      const wrap = document.createElement('section');
      wrap.className = 'lacc';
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
        closeLidarMenus();
        wrap.classList.toggle('open', open);
      };
      s.head.addEventListener('click', toggle);
      s.head.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggle(e); } });
    });
  }
  // El menú abierto se cierra con Esc o al hacer clic fuera; NO al usar el visor (se pueden dibujar zonas con la lista abierta).
  document.addEventListener('pointerdown', (e) => {
    if (!e.target.closest || e.target.closest('.lidar-flow, .lidar-stage, .toast, #toasts')) return;
    closeLidarMenus();
  });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeLidarMenus(); });

  const view = document.getElementById('view');
  if (view) {
    new MutationObserver(() => {
      if (!reduce) view.querySelectorAll('.kpi .n').forEach(countUp);
      enhanceLidar(view);
    }).observe(view, { childList: true, subtree: true });
  }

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
