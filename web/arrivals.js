// The arrivals board: what runs on each machine against what should, one quay per machine and one line per unit.
// It draws the units reading the server already gives (the inventory, a hub's `hub.units/v1` when there is one) and
// computes no state. A line moves up only when a reading saw its state change (`running.since`, `running.was`):
// nothing here guesses a trip nobody measured.

const esc = (/** @type {unknown} */ s) => String(s).replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";");

/** @type {Record<string, number>} */
const RANK = { gap: 0, late: 1, unknown: 2, ok: 3 };
/** @type {Record<string, string>} */
const WORD = { gap: "En panne ou absent", late: "En retard", unknown: "Non lu", ok: "À quai, à jour" };
/** @type {Record<string, string>} */
const TONE = { gap: "--v-phantom", late: "--c-hold", unknown: "--c-draft", ok: "--v-verified" };
export const RECENT_HOURS = 24;
// The lines a quay shows before folding the rest: what changed lately, then what is wrong.
const SHOWN = 10;

// How long ago, in words a board shows. null when the date cannot be read.
/** @param {unknown} since @param {number} now @returns {string | null} */
export function ago(since, now) {
  const at = Date.parse(String(since || ""));
  if (!Number.isFinite(at)) return null;
  const minutes = Math.max(0, Math.round((now - at) / 60000));
  if (minutes < 60) return minutes <= 1 ? "à l'instant" : `depuis ${minutes} min`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return `depuis ${hours} h`;
  return `depuis ${Math.round(hours / 24)} j`;
}

// The quays, the machine that took the reading first. Each: its units in the order a board reads (what changed
// lately, then what is wrong, then the rest), its counts, and whether anything of it was read at all.
/** @param {any} reading @param {number} [now] @returns {any[]} */
export function quays(reading, now = Date.now()) {
  if (!reading || reading.missing || !Array.isArray(reading.units)) return [];
  /** @type {Map<string, any[]>} */
  const by = new Map();
  for (const u of reading.units) {
    const run = u.running || {};
    const at = Date.parse(String(run.since || ""));
    const changed = Boolean(run.was) && Number.isFinite(at) && now - at <= RECENT_HOURS * 3600e3;
    const row = { id: u.id, name: u.name || u.id, kind: u.kind || "", wanted: u.wanted || null, state: run.state || "unknown",
      why: run.why || "", since: run.since || null, was: run.was || null, behind: run.behind ?? null, version: u.version || null, changed, at: Number.isFinite(at) ? at : 0 };
    if (!by.has(u.on)) by.set(u.on, []);
    by.get(u.on)?.push(row);
  }
  const out = [...by.entries()].map(([machine, rows]) => {
    rows.sort((a, b) => Number(b.changed) - Number(a.changed) || (a.changed ? b.at - a.at : 0) ||
      (RANK[a.state] ?? 2) - (RANK[b.state] ?? 2) || a.name.localeCompare(b.name));
    /** @type {Record<string, number>} */
    const counts = { gap: 0, late: 0, unknown: 0, ok: 0 };
    for (const r of rows) counts[r.state in counts ? r.state : "unknown"] = (counts[r.state in counts ? r.state : "unknown"] ?? 0) + 1;
    return { machine, own: machine === reading.machine, rows, counts, read: (counts.unknown ?? 0) < rows.length,
      changed: rows.filter((r) => r.changed).length };
  });
  return out.sort((a, b) => Number(b.own) - Number(a.own) || Number(b.read) - Number(a.read) || a.machine.localeCompare(b.machine));
}

// A unit among its repository's versions, in words: the newest version that left, and which one runs when the reading
// says which commit runs. Empty when the repository has no version, or when nothing ties the unit to one.
/** @param {any} v @returns {string} */
export function versionText(v) {
  if (!v || !v.newest) return "";
  const said = `dernière version sortie : ${v.newest}`;
  if (v.running === undefined) return said;
  if (v.running === v.newest) return `${said}, c'est elle qui tourne`;
  return v.running ? `${said}, ici tourne ${v.running}` : `${said}, ici tourne un commit qui n'est pas une version`;
}

const wantedText = (/** @type {any} */ w) => !w || !w.kind || w.kind === "unknown" ? "" :
  w.kind === "branch" ? `suit la branche ${w.ref || "main"}` : w.kind === "tag" ? "suit sa dernière version" : `${w.kind}${w.ref ? " " + w.ref : ""}`;

export function arrivalsBoard() {
  const el = (/** @type {string} */ id) => /** @type {HTMLElement} */ (document.getElementById(id));
  const keep = (/** @type {string} */ k, /** @type {string} */ v) => { try { localStorage.setItem(k, v); } catch { /* not kept */ } };
  const kept = (/** @type {string} */ k) => { try { return localStorage.getItem(k); } catch { return null; } };
  // The same reading as a table, or as a port in 3D (port.js, loaded only when it is asked for).
  let view = kept("vigie.arrivals.view") === "port" ? "port" : "table", wired = false, failed = "";
  let moving = kept("vigie.port.move") !== "no" && !(typeof window !== "undefined" && typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  /** @type {any} */ let three = null; /** @type {Promise<any> | null} */ let loading = null; /** @type {[any, any]} */ let last = [null, null];
  async function show() {
    const on = view === "port";
    el("arrv-table").setAttribute("aria-pressed", String(!on));
    el("arrv-port").setAttribute("aria-pressed", String(on));
    el("arrmove").setAttribute("aria-pressed", String(moving));
    el("arrquays").hidden = on;
    el("arrport").hidden = el("arrcam").hidden = !on;
    if (!on) return;
    if (!three) {
      el("arrwait").hidden = false;
      try {
        const module = "/port.js"; // served by the app; no file of that path for a type checker to find
        loading ||= import(module);
        const { port } = await loading;
        if (view !== "port" || three) return;
        three = port(el("arrstage"), { describedBy: "arrkeys" });
        three.move(moving);
      } catch {
        // no WebGL, or the module did not load: the table says the same
        view = "table"; failed = " Le port en 3D ne s'ouvre pas sur cet appareil : le tableau donne la même chose.";
        el("arrnote").textContent += failed;
        await show();
        return;
      } finally { el("arrwait").hidden = true; }
    }
    three.draw(last[0], last[1]);
  }
  function wire() {
    if (wired) return;
    wired = true;
    const choose = (/** @type {string} */ v) => { view = v; keep("vigie.arrivals.view", v); void show().then(() => { if (v === "port" && three) three.focus(); }); };
    el("arrv-table").onclick = () => choose("table");
    el("arrv-port").onclick = () => choose("port");
    el("arrwhole").onclick = () => three && three.whole();
    el("arrabove").onclick = () => three && three.above();
    el("arrin").onclick = () => three && three.zoom(0.8);
    el("arrout").onclick = () => three && three.zoom(1.25);
    el("arrmove").onclick = () => { moving = !moving; keep("vigie.port.move", moving ? "yes" : "no"); el("arrmove").setAttribute("aria-pressed", String(moving)); if (three) three.move(moving); };
  }
  return {
    /** @param {any} reading @param {any} [publications] the versions that left, for the port's planes */
    draw(reading, publications = null) {
      const panel = el("arrivals");
      if (!panel) return;
      const list = quays(reading);
      panel.hidden = !list.length;
      if (!list.length) return;
      last = [reading, publications];
      wire();
      const now = Date.now();
      const read = list.filter((q) => q.read), unread = list.filter((q) => !q.read);
      const moved = read.reduce((n, q) => n + q.changed, 0);
      const dated = read.some((q) => q.rows.some((/** @type {any} */ r) => r.since));
      el("arrsum").textContent = `${read.length} quai(s) lu(s) sur ${list.length}. ` +
        (dated ? (moved ? `${moved} unité(s) ont changé d'état depuis ${RECENT_HOURS} h.` : `Aucun changement d'état depuis ${RECENT_HOURS} h.`)
          : "Le relevé ne dit pas encore depuis quand : les changements ne sont pas datés.");
      el("arrquays").innerHTML = read.map((q) => {
        const c = q.counts;
        const head = `<h3 class="arrhead">${esc(q.machine)} <span class="meta">${q.rows.length} unité(s) : ${c.ok} à jour, ${c.late} en retard, ${c.gap} en panne ou absentes, ${c.unknown} non lues</span></h3>`;
        const line = (/** @type {any} */ r) => {
          const when = ago(r.since, now);
          const left = r.was && WORD[r.was] ? ` · avant : ${String(WORD[r.was]).toLowerCase()}` : "";
          return `<tr${r.changed ? ' class="arrmoved"' : ""}><td style="text-align:left;white-space:normal"><b style="font-weight:500">${esc(r.name)}</b><br><span class="meta">${esc(r.kind)}${wantedText(r.wanted) ? " · " + esc(wantedText(r.wanted)) : ""}</span></td>` +
            `<td style="text-align:left;color:var(${TONE[r.state] || "--muted"});font-weight:500">${esc(WORD[r.state] || r.state)}</td>` +
            `<td style="text-align:left;white-space:normal;font-size:12.5px;color:var(--muted)">${esc(r.why)}${versionText(r.version) ? `<br>${esc(versionText(r.version))}` : ""}</td>` +
            `<td style="text-align:left;white-space:nowrap" class="arrwhen">${when ? esc(when) + esc(left) : '<span class="meta">non daté</span>'}</td></tr>`;
        };
        // What asks for a look is shown; the rest (up to date, or not read) waits folded, so that a quay stays short.
        const look = q.rows.filter((/** @type {any} */ r) => r.changed || r.state === "gap" || r.state === "late").slice(0, SHOWN);
        const rest = q.rows.filter((/** @type {any} */ r) => !look.includes(r));
        const table = (/** @type {any[]} */ rows) => `<div class="scroll"><table><tr><th style="text-align:left">Unité</th><th style="text-align:left">État</th><th style="text-align:left">Ce qui est lu</th><th style="text-align:left">Vu ainsi</th></tr>${rows.map(line).join("")}</table></div>`;
        return `<div class="arrquay">${head}${look.length ? table(look) : '<p class="meta">Rien ne demande un regard sur ce quai.</p>'}` +
          (rest.length ? `<details class="arrrest"><summary>${rest.length} autre(s) unité(s) de ce quai</summary>${table(rest)}</details>` : "") + "</div>";
      }).join("");
      el("arrnote").textContent = (unread.length ? `Quais non lus : ${unread.map((q) => `${q.machine} (${q.rows.length})`).join(", ")}. ` : "") +
        `« Vu ainsi » est la date du premier relevé qui a vu cet état, pas l'instant du changement. ` +
        (reading.from === "hub" ? "État calculé par le hub." : "État calculé par la collecte de Vigie, qui ne date pas les changements.") + failed;
      void show();
    },
  };
}
