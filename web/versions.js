// The Versions screen: one block per project that tags its versions, from the join the server makes of the readings
// (src/versions.ts). It shows and never acts: no button here signs, tags or installs. What was not read is said so.

const esc = (/** @type {unknown} */ s) => String(s).replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";");
const href = (/** @type {unknown} */ u) => (/^https?:\/\//.test(String(u || "")) ? esc(u) : "");
const short = (/** @type {unknown} */ r) => String(r).split("/").pop() || "";
const days = (/** @type {number} */ d) => (d < 1 ? "moins d'un jour" : `${Math.round(d)} jour${Math.round(d) > 1 ? "s" : ""}`);

/** @type {Record<string, string>} */
const SIGNED = { verified: "signature vérifiée", signed: "signé, sans clé connue de l'hébergeur", unsigned: "non signé", light: "tag léger, sans signature", unknown: "signature non lue" };
/** @type {Record<string, string>} */
const STATE = { gap: "en panne ou absent", late: "en retard", unknown: "non lu", ok: "à jour" };
/** @type {Record<string, string>} */
const TONE = { gap: "--v-phantom", late: "--c-hold", unknown: "--c-draft", ok: "--v-verified" };
/** @type {Record<string, string>} */
const READING = { tower: "les pull requests", coverage: "la CI", publications: "les publications", inventory: "les machines" };

// What holds the next version back, in words, the first thing to do first. `unread`: the readings that are missing.
/** @param {any} p @param {string[]} [unread] @returns {{text: string, tone: string, url?: string}[]} */
export function heldBy(p, unread = []) {
  const out = (p.holding || []).map((/** @type {any} */ h) => {
    if (h.kind === "gesture") return { text: `${h.who ? h.who + " : " : ""}${h.why || "un geste attendu"}${h.tag ? ` (tag ${h.tag})` : ""}`, tone: "--c-hold" };
    if (h.kind === "tag") return { text: `le tag ${h.tag} n'est pas posé`, tone: "--c-hold" };
    if (h.kind === "merge") return { text: `sa PR #${h.number} est prête, à fusionner`, tone: "--c-free", url: h.url };
    if (h.kind === "pull") return { text: `sa PR #${h.number} : ${h.why || "retenue"}`, tone: "--c-hold", url: h.url };
    return { text: `CI rouge sur la branche principale : ${h.why}`, tone: "--v-phantom" };
  });
  if (out.length) return out;
  if (p.ahead === 0) return [{ text: "rien à sortir : le dernier tag est à jour", tone: "--muted" }];
  const blind = unread.filter((k) => k === "tower" || k === "coverage").map((k) => READING[k]);
  return [blind.length ? { text: `non lu en entier (il manque ${blind.join(" et ")})`, tone: "--c-draft" }
    : { text: "rien ne la retient dans ce qui est lu", tone: "--muted" }];
}

// What the next version holds, in one line.
/** @param {any} p @returns {string} */
export function holds(p) {
  if (!p.tag) return "première version : aucun tag avant elle";
  if (p.ahead === 0) return "aucun commit depuis le dernier tag";
  if (p.ahead == null) return "non lu";
  const commits = `${p.ahead} commit${p.ahead > 1 ? "s" : ""}${p.since != null ? `, le plus ancien attend depuis ${days(p.since)}` : ""}`;
  if (!p.waiting) return `${commits} ; PR non lues`;
  return `${p.waiting.length}${p.waiting_cut ? " PR ou plus" : " PR"}, ${commits}`;
}

// One unit: what its machine should run, and what runs.
/** @param {any} u @returns {string} */
export function unitText(u) {
  const w = u.wanted || {}, v = u.version || {};
  const wanted = w.kind === "tag" ? (w.ref ? `voulue ${w.ref}` : v.newest ? `voulue ${v.newest}, la dernière` : "voulue : la dernière version")
    : w.kind === "branch" ? `suit la branche ${w.ref || "main"}` : w.kind && w.kind !== "unknown" ? `voulue ${w.ref || w.kind}` : "version voulue non dite";
  const runs = v.running ? `installée ${v.running}` : v.running === null ? "installée : un commit entre deux versions" : "version installée non lue";
  return `${wanted}, ${runs}`;
}

// Its state in words. A unit its reading calls up to date while it runs an older version than the last one out is said
// so: what it is compared with may be stale.
/** @param {any} u @returns {{text: string, tone: string}} */
export function unitState(u) {
  const v = u.version || {};
  if (u.state === "ok" && v.running && v.newest && v.running !== v.newest) return { text: `dite à jour, mais ${v.newest} est sortie`, tone: "--c-hold" };
  return { text: STATE[u.state] || u.state, tone: TONE[u.state] || "--muted" };
}

/** @param {any} v @returns {string} */
export function summary(v) {
  const list = v.projects || [];
  if (!list.length) return "Aucun projet ne pose de tag de version.";
  const named = list.filter((/** @type {any} */ p) => p.next).length, waits = list.filter((/** @type {any} */ p) => p.ahead > 0).length;
  const owed = list.filter((/** @type {any} */ p) => (p.holding || []).some((/** @type {any} */ h) => h.kind === "gesture" || h.kind === "tag")).length;
  return `${list.length} projet(s) à versions : ${waits} avec du travail qui attend la prochaine, ${named} dont la prochaine est nommée, ${owed} qui attend(ent) un geste ou un tag.`;
}

/** @param {any} p @param {string[]} unread @returns {string} */
function block(p, unread) {
  const row = (/** @type {string} */ name, /** @type {string} */ html) => `<dt>${name}</dt><dd>${html}</dd>`;
  const list = (p.waiting || []).map((/** @type {any} */ x) => `<li><span class="num">#${esc(x.number)}</span> ${esc(x.title)}</li>`).join("");
  const held = heldBy(p, unread).map((h) => `<span class="verheld" style="border-left-color:var(${h.tone})">${h.url && href(h.url) ? `<a href="${href(h.url)}">${esc(h.text)}</a>` : esc(h.text)}</span>`).join("");
  const tag = p.tag ? `<span class="num">${esc(p.tag)}</span>, posé il y a ${esc(days(p.tag_age ?? 0))}, ${esc(SIGNED[p.signature] || SIGNED.unknown)}` +
    (p.released === null ? "" : p.released ? ", release publiée" : ", sans release publiée") : "aucun";
  const units = (p.units || []).map((/** @type {any} */ u) => {
    const said = unitState(u);
    return `<li><b>${esc(u.on)}</b> ${esc(u.name)} : ${esc(unitText(u))} <span style="color:var(${said.tone})" title="${esc(u.why)}">${esc(said.text)}</span></li>`;
  }).join("");
  const pins = (p.pins || []).map((/** @type {any} */ x) =>
    `<li><b>${esc(short(x.repo))}</b> fixe ${x.pinned ? esc(x.pinned) : "une version non lue"}${x.behind ? ` <span style="color:var(--c-hold)">${esc(x.behind)} version(s) de retard</span>` : ""}</li>`).join("");
  const machines = units || pins ? `<ul>${units}${pins}</ul>` : unread.includes("inventory") ? "machines non lues" : "aucune machine relevée n'installe ce projet";
  return `<article class="verproj"><h3>${href(p.url) ? `<a href="${href(p.url)}">${esc(short(p.repo))}</a>` : esc(short(p.repo))} <span class="meta">${p.next ? `prépare ${esc(p.next)}` : p.ahead ? "prochaine version pas encore nommée" : "à jour"}</span></h3><dl>` +
    row("Contient", esc(holds(p)) + (list ? `<details><summary>Voir les PR</summary><ul>${list}</ul></details>` : "")) +
    row("Retenue par", held) + row("Dernier tag", tag) + row("Machines", machines) + "</dl></article>";
}

export function versionsBoard() {
  const el = (/** @type {string} */ id) => /** @type {HTMLElement} */ (document.getElementById(id));
  return {
    /** @param {any} v */
    draw(v) {
      el("ver-panel").hidden = !v;
      if (!v) return;
      const unread = v.unread || [];
      el("versum").textContent = summary(v);
      el("verlist").innerHTML = (v.projects || []).map((/** @type {any} */ p) => block(p, unread)).join("");
      el("vernote").textContent = "Cet écran montre, il ne signe, ne tague et n'installe rien." +
        (v.untagged ? ` ${v.untagged} dépôt(s) actif(s) ne posent aucun tag de version.` : "") +
        (unread.length ? ` Non lu : ${unread.map((/** @type {string} */ k) => READING[k] || k).join(", ")}.` : "") +
        ((v.sources_unread || []).length ? ` Sources qui n'ont pas répondu, leurs projets manquent ici : ${v.sources_unread.join(", ")}.` : "");
    },
  };
}
