// Where the planes of one lane stand: two by two, a big one alone on its row. No drawing here: numbers in, places out.

const GAP = 0.2; // between two rows
const SIDE = [-1.08, 1.32]; // the two places of a row, from the middle of the lane

/**
 * list: the planes, as { index, long, row } (`row`: it takes the two places). from: where the first row begins; they go
 * towards the far end. room: how deep they may go; past it the rows are drawn closer.
 * Returns { at: [[index, x, z], ...], end }: x from the middle of the lane, z the middle of the plane.
 */
export function park(list, from, room = Infinity) {
  const rows = [];
  let open = null;
  for (const p of list) {
    if (p.row) rows.push({ planes: [p], deep: p.long + GAP });
    else if (open) { open.planes.push(p); open.deep = Math.max(open.deep, p.long + GAP); open = null; }
    else { open = { planes: [p], deep: p.long + GAP }; rows.push(open); }
  }
  const total = rows.reduce((sum, r) => sum + r.deep, 0), closer = total > room ? room / total : 1, at = [];
  let z = from;
  for (const r of rows) {
    const middle = z - (r.deep * closer) / 2;
    r.planes.forEach((p, k) => at.push([p.index, p.row ? 0 : SIDE[k], middle]));
    z -= r.deep * closer;
  }
  return { at, end: z };
}

const ROW = 24, WIDE = 22; // past the first the lanes stand in rows of about the second

/**
 * The rows of lanes. ends: where each lane ends, from its own runway (negative). Returns { per, base, deep }: how many
 * lanes a row holds, where each row's runways begin, and how deep it goes. The first row is the nearest: the lanes come
 * sorted, so it is the one with the longest queues.
 */
export function banks(ends) {
  const n = ends.length, count = n > ROW ? Math.ceil(n / WIDE) : 1, per = Math.max(1, Math.ceil(n / count)), base = [], deep = [];
  let z = 0;
  for (let b = 0; b < count; b += 1) {
    base.push(z);
    deep.push(Math.min(-40, ...ends.slice(b * per, (b + 1) * per)));
    z += deep[b] - 21; // the runways of the next row, and the room of their signs
  }
  return { per, base, deep };
}
