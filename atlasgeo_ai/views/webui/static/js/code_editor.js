/* Editor de codigo liviano sobre un <textarea>: colores de sintaxis (JavaScript del Code Editor y Python) y numeros
 * de linea, sin dependencias.
 *
 * El textarea sigue siendo el que se edita (cursor, seleccion, deshacer y pegar son los del navegador): su texto se
 * vuelve transparente y detras se dibuja el mismo texto coloreado. Asignar `textarea.value` desde fuera tambien
 * repinta, asi el resto de la pagina no cambia.
 *
 *   const ed = AtlasCode.attach(textarea, { lang: 'js', onSave: () => ... });   // Ctrl+S llama a onSave
 *   ed.setLang('py');
 */
(function () {
  'use strict';
  const TAB = '  ';                 // Tab inserta dos espacios, como el Code Editor
  const SYNTAX = {
    js: {
      comment: /\/\/[^\n]*|\/\*[\s\S]*?(?:\*\/|$)/y,
      string: /'(?:\\.|[^'\\\n])*'?|"(?:\\.|[^"\\\n])*"?|`(?:\\[\s\S]|[^`\\])*`?/y,
      keywords: new Set(['var', 'let', 'const', 'function', 'return', 'if', 'else', 'for', 'while', 'do', 'break',
        'continue', 'new', 'typeof', 'instanceof', 'in', 'of', 'this', 'null', 'undefined', 'true', 'false', 'switch',
        'case', 'default', 'try', 'catch', 'finally', 'throw', 'delete', 'void']),
      builtins: new Set(['ee', 'Map', 'print', 'Export', 'ui', 'Chart', 'require', 'exports', 'AOI', 'PARAMS',
        'EXPORT', 'Math', 'JSON', 'Object', 'Array', 'String', 'Number', 'geometry']),
    },
    py: {
      comment: /#[^\n]*/y,
      string: /(?:[rRbBuUfF]{0,2})(?:'''[\s\S]*?(?:'''|$)|"""[\s\S]*?(?:"""|$)|'(?:\\.|[^'\\\n])*'?|"(?:\\.|[^"\\\n])*"?)/y,
      keywords: new Set(['def', 'return', 'if', 'elif', 'else', 'for', 'while', 'break', 'continue', 'import', 'from',
        'as', 'in', 'not', 'and', 'or', 'is', 'None', 'True', 'False', 'lambda', 'try', 'except', 'finally', 'raise',
        'with', 'class', 'pass', 'global', 'yield', 'assert', 'del']),
      builtins: new Set(['ee', 'gee', 'print', 'AOI', 'PARAMS', 'EXPORT', 'OUTPUT_DIR', 'result', 'len', 'range',
        'dict', 'list', 'str', 'int', 'float', 'math', 'json']),
    },
  };
  const NUMBER = /(?:0x[\da-fA-F]+|\d+(?:\.\d*)?(?:[eE][+-]?\d+)?|\.\d+)/y;
  const WORD = /[A-Za-z_$][\w$]*/y;

  const esc = s => s.replace(/[&<>]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]));
  const span = (cls, text) => `<span class="ce-${cls}">${esc(text)}</span>`;

  function highlight(code, lang) {
    const syn = SYNTAX[lang] || SYNTAX.js;
    let out = '', i = 0;
    const at = re => { re.lastIndex = i; const m = re.exec(code); return m && m[0] ? m[0] : null; };
    while (i < code.length) {
      let m;
      if ((m = at(syn.comment))) { out += span('comment', m); i += m.length; continue; }
      if ((m = at(syn.string))) { out += span('string', m); i += m.length; continue; }
      const prev = code[i - 1] || '';
      if (/[\d.]/.test(code[i]) && !/[\w$]/.test(prev) && (m = at(NUMBER))) { out += span('number', m); i += m.length; continue; }
      if ((m = at(WORD))) {
        const afterDot = prev === '.';
        out += syn.keywords.has(m) && !afterDot ? span('keyword', m)
          : syn.builtins.has(m) && !afterDot ? span('builtin', m) : esc(m);
        i += m.length;
        continue;
      }
      out += esc(code[i]);
      i += 1;
    }
    return out;
  }

  function attach(textarea, opts) {
    opts = opts || {};
    let lang = opts.lang || 'js';
    const wrap = document.createElement('div');
    wrap.className = 'ce ' + textarea.className;
    const gutter = document.createElement('pre');
    gutter.className = 'ce-gutter';
    const body = document.createElement('div');
    body.className = 'ce-body';
    const hl = document.createElement('pre');
    hl.className = 'ce-hl';
    hl.setAttribute('aria-hidden', 'true');
    textarea.parentNode.insertBefore(wrap, textarea);
    body.append(hl, textarea);
    wrap.append(gutter, body);
    textarea.className = 'ce-input';
    textarea.setAttribute('wrap', 'off');

    const proto = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value');
    const render = () => {
      const code = proto.get.call(textarea);
      hl.innerHTML = highlight(code, lang) + '\n';     // la ultima linea vacia tambien ocupa su alto
      const lines = code.split('\n').length;
      gutter.textContent = Array.from({ length: lines }, (_, n) => n + 1).join('\n') + '\n';
      sync();
    };
    const sync = () => {
      hl.scrollTop = gutter.scrollTop = textarea.scrollTop;
      hl.scrollLeft = textarea.scrollLeft;
    };
    // `textarea.value = ...` desde el resto de la pagina tambien repinta
    Object.defineProperty(textarea, 'value', {
      configurable: true,
      get: () => proto.get.call(textarea),
      set: v => { proto.set.call(textarea, v); render(); },
    });
    textarea.addEventListener('input', render);
    textarea.addEventListener('scroll', sync);
    textarea.addEventListener('keydown', e => {
      if (e.key === 'Tab' && !e.shiftKey && !e.ctrlKey && !e.altKey) {
        e.preventDefault();
        document.execCommand('insertText', false, TAB);   // conserva el deshacer del navegador
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's' && opts.onSave) {
        e.preventDefault();
        opts.onSave();
      }
    });
    render();
    return {
      setLang: l => { lang = l === 'py' ? 'py' : 'js'; render(); },
      refresh: render,
    };
  }

  window.AtlasCode = { attach, highlight };
})();
