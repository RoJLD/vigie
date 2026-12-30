// The plan of the port, before anything is drawn: where each quay, each unit's place and each container stands, and
// the words of its signs and of its hovers. It only arranges what the boards already read (arrivals.js: the quays;
// flights.js: the versions): it computes no state. Kept apart from port.js so that it needs no three.js and can be tested.
//
// The ground, seen from above: the versions land on the left (x < 0), the customs gate stands at x = 0, and the quays
// reach into the water on the right, one per machine, side by side along z.
import { quays, versionText } from "./arrivals.js";
import { flights } from "./flights.js";

export const QUAY_GAP = 3.2;    // the water between two quays
export const PER_ROW = 12;      // the units of one row on a quay
export const PLACE = 2.1;       // from one unit's place to the next
export const QUAY_X = 16;       // where the quays begin
export const PLANES = 6;        // the versions shown on the apron, the newest first

const esc = (/** @type {unknown} */ s) => String(s).replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";");
/** @type {Record<string, string>} */
export const STATE = { ok: "#2fc447", late: "#fbb315", gap: "#f06a6b", unknown: "#7d8794" };
/** @type {Record<string, string>} */
export const FLIGHT = { line: "#338ced", tagged: "#f0a13c", inner: "#aab4c2", unread: "#5b6573" };
// `branch` is no colour of a state: neither late nor up to date is said of it.
/** @type {Record<string, string>} */
export const CARGO = { docked: "#2fc447", waiting: "#f0a13c", branch: "#d7dde6", unread: "#8b95a3" };
/** @type {Record<string, string>} */
const STATE_WORD = { ok: "À quai, à jour", late: "En retard", gap: "En panne ou absent", unknown: "Non lu" };
/** @type {Record<string, string>} */
const FLIGHT_WORD = { line: "Vol de ligne", tagged: "Tag public, sans annonce", inner: "Vol intérieur", unread: "Publication non lue" };

/**
 * The container of a unit's newest version, or null when nothing ties the unit to a version:
 *   docked   that version runs there: the container is at the unit's place
 *   waiting  an older version runs there, or the unit is wanted at its newest version and runs a commit that is none:
 *            the container waits before the quays
 *   branch   the unit follows a branch and runs a commit that is no version, the common case of an app that goes on
 *            past its last tag: at its place, in a colour that says neither late nor up to date
 *   unread   the reading does not say which commit runs: it waits before the quays, grey
 * @param {any} unit a row of arrivals.js @returns {string | null}
 */
export function cargoOf(unit) {
  const v = unit.version;
  if (!v || !v.newest) return null;
  if (v.running === undefined) return "unread";
  if (v.running === v.newest) return "docked";
  if (v.running === null && (unit.wanted || {}).kind !== "tag") return "branch";
  return "waiting";
}

/** @param {any} inventory @param {any} publications @param {number} [now] @returns {any} */
export function portPlan(inventory, publications, now = Date.now()) {
  const list = quays(inventory, now);
  // each quay is as wide as its rows of units need, and the quays stand side by side with water between them
  const wides = list.map((q) => Math.max(1, Math.ceil(q.rows.length / PER_ROW)) * PLACE + 1.2);
  const total = wides.reduce((sum, w) => sum + w, 0) + QUAY_GAP * Math.max(0, list.length - 1);
  let edge = -total / 2;
  const docks = list.map((q, i) => {
    const rows = Math.max(1, Math.ceil(q.rows.length / PER_ROW)), wide = wides[i] ?? 0, z = edge + wide / 2;
    edge += wide + QUAY_GAP;
    // a place per unit, row after row from the quay's start: the first of a quay is what changed lately, as on the board
    const places = q.rows.map((/** @type {any} */ r, /** @type {number} */ k) => ({
      ...r, x: QUAY_X + 3 + (k % PER_ROW) * PLACE, z: z + (Math.floor(k / PER_ROW) - (rows - 1) / 2) * PLACE, cargo: cargoOf(r),
    }));
    return { machine: q.machine, own: q.own, read: q.read, counts: q.counts, changed: q.changed, wave: q.wave || null, z, long: 3 + Math.min(PER_ROW, Math.max(1, q.rows.length)) * PLACE + 1, wide: rows * PLACE + 1.2, places };
  });
  // the containers that wait, or of which nothing is known, stand in a yard between the customs gate and the quays, in
  // their quay's row; the others are at their unit's place
  /** @type {any[]} */
  const yard = [];
  docks.forEach((d, i) => { let n = 0; for (const p of d.places) if (p.cargo === "waiting" || p.cargo === "unread") yard.push({ quay: i, unit: p.id, name: p.name, version: p.version, cargo: p.cargo, x: 4 + (n % 4) * 2.4, z: d.z + Math.floor(n++ / 4) * 1.3 }); });
  const apron = flights(publications).slice(0, PLANES).map((f, k) => ({ ...f, x: -10 - (k % 3) * 9, z: (Math.floor(k / 3) - 0.5) * 9 }));
  const half = Math.max(12, total / 2 + 3);
  return { docks, yard, apron, half, far: QUAY_X + Math.max(12, ...docks.map((d) => d.long)) + 4, empty: !docks.length };
}

// ---- the words: every text of a reading goes through esc(), a name is never HTML

/** A quay's sign: the machine and, for a read one, its counts. @param {any} dock */
export function signHtml(dock) {
  const c = dock.counts || {};
  return `<b>${esc(dock.machine)}</b><span>${dock.read ? `${esc(c.ok ?? 0)} à jour · ${esc(c.late ?? 0)} en retard · ${esc(c.gap ?? 0)} en panne` : `${esc((dock.places || []).length)} unité(s), non lues`}</span>`;
}

// The version of a unit in the words of the table (arrivals.js), so that the two views never say two things.
const versionLine = (/** @type {any} */ version) => (versionText(version) ? `<p class="meta">${esc(versionText(version).replace(/^d/, "D"))}.</p>` : "");

/** The hover of a unit's place. @param {any} unit @param {string} machine */
export function unitTip(unit, machine) {
  return `<h3>${esc(unit.name)}</h3><p><b style="color:${STATE[unit.state] || STATE.unknown}">${esc(STATE_WORD[unit.state] || unit.state)}</b> sur ${esc(machine)}</p><p class="meta">${esc(unit.why)}</p>${versionLine(unit.version)}` +
    (unit.changed && unit.was ? `<p class="meta">Un relevé l'a vu changer depuis moins d'un jour (avant : ${esc(String(STATE_WORD[unit.was] || unit.was).toLowerCase())}).</p>` : "");
}

/** The hover of a container. @param {any} crate @param {string} machine */
export function crateTip(crate, machine) {
  return `<h3>${esc(crate.name)}</h3><p class="meta">Sur ${esc(machine)}</p>${versionLine(crate.version)}` +
    (crate.cargo === "unread" ? '<p class="meta">Le relevé ne dit pas quel commit tourne ici.</p>' : "");
}

/** The hover of a version's plane. @param {any} flight */
export function flightTip(flight) {
  const when = flight.date ? "Sortie le " + new Date(flight.at).toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric" }) : "Sortie non datée";
  return `<h3>${esc(flight.repo)} ${esc(flight.tag)}</h3><p><b style="color:${FLIGHT[flight.kind] || FLIGHT.unread}">${esc(FLIGHT_WORD[flight.kind] || flight.kind)}</b></p><p class="meta">${esc(when)} · vérifications : ${esc((flight.checks || {}).word || "non lues")}</p>`;
}
