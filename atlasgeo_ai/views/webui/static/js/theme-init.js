/* AtlasGeo AI WebUI — aplica el tema guardado (claro/oscuro) antes del primer pintado, sin parpadeo. */
(function () {
  var t = null;
  try { t = localStorage.getItem('theme'); } catch (e) { /* sin almacenamiento */ }
  if (t !== 'light' && t !== 'dark') {
    t = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  }
  document.documentElement.setAttribute('data-theme', t);
})();
