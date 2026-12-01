// Force layout for the memory constellation, run off the main thread.
//
// Node 0 is JARVIS's core, fixed at the centre. Every memory is pulled to its own
// distance from the core (important ones closer, faded old ones out in the
// nebula), pushed away from the others, and held to the memories it's really
// linked to. Positions are posted back while the layout is still moving; once it
// settles the worker goes quiet until something changes.

let n = 0, cap = 0;
let pos = new Float32Array(0), vel = new Float32Array(0);
let radius = new Float32Array(0), alive = new Uint8Array(0);
let links = [];            // [a, b] index pairs
let heat = 0, running = false, repulsion = 0.02;

const EXACT_LIMIT = 700;   // up to this many memories: every pair repels exactly
const SAMPLES = 48;        // beyond it: each node repels this many random others

function grow(need) {
  if (need <= cap) return;
  const next = Math.max(need, cap * 2, 256);
  const p = new Float32Array(next * 3); p.set(pos); pos = p;
  const v = new Float32Array(next * 3); v.set(vel); vel = v;
  const r = new Float32Array(next); r.set(radius); radius = r;
  const a = new Uint8Array(next); a.set(alive); alive = a;
  cap = next;
}

function targetRadius(node) {
  // importance 5 -> close to the core; nebula -> the outer shell
  return 1.7 + (5 - (node.importance || 3)) * 0.42 + (node.nebula || 0) * 2.6;
}

function place(i, node, near) {
  radius[i] = targetRadius(node);
  alive[i] = 1;
  let x, y, z;
  if (near != null && alive[near]) {     // start next to what it's linked to
    x = pos[near * 3] + (Math.random() - 0.5) * 0.6;
    y = pos[near * 3 + 1] + (Math.random() - 0.5) * 0.6;
    z = pos[near * 3 + 2] + (Math.random() - 0.5) * 0.6;
  } else {                               // otherwise somewhere on its shell
    const u = Math.random() * 2 - 1, t = Math.random() * Math.PI * 2;
    const s = Math.sqrt(1 - u * u) * radius[i];
    x = s * Math.cos(t); y = u * radius[i] * 0.7; z = s * Math.sin(t);
  }
  pos[i * 3] = x; pos[i * 3 + 1] = y; pos[i * 3 + 2] = z;
  vel[i * 3] = vel[i * 3 + 1] = vel[i * 3 + 2] = 0;
}

function repel(i, j, scale) {
  const dx = pos[i * 3] - pos[j * 3], dy = pos[i * 3 + 1] - pos[j * 3 + 1],
        dz = pos[i * 3 + 2] - pos[j * 3 + 2];
  const d2 = dx * dx + dy * dy + dz * dz + 0.05;
  const f = (repulsion * scale) / d2;
  vel[i * 3] += dx * f; vel[i * 3 + 1] += dy * f; vel[i * 3 + 2] += dz * f;
}

function tick() {
  const k = Math.min(1, heat * 3);
  repulsion = 0.5 / Math.max(20, n);    // the same overall push however many memories
  for (let i = 1; i < n; i++) {
    if (!alive[i]) continue;
    // repulsion
    if (n <= EXACT_LIMIT) {
      for (let j = 1; j < n; j++) if (j !== i && alive[j]) repel(i, j, 1);
    } else {
      const scale = n / SAMPLES;
      for (let s = 0; s < SAMPLES; s++) {
        const j = 1 + Math.floor(Math.random() * (n - 1));
        if (j !== i && alive[j]) repel(i, j, scale);
      }
    }
    // each memory keeps to its own distance from the core
    const x = pos[i * 3], y = pos[i * 3 + 1], z = pos[i * 3 + 2];
    const r = Math.sqrt(x * x + y * y + z * z) || 0.001;
    const pull = (radius[i] - r) * 0.06;
    vel[i * 3] += (x / r) * pull; vel[i * 3 + 1] += (y / r) * pull * 1.4;
    vel[i * 3 + 2] += (z / r) * pull;
    vel[i * 3 + 1] -= y * 0.004;         // flatten into a gentle disc
  }
  // real links hold memories together
  for (const [a, b] of links) {
    if (!alive[a] || !alive[b]) continue;
    for (let c = 0; c < 3; c++) {
      const d = pos[b * 3 + c] - pos[a * 3 + c];
      const f = d * 0.012;
      if (a !== 0) vel[a * 3 + c] += f;
      if (b !== 0) vel[b * 3 + c] -= f;
    }
  }
  for (let i = 1; i < n; i++) {
    for (let c = 0; c < 3; c++) {
      vel[i * 3 + c] = Math.max(-0.3, Math.min(0.3, vel[i * 3 + c] * 0.82));
      pos[i * 3 + c] += vel[i * 3 + c] * k;
    }
  }
}

function loop() {
  running = true;
  tick();
  const copy = pos.slice(0, n * 3);
  postMessage({ positions: copy, count: n }, [copy.buffer]);
  heat *= 0.985;
  if (heat > 0.004) setTimeout(loop, 33);
  else running = false;
}

onmessage = ({ data: m }) => {
  if (m.type === "init") {               // the whole graph, once
    n = m.nodes.length + 1;
    grow(n);
    alive[0] = 1;                        // the core
    m.nodes.forEach((node, k) => place(k + 1, node, null));
    links = m.links.slice();
    heat = 1;
  } else if (m.type === "add") {         // a new memory
    grow(m.index + 1);
    n = Math.max(n, m.index + 1);
    place(m.index, m.node, m.near);
    heat = Math.max(heat, 0.35);
  } else if (m.type === "link") {        // new connections
    links.push(...m.links);
    heat = Math.max(heat, 0.25);
  } else if (m.type === "remove") {      // forgotten
    for (const i of m.indices) alive[i] = 0;
    heat = Math.max(heat, 0.15);
  }
  if (!running) loop();
};
