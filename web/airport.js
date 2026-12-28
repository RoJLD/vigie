// The departures board as an airport: one runway per repository, one plane per open pull request. It draws what it is
// given and says what is picked; the texts, the table and the readings are departures.js's. Loaded only when the view is
// asked for, with three.js (web/vendor, MIT).
//
// Each lane, from the front: the runway (the merge), the planes ready to go, the hall of the tests, as long as they last,
// then the planes that wait for them beside a strip as long as that wait, and the drafts at the far end.
import * as THREE from "/vendor/three-0.187.0.js";

export const PLANE = { free: "#338ced", crossing: "#f08238", conflict: "#dc3c3d", draft: "#8b95a3" };
export const LAMP = { green: "#2fc447", red: "#f06a6b", running: "#58a6ff", queued: "#fbb315", none: "#8b95a3", refused: "#8b95a3" };
export const LANE = { stuck: "#f06a6b", watch: "#fbb315", ok: "#2fc447" };

const LW = 5.4; // the width of a lane
const HALL = -19; // where the hall of the tests begins
const GHOSTS = 48;

// ---- a plane, its parts in one geometry; the light parts take the colour of its state
function merge(parts) {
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
function outline(points) {
  const s = new THREE.Shape();
  points.forEach(([a, b], i) => (i ? s.lineTo(a, b) : s.moveTo(a, b)));
  return s;
}
function planeGeometry() {
  const wing = (k, height, y) =>
    new THREE.ExtrudeGeometry(outline([[0, 0.34], [1.02, -0.24], [1.02, -0.4], [0.12, -0.16], [-0.12, -0.16], [-1.02, -0.4], [-1.02, -0.24]].map(([a, b]) => [a * k, b * k])), { depth: height, bevelEnabled: false })
      .rotateX(Math.PI / 2).translate(0, y, 0);
  const body = new THREE.CapsuleGeometry(0.185, 1.15, 6, 14).rotateX(Math.PI / 2).translate(0, 0.42, 0);
  const fin = new THREE.ExtrudeGeometry(outline([[-0.86, 0.5], [-0.42, 0.5], [-0.72, 1.02], [-0.9, 1.02]]), { depth: 0.05, bevelEnabled: false }).rotateY(-Math.PI / 2).translate(0.025, 0, 0);
  const engine = (side) => new THREE.CylinderGeometry(0.09, 0.09, 0.34, 10).rotateX(Math.PI / 2).translate(side * 0.42, 0.27, 0.12);
  const glass = new THREE.BoxGeometry(0.24, 0.09, 0.12).translate(0, 0.52, 0.62);
  const leg = (x, z) => new THREE.CylinderGeometry(0.03, 0.03, 0.24, 6).translate(x, 0.12, z);
  return merge([[body, 1], [wing(1, 0.05, 0.42), 0.82], [wing(0.42, 0.04, 0.5).translate(0, 0, -0.62), 0.82], [fin, 0.95], [engine(1), 0.45], [engine(-1), 0.45], [glass, 0.08], [leg(0, 0.5), 0.2], [leg(0.2, -0.1), 0.2], [leg(-0.2, -0.1), 0.2]]);
}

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
 * onPick(repo index, plane index): something was picked (-1: none). It throws where WebGL is not there.
 */
export function airport(stage, { label, tip, onPick, describedBy = "" }) {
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

  const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(36, 1, 1, 600);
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
  const shape = planeGeometry(), skies = [0, 1, 2].map(skyMaterial);
  const M = {
    tarmac: mat("#4a525e"), strip: mat("#333a44"), white: mat("#eef1f5"), test: mat("#7f6de0"), wait: mat("#00977b"), dull: mat("#667080"),
    wall: mat("#8f9bab"), glass: mat("#9fc6e8", { emissive: "#ffd89a", emissiveIntensity: 0.35, roughness: 0.3 }),
    plane: new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.42, metalness: 0.12 }), lamp: new THREE.MeshBasicMaterial({ toneMapped: false }),
    ghost: new THREE.MeshStandardMaterial({ vertexColors: true, color: "#fff", transparent: true, opacity: 0.75, roughness: 0.4 }),
    hall: new THREE.MeshStandardMaterial({ color: "#a596ff", transparent: true, opacity: 0.2, roughness: 0.3, depthWrite: false }),
    hallDull: new THREE.MeshStandardMaterial({ color: "#b9c1cc", transparent: true, opacity: 0.2, roughness: 0.3, depthWrite: false }),
    gate: Object.fromEntries(Object.entries(LANE).map(([k, c]) => [k, mat(c, { emissive: c, emissiveIntensity: 0.35 })])),
  };
  const bulb = new THREE.SphereGeometry(0.21, 14, 10);
  const ring = new THREE.Mesh(new THREE.RingGeometry(1.15, 1.4, 40), new THREE.MeshBasicMaterial({ color: "#fff", transparent: true, opacity: 0.95, toneMapped: false }));
  const halo = new THREE.Mesh(new THREE.PlaneGeometry(LW - 0.2, 1), new THREE.MeshBasicMaterial({ color: "#9fc9ff", transparent: true, opacity: 0.16, depthWrite: false }));
  ring.rotation.x = halo.rotation.x = -Math.PI / 2;
  ring.visible = halo.visible = false;
  scene.add(ring, halo);

  let repos = [], places = [], order = [], far = -40, world = null, planes = null, lamps = null, ghosts = null, flying = [], phase = [], signs = [], built = [], days = 2;
  let sel = { lane: -1, plane: -1 }, moving = true, dirty = true, W = 1, H = 1, touched = false, dead = false, sized = false;
  const o = new THREE.Object3D(), color = new THREE.Color(), v = new THREE.Vector3();
  const X = (i) => (i - (repos.length - 1) / 2) * LW;

  // ---- where each plane stands: two by two, the ready ones at the runway
  function stand() {
    places = repos.map((r, i) => {
      const length = r.tests ? 1.9 + Math.min(60, r.tests.run) * 0.17 : 1.9, back = HALL - length, at = [];
      const zone = { ready: [], control: [], waiting: [], parked: [] };
      r.prs.forEach((p, j) => (zone[p.zone] || zone.waiting).push(j));
      const row = (list, from, step) => list.forEach((j, k) => { at[j] = [X(i) + (k % 2 ? 1.32 : -1.08), from - (k >> 1) * step]; });
      const half = (list) => Math.max(1, Math.ceil(list.length / 2));
      row(zone.ready, -1.6, Math.min(1.95, 16 / half(zone.ready)));
      row(zone.control, HALL - 1, Math.min(1.9, Math.max(0.8, (length - 1.6) / half(zone.control))));
      row(zone.waiting, back - 1.6, 1.95);
      const end = back - 1.6 - Math.ceil(zone.waiting.length / 2) * 1.95 - (zone.parked.length ? 1.2 : 0);
      row(zone.parked, end, 1.95);
      return { at, length, back, end: end - Math.ceil(zone.parked.length / 2) * 1.95 };
    });
    far = Math.min(-34, ...places.map((p) => p.end)) - 3;
  }

  function build() {
    if (world) {
      scene.remove(world);
      for (const m of [planes, lamps, ghosts]) m.dispose();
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
    const wide = repos.length * LW;
    repos.forEach((r, i) => {
      const x = X(i), { length, back } = places[i], gate = M.gate[r.state] || M.gate.ok, grows = r.opened - r.closed;
      box(LW - 0.5, 0.08, -far, M.tarmac, x, -0.05, far / 2);
      box(LW - 0.5, 0.1, 11, M.strip, x, -0.03, 6);
      for (let z = 1.5; z < 9.4; z += 2.3) box(0.16, 0.02, 1.1, M.white, x, 0.04, z);
      for (const s of [-1.5, -0.9, 0.9, 1.5]) box(0.28, 0.02, 1.4, M.white, x + s, 0.04, 10.5);
      box(LW - 0.9, 1.7, length, r.tests ? M.hall : M.hallDull, x, 0.88, HALL - length / 2);
      box(LW - 0.9, 0.03, length, r.tests ? M.test : M.dull, x, 0.045, HALL - length / 2);
      for (const z of [HALL, back]) {
        for (const s of [-1, 1]) box(0.2, 2, 0.2, gate, x + s * (LW / 2 - 0.42), 1, z, true);
        box(LW - 0.64, 0.34, 0.3, gate, x, 2.02, z, true);
      }
      if (r.tests) { const w = Math.min(26, r.tests.wait_high * 0.11); if (w > 0.05) box(0.5, 0.04, w, M.wait, x - LW / 2 + 0.55, 0.05, back - w / 2); }
      const sky = new THREE.Sprite(skies[grows >= 10 ? 2 : grows > 2 ? 1 : 0]);
      sky.position.set(x, 4.1, HALL);
      sky.scale.set(1.9, 1.9, 1);
      world.add(sky);
    });
    // the terminal and its tower
    box(wide * 0.34, 2.6, 3.2, M.wall, 0, 1.3, far - 5, true);
    box(wide * 0.34 - 0.6, 0.8, 0.1, M.glass, 0, 1.5, far - 3.36);
    box(1.3, 8, 1.3, M.wall, wide * 0.24, 4, far - 5, true);
    box(2.7, 1.5, 2.7, M.glass, wide * 0.24, 8.6, far - 5, true);
    box(3.1, 0.25, 3.1, M.wall, wide * 0.24, 9.5, far - 5, true);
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
    const room = Math.max(1, order.length);
    planes = new THREE.InstancedMesh(shape, M.plane, room);
    lamps = new THREE.InstancedMesh(bulb, M.lamp, room);
    ghosts = new THREE.InstancedMesh(shape, M.ghost, GHOSTS);
    planes.castShadow = planes.receiveShadow = true;
    planes.count = lamps.count = order.length;
    ghosts.count = 0;
    planes.frustumCulled = lamps.frustumCulled = ghosts.frustumCulled = false;
    order.forEach(([i, j], k) => {
      const p = repos[i].prs[j], [x, z] = places[i].at[j], t = p.tests.state;
      o.rotation.set(0, 0, 0);
      o.position.set(x, 0, z); o.scale.setScalar(1); o.updateMatrix();
      planes.setMatrixAt(k, o.matrix);
      planes.setColorAt(k, color.set(PLANE[p.state] || PLANE.free));
      o.position.y = 1.42; o.scale.setScalar(t === "running" ? 1.35 : t === "none" || t === "refused" ? 0.62 : 1); o.updateMatrix();
      lamps.setMatrixAt(k, o.matrix);
      lamps.setColorAt(k, color.set(LAMP[t] || LAMP.none));
    });
    planes.computeBoundingSphere();
    lamps.computeBoundingSphere();
    world.add(planes, lamps, ghosts);
    flying = [];
    phase = repos.map((_, i) => phase[i] ?? Math.random());
    const reach = Math.max(wide / 2 + 8, 30);
    sun.position.set(-50, 62, far / 2 + 48);
    sun.target.position.set(0, 0, far / 2 + 4);
    Object.assign(sun.shadow.camera, { left: -reach, right: reach, top: -far / 2 + 34, bottom: far / 2 - 34, near: 10, far: 260 });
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

  // ---- the camera: an orbit around a point of the ground
  const V = { x: 0, z: -13, d: 90, yaw: -0.1, pitch: 0.5 };
  let goal = null;
  function place() {
    const half = Math.max(1, repos.length * LW / 2);
    V.pitch = Math.max(0.12, Math.min(1.54, V.pitch));
    V.d = Math.max(9, Math.min(260, V.d));
    V.x = Math.max(-half, Math.min(half, V.x));
    V.z = Math.max(far, Math.min(22, V.z));
    const flat = Math.cos(V.pitch) * V.d;
    camera.position.set(V.x + Math.sin(V.yaw) * flat, Math.sin(V.pitch) * V.d, V.z + Math.cos(V.yaw) * flat);
    camera.lookAt(V.x, 0, V.z);
    camera.updateMatrixWorld();
  }
  // The whole airport, as large as the frame lets it: the camera backs off until every corner is in, `low` left under it.
  function fit(yaw, pitch, low) {
    const keep = { ...V }, half = repos.length * LW / 2, found = { x: 0, z: -22, yaw, pitch, d: 30 };
    const y = (x, z) => { v.set(x, 0, z).project(camera); return v.y; };
    for (; found.d < 250; found.d += 1.5) {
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
      for (const [x, z] of [[-half, 12.5], [half, 12.5], [-half, far - 4], [half, far - 4]]) {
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
    const rows = Math.min(3, Math.max(1, Math.ceil(sizes.reduce((sum, [w]) => sum + w + 6, 0) / (W * 0.8)))), tall = sizes.length ? sizes[0][1] + 3 : 0;
    return fit(-0.1, W > 760 ? 0.4 : 0.8, Math.min(0.5, 0.06 + rows * tall * 2 / H));
  }
  function go(to) {
    if (moving) goal = { ...V, ...to };
    else { Object.assign(V, to); goal = null; }
    dirty = true;
  }
  function look() {
    if (sel.lane < 0) return go(whole());
    const p = sel.plane >= 0 ? places[sel.lane].at[sel.plane] : null, aside = W > 760;
    go(p ? { x: p[0] + (aside ? 2.4 : 0), z: p[1], d: 21, yaw: 0.42, pitch: 0.5 } : { x: X(sel.lane) + (aside ? 3 : 0), z: -13, d: 50, yaw: 0.22, pitch: 0.62 });
  }

  // ---- the signs, real buttons over the picture; the zones' names at its left
  const zones = [["Piste : la fusion", 6], ["Prêtes à partir", -8], ["Contrôle : les tests", -20], ["En attente", -31]].map(([text, z]) => {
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
    const taken = [[], [], []];      // three rows, so that two names never cover each other
    signs.map((b, i) => [b, screen(X(i), 0, 12.4), i])
      .sort((a, b) => (b[2] === sel.lane) - (a[2] === sel.lane) || a[1][0] - b[1][0])
      .forEach(([b, [px, py, depth], i]) => {
        const [w, h] = sizes[i], x = px - w / 2;
        const row = taken.findIndex((r) => r.every(([from, to]) => x > to + 3 || x + w < from - 3));
        const shown = row >= 0 && x > -w * 0.4 && x < W - w * 0.6 && depth < 1 && py > -20 && py < H + 60;
        if (shown) taken[row].push([x, x + w]);
        const low = H - h - 4 - (py > H - 3 * h ? (2 - row) * (h + 3) : 0);
        b.classList.toggle("here", i === sel.lane);
        put(b, x, Math.min(py + Math.max(0, row) * (h + 3), low), shown);
      });
    zones.forEach(([e, z], k) => {
      const [x, y, depth] = screen(-repos.length * LW / 2 - 0.6, 0, z);
      put(e, Math.max(4, x - zoneSizes[k] - 4), y - 10, repos.length && x > 0 && y > 8 && y < H - 16 && depth < 1);
    });
  }

  function mark() {
    const lane = places[sel.lane], p = lane && sel.plane >= 0 ? lane.at[sel.plane] : null;
    halo.visible = Boolean(lane);
    if (lane) {
      const end = Math.min(lane.end, -26);
      halo.position.set(X(sel.lane), 0.09, (11.5 + end) / 2);
      halo.scale.y = 11.5 - end;
    }
    ring.visible = Boolean(p);
    if (p) ring.position.set(p[0], 0.1, p[1]);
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
    if (document.hidden || !stage.offsetParent || !world) return;
    if (goal) {
      let on = false;
      for (const k in goal) { const gap = goal[k] - V[k]; if (Math.abs(gap) > 0.004) { V[k] += gap * Math.min(1, dt * 6); on = true; } }
      if (!on) goal = null;
      dirty = true;
    }
    if (moving) {
      // The white planes play the pace of the merges of the reading's window again, a quarter of an hour a second.
      repos.forEach((r, i) => {
        phase[i] += r.closed / (days * 24) * 0.25 * dt;
        if (phase[i] >= 1) { phase[i] %= 1; if (flying.length < GHOSTS) flying.push({ x: X(i), z: 0.6, speed: 2 }); }
      });
      if (flying.length || ghosts.count) {
        flying = flying.filter((g) => g.z < 30);
        flying.forEach((g, k) => {
          g.speed += dt * 13; g.z += g.speed * dt;
          const up = Math.max(0, g.z - 5);
          o.position.set(g.x, up * up * 0.018 + up * 0.05, g.z); o.rotation.set(-Math.min(0.32, up * 0.05), 0, 0); o.scale.setScalar(1); o.updateMatrix();
          ghosts.setMatrixAt(k, o.matrix);
        });
        ghosts.count = flying.length;
        ghosts.instanceMatrix.needsUpdate = true;
        dirty = true;
      }
      let blinks = false;
      order.forEach(([i, j], k) => {
        if (repos[i].prs[j].tests.state !== "running") return;
        const [x, z] = places[i].at[j];
        o.position.set(x, 1.42, z); o.rotation.set(0, 0, 0); o.scale.setScalar(1.15 + 0.35 * Math.sin(now / 230)); o.updateMatrix();
        lamps.setMatrixAt(k, o.matrix);
        blinks = true;
      });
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
    const hit = ray.intersectObjects([planes, lamps])[0];
    if (hit) return order[hit.instanceId];
    const p = ray.ray.intersectPlane(ground, v);
    const lane = p && p.z < 12 && p.z > far ? Math.round(p.x / LW + (repos.length - 1) / 2) : -1;
    return lane >= 0 && lane < repos.length ? [lane, -1] : null;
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
    hover.innerHTML = tip(repos[hit[0]], repos[hit[0]].prs[hit[1]]);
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
    if (hit) pick(hit[0], hit[1], hit[1] < 0); else pick(-1, -1, false);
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
  canvas.addEventListener("webglcontextrestored", () => { dirty = true; });
  window.requestAnimationFrame(frame);

  return {
    /** A new reading. The camera stays where it was, and so does what was picked when it is still there. */
    draw(d, picked) {
      repos = d.repos.map((r) => ({ ...r, prs: r.prs || [] }));
      days = d.days || 2;
      stand();
      build();
      sel = picked;
      mark();
      resize();
    },
    select(lane, plane, fly) { sel = { lane, plane }; mark(); if (fly) look(); },
    whole() { touched = false; go(whole()); },
    above() { touched = true; go(fit(0, 1.54, 0.16)); },
    zoom(k) { touched = true; go({ d: V.d * k }); },
    move(on) { moving = on; if (!on && ghosts) { flying = []; ghosts.count = 0; build(); mark(); } dirty = true; },
    focus() { canvas.focus(); },
    end() { dead = true; watch.disconnect(); renderer.dispose(); },
  };
}
