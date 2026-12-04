/* Markdown basico y seguro para la WebUI: titulos, parrafos, listas, citas, bloques de codigo, codigo en linea,
 * negrita, cursiva, enlaces y reglas. Todo el texto se escapa antes de dar formato: el HTML crudo del texto se ve
 * como texto (un cuaderno de otra fuente no puede inyectar codigo). Los enlaces solo aceptan http(s) y abren aparte.
 *
 *   AtlasMarkdown.render(texto) -> html
 */
(function () {
  'use strict';
  const ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  const esc = s => String(s).replace(/[&<>"']/g, c => ESCAPES[c]);
  const SAFE_URL = /^https?:\/\//i;

  function inline(text) {
    const codes = [];
    let out = esc(text).replace(/`([^`]+)`/g, (_, c) => { codes.push(c); return `\u0000${codes.length - 1}\u0000`; });
    out = out
      .replace(/!?\[([^\]]+)\]\(([^)\s]+)\)/g, (m, label, url) => {
        const href = url.replace(/&amp;/g, '&');
        return SAFE_URL.test(href) ? `<a href="${esc(href)}" target="_blank" rel="noopener noreferrer">${label}</a>` : m;
      })
      .replace(/\*\*([^*]+)\*\*|__([^_]+)__/g, (_, a, b) => `<strong>${a || b}</strong>`)
      .replace(/(^|[^*\w])\*([^*\s][^*]*)\*/g, '$1<em>$2</em>')
      .replace(/(^|\W)_([^_\s][^_]*)_(?=\W|$)/g, '$1<em>$2</em>');
    return out.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codes[Number(i)]}</code>`);
  }

  function render(source) {
    const lines = String(source || '').replace(/\r\n?/g, '\n').split('\n');
    const html = [];
    let para = [], list = null, quote = [];
    const flushPara = () => { if (para.length) { html.push(`<p>${inline(para.join(' '))}</p>`); para = []; } };
    const flushList = () => { if (list) { html.push(`<${list.tag}>${list.items.map(i => `<li>${inline(i)}</li>`).join('')}</${list.tag}>`); list = null; } };
    const flushQuote = () => { if (quote.length) { html.push(`<blockquote>${render(quote.join('\n'))}</blockquote>`); quote = []; } };
    const flushAll = () => { flushPara(); flushList(); flushQuote(); };

    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      const fence = line.match(/^\s*```/);
      if (fence) {
        flushAll();
        const body = [];
        while (++i < lines.length && !/^\s*```/.test(lines[i])) body.push(lines[i]);
        html.push(`<pre><code>${esc(body.join('\n'))}</code></pre>`);
        continue;
      }
      if (/^\s*>/.test(line)) { flushPara(); flushList(); quote.push(line.replace(/^\s*>\s?/, '')); continue; }
      flushQuote();
      const heading = line.match(/^(#{1,6})\s+(.*)$/);
      if (heading) { flushAll(); html.push(`<h${heading[1].length}>${inline(heading[2])}</h${heading[1].length}>`); continue; }
      if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) { flushAll(); html.push('<hr>'); continue; }
      const item = line.match(/^\s*([-*+]|\d+[.)])\s+(.*)$/);
      if (item) {
        flushPara();
        const tag = /\d/.test(item[1]) ? 'ol' : 'ul';
        if (!list || list.tag !== tag) { flushList(); list = { tag, items: [] }; }
        list.items.push(item[2]);
        continue;
      }
      if (!line.trim()) { flushAll(); continue; }
      if (list && /^\s{2,}\S/.test(line)) { list.items[list.items.length - 1] += ' ' + line.trim(); continue; }
      flushList();
      para.push(line.trim());
    }
    flushAll();
    return html.join('');
  }

  window.AtlasMarkdown = { render };
})();
