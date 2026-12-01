// The lattice: where each memory sits round JARVIS's HUD.
//
// Memories make a 3D cloud round him: layers of shells, one inside the next,
// with each memory scattered a little so it looks like a cloud, not a ball. The
// most important ones sit in the inner layers, old faded ones in the outer
// layers. Within a layer, memories of the same kind sit together. Each memory
// is joined to its nearest neighbours, which draws the lattice through the cloud.

const FIRST_SHELL = 3.9;    // just outside the HUD's rings
const LAST_SHELL = 7.0;     // the outermost layer
const SHELLS = 6;
const NEIGHBOURS = 2;       // lines from each memory to its nearest ones
const KINDS = ["about_user", "people", "projects", "preference", "conversation", "other"];
const GOLDEN = Math.PI * (3 - Math.sqrt(5));

// A steady "random" number from 0 to 1 for a memory, so it keeps its place
const scatter = (i, salt) => { const x = Math.sin(i * 12.9898 + salt * 78.233) * 43758.5453; return x - Math.floor(x); };

// items: [{ index, importance, nebula, category }] for every memory still shown.
// Returns { positions: Map(index -> [x, y, z]), edges: [[a, b], ...] }.
export function latticeLayout(items) {
  const rank = (m) => (m.nebula > 0.5 ? 10 : 0) - (m.importance || 3);
  const order = [...items].sort((a, b) => rank(a) - rank(b) || a.index - b.index);
  const radii = Array.from({ length: SHELLS }, (_, s) => FIRST_SHELL + ((LAST_SHELL - FIRST_SHELL) * s) / (SHELLS - 1));
  // Bigger layers hold more, so the cloud fills evenly however many memories there are
  const weight = radii.reduce((sum, r) => sum + r * r, 0);

  const positions = new Map(), placed = [];
  let next = 0;
  radii.forEach((r, s) => {
    const count = s === SHELLS - 1 ? order.length - next : Math.round((order.length * r * r) / weight);
    const shell = order.slice(next, next + count);
    next += shell.length;
    const kind = (m) => { const k = KINDS.indexOf(m.category); return k < 0 ? KINDS.length : k; };
    shell.sort((a, b) => kind(a) - kind(b) || a.index - b.index);
    shell.forEach((m, k) => {
      // spread evenly over the shell (a spiral from top to bottom), then scatter a little
      const y = 1 - (2 * (k + 0.5)) / shell.length;
      const round = Math.sqrt(1 - y * y), angle = k * GOLDEN + s * 0.7;
      const out = r + (scatter(m.index, 1) - 0.5) * 0.9;
      const at = [Math.cos(angle) * round * out, y * out * 0.82, Math.sin(angle) * round * out];
      positions.set(m.index, at);
      placed.push({ index: m.index, at });
    });
  });

  // Join each memory to its nearest neighbours (or to the next one along, if there are very many)
  const edges = [], seen = new Set();
  const join = (a, b) => {
    const key = a < b ? `${a}-${b}` : `${b}-${a}`;
    if (a !== b && !seen.has(key)) { seen.add(key); edges.push([a, b]); }
  };
  if (placed.length > 2500) {
    for (let k = 1; k < placed.length; k++) join(placed[k - 1].index, placed[k].index);
  } else {
    for (const p of placed) {
      const near = [];
      for (const q of placed) {
        if (q === p) continue;
        const d = (p.at[0] - q.at[0]) ** 2 + (p.at[1] - q.at[1]) ** 2 + (p.at[2] - q.at[2]) ** 2;
        if (near.length < NEIGHBOURS || d < near[near.length - 1][0]) {
          near.push([d, q.index]);
          near.sort((x, y) => x[0] - y[0]);
          if (near.length > NEIGHBOURS) near.pop();
        }
      }
      for (const [, j] of near) join(p.index, j);
    }
  }
  return { positions, edges };
}
