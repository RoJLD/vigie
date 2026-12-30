// The flights board: the versions that left, between the departures (pull requests, per repository) and the arrivals
// (what runs, per machine). One line per version tag, the newest first, from the publications reading the server gives
// (vigie.publications/v1). It computes nothing a code host did not say: what was not read is said « non lu ».
//
// A flight's kind, from the repository's visibility and the code host's release of the tag:
//   line    a public repository and a published release: the version is really out, for anybody
//   tagged  a public repository and a tag without a published release: visible, announced nowhere
//   inner   a private or internal repository: out for the owner only
//   unread  the release was not read

const esc = (/** @type {unknown} */ s) => String(s).replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";");

/** @type {Record<string, string>} */
const KIND = { line: "Vol de ligne", tagged: "Tag public, sans annonce", inner: "Vol intérieur", unread: "Publication non lue" };
/** @type {Record<string, string>} */
const TONE = { line: "--v-verified", tagged: "--c-hold", inner: "--muted", unread: "--c-draft" };
/** @type {Record<string, string>} */
const SIGNED = { verified: "signée, vérifiée", signed: "signée", unsigned: "non signée", light: "tag léger", unknown: "signature inconnue" };
// The lines shown before the rest is folded.
const SHOWN = 12;

/** @param {any} repo @param {any} version @returns {string} */
export function kindOf(repo, version) {
  if (repo.visibility !== "public") return repo.visibility === "private" || repo.visibility === "internal" ? "inner" : "unread";
  if (version.release_unread || version.release === undefined) return "unread";
  const r = version.release;
  return r && !r.draft && r.published_at ? "line" : "tagged";
}

/** @param {any} version @returns {{word: string, tone: string}} */
export function checksOf(version) {
  const c = version.checks;
  if (version.checks_unread || !c) return { word: "non lues", tone: "--c-draft" };
  if (!c.total) return { word: "aucune", tone: "--muted" };
  if (c.failed) return { word: `${c.failed} en échec sur ${c.total}`, tone: "--v-phantom" };
  if (c.running) return { word: `${c.running} en cours sur ${c.total}`, tone: "--c-hold" };
  return { word: `${c.total} réussies`, tone: "--v-verified" };
}

// Every version of every repository as one list, the newest first. A version without a readable date goes last.
/** @param {any} reading @returns {any[]} */
export function flights(reading) {
  if (!reading || !Array.isArray(reading.repos)) return [];
  const out = [];
  for (const repo of reading.repos) {
    for (const v of repo.versions || []) {
      const at = Date.parse(String(v.date || ""));
      const kind = kindOf(repo, v);
      out.push({ repo: repo.repo, tag: v.tag, at: Number.isFinite(at) ? at : 0, date: Number.isFinite(at) ? v.date : null, kind,
        prerelease: Boolean(v.release && v.release.prerelease), draft: Boolean(v.release && v.release.draft),
        signature: v.signature_unread ? null : v.signature || null, checks: checksOf(v),
        pull: v.pull_unread ? undefined : v.pull || null, previous: v.previous || null, archived: Boolean(repo.archived) });
    }
  }
  return out.sort((a, b) => b.at - a.at || String(a.repo).localeCompare(String(b.repo)));
}

const day = (/** @type {number} */ at) => new Date(at).toLocaleDateString("fr-FR", { day: "numeric", month: "short", year: "numeric" });

export function flightsBoard() {
  const el = (/** @type {string} */ id) => /** @type {HTMLElement} */ (document.getElementById(id));
  return {
    /** @param {any} reading */
    draw(reading) {
      const panel = el("flights");
      if (!panel) return;
      const list = flights(reading);
      panel.hidden = !reading;
      if (!reading) return;
      /** @type {Record<string, number>} */
      const n = { line: 0, tagged: 0, inner: 0, unread: 0 };
      for (const f of list) n[f.kind] = (n[f.kind] ?? 0) + 1;
      el("flsum").textContent = list.length
        ? `${list.length} version(s) lue(s) : ${n.line} vol(s) de ligne, ${n.inner} vol(s) intérieur(s), ${n.tagged} tag(s) public(s) sans annonce` + (n.unread ? `, ${n.unread} dont la publication n'est pas lue.` : ".")
        : "Aucune version lue : aucun dépôt n'a de tag de version.";
      const line = (/** @type {any} */ f) =>
        `<tr><td style="text-align:left;white-space:normal"><b style="font-weight:500">${esc(f.repo)}</b> <span class="num" style="white-space:nowrap">${esc(f.tag)}</span>` +
          `${f.previous ? `<br><span class="meta">après ${esc(f.previous)}</span>` : ""}</td>` +
        `<td style="text-align:left;color:var(${TONE[f.kind] || "--muted"});font-weight:500">${esc(KIND[f.kind] || f.kind)}` +
          `${f.draft ? '<br><span class="meta">release en brouillon</span>' : f.prerelease ? '<br><span class="meta">pré-version</span>' : ""}</td>` +
        `<td style="text-align:left" class="flwhen">${f.date ? esc(day(f.at)) : '<span class="meta">non daté</span>'}</td>` +
        `<td style="text-align:left" class="flwhen">${f.signature ? esc(SIGNED[f.signature] || f.signature) : "non lue"}</td>` +
        `<td style="text-align:left;color:var(${f.checks.tone})" class="flwhen">${esc(f.checks.word)}</td>` +
        `<td style="text-align:left" class="flwhen">${f.pull === undefined ? "non lue" : f.pull ? "#" + esc(f.pull.number) : "taguée hors d'une PR"}</td></tr>`;
      const table = (/** @type {any[]} */ rows) => `<div class="scroll"><table><tr><th style="text-align:left">Version</th><th style="text-align:left">Vol</th><th style="text-align:left">Sortie</th><th style="text-align:left">Signature</th><th style="text-align:left">Vérifications</th><th style="text-align:left">PR de version</th></tr>${rows.map(line).join("")}</table></div>`;
      const shown = list.slice(0, SHOWN), rest = list.slice(SHOWN);
      el("flgrid").innerHTML = (shown.length ? table(shown) : "") +
        (rest.length ? `<details class="flrest"><summary>${rest.length} version(s) plus ancienne(s)</summary>${table(rest)}</details>` : "");
      const off = (reading.sources || []).filter((/** @type {any} */ s) => s.error).map((/** @type {any} */ s) => `${s.name} : ${s.error}`);
      el("flnote").textContent = "Un vol de ligne est une version d'un dépôt public avec une release publiée. Les paquets et les magasins d'apps ne sont pas lus ici." +
        (off.length ? ` Sources en erreur : ${off.join(" ; ")}.` : "") +
        (reading.at ? ` Relevé du ${new Date(reading.at).toLocaleString("fr-FR", { dateStyle: "medium", timeStyle: "short" })}.` : "");
    },
  };
}
