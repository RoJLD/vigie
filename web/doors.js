// The open doors, at the top of the Sécurité view: what can be reached from outside against what was declared to be
// (docs/collect/DOORS.md). A source that was not read is always said: an empty list never reads as « all closed ».

const esc = (/** @type {unknown} */ s) => String(s ?? "").replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";");
const TONE = /** @type {Record<string, string>} */ ({ gap: "--v-phantom", late: "--c-hold", unknown: "--c-draft", ok: "--v-verified" });
const KIND = /** @type {Record<string, string>} */ ({ internet: "Internet", port: "Port de cette machine" });
const SOURCE = /** @type {Record<string, string>} */ ({ tunnel: "le tunnel", ports: "les ports de cette machine" });

// The one sentence above the list.
/** @param {any} d @returns {string} */
export function doorsSaid(d) {
  if (d.missing) return "Rien n'est réglé : Vigie ne sait pas ce qui est ouvert (clé « doors » des réglages de la collecte).";
  const read = (d.read || []).map((/** @type {string} */ r) => SOURCE[r] || r);
  if (!read.length) return "Rien n'a pu être lu : Vigie ne sait pas ce qui est ouvert.";
  const c = d.counts || {}, gap = c.gap || 0, rest = (c.late || 0) + (c.unknown || 0);
  const first = gap > 1 ? `${gap} portes à fermer ou à déclarer.` : gap ? "1 porte à fermer ou à déclarer." : "Aucune porte à fermer parmi celles qui sont lues.";
  return `${first}${rest ? ` ${rest} à regarder.` : ""} Lu : ${read.join(", ")}.`;
}

export function doorsBoard() {
  const at = (/** @type {string} */ id) => /** @type {HTMLElement} */ (document.getElementById(id));
  return {
    /** @param {any} d */
    draw(d) {
      at("doors-panel").hidden = !d;
      if (!d) return;
      const label = Object.fromEntries((d.states || []).map((/** @type {any} */ s) => [s.id, s.label]));
      const left = 'style="text-align:left"';
      at("doorsum").textContent = doorsSaid(d);
      at("doorgrid").innerHTML = (d.doors || []).length ? `<tr><th ${left}>Porte</th><th ${left}>Vers</th><th ${left}>État</th><th ${left}>Pourquoi</th></tr>` +
        d.doors.map((/** @type {any} */ x) => `<tr><td style="text-align:left;white-space:normal"><b style="font-weight:500">${esc(x.name === "*" ? "Tous les noms" : x.name)}</b>${x.unit ? `<br><span class="meta">${esc(x.unit)}</span>` : ""}</td>` +
          `<td ${left}>${esc(KIND[x.kind] || x.kind)}</td><td style="text-align:left;color:var(${TONE[x.state] || "--muted"});font-weight:500">${esc(label[x.state] || x.state)}</td>` +
          `<td style="text-align:left;white-space:normal;font-size:12.5px;color:var(--muted)">${esc(x.why)}</td></tr>`).join("") : "";
      at("doorunread").innerHTML = (d.unread || []).length ? '<h3 class="sub">Ce qui n’est pas lu</h3>' +
        d.unread.map((/** @type {any} */ u) => `<div class="oline"><b>${esc(u.what)}</b>${u.why ? `<br><span class="meta">${esc(u.why)}</span>` : ""}</div>`).join("") : "";
    },
  };
}
