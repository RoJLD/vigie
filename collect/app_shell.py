"""The tower as an app: the same page and the same data, cut into views with a navigation, a home and a flow view.

A MOCKUP to look at and click through (2026-12-25): it is built from page.html at each render, so the two never
drift. `build(page_html)` returns the app's HTML; tower.render writes it to out/app/index.html.
"""

VIEWS = [("aujourd-hui", "Aujourd'hui"), ("flux", "Flux"), ("pr", "Pull requests"), ("releases", "Releases"),
         ("ci", "CI"), ("securite", "Sécurité"), ("exploitation", "Exploitation")]

# each section of page.html, by the text that opens it -> the view it belongs to
SECTIONS = [
    ('<section class="panel">\n    <h2>Ce qui retient les PR</h2>', "pr"),
    ('<section class="panel" id="gestes-panel" hidden>', "pr"),
    ('<section class="panel">\n    <h2>Par dépôt</h2>', "pr"),
    ('<section class="panel" id="train-panel" hidden>', "releases"),
    ('<section class="panel" id="run-panel" hidden>', "ci"),
    ('<section class="panel" id="cov-panel" hidden>', "ci"),
    ('<section class="panel" id="ops-panel" hidden>', "exploitation"),
    ('<section class="panel" id="sec-panel" hidden>', "securite"),
    ('<section>\n    <h2 id="listhead">', "pr"),
]

CSS = """
body { padding: 0; }
.shell { display: grid; grid-template-columns: 200px 1fr; min-height: 100%; }
nav.side { background: var(--panel); border-right: 1px solid var(--line); padding: 20px 10px; display: flex; flex-direction: column; gap: 2px; position: sticky; top: 0; align-self: start; height: 100vh; }
nav.side .brand { font-weight: 600; padding: 0 10px 14px; }
nav.side a { display: flex; justify-content: space-between; gap: 8px; padding: 7px 10px; border-radius: 5px; color: var(--ink); text-decoration: none; font-size: 14px; }
nav.side a:hover { background: var(--bg); }
nav.side a[aria-current="page"] { background: var(--bg); font-weight: 600; box-shadow: inset 3px 0 0 var(--accent); }
nav.side a .badge { font: 12px var(--mono); color: var(--muted); }
nav.side a .badge.hot { color: var(--c-hold); }
.shell main { padding: 24px 24px 48px; max-width: 1180px; margin: 0; width: 100%; min-width: 0; }
.shell .meta { overflow-wrap: anywhere; min-width: 0; }
.shell .head { min-width: 0; }
section.off, .head.off { display: none !important; }
.cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 16px; }
.card { background: var(--panel); border: 1px solid var(--line); border-top: 3px solid var(--line); border-radius: 6px; padding: 16px; display: flex; flex-direction: column; gap: 8px; }
.card h3 { margin: 0; font-size: 13px; letter-spacing: .06em; text-transform: uppercase; color: var(--muted); font-weight: 600; }
.card .big { font: 500 34px/1 var(--mono); }
.card ul { margin: 0; padding: 0; list-style: none; display: flex; flex-direction: column; gap: 6px; font-size: 14px; }
.card li b { font-family: var(--mono); font-weight: 500; margin-right: 6px; }
.card a.go { margin-top: auto; color: var(--accent); text-decoration: none; font-size: 13px; }
.pipe { display: flex; align-items: stretch; gap: 0; overflow-x: auto; padding-bottom: 4px; }
.stage { flex: 1 0 120px; background: var(--panel); border: 1px solid var(--line); border-radius: 6px; padding: 12px; position: relative; margin-right: 22px; }
.stage:last-child { margin-right: 0; }
.stage:not(:last-child)::after { content: ""; position: absolute; right: -17px; top: 50%; width: 10px; height: 10px; border-top: 2px solid var(--muted); border-right: 2px solid var(--muted); transform: translateY(-50%) rotate(45deg); }
.stage .n { font: 500 26px/1.1 var(--mono); }
.stage .l { font-size: 13px; font-weight: 500; margin-top: 4px; }
.stage .u { font-size: 12px; color: var(--muted); }
.stage.stuck { border-color: var(--c-hold); box-shadow: inset 0 3px 0 var(--c-hold); }
.stage.moving { box-shadow: inset 0 3px 0 var(--c-free); }
#fluxgrid td, #fluxgrid th { text-align: right; }
#fluxgrid td:first-child, #fluxgrid th:first-child { text-align: left; }
.bub { display: inline-block; border-radius: 50%; vertical-align: middle; margin-right: 6px; }
#fluxfilter { font: inherit; padding: 6px 10px; border: 1px solid var(--line); border-radius: 5px; background: var(--panel); color: var(--ink); width: min(320px, 100%); }
#fluxfilter:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
.mock { font-size: 12px; color: var(--muted); border: 1px dashed var(--line); border-radius: 4px; padding: 2px 8px; }
@media (max-width: 760px) {
  .shell { grid-template-columns: 1fr; }
  nav.side { position: static; height: auto; flex-direction: row; overflow-x: auto; padding: 8px 12px; border-right: 0; border-bottom: 1px solid var(--line); }
  nav.side .brand { display: none; } nav.side a { white-space: nowrap; }
  nav.side a[aria-current="page"] { box-shadow: inset 0 -3px 0 var(--accent); }
  .shell main { padding: 16px 16px 40px; }
}
"""

HOME = """
  <section data-v="aujourd-hui">
    <div class="cards" id="home"></div>
  </section>
  <section data-v="flux">
    <div class="panel" style="margin-bottom:20px">
      <h2>Du code écrit au code qui tourne</h2>
      <div class="pipe" id="pipe"></div>
      <p class="meta" id="pipenote" style="margin:12px 0 0"></p>
    </div>
    <div class="panel">
      <h2>Où en est chaque dépôt</h2>
      <input id="fluxfilter" type="search" placeholder="Filtrer les dépôts" aria-label="Filtrer les dépôts">
      <div class="scroll" style="margin-top:12px"><table id="fluxgrid"></table></div>
      <p class="meta" id="fluxmore" style="margin:10px 0 0"></p>
    </div>
  </section>
"""

JS = r"""
<script>
(function () {
  const VIEWS = __VIEWS__;
  const rows = D.rows, sum = a => a.reduce((x, y) => x + y, 0), sh = r => r.split('/').pop();
  const HELD = ['hold', 'draft', 'conflict', 'stacked', 'ci_red', 'ci_run'], READY = ['ordered', 'free'];
  const n = cats => rows.filter(r => cats.includes(r.cat)).length;
  const lateNum = l => parseInt((l.why || '').replace(/\s/g, ''), 10) || 0;
  const late = (D.ops ? D.ops.lines : []).filter(l => l.area === 'deploy' && l.state === 'late');
  const wag = (D.train ? D.train.wagons : []).filter(w => ['gesture', 'overdue', 'loaded'].includes(w.state));
  const holds = {}; for (const r of rows) if (r.cat === 'hold') holds[r.why] = (holds[r.why] || 0) + 1;
  const topHolds = Object.entries(holds).sort((a, b) => b[1] - a[1]);
  const phantom = D.coverage ? D.coverage.repos.filter(r => r.verdict === 'phantom').length : 0;
  const alerts = D.ops ? D.ops.alerts.length : 0, gapsBackup = D.ops ? ((D.ops.counts.backup || {}).gap || 0) : 0;
  const convoys = {}; for (const r of rows) if (r.cat === 'ordered' && r.convoy_size > 1) convoys[r.convoy] = [sh(r.repo), r.convoy_size];
  const bigConvoys = Object.values(convoys).sort((a, b) => b[1] - a[1]).slice(0, 3);

  // navigation
  const nav = document.getElementById('nav');
  const badge = {pr: [n(HELD.concat(READY)), false], 'aujourd-hui': [sum(Object.values(holds)), true], releases: [wag.length, false],
    ci: [phantom, phantom > 0], exploitation: [alerts + late.length, false], securite: [D.security ? sum(D.security.repos.map(r => r.alerts)) : 0, false]};
  nav.innerHTML = '<div class="brand">' + esc(D.title) + '</div>' + VIEWS.map(([k, l]) => {
    const b = badge[k]; return `<a href="#${k}" data-nav="${k}">${esc(l)}${b && b[0] ? `<span class="badge${b[1] ? ' hot' : ''}">${b[0]}</span>` : ''}</a>`; }).join('');
  function route() {
    const v = VIEWS.some(([k]) => '#' + k === location.hash) ? location.hash.slice(1) : VIEWS[0][0];
    document.querySelectorAll('section[data-v]').forEach(s => s.classList.toggle('off', s.dataset.v !== v));
    nav.querySelectorAll('a').forEach(a => a.dataset.nav === v ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'));
    document.getElementById('viewtitle').textContent = VIEWS.find(([k]) => k === v)[1];
  }
  addEventListener('hashchange', route);

  // home: three questions
  const li = (b, t) => `<li><b>${b}</b>${t}</li>`;
  document.getElementById('home').innerHTML =
    `<div class="card" style="border-top-color:var(--c-hold)"><h3>Ce qui t'attend</h3><div class="big" style="color:var(--c-hold)">${topHolds.length}</div><ul>` +
      (topHolds.map(([w, c]) => li(c + ' PR', esc(w))).join('') || '<li>Aucun geste attendu.</li>') + `</ul><a class="go" href="#pr">Voir les PR retenues</a></div>` +
    `<div class="card" style="border-top-color:var(--c-free)"><h3>Ce qui peut partir maintenant</h3><div class="big" style="color:var(--c-free)">${n(['free'])}</div><ul>` +
      li(n(['free']), 'PR prêtes, voie libre') + li(n(['ordered']), 'PR prêtes, à passer dans l\'ordre') +
      bigConvoys.map(([r, s]) => li(s, 'en convoi dans ' + esc(r))).join('') + `</ul><a class="go" href="#pr">Voir les convois</a></div>` +
    `<div class="card" style="border-top-color:var(--v-phantom)"><h3>Ce qui cloche</h3><div class="big" style="color:var(--v-phantom)">${(phantom ? 1 : 0) + (alerts ? 1 : 0) + (late.length ? 1 : 0) + (gapsBackup ? 1 : 0)}</div><ul>` +
      (phantom ? li(phantom, 'dépôts dont l’hébergeur refuse de lancer la CI') : '') + (late.length ? li(late.length, 'dépôts fusionnés mais pas appliqués ici') : '') +
      (alerts ? li(alerts, 'alertes ouvertes du moteur') : '') + (gapsBackup ? li(gapsBackup, 'manques dans les sauvegardes') : '') +
      `</ul><a class="go" href="#ci">Voir la CI</a> <a class="go" href="#exploitation" style="margin-top:0">Voir l'exploitation</a></div>`;

  // flow: the pipeline
  const merged = sum(Object.values(D.flow || {}).map(sum));
  const ahead = sum(wag.map(w => w.ahead || 0)), notApplied = sum(late.map(lateNum));
  const stages = [[n(['branch']), 'Poussé sans PR', 'branches', 'stuck'], [n(HELD), 'PR retenues', 'PR', 'stuck'], [n(READY), 'PR prêtes', 'PR', ''],
    [merged, 'Fusionné', 'PR en 7 jours', 'moving'], [ahead, 'Attend une release', 'commits', 'stuck'], [notApplied, 'Pas appliqué ici', 'commits', 'stuck']];
  const worst = Math.max(...stages.slice(0, 2).map(s => s[0]));
  document.getElementById('pipe').innerHTML = stages.map(([v, l, u, k], i) =>
    `<div class="stage ${k === 'moving' ? 'moving' : (k === 'stuck' && i < 2 && v === worst && v ? 'stuck' : '')}"><div class="n">${i === 3 && (D.flow_unread || []).length ? '≥ ' : ''}${esc(Number(v).toLocaleString('fr-FR'))}</div><div class="l">${esc(l)}</div><div class="u">${esc(u)}</div></div>`).join('');
  document.getElementById('pipenote').textContent = (topHolds[0] ? `Le plus gros bouchon : ${topHolds[0][1]} PR derrière un seul geste (${topHolds[0][0]}). ` : '') +
    'Les unités changent le long de la chaîne : des branches, puis des PR, puis des commits.' +
    ((D.flow_unread || []).length ? ` Fusions non lues en entier : ${D.flow_unread.join(', ')}.` : '');

  // flow: one line per repo
  const per = {};
  const at = r => (per[sh(r)] ||= {repo: sh(r), b: 0, held: 0, ready: 0, merged: 0, ahead: 0, late: 0});
  for (const r of rows) { const p = at(r.repo); if (r.cat === 'branch') p.b++; else if (HELD.includes(r.cat)) p.held++; else p.ready++; }
  for (const [r, v] of Object.entries(D.flow || {})) at(r).merged = sum(v);
  for (const w of wag) at(w.repo).ahead = w.ahead || 0;
  for (const l of late) at(l.name).late = lateNum(l);
  const all = Object.values(per).sort((a, b) => (b.held + b.ready + b.merged) - (a.held + a.ready + a.merged));
  const cols = [['b', 'Sans PR', '--c-branch'], ['held', 'Retenues', '--c-hold'], ['ready', 'Prêtes', '--c-free'], ['merged', 'Fusions 7 j', '--accent'], ['ahead', 'Attend release', '--s-gesture'], ['late', 'Pas appliqué', '--v-none']];
  const mx = Object.fromEntries(cols.map(([k]) => [k, Math.max(1, ...all.map(p => p[k]))]));
  let showAll = false;
  function grid() {
    const q = document.getElementById('fluxfilter').value.trim().toLowerCase();
    const list = all.filter(p => !q || p.repo.toLowerCase().includes(q)), cut = showAll || q ? list : list.slice(0, 20);
    document.getElementById('fluxgrid').innerHTML = '<tr><th>Dépôt</th>' + cols.map(([, l]) => `<th>${l}</th>`).join('') + '</tr>' + cut.map(p =>
      `<tr><td>${esc(p.repo)}</td>` + cols.map(([k, , c]) => p[k] ? `<td><span class="bub" style="background:var(${c});width:${4 + Math.round(14 * Math.sqrt(p[k] / mx[k]))}px;height:${4 + Math.round(14 * Math.sqrt(p[k] / mx[k]))}px"></span><span class="num">${esc(Number(p[k]).toLocaleString('fr-FR'))}</span></td>` : '<td><span class="zero">·</span></td>').join('') + '</tr>').join('');
    document.getElementById('fluxmore').innerHTML = cut.length < list.length ? `${cut.length} dépôts sur ${list.length}, les plus actifs. <button class="chip" id="fluxall">Tout afficher</button>` : `${list.length} dépôts`;
    const b = document.getElementById('fluxall'); if (b) b.onclick = () => { showAll = true; grid(); };
  }
  document.getElementById('fluxfilter').addEventListener('input', grid);
  grid(); route();
})();
</script>
"""


def build(page_html: str) -> str:
    import json
    s = page_html
    for opening, view in SECTIONS:
        assert s.count(opening) == 1, f"page.html changed: {opening[:50]!r}"
        s = s.replace(opening, opening.replace("<section", f'<section data-v="{view}"', 1))
    s = s.replace("</style>", CSS + "</style>", 1)
    assert s.count("<main>") == 1 and s.count("</main>") == 1 and s.count('<h1 id="title"></h1>') == 1
    s = s.replace("<main>", '<div class="shell"><nav class="side" id="nav" aria-label="Vues"></nav><main>', 1)
    s = s.replace('<h1 id="title"></h1>', '<h1><span id="viewtitle"></span> <span class="mock">maquette</span></h1>'
                                          '<span id="title" hidden></span>', 1)
    head_end = s.index("</div>", s.index('<div class="meta" id="meta">')) + len("</div>")
    head_end = s.index("</div>", head_end) + len("</div>")   # the closing tag of .head
    s = s[:head_end] + HOME + s[head_end:]
    s = s.replace("</main>", "</main></div>", 1)
    return s.replace("</body>", JS.replace("__VIEWS__", json.dumps(VIEWS, ensure_ascii=False)) + "</body>", 1)
