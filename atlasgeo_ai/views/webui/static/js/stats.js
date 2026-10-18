/* ============================================================================
 * AtlasGeo AI WebUI — stats.js
 * Estadísticas del gateway en lugar de listas que crecen sin fin: KPIs,
 * barras por backend / herramienta, latencias, fallos y una línea de tiempo de
 * las últimas llamadas. Todo en HTML/CSS (sin librerías). El detalle completo
 * queda en una tabla filtrable y paginada dentro de un desplegable.
 *
 * Se renderiza UNA vez (esqueleto) y después solo se actualizan los bloques
 * cuyos datos cambiaron: el sondeo cada segundo no pisa el filtro, la página
 * ni el estado abierto/cerrado del desplegable.
 * ========================================================================== */
'use strict';

class GatewayStats {
  constructor(root) {
    this.root = root;
    this.sig = '';
    this.page = 0;
    this.query = '';
    this.perPage = 10;
    this.usage = [];
    root.innerHTML = `
      <div class="stats">
        <div class="stat-kpis" data-s="kpis"></div>
        <div class="stat-grid">
          <section class="card"><h3>Llamadas por backend</h3><div class="bars" data-s="backends"></div></section>
          <section class="card"><h3>Herramientas más usadas</h3><div class="bars" data-s="top"></div></section>
          <section class="card"><h3>Más lentas <span class="h3-note">latencia media</span></h3><div class="bars" data-s="slow"></div></section>
          <section class="card"><h3>Con más fallos</h3><div class="bars" data-s="fails"></div></section>
        </div>
        <section class="card">
          <div class="card-head"><h3>Últimas llamadas</h3><span class="h3-note" data-s="tl-note"></span></div>
          <div class="timeline" data-s="timeline"></div>
          <div class="tl-legend"><span><i class="ok"></i>correcta</span><span><i class="err"></i>con error</span>
            <span class="sub">La altura de cada barra es su latencia.</span></div>
        </section>
        <details class="card fold" data-s="detail">
          <summary><h3>Detalle por herramienta <span class="h3-note" data-s="detail-n"></span></h3></summary>
          <div class="detail-tools">
            <input type="search" placeholder="Filtrar por herramienta o backend…" data-s="q">
          </div>
          <div data-s="table"></div>
          <div class="pager"><button class="btn sm" data-s="prev">‹ Anterior</button>
            <span class="sub" data-s="pg"></span><button class="btn sm" data-s="next">Siguiente ›</button></div>
        </details>
      </div>`;
    this.$ = (k) => root.querySelector(`[data-s="${k}"]`);
    this.$('q').addEventListener('input', () => { this.query = this.$('q').value.trim().toLowerCase(); this.page = 0; this.renderTable(); });
    this.$('prev').addEventListener('click', () => { this.page = Math.max(0, this.page - 1); this.renderTable(); });
    this.$('next').addEventListener('click', () => { this.page += 1; this.renderTable(); });
  }

  static label(n) { return n === '__local__' ? 'gateway·local' : n; }
  static ms(v) { v = Number(v) || 0; return v >= 1000 ? (v / 1000).toFixed(v >= 10000 ? 0 : 1) + ' s' : Math.round(v) + ' ms'; }
  static pct(a, b) { return b ? Math.round(1000 * a / b) / 10 : 0; }

  update(d) {
    const usage = d.usage || [], activity = d.activity || [], backends = d.backends || {};
    const sig = JSON.stringify([usage.map(u => [u.server, u.tool, u.calls, u.fail, u.avg_ms]),
      activity.map(a => [a.ts, a.tool, a.state]), Object.entries(backends).map(([k, v]) => [k, v.status])]);
    if (sig === this.sig) return;
    this.sig = sig;
    this.usage = usage;

    const calls = usage.reduce((s, u) => s + (Number(u.calls) || 0), 0);
    const fail = usage.reduce((s, u) => s + (Number(u.fail) || 0), 0);
    const totalMs = usage.reduce((s, u) => s + (Number(u.total_ms) || 0), 0);
    const up = Object.values(backends).filter(b => b.status === 'up').length;
    const nb = Object.keys(backends).length;
    const rate = calls ? GatewayStats.pct(calls - fail, calls) : null;

    this.$('kpis').innerHTML = [
      this.tile('Llamadas', calls.toLocaleString('es'), 'tint-1'),
      this.tile('Tasa de éxito', rate === null ? '—' : rate + ' %', rate === null ? 'tint-2' : (rate >= 95 ? 'ok' : rate >= 80 ? 'warn' : 'err')),
      this.tile('Fallos', fail.toLocaleString('es'), fail ? 'err' : 'ok'),
      this.tile('Latencia media', calls ? GatewayStats.ms(totalMs / calls) : '—', 'tint-3'),
      this.tile('Backends activos', nb ? `${up} / ${nb}` : '—', nb && up < nb ? 'warn' : 'tint-2'),
      this.tile('Herramientas usadas', String(usage.length), 'tint-4'),
    ].join('');

    // por backend (acumula herramientas del mismo servidor)
    const by = {};
    usage.forEach(u => {
      const k = u.server || '?';
      const o = by[k] || (by[k] = { name: GatewayStats.label(k), calls: 0, fail: 0 });
      o.calls += Number(u.calls) || 0; o.fail += Number(u.fail) || 0;
    });
    this.$('backends').innerHTML = this.bars(Object.values(by).sort((a, b) => b.calls - a.calls).slice(0, 8),
      r => r.name, r => r.calls, r => r.fail, r => r.calls.toLocaleString('es'));

    const top = [...usage].sort((a, b) => b.calls - a.calls).slice(0, 6);
    this.$('top').innerHTML = this.bars(top, r => r.tool, r => r.calls, r => r.fail,
      r => Number(r.calls).toLocaleString('es'), r => GatewayStats.label(r.server));

    const slow = [...usage].filter(u => u.avg_ms > 0).sort((a, b) => b.avg_ms - a.avg_ms).slice(0, 6);
    this.$('slow').innerHTML = this.bars(slow, r => r.tool, r => r.avg_ms, () => 0,
      r => GatewayStats.ms(r.avg_ms), r => GatewayStats.label(r.server), 'warn');

    const bad = [...usage].filter(u => u.fail > 0).sort((a, b) => b.fail - a.fail).slice(0, 6);
    this.$('fails').innerHTML = bad.length
      ? this.bars(bad, r => r.tool, r => r.fail, () => 0,
        r => `${r.fail} · ${GatewayStats.pct(r.fail, r.calls)} %`, r => GatewayStats.label(r.server), 'err')
      : '<p class="empty">Sin fallos registrados.</p>';

    this.renderTimeline(activity);
    this.$('detail-n').textContent = usage.length ? `(${usage.length})` : '';
    this.renderTable();
  }

  tile(label, value, tone) {
    return `<div class="stat-tile t-${tone}"><span class="stat-l">${esc(label)}</span><b class="stat-n">${esc(value)}</b></div>`;
  }

  bars(rows, name, val, bad, txt, sub, tone) {
    if (!rows.length) return '<p class="empty">Aún sin llamadas registradas.</p>';
    const max = Math.max(1, ...rows.map(val));
    return rows.map(r => {
      const v = Number(val(r)) || 0, b = Number(bad(r)) || 0;
      const w = Math.max(3, Math.round(100 * v / max));
      const wb = v ? Math.round(100 * Math.min(b, v) / v) : 0;
      const fill = tone ? `bar-fill ${tone}` : 'bar-fill';
      return `<div class="bar-row" title="${esc(name(r))}${sub ? ' · ' + esc(sub(r)) : ''}">` +
        `<span class="bar-label">${esc(name(r))}${sub ? `<small>${esc(sub(r))}</small>` : ''}</span>` +
        `<span class="bar-track"><span class="${fill}" style="width:${w}%">` +
        (wb ? `<i class="bar-bad" style="width:${wb}%"></i>` : '') + `</span></span>` +
        `<span class="bar-val">${esc(txt(r))}</span></div>`;
    }).join('');
  }

  renderTimeline(activity) {
    const items = [...activity].reverse().slice(-30);       // de más antigua a más reciente
    if (!items.length) {
      this.$('timeline').innerHTML = '<p class="empty">Sin llamadas registradas todavía.</p>';
      this.$('tl-note').textContent = '';
      return;
    }
    const max = Math.max(1, ...items.map(a => Number(a.duration_ms) || 0));
    this.$('timeline').innerHTML = items.map(a => {
      const h = Math.max(8, Math.round(100 * Math.log10(1 + (Number(a.duration_ms) || 0)) / Math.log10(1 + max)));
      const ok = a.state === 'ok';
      return `<span class="tl-bar${ok ? '' : ' err'}" style="height:${h}%" ` +
        `title="${esc(a.tool)} · ${esc(GatewayStats.label(a.server))} · ${esc(a.state)} · ${GatewayStats.ms(a.duration_ms)} · ${esc(a.ts)}"></span>`;
    }).join('');
    const errs = items.filter(a => a.state !== 'ok').length;
    this.$('tl-note').textContent = `${items.length} llamadas · ${errs} con error`;
  }

  renderTable() {
    const q = this.query;
    const rows = this.usage.filter(u => !q || (u.tool + ' ' + GatewayStats.label(u.server)).toLowerCase().includes(q))
      .sort((a, b) => b.calls - a.calls);
    const pages = Math.max(1, Math.ceil(rows.length / this.perPage));
    this.page = Math.min(this.page, pages - 1);
    const slice = rows.slice(this.page * this.perPage, (this.page + 1) * this.perPage);
    this.$('table').innerHTML = slice.length
      ? '<table><thead><tr><th>Herramienta</th><th>Backend</th><th class="num">Llamadas</th><th class="num">Fallos</th>' +
        '<th class="num">Latencia media</th><th>Última</th></tr></thead><tbody>' +
        slice.map(r => `<tr><td><b>${esc(r.tool)}</b></td><td>${esc(GatewayStats.label(r.server))}</td>` +
          `<td class="num">${Number(r.calls).toLocaleString('es')}</td>` +
          `<td class="num">${r.fail ? `<span class="t-err">${r.fail}</span>` : '0'}</td>` +
          `<td class="num">${GatewayStats.ms(r.avg_ms)}</td>` +
          `<td class="sub">${esc((r.last || '').replace('T', ' ').slice(0, 19))}</td></tr>`).join('') +
        '</tbody></table>'
      : '<p class="empty">Sin resultados.</p>';
    this.$('pg').textContent = `Página ${this.page + 1} de ${pages}`;
    this.$('prev').disabled = this.page === 0;
    this.$('next').disabled = this.page >= pages - 1;
  }
}
