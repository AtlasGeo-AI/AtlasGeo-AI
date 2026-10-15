/* ============================================================================
 * AtlasAI WebUI — ui.js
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

  // Ayuda de zona UTM: longitud/latitud -> zona WGS84 (misma regla que parse_utm: 6° por zona, N/S por la latitud).
  document.addEventListener('input', (e) => {
    const box = e.target.closest && e.target.closest('.utm-helper');
    if (!box) return;
    const lon = parseFloat(String(box.querySelector('[name=lon]').value).replace(',', '.'));
    const lat = parseFloat(String(box.querySelector('[name=lat]').value).replace(',', '.'));
    const out = box.querySelector('.utm-out');
    if (!isFinite(lon) || !isFinite(lat)) { out.textContent = ''; return; }
    if (Math.abs(lon) > 180 || lat < -80 || lat > 84) {
      out.textContent = 'Fuera del rango UTM (longitud ±180°, latitud −80° a 84°).'; return;
    }
    const zone = Math.min(60, Math.floor((lon + 180) / 6) + 1);
    const hemi = lat >= 0 ? 'N' : 'S';
    const epsg = (lat >= 0 ? 32600 : 32700) + zone;
    out.innerHTML = 'Zona <b>' + zone + hemi + '</b> · EPSG:' + epsg +
      ' <button type="button" class="btn sm" data-utm-use="' + zone + hemi + '">Usar</button>';
  });
  document.addEventListener('click', (e) => {
    const b = e.target.closest && e.target.closest('[data-utm-use]');
    if (!b) return;
    const scope = b.closest('form, .card') || document;
    const inp = scope.querySelector('input[list="utm-zones"]');
    if (inp) { inp.value = b.dataset.utmUse; inp.dispatchEvent(new Event('input', { bubbles: true })); inp.focus(); }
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
