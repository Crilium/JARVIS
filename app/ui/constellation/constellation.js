// JARVIS's face: a holographic HUD of rings (hud.js) inside a lattice made of
// his memories (layout.js).
//
// Every memory is a small sharp node, coloured by kind, sitting in a 3D cloud
// round the HUD (further ones are dimmer) and joined to its nearest neighbours
// and to the memories it's really linked to. Nodes flare when he recalls them
// (and the lattice lines touching them light up), new ones are born as he
// learns, and old minor memories move out to the faint outer layers. The HUD
// breathes with his voice.
//
// Drawn in a few draw calls, with every pulse and flicker worked out on the
// graphics card from a few numbers. The lattice is worked out again whenever a
// memory comes or goes, and the nodes glide to their new places. Labels appear
// only when you point at a node.

import * as THREE from "../lib/three.module.min.js";
import { createHud } from "./hud.js";
import { latticeLayout } from "./layout.js";

const COLOURS = {       // all shades of bright blue, like a hologram
  about_user: "#2ec4ff", preference: "#6f8cff", people: "#8ff3ff",
  projects: "#14f0d8", conversation: "#3d8bff", other: "#c4f4ff",
};
const CORE_COLOUR = "#e6fbff";
const NEBULA_AFTER_DAYS = 45;     // unused minor memories start to fade out...
const NEBULA_FULL_DAYS = 150;     // ...and are fully in the nebula by now
const HUD_SIZE = 2.3;             // how big the rings are next to the memories

const STAR_VERTEX = `
  uniform float uTime, uLevel, uPixel, uThinking;
  attribute vec3 aColor;
  attribute float aSize, aPulse, aSeed, aNebula, aBorn, aGone;
  varying vec3 vColor;
  varying float vAlpha, vRing;
  void main() {
    vec4 mv = modelViewMatrix * vec4(position, 1.0);
    float since = uTime - aPulse;
    float pulse = since >= 0.0 ? exp(-since * 1.4) : 0.0;
    float flicker = 0.9 + 0.1 * sin(uTime * (0.9 + aSeed * 2.2) + aSeed * 40.0)
                  + uThinking * 0.15 * sin(uTime * 7.0 + aSeed * 25.0);
    float born = clamp((uTime - aBorn) / 1.6, 0.0, 1.0);
    float gone = aGone > 0.0 ? clamp((uTime - aGone) / 1.2, 0.0, 1.0) : 0.0;
    float voice = aSize > 2.0 ? uLevel * 1.4 : uLevel * 0.2;   // the core listens hardest
    float size = aSize * (1.0 + pulse * 1.2 + voice) * (0.6 + 0.4 * born) * (1.0 - aNebula * 0.3);
    gl_PointSize = size * uPixel * (260.0 / -mv.z);
    gl_Position = projectionMatrix * mv;
    vColor = mix(aColor, vec3(1.0), pulse * 0.6);
    float far = clamp((-mv.z - 10.0) / 16.0, 0.0, 1.0);        // the far side of the lattice is dimmer
    vAlpha = flicker * born * (1.0 - gone) * mix(1.0, 0.35, aNebula) * (0.8 + pulse * 0.8) * mix(1.1, 0.4, far);
    vRing = step(1.0, aSize) * step(aSize, 2.0);   // important memories get a ring round them
  }`;
const STAR_FRAGMENT = `
  varying vec3 vColor;
  varying float vAlpha, vRing;
  void main() {
    float r = length(gl_PointCoord * 2.0 - 1.0);
    if (r > 1.0) discard;
    // A sharp solid dot, and for important memories a thin ring round it: no blur
    float solid = 1.0 - smoothstep(0.30, 0.38, r);
    float ring = vRing * (smoothstep(0.62, 0.68, r) - smoothstep(0.76, 0.82, r)) * 0.8;
    gl_FragColor = vec4(vColor, min(1.0, (solid + ring) * vAlpha));   // additive: colour x alpha
  }`;
const LINK_VERTEX = `
  uniform float uTime, uThinking;
  attribute float aPulse, aDim;
  varying float vAlpha;
  void main() {
    float since = uTime - aPulse;
    float pulse = since >= 0.0 ? exp(-since * 1.1) : 0.0;
    vAlpha = (0.16 + uThinking * 0.08 + pulse * 0.8) * aDim;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }`;
const LINK_FRAGMENT = `
  varying float vAlpha;
  void main() { gl_FragColor = vec4(0.22, 0.78, 1.0, vAlpha); }`;

export function createConstellation(canvas, { loadGraph, label }) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
  renderer.setClearColor(0x000000, 0);   // see-through: the HUD grid shows behind
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(50, 1, 0.1, 200);
  camera.position.set(0, 3.2, 15);
  camera.lookAt(0, 0, 0);
  const sky = new THREE.Group();
  scene.add(sky);                       // in the middle of the window
  const started = performance.now();
  const now = () => (performance.now() - started) / 1000;

  // ---------- the stars (one draw call) ----------
  const starUniforms = { uTime: { value: 0 }, uLevel: { value: 0 }, uThinking: { value: 0 },
                         uPixel: { value: 1 } };
  const starMaterial = new THREE.ShaderMaterial({
    uniforms: starUniforms, vertexShader: STAR_VERTEX, fragmentShader: STAR_FRAGMENT,
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending });
  const STAR_ATTRS = { position: 3, aColor: 3, aSize: 1, aPulse: 1, aSeed: 1, aNebula: 1,
                       aBorn: 1, aGone: 1 };
  let starCap = 0, starCount = 0;
  const stars = new THREE.Points(new THREE.BufferGeometry(), starMaterial);
  stars.frustumCulled = false;
  sky.add(stars);

  // ---------- the links (one draw call) ----------
  const linkMaterial = new THREE.ShaderMaterial({
    uniforms: { uTime: starUniforms.uTime, uThinking: starUniforms.uThinking },
    vertexShader: LINK_VERTEX, fragmentShader: LINK_FRAGMENT,
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending });
  const LINK_ATTRS = { position: 3, aPulse: 1, aDim: 1 };
  let linkCap = 0, linkCount = 0;
  const lines = new THREE.LineSegments(new THREE.BufferGeometry(), linkMaterial);
  lines.frustumCulled = false;
  sky.add(lines);

  // ---------- the lattice lines (one draw call, rebuilt when the layout changes) ----------
  const lattice = new THREE.LineSegments(new THREE.BufferGeometry(), linkMaterial);
  lattice.frustumCulled = false;
  sky.add(lattice);
  let latticeEdges = [], latticeAt = [];

  // ---------- the HUD rings round his core (hud.js) ----------
  const hud = createHud(THREE);
  hud.group.scale.setScalar(HUD_SIZE);
  scene.add(hud.group);

  // Memory id -> star index, and the links touching each star
  const indexOf = new Map(), idOf = [], texts = [], nebulaOf = [], kindOf = [], importanceOf = [];
  const linkEnds = [], linksAt = [], linkKeys = new Set();

  // Grow a geometry's buffers (doubling), keeping what's there
  function ensure(mesh, attrs, needed, cap, perItem) {
    if (needed <= cap) return cap;
    const next = Math.max(needed, cap * 2, 512);
    const geometry = mesh.geometry, fresh = new THREE.BufferGeometry();
    for (const [name, size] of Object.entries(attrs)) {
      const array = new Float32Array(next * perItem * size);
      const old = geometry.getAttribute(name);
      if (old) array.set(old.array);
      fresh.setAttribute(name, new THREE.BufferAttribute(array, size).setUsage(THREE.DynamicDrawUsage));
    }
    fresh.boundingSphere = new THREE.Sphere(new THREE.Vector3(), 100);   // for pointing
    mesh.geometry = fresh;
    geometry.dispose();
    return next;
  }
  const starAttr = (name) => stars.geometry.getAttribute(name);
  const linkAttr = (name) => lines.geometry.getAttribute(name);

  function nebulaFor(node) {
    if ((node.importance || 3) >= 4 || node.category === "about_user") return 0;
    const t = (node.age - NEBULA_AFTER_DAYS) / (NEBULA_FULL_DAYS - NEBULA_AFTER_DAYS);
    return Math.max(0, Math.min(1, t));
  }

  function addStar(node, bornAt) {
    const i = starCount++;
    starCap = ensure(stars, STAR_ATTRS, starCount, starCap, 1);
    const colour = new THREE.Color(node.core ? CORE_COLOUR : COLOURS[node.category] || COLOURS.other);
    const nebula = node.core ? 0 : nebulaFor(node);
    starAttr("aColor").setXYZ(i, colour.r, colour.g, colour.b);
    starAttr("aSize").setX(i, node.core ? 2.2 : 0.55 + (node.importance || 3) * 0.12);
    starAttr("aPulse").setX(i, bornAt > 0 ? bornAt : -100);
    starAttr("aSeed").setX(i, Math.random());
    starAttr("aNebula").setX(i, nebula);
    starAttr("aBorn").setX(i, bornAt);
    starAttr("aGone").setX(i, 0);
    for (const name of Object.keys(STAR_ATTRS)) starAttr(name).needsUpdate = true;
    stars.geometry.setDrawRange(0, starCount);
    if (!node.core) indexOf.set(node.id, i);
    idOf[i] = node.id;
    texts[i] = node.text || "";
    nebulaOf[i] = nebula;
    kindOf[i] = node.category;
    importanceOf[i] = node.importance || 3;
    linksAt[i] = [];
    latticeAt[i] = [];
    return i;
  }

  function addLink(a, b) {
    const key = a < b ? `${a}-${b}` : `${b}-${a}`;
    if (a === b || linkKeys.has(key)) return -1;
    linkKeys.add(key);
    const k = linkCount++;
    linkCap = ensure(lines, LINK_ATTRS, linkCount, linkCap, 2);
    linkEnds[k] = [a, b];
    linksAt[a].push(k); linksAt[b].push(k);
    const dim = 1 - Math.max(nebulaOf[a], nebulaOf[b]) * 0.85;
    for (const v of [k * 2, k * 2 + 1]) {
      linkAttr("aPulse").setX(v, -100);
      linkAttr("aDim").setX(v, dim);
    }
    linkAttr("aPulse").needsUpdate = linkAttr("aDim").needsUpdate = true;
    lines.geometry.setDrawRange(0, linkCount * 2);
    placeLink(k);
    linkAttr("position").needsUpdate = true;
    return k;
  }

  function placeLink(k) {
    const [a, b] = linkEnds[k], p = starAttr("position"), q = linkAttr("position");
    q.setXYZ(k * 2, p.getX(a), p.getY(a), p.getZ(a));
    q.setXYZ(k * 2 + 1, p.getX(b), p.getY(b), p.getZ(b));
  }

  function pulse(i, at) {
    starAttr("aPulse").setX(i, at);
    starAttr("aPulse").needsUpdate = true;
    for (const k of linksAt[i] || []) {
      linkAttr("aPulse").setX(k * 2, at);
      linkAttr("aPulse").setX(k * 2 + 1, at);
    }
    linkAttr("aPulse").needsUpdate = true;
    const pulses = lattice.geometry.getAttribute("aPulse");
    if (!pulses) return;
    for (const k of latticeAt[i] || []) pulses.setX(k * 2, at), pulses.setX(k * 2 + 1, at);
    pulses.needsUpdate = true;
  }

  // ---------- the lattice layout: nodes glide to their places ----------
  let goal = new Float32Array(0), moving = false;
  function relayout() {
    const items = [];
    for (let i = 1; i < starCount; i++) {
      if (starAttr("aGone").getX(i) === 0) {
        items.push({ index: i, importance: importanceOf[i], nebula: nebulaOf[i], category: kindOf[i] });
      }
    }
    const { positions, edges } = latticeLayout(items);
    goal = new Float32Array(starCount * 3);
    goal.set(starAttr("position").array.subarray(0, starCount * 3));
    for (const [i, [x, y, z]] of positions) goal.set([x, y, z], i * 3);
    // the lattice lines, dimmer towards the faded outer rings
    latticeEdges = edges;
    latticeAt = latticeAt.map(() => []);
    const geometry = new THREE.BufferGeometry();
    const dims = new Float32Array(edges.length * 2), pulses = new Float32Array(edges.length * 2).fill(-100);
    edges.forEach(([a, b], k) => {
      dims[k * 2] = dims[k * 2 + 1] = 1.3 * (1 - Math.max(nebulaOf[a], nebulaOf[b]) * 0.6);
      latticeAt[a].push(k); latticeAt[b].push(k);
    });
    geometry.setAttribute("position", new THREE.BufferAttribute(new Float32Array(edges.length * 6), 3));
    geometry.setAttribute("aDim", new THREE.BufferAttribute(dims, 1));
    geometry.setAttribute("aPulse", new THREE.BufferAttribute(pulses, 1));
    lattice.geometry.dispose();
    lattice.geometry = geometry;
    moving = true;
  }
  function glide() {                     // one step towards the layout; false once there
    const p = starAttr("position"), a = p.array;
    let most = 0;
    for (let k = 0; k < goal.length; k++) {
      const d = goal[k] - a[k];
      a[k] += d * 0.08;
      most = Math.max(most, Math.abs(d));
    }
    p.needsUpdate = true;
    for (let k = 0; k < linkCount; k++) placeLink(k);
    if (linkCount) linkAttr("position").needsUpdate = true;
    const q = lattice.geometry.getAttribute("position");
    latticeEdges.forEach(([i, j], k) => {
      q.setXYZ(k * 2, a[i * 3], a[i * 3 + 1], a[i * 3 + 2]);
      q.setXYZ(k * 2 + 1, a[j * 3], a[j * 3 + 1], a[j * 3 + 2]);
    });
    q.needsUpdate = true;
    return most > 0.001;
  }

  // ---------- the graph: once, then changes ----------
  addStar({ core: true, id: "core" }, 0);
  loadGraph().then((graph) => {
    if (!graph || !graph.nodes) return;
    const t = now();
    graph.nodes.forEach((node, k) => addStar(node, t + 0.3 + k * 0.004));   // a gentle sweep in
    for (const [a, b] of graph.links) {
      if (indexOf.has(a) && indexOf.has(b)) addLink(indexOf.get(a), indexOf.get(b));
    }
    relayout();
  }).catch(() => {});

  function onMemory(kind, data) {
    const t = now();
    if (kind === "saved") {
      if (indexOf.has(data.id)) return pulse(indexOf.get(data.id), t);
      const node = { ...data, age: 0 };
      const i = addStar(node, t);           // born at the core, then glides out to its ring
      for (const id of data.links || []) {
        const j = indexOf.get(id);
        if (j != null) addLink(i, j);
      }
      relayout();
      pulse(i, t);
      pulse(0, t);
    } else if (kind === "recalled") {
      data.forEach((id, n) => indexOf.has(id) && pulse(indexOf.get(id), t + n * 0.09));
    } else if (kind === "linked") {
      const ids = data.map((id) => indexOf.get(id)).filter((x) => x != null);
      for (let a = 0; a < ids.length; a++)
        for (let b = a + 1; b < ids.length; b++)
          addLink(ids[a], ids[b]);
      ids.forEach((i) => pulse(i, t));
    } else if (kind === "forgotten") {
      const gone = data.map((id) => indexOf.get(id)).filter((x) => x != null);
      for (const i of gone) {
        starAttr("aGone").setX(i, t);
        for (const k of linksAt[i]) linkAttr("aDim").setX(k * 2, 0), linkAttr("aDim").setX(k * 2 + 1, 0);
        indexOf.delete(idOf[i]);
      }
      starAttr("aGone").needsUpdate = linkAttr("aDim").needsUpdate = true;
      relayout();
    }
  }

  // ---------- state and voice ----------
  let state = "idle", level = 0, spin = 0, turn = 0, lastFrame = 0;
  let corner = 0, cornerTarget = 0;      // 0 = in the middle, 1 = tucked in the bottom-right corner
  const targets = { idle: [0, 18, 0.05], listening: [0, 15.5, 0.04],
                    thinking: [1, 17, 0.16], speaking: [0.25, 16.5, 0.07] };

  // ---------- pointing at a star shows what it is ----------
  const raycaster = new THREE.Raycaster();
  raycaster.params.Points.threshold = 0.22;
  const pointer = new THREE.Vector2(9, 9);
  let pointerAt = null;
  window.addEventListener("pointermove", (event) => {
    if (event.target !== canvas) { pointerAt = null; return; }
    pointerAt = [event.clientX, event.clientY];
    pointer.set((event.clientX / innerWidth) * 2 - 1, -(event.clientY / innerHeight) * 2 + 1);
  });
  function updateLabel() {
    if (!pointerAt || !label) { if (label) label.classList.add("hidden"); return; }
    raycaster.setFromCamera(pointer, camera);
    const t = now();
    const hit = raycaster.intersectObject(stars).find((h) =>
      h.index > 0 && h.index < starCount && starAttr("aGone").getX(h.index) === 0 &&
      starAttr("aBorn").getX(h.index) < t);
    if (!hit) { label.classList.add("hidden"); canvas.style.cursor = ""; return; }
    label.textContent = texts[hit.index];
    label.style.left = `${pointerAt[0] + 14}px`;
    label.style.top = `${pointerAt[1] + 10}px`;
    label.classList.remove("hidden");
    canvas.style.cursor = "default";
  }

  // ---------- drawing ----------
  function resize() {
    const ratio = Math.min(devicePixelRatio || 1, 2);
    renderer.setPixelRatio(ratio);
    renderer.setSize(innerWidth, innerHeight, false);
    starUniforms.uPixel.value = ratio;
    camera.aspect = innerWidth / innerHeight;
    camera.updateProjectionMatrix();
  }
  window.addEventListener("resize", resize);
  resize();

  let frame = 0;
  renderer.setAnimationLoop(() => {
    const t = now(), [thinking, distance, speed] = targets[state] || targets.idle;
    starUniforms.uTime.value = t;
    starUniforms.uThinking.value += (thinking - starUniforms.uThinking.value) * 0.05;
    starUniforms.uLevel.value += (level - starUniforms.uLevel.value) * 0.3;
    // In the corner he moves further away (smaller) and the picture is shifted so
    // his core sits near the bottom-right; drawn at full sharpness, not shrunk.
    corner += (cornerTarget - corner) * 0.05;
    const away = distance + (44 - distance) * corner;
    camera.position.z += (away - camera.position.z) * 0.05;
    camera.lookAt(0, 0, 0);
    const W = innerWidth, H = innerHeight;
    const x = W / 2 + (W - 150 - W / 2) * corner, y = H / 2 + (H - 170 - H / 2) * corner;
    camera.setViewOffset(W, H, W / 2 - x, H / 2 - y, W, H);
    // The 3D lattice turns slowly round him, leaning a little towards you
    spin += ((speed) - spin) * 0.03;
    turn += spin * 0.02;
    sky.rotation.set(0.28, turn, 0);
    if (moving) moving = glide();
    // The HUD faces the viewer and reacts to his voice and thinking
    hud.group.quaternion.copy(camera.quaternion);
    hud.update(t - lastFrame, { level: starUniforms.uLevel.value, thinking: starUniforms.uThinking.value,
                                listening: state === "listening" ? 1 : 0, corner });
    lastFrame = t;
    if (++frame % 4 === 0) updateLabel();
    renderer.render(scene, camera);
  });

  return {
    setState(name) { state = name; },
    setLevel(bass, mid = 0) { level = Math.min(1, bass * 0.8 + mid * 0.4); },
    onMemory,
    onTool() { pulse(0, now()); },
    setCorner(on) { cornerTarget = on ? 1 : 0; },
  };
}
