// Vigie's page: one read of its own server (/api/readings: what the collectors left as files), drawn as views.
// Nothing here calls a code host. The readings name private repositories, so the page keeps none of them on the device:
// with the server off it says so and shows nothing old.
import { departuresBoard } from "/departures.js";
import { arrivalsBoard } from "/arrivals.js";
import { flightsBoard } from "/flights.js";
import { versionsBoard } from "/versions.js";
import { trendsBoard } from "/trends.js";
import { doorsBoard } from "/doors.js";

const FILES = { tower: "les PR", coverage: "la couverture de la CI", release_train: "le train de release", runners: "la charge de la CI", security: "les protections", ops: "l'exploitation", sessions: "les sessions", dependencies: "les dépendances", engine: "le moteur", tokens: "les jetons", inventory: "l'inventaire", doors: "les portes ouvertes", machine: "la charge de la machine", departures: "le tableau des départs", bottlenecks: "le classement des goulots", trends: "les tendances" };

// What went wrong in the last collection, in sentences: empty when nothing did.
const passAt = (s) => new Date(s).toLocaleString("fr-FR", { dateStyle: "medium", timeStyle: "short" });
function passTrouble(K) {
  if (!K) return "";
  const long = new Set(K.too_long || []);
  const at = (p) => (p.step ? `, pendant ${p.step}` : "");
  return (K.stopped ? ` La collecte commencée le ${passAt(K.started)} s'est arrêtée avant la fin${at(K)}.` : "") +
    (K.cut_short ? ` La collecte précédente, commencée le ${passAt(K.cut_short.started)}, s'est arrêtée avant la fin${at(K.cut_short)}.` : "") +
    ((K.failed || []).length ? ` La dernière collecte a échoué sur : ${K.failed.map((f) => f + (long.has(f) ? " (arrêté, trop long)" : "")).join(", ")}.` : "");
}

// What waits for the owner: the Console's figure and the way to its list, never the list (Vigie holds none of it).
async function waiting() {
  const w = await fetch("/api/waiting", { cache: "no-store" }).then((r) => (r.ok ? r.json() : null)).catch(() => null);
  const told = (tag, cls, text) => Object.assign(document.createElement(tag), { className: cls, textContent: text });
  const read = w && w.state === "read", n = read ? w.total : 0, b = read ? w.bands : {};
  const by = [[b.now, "maintenant"], [b.week, "cette semaine"], [b.later, "plus tard"]].filter(([c]) => c).map(([c, l]) => `${c} ${l}`).join(", ");
  const why = !w ? "Le serveur de Vigie ne répond pas." : w.state === "off" ? "La Console ne répond pas : démarre-la pour voir le nombre et la liste." : "La Console n'a pas encore donné de nombre.";
  for (const el of document.querySelectorAll("[data-waiting]")) {
    el.replaceChildren(told("div", "big", read ? `${n}${w.sure ? "" : " ?"}` : "?"),
      told("p", "say", !read ? why : (n ? `chose${n > 1 ? "s" : ""} t'attend${n > 1 ? "ent" : ""}` : "Rien ne t'attend") + (by ? ` : ${by}` : "") + "."));
    if (read && !w.sure) el.append(told("p", "note", "Nombre à vérifier : la dernière lecture de la Console est incomplète."));
    if (w && /^https?:/.test(w.url)) el.append(Object.assign(told("a", "go", "Ouvrir la liste dans la Console"), { href: w.url }));
  }
}

function start(D) {
  D.title = "Vigie";
  const label = Object.fromEntries(D.cats), color = k => `var(--c-${k})`;
  const state = { cat: null, repo: null };
  const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
// a link goes to a web address only: a reading is data from a code host, and its `url` could hold any scheme
const href = u => /^https?:\/\//i.test(String(u)) ? esc(u) : '#';
  const short = r => r.split('/').pop();
  const days = d => d < 1 ? Math.max(1, Math.round(d * 24)) + ' h' : Math.round(d) + ' j';

  function counts(rows) { const c = {}; for (const r of rows) c[r.cat] = (c[r.cat] || 0) + 1; return c; }

  function render() {
    const rows = D.rows, c = counts(rows);
    document.getElementById('title').textContent = D.title;
    document.getElementById('bar').innerHTML = D.cats.filter(([k]) => c[k]).map(([k, l]) =>
      `<button data-cat="${k}" style="flex:${c[k]};background:${color(k)}" title="${esc(l)} : ${c[k]}" aria-label="${esc(l)} : ${c[k]}"></button>`).join('');
    document.getElementById('legend').innerHTML = D.cats.filter(([k]) => c[k]).map(([k, l]) =>
      `<button class="chip" data-cat="${k}" aria-pressed="${state.cat === k}"><i style="background:${color(k)}"></i>${esc(l)} <span class="num">${c[k]}</span></button>`).join('');

    const holds = {};
    for (const r of rows) if (r.cat === 'hold') (holds[r.why] ||= []).push(r);
    const gp = document.getElementById('gestes-panel'); gp.hidden = !Object.keys(holds).length;
    document.getElementById('gestes').innerHTML = Object.entries(holds).sort((a, b) => b[1].length - a[1].length).map(([why, rs]) => {
      const t = {}; for (const r of rs) t[r.then] = (t[r.then] || 0) + 1;
      return `<div class="geste"><span class="n">${rs.length}</span><span class="what">${esc(why)}</span><span class="then">Ensuite : ` +
        D.cats.filter(([k]) => t[k]).map(([k, l]) => `<span><i style="background:${color(k)}"></i>${t[k]} ${esc(l.toLowerCase())}</span>`).join('') + '</span></div>';
    }).join('');
    const flow = D.flow || {}, fmax = Math.max(1, ...Object.values(flow).flat());
    const spark = r => { const v = flow[r]; if (!v) return '<span class="zero">·</span>';
      return `<span class="spark" title="fusions par jour sur 7 jours : ${v.join(', ')}">` + v.map(x => `<b class="${x ? '' : 'z'}" style="height:${Math.max(1, Math.round(21 * Math.sqrt(x / fmax)))}px"></b>`).join('') +
        `</span> <span class="num">${v.reduce((a, b) => a + b, 0)}</span>`; };

    const repos = [...new Set(rows.map(r => r.repo))].map(r => [r, rows.filter(x => x.repo === r)]).sort((a, b) => b[1].length - a[1].length);
    const cats = D.cats.filter(([k]) => c[k]);
    document.getElementById('grid').innerHTML = '<tr><th>Dépôt</th>' + cats.map(([k, l]) => `<th class="cat"><i style="background:${color(k)}"></i>${esc(l)}</th>`).join('') + '<th>Ouvertes</th><th style="text-align:right">Fusions, 7 jours</th></tr>' +
      repos.map(([r, rs]) => { const rc = counts(rs); return `<tr><td><button data-repo="${esc(r)}" style="background:transparent;color:var(--ink);font-family:var(--sans);text-align:left;${state.repo === r ? 'font-weight:600;text-decoration:underline' : ''}">${esc(short(r))}</button></td>` +
        cats.map(([k]) => rc[k] ? `<td><button data-repo="${esc(r)}" data-cat="${k}" style="background:${color(k)}">${rc[k]}</button></td>` : '<td><span class="zero">·</span></td>').join('') +
        `<td class="num">${rs.length}</td><td class="flow">${spark(r)}</td></tr>`; }).join('');

    const T = D.train;
    document.getElementById('train-panel').hidden = !T;
    if (T) {
      const sl = Object.fromEntries(T.states);
      document.getElementById('train').innerHTML = T.wagons.map(w =>
        `<div class="geste" style="border-left-color:var(--s-${w.state});grid-template-columns:150px 1fr"><span class="repo" style="font-family:var(--mono);font-size:12.5px;grid-row:1/3;align-self:center">${w.url ? `<a href="${href(w.url)}" style="color:var(--ink);text-decoration:none">${esc(short(w.repo))}</a>` : esc(short(w.repo))}<br><span style="color:var(--muted)">${esc(w.tag || '')}</span></span>` +
        `<span class="what" style="color:var(--s-${w.state})">${esc(sl[w.state] || w.state)}</span><span class="then">${esc(w.why)}</span></div>`).join('');
      document.getElementById('trainmeta').innerHTML = T.pins.map(p => `Épingle « ${esc(p.name)} » : ${esc(p.pinned || '?')}, dernier tag ${esc(p.latest || '?')}` + (p.behind ? `, <span class="warn">${p.behind} version(s) de retard</span>` : p.state === 'unread' ? ', non lue' : ', à jour')).join(' · ') +
        ` · <span class="num">${T.untagged}</span> dépôts ne posent aucun tag de version`;
    }

    const R = D.runners;
    document.getElementById('run-panel').hidden = !R;
    if (R) {
      const mn = m => m >= 90 ? (m / 60).toFixed(1).replace('.', ',') + ' h' : Math.round(m) + ' min';
      const big = (v, l) => `<div><div class="num" style="font-size:24px;font-weight:500;line-height:1.1">${v}</div><div class="meta">${l}</div></div>`;
      const pm = Math.max(1, ...R.total.per_day);
      document.getElementById('runhead').innerHTML = big(mn(R.total.minutes), 'de calcul') + big(R.total.jobs, 'jobs') +
        big(Math.round(R.total.wait_p90) + ' s', 'd\'attente pour 1 job sur 10') + big(R.refused, 'passes refusées par l’hébergeur') +
        `<div><span class="spark" style="height:34px;gap:3px">` + R.total.per_day.map((x, i) => `<b class="${x ? '' : 'z'}" style="width:14px;height:${Math.max(1, Math.round(33 * x / pm))}px" title="${esc(R.days[i])} : ${mn(x)}"></b>`).join('') +
        `</span><div class="meta">minutes par jour, du ${esc(R.days[0].slice(5))} au ${esc(R.days[R.days.length - 1].slice(5))}</div></div>`;
      document.getElementById('rungrid').innerHTML = '<tr><th>Les jobs les plus lourds</th><th>Machines</th><th>Passes</th><th>Médiane</th><th style="text-align:right">Total</th></tr>' +
        R.heaviest.map(h => `<tr><td>${esc(short(h.repo))} · ${esc(h.job)}</td><td>${esc(h.pool)}</td><td class="num">${h.runs}</td><td class="num">${mn(h.median)}</td><td class="num" style="text-align:right">${mn(h.minutes)}</td></tr>`).join('');
      document.getElementById('runmeta').innerHTML = 'Par dépôt : ' + R.repos.filter(r => r.minutes >= 1).map(r => `${esc(short(r.repo))} <span class="num">${mn(r.minutes)}</span>`).join(' · ') +
        (R.unread.length ? '<br>Ce que ce relevé ne voit pas : ' + R.unread.map(u => `${esc(u.name)} (${esc(u.note)})`).join(' ; ') : '');
    }

    const O = D.ops;
    document.getElementById('ops-panel').hidden = !O;
    if (O) {
      const oc = {gap: '--v-phantom', late: '--v-none', unknown: '--c-draft', ok: '--v-verified'};
      document.getElementById('opshead').textContent = 'Fusionné, appliqué, sauvegardé' + (O.machine ? ' : vu depuis ' + O.machine : '');
      document.getElementById('ops').innerHTML = O.areas.map(([a, l]) => {
        const cn = O.counts[a] || {}, lines = O.lines.filter(x => x.area === a && x.state !== 'ok');
        const body = a === 'alerts'
          ? lines.map(x => `<div class="oline" style="border-left-color:var(${oc[x.state]})"><b>${esc(x.name)}</b><br><span class="meta">${esc(x.why)}</span></div>`).join('') + O.alerts.map(x => `<div class="oline" style="border-left-color:var(${x.level === 'error' || x.level === 'critical' ? '--v-phantom' : '--v-none'})"><b>${esc(x.project || '')}</b> ${esc(x.subject || '')}<br><span class="meta">${esc(x.level || '')}, depuis ${days(x.since_days || 0)}</span></div>`).join('')
          : lines.map(x => `<div class="oline" style="border-left-color:var(${oc[x.state]})"><b>${esc(x.name)}</b><br><span class="meta">${esc(x.why)}</span></div>`).join('');
        return `<div><div style="font-weight:600;margin-bottom:4px">${esc(l)}</div><div class="meta" style="margin-bottom:8px">` +
          O.states.filter(([k]) => cn[k]).map(([k, sl]) => `<span style="color:var(${oc[k]})">${cn[k]} ${esc(sl.toLowerCase())}</span>`).join(' · ') + `</div>${body}</div>`;
      }).join('') + ((O.nodes || []).length ? `<div><div style="font-weight:600;margin-bottom:8px">Nœuds du cluster${O.cluster ? ' ' + esc(O.cluster) : ''}, à l'instant</div><table style="font-size:13px"><tr><th>Nœud</th><th>État</th><th>Processeur</th><th>Mémoire</th></tr>` +
        O.nodes.map(x => `<tr><td>${esc(x.name)}</td><td style="color:var(${x.ready ? (x.schedulable === false ? '--v-none' : '--v-verified') : '--v-phantom'})">${x.ready ? (x.schedulable === false ? 'prêt, fermé aux pods' : 'prêt') : 'pas prêt'}</td><td class="num">${x.cpu_pct == null ? '·' : x.cpu_pct + ' %'}</td><td class="num">${x.mem_pct == null ? '·' : x.mem_pct + ' %'}</td></tr>`).join('') + '</table></div>' : '');
    }

    const S = D.security;
    document.getElementById('sec-panel').hidden = !S;
    if (S) {
      const miss = {}; for (const r of S.repos) for (const [c, v] of Object.entries(r.cells)) if (v.state === 'gap' || v.state === 'alert') miss[c] = (miss[c] || 0) + 1;
      const open = S.repos.reduce((a, r) => a + r.alerts, 0);
      document.getElementById('seclegend').innerHTML = `<span class="chip" style="cursor:default"><span class="dot alert"></span>ouvert <span class="num">${open}</span></span>` +
        `<span class="chip" style="cursor:default"><span class="dot gap"></span>manque</span><span class="chip" style="cursor:default"><span class="dot look"></span>à regarder</span>` +
        `<span class="chip" style="cursor:default"><span class="dot ok"></span>en place</span><span class="chip" style="cursor:default"><span class="dot"></span>inconnu</span>`;
      document.getElementById('secgrid').innerHTML = '<tr><th>Dépôt</th>' + S.checks.map(([k, l]) => `<th class="cat">${esc(l)}<br><span class="num">${miss[k] || 0}</span> sans</th>`).join('') + '<th>Manques</th></tr>' +
        S.repos.map(r => `<tr><td><a href="${href(r.url)}" style="color:var(--ink);text-decoration:none">${esc(short(r.repo))}</a></td>` +
          S.checks.map(([k]) => { const v = r.cells[k] || {state: 'na', why: ''}; return `<td><span class="dot ${esc(v.state)}" title="${esc(v.why)}" aria-label="${esc(v.state + ' : ' + v.why)}"></span></td>`; }).join('') +
          `<td class="num">${r.gaps}</td></tr>`).join('');
      const rd = {optimistic: ['La matrice dit mieux que la mesure', '--v-phantom'], pessimistic: ['La mesure dit mieux que la matrice', '--v-stale'],
        now_measured: ['Mesuré pour la première fois', '--v-declared'], undeclared: ['Absent de la matrice', '--v-none'], unread: ['Rien de mesuré', '--v-none'], agrees: ['D\'accord', '--v-verified']};
      const dl = {present: 'en place', partial: 'partiel', absent: 'absent', unknown: 'inconnu'};
      const M = S.matrix || [];
      document.getElementById('matgrid').innerHTML = M.length ? '<tr><th>Contrôle</th><th>La matrice dit</th><th>Mesuré dans les dépôts</th><th style="text-align:left">Lecture</th></tr>' +
        M.map(m => { const [l, c] = rd[m.reading] || [m.reading, '--muted']; const me = m.measured || {};
          return `<tr><td style="white-space:normal;min-width:260px;text-align:left"><span class="num" style="color:var(--muted)">${esc(m.control)}</span><br>${esc(m.text)}</td><td>${esc(dl[m.declared] || m.declared || '·')}</td>` +
            `<td class="num">${me.present || 0} en place · ${me.absent || 0} absent · ${me.unknown || 0} inconnu</td><td style="text-align:left;color:var(${c});white-space:normal">${esc(l)}</td></tr>`; }).join('') : '';
      document.getElementById('matmeta').textContent = S.matrix_error ? 'Comparaison non faite : ' + S.matrix_error : M.length ? '' : 'Comparaison non faite : aucune matrice configurée.';
    }

    // dependencies: every link read between projects. An overview of who feeds the most, then one project at a
    // time: what it depends on to its left, who depends on it to its right. A link runs from the provider.
    const G = D.dependencies;
    document.getElementById('dep-panel').hidden = !G;
    if (G) {
      const sc = {waits: '--v-phantom', together: '--accent', drift: '--c-hold', free: '--v-verified', unknown: '--c-draft'};
      const sl = Object.fromEntries(G.states || []), kl = Object.fromEntries(G.kinds || []);
      const nodes = G.nodes || [], links = G.links || [], cn = G.counts || {}, byId = Object.fromEntries(nodes.map(n => [n.id, n]));
      const name = id => (byId[id] || {}).label || id, plural = (n, s, p) => `${n} ${n > 1 ? p || s + 's' : s}`;
      const R = G.release;
      document.getElementById('depsay').textContent =
        `${plural(cn.nodes || 0, 'projet')}, ${plural(cn.links || 0, 'lien relevé', 'liens relevés')}. ` +
        (R ? (cn.waits ? `${plural(cn.waits, 'projet attend', 'projets attendent')} la prochaine release de ${R.provider}. ` : `Aucun n’attend la prochaine release de ${R.provider}. `) : '') +
        `${plural(cn.together || 0, 'lien oblige', 'liens obligent')} à bouger ensemble, ${plural(cn.drift || 0, 'copie est', 'copies sont')} en retard sans retenir personne, ` +
        `${plural(cn.alone || 0, 'projet n’a', 'projets n’ont')} aucun lien relevé.`;
      document.getElementById('deplegend').innerHTML = (G.states || []).filter(([k]) => cn[k]).map(([k, l]) =>
        `<span class="chip" style="cursor:default"><i style="background:var(${sc[k]})"></i>${esc(l)} <span class="num">${esc(cn[k])}</span></span>`).join('');
      const fmax = Math.max(1, ...nodes.map(n => n.feeds));
      const seg = id => { const by = {}; for (const x of links) if (x.from === id) by[x.state] = (by[x.state] || 0) + 1;
        return (G.states || []).filter(([k]) => by[k]).map(([k, l]) => `<b style="flex:${by[k]};background:var(${sc[k]})" title="${esc(l)} : ${by[k]}"></b>`).join(''); };
      let focus = location.hash.startsWith('#dependances/') ? decodeURIComponent(location.hash.slice(13)) : '';
      if (!byId[focus]) focus = R && byId[R.provider.toLowerCase()] ? R.provider.toLowerCase() : (nodes[0] || {}).id || '';
      const filter = document.getElementById('depfilter');
      function draw() {
        const q = filter.value.trim().toLowerCase();
        const list = nodes.filter(n => (n.feeds || n.needs) && (!q || n.label.toLowerCase().includes(q) || n.id.includes(q)));
        document.getElementById('depgrid').innerHTML = '<tr><th style="text-align:left">Projet</th><th style="text-align:left">Qui en dépend</th><th>Dépend de</th><th style="text-align:left">Ce qui le retient</th></tr>' +
          list.slice(0, q ? 60 : 14).map(n => `<tr${n.id === focus ? ' class="on"' : ''}><td style="text-align:left"><button class="linkish" data-dep="${esc(n.id)}">${esc(n.label)}</button></td>` +
            `<td style="text-align:left"><span class="segbar" style="width:${Math.max(n.feeds ? 6 : 0, Math.round(220 * n.feeds / fmax))}px">${seg(n.id)}</span> <span class="num">${esc(n.feeds || '·')}</span></td>` +
            `<td class="num">${esc(n.needs || '·')}</td><td style="text-align:left;color:var(${sc[n.held] || '--muted'})">${esc(n.held === 'none' ? '·' : sl[n.held] || n.held)}</td></tr>`).join('');
        document.getElementById('depmore').textContent = q ? `${list.length} projet(s) trouvés` : `Les ${Math.min(14, list.length)} projets les plus liés, sur ${list.length} qui ont un lien. Cherche un nom pour voir les autres.`;
        const needs = links.filter(x => x.to === focus), feeds = links.filter(x => x.from === focus);
        const rows = Math.max(needs.length, feeds.length, 1), row = 26, top = 16, H = top * 2 + rows * row, W = 860, cx = W / 2, xl = 250, xr = W - 250;
        const y = (i, n) => top + (rows - n) * row / 2 + i * row + row / 2;
        const edge = (x, x1, y1, x2, y2) => `<path d="M${x1},${y1} C${(x1 + x2) / 2},${y1} ${(x1 + x2) / 2},${y2} ${x2},${y2}" fill="none" stroke="var(${sc[x.state] || '--line'})" stroke-width="${(1.5 + Math.min(5, Math.sqrt(x.weight || 1) / 2)).toFixed(1)}" ${x.kind === 'pin' ? 'stroke-dasharray="5 4"' : ''} opacity=".85"><title>${esc(kl[x.kind] || x.kind)} : ${esc(x.detail)}</title></path>`;
        const node = (id, x, yy, anchor) => `<a href="#dependances/${encodeURIComponent(id)}"><text x="${x}" y="${yy + 4}" text-anchor="${anchor}" fill="var(--ink)">${esc(name(id))}</text></a>`;
        document.getElementById('deptitle').textContent = byId[focus] ? `${name(focus)} : ${needs.length ? 'dépend de ' + needs.length : 'ne dépend de rien de relevé'}, ${feeds.length ? feeds.length + ' en dépendent' : 'personne n’en dépend'}` : '';
        document.getElementById('depgraph').innerHTML = byId[focus] ? `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Ce dont ${esc(name(focus))} dépend, et qui en dépend" style="width:100%;max-width:${W}px;height:auto;font:13px var(--sans)">` +
          needs.map((x, i) => edge(x, xl + 8, y(i, needs.length), cx - 70, H / 2) + `<circle cx="${xl + 8}" cy="${y(i, needs.length)}" r="4" fill="var(${sc[x.state]})"/>` + node(x.from, xl, y(i, needs.length), 'end')).join('') +
          feeds.map((x, i) => edge(x, cx + 70, H / 2, xr - 8, y(i, feeds.length)) + `<circle cx="${xr - 8}" cy="${y(i, feeds.length)}" r="4" fill="var(${sc[x.state]})"/>` + node(x.to, xr, y(i, feeds.length), 'start')).join('') +
          `<rect x="${cx - 70}" y="${H / 2 - 17}" width="140" height="34" rx="6" fill="var(--panel)" stroke="var(--ink)"/><text x="${cx}" y="${H / 2 + 5}" text-anchor="middle" fill="var(--ink)" style="font-weight:600">${esc(name(focus))}</text>` +
          (needs.length ? `<text x="${xl}" y="11" text-anchor="end" fill="var(--muted)" style="font-size:11px">CE DONT IL DÉPEND</text>` : '') +
          (feeds.length ? `<text x="${xr}" y="11" text-anchor="start" fill="var(--muted)" style="font-size:11px">QUI EN DÉPEND</text>` : '') + '</svg>' : '';
        const when = s => { const h = (Date.now() - new Date(String(s).replace(/(T\d\d:\d\d)([+-]|Z)/, '$1:00$2')).getTime()) / 36e5; return isFinite(h) ? (h < 1 ? 'à l’instant' : h < 48 ? 'il y a ' + Math.round(h) + ' h' : 'il y a ' + Math.round(h / 24) + ' j') : ''; };
        const line = (x, other, verb) => `<div class="oline" style="border-left-color:var(${sc[x.state]})"><b>${esc(verb)} ${esc(name(other))}</b> <span class="meta">${esc(kl[x.kind] || x.kind)} · ${esc(sl[x.state] || x.state)}</span><br><span class="meta">${esc(x.detail)} · lu dans ${esc(x.source)}, ${esc(when(x.at))}</span></div>`;
        const hold = needs.filter(x => x.state === 'waits' || x.state === 'together');
        document.getElementById('deplinks').innerHTML = (byId[focus] ? `<p style="margin:10px 0">${hold.length
          ? `<b>${esc(name(focus))}</b> ne peut pas avancer seul sur ${plural(hold.length, 'lien')} : ${hold.map(x => esc(name(x.from))).join(', ')}.`
          : `<b>${esc(name(focus))}</b> peut avancer sans attendre personne${needs.some(x => x.state === 'drift') ? ', avec des copies en retard à remonter quand il veut' : ''}.`}</p>` : '') +
          needs.map(x => line(x, x.from, 'dépend de')).join('') + feeds.map(x => line(x, x.to, 'alimente')).join('');
      }
      filter.addEventListener('input', draw);
      document.getElementById('dep-panel').addEventListener('click', e => { const b = e.target.closest('[data-dep]'); if (b) location.hash = '#dependances/' + encodeURIComponent(b.dataset.dep); });
      window.addEventListener('hashchange', () => { if (location.hash.startsWith('#dependances/')) { const f = decodeURIComponent(location.hash.slice(13)); if (byId[f]) { focus = f; draw(); } } });
      draw();
      document.getElementById('depmeta').textContent = (G.unread || []).length ? 'Ce qui n’est pas lu : ' + G.unread.join(' ; ') + '.' : '';
    }

    // the engine at work: its release, what its guards did, who calls it, its health. Put together from readings
    // other views already show; only the guards' week and the main branch's checks are its own (engine.json).
    const E = D.engine, ER = (D.dependencies || {}).release;
    document.getElementById('eng-panel').hidden = !(E || ER);
    if (E || ER) {
      const who = ER ? ER.provider : short(E.repo || '');
      const fr = v => esc(Number(v || 0).toLocaleString('fr-FR'));
      const st = (v, l, hot) => `<div class="stage${hot ? ' stuck' : ''}"><div class="n">${esc(v)}</div><div class="l">${esc(l)}</div></div>`;
      const wagon = (D.train ? D.train.wagons : []).find(w => short(w.repo).toLowerCase() === String(who).toLowerCase());
      const pins = (D.train ? D.train.pins : []);
      const engLines = (D.ops ? D.ops.lines : []).filter(l => l.kind === 'engine');
      const here = engLines.find(l => !/épingl/i.test(l.name));
      document.getElementById('enghead').textContent = 'Le moteur' + (who ? ' (' + who + ')' : '') + ' : de son code à ce qui tourne ici';
      document.getElementById('engrail').innerHTML =
        (ER ? st(ER.files, 'fichiers changés depuis le dernier tag') : '') +
        (wagon ? st(wagon.ahead || 0, 'commits en attente de release', (wagon.ahead || 0) > 0) + st(wagon.tag || '?', 'dernier tag') : '') +
        pins.map(p => st(p.pinned || '?', p.name, p.behind > 0)).join('') +
        (here ? st((/\d+\.\d+\.\d+/.exec(here.why) || ['?'])[0], 'installé sur cette machine', here.state !== 'ok') : '');
      const calls = (D.dependencies ? D.dependencies.links : []).filter(x => x.kind === 'calls' && x.from === String(who).toLowerCase());
      const waits = calls.filter(x => x.state === 'waits').length;
      const copies = (D.dependencies ? D.dependencies.links : []).filter(x => x.kind === 'pin' && x.from === String(who).toLowerCase());
      const late = copies.filter(x => x.state === 'drift').length;
      document.getElementById('engsay').innerHTML = (D.dependencies
        ? (waits ? `<span style="color:var(--v-phantom)">${esc(waits)} projet(s) attendent la prochaine release</span> : une commande qu’ils appellent change.`
          : '<span style="color:var(--v-verified)">Aucun projet n’attend la prochaine release</span> : aucune commande appelée ne change.') : '') +
        (wagon ? ' ' + esc(wagon.why) + '.' : '') + (here && here.state !== 'ok' ? ` <span style="color:var(--c-hold)">${esc(here.why)}.</span>` : '');
      const li = (b, t, c) => `<li><b${c ? ` style="color:var(${c})"` : ''}>${b}</b><span>${t}</span></li>`;
      const G2 = E && E.guards, RF = D.sessions && D.sessions.queue && D.sessions.queue.refusals;
      document.getElementById('engflow').innerHTML = '<ul class="facts">' +
        (G2 ? li(fr(G2.runs), `passages de ses gardes en ${esc(E.days)} jours`) +
          li(fr(G2.slow), `passages de plus de ${esc(G2.slow_s)} s`, G2.slow ? '--c-hold' : '') +
          G2.slowest.slice(0, 3).map(r => li(fr(r.slow), `lents sur « ${esc(r.category)} » (${esc(r.hook)}), jusqu’à ${esc(Math.round(r.max_s || 0))} s`)).join('')
          : li('?', 'ses gardes : non lues')) +
        (RF ? li(fr(RF.total), `refus de ses gardes en ${esc(RF.days)} jours` + (RF.by.length ? ', dont ' + RF.by.slice(0, 3).map(p => `${esc(p.project === '(other folders)' ? 'hors projets' : p.project)} ${fr(p.n)}`).join(', ') : '')) : li('?', 'refus de ses gardes : non lus')) +
        (D.sessions && D.sessions.queue ? li(fr(D.sessions.queue.total), 'entrées qu’il tient pour toi, tous projets compris') : '') + '</ul>';
      const cmax = Math.max(1, ...calls.map(x => x.weight || 0));
      document.getElementById('engusers').innerHTML = calls.length ? '<ul class="facts">' + calls.slice().sort((a, b) => b.weight - a.weight).map(x =>
        li(fr(x.weight), `<i class="ebar" style="width:${Math.max(3, Math.round(110 * x.weight / cmax))}px;background:var(${x.state === 'waits' ? '--v-phantom' : '--accent'})"></i><a href="#dependances/${encodeURIComponent(x.to)}" style="color:var(--ink)">${esc(x.to)}</a>`)).join('') + '</ul>' +
        `<p class="note">Commandes du moteur appelées par projet.${copies.length ? ` ${esc(copies.length)} dépôts en gardent une copie, dont ${esc(late)} en retard.` : ''}</p>`
        : '<p class="meta">Aucun appel relevé : lancer la collecte des dépendances.</p>';
      const M = E && E.main, O = D.ops;
      const sched = (O ? O.lines : []).filter(l => l.kind === 'schedule'), schedBad = sched.filter(l => l.state !== 'ok').length;
      document.getElementById('enghealth').innerHTML = '<ul class="facts">' +
        (M ? li(M.state === 'green' ? '✓' : M.state === 'red' ? fr(M.failure) : M.state === 'running' ? '…' : '·',
          M.state === 'green' ? `sa branche ${esc(E.branch)} est verte (${esc(M.success)} vérifications)` : M.state === 'red' ? `vérification(s) en échec sur ${esc(E.branch)} : ${M.failing.map(esc).join(', ')}`
            : M.state === 'running' ? `vérifications en cours sur ${esc(E.branch)}` : `aucune vérification lancée sur ${esc(E.branch)}`,
          M.state === 'green' ? '--v-verified' : M.state === 'red' ? '--v-phantom' : '') : li('?', 'sa branche principale : non lue')) +
        (O ? li(fr(O.alerts.length), 'alertes ouvertes, les plus graves', O.alerts.length ? '--v-phantom' : '') +
          li(fr((O.counts.backup || {}).gap || 0), 'manques dans les sauvegardes', (O.counts.backup || {}).gap ? '--c-hold' : '') +
          li(sched.length ? fr(schedBad) : '?', sched.length ? `tâche(s) planifiée(s) en défaut sur ${esc(sched.length)}` : 'tâches planifiées : non lues', schedBad ? '--c-hold' : '') : li('?', 'alertes et sauvegardes : non lues')) + '</ul>';
      document.getElementById('engmeta').textContent = ((E && E.errors) || []).join(' · ');
    }

    // the inventory: what is supposed to run, where, and whether it does, the units reached from outside first
    const V = D.inventory;
    document.getElementById('inv-panel').hidden = !V;
    if (V) {
      const vc = {gap: '--v-phantom', late: '--c-hold', unknown: '--c-draft', ok: '--v-verified'};
      const xl = {internet: 'Internet', vpn: 'VPN', lan: 'Réseau local', local: 'Cette machine', unknown: 'Inconnue'};
      const vs = Object.fromEntries((V.states || []).map(s => [s.id, s.label])), cn = V.counts || {}, units = V.units || [];
      const pick = {on: '', exposure: '', state: ''};
      const big = (v, l, c) => `<div><div class="num" style="font-size:24px;font-weight:500;line-height:1.1${c ? ';color:var(' + c + ')' : ''}">${esc(v)}</div><div class="meta">${esc(l)}</div></div>`;
      const bs = cn.by_state || {};
      document.getElementById('invhead').innerHTML = V.missing ? '' :
        big(cn.units || 0, 'unités déclarées') + big(cn.exposed_not_ok || 0, 'exposées et pas en ordre', cn.exposed_not_ok ? '--v-phantom' : '') +
        big(bs.gap || 0, 'absentes ou en panne', bs.gap ? '--v-phantom' : '') + big(bs.late || 0, 'en retard de version', bs.late ? '--c-hold' : '') +
        big(bs.unknown || 0, 'non lues') + big(bs.ok || 0, 'en ordre', '--v-verified');
      const chips = (key, counts, label) => Object.entries(counts || {}).filter(([, n]) => n).map(([k, n]) =>
        `<button class="chip" data-inv="${key}" data-val="${esc(k)}" aria-pressed="${pick[key] === k}">${esc(label(k))} <span class="num">${esc(n)}</span></button>`).join('');
      function draw() {
        document.getElementById('invfilters').innerHTML = V.missing ? '' :
          '<span class="meta">Machine</span> ' + chips('on', cn.by_machine, k => k) + '<span class="meta" style="margin-left:10px">Exposition</span> ' + chips('exposure', cn.by_exposure, k => xl[k] || k) +
          '<span class="meta" style="margin-left:10px">État</span> ' + chips('state', bs, k => vs[k] || k);
        const shown = units.filter(u => (!pick.on || u.on === pick.on) && (!pick.exposure || u.exposure === pick.exposure) && (!pick.state || (u.running || {}).state === pick.state));
        document.getElementById('invgrid').innerHTML = shown.length ? '<tr><th style="text-align:left">Unité</th><th style="text-align:left">Où</th><th style="text-align:left">Exposition</th><th style="text-align:left">État</th><th style="text-align:left">Ce qui est lu</th></tr>' +
          shown.slice(0, 120).map(u => { const r = u.running || {}; return `<tr><td style="text-align:left;white-space:normal"><b style="font-weight:500">${esc(u.name || u.id)}</b><br><span class="meta">${esc(u.kind || '')}${u.deployer ? ' · ' + esc(u.deployer) : ''}${u.stage ? ' · ' + esc(u.stage) : ''}</span></td>` +
            `<td style="text-align:left">${esc(u.on || '')}</td>` +
            `<td style="text-align:left${u.exposure === 'internet' ? ';font-weight:600' : ''}">${esc(xl[u.exposure] || u.exposure || '')}${u.via && u.via !== 'none' ? `<br><span class="meta">par ${esc(u.via)}</span>` : ''}</td>` +
            `<td style="text-align:left;color:var(${vc[r.state] || '--muted'});font-weight:500">${esc(vs[r.state] || r.state || '')}</td>` +
            `<td style="text-align:left;white-space:normal;font-size:12.5px;color:var(--muted)">${esc(r.why || '')}${u.wanted && u.wanted.ref ? ` · voulu : ${esc(u.wanted.ref)}` : ''}</td></tr>`; }).join('')
          : '';
        document.getElementById('invmore').textContent = V.missing ? 'Aucun inventaire réglé : clé « inventory » des réglages de la collecte.'
          : `${shown.length} unité(s) sur ${units.length}` + (shown.length > 120 ? ', les 120 premières affichées' : '') + '. Les unités joignables depuis Internet viennent en premier.' + (V.from === 'hub' ? ' État calculé par le hub.' : ' État calculé par la collecte de Vigie.');
      }
      document.getElementById('inv-panel').addEventListener('click', e => { const b = e.target.closest('[data-inv]'); if (!b) return;
        pick[b.dataset.inv] = pick[b.dataset.inv] === b.dataset.val ? '' : b.dataset.val; draw(); });
      draw();
      document.getElementById('invextra').innerHTML =
        ((V.undeclared || []).length ? '<h3 class="sub">Tourne sans être déclaré</h3>' + V.undeclared.map(u => `<div class="oline" style="border-left-color:var(--c-hold)"><b>${esc(u.name)}</b> <span class="meta">${esc(u.on || '')}</span><br><span class="meta">${esc(u.why || '')}</span></div>`).join('') : '') +
        ((V.problems || []).length ? '<h3 class="sub">Problèmes de l’inventaire lui-même</h3>' + V.problems.map(p => `<div class="oline" style="border-left-color:var(--v-phantom)">${esc(typeof p === 'string' ? p : JSON.stringify(p))}</div>`).join('') : '') +
        ((V.unread || []).length ? '<h3 class="sub">Ce que l’inventaire ne lit pas</h3>' + V.unread.map(u => `<div class="oline"><b>${esc(u.what)}</b>${u.why ? `<br><span class="meta">${esc(u.why)}</span>` : ''}</div>`).join('') : '');
    }

    // the bottlenecks: another tool's ranking, drawn as it is, each with its remedy and who carries it
    const B = D.bottlenecks || {state: 'unset'}, by = id => document.getElementById(id);
    by('botsay').textContent = B.state === 'unset' ? 'Aucun classement réglé : nommer son fichier dans data/vigie.json, clé « bottlenecks ».'
      : B.state === 'unread' ? 'Le classement est réglé, mais son fichier est absent ou illisible.' : B.kept.length ? '' : 'Aucun goulot dans ce qui a pu être mesuré.';
    if (B.state === 'read') {
      const fam = {speed: 'Vitesse et ressources', projects: 'Apps et CI des projets', flow: 'Flux de travail', cost: 'Tokens et coût'};
      const its = {todo: 'à faire', doing: 'en cours', blocked: 'bloqué', done: 'déjà fermé', dropped: 'abandonné'};
      const lost = f => f.lost_h >= 0.05 ? (Math.round(f.lost_h * 10) / 10).toLocaleString('fr-FR') + ' h' : '';
      by('bothead').textContent = 'Ce qui ralentit le plus' + (B.host ? ' : vu depuis ' + B.host : '');
      by('botlist').innerHTML = B.kept.map((f, i) =>
        `<div class="oline" style="margin-top:12px;border-left-color:var(${f.goal_name ? '--v-phantom' : '--c-hold'})"><b>${i + 1}. ${esc(f.title)}</b> <span class="meta">${esc(fam[f.family] || f.family || '')}</span>` +
        (f.goal_name ? `<br><span style="color:var(--v-phantom)">Bloque un jalon en cours : ${esc(f.goal_name)}</span>` : '') +
        `<br>${esc(f.measure || '')}` + (lost(f) ? `<br><span class="meta">Environ <span class="num">${esc(lost(f))}</span> par semaine ${esc(f.lost_is || 'd’attente, toutes sessions cumulées')}</span>` : '') +
        `<br><b style="font-weight:600">Remède :</b> ${esc(f.remedy || 'à trouver')}` +
        `<br><span class="meta">${f.item ? `Suivi par ${esc(f.item)}${its[f.item_status] ? ' (' + its[f.item_status] + ')' : ''}` : 'Pas encore au backlog'}</span></div>`).join('');
      const seen = B.projects.filter(p => p.speed.length).length;
      by('botmeta').textContent = `Mesuré sur ${B.window_days || '?'} jours.` + (B.projects.length ? ` Vitesse connue pour ${seen} lignes sur ${B.projects.length} de la liste des projets.` : '') + ' Classement fait par un autre outil : Vigie le montre, elle ne le calcule pas.';
      by('botothers-panel').hidden = !B.others.length;
      by('botothers').innerHTML = '<tr><th style="text-align:left">Goulot</th><th style="text-align:left">Mesure</th><th>Par semaine</th></tr>' + B.others.map(f =>
        `<tr><td style="text-align:left;white-space:normal">${esc(f.title)}${f.aside ? ' <span class="meta">(écarté)</span>' : ''}</td><td style="text-align:left;white-space:normal;font-size:12.5px;color:var(--muted)">${esc(f.measure || '')}</td><td class="num">${esc(lost(f) || '·')}</td></tr>`).join('');
      by('botblind-panel').hidden = !B.unread.length;
      by('botblind').innerHTML = B.unread.map(u => `<div class="oline"><b>${esc(u.what)}</b><br><span class="meta">${esc(u.why)}</span></div>`).join('');
    }

    // the machine under load: the last day by hour, the test runs and whether each still works, the heaviest families
    const MA = D.machine;
    document.getElementById('mac-panel').hidden = !MA;
    if (MA) {
      const big = (v, l, c) => `<div><div class="num" style="font-size:24px;font-weight:500;line-height:1.1${c ? ';color:var(' + c + ')' : ''}">${esc(v)}</div><div class="meta">${esc(l)}</div></div>`;
      const num = x => String(x).replace('.', ','), pct = x => x == null ? '·' : Math.round(x) + ' %', go = mb => mb >= 1024 ? num((mb / 1024).toFixed(1)) + ' Go' : Math.round(mb || 0) + ' Mo';
      const age = m => m < 60 ? m + ' min' : m < 2880 ? Math.round(m / 60) + ' h' : Math.round(m / 1440) + ' j';
      const lim = MA.limits || {}, N = MA.now, H = MA.history, cn = MA.counts || {}, runs = MA.runs;
      document.getElementById('machead').textContent = 'La charge de cette machine' + (MA.machine ? ' : ' + MA.machine : '');
      document.getElementById('macnow').innerHTML =
        (N ? big(pct(N.cpu), 'du processeur', N.cpu >= lim.cpu ? '--c-hold' : '') + big(pct(N.mem), 'de la mémoire réservée', N.mem >= lim.mem ? '--v-phantom' : '') +
          big(N.free_mb == null ? '·' : go(N.free_mb), 'de mémoire vive libre') + big(N.processes ?? '·', 'programmes ouverts') : '') +
        (runs ? big(cn.working || 0, 'tests au travail') + big((cn.stuck || 0) + (cn.alone || 0), 'à regarder', cn.stuck || cn.alone ? '--c-hold' : '') : '');
      const chart = (key, title, limit, color) => {
        const said = H.hours.map(h => `${new Date(h.until).toLocaleTimeString('fr-FR', {hour: '2-digit', minute: '2-digit'})} : ${pct(h[key])}`);
        return `<div><div style="font-weight:600;margin-bottom:6px">${title}</div><div class="hours" role="img" aria-label="${esc(title + ', heure par heure. ' + said.join(' ; '))}">` +
          H.hours.map((h, i) => `<b class="${h[key] == null ? 'z' : ''}" style="height:${h[key] == null ? 2 : Math.max(2, h[key])}%${h[key] >= limit ? ';background:var(' + color + ')' : ''}" title="${esc(said[i])}"></b>`).join('') +
          `</div><div class="meta" style="display:flex;justify-content:space-between"><span>il y a ${H.hours.length} h</span><span>en couleur : ${esc(limit)} % et plus</span><span>maintenant</span></div></div>`;
      };
      document.getElementById('machours').innerHTML = H ? chart('cpu', 'Processeur, valeur médiane', lim.cpu, '--c-hold') + chart('mem', 'Mémoire réservée, au plus haut', lim.mem, '--v-phantom') : '';
      document.getElementById('macmeta').innerHTML = (H ? `Sur la période : processeur à ${esc(lim.cpu)} % ou plus pendant <span class="num">${esc(H.cpu_high_pct)} %</span> du temps relevé, mémoire à ${esc(lim.mem)} % ou plus pendant <span class="num">${esc(H.mem_high_pct)} %</span>. ` +
        `Au plus haut : <span class="num">${pct(H.mem_max)}</span> de mémoire réservée${H.processes_max ? ` et <span class="num">${esc(H.processes_max)}</span> programmes` : ''}. Une heure sans barre n’a pas été relevée. ` : '') + (MA.errors || []).map(e => `<span class="warn">${esc(e)}</span>`).join(' · ');
      const sl = Object.fromEntries(MA.states || []), sc = {alone: '--v-phantom', stuck: '--c-hold', working: '--v-verified'};
      document.getElementById('macruns').innerHTML = (runs || []).length ? '<tr><th style="text-align:left">Quoi</th><th style="text-align:left">État</th><th>Depuis</th><th>Programmes</th><th>Mémoire</th><th>Numéro</th></tr>' +
        runs.map(r => `<tr><td style="text-align:left">${esc(r.label)}</td><td style="text-align:left;color:var(${sc[r.state] || '--muted'})">${esc(sl[r.state] || r.state)}</td><td class="num">${esc(age(r.age_min))}</td><td class="num">${esc(r.processes)}</td><td class="num">${go(r.ram_mb)}</td><td class="num">${esc(r.pid)}</td></tr>`).join('') : '';
      document.getElementById('macrunmeta').textContent = runs === null ? '' : (runs.length ? '« Semble bloqué » : lancé depuis longtemps et aucun usage du processeur pendant le relevé. « Son lanceur n’est plus là » : le programme qui l’a lancé est fermé, ce qui arrive aussi quand on détache un test exprès. ' : 'Aucun test en cours au moment du relevé. ') +
        'Vigie n’arrête rien : c’est à toi de voir.';
      const ext = MA.extensions || [], el = {used: 'Sert', unused: 'Semble inutile', unknown: 'Usage pas encore lu'}, ec = {used: '--v-verified', unused: '--c-hold', unknown: '--c-draft'};
      document.getElementById('macext-panel').hidden = !ext.length;
      document.getElementById('macext').innerHTML = '<tr><th style="text-align:left">Extension</th><th style="text-align:left">Usage</th><th>Copies ouvertes</th><th>Mémoire</th><th>Appels</th><th>Dernier appel</th></tr>' +
        ext.map(x => `<tr><td style="text-align:left">${esc(x.name)}</td><td style="text-align:left;color:var(${ec[x.state] || '--muted'})">${esc(el[x.state] || x.state)}</td><td class="num">${esc(x.copies)}</td><td class="num">${go(x.ram_mb)}</td><td class="num">${esc(x.calls ?? '·')}</td><td class="num">${x.last ? esc(new Date(x.last + 'T12:00:00').toLocaleDateString('fr-FR', {day: 'numeric', month: 'short'})) : '·'}</td></tr>`).join('');
      document.getElementById('macextmeta').textContent = `Chaque session ouvre sa propre copie. « Semble inutile » : aucun appel en ${MA.unused_days || 30} jours. La mémoire est une estimation haute, une partie étant partagée entre les copies. Vigie ne désactive rien.`;
      const fam = N ? N.families : [];
      document.getElementById('macfam-panel').hidden = !fam.length;
      document.getElementById('macfam').innerHTML = '<tr><th style="text-align:left">Famille</th><th>Programmes</th><th>Processeur</th><th>Mémoire</th></tr>' +
        fam.map(f => `<tr><td style="text-align:left">${esc(f.name)}</td><td class="num">${esc(f.count)}</td><td class="num">${esc(num(f.cpu))} %</td><td class="num">${go(f.ram_mb)}</td></tr>`).join('');
    }

    // sessions in parallel: what the engine says, kept and sorted by the collector
    const X = D.sessions;
    document.getElementById('ses-panel').hidden = !X;
    if (X) {
      const big = (v, l, c) => `<div><div class="num" style="font-size:24px;font-weight:500;line-height:1.1${c ? ';color:var(' + c + ')' : ''}">${esc(v)}</div><div class="meta">${esc(l)}</div></div>`;
      const sl = Object.fromEntries(X.states || []), sc = {running: '--c-free', idle: '--c-hold', stale: '--c-draft'};
      const quiet = m => m == null ? '·' : m < 60 ? m + ' min' : m < 2880 ? Math.round(m / 60) + ' h' : Math.round(m / 1440) + ' j';
      const gone = s => (s.prs || []).filter(p => p.open === false).length;
      const cn = X.counts || {}, all = X.sessions || [], full = all.filter(s => s.live && s.ctx_pct >= 80).length;
      document.getElementById('seshead').innerHTML = X.sessions === null ? '' :
        big(cn.live || 0, 'sessions vivantes') + big(cn.running || 0, 'travaillent', '--c-free') + big(cn.blocked || 0, 'se disent bloquées', cn.blocked ? '--c-conflict' : '') +
        big(full, 'à plus de 80 % de leur contexte', full ? '--c-hold' : '') + big(cn.stale || 0, 'silencieuses');
      document.getElementById('sesgrid').innerHTML = X.sessions === null ? '' :
        '<tr><th style="text-align:left">Session</th><th>État</th><th>Silence</th><th>Contexte</th><th style="text-align:left">Ce qu’elle tient</th></tr>' +
        all.map(s => `<tr${s.live ? '' : ' class="dim"'}><td style="text-align:left;white-space:normal;min-width:220px">${esc(s.title || '(sans titre)')}` +
          (s.parent ? `<br><span class="meta">lancée par ${esc(s.parent)}</span>` : '') + `</td>` +
          `<td><span class="state" style="color:var(${s.blocked ? '--c-conflict' : sc[s.state] || '--muted'})">${esc(s.blocked ? 'Bloquée' : sl[s.state] || s.state)}</span></td>` +
          `<td class="num">${esc(quiet(s.quiet_min))}</td>` +
          `<td class="num">${s.ctx_pct == null ? '·' : `<span style="color:var(${s.ctx_pct >= 80 ? '--c-hold' : '--muted'})">${esc(Math.round(s.ctx_pct))} %</span>`}</td>` +
          `<td style="text-align:left;white-space:normal;font-size:12.5px">` +
          (s.prs || []).filter(p => p.open !== false).map(p => `<a class="tag" href="${href(p.url)}">${esc(short(p.repo))}#${esc(p.number)}</a>`).join('') +
          (gone(s) ? `<span class="tag item">${esc(gone(s))} PR fusionnée${gone(s) > 1 ? 's' : ''} ou fermée${gone(s) > 1 ? 's' : ''}</span>` : '') +
          ((s.items || []).length ? `<span class="tag item" title="${esc(s.items.join('\n'))}">${esc(s.items.length)} item${s.items.length > 1 ? 's' : ''}</span>` : '') + `</td></tr>`).join('');
      document.getElementById('sesmeta').textContent = (X.errors || []).join(' · ') ||
        `Vivante : a bougé depuis moins de ${Math.round(((X.settings || {}).live_minutes || 0) / 60)} h et n'a pas terminé. ${cn.ended || 0} terminées ne sont pas listées.`;
      const cap = (X.settings || {}).per_repo || 0, rmax = Math.max(cap, 1, ...(X.repos || []).map(r => r.n));
      document.getElementById('sesrepos').innerHTML = (X.repos || []).length ? (X.repos || []).map(r =>
        `<div class="pile"><span class="repo">${esc(short(r.repo))}</span><span class="track"><b style="width:${Math.round(100 * r.n / rmax)}%;background:var(${r.over ? '--c-conflict' : '--accent'})"></b>` +
        (cap ? `<i style="left:${Math.round(100 * cap / rmax)}%" title="plafond : ${esc(cap)} sessions"></i>` : '') + `</span>` +
        `<span class="num">${esc(r.n)}</span><span class="meta" title="${esc(r.sessions.join('\n'))}">${esc(r.n)} session${r.n > 1 ? 's' : ''}, ${esc(r.prs)} PR${r.over ? ' : au-dessus du plafond de ' + esc(cap) : ''}</span></div>`).join('')
        : '<p class="meta">Aucune session vivante n’a de PR ouverte.</p>';
      // The lots (open pull requests) of each repository against the ceiling its owner wrote: whole, then per zone of files.
      const L = X.lots || {state: 'unset', repos: []};
      const lotRow = (repo, x, first) => { const m = Math.max(x.cap || 0, x.lots, 1);
        return `<div class="pile"><span class="repo" title="${esc(repo)}">${first ? esc(short(repo)) : ''}</span><span class="track"><b style="width:${Math.round(100 * x.lots / m)}%;background:var(${x.over ? '--c-conflict' : '--accent'})"></b>` +
          (x.cap != null ? `<i style="left:${Math.round(100 * x.cap / m)}%" title="plafond : ${esc(x.cap)}"></i>` : '') + `</span><span class="num">${esc(x.lots)}</span>` +
          `<span class="meta">${esc(x.name ? 'zone « ' + x.name + ' »' : 'tout le dépôt')} : ${esc(x.lots)} lot${x.lots > 1 ? 's' : ''}` +
          (x.cap_state === 'unread' ? ', plafond illisible : on ne sait pas s’il est dépassé' : x.cap == null ? ', pas de plafond' : `, plafond ${esc(x.cap)}` + (x.over ? ` : ${esc(x.over)} de trop` : '')) + `</span></div>`; };
      document.getElementById('seslots').innerHTML = L.state === 'unset' ? '' :
        '<h3 class="sub">Lots ouverts par dépôt, face à leur plafond</h3>' + (L.state === 'unread'
          ? '<p class="meta">Les lots n’ont pas pu être lus : la commande réglée n’a pas répondu.</p>'
          : (L.repos.length ? L.repos.map(r => r.read
              ? r.rows.map((x, i) => lotRow(r.repo, x, i === 0)).join('')
              : `<div class="pile"><span class="repo">${esc(short(r.repo))}</span><span class="track"></span><span class="num">?</span><span class="meta">non lu : on ne sait pas s’il est sous son plafond</span></div>`).join('')
            + '<p class="meta" style="margin:8px 0 0">Un lot est une PR ouverte, brouillon compris. Les plafonds ne sont pas tenus ici : ils viennent de la commande réglée.</p>'
            : '<p class="meta">Aucun dépôt n’a de plafond écrit.</p>'));
      document.getElementById('sesshared').innerHTML = (X.shared || []).length ? '<h3 class="sub">Tenu par plusieurs sessions à la fois</h3>' + X.shared.map(h =>
        `<div class="oline" style="border-left-color:var(--c-conflict)"><b>${esc(h.what)}</b> <span class="meta">${esc(h.kind === 'pr' ? 'PR' : 'item')}</span><br><span class="meta">${h.sessions.map(esc).join(' · ')}</span></div>`).join('') : '';
    }

    const C = D.coverage;
    document.getElementById('cov-panel').hidden = !C;
    if (C) {
      const vc = {}; for (const r of C.repos) vc[r.verdict] = (vc[r.verdict] || 0) + 1;
      const vs = C.verdicts.filter(([k]) => vc[k]);
      const SIGN = {phantom: '✕', none: '∅', declared: '◌', stale: '◷', verified: '✓'};
      document.getElementById('covbar').innerHTML = vs.map(([k, l]) => `<span style="flex:${vc[k]};background:var(--v-${k})" title="${esc(l)} : ${vc[k]}"></span>`).join('');
      document.getElementById('covlegend').innerHTML = vs.map(([k, l]) => `<span class="chip" style="cursor:default"><i class="sign" style="color:var(--v-${k})">${SIGN[k] || ''}</i>${esc(l)} <span class="num">${vc[k]}</span></span>`).join('');
      const word = {runs: 'tourne', phantom: 'refusée', declared: 'déclarée', none: '·', unknown: '?'};
      // a reason many repositories share is said once, above the table: «  N workflow(s) … : <the host's words> ; … »
      const told = r => { const m = /^(.*?) : (.+?)(?: ; (.*))?$/.exec(r.why || ''); return m ? {head: m[1], said: m[2], tail: m[3] || ''} : null; };
      const saidBy = {}; for (const r of C.repos) { const t = told(r); if (t) saidBy[t.said] = (saidBy[t.said] || 0) + 1; }
      const common = Object.entries(saidBy).filter(([, n]) => n >= 3).sort((a, b) => b[1] - a[1]);
      const rest = r => { const t = told(r); return t && common.some(([w]) => w === t.said) ? [t.head, t.tail].filter(Boolean).join(' ; ') : r.why; };
      document.getElementById('covcommon').innerHTML = common.map(([w, n]) =>
        `<div class="oline" style="border-left-color:var(--v-phantom)"><b>${esc(n)} dépôts, une seule cause, à régler chez l’hébergeur</b><br><span class="meta">${esc(w)}</span></div>`).join('');
      document.getElementById('covgrid').innerHTML = '<tr><th>Dépôt</th>' + C.kinds.map(([, l]) => `<th>${esc(l)}</th>`).join('') + '</tr>' +
        C.repos.map(r => `<tr><td><i class="sign" style="color:var(--v-${esc(r.verdict)})">${SIGN[r.verdict] || ''}</i><a href="${href(r.url)}">${esc(short(r.repo))}</a></td>` +
          C.kinds.map(([k]) => `<td><span class="kc ${esc(r.kinds[k])}">${word[r.kinds[k]] || esc(r.kinds[k])}</span></td>`).join('') + '</tr>' +
          (rest(r) ? `<tr class="whyrow"><td class="why" colspan="${C.kinds.length + 1}">${esc(rest(r))}</td></tr>` : '')).join('');
    }

    const shown = rows.filter(r => (!state.cat || r.cat === state.cat) && (!state.repo || r.repo === state.repo));
    document.getElementById('listhead').innerHTML = (state.cat || state.repo)
      ? `${shown.length} PR · ${[state.cat && label[state.cat], state.repo && short(state.repo)].filter(Boolean).map(esc).join(' · ')} <button class="chip" data-clear="1" style="margin-left:8px;text-transform:none;letter-spacing:0">Tout afficher</button>`
      : 'Toutes les PR';
    document.getElementById('list').innerHTML = D.cats.map(([k, l]) => {
      const conv = k === 'ordered';
      const rs = shown.filter(r => r.cat === k).sort((a, b) => conv ? (b.convoy_size - a.convoy_size || a.convoy - b.convoy || a.rank - b.rank)
        : (a.why.localeCompare(b.why) || a.repo.localeCompare(b.repo) || b.age - a.age));
      if (!rs.length) return '';
      let last = null;
      return `<div class="group"><h3><i style="background:${color(k)}"></i>${esc(l)} <span class="num meta">${rs.length}</span></h3>` + rs.map(r =>
        (conv && r.convoy !== last ? (last = r.convoy, `<p class="convoy">${r.convoy_size > 1 ? `Convoi de ${r.convoy_size} dans ${esc(short(r.repo))}, à fusionner dans cet ordre` : `Seule prête dans ${esc(short(r.repo))}, les PR qu'elle croise sont retenues ailleurs`}</p>`) : '') +
        `<div class="row" style="border-left-color:${color(k)}"><span class="repo">${conv && r.convoy_size > 1 ? `<span class="rank">${r.rank}.</span>` : ''}${esc(short(r.repo))}${r.number ? ' #' + esc(r.number) : ''}</span>` +
        (r.url ? `<a href="${href(r.url)}">${esc(r.title)}</a>` : `<span>${esc(r.title)}</span>`) +
        `<span class="age" title="ouverte depuis ${days(r.age)}, dernière activité il y a ${days(r.idle)}">${days(r.age)}</span><span class="why">${esc(r.why)}</span></div>`).join('') + '</div>';
    }).join('');
  }

  document.addEventListener('click', e => {
    const b = e.target.closest('button'); if (!b) return;
    if (b.dataset.clear) { state.cat = state.repo = null; }
    else if (b.dataset.repo !== undefined || b.dataset.cat !== undefined) {
      const cat = b.dataset.cat || null, repo = b.dataset.repo || null;
      if (cat && repo) { state.cat = cat; state.repo = repo; }
      else if (cat) state.cat = state.cat === cat ? null : cat;
      else state.repo = state.repo === repo ? null : repo;
    } else return;
    render();
  });
  render();

  // the tokens: where each is deposited, since when, its end, and what its last use said (collect/tokens.py)
  (function () {
    const T = D.tokens;
    if (!T) return;
    document.getElementById('tok-panel').hidden = false;
    const COLOR = {refused: '--v-phantom', expired: '--v-phantom', soon: '--c-hold', failed: '--c-hold', untried: '--c-draft', unknown: '--c-draft', endless: '--c-draft', ok: '--c-free', auto: '--c-free'};
    const label = Object.fromEntries(T.states), ACC = {expired: 'Terminé', soon: 'À renouveler', unknown: 'Fin inconnue', endless: 'Sans fin', ok: 'Valable', auto: 'Se renouvelle seul'};
    const day = s => new Date(String(s).length === 10 ? s + 'T12:00:00' : s).toLocaleDateString('fr-FR', {dateStyle: 'medium'});
    const mark = (k, words, why) => `<span title="${esc(why || '')}" style="white-space:nowrap"><i class="dkey" style="background:var(${COLOR[k] || '--c-draft'})"></i>${esc(words)}</span>`;
    const end = r => (r.ends === 'never' ? 'sans fin' : r.ends ? `${esc(day(r.ends))}<div class="meta">${r.days < 0 ? 'passée' : r.days === 0 ? 'aujourd’hui' : `dans ${esc(r.days)} j`}</div>` : '<span class="meta">inconnue</span>') +
      (r.renew ? ` <a href="${href(r.renew)}" target="_blank" rel="noopener">Où le renouveler</a>` : '');
    const c = T.counts || {}, n = T.secrets.length, bad = (c.refused || 0) + (c.expired || 0);
    document.getElementById('toksum').textContent = !n ? 'Aucun secret trouvé dans les dépôts lus.' :
      `${n} secret${n > 1 ? 's' : ''} déposé${n > 1 ? 's' : ''}` + (bad ? `, dont ${bad} refusé${bad > 1 ? 's' : ''} ou terminé${bad > 1 ? 's' : ''}` : ', aucun refus vu') + (c.untried ? `, ${c.untried} pas encore essayé${c.untried > 1 ? 's' : ''} depuis le dépôt` : '') + '.';
    document.getElementById('tokgrid').innerHTML = !n ? '' : '<tr><th>État</th><th>Secret</th><th>Où</th><th>Déposé le</th><th>Dernier essai</th><th>Fin</th></tr>' + T.secrets.map(s =>
      `<tr><td>${mark(s.state, label[s.state] || s.state, s.why)}</td><td><b>${esc(s.name)}</b><div class="meta">${esc(s.why)}</div></td>` +
      `<td><a href="${href(s.url)}" target="_blank" rel="noopener">${esc(short(s.repo))}</a>${s.environment ? `<div class="meta">environnement ${esc(s.environment)}</div>` : ''}</td><td data-l="Déposé le">${esc(day(s.set_at))}</td>` +
      `<td data-l="Dernier essai">${s.try ? `<a href="${href(s.try.url)}" target="_blank" rel="noopener">${esc(s.try.workflow)}</a><div class="meta">${esc(passAt(s.try.at))}</div>` : '<span class="meta">aucun vu</span>'}</td><td data-l="Fin">${end(s)}</td></tr>`).join('');
    document.getElementById('accgrid').innerHTML = !T.accesses.length ? '' : '<tr><th>État</th><th>Accès</th><th>Service</th><th>Machine</th><th>Fin</th><th>Dépôts reliés</th></tr>' + T.accesses.map(a =>
      `<tr><td>${mark(a.state, ACC[a.state] || a.state)}</td><td><b>${esc(a.id)}</b></td><td data-l="Service">${esc(a.service)}</td><td data-l="Machine">${esc(a.machine)}</td><td data-l="Fin">${end(a)}</td><td data-l="Dépôts reliés">${a.deposits ? esc(a.deposits) : '<span class="zero">·</span>'}</td></tr>`).join('');
    document.getElementById('tokmeta').textContent = (T.accesses_set ? '' : 'Aucune liste d’accès n’est réglée (tokens.accesses) : les fins ne sont pas connues. ') +
      (T.errors.length ? T.errors.join(' ; ') + '. ' : '') + (T.unread.length ? 'Non lu : ' + T.unread.map(u => `${u.what} (${u.why})`).join(' ; ') + '. ' : '') +
      'Vigie ne voit jamais la valeur d’un jeton. Un refus se lit dans le journal du dernier job qui l’utilise ; si ce job emploie plusieurs accès, le refus peut venir d’un autre.';
  })();

  // ---- the app: navigation, home, flow
  (function () {
    const VIEWS = [["aujourd-hui", "Aujourd'hui"], ["flux", "Flux"], ["goulots", "Goulots"], ["tendances", "Tendances"], ["sessions", "Sessions"], ["pr", "Pull requests"], ["releases", "Releases"], ["versions", "Versions"], ["dependances", "Dépendances"], ["moteur", "Moteur"], ["ci", "CI"], ["securite", "Sécurité"], ["jetons", "Jetons"], ["exploitation", "Exploitation"], ["machine", "Machine"], ["inventaire", "Inventaire"], ["reglages", "Réglages"]];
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
    const T = D.tokens, tokBad = T ? sum(['refused', 'expired', 'soon'].map(k => (T.counts || {})[k] || 0)) : 0;
    const doorGaps = D.doors && D.doors.counts ? D.doors.counts.gap || 0 : 0;
    const badge = {jetons: [tokBad, true], pr: [n(HELD.concat(READY)), false], 'aujourd-hui': [sum(Object.values(holds)), true], releases: [wag.length, false],
      ci: [phantom, phantom > 0], exploitation: [alerts + late.length, false], inventaire: [D.inventory && D.inventory.counts ? D.inventory.counts.exposed_not_ok || 0 : 0, true], sessions: [D.sessions && D.sessions.counts ? D.sessions.counts.live || 0 : 0, false], securite: [(D.security ? sum(D.security.repos.map(r => r.alerts)) : 0) + doorGaps, doorGaps > 0]};
    nav.innerHTML = '<div class="brand">' + esc(D.title) + '</div>' + VIEWS.map(([k, l]) => {
      const b = badge[k]; return `<a href="#${k}" data-nav="${k}">${esc(l)}${b && b[0] ? `<span class="badge${b[1] ? ' hot' : ''}">${b[0]}</span>` : ''}</a>`; }).join('');
    // Each view says how old what it shows is, from its own readings: the oldest of them counts. A reading is a
    // photograph taken by the collectors, so an old one is said old, never shown as the present.
    const AT = {tower: D.at, coverage: D.coverage && D.coverage.at, release_train: D.train && D.train.at, runners: D.runners && D.runners.at,
      security: D.security && D.security.at, ops: D.ops && D.ops.at, sessions: D.sessions && D.sessions.at, dependencies: D.dependencies && D.dependencies.at, engine: D.engine && D.engine.at, inventory: D.inventory && D.inventory.at, doors: D.doors && !D.doors.missing ? D.doors.at : null, machine: D.machine && D.machine.at, tokens: T && T.at, bottlenecks: D.bottlenecks && D.bottlenecks.at, departures: D.departures && D.departures.at, trends: D.trends && D.trends.at};
    const USES = {flux: ['tower', 'release_train', 'ops', 'departures', 'inventory'], pr: ['tower'], releases: ['release_train'], versions: ['release_train', 'tower', 'coverage', 'inventory'], ci: ['coverage', 'runners'], securite: ['security', 'doors'], jetons: ['tokens'], exploitation: ['ops'], sessions: ['sessions'], dependances: ['dependencies'], moteur: ['engine', 'dependencies', 'release_train', 'ops'], inventaire: ['inventory'], machine: ['machine'], goulots: ['bottlenecks'], tendances: ['trends']};
    const date = s => new Date(String(s).replace(/(T\d\d:\d\d)Z$/, '$1:00Z'));
    const hours = k => (Date.now() - date(AT[k]).getTime()) / 36e5;
    const ago = h => h < 1 ? Math.max(1, Math.round(h * 60)) + ' min' : h < 48 ? Math.round(h) + ' h' : Math.round(h / 24) + ' j';
    const unread = D.sources.filter(s => s.error);
    const old = Object.keys(AT).filter(k => AT[k] && hours(k) >= 24);
    function meta(v) {
      const keys = (USES[v] || Object.keys(AT)).filter(k => AT[k]);
      const h = Math.max(0, ...keys.map(hours)), cls = h >= 24 ? ' stale' : h >= 6 ? ' old' : '';
      const detail = keys.map(k => `${FILES[k]} : ${date(AT[k]).toLocaleString('fr-FR', {dateStyle: 'medium', timeStyle: 'short'})}`).join('\n');
      document.getElementById('meta').innerHTML =
        `<span class="pill fresh${cls}" title="${esc(detail)}">Relevé il y a ${ago(h)}${h >= 24 ? ', périmé' : h >= 6 ? ', ancien' : ''}</span>` +
        (keys.includes('tower') ? `<span class="pill"><span class="num">${rows.length}</span> ouvertes</span>` +
          D.sources.filter(s => !s.error).map(s => `<span class="pill">${esc(s.name)} <span class="num">${esc(s.count)}</span></span>`).join('') : '') +
        (unread.length ? `<details class="unread"><summary class="pill">${unread.length} source${unread.length > 1 ? 's' : ''} non lue${unread.length > 1 ? 's' : ''}</summary><ul>` +
          unread.map(s => `<li><b>${esc(s.name)}</b> ${esc(s.error)}</li>`).join('') + '</ul></details>' : '');
    }
    function route() {
      const h = location.hash.split('/')[0];      // #view, or #view/what it is opened on
      const v = VIEWS.some(([k]) => '#' + k === h) ? h.slice(1) : VIEWS[0][0];
      meta(v);
      document.querySelectorAll('section[data-v]').forEach(s => s.classList.toggle('off', s.dataset.v !== v));
      nav.querySelectorAll('a').forEach(a => a.dataset.nav === v ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'));
      document.getElementById('viewtitle').textContent = VIEWS.find(([k]) => k === v)[1];
    }
    window.addEventListener('hashchange', route);

    // home: three questions
    const heldPr = sum(Object.values(holds));
    const li =(b, t) => `<li><b>${b}</b>${t}</li>`;
    document.getElementById('home').innerHTML =
      `<div class="card" style="border-top-color:var(--c-hold)"><h3>Ce qui t'attend</h3><div class="waiting" data-waiting></div>` +
        (heldPr ? `<ul>${li(heldPr, `PR retenue${heldPr > 1 ? 's' : ''} par un geste noté dans la collecte`)}</ul><a class="go" href="#pr" style="margin-top:0">Voir les PR retenues</a>` : '') + `</div>` +
      `<div class="card" style="border-top-color:var(--c-free)"><h3>Ce qui peut partir maintenant</h3><div class="big" style="color:var(--c-free)">${n(['free'])}</div><ul>` +
        li(n(['free']), 'PR prêtes, voie libre') + li(n(['ordered']), 'PR prêtes, à passer dans l\'ordre') +
        bigConvoys.map(([r, s]) => li(s, '<span title="Plusieurs PR du même dépôt, prêtes, qui se touchent : à fusionner l’une après l’autre">à la suite</span> dans ' + esc(r))).join('') + `</ul><a class="go" href="#pr">Voir les convois</a></div>` +
      `<div class="card" style="border-top-color:var(--v-phantom)"><h3>Ce qui cloche</h3><ul class="lead">` +
        (phantom ? li(phantom, 'dépôts dont l’hébergeur refuse de lancer la CI') : '') + (late.length ? li(late.length, 'dépôts fusionnés mais pas appliqués ici') : '') +
        (alerts ? li(alerts, 'alertes ouvertes du moteur') : '') + (gapsBackup ? li(gapsBackup, 'manques dans les sauvegardes') : '') +
        (doorGaps ? li(doorGaps, doorGaps > 1 ? 'portes ouvertes à fermer ou à déclarer' : 'porte ouverte à fermer ou à déclarer') : '') +
        (tokBad ? li(tokBad, tokBad > 1 ? 'jetons refusés ou à renouveler' : 'jeton refusé ou à renouveler') : '') +
        `</ul><a class="go" href="#ci">Voir la CI</a> <a class="go" href="#exploitation" style="margin-top:0">Voir l'exploitation</a>${tokBad ? ' <a class="go" href="#jetons" style="margin-top:0">Voir les jetons</a>' : ''}</div>`;
    const blind = unread.map(u => u.name + ' (source non lue)').concat(
      (D.missing || []).map(m => 'le relevé « ' + (FILES[m] || m) + ' » (absent)'),
      old.map(k => 'le relevé « ' + FILES[k] + ' » (vieux de ' + ago(hours(k)) + ')'),
      (D.runners ? D.runners.unread : []).map(u => u.name + ' (machines de CI non lues)'));
    const kfail = passTrouble(D.collect);
    document.getElementById('blind').textContent = (blind.length ? 'Ce que Vigie ne voit pas : ' + blind.join(' ; ') + '.' : 'Toutes les sources réglées ont répondu.') + kfail;
    document.getElementById('blind').classList.toggle('warn', !!kfail);

    // flow: the pipeline
    const merged = sum(Object.values(D.flow || {}).map(sum));
    const ahead = sum(wag.map(w => w.ahead || 0)), notApplied = sum(late.map(lateNum));
    const stages = [[n(['branch']), 'Poussé sans PR', 'branches', 'stuck'], [n(HELD), 'PR retenues', 'PR', 'stuck'], [n(READY), 'PR prêtes', 'PR', ''],
      [merged, 'Fusionné', 'PR en 7 jours', 'moving'], [ahead, 'Attend une release', 'commits', 'stuck'], [notApplied, 'Pas appliqué ici', 'commits', 'stuck']];
    const worst = Math.max(...stages.slice(0, 2).map(s => s[0]));
    document.getElementById('pipe').innerHTML = stages.map(([v, l, u, k], i) =>
      `<div class="stage ${k === 'moving' ? 'moving' : (k === 'stuck' && i < 2 && v === worst && v ? 'stuck' : '')}"><div class="n">${i === 3 && (D.flow_unread || []).length ? '≥ ' : ''}${esc(Number(v).toLocaleString('fr-FR'))}</div><div class="l">${esc(l)}</div><div class="u">${esc(u)}</div></div>`).join('');
    // the same chain, small, on the home: where the work is stuck is the first thing to see
    document.getElementById('homepipe').innerHTML = document.getElementById('pipe').innerHTML;
    document.getElementById('pipenote').textContent = (topHolds[0] ? `Le plus gros bouchon : ${topHolds[0][1]} PR derrière un seul geste (${topHolds[0][0]}). ` : '') +
      'Les unités changent le long de la chaîne : des branches, puis des PR, puis des commits.' +
      ((D.flow_unread || []).length ? ` Fusions non lues en entier : ${D.flow_unread.join(', ')}.` : '');

    // flow: the departures board, as a table or as an airport (departures.js)
    const board = departuresBoard({ short: sh });
    board.draw(D.departures);
    window.addEventListener('hashchange', () => board.open(true));
    // flow: the flights board, the versions that left and whether each is really out (flights.js)
    flightsBoard().draw(D.publications);
    // versions: per project, the next version, what it holds, what holds it, its tag, the machines (versions.js)
    versionsBoard().draw(D.versions);
    // trends: a few figures of each reading, day by day (trends.js)
    trendsBoard().draw(D.trends);
    // security: what can be reached from outside, against what was declared (doors.js)
    doorsBoard().draw(D.doors);
    // flow: the arrivals board, what runs on each machine against what should (arrivals.js)
    arrivalsBoard().draw(D.inventory, D.publications);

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
    grid(); route(); board.open(true); waiting();

    // The page follows the collectors: each minute it tells the ages again and asks its server whether a reading
    // changed. A new reading reloads the page on the same view; a server that does not answer changes nothing here.
    const stamp = d => [d.at, d.coverage && d.coverage.at, d.train && d.train.at, d.runners && d.runners.at, d.security && d.security.at, d.ops && d.ops.at, d.sessions && d.sessions.at, d.dependencies && d.dependencies.at, d.engine && d.engine.at, d.inventory && d.inventory.at, d.machine && d.machine.at, d.tokens && d.tokens.at, d.bottlenecks && d.bottlenecks.at].join('|');
    const seen = stamp(D);
    let depSeen = D.departures && D.departures.at;
    setInterval(() => {
      route();
      if (document.hidden) return;
      waiting();
      // While the board is in front, the server is asked to read it again once it is old (its setting: src/refresh.ts).
      if (location.hash.split('/')[0] === '#flux') fetch('/api/departures/refresh', { method: 'POST' }).catch(() => undefined);
      fetch('/api/readings', { cache: 'no-store' }).then(r => r.ok ? r.json() : null).then(d => {
        if (!d || !d.at) return;
        if (stamp(d) !== seen) { location.reload(); return; }
        // the board alone has changed: it is drawn again in place, the page keeps where it was
        if (d.departures && d.departures.at !== depSeen) { depSeen = AT.departures = d.departures.at; board.draw(d.departures); route(); }
      }).catch(() => undefined);
    }, 60000);
  })();
}

function nothing(why) {
  document.getElementById("viewtitle").textContent = "Vigie";
  document.getElementById("emptywhy").textContent = why;
  document.getElementById("empty").hidden = false;
  for (const s of document.querySelectorAll("section[data-v]")) s.classList.add("off");
}

fetch("/api/readings", { cache: "no-store" })
  .then((r) => (r.ok ? r.json() : Promise.reject(new Error("le serveur a répondu " + r.status))))
  .then((D) => {
    const missing = D.missing || [];
    const where = document.getElementById("where");
    where.textContent = missing.length
      ? "Relevés absents : " + missing.map((m) => FILES[m] || m).join(", ") + ". Les autres sont affichés."
      : "Tous les relevés sont là. Ils sont écrits par les scripts de collecte, jamais par cette app.";
    const K = D.collect;
    if (K) {
      where.textContent += (K.ended ? ` Dernière collecte terminée le ${passAt(K.ended)}${K.failed.length ? "" : ", sans échec"}.`
        : K.stopped ? "" : ` Une collecte est en cours depuis le ${passAt(K.started)}.`) + passTrouble(K);
      where.textContent += " Pour la planifier ou l'arrêter : python collect/schedule.py.";
    }
    if (missing.includes("tower")) {
      nothing("Le relevé des PR n'a pas encore été écrit. Lance la collecte (python collect/run_all.py), puis indique son dossier de sortie dans data/vigie.json, clé « readings », ou dans la variable VIGIE_READINGS.");
      return;
    }
    start(D);
  })
  .catch((e) => nothing("Le serveur de Vigie ne répond pas (" + e.message + "). Rien d'ancien n'est affiché : les relevés ne sont pas gardés sur cet appareil."));

// The kit draws the connection state in a corner of the page, when its UI is installed.
if (globalThis.hubui && globalThis.hubui.status) globalThis.hubui.status.mount({ health: "/api/health", keep: "/api/hub/keep" });

// The colours (the kit's /ui/look.js, the kit's ADR-2026-12-25-kit-look): day, night or auto, shared by the kit apps of this
// machine, and the app's palettes once web/look.json lists two or more, each with its rule in web/look.css.
if (globalThis.hubui && globalThis.hubui.look) globalThis.hubui.look.mount("#look").catch(() => undefined);

// The browser installs the app and opens it offline (the kit's ADR-028); a refusal (a browser without it) changes nothing.
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => undefined);

// The notifications: shown only where they can work (a secure page, a service worker, the server's key). The
// permission is asked from the click alone. Loaded apart, so the page works when the module is missing.
import("/kit/push.js")
  .then(async (push) => {
    if (!push.pushSupported()) return;
    const state = await push.pushState();
    if (!state.publicKey) return;
    const $ = (id) => document.getElementById(id);
    const show = async (note) => {
      const on = !!(await push.currentSubscription());
      $("push-state").textContent = note || (on ? "actives sur cet appareil" : push.permission() === "denied" ? "refusées dans ce navigateur" : "désactivées");
      $("push-on").hidden = on;
      $("push-off").hidden = !on;
      $("push-test").hidden = !on || !state.sending;
    };
    // Each button follows the kit's convention (hubui.act, kit/template/ui/hubui.js): busy from the click until the
    // browser and the server answer, the outcome written in place in the state line (role=status), ✓ or ✕ before it.
    const act = (id, fn, ok) => hubui.act($(id), fn, { status: $("push-state"), ok: () => show(ok), error: (e) => show(e.message) });
    act("push-on", () => push.subscribe({ label: navigator.platform || "" }));
    act("push-off", () => push.unsubscribe());
    act("push-test", () => push.sendTest(), "actives ; notification de test envoyée");
    await show();
    // It enters as everything the kit shows does (ui/motion.js, the kit's ADR-072), never a cold pop.
    if (window.hubui && window.hubui.enter) window.hubui.enter($("push"));
    else $("push").hidden = false;
  })
  .catch(() => undefined);

// The other ways to be told (the kit's ADR-2026-12-25-kit-alerts-and-ai-choice): ntfy, Telegram, a mail, and their setting on
// the app's own PC. The section stays hidden when the server offers none.
// An app that uses an AI lets its owner choose who provides it the same way: createAiChoice on the server
// (vendor/hub-web-kit/README.md, « The choice of a provider »), then mountAiChoice("#ai") from /kit/ai-choice.js here.
import("/kit/alerts.js").then(({ mountAlerts }) => mountAlerts("#alerts")).catch(() => undefined);

// A version that is out (the kit's ADR-2026-12-26-kit-update-notice): a band at the top, its news, « Mettre à jour et relancer ».
// The kit's server looks for it; nothing shows when the hub opens the app.
import("/kit/update.js").then(({ mountUpdate }) => mountUpdate({ app: "Vigie" })).catch(() => undefined);
