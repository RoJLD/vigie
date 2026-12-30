// The plan of the port, before anything is drawn: where each quay, each unit's place and each container stands. It
// only arranges what the boards already read (arrivals.js: the quays; flights.js: the versions): it computes no state.
// Kept apart from port.js so that it needs no three.js and can be tested.
//
// The ground, seen from above: the versions land on the left (x < 0), the customs gate stands at x = 0, and the quays
// reach into the water on the right, one per machine, side by side along z.
import { quays } from "./arrivals.js";
import { flights } from "./flights.js";

export const QUAY_GAP = 3.2;    // the water between two quays
export const PER_ROW = 12;      // the units of one row on a quay
export const PLACE = 2.1;       // from one unit's place to the next
export const QUAY_X = 16;       // where the quays begin
export const PLANES = 6;        // the versions shown on the apron, the newest first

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
      ...r, x: QUAY_X + 3 + (k % PER_ROW) * PLACE, z: z + (Math.floor(k / PER_ROW) - (rows - 1) / 2) * PLACE,
      // a container of the newest version: at its place when that version runs there, else still on the port side
      cargo: !r.version || !r.version.newest ? null : r.version.running === r.version.newest ? "docked" : r.version.running === undefined ? "unread" : "waiting",
    }));
    return { machine: q.machine, own: q.own, read: q.read, counts: q.counts, changed: q.changed, wave: q.wave || null, z, long: 3 + Math.min(PER_ROW, Math.max(1, q.rows.length)) * PLACE + 1, wide: rows * PLACE + 1.2, places };
  });
  // the containers that are not at their place wait in a yard between the customs gate and the quays, in their quay's row
  /** @type {any[]} */
  const yard = [];
  docks.forEach((d, i) => { let n = 0; for (const p of d.places) if (p.cargo && p.cargo !== "docked") yard.push({ quay: i, unit: p.id, name: p.name, tag: p.version.newest, cargo: p.cargo, x: 4 + (n % 4) * 2.4, z: d.z + Math.floor(n++ / 4) * 1.3 }); });
  const apron = flights(publications).slice(0, PLANES).map((f, k) => ({ ...f, x: -10 - (k % 3) * 9, z: (Math.floor(k / 3) - 0.5) * 9 + (k === 0 ? 0 : 0) }));
  const half = Math.max(12, total / 2 + 3);
  return { docks, yard, apron, half, far: QUAY_X + Math.max(12, ...docks.map((d) => d.long)) + 4, empty: !docks.length };
}
