// JARVIS's face: a blue holographic HUD of rings round a glowing core.
//
// A finely detailed core (a bright point inside fine rings, spokes and dashes),
// then layers of arc segments, tick marks, dotted rings and a radar sweep, each
// turning at its own speed and direction. Everything is flat shapes with sharp
// edges (no blur). He reacts to what he's doing: the inner rings swell with his
// voice, everything spins faster and brighter while he thinks, and the whole HUD
// lights up a little while he listens. The outer rings rock gently on their own
// axes, like a gyroscope, so the HUD has depth.

const CYAN = 0x1cc8ff, PALE = 0xb8f6ff, DEEP = 0x1f6bff;

export function createHud(THREE) {
  const group = new THREE.Group();
  const parts = [];              // { mesh, spin, base, pulse } turned and lit every frame

  function material(colour, opacity) {
    return new THREE.MeshBasicMaterial({ color: colour, transparent: true, opacity, side: THREE.DoubleSide,
      depthWrite: false, depthTest: false, blending: THREE.AdditiveBlending });
  }
  // A layer: one mesh made of arcs (from, length in degrees) between two radii
  function layer(inner, outer, arcs, colour, opacity, spin, pulse = 0) {
    const pieces = arcs.map(([from, length]) => new THREE.RingGeometry(inner, outer,
      Math.max(8, Math.round(length / 2)), 1, (from * Math.PI) / 180, (length * Math.PI) / 180));
    const mesh = new THREE.Mesh(merge(THREE, pieces), material(colour, opacity));
    mesh.renderOrder = 2;
    group.add(mesh);
    const n = parts.length;               // the core stays flat; the rest rock in 3D
    parts.push({ mesh, spin, base: opacity, pulse, tilt: outer < 0.5 ? 0 : 0.22 + (n % 4) * 0.11, phase: n * 1.7 });
    return mesh;
  }
  // Evenly spaced pieces round the ring (count of them, each this many degrees)
  const dashes = (count, length, offset = 0) =>
    Array.from({ length: count }, (_, k) => [offset + (k * 360) / count, length]);
  // Tick marks: thin radial pieces, every `major`th one longer
  function ticks(radius, count, short, long, major, colour, opacity, spin, pulse = 0) {
    const pieces = [];
    for (let k = 0; k < count; k++) {
      const len = k % major === 0 ? long : short, a = (k * 360) / count;
      pieces.push(new THREE.RingGeometry(radius, radius + len, 1, 1, (a * Math.PI) / 180, (0.5 * Math.PI) / 180));
    }
    const mesh = new THREE.Mesh(merge(THREE, pieces), material(colour, opacity));
    mesh.renderOrder = 2;
    group.add(mesh);
    const n = parts.length;
    parts.push({ mesh, spin, base: opacity, pulse, tilt: radius < 0.5 ? 0 : 0.22 + (n % 4) * 0.11, phase: n * 1.7 });
  }

  // ---- from the middle outwards ----
  // the core: a bright point inside fine rings, spokes and dashes
  layer(0, 0.035, [[0, 360]], PALE, 1, 0, 0.6);
  layer(0.06, 0.066, [[0, 360]], PALE, 0.9, 0, 0.8);
  ticks(0.08, 24, 0.05, 0.08, 2, CYAN, 0.8, 0.6, 0.6);                  // spokes
  layer(0.17, 0.174, [[0, 360]], CYAN, 0.8, 0);
  layer(0.19, 0.205, dashes(36, 5), PALE, 0.75, -0.8, 0.5);
  layer(0.225, 0.229, [[0, 360]], CYAN, 0.6, 0);
  layer(0.24, 0.27, dashes(6, 22, 8), CYAN, 0.7, 0.5, 0.7);             // six short arcs
  ticks(0.285, 180, 0.015, 0.035, 15, PALE, 0.6, -0.3);
  layer(0.335, 0.339, [[0, 360]], PALE, 0.7, 0);
  layer(0.37, 0.4, [[10, 100], [130, 100], [250, 100]], CYAN, 0.75, 0.9, 0.9);   // three arcs
  layer(0.42, 0.424, [[0, 300]], CYAN, 0.6, -0.4);
  layer(0.44, 0.452, dashes(72, 2.5), DEEP, 0.8, 0.25);
  layer(0.52, 0.535, [[0, 360]], CYAN, 0.5, 0);
  ticks(0.56, 120, 0.04, 0.09, 10, CYAN, 0.7, -0.25);                   // fine tick ring
  layer(0.74, 0.78, dashes(48, 4.5), PALE, 0.55, 0.35, 0.3);            // dotted ring
  layer(0.86, 1.0, [[0, 70], [95, 160], [280, 40]], DEEP, 0.55, -0.45, 0.4);   // big slow arcs
  layer(0.86, 0.875, [[0, 360]], CYAN, 0.35, 0);
  layer(1.08, 1.1, [[0, 360]], CYAN, 0.4, 0);
  layer(1.1, 1.2, [[40, 10], [130, 10], [220, 10], [310, 10]], PALE, 0.8, 0.2);   // four brackets
  ticks(1.26, 72, 0.03, 0.08, 6, DEEP, 0.6, 0.12);
  layer(1.42, 1.46, [[0, 120], [180, 50], [250, 80]], CYAN, 0.5, -0.15);
  layer(1.55, 1.56, dashes(90, 2), CYAN, 0.35, 0.05);                   // outer dotted edge
  const sweep = layer(0.3, 1.42, [[0, 28]], CYAN, 0.12, 1.6);           // the radar sweep
  parts[parts.length - 1].tilt = 0;

  let spun = 0;
  function update(dt, { level = 0, thinking = 0, listening = 0, corner = 0 }) {
    spun += dt * (1 + thinking * 3.5);
    const bright = 1 + thinking * 0.35 + listening * 0.25 + corner * 0.25;
    for (const part of parts) {
      part.mesh.rotation.x = Math.sin(spun * 0.3 + part.phase) * part.tilt;
      part.mesh.rotation.y = Math.cos(spun * 0.23 + part.phase) * part.tilt * 0.7;
      part.mesh.rotation.z = spun * part.spin;
      part.mesh.scale.setScalar(1 + level * part.pulse * 0.25);
      part.mesh.material.opacity = Math.min(1, part.base * bright * (1 + level * part.pulse));
    }
    sweep.material.opacity = 0.1 + thinking * 0.12;
  }
  return { group, update };
}

// Join several shapes into one (so each layer is a single draw call)
function merge(THREE, pieces) {
  if (pieces.length === 1) return pieces[0];
  const positions = [], indices = [];
  let offset = 0;
  for (const g of pieces) {
    positions.push(...g.getAttribute("position").array);
    for (const i of g.index.array) indices.push(i + offset);
    offset += g.getAttribute("position").count;
    g.dispose();
  }
  const out = new THREE.BufferGeometry();
  out.setAttribute("position", new THREE.BufferAttribute(new Float32Array(positions), 3));
  out.setIndex(indices);
  return out;
}
