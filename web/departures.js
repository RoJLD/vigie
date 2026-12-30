// The departures board of the Flux view: one line per active repository, the stuck ones first, and per open pull request
// where its tests are. The same reading as a table, or as an airport (airport.js, loaded only when it is asked for).
// Every text of a reading goes through esc(), every link through href(): they come from the code host.
import { mergeDesk } from "/merges.js";

const esc = (s) => String(s).replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";");
const href = (u) => (/^https?:\/\//i.test(String(u)) ? esc(u) : "#");
const nb = (x, d = 0) => Number(x).toLocaleString("fr-FR", { maximumFractionDigits: d });
const dur = (m) => (m == null ? "?" : m < 1 ? "< 1 min" : m < 90 ? nb(m) + " min" : m < 2880 ? nb(m / 60, m < 600 ? 1 : 0) + " h" : nb(m / 1440) + " j");
const $ = (id) => document.getElementById(id);

const LANE = { stuck: ["■", "Bouchon"], watch: ["▲", "À surveiller"], ok: ["●", "Fluide"] };
const WHY = { no_room: "les tests attendent une place", long_tests: "les tests sont longs", same_files: "des PR prêtes changent les mêmes fichiers",
  grows: "il entre plus de PR qu’il n’en sort", slow: "les PR restent ouvertes longtemps, cause non mesurée" };
const PLANE = { free: "Libre", crossing: "En croise une autre", conflict: "En conflit", draft: "Brouillon" };
const TESTS = { green: ["✓", "Tests réussis"], red: ["✕", "Tests en échec"], running: ["◐", "Tests en cours"], queued: ["◌", "Attendent une machine"], none: ["–", "Rien de publié"], refused: ["–", "Tests refusés"] };
// The five planes, the smallest first (web/planes.js draws them).
const KIND = ["petit avion à hélice", "bimoteur à hélices", "moyen-courrier", "gros-porteur à deux ponts", "cargo géant"];
// The steps to the merge, in order; what each lacks when nothing says it.
const STEP = { quick: ["Tests rapides", "aucun résultat"], full: ["Tests complets", "aucun résultat"], review: ["Relecture", "pas encore relue"] };
const SAID = { ok: ["✓", "green", "réussis"], bad: ["✕", "red", "en échec"], run: ["◐", "running", "en cours"], wait: ["◌", "queued", "attendent une machine"], none: ["–", "none", ""] };
const PROTO = "Prototype : jamais proposée à la fusion.";
const LACKS = { draft: "sortir du brouillon", conflict: "régler le conflit", red: "réparer les tests", full: "les tests complets", review: "une relecture" };
const stepsOf = (p) => (p.steps ? Object.keys(STEP).filter((k) => p.steps[k] != null).map((k) => [k, SAID[p.steps[k]] ? p.steps[k] : "none"]) : []);
const stepWord = (k, v) => (v === "none" ? STEP[k][1] : k === "review" ? { ok: "relue sur ce commit", bad: "à corriger", run: "en cours", wait: "demandée" }[v] : SAID[v][2]);
const lacks = (p) => (p.prototype ? PROTO : p.missing == null ? "" : p.missing.length ? "Il manque : " + p.missing.map((m) => LACKS[m] || esc(m)).join(", ") + "." : "Prête : tests complets réussis et relue sur ce commit.");
const visOf = (r) => (r.fork ? "fork" : r.private == null ? "" : r.private ? "private" : "public");
const VIS = { public: "public", private: "privé", fork: "fork" };
const tag = (r) => { const v = visOf(r); return v ? `<span class="vis ${v}">${VIS[v]}${v === "fork" && r.private ? " privé" : ""}</span>` : ""; };
const sized = (p) => Number.isInteger(p.size) && p.lines != null;
const lines = (p) => `${p.sure ? "" : "environ "}${nb(p.lines)} ligne${p.lines > 1 ? "s" : ""}`;
const why = (r) => r.why.map((w) => WHY[w] || w).join(", ");

// ---- one pull request's tests, in words
function silence(p) {
  if (p.tests.partial) return "Trop de vérifications : toutes n’ont pas été lues.";
  if (p.tests.state === "refused") return "L’hébergeur refuse de lancer les tests de ce dépôt : on ne sait rien.";
  if (p.tests.state !== "none") return "";
  return "Aucun résultat publié : pas encore lancés, ou ce dépôt n’en a pas.";
}
const mark = (c) => (c.bad ? ["✕", "red"] : c.done >= c.total ? ["✓", "green"] : c.done || c.run ? ["◐", "running"] : ["–", "none"]);
function progress(c) {
  if (c.step) return `étape ${nb(c.done + 1)} sur ${nb(c.total)}`;
  const took = c.seconds == null ? "" : c.seconds < 60 ? `en ${nb(c.seconds)} s` : `en ${nb(c.seconds / 60)} min`;
  return c.total > 1 ? `${nb(c.done)} sur ${nb(c.total)}${c.bad ? `, ${nb(c.bad)} en échec` : ""}` : took;
}
const step = (c) => (c.step ? esc(c.step) + (Array.isArray(c.files) ? `, ${nb(c.files[0])} fichiers sur ${nb(c.files[1])}` : "") : "");
function category(c) {
  const m = mark(c), part = (n, k) => (n ? `<i class="t-${k}" style="width:${(n / Math.max(1, c.total)) * 100}%"></i>` : "");
  return `<div class="tcat"><span class="t-${m[1]}">${m[0]}</span><span>${esc(c.name)}</span><span>${progress(c)}</span>` +
    `<span class="tbar">${part(c.done - c.bad, "green")}${part(c.bad, "red")}${part(c.run, "running")}</span>${c.step ? `<small>${step(c)}</small>` : ""}</div>`;
}

export function departuresBoard({ short }) {
  let d = null, raw = null, view = "table", three = null, loading = null, moving = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let picked = { repo: "", number: 0 };
  const opened = new Set();
  // What this browser last chose; a browser that keeps nothing starts from the table.
  const keep = (k, v) => { try { localStorage.setItem(k, v); } catch { /* not kept */ } };
  const kept = (k) => { try { return localStorage.getItem(k); } catch { return null; } };
  if (kept("vigie.airport.move") === "no") moving = false;

  // Which repositories are shown: the archived ones only when asked for.
  const SHOW = [["public", "Publics"], ["private", "Privés"], ["fork", "Forks"], ["quiet", "Sans PR ouverte"], ["archived", "Archivés"]];
  const shown = Object.fromEntries(SHOW.map(([k]) => [k, (kept("vigie.departures.show." + k) || (k === "archived" ? "no" : "yes")) === "yes"]));
  const seenOf = (r) => { const v = visOf(r); return !v || shown[v]; };
  function cut() {
    if (!raw) return;
    const all = raw.others || [], n = { quiet: all.filter((r) => !r.archived).length, archived: all.filter((r) => r.archived).length };
    d = { ...raw, repos: raw.repos.filter(seenOf), others: all.filter((r) => seenOf(r) && (r.archived ? shown.archived : shown.quiet)) };
    for (const r of [...raw.repos, ...all]) if (!r.archived) { const v = visOf(r); n[v] = (n[v] || 0) + 1; }
    $("depshow").innerHTML = all.length ? '<span class="meta">Dépôts</span>' + SHOW.map(([k, l]) => `<button class="chip" data-show="${k}" aria-pressed="${shown[k]}">${l} <span class="num">${nb(n[k] || 0)}</span></button>`).join("") : "";
  }
  $("depshow").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-show]");
    if (!b) return;
    const k = b.dataset.show;
    shown[k] = !shown[k];
    keep("vigie.departures.show." + k, shown[k] ? "yes" : "no");
    paint(false);
    $("depshow").querySelector(`button[data-show="${k}"]`).focus();
  });

  // Asking for merges: off unless this machine's setting names the folder (merges.js).
  const desk = mergeDesk({ short, find: (repo, number) => raw && raw.repos.find((r) => r.repo === repo)?.prs.find((p) => p.number === number),
    onChange: () => { $("depzone").hidden = !desk.on(); if (!d) return; if (view === "table") table(); else if (three) three.choose(chosen()); card(); },
    onMerged: (repo, number) => { const lane = d ? d.repos.findIndex((r) => r.repo === repo) : -1, plane = lane < 0 ? -1 : d.repos[lane].prs.findIndex((p) => p.number === number); if (three && plane >= 0) three.leave(lane, plane); } });
  const chosen = () => d.repos.flatMap((r, i) => r.prs.flatMap((p, j) => (desk.has(r.repo, p.number) ? [[i, j]] : [])));
  $("depzone").onclick = () => d && desk.zone(d.repos);

  const name = (r, p) => `${esc(short(r.repo))} #${Number(p.number)}`;
  const link = (r, p) => href(`${r.url}/pull/${p.number}`);
  const age = (p) => { const t = Date.parse(p.opened_at); return Number.isFinite(t) ? dur((Date.now() - t) / 60000) : "?"; };
  function planeCard(r, p, whole) {
    const t = TESTS[p.tests.state] || TESTS.none, quiet = silence(p);
    return `<h3>${name(r, p)}</h3><div>${whole ? `<a href="${link(r, p)}" target="_blank" rel="noopener">${esc(p.title)}</a>` : esc(p.title)}</div>` +
      `<div><i class="dkey p-${p.prototype ? "proto" : esc(p.state)}"></i>${p.prototype ? "Prototype, " : ""}${p.prototype ? (PLANE[p.state] || "").toLowerCase() : PLANE[p.state] || ""}${p.meets.length ? ` : ${p.meets.map((n) => "#" + Number(n)).join(", ")}` : ""}<br>Ouverte depuis ${age(p)}</div>` +
      (sized(p) ? `<div>${lines(p)} dans ${nb(p.files)} fichier${p.files > 1 ? "s" : ""} : ${KIND[p.size] || KIND[2]}${p.by_tool ? `<br><small>et ${nb(p.by_tool)} écrites par un outil, non comptées</small>` : ""}</div>` : "") +
      (p.steps ? `<ul class="steps">${stepsOf(p).map(([k, v]) => `<li><span class="t-${SAID[v][1]}">${SAID[v][0]}</span><span>${STEP[k][0]} : ${stepWord(k, v)}</span></li>`).join("")}</ul><p class="lacks">${lacks(p)}</p>` : "") +
      `<div class="thead"><span class="t-${esc(p.tests.state)}">${t[0]}</span> ${t[1]}</div>${p.tests.cats.map(category).join("")}` +
      (quiet ? `<p class="meta">${quiet}</p>` : "") + (whole ? "" : '<p class="meta">Clic pour garder la fiche</p>');
  }
  function laneCard(r) {
    const s = LANE[r.state] || LANE.ok, net = r.opened - r.closed, t = r.tests;
    return `<h3>${esc(short(r.repo))}${tag(r)}</h3><div class="dstate ${esc(r.state)}"><i aria-hidden="true">${s[0]}</i> ${s[1]}${r.why.length ? " : " + esc(why(r)) : ""}</div>` +
      `<p>${nb(r.open)} PR ouvertes. ${net > 0 ? `La file a grossi de ${nb(net)} en ${nb(d.days)} jours.` : net < 0 ? `La file a perdu ${nb(-net)} PR en ${nb(d.days)} jours.` : "La file est stable."}</p>` +
      `<p>${t ? `Les tests attendent ${dur(t.wait)}, puis durent ${dur(t.run)}. Une fois sur dix, ils attendent plus de ${dur(t.wait_high)}.` : `Temps des tests non lu : ${esc(r.tests_unread)}.`}</p>` +
      (r.lead ? `<p>De l’ouverture à la fusion : ${dur(r.lead.median)}. Huit fois sur dix, entre ${dur(r.lead.low)} et ${dur(r.lead.high)}.</p>` : "");
  }

  function quietCard(r) {
    const t = Date.parse(r.pushed_at);
    return `<h3><a href="${href(r.url)}" target="_blank" rel="noopener">${esc(short(r.repo))}</a>${tag(r)}</h3><p>${r.open ? `${nb(r.open)} PR ouvertes, non lues` : "Aucune PR ouverte"}${r.archived ? ", dépôt archivé" : ""}.</p>${Number.isFinite(t) ? `<p>Dernier envoi il y a ${dur((Date.now() - t) / 60000)}.</p>` : ""}`;
  }

  // ---- the table
  const bar = (parts, max) => '<span class="dbar">' + parts.map(([v, c]) => (v ? `<i style="width:${(v / max) * 100}%;background:var(${c})"></i>` : "")).join("") + "</span>";
  function row(r, i, top, long) {
    const s = LANE[r.state] || LANE.ok, t = r.tests, net = r.opened - r.closed, read = r.read ?? r.open, prs = r.prs || [];
    const free = Math.max(0, read - r.drafts - r.conflicts - r.crossing), unread = Math.max(0, r.open - read), wide = opened.has(r.repo);
    const count = {};
    for (const p of prs) count[p.tests.state] = (count[p.tests.state] || 0) + 1;
    const said = ["green", "red", "running", "queued"].filter((k) => count[k]).map((k) => `<span class="t-${k}" title="${TESTS[k][1]}">${TESTS[k][0]}</span> ${nb(count[k])}`).join(" · ");
    return `<tr data-lane="${esc(r.repo)}"${picked.repo === r.repo ? ' class="here"' : ""}><td>${prs.length ? `<button class="more" data-more="${i}" aria-expanded="${wide}" aria-label="Les PR de ${esc(short(r.repo))}">${wide ? "▾" : "▸"}</button>` : '<span class="more"></span>'}<a href="${href(r.url)}">${esc(short(r.repo))}</a>${tag(r)}</td>` +
      `<td class="dstate ${esc(r.state)}"><i aria-hidden="true">${s[0]}</i> ${s[1]}${r.why.length ? `<br><small>${esc(why(r))}</small>` : ""}</td>` +
      `<td>${bar([[free, "--c-free"], [Math.max(0, read - r.drafts - r.conflicts - free), "--c-ordered"], [r.conflicts, "--c-conflict"], [r.drafts, "--c-draft"], [unread, "--line"]], top)}${nb(r.open)}${r.crossing ? `, dont ${nb(r.crossing)} qui se croisent` : ""}${said ? `<br><small>tests : ${said}</small>` : ""}${unread ? `<br><small>${nb(read)} lues sur ${nb(r.open)} : le reste n’est pas trié</small>` : ""}</td>` +
      `<td>${t ? bar([[t.wait, "--s-gesture"], [t.run, "--c-ci_run"]], long) + `${dur(t.wait)}, puis ${dur(t.run)}<br><small>1 sur 10 attend plus de ${dur(t.wait_high)}</small>` : `<small>non lu : ${esc(r.tests_unread)}</small>`}</td>` +
      `<td>${r.lead ? `${dur(r.lead.median)}<br><small>8 sur 10 : de ${dur(r.lead.low)} à ${dur(r.lead.high)}</small>` : "<small>trop peu de fusions</small>"}</td>` +
      `<td class="num">${nb(r.opened)}, ${nb(r.closed)}<br><small>${net > 0 ? "file +" + nb(net) : net < 0 ? "file −" + nb(-net) : "file stable"}</small></td>` +
      `<td>${r.empty_h == null ? "<small>trop peu de sorties</small>" : r.empty_h ? "en " + dur(r.empty_h * 60) : "vide"}</td></tr>` +
      (wide && prs.length ? `<tr class="prs"><td colspan="7">${prs.map((p) => {
        const quiet = silence(p);
        return `<div class="pr${picked.repo === r.repo && picked.number === p.number ? " here" : ""}" data-pr="${Number(p.number)}"><span>${desk.can(p) ? `<input type="checkbox" class="pick" data-pick="${i}" data-n="${Number(p.number)}"${desk.has(r.repo, p.number) ? " checked" : ""} aria-label="Choisir ${name(r, p)} pour la fusion">` : ""}<a href="${link(r, p)}" target="_blank" rel="noopener">#${Number(p.number)} ${esc(p.title)}</a></span>` +
          `<span><i class="dkey p-${p.prototype ? "proto" : esc(p.state)}"></i>${p.prototype ? "Prototype" : PLANE[p.state] || ""}${sized(p) ? `<br><small>${lines(p)}</small>` : ""}</span><span>${p.tests.cats.map((c) => { const m = mark(c), how = progress(c); return `<span class="tchip"><span class="t-${m[1]}">${m[0]}</span> ${esc(c.name)}${how ? ` ${how}` : ""}${c.step ? ` : ${step(c)}` : ""}</span>`; }).join("")}${p.steps && p.steps.review !== "none" ? `<span class="tchip"><span class="t-${SAID[p.steps.review][1]}">${SAID[p.steps.review][0]}</span> Relecture ${stepWord("review", p.steps.review)}</span>` : ""}${quiet ? `<small>${quiet}</small>` : ""}${p.missing ? `<br><small>${lacks(p)}</small>` : ""}</span></div>`;
      }).join("")}</td></tr>` : "");
  }
  function table() {
    const top = Math.max(1, ...d.repos.map((r) => r.open)), long = Math.max(1, ...d.repos.map((r) => (r.tests ? r.tests.wait + r.tests.run : 0)));
    $("lanegrid").innerHTML = `<tr><th>Dépôt</th><th>État</th><th>PR ouvertes</th><th>Tests : attente, puis durée</th><th>De l’ouverture à la fusion</th><th>Entrées, sorties en ${nb(d.days)} j</th><th>File vidée</th></tr>` +
      d.repos.map((r, i) => row(r, i, top, long)).join("");
    const none = d.others || [];
    $("laneothers").innerHTML = none.length ? `<h3>Sans PR ouverte : ${nb(none.length)}</h3>` + none.map((r) => `<span class="one${r.archived ? " off" : ""}"><a href="${href(r.url)}">${esc(short(r.repo))}</a>${tag(r)}${r.archived ? " archivé" : ""}</span>`).join("") : "";
  }
  $("lanegrid").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-more]");
    if (!b) return;
    const repo = d.repos[Number(b.dataset.more)].repo;
    if (!opened.delete(repo)) opened.add(repo);
    table();
    $("lanegrid").querySelector(`button[data-more="${Number(b.dataset.more)}"]`).focus();
  });

  $("lanegrid").addEventListener("change", (e) => {
    const b = e.target.closest("input[data-pick]");
    if (!b) return;
    const r = d.repos[Number(b.dataset.pick)], n = Number(b.dataset.n);
    desk.toggle(r.repo, r.prs.find((p) => p.number === n));
    const again = $("lanegrid").querySelector(`input[data-pick="${Number(b.dataset.pick)}"][data-n="${n}"]`);
    if (again) again.focus();
  });

  // ---- what is picked: one for the two views, and in the address, so that a reload or a link comes back to it
  const where = () => { const lane = d ? d.repos.findIndex((r) => r.repo === picked.repo) : -1; return { lane, plane: lane < 0 ? -1 : (d.repos[lane].prs || []).findIndex((p) => p.number === picked.number) }; };
  function card() {
    const at = where(), c = $("depcard");
    c.hidden = at.lane < 0;
    if (c.hidden) return;
    const r = d.repos[at.lane], p = at.plane < 0 ? null : r.prs[at.plane];
    const ready = p ? 0 : r.prs.filter((x) => x.zone === "ready" && desk.can(x)).length;
    c.innerHTML = '<button class="close" aria-label="Fermer la fiche">✕</button>' + (p ? planeCard(r, p, true) : laneCard(r)) +
      (p && desk.can(p) ? `<p><button class="chip" data-act="pick">${desk.has(r.repo, p.number) ? "Retirer du choix" : "Choisir pour la fusion"}</button></p>` : "") +
      (ready ? `<p><button class="chip" data-act="zone">Choisir ses PR prêtes (${nb(ready)})</button></p>` : "");
    const act = c.querySelector("[data-act]");
    if (act) act.onclick = () => { if (p) desk.toggle(r.repo, p); else desk.zone([r]); const again = $("depcard").querySelector("[data-act]"); if (again) again.focus(); };
    c.querySelector(".close").onclick = () => { pick(-1, -1); if (three) { three.select(-1, -1, true); three.focus(); } };
  }
  function pick(lane, plane) {
    const r = d.repos[lane];
    picked = { repo: r ? r.repo : "", number: r && plane >= 0 ? r.prs[plane].number : 0 };
    window.history.replaceState(null, "", "#flux" + (r ? "/" + r.repo.split("/").map(encodeURIComponent).join("/") + (picked.number ? "/" + picked.number : "") : ""));
    card();
  }

  function quiet(i) {
    pick(-1, -1);
    const c = $("depcard");
    c.hidden = false;
    c.innerHTML = '<button class="close" aria-label="Fermer la fiche">✕</button>' + quietCard(d.others[i]);
    c.querySelector(".close").onclick = () => { c.hidden = true; if (three) three.focus(); };
  }

  // ---- the two views
  function buttons() {
    const on = view === "airport";
    $("depv-table").setAttribute("aria-pressed", String(!on));
    $("depv-airport").setAttribute("aria-pressed", String(on));
    $("depmove").setAttribute("aria-pressed", String(moving));
    $("deptable").hidden = on;
    $("depairport").hidden = $("depcam").hidden = !on;
  }
  async function show(to, live = false) {
    view = to;
    buttons();
    if (to === "table") {
      if (picked.number) opened.add(picked.repo);
      if (d) table();
      const pr = $("lanegrid").querySelector(".pr.here");
      if (pr) pr.scrollIntoView({ block: "center" });
      return;
    }
    if (!d) return;
    if (!three) {
      $("depwait").hidden = false;
      try {
        loading ||= import("/airport.js");
        const { airport } = await loading;
        if (view !== "airport" || three) return;
        three = airport($("depstage"), { onPick: pick, onQuiet: quiet, onAdd: (i, j) => desk.toggle(d.repos[i].repo, d.repos[i].prs[j]), tip: (r, p) => (p ? planeCard(r, p, false) : quietCard(r)), describedBy: "depkeys",
          label: (r) => { const s = LANE[r.state] || LANE.ok; return `<b>${esc(short(r.repo))}</b>${tag(r)}<span class="dstate ${esc(r.state)}"><i aria-hidden="true">${s[0]}</i> ${nb(r.open)} PR</span>`; } });
        three.move(moving);
      } catch {
        loading = null;
        view = "table";
        buttons();
        table();
        $("depnote").textContent = "L’aéroport 3D ne s’ouvre pas dans ce navigateur (il demande WebGL). Le tableau montre la même chose.";
        return;
      } finally { $("depwait").hidden = true; }
    }
    three.draw(d, where(), live);
    three.choose(chosen());
    card();
    if (where().lane >= 0) three.select(where().lane, where().plane, true);
  }
  const choose = (to) => { keep("vigie.departures.view", to); show(to); };
  $("depv-table").onclick = () => choose("table");
  $("depv-airport").onclick = () => choose("airport");
  $("depmove").onclick = () => { moving = !moving; keep("vigie.airport.move", moving ? "yes" : "no"); buttons(); if (three) three.move(moving); };
  $("depwhole").onclick = () => { if (three) { pick(-1, -1); three.select(-1, -1, false); three.whole(); } };
  $("depabove").onclick = () => three && three.above();
  $("depin").onclick = () => three && three.zoom(0.75);
  $("depout").onclick = () => three && three.zoom(1.3);
  if (kept("vigie.departures.view") === "airport") view = "airport";
  buttons();

  // `live`: a new reading, so what changed is shown moving; a filter moves nothing.
  function paint(live) {
    cut();
    if (three && view === "airport") { three.draw(d, where(), live); three.choose(chosen()); card(); } else show(view, live);
    if (live) desk.follow();
  }

  return {
    draw(reading) {
      const live = Boolean(raw && reading);
      raw = d = reading;
      const put = (id, h) => { $(id).innerHTML = h; };
      if (!d) { put("depsum", "Pas encore de relevé : il est écrit par collect/departures.py, à chaque collecte."); return; }
      const stuck = d.repos.filter((r) => r.state === "stuck");
      put("depsum", stuck.length ? `<b>${stuck.length} bouchon${stuck.length > 1 ? "s" : ""}</b> sur ${d.repos.length} dépôts actifs${d.others && d.others.length ? `, ${nb(d.repos.length + d.others.length)} en tout` : ""} : ${stuck.map((r) => esc(short(r.repo))).join(", ")}.`
        : `Aucun bouchon sur ${d.repos.length} dépôts actifs.`);
      put("lanelegend", [["--c-free", "PR libre"], ["--c-ordered", "change un fichier qu’une autre change aussi"], ["--c-conflict", "en conflit"], ["--c-draft", "brouillon"], ...(d.repos.some((r) => r.read != null && r.read < r.open) ? [["--line", "non lue"]] : []), ["--s-gesture", "attente des tests"], ["--c-ci_run", "durée des tests"]]
        .map(([c, l]) => `<span class="meta"><i class="dkey" style="background:var(${c})"></i>${l}</span>`).join(""));
      put("depnote", `Durées médianes. « File vidée » : au rythme de ces ${nb(d.days)} jours, si aucune PR n’entrait. Une prévision pour une PR seule ne tient pas : la fourchette dit où tombent 8 fusions sur 10.` + (d.errors.length ? " " + esc(d.errors.join(" ; ")) + "." : ""));
      const steps = Array.isArray(d.sizes) && d.sizes.length === 4 ? d.sizes : null;
      put("depsizes", steps ? `<b>Taille : les lignes changées</b>` + KIND.map((k, i) => `<span class="meta">${k} : ${i === 0 ? `moins de ${nb(steps[0])}` : i === 4 ? `${nb(steps[3])} et plus` : `${nb(steps[i - 1])} à ${nb(steps[i] - 1)}`}</span>`).join("") : "");
      // a new reading under the eyes of someone: the airport changes, the camera does not move
      paint(live);
    },
    // #flux/<repository>, or #flux/<repository>/<number>: a link straight to one lane or one pull request, marked and
    // brought into view
    open(bring) {
      const [at, ...rest] = location.hash.split("/");
      let want = "";
      try { want = at === "#flux" ? decodeURIComponent(rest.join("/")) : ""; } catch { /* a broken link opens the view */ }
      const named = (n) => (n && raw ? raw.repos.find((x) => x.repo === n || short(x.repo) === n) : null);
      const tail = /^(.+)\/(\d+)$/.exec(want), r = named(want) || (tail && named(tail[1]));
      if (r) picked = { repo: r.repo, number: named(want) ? 0 : Number(tail[2]) };
      if (picked.number) opened.add(picked.repo);
      if (r && !seenOf(r)) { shown[visOf(r)] = true; paint(false); }       // a link to a hidden repository shows it
      if (!r || !bring) return;
      if (view === "airport") { if (three) { three.select(where().lane, where().plane, true); card(); } return; }
      table();
      const tr = $("lanegrid").querySelector(".pr.here") || $("lanegrid").querySelector("tr.here");
      if (tr) tr.scrollIntoView({ block: "center" });
    },
  };
}
