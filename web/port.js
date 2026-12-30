// The arrivals board as a port: the versions land on the left, the customs gate stands in the middle, and one quay per
// machine reaches into the water, with a place per unit. It draws what portplan.js arranged and what the boards read;
// it computes no state. Loaded only when the view is asked for, with three.js (web/vendor, MIT).
//
// What moves is said: the newest version's plane plays its landing again when the port opens, and a place whose state a
// reading saw change in the last day breathes. Nothing else moves: no trip is guessed.
//
// The camera, the light and the gestures are the airport's (airport.js), copied here: an orbit around a point of the
// ground, a drag turns, a right drag slides, the wheel zooms once the port was clicked.
import * as THREE from "/vendor/three-0.187.0.js";
import { planes as planeKinds } from "/planes.js";
import { portPlan, QUAY_X } from "/portplan.js";

const esc = (/** @type {unknown} */ s) => String(s).replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";");
export const STATE = { ok: "#2fc447", late: "#fbb315", gap: "#f06a6b", unknown: "#7d8794" };
export const FLIGHT = { line: "#338ced", tagged: "#f0a13c", inner: "#aab4c2", unread: "#5b6573" };
export const CARGO = { docked: "#2fc447", waiting: "#f0a13c", unread: "#8b95a3" };
/** @type {Record<string, string>} */
const STATE_WORD = { ok: "À quai, à jour", late: "En retard", gap: "En panne ou absent", unknown: "Non lu" };
/** @type {Record<string, string>} */
const FLIGHT_WORD = { line: "Vol de ligne", tagged: "Tag public, sans annonce", inner: "Vol intérieur", unread: "Publication non lue" };
/** @type {Record<string, string>} */
const CARGO_WORD = { docked: "sa dernière version est à quai", waiting: "sa dernière version n'est pas encore à quai", unread: "le relevé ne dit pas quel commit tourne" };
const LANDING = 9; // seconds the newest plane takes to come down and taxi, when the port opens

function duskTexture() {
  const c = document.createElement("canvas");
  c.width = 2; c.height = 256;
  const g = /** @type {CanvasRenderingContext2D} */ (c.getContext("2d")), a = g.createLinearGradient(0, 0, 0, 256);
  a.addColorStop(0, "#4f658a"); a.addColorStop(0.3, "#75839a"); a.addColorStop(1, "#d9a983");
  g.fillStyle = a;
  g.fillRect(0, 0, 2, 256);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

/**
 * stage: the element it fills. describedBy: the id of the text that says the gestures. It throws where WebGL is not there.
 * @param {HTMLElement} stage @param {{ describedBy?: string, onPick?: (quay: number) => void }} [options]
 */
export function port(stage, { describedBy = "", onPick = () => {} } = {}) {
  const canvas = document.createElement("canvas");
  canvas.tabIndex = 0;
  canvas.setAttribute("aria-label", "Port : un quai par machine, une place par unité, les versions sorties à gauche. Le tableau donne la même chose en texte.");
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
  const mat = (/** @type {string} */ color, more = {}) => new THREE.MeshStandardMaterial({ color, roughness: 0.92, ...more });
  const flat = (/** @type {number} */ w, /** @type {number} */ d, /** @type {THREE.Material} */ m, /** @type {number} */ x, /** @type {number} */ z, y = 0) => {
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(w, 0.3, d), m);
    mesh.position.set(x, y - 0.15, z);
    mesh.receiveShadow = true;
    return mesh;
  };
  const M = {
    land: mat("#41594a"), water: mat("#2c5d7c", { roughness: 0.35, metalness: 0.1 }), tarmac: mat("#4a525e"), strip: mat("#333a44"), white: mat("#eef1f5"),
    pier: mat("#8f9bab"), own: mat("#b9c4d2"), unread: mat("#5c6572"), post: mat("#c9a24a"), bar: mat("#8b95a3"),
    place: new THREE.MeshStandardMaterial({ roughness: 0.6 }), box: new THREE.MeshStandardMaterial({ roughness: 0.55, metalness: 0.15 }),
    plane: Object.fromEntries(Object.entries(FLIGHT).map(([k, c]) => [k, new THREE.MeshStandardMaterial({ vertexColors: true, color: c, roughness: 0.42, metalness: 0.12 })])),
  };
  const kinds = planeKinds(), shape = kinds[Math.min(2, kinds.length - 1)];
  const pad = new THREE.BoxGeometry(1.6, 0.35, 1.6), crate = new THREE.BoxGeometry(1.7, 0.75, 0.8);
  const ring = new THREE.Mesh(new THREE.RingGeometry(1.15, 1.4, 40).rotateX(-Math.PI / 2), new THREE.MeshBasicMaterial({ color: "#fff", transparent: true, opacity: 0.95, toneMapped: false }));
  ring.visible = false;
  scene.add(ring);

  /** @type {any} */ let plan = null;
  /** @type {THREE.Group | null} */ let world = null;
  /** @type {any} */ let places = null; /** @type {any} */ let crates = null;
  /** @type {any[]} */ let placed = []; /** @type {any[]} */ let crated = []; /** @type {any[]} */ let aircraft = []; /** @type {HTMLElement[]} */ let signs = [];
  let moving = true, dirty = true, W = 1, H = 1, touched = false, dead = false, sized = false, landing = -1, picked = -1;
  const o = new THREE.Object3D(), color = new THREE.Color(), v = new THREE.Vector3();

  function build() {
    if (world) {
      scene.remove(world);
      world.traverse((/** @type {any} */ m) => { if (m.geometry && m.geometry !== shape.geometry && m.geometry !== pad && m.geometry !== crate) m.geometry.dispose(); });
    }
    for (const s of signs) s.remove();
    signs = []; placed = []; crated = []; aircraft = [];
    world = new THREE.Group();
    const half = plan.half, far = plan.far;
    const land = new THREE.Mesh(new THREE.PlaneGeometry(4000, 4000).rotateX(-Math.PI / 2), M.land);
    land.position.y = -0.32; land.receiveShadow = true;
    const water = new THREE.Mesh(new THREE.PlaneGeometry(2000, 4000).rotateX(-Math.PI / 2), M.water);
    water.position.set(QUAY_X + 1 + 1000, -0.26, 0); water.receiveShadow = true;
    world.add(land, water);
    // the port's ground, the runway that reaches it, and its marks
    world.add(flat(QUAY_X + 48, half * 2 + 6, M.tarmac, (QUAY_X - 46) / 2, 0), flat(90, 5.4, M.strip, -91, 0, 0.02));
    for (let x = -132; x < -48; x += 6) world.add(flat(3, 0.3, M.white, x, 0, 0.06));
    // the customs gate: a fence across the port, open at each quay's lane; its bar is grey, the owner's yes is not read here
    for (let z = -half; z <= half + 0.01; z += 1.5) {
      const lane = plan.docks.some((/** @type {any} */ d) => Math.abs(d.z - z) < 1.4);
      if (lane) continue;
      const post = new THREE.Mesh(new THREE.BoxGeometry(0.25, 1.6, 0.25), M.post);
      post.position.set(0, 0.8, z); post.castShadow = true;
      world.add(post);
    }
    plan.docks.forEach((/** @type {any} */ d, /** @type {number} */ i) => {
      const bar = new THREE.Mesh(new THREE.BoxGeometry(0.18, 0.18, 2.6), M.bar);
      bar.position.set(0, 1.1, d.z); bar.castShadow = true;
      const pier = flat(d.long, d.wide, d.read ? (d.own ? M.own : M.pier) : M.unread, QUAY_X + d.long / 2, d.z, 0.12);
      pier.castShadow = true;
      world?.add(bar, pier);
      const sign = document.createElement("button");
      sign.type = "button"; sign.className = "portsign";
      sign.innerHTML = `<b>${esc(d.machine)}</b><span>${d.read ? `${d.counts.ok} à jour · ${d.counts.late} en retard · ${d.counts.gap} en panne` : `${d.places.length} unité(s), non lues`}</span>`;
      sign.addEventListener("click", () => { pick(i); canvas.focus(); });
      stage.append(sign);
      signs.push(sign);
      for (const p of d.places) { placed.push({ ...p, quay: i }); if (p.cargo === "docked") crated.push({ x: p.x, z: p.z, y: 0.85, cargo: "docked", name: p.name, tag: p.version.newest, quay: i }); }
    });
    for (const c of plan.yard) crated.push({ ...c, y: 0.4 });
    places = new THREE.InstancedMesh(pad, M.place, Math.max(1, placed.length));
    places.count = placed.length; places.castShadow = true; places.receiveShadow = true;
    placed.forEach((p, k) => {
      o.position.set(p.x, 0.42, p.z); o.rotation.set(0, 0, 0); o.scale.setScalar(1); o.updateMatrix();
      places.setMatrixAt(k, o.matrix);
      places.setColorAt(k, color.set(STATE[/** @type {keyof typeof STATE} */ (p.state)] || STATE.unknown));
    });
    crates = new THREE.InstancedMesh(crate, M.box, Math.max(1, crated.length));
    crates.count = crated.length; crates.castShadow = true;
    crated.forEach((c, k) => {
      o.position.set(c.x, c.y + 0.4, c.z); o.rotation.set(0, 0, 0); o.scale.setScalar(1); o.updateMatrix();
      crates.setMatrixAt(k, o.matrix);
      crates.setColorAt(k, color.set(CARGO[/** @type {keyof typeof CARGO} */ (c.cargo)] || CARGO.unread));
    });
    for (const m of [places, crates]) { m.instanceMatrix.needsUpdate = true; if (m.instanceColor) m.instanceColor.needsUpdate = true; }
    world.add(places, crates);
    plan.apron.forEach((/** @type {any} */ f) => {
      const mesh = new THREE.Mesh(shape.geometry, M.plane[f.kind] || M.plane.unread);
      mesh.position.set(f.x, 0, f.z); mesh.rotation.y = Math.PI / 2; mesh.scale.setScalar(2.2); mesh.castShadow = true;
      world?.add(mesh);
      aircraft.push({ mesh, flight: f });
    });
    scene.add(world);
    sun.position.set(-60, 110, 70); sun.target.position.set(0, 0, 0);
    const reach = Math.max(60, half + 30, far);
    Object.assign(sun.shadow.camera, { left: -reach - 40, right: reach, top: reach, bottom: -reach, near: 1, far: 400 });
    sun.shadow.camera.updateProjectionMatrix();
    renderer.shadowMap.needsUpdate = true;
    landing = moving && aircraft.length ? 0 : -1;
    dirty = true;
  }

  // ---- the camera: an orbit around a point of the ground
  const V = { x: 0, z: 0, d: 90, yaw: -0.3, pitch: 0.6 };
  /** @type {any} */ let goal = null;
  function place() {
    const half = plan ? plan.half + 20 : 40, far = plan ? plan.far + 20 : 60;
    V.pitch = Math.max(0.12, Math.min(1.54, V.pitch));
    V.d = Math.max(9, Math.min(520, V.d));
    /** @type {THREE.Fog} */ (scene.fog).near = 110 + V.d * 1.1; /** @type {THREE.Fog} */ (scene.fog).far = 280 + V.d * 1.8;
    V.x = Math.max(-140, Math.min(far, V.x));
    V.z = Math.max(-half, Math.min(half, V.z));
    const ground = Math.cos(V.pitch) * V.d;
    camera.position.set(V.x + Math.sin(V.yaw) * ground, Math.sin(V.pitch) * V.d, V.z + Math.cos(V.yaw) * ground);
    camera.lookAt(V.x, 0, V.z);
    camera.updateMatrixWorld();
  }
  // The whole port in the frame: from the apron to the end of the longest quay, every quay in.
  function fit(/** @type {number} */ yaw, /** @type {number} */ pitch) {
    const left = -36, right = plan.far, wide = right - left, deep = plan.half * 2 + 8;
    const tan = Math.tan((camera.fov * Math.PI) / 360), across = Math.max(wide, deep * 0.9) / (2 * tan * Math.max(0.5, camera.aspect)), up = (deep * Math.max(0.45, Math.sin(pitch)) + 14) / (2 * tan);
    return { x: (left + right) / 2, z: 0, yaw, pitch, d: Math.max(40, across, up) * 0.98 };
  }
  const whole = () => fit(-0.28, 0.62);
  function go(/** @type {any} */ to) {
    if (moving) goal = { ...V, ...to }; else { Object.assign(V, to); goal = null; }
    dirty = true;
  }
  function pick(/** @type {number} */ quay) {
    picked = quay;
    const d = plan?.docks[quay];
    ring.visible = false;
    if (!d) { go(whole()); onPick(-1); return; }
    go({ x: QUAY_X + d.long / 2, z: d.z, d: Math.max(26, d.long * 1.9), yaw: -0.25, pitch: 0.7 });
    onPick(quay);
  }

  const screen = (/** @type {number} */ x, /** @type {number} */ y, /** @type {number} */ z) => { v.set(x, y, z).project(camera); return [((v.x + 1) / 2) * W, ((1 - v.y) / 2) * H, v.z]; };
  function writeSigns() {
    plan.docks.forEach((/** @type {any} */ d, /** @type {number} */ i) => {
      const [x, y, depth] = screen(QUAY_X - 1.5, 0.4, d.z), e = signs[i];
      if (!e) return;
      const shown = depth < 1 && x > -40 && x < W + 40 && y > 0 && y < H;
      e.style.transform = `translate(${Math.round(x)}px,${Math.round(y)}px) translate(-100%,-50%)`;
      e.style.visibility = shown ? "visible" : "hidden";
      e.classList.toggle("on", i === picked);
    });
  }

  // ---- drawn only when something has changed or moves, and only while it is on screen
  let last = 0;
  function frame(/** @type {number} */ now) {
    if (dead) return;
    window.requestAnimationFrame(frame);
    const dt = Math.min(0.05, (now - last) / 1000);
    last = now;
    if (document.hidden || !stage.offsetParent || !world) return;
    if (goal) {
      let on = false;
      for (const k in goal) { const gap = goal[k] - /** @type {any} */ (V)[k]; if (Math.abs(gap) > 0.004) { /** @type {any} */ (V)[k] += gap * Math.min(1, dt * 6); on = true; } }
      if (!on) goal = null;
      dirty = true;
    }
    if (moving) {
      // the newest version's landing, once: down the runway, then to its place on the apron
      if (landing >= 0 && aircraft[0]) {
        landing += dt;
        const k = Math.min(1, landing / LANDING), f = aircraft[0].flight, m = aircraft[0].mesh, run = Math.min(1, k / 0.7), taxi = Math.max(0, (k - 0.7) / 0.3);
        const ease = (/** @type {number} */ t) => t * t * (3 - 2 * t), high = (1 - run) * (1 - run) * 22;
        m.position.set(-150 + ease(run) * (150 - 44) + ease(taxi) * (f.x + 44), high, ease(taxi) * f.z);
        m.rotation.set(0, Math.PI / 2, 0); m.rotation.z = 0; m.rotation.x = -Math.min(0.16, high * 0.02);
        if (k >= 1) { landing = -1; m.position.set(f.x, 0, f.z); m.rotation.set(0, Math.PI / 2, 0); renderer.shadowMap.needsUpdate = true; }
        dirty = true;
      }
      // a place whose state a reading saw change in the last day breathes
      let breathes = false;
      placed.forEach((p, k) => {
        if (!p.changed) return;
        o.position.set(p.x, 0.42, p.z); o.rotation.set(0, 0, 0); o.scale.set(1, 1 + 0.9 * (0.5 + 0.5 * Math.sin(now / 320)), 1); o.updateMatrix();
        places.setMatrixAt(k, o.matrix);
        breathes = true;
      });
      if (breathes) { places.instanceMatrix.needsUpdate = true; dirty = true; }
    }
    if (dirty) { dirty = false; place(); renderer.render(scene, camera); writeSigns(); }
  }

  // ---- the mouse, the fingers, the keyboard
  const ray = new THREE.Raycaster(), pointer = new THREE.Vector2();
  function under(/** @type {PointerEvent} */ e) {
    if (!world) return null;
    const box = canvas.getBoundingClientRect();
    pointer.set(((e.clientX - box.left) / W) * 2 - 1, 1 - ((e.clientY - box.top) / H) * 2);
    ray.setFromCamera(pointer, camera);
    const hit = ray.intersectObjects([places, crates, ...aircraft.map((a) => a.mesh)])[0];
    if (!hit) return null;
    if (hit.object === places) return { unit: placed[/** @type {number} */ (hit.instanceId)] };
    if (hit.object === crates) return { crate: crated[/** @type {number} */ (hit.instanceId)] };
    return { flight: aircraft.find((a) => a.mesh === hit.object)?.flight };
  }
  function tipOf(/** @type {any} */ hit) {
    if (hit.unit) {
      const u = hit.unit, said = u.version && u.version.newest ? `<p class="meta">Dernière version sortie : ${esc(u.version.newest)}${u.cargo ? ", " + esc(CARGO_WORD[u.cargo] || "") : ""}.</p>` : "";
      return `<h3>${esc(u.name)}</h3><p><b style="color:${STATE[/** @type {keyof typeof STATE} */ (u.state)] || STATE.unknown}">${esc(STATE_WORD[u.state] || u.state)}</b> sur ${esc(plan.docks[u.quay].machine)}</p><p class="meta">${esc(u.why)}</p>${said}` +
        (u.changed && u.was ? `<p class="meta">Un relevé l'a vu changer depuis moins d'un jour (avant : ${esc(String(STATE_WORD[u.was] || u.was).toLowerCase())}).</p>` : "");
    }
    if (hit.crate) return `<h3>${esc(hit.crate.name)} ${esc(hit.crate.tag)}</h3><p class="meta">Sur ${esc(plan.docks[hit.crate.quay].machine)} : ${esc(CARGO_WORD[hit.crate.cargo] || "")}.</p>`;
    const f = hit.flight;
    return f ? `<h3>${esc(f.repo)} ${esc(f.tag)}</h3><p><b style="color:${FLIGHT[/** @type {keyof typeof FLIGHT} */ (f.kind)] || FLIGHT.unread}">${esc(FLIGHT_WORD[f.kind] || f.kind)}</b></p><p class="meta">${f.date ? "Sortie le " + esc(new Date(f.at).toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric" })) : "Sortie non datée"} · vérifications : ${esc(f.checks.word)}</p>` : "";
  }
  const fingers = new Map();
  /** @type {any} */ let down = null; let pinch = 0;
  canvas.addEventListener("pointerdown", (e) => {
    canvas.setPointerCapture(e.pointerId);
    fingers.set(e.pointerId, [e.clientX, e.clientY]);
    down = { x: e.clientX, y: e.clientY, slide: Boolean(e.button || e.shiftKey), moved: false };
    hover.hidden = true;
  });
  canvas.addEventListener("pointermove", (e) => {
    const from = fingers.get(e.pointerId);
    if (from && down) {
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
        const k = (V.d / H) * 0.75, c = Math.cos(V.yaw), s = Math.sin(V.yaw);
        V.x -= (dx * c + dy * s) * k;
        V.z += (dx * s - dy * c) * k;
      } else { V.yaw -= dx * 0.005; V.pitch += dy * 0.004; }
      return;
    }
    const hit = under(e);
    canvas.classList.toggle("on", Boolean(hit));
    if (!hit) { hover.hidden = true; return; }
    hover.innerHTML = tipOf(hit);
    hover.hidden = false;
    const box = stage.getBoundingClientRect(), x = e.clientX - box.left, y = e.clientY - box.top;
    hover.style.left = `${x + 320 > W ? Math.max(4, x - 314) : x + 16}px`;
    hover.style.top = `${Math.max(6, Math.min(H - hover.offsetHeight - 6, y + 10))}px`;
  });
  const lift = (/** @type {PointerEvent} */ e) => {
    const was = fingers.delete(e.pointerId);
    pinch = 0;
    canvas.classList.remove("drag");
    if (!was || !down || down.moved || e.type !== "pointerup") return;
    const hit = under(e);
    pick(hit && hit.unit ? hit.unit.quay : hit && hit.crate ? hit.crate.quay : -1);
  };
  canvas.addEventListener("pointerup", lift);
  canvas.addEventListener("pointercancel", lift);
  canvas.addEventListener("pointerleave", () => { hover.hidden = true; });
  canvas.addEventListener("contextmenu", (e) => e.preventDefault());
  // The wheel scrolls the page as everywhere else; it moves the camera once the port was clicked, or with Ctrl.
  canvas.addEventListener("wheel", (e) => {
    if (document.activeElement !== canvas && !e.ctrlKey) return;
    e.preventDefault();
    touched = true; goal = null; dirty = true;
    V.d *= Math.exp(e.deltaY * 0.001);
  }, { passive: false });
  canvas.addEventListener("keydown", (e) => {
    const n = plan ? plan.docks.length : 0, k = e.key;
    if (!n || e.ctrlKey || e.metaKey || e.altKey) return;
    if (k === "ArrowDown" || k === "ArrowUp") pick(picked < 0 ? (k === "ArrowDown" ? 0 : n - 1) : (picked + (k === "ArrowDown" ? 1 : -1) + n) % n);
    else if (k === "Escape" && picked >= 0) pick(-1);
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
    if (plan && (!sized || (picked < 0 && !touched))) { Object.assign(V, whole()); sized = true; }
    dirty = true;
  }
  const watch = new window.ResizeObserver(resize);
  watch.observe(stage);
  canvas.addEventListener("webglcontextrestored", () => { dirty = true; });
  window.requestAnimationFrame(frame);

  return {
    /** What to show: the units reading and the publications reading, as the page got them. The camera stays where it was. */
    draw(/** @type {any} */ inventory, /** @type {any} */ publications) {
      plan = portPlan(inventory, publications);
      if (picked >= plan.docks.length) picked = -1;
      build();
      resize();
    },
    whole() { touched = false; picked = -1; go(whole()); },
    above() { touched = true; go({ ...fit(0, 1.54), yaw: 0 }); },
    zoom(/** @type {number} */ k) { touched = true; go({ d: V.d * k }); },
    move(/** @type {boolean} */ on) { moving = on; if (!on && plan) build(); dirty = true; },
    focus() { canvas.focus(); },
    end() { dead = true; watch.disconnect(); for (const s of signs) s.remove(); renderer.dispose(); },
  };
}
