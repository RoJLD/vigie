// The departures board as an airport: one runway per repository, one plane per open pull request. It draws what it is
// given and says what is picked; the texts, the table and the readings are departures.js's. Loaded only when the view is
// asked for, with three.js (web/vendor, MIT).
//
// Each lane, from the front: the runway (the merge), the planes ready to go, the hall of the tests, as long as they last,
// then the planes that wait for them beside a strip as long as that wait, and the drafts at the far end. Behind them all,
// one hangar per repository without a pull request. Past two dozen repositories the lanes stand in several rows, one
// behind the other (parking.js, banks), so that each stays wide enough to be read.
import * as THREE from "/vendor/three-0.187.0.js";
import { onScreen } from "/onscreen.js";
import { banks, park } from "/parking.js";
import { jet, merge, planes as planeKinds } from "/planes.js";

export const PLANE = { free: "#338ced", crossing: "#f08238", conflict: "#dc3c3d", draft: "#8b95a3" };
const BARE = "#c3cf7a"; // a prototype: the primer of a plane nobody has painted
export const LAMP = { ok: "#2fc447", bad: "#f06a6b", run: "#58a6ff", wait: "#fbb315", none: "#5b6573" };
export const LANE = { stuck: "#f06a6b", watch: "#fbb315", ok: "#2fc447" };

const LW = 5.4; // the width of a lane
const READY = 10.6, REVIEW = -12.2; // how deep the ready ones go, and where those that lack only a review begin
const HALL = -25; // where the hall of the tests begins
const SHED = 3.2; // the room of one hangar
const GHOSTS = 48;
const USUAL = 2; // the plane of a pull request whose size was not read, and of the white ones that take off
// The mast over a plane, from the bottom: one light per step to the merge. An older reading has its tests alone.
const OLD = { green: "ok", red: "bad", running: "run", queued: "wait" };
const mast = (p) => (p.prototype ? [] : p.steps ? [p.steps.quick, p.steps.full, p.steps.review].filter((s) => s != null) : [OLD[p.tests.state] || "none"]);
const paint = (p) => (p.prototype ? BARE : PLANE[p.state] || PLANE.free);
const kindOf = (p) => (Number.isInteger(p.size) && p.size >= 0 && p.size <= 4 ? p.size : USUAL);

// ---- the sky over a lane: where its queue goes (0: stable, 1: it grows a little, 2: it grows fast)
function skyMaterial(kind) {
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d");
  const disc = (x, y, r, fill) => { g.fillStyle = fill; g.beginPath(); g.arc(x, y, r, 0, 7); g.fill(); };
  if (kind < 2) disc(kind ? 44 : 64, kind ? 44 : 64, kind ? 26 : 34, "#ffd45c");
  if (kind) {
    const cloud = kind > 1 ? "#5d687a" : "#eef2f7";
    disc(42, 74, 22, cloud); disc(68, 62, 28, cloud); disc(94, 76, 20, cloud);
    g.fillRect(42, 74, 52, 22);
  }
  if (kind > 1) {
    g.fillStyle = "#ffd45c";
    g.beginPath();
    [[70, 84], [52, 108], [64, 108], [56, 126], [84, 100], [71, 100], [80, 84]].forEach(([a, b], i) => (i ? g.lineTo(a, b) : g.moveTo(a, b)));
    g.fill();
  }
  const map = new THREE.CanvasTexture(c);
  map.colorSpace = THREE.SRGBColorSpace;
  return new THREE.SpriteMaterial({ map, depthWrite: false, fog: false, toneMapped: false });
}

function duskTexture() {
  const c = document.createElement("canvas");
  c.width = 2; c.height = 256;
  const g = c.getContext("2d"), a = g.createLinearGradient(0, 0, 0, 256);
  a.addColorStop(0, "#4f658a"); a.addColorStop(0.3, "#75839a"); a.addColorStop(1, "#d9a983"); // 0.3: the fog's colour, where the ground ends
  g.fillStyle = a;
  g.fillRect(0, 0, 2, 256);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

/**
 * stage: the element it fills. label(repo): the HTML of a runway's sign. tip(repo, plane): the HTML of the hover.
 * onPick(repo index, plane index): something was picked (-1: none). onQuiet(index): a hangar was.
 * onAdd(repo index, plane index): one more, or one less, among the chosen (Ctrl or Shift and a click). It throws where WebGL is not there.
 */
export function airport(stage, { label, tip, onPick, onQuiet = () => {}, onAdd = () => {}, describedBy = "" }) {
  const canvas = document.createElement("canvas");
  canvas.tabIndex = 0;
  canvas.setAttribute("aria-label", "Aéroport : une piste par dépôt, un avion par PR ouverte. Le tableau donne la même chose en texte.");
  if (describedBy) canvas.setAttribute("aria-describedby", describedBy);
  const hover = document.createElement("div");
  hover.className = "airtip";
  hover.hidden = true;
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: "low-power" });
  stage.prepend(canvas);
  stage.append(hover);
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;
  renderer.shadowMap.autoUpdate = false; // what casts one moves only with a new reading (build)
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.15;

  const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(36, 1, 1, 1600);
  scene.background = duskTexture();
  scene.fog = new THREE.Fog("#75839a", 130, 330);
  scene.add(new THREE.HemisphereLight("#cfe0ff", "#33443a", 1.5));
  const sun = new THREE.DirectionalLight("#ffe2bd", 2.6);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  sun.shadow.bias = -0.0006;
  scene.add(sun, sun.target);
  const mat = (color, more = {}) => new THREE.MeshStandardMaterial({ color, roughness: 0.92, ...more });
  const land = new THREE.Mesh(new THREE.PlaneGeometry(4000, 4000), mat("#41594a"));
  land.rotation.x = -Math.PI / 2;
  land.position.y = -0.12;
  land.receiveShadow = true;
  scene.add(land);

  // what stays from one reading to the next: the shapes and the materials
  const kinds = planeKinds(), skies = [0, 1, 2].map(skyMaterial);
  const M = {
    tarmac: mat("#4a525e"), strip: mat("#333a44"), white: mat("#eef1f5"), test: mat("#7f6de0"), wait: mat("#00977b"), dull: mat("#667080"),
    wall: mat("#8f9bab"), fence: mat("#c9a24a"), shed: mat("#6f7f93"), shut: mat("#4c5663"), roof: mat("#39424f"), gone: mat("#3d434b"), glass: mat("#9fc6e8", { emissive: "#ffd89a", emissiveIntensity: 0.35, roughness: 0.3 }),
    plane: new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.42, metalness: 0.12 }), lamp: new THREE.MeshBasicMaterial({ toneMapped: false }),
    ghost: new THREE.MeshStandardMaterial({ vertexColors: true, color: "#fff", transparent: true, opacity: 0.75, roughness: 0.4 }),
    hall: new THREE.MeshStandardMaterial({ color: "#a596ff", transparent: true, opacity: 0.2, roughness: 0.3, depthWrite: false }),
    hallDull: new THREE.MeshStandardMaterial({ color: "#b9c1cc", transparent: true, opacity: 0.2, roughness: 0.3, depthWrite: false }),
    wake: new THREE.MeshBasicMaterial({ color: "#fff", transparent: true, opacity: 0.55, depthWrite: false, toneMapped: false }),
    gate: Object.fromEntries(Object.entries(LANE).map(([k, c]) => [k, mat(c, { emissive: c, emissiveIntensity: 0.35 })])),
  };
  const swift = jet(), wake = new THREE.ConeGeometry(0.07, 1, 8).rotateX(-Math.PI / 2).translate(0, 0, -0.5); // from the nozzle, thinner and thinner
  const bulb = new THREE.SphereGeometry(0.17, 12, 8);
  const ring = new THREE.Mesh(new THREE.RingGeometry(1.15, 1.4, 40), new THREE.MeshBasicMaterial({ color: "#fff", transparent: true, opacity: 0.95, toneMapped: false }));
  const halo = new THREE.Mesh(new THREE.PlaneGeometry(LW - 0.2, 1), new THREE.MeshBasicMaterial({ color: "#9fc9ff", transparent: true, opacity: 0.16, depthWrite: false }));
  // the chosen ones: a flat square under each, so that it is not taken for the picked one's ring
  const squares = new THREE.InstancedMesh(new THREE.RingGeometry(1.25, 1.55, 4, 1, Math.PI / 4).rotateX(-Math.PI / 2), new THREE.MeshBasicMaterial({ color: "#ffd45c", toneMapped: false }), 400);
  squares.count = 0;
  squares.frustumCulled = false;
  scene.add(squares);
  ring.rotation.x = halo.rotation.x = -Math.PI / 2;
  ring.visible = halo.visible = false;
  scene.add(ring, halo);

  let repos = [], places = [], order = [], far = -40, world = null, fleet = [], lamps = null, ghosts = null, flying = [], phase = [], signs = [], built = [], days = 2, sheds = [], cols = 1, field = 0, lights = [], trips = [], leaving = [], was = null, rows = banks([]), fast = 10;
  let sel = { lane: -1, plane: -1 }, moving = true, dirty = true, W = 1, H = 1, touched = false, dead = false, sized = false;
  const o = new THREE.Object3D(), color = new THREE.Color(), v = new THREE.Vector3();
  const X = (i) => (i % rows.per - (rows.per - 1) / 2) * LW, Z = (i) => rows.base[Math.floor(i / rows.per)] ?? 0;

  // ---- where each plane stands: two by two, a big one alone on its row, the ready ones at the runway
  function stand() {
    places = repos.map((r) => {
      const length = r.tests ? 1.9 + Math.min(60, r.tests.run) * 0.17 : 1.9, back = HALL - length, at = [];
      const zone = { ready: [], review: [], control: [], waiting: [], parked: [], prototype: [] };
      r.prs.forEach((p, index) => (zone[p.zone] || zone.waiting).push({ index, ...kinds[kindOf(p)] }));
      const put = (list, from, room) => {
        const { at: spots, end } = park(list, from, room);
        for (const [index, x, z] of spots) at[index] = [x, z];
        return end;
      };
      put(zone.ready, -0.6, READY);
      put(zone.review, REVIEW, -HALL + REVIEW - 0.8);
      put(zone.control, HALL - 0.2, length - 0.4);
      const end = put(zone.waiting, back - 0.6);
      const last = put(zone.parked, end - (zone.parked.length ? 1.2 : 0)), pad = last - 1.4;
      return zone.prototype.length ? { at, length, back, pad, end: put(zone.prototype, pad - 0.3) - 0.3 } : { at, length, back, end: last };
    });
    rows = banks(places.map((p) => Math.min(-40, p.end) - 3));
    places.forEach((p, i) => { p.at = p.at.map(([x, z]) => [X(i) + x, Z(i) + z]); });
    far = rows.base.at(-1) + rows.deep.at(-1);
    // the hangars, behind the terminal, in rows as wide as the runways
    cols = Math.max(12, Math.floor(rows.per * LW / SHED));
    field = far - 11;
  }

  const deepOf = (i) => rows.deep[Math.floor(i / rows.per)];
  const shedAt = (k) => [(k % cols - (Math.min(cols, sheds.length) - 1) / 2) * SHED, field - Math.floor(k / cols) * SHED];
  const back = () => (sheds.length ? field - Math.ceil(sheds.length / cols) * SHED : far - 7);
  function build() {
    trips = [];
    for (const l of leaving) scene.remove(l.mesh);
    leaving = [];
    if (world) {
      scene.remove(world);
      for (const m of [...fleet.map((f) => f.mesh), lamps, ghosts]) m.dispose();
      for (const g of built) g.dispose();
    }
    world = new THREE.Group();
    scene.add(world);
    // The boxes of one material are drawn as one: twenty lanes are some five hundred of them.
    const boxes = new Map();
    const box = (w, h, d, m, x, y, z, casts) => {
      if (!boxes.has(m)) boxes.set(m, { parts: [], casts: Boolean(casts) });
      boxes.get(m).parts.push([new THREE.BoxGeometry(w, h, d).translate(x, y, z), 1]);
    };
    const wide = rows.per * LW;
    repos.forEach((r, i) => {
      const z0 = Z(i), lay = (w, h, d, m, bx, by, bz, casts) => box(w, h, d, m, bx, by, bz + z0, casts);
      const x = X(i), { length, back: behind } = places[i], gate = M.gate[r.state] || M.gate.ok, grows = r.opened - r.closed;
      lay(LW - 0.5, 0.08, -deepOf(i), M.tarmac, x, -0.05, deepOf(i) / 2);
      // the runway says whose it is: two lines at its edges when public, a fence when private, two ends for a fork
      if (r.fork) { lay(LW - 0.5, 0.1, 6.5, M.strip, x, -0.03, 3.75); for (const s of [-1, 1]) lay(1.9, 0.1, 4.5, M.strip, x + s * 1.5, -0.03, 9.25); }
      else lay(LW - 0.5, 0.1, 11, M.strip, x, -0.03, 6);
      for (const s of [-1, 1]) {
        const edge = x + s * (LW / 2 - 0.36);
        if (r.private) {
          for (let z = 0.7; z < 11.6; z += 1.8) lay(0.12, 0.75, 0.12, M.fence, edge, 0.38, z, true);
          for (const y of [0.35, 0.66]) lay(0.05, 0.06, 10.9, M.fence, edge, y, 6.1);
        } else if (r.private === false) lay(0.1, 0.02, 10.8, M.white, edge - s * 0.12, 0.04, 6);
      }
      lay(LW - 1.2, 0.02, 0.14, M.white, x, 0.02, REVIEW + 0.5);
      // the prototypes' own pad, marked out on the ground
      const { pad, end } = places[i];
      if (pad !== undefined) {
        for (const z of [pad, end]) lay(LW - 0.9, 0.02, 0.16, M.fence, x, 0.03, z);
        for (const s of [-1, 1]) lay(0.16, 0.02, pad - end, M.fence, x + s * (LW / 2 - 0.53), 0.03, (pad + end) / 2);
      }
      for (let z = 1.5; z < (r.fork ? 6.4 : 9.4); z += 2.3) lay(0.16, 0.02, 1.1, M.white, x, 0.04, z);
      for (const s of [-1.5, -0.9, 0.9, 1.5]) lay(0.28, 0.02, 1.4, M.white, x + s, 0.04, 10.5);
      lay(LW - 0.9, 1.7, length, r.tests ? M.hall : M.hallDull, x, 0.88, HALL - length / 2);
      lay(LW - 0.9, 0.03, length, r.tests ? M.test : M.dull, x, 0.045, HALL - length / 2);
      for (const z of [HALL, behind]) {
        for (const s of [-1, 1]) lay(0.2, 2, 0.2, gate, x + s * (LW / 2 - 0.42), 1, z, true);
        lay(LW - 0.64, 0.34, 0.3, gate, x, 2.02, z, true);
      }
      if (r.tests) { const w = Math.min(26, r.tests.wait_high * 0.11); if (w > 0.05) lay(0.5, 0.04, w, M.wait, x - LW / 2 + 0.55, 0.05, behind - w / 2); }
      const sky = new THREE.Sprite(skies[grows >= 10 ? 2 : grows > 2 ? 1 : 0]);
      sky.position.set(x, 4.1, HALL + z0);
      sky.scale.set(1.9, 1.9, 1);
      world.add(sky);
    });
    // the terminal and its tower
    box(wide * 0.34, 2.6, 3.2, M.wall, 0, 1.3, far - 5, true);
    box(wide * 0.34 - 0.6, 0.8, 0.1, M.glass, 0, 1.5, far - 3.36);
    box(1.3, 8, 1.3, M.wall, wide * 0.24, 4, far - 5, true);
    box(2.7, 1.5, 2.7, M.glass, wide * 0.24, 8.6, far - 5, true);
    box(3.1, 0.25, 3.1, M.wall, wide * 0.24, 9.5, far - 5, true);
    sheds.forEach((r, k) => {
      const [x, z] = shedAt(k), wall = r.archived ? M.gone : M.shed;
      box(2.3, r.archived ? 0.7 : 1.15, 2, wall, x, r.archived ? 0.35 : 0.58, z, true);
      box(2.5, 0.16, 2.2, r.archived ? M.gone : M.roof, x, r.archived ? 0.76 : 1.22, z, true);
      box(1.6, 0.72, 0.06, r.archived || r.private ? M.shut : M.glass, x, 0.38, z + 1.02);
      if (r.fork) box(0.12, 0.74, 0.08, M.white, x, 0.38, z + 1.04);
    });
    built = [];
    for (const [m, { parts, casts }] of boxes) {
      const b = new THREE.Mesh(merge(parts), m);
      b.castShadow = casts;
      b.receiveShadow = true;
      built.push(b.geometry);
      world.add(b);
    }
    renderer.shadowMap.needsUpdate = true;

    order = repos.flatMap((r, i) => r.prs.map((_, j) => [i, j]));
    // one mesh per kind of plane, each with the planes it draws
    fleet = kinds.map(({ geometry }, kind) => {
      const who = order.filter(([i, j]) => kindOf(repos[i].prs[j]) === kind), mesh = new THREE.InstancedMesh(geometry, M.plane, Math.max(1, who.length));
      mesh.count = who.length;
      mesh.castShadow = mesh.receiveShadow = true;
      mesh.frustumCulled = false;
      who.forEach(([i, j], k) => {
        const [x, z] = places[i].at[j];
        o.rotation.set(0, 0, 0); o.scale.setScalar(1); o.position.set(x, 0, z); o.updateMatrix();
        mesh.setMatrixAt(k, o.matrix);
        mesh.setColorAt(k, color.set(paint(repos[i].prs[j])));
      });
      mesh.computeBoundingSphere();
      return { mesh, who };
    });
    lights = [];
    order.forEach(([i, j]) => mast(repos[i].prs[j]).forEach((state, level) => lights.push({ i, j, state, level })));
    lamps = new THREE.InstancedMesh(bulb, M.lamp, Math.max(1, lights.length));
    ghosts = new THREE.InstancedMesh(kinds[USUAL].geometry, M.ghost, GHOSTS);
    lamps.count = lights.length;
    ghosts.count = 0;
    lamps.frustumCulled = ghosts.frustumCulled = false;
    lights.forEach((l, k) => { shine(k); lamps.setColorAt(k, color.set(LAMP[l.state] || LAMP.none)); });
    lamps.computeBoundingSphere();
    world.add(...fleet.map((f) => f.mesh), lamps, ghosts);
    flying = [];
    phase = repos.map((_, i) => phase[i] ?? Math.random());
    const reach = Math.max(wide / 2 + 8, 30, cols * SHED / 2 + 4);
    sun.position.set(-50, 62, far / 2 + 48);
    sun.target.position.set(0, 0, far / 2 + 4);
    Object.assign(sun.shadow.camera, { left: -reach, right: reach, top: -back() / 2 + 34, bottom: back() / 2 - 34, near: 1, far: 420 - far });
    sun.shadow.camera.updateProjectionMatrix();

    for (const s of signs) s.remove();
    sizes = [];
    stage.classList.toggle("many", repos.length > 12);
    signs = repos.map((r, i) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "airsign";
      b.tabIndex = -1;
      b.innerHTML = label(r);
      b.onclick = () => pick(i, -1, true);
      stage.append(b);
      return b;
    });
    dirty = true;
  }

  // One light of a mast, over its plane; `at` while the plane rolls.
  function shine(k, at = null, big = 1) {
    const { i, j, state, level } = lights[k], [x, z] = places[i].at[j];
    o.rotation.set(0, 0, 0);
    o.position.set(at ? at[0] : x, kinds[kindOf(repos[i].prs[j])].lamp + level * 0.4 + (at ? at[1] : 0), at ? at[2] : z);
    o.scale.setScalar((state === "none" ? 0.6 : 1) * big);
    o.updateMatrix();
    lamps.setMatrixAt(k, o.matrix);
  }

  // ---- what changed since the last reading, shown moving: from where each plane stood to where it stands now
  const key = (r, p) => r.repo + "#" + p.number;
  function remember() {
    was = new Map(repos.flatMap((r, i) => r.prs.map((p, j) => [key(r, p), { lane: r.repo, number: p.number, off: places[i].at[j][0] - X(i), z: places[i].at[j][1] - Z(i), kind: kindOf(p), paint: paint(p) }])));
  }
  function changes(before) {
    const lane = new Map(repos.map((r, i) => [r.repo, i]));
    fleet.forEach(({ mesh, who }) => who.forEach(([i, j], k) => {
      const [x, z] = places[i].at[j], old = before.get(key(repos[i], repos[i].prs[j]));
      const from = old ? [X(i) + old.off, 0, Z(i) + old.z] : [x, 9, Z(i) + deepOf(i) - 14];       // a new one lands from behind
      if (old && Math.hypot(from[0] - x, from[2] - z) < 0.05) return;
      trips.push({ mesh, k, from, to: [x, z], t: 0, lasts: old ? 2.6 : 3.4, lights: lights.flatMap((l, n) => (l.i === i && l.j === j ? [n] : [])) });
    }));
    const here = new Set(repos.flatMap((r) => r.prs.map((p) => key(r, p))));
    for (const [id, old] of before) {
      const i = lane.get(old.lane);
      if (here.has(id) || i === undefined || leaving.length >= 24) continue;
      const gone = (repos[i].merged || []).find((m) => m.number === old.number);
      depart(i, old, [X(i) + old.off, Z(i) + old.z], Boolean(gone), gone?.minutes != null && gone.minutes < fast);
    }
  }
  // `quick`: it was open for a few minutes only. It leaves as a jet, as long as its own plane and of its colour.
  function depart(i, { kind, paint: colour }, [x, z], merged, quick) {
    const mesh = new THREE.Mesh(quick ? swift : kinds[kind].geometry, new THREE.MeshStandardMaterial({ vertexColors: true, color: colour, roughness: 0.42 }));
    mesh.position.set(x, 0, z);
    if (quick) {
      mesh.scale.setScalar(kinds[kind].long);
      const trail = new THREE.Mesh(wake, M.wake);
      trail.position.set(0, 0.12, -0.5);
      mesh.add(trail);
    }
    scene.add(mesh);
    leaving.push({ mesh, x: X(i), base: Z(i), merged, quick, speed: quick ? 5 : 3, t: 0 });
  }
  function travel(dt) {
    if (trips.length) {
      trips = trips.filter((m) => {
        m.t = Math.min(1, m.t + dt / m.lasts);
        const e = m.t * m.t * (3 - 2 * m.t), at = [m.from[0] + (m.to[0] - m.from[0]) * e, m.from[1] * (1 - e) ** 2, m.from[2] + (m.to[1] - m.from[2]) * e];
        o.rotation.set(at[1] > 0.05 ? -0.06 : 0, 0, 0); o.position.set(...at); o.scale.setScalar(1); o.updateMatrix();
        m.mesh.setMatrixAt(m.k, o.matrix);
        m.mesh.instanceMatrix.needsUpdate = true;
        for (const n of m.lights) shine(n, at);
        return m.t < 1;
      });
      lamps.instanceMatrix.needsUpdate = true;
      renderer.shadowMap.needsUpdate = true;
      dirty = true;
    }
    if (leaving.length) {
      leaving = leaving.filter((l) => {
        const q = l.mesh.position;
        l.t += dt;
        if (l.merged) {
          // to the middle of its runway, then off
          q.x += (l.x - q.x) * Math.min(1, dt * 1.5);
          l.speed += dt * (q.z - l.base > -2 ? 14 : 5) * (l.quick ? 1.8 : 1);
          if (l.quick) l.mesh.children[0].scale.z = Math.min(9, l.speed * 0.28);
          q.z += l.speed * dt;
          const up = Math.max(0, q.z - l.base - 5);
          q.y = up * up * 0.018 + up * 0.05;
          l.mesh.rotation.x = -Math.min(0.32, up * 0.05);
        } else l.mesh.scale.setScalar(Math.max(0.01, 1 - l.t / 1.6));
        const stays = l.merged ? q.z - l.base < 46 : l.t < 1.6;
        if (!stays) { scene.remove(l.mesh); l.mesh.material.dispose(); }
        return stays;
      });
      dirty = true;
    }
  }

  // ---- the camera: an orbit around a point of the ground
  const V = { x: 0, z: -13, d: 90, yaw: -0.1, pitch: 0.5 };
  let goal = null;
  function place() {
    const half = Math.max(1, rows.per * LW / 2);
    V.pitch = Math.max(0.12, Math.min(1.54, V.pitch));
    V.d = Math.max(9, Math.min(520, V.d));
    scene.fog.near = 110 + V.d * 1.1; scene.fog.far = 280 + V.d * 1.8;       // the far end stays clear from any height
    V.x = Math.max(-half, Math.min(half, V.x));
    V.z = Math.max(back(), Math.min(22, V.z));
    const flat = Math.cos(V.pitch) * V.d;
    camera.position.set(V.x + Math.sin(V.yaw) * flat, Math.sin(V.pitch) * V.d, V.z + Math.cos(V.yaw) * flat);
    camera.lookAt(V.x, 0, V.z);
    camera.updateMatrixWorld();
  }
  // The whole airport, as large as the frame lets it: the camera backs off until every corner is in, `low` left under it.
  function fit(yaw, pitch, low) {
    const keep = { ...V }, half = rows.per * LW / 2, found = { x: 0, z: -22, yaw, pitch, d: 30 };
    const y = (x, z) => { v.set(x, 0, z).project(camera); return v.y; };
    const end = back() - 1;
    for (; found.d < 500; found.d *= 1.03) {
      // the front edge put at `low` first: moving along the ground changes what the sides need
      Object.assign(V, found);
      let lo = far, hi = 22;
      for (let k = 0; k < 14; k++) {
        V.z = (lo + hi) / 2;
        place();
        if (Math.min(y(-half, 12.5), y(half, 12.5)) < low - 1) lo = V.z; else hi = V.z;
      }
      found.z = V.z;
      let side = 0, top = -9;
      for (const [x, z] of [[-half, 12.5], [half, 12.5], [-half, end], [half, end]]) {
        top = Math.max(top, y(x, z)); side = Math.max(side, Math.abs(v.x));
      }
      if (side < (W > 760 ? 0.93 : 1.02) && top < 0.9) break;
    }
    Object.assign(V, keep);
    return found;
  }
  // The room left under the runways is the signs': as many rows as their names need, so that they cover no plane.
  function whole() {
    measure();
    const lines = Math.min(4, Math.max(1, Math.ceil(sizes.slice(0, rows.per).reduce((sum, [w]) => sum + w + 6, 0) / (W * 0.8)))), tall = sizes.length ? sizes[0][1] + 3 : 0;
    return fit(-0.1, W > 760 ? Math.min(0.6, 0.36 + 0.04 * rows.base.length) : 0.8, Math.min(0.5, 0.06 + lines * tall * 2 / H));
  }
  function go(to) {
    if (moving) goal = { ...V, ...to };
    else { Object.assign(V, to); goal = null; }
    dirty = true;
  }
  function look() {
    if (sel.lane < 0) return go(whole());
    const p = sel.plane >= 0 ? places[sel.lane].at[sel.plane] : null, aside = W > 760;
    go(p ? { x: p[0] + (aside ? 2.4 : 0), z: p[1], d: 21 * Math.max(1, kinds[kindOf(repos[sel.lane].prs[sel.plane])].long / 2.1), yaw: 0.42, pitch: 0.5 } : { x: X(sel.lane) + (aside ? 3 : 0), z: Z(sel.lane) - 16, d: 56, yaw: 0.22, pitch: 0.62 });
  }

  // ---- the signs, real buttons over the picture; the zones' names at its left
  const zones = [["Piste : la fusion", 6], ["Prêtes à fusionner", -5], ["À relire", -18], ["Contrôle : les tests", HALL - 1.5], ["En attente", HALL - 12]].map(([text, z]) => {
    const e = document.createElement("div");
    e.className = "airzone";
    e.textContent = text;
    stage.append(e);
    return [e, z];
  });
  // Their sizes change with a reading or with the frame only: read once, not at each picture.
  let sizes = [], zoneSizes = [];
  function measure() {
    if (sizes.length === signs.length && sizes.every(([w]) => w)) return;
    sizes = signs.map((b) => [b.offsetWidth, b.offsetHeight]);
    zoneSizes = zones.map(([e]) => e.offsetWidth);
  }
  const screen = (x, y, z) => { v.set(x, y, z).project(camera); return [(v.x + 1) / 2 * W, (1 - v.y) / 2 * H, v.z]; };
  function put(e, x, y, shown) {
    e.style.transform = `translate(${Math.round(x)}px,${Math.round(y)}px)`;
    e.style.visibility = shown ? "visible" : "hidden";
  }
  function writeSigns() {
    measure();
    // The picked one, then the stuck ones and the longest queues choose first: under its runway, or a row or two lower or
    // higher. A name that would cover another is left out, wherever the camera is.
    const taken = [], free = (x, y, w, h) => taken.every(([a, b, c, e]) => x > a + c + 3 || x + w < a - 3 || y > b + e + 2 || y + h < b - 2);
    signs.map((b, i) => [b, screen(X(i), 0, Z(i) + 12.4), i])
      .sort((a, b) => (b[2] === sel.lane) - (a[2] === sel.lane) || a[2] - b[2])
      .forEach(([b, [px, py, depth], i]) => {
        const [w, h] = sizes[i], x = px - w / 2;
        const near = depth < 1 && px > 0 && px < W && py > -20 && py < H + 60;
        const left = Math.max(4, Math.min(W - w - 4, x)), first = Math.max(4, Math.min(H - h - 4, py));
        const y = near ? (i < rows.per ? [0, 1, 2, 3, -1] : [0, 1]).map((k) => first + k * (h + 3)).find((t) => t >= 4 && t <= H - h - 4 && free(left, t, w, h)) : undefined;
        if (y !== undefined) taken.push([left, y, w, h]);
        b.classList.toggle("here", i === sel.lane);
        put(b, left, y ?? 0, y !== undefined);
      });
    zones.forEach(([e, z], k) => {
      const [x, y, depth] = screen(-rows.per * LW / 2 - 0.6, 0, z + (sel.lane < 0 ? 0 : Z(sel.lane))), left = Math.max(4, x - zoneSizes[k] - 4);
      const shown = repos.length > 0 && x > 0 && y > 8 && y < H - 16 && depth < 1 && free(left, y - 10, zoneSizes[k], 18);
      if (shown) taken.push([left, y - 10, zoneSizes[k], 18]);
      put(e, left, y - 10, shown);
    });
  }

  function mark() {
    const lane = places[sel.lane], p = lane && sel.plane >= 0 ? lane.at[sel.plane] : null;
    halo.visible = Boolean(lane);
    if (lane) {
      const end = Math.min(lane.end, HALL - 7);
      halo.position.set(X(sel.lane), 0.09, Z(sel.lane) + (11.5 + end) / 2);
      halo.scale.y = 11.5 - end;
    }
    ring.visible = Boolean(p);
    if (p) {
      ring.position.set(p[0], 0.1, p[1]);
      ring.scale.setScalar(kinds[kindOf(repos[sel.lane].prs[sel.plane])].long / kinds[USUAL].long);
    }
    dirty = true;
  }
  function pick(lane, plane, fly) {
    sel = { lane, plane };
    mark();
    if (fly) look();
    onPick(lane, plane);
  }

  // ---- drawn only when something has changed or moves, and only while it is on screen
  let last = 0;
  function frame(now) {
    if (dead) return;
    window.requestAnimationFrame(frame);
    const dt = Math.min(0.05, (now - last) / 1000);
    last = now;
    // nothing is drawn while the airport is out of the frame, and what was moving goes on once it is back
    if (document.hidden || !stage.offsetParent || !world || !eye.seen()) return;
    if (goal) {
      let on = false;
      for (const k in goal) { const gap = goal[k] - V[k]; if (Math.abs(gap) > 0.004) { V[k] += gap * Math.min(1, dt * 6); on = true; } }
      if (!on) goal = null;
      dirty = true;
    }
    if (trips.length || leaving.length) travel(dt);
    if (moving) {
      // The white planes play the pace of the merges of the reading's window again, a quarter of an hour a second.
      repos.forEach((r, i) => {
        phase[i] += r.closed / (days * 24) * 0.25 * dt;
        if (phase[i] >= 1) { phase[i] %= 1; if (flying.length < GHOSTS) flying.push({ x: X(i), base: Z(i), z: 0.6, speed: 2 }); }
      });
      if (flying.length || ghosts.count) {
        flying = flying.filter((g) => g.z < 30);
        flying.forEach((g, k) => {
          g.speed += dt * 13; g.z += g.speed * dt;
          const up = Math.max(0, g.z - 5);
          o.position.set(g.x, up * up * 0.018 + up * 0.05, g.base + g.z); o.rotation.set(-Math.min(0.32, up * 0.05), 0, 0); o.scale.setScalar(1); o.updateMatrix();
          ghosts.setMatrixAt(k, o.matrix);
        });
        ghosts.count = flying.length;
        ghosts.instanceMatrix.needsUpdate = true;
        dirty = true;
      }
      let blinks = false;
      if (!trips.length) lights.forEach((l, k) => { if (l.state === "run" && was?.has(key(repos[l.i], repos[l.i].prs[l.j]))) { shine(k, null, 1.2 + 0.4 * Math.sin(now / 230)); blinks = true; } });
      if (blinks) { lamps.instanceMatrix.needsUpdate = true; dirty = true; }
    }
    if (dirty) { dirty = false; place(); renderer.render(scene, camera); writeSigns(); }
  }

  // ---- the mouse, the fingers, the keyboard
  const ray = new THREE.Raycaster(), pointer = new THREE.Vector2(), ground = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);
  function under(e) {
    if (!world) return null;
    const box = canvas.getBoundingClientRect();
    pointer.set((e.clientX - box.left) / W * 2 - 1, 1 - (e.clientY - box.top) / H * 2);
    ray.setFromCamera(pointer, camera);
    const hit = ray.intersectObjects([...fleet.map((f) => f.mesh), lamps])[0];
    if (hit?.object === lamps) { const l = lights[hit.instanceId]; return [l.i, l.j]; }
    if (hit) return fleet.find((f) => f.mesh === hit.object).who[hit.instanceId];
    const p = ray.ray.intersectPlane(ground, v);
    if (p && p.z < field + SHED / 2) {
      const k = Math.round((field - p.z) / SHED) * cols + Math.round(p.x / SHED + (Math.min(cols, sheds.length) - 1) / 2);
      return sheds[k] && Math.abs(p.x - shedAt(k)[0]) < SHED / 2 ? { shed: k } : null;
    }
    const row = p ? rows.base.findIndex((base, b) => p.z < base + 12 && p.z > base + rows.deep[b]) : -1, col = p ? Math.round(p.x / LW + (rows.per - 1) / 2) : -1;
    const lane = row * rows.per + col;
    return row >= 0 && col >= 0 && col < rows.per && lane < repos.length ? [lane, -1] : null;
  }
  const fingers = new Map();
  let down = null, pinch = 0;
  canvas.addEventListener("pointerdown", (e) => {
    canvas.setPointerCapture(e.pointerId);
    fingers.set(e.pointerId, [e.clientX, e.clientY]);
    down = { x: e.clientX, y: e.clientY, slide: Boolean(e.button || e.shiftKey), moved: false };
    hover.hidden = true;
  });
  canvas.addEventListener("pointermove", (e) => {
    const from = fingers.get(e.pointerId);
    if (from) {
      const dx = e.clientX - from[0], dy = e.clientY - from[1];
      fingers.set(e.pointerId, [e.clientX, e.clientY]);
      if (Math.hypot(e.clientX - down.x, e.clientY - down.y) > 4) down.moved = true;
      if (!down.moved) return;
      touched = true; goal = null; dirty = true;
      canvas.classList.add("drag");
      if (fingers.size === 2) {
        const [a, b] = [...fingers.values()], apart = Math.hypot(a[0] - b[0], a[1] - b[1]);
        if (pinch) V.d *= pinch / Math.max(1, apart);
        pinch = apart;
      } else if (down.slide) {
        const k = V.d / H * 0.75, c = Math.cos(V.yaw), s = Math.sin(V.yaw);
        V.x -= (dx * c + dy * s) * k;
        V.z += (dx * s - dy * c) * k;
      } else { V.yaw -= dx * 0.005; V.pitch += dy * 0.004; }
      return;
    }
    const hit = under(e);
    canvas.classList.toggle("on", Boolean(hit));
    if (!hit || hit[1] < 0) { hover.hidden = true; return; }
    hover.innerHTML = hit.shed === undefined ? tip(repos[hit[0]], repos[hit[0]].prs[hit[1]]) : tip(sheds[hit.shed], null);
    hover.hidden = false;
    const box = stage.getBoundingClientRect(), x = e.clientX - box.left, y = e.clientY - box.top;
    hover.style.left = `${x + 320 > W ? Math.max(4, x - 314) : x + 16}px`;
    hover.style.top = `${Math.max(6, Math.min(H - hover.offsetHeight - 6, y + 10))}px`;
  });
  const lift = (e) => {
    const was = fingers.delete(e.pointerId);
    pinch = 0;
    canvas.classList.remove("drag");
    if (!was || !down || down.moved || e.type !== "pointerup") return;
    const hit = under(e);
    if (hit && hit[1] >= 0 && (e.ctrlKey || e.metaKey || e.shiftKey)) { onAdd(hit[0], hit[1]); return; }
    if (hit?.shed !== undefined) { sel = { lane: -1, plane: -1 }; mark(); onQuiet(hit.shed); }
    else if (hit) pick(hit[0], hit[1], hit[1] < 0); else pick(-1, -1, false);
  };
  canvas.addEventListener("pointerup", lift);
  canvas.addEventListener("pointercancel", lift);
  canvas.addEventListener("pointerleave", () => { hover.hidden = true; });
  canvas.addEventListener("contextmenu", (e) => e.preventDefault());
  // The wheel scrolls the page as everywhere else; it moves the camera once the airport was clicked, or with Ctrl.
  canvas.addEventListener("wheel", (e) => {
    if (document.activeElement !== canvas && !e.ctrlKey) return;
    e.preventDefault();
    touched = true; goal = null; dirty = true;
    V.d *= Math.exp(e.deltaY * 0.001);
  }, { passive: false });
  canvas.addEventListener("keydown", (e) => {
    const n = repos.length, k = e.key;
    if (!n || e.ctrlKey || e.metaKey || e.altKey) return;
    if (k === "ArrowRight" || k === "ArrowLeft") {
      const step = k === "ArrowRight" ? 1 : -1;
      pick(sel.lane < 0 ? (step > 0 ? 0 : n - 1) : (sel.lane + step + n) % n, -1, true);
    } else if (k === "ArrowUp" || k === "ArrowDown") {
      if (sel.lane < 0) pick(0, -1, true);
      else {
        // from the runway to the far end, the left one of each pair first
        const at = places[sel.lane].at, list = at.map((_, j) => j).sort((a, b) => at[b][1] - at[a][1] || at[a][0] - at[b][0]);
        const now = list.indexOf(sel.plane), next = now < 0 ? 0 : Math.max(0, Math.min(list.length - 1, now + (k === "ArrowUp" ? 1 : -1)));
        if (list.length) pick(sel.lane, list[next], true);
      }
    } else if (k === "Escape" && sel.lane >= 0) { if (sel.plane >= 0) pick(sel.lane, -1, true); else pick(-1, -1, true); }
    else if (k === "+" || k === "-") go({ d: V.d * (k === "+" ? 0.8 : 1.25) });
    else return;
    e.preventDefault();
  });

  function resize() {
    W = stage.clientWidth; H = stage.clientHeight;
    if (!W || !H) return;
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
    renderer.setSize(W, H, false);
    camera.aspect = W / H;
    camera.updateProjectionMatrix();
    sizes = [];
    if (repos.length && (!sized || (sel.lane < 0 && !touched))) { Object.assign(V, whole()); sized = true; }
    dirty = true;
  }
  const watch = new window.ResizeObserver(resize);
  watch.observe(stage);
  const eye = onScreen(stage, () => { dirty = true; });
  canvas.addEventListener("webglcontextrestored", () => { dirty = true; });
  window.requestAnimationFrame(frame);

  return {
    /** What to show. The camera stays where it was, and so does what was picked when it is still there. `live`: it is a
     * new reading, so what changed since the last one is shown moving. */
    draw(d, picked, live = false) {
      const before = live && moving && was;
      repos = d.repos.map((r) => ({ ...r, prs: r.prs || [] }));
      sheds = d.others || [];
      days = d.days || 2;
      fast = d.fast_minutes ?? 10;
      stand();
      build();
      if (before) changes(before);
      remember();
      sel = picked;
      mark();
      resize();
    },
    /** The chosen ones: [[repo index, plane index], ...]. */
    choose(list) {
      squares.count = Math.min(400, list.length);
      list.slice(0, 400).forEach(([i, j], k) => {
        const [x, z] = places[i].at[j];
        o.rotation.set(0, 0, 0); o.position.set(x, 0.08, z); o.scale.setScalar(kinds[kindOf(repos[i].prs[j])].long / kinds[USUAL].long); o.updateMatrix();
        squares.setMatrixAt(k, o.matrix);
      });
      squares.instanceMatrix.needsUpdate = true;
      dirty = true;
    },
    /** It has just been merged: it takes off now, without waiting for the next reading. */
    leave(i, j) {
      const p = repos[i]?.prs[j], one = p && fleet[kindOf(p)], k = one ? one.who.findIndex(([a, b]) => a === i && b === j) : -1;
      if (k < 0) return;
      o.position.set(0, -50, 0); o.rotation.set(0, 0, 0); o.scale.setScalar(0.001); o.updateMatrix();
      one.mesh.setMatrixAt(k, o.matrix);
      one.mesh.instanceMatrix.needsUpdate = true;
      lights.forEach((l, n) => { if (l.i === i && l.j === j) lamps.setMatrixAt(n, o.matrix); });
      lamps.instanceMatrix.needsUpdate = true;
      was?.delete(key(repos[i], p));
      if (moving) depart(i, { kind: kindOf(p), paint: paint(p) }, places[i].at[j], true, Date.now() - Date.parse(p.opened_at) < fast * 60e3);
      renderer.shadowMap.needsUpdate = true;
      dirty = true;
    },
    select(lane, plane, fly) { sel = { lane, plane }; mark(); if (fly) look(); },
    whole() { touched = false; go(whole()); },
    above() { touched = true; go(fit(0, 1.54, 0.16)); },
    zoom(k) { touched = true; go({ d: V.d * k }); },
    move(on) { moving = on; if (!on && ghosts) { flying = []; ghosts.count = 0; build(); mark(); } dirty = true; },
    focus() { canvas.focus(); },
    end() { dead = true; watch.disconnect(); eye.end(); renderer.dispose(); },
  };
}
