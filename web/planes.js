// The airport's planes: five shapes, from the smallest pull request to the biggest, each built from a few numbers. They are
// drawings of kinds of planes, not of a maker's: no name, no mark, no livery. Each is one geometry whose vertex colours
// are shades of grey, so that the colour of a pull request's state is the only colour on it. The nose looks to +z.
import * as THREE from "/vendor/three-0.187.0.js";

// One geometry from parts, each with its shade (1: the plane's colour as it is).
export function merge(parts) {
  const at = [], normal = [], shade = [];
  for (const [part, light] of parts) {
    const g = part.index ? part.toNonIndexed() : part, p = g.attributes.position, n = g.attributes.normal;
    for (let i = 0; i < p.count; i++) {
      at.push(p.getX(i), p.getY(i), p.getZ(i));
      normal.push(n.getX(i), n.getY(i), n.getZ(i));
      shade.push(light, light, light);
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(at, 3));
  g.setAttribute("normal", new THREE.Float32BufferAttribute(normal, 3));
  g.setAttribute("color", new THREE.Float32BufferAttribute(shade, 3));
  return g;
}

function slab(points, depth) {
  const s = new THREE.Shape();
  points.forEach(([a, b], i) => (i ? s.lineTo(a, b) : s.moveTo(a, b)));
  return new THREE.ExtrudeGeometry(s, { depth, bevelEnabled: false });
}

// Lengths in rough metres, brought afterwards to `long`, the length on the tarmac. `row`: it takes the two places of a row.
const KINDS = [
  { long: 1.15, lamp: 0.95, L: 8.3, span: 11, r: 0.62, chord: 1.6, taper: 0.75, high: true, props: 1, disc: 0.95, tail: 3.4, gear: 0.75 },
  { long: 1.4, lamp: 1.05, L: 14, span: 17.6, r: 0.9, chord: 2.3, taper: 0.5, props: 2, disc: 1.3, tail: 5.5, tee: true, gear: 0.9 },
  { long: 1.75, lamp: 1.15, L: 36, span: 36, r: 2.2, chord: 6.6, sweep: 6.5, jets: 2, pod: 1.3, tail: 13 },
  { long: 2.1, lamp: 1.3, L: 70, span: 76, r: 4.3, chord: 15, sweep: 16, jets: 4, pod: 2, deck: 0.62, tail: 30 },
  { long: 3.4, lamp: 1.75, row: true, L: 84, span: 88, r: 4.3, chord: 13, sweep: 14, jets: 6, pod: 1.9, high: true, twin: true, tail: 32 },
];

function build(k) {
  const { L, span, r, chord, sweep = 0, taper = 0.35, high = false, props = 0, jets = 0, twin = false, deck = 0, tee = false, tail } = k;
  const y = r + (k.gear ?? r * 0.7), parts = [];
  const add = (g, shade) => parts.push([g, shade]);
  const wing = (half, c, tip, back, height, z, thick) =>
    slab([[0, c / 2], [half, c / 2 - back], [half, c / 2 - back - tip], [0, -c / 2], [-half, c / 2 - back - tip], [-half, c / 2 - back]], thick).rotateX(Math.PI / 2).translate(0, height, z);
  const bar = (w, h, d, x, yy, z, shade) => add(new THREE.BoxGeometry(w, h, d).translate(x, yy, z), shade);
  add(new THREE.CapsuleGeometry(r, L - 2 * r, 6, 14).rotateX(Math.PI / 2).translate(0, y, 0), 1);
  if (deck) add(new THREE.CapsuleGeometry(r * 0.8, L * deck, 6, 12).rotateX(Math.PI / 2).translate(0, y + r * 0.62, L / 2 - r * 1.5 - (L * deck) / 2), 1);
  const wy = high ? y + r * (props === 1 ? 1.05 : 0.95) : y - r * 0.35, wz = L * 0.06;
  add(wing(span / 2, chord, chord * taper, sweep, wy, wz, r * 0.16), 0.82);
  add(wing(tail / 2, chord * 0.55, chord * 0.28, sweep * 0.3, tee ? y + r + L * 0.15 : y + r * 0.4, -L * 0.43, r * 0.12), 0.82);
  const top = r + L * (twin ? 0.07 : 0.15);
  for (const x of twin ? [tail / 2, -tail / 2] : [r * 0.07]) {
    add(slab([[-L * 0.5, y], [-L * 0.36, y], [-L * 0.45, y + top], [-L * 0.52, y + top]], r * 0.14).rotateY(-Math.PI / 2).translate(x, 0, 0), 0.95);
  }
  const pod = (x, yy, z, radius, length) => add(new THREE.CylinderGeometry(radius, radius * 0.8, length, 12).rotateX(Math.PI / 2).translate(x, yy, z), 0.42);
  const propeller = (x, yy, z, radius) => { bar(radius * 2, radius * 0.14, radius * 0.06, x, yy, z, 0.12); bar(radius * 0.14, radius * 2, radius * 0.06, x, yy, z, 0.12); };
  if (props === 1) propeller(0, y, L / 2 + 0.08, k.disc);
  for (const side of [-1, 1]) {
    if (props === 2) { const x = side * span * 0.18; pod(x, wy, wz + chord * 0.35, r * 0.42, chord * 1.3); propeller(x, wy, wz + chord * 1.02, k.disc); }
    for (let i = 0; i < jets / 2; i++) { const f = [0.17, 0.29, 0.4][i]; pod(side * span * f, wy - r * 0.62, wz + chord * 0.42 - sweep * 2 * f, k.pod, k.pod * 2.6); }
  }
  bar(r * 1.2, r * 0.42, r * 0.5, 0, y + r * 0.62 + (deck ? r * 0.35 : 0), L / 2 - r * 1.05, 0.08); // the windscreen
  if (props === 1) bar(r * 1.5, r * 0.8, L * 0.2, 0, y + r * 0.62, wz, 0.2); // the cabin's glass
  const leg = y - r * 0.8;
  for (const [x, z] of [[0, L * 0.38], [r * 0.9, -L * 0.04], [-r * 0.9, -L * 0.04]]) add(new THREE.CylinderGeometry(r * 0.16, r * 0.16, leg, 8).translate(x, leg / 2, z), 0.2);
  const g = merge(parts), scale = k.long / L;
  return g.scale(scale, scale, scale);
}

/** A jet with a delta wing, for the take-off of a pull request merged fast: no maker's, no mark, nothing under its wings. */
export function jet() {
  const parts = [], add = (g, shade) => parts.push([g, shade]);
  add(new THREE.CylinderGeometry(0.05, 0.5, 3.4, 12).rotateX(Math.PI / 2).translate(0, 1.2, 4.3), 1);
  add(new THREE.CylinderGeometry(0.5, 0.62, 7.4, 12).rotateX(Math.PI / 2).translate(0, 1.2, -1.1), 1);
  add(new THREE.CylinderGeometry(0.5, 0.42, 0.7, 12).rotateX(Math.PI / 2).translate(0, 1.2, -5), 0.25);
  add(slab([[0, 2.2], [4.1, -3.6], [4.1, -4.3], [0, -4.3], [-4.1, -4.3], [-4.1, -3.6]], 0.14).rotateX(Math.PI / 2).translate(0, 1.15, 0), 0.82);
  add(slab([[-4.9, 1.5], [-2, 1.5], [-4.3, 3.8], [-5.2, 3.8]], 0.12).rotateY(-Math.PI / 2).translate(0.06, 0, 0), 0.95);
  add(new THREE.CapsuleGeometry(0.34, 1.3, 6, 10).rotateX(Math.PI / 2).translate(0, 1.62, 2.2), 0.1);
  const g = merge(parts);
  return g.scale(0.1, 0.1, 0.1); // one long: brought to the length of the plane it stands for
}

/** The five planes, the smallest first: their geometry, their length on the tarmac, where their lamp is. */
export const planes = () => KINDS.map((k) => ({ geometry: build(k), long: k.long, lamp: k.lamp, row: Boolean(k.row) }));
