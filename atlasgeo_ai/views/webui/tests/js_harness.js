// Carga app.js y flow.js en un contexto sin navegador y comprueba su logica pura.
'use strict';
const vm = require('vm');
const fs = require('fs');
const path = require('path');

const STATIC = path.join(__dirname, '..', 'static', 'js');
const dummy = new Proxy(function () {}, {
  get: (t, k) => (k === Symbol.toPrimitive ? () => '' : k === 'length' ? 0 : dummy),
  apply: () => dummy,
  construct: () => dummy,
  set: () => true,
});
const store = {};
const ctx = {
  document: dummy, window: dummy, console, setTimeout, clearTimeout, setInterval, clearInterval,
  localStorage: { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); } },
  fetch: () => Promise.reject(new Error('sin red')), EventSource: function () {}, location: dummy,
  performance: { now: () => 0 }, requestAnimationFrame: () => 0,
};
vm.createContext(ctx);
for (const f of ['app.js', 'flow.js']) vm.runInContext(fs.readFileSync(path.join(STATIC, f), 'utf8'), ctx, { filename: f });
const ev = (src) => JSON.parse(vm.runInContext(`JSON.stringify(${src})`, ctx));

const results = [];
const check = (name, ok, detail) => results.push({ name, ok: !!ok, detail: ok ? '' : String(detail) });

// --- navegacion por grupos ---
vm.runInContext(`views = ${JSON.stringify(
  ['dashboard', 'workflow', 'brain', 'graphify', 'skills', 'workspaces', 'files', 'documents', 'databases', 'gee', 'lidar', 'system', 'config', 'nuevo_mcp']
    .map((key) => ({ key, label: key, icon: '<svg/>', title: key, crumb: '' })))}; resolveGroups();`, ctx);
const groups = ev('navGroups.map(g => ({id: g.id, views: g.views.map(v => v.key)}))');
const ids = groups.map((g) => g.id);
check('6 grupos + otros', JSON.stringify(ids) === JSON.stringify(['home', 'work', 'data', 'rs', 'know', 'infra', 'other']), ids);
check('vista desconocida cae en Otros', groups.find((g) => g.id === 'other').views.includes('nuevo_mcp'), groups);
check('cada vista en un solo grupo', groups.flatMap((g) => g.views).length === new Set(groups.flatMap((g) => g.views)).size, groups);
check('groupOf encuentra el grupo', ev("groupOf('lidar').id") === 'rs', ev("groupOf('lidar')"));
check('Earth Engine y Documentos tienen grupo', ev("groupOf('gee').id") === 'rs' && ev("groupOf('documents').id") === 'work' && ev("groupOf('config').id") === 'infra', '');

// --- vista guardada inexistente -> dashboard ---
store.view = 'projects';
check('vista retirada cae en dashboard', ev('savedView()') === 'dashboard', ev('savedView()'));
store.view = 'lidar';
check('vista valida se respeta', ev('savedView()') === 'lidar', ev('savedView()'));

// --- workflow: tipos de MCP y geometria de enlaces ---
check('flowKind qgis', ev("flowKind('qgis')") === 'qgis', '');
check('flowKind desconocido = plug', ev("flowKind('mi_mcp_nuevo')") === 'plug', '');
const links = ev(`(() => {
  const f = new FlowView(document);
  f.geo = { cardH: 58, cardW: 250, hub: { x: 300, y: 200 }, llm: { x: 80, y: 200 }, nodes: { a: { x: 560, y: 100 } } };
  return { link: f.linkPaths('a'), llm: f.llmPaths() };
})()`);
check('enlace sale del hub y llega al nodo', links.link.out.startsWith('M362,200') && links.link.out.endsWith('560,129'), links.link.out);
check('ruta de vuelta es la inversa', links.link.back.startsWith('M560,129') && links.link.back.endsWith('362,200'), links.link.back);
check('enlace LLM->hub', links.llm.go === 'M126,200 L238,200', links.llm.go);

const failed = results.filter((r) => !r.ok);
console.log(JSON.stringify({ total: results.length, failed }));
process.exit(failed.length ? 1 : 0);
