// Widgets: panels that open and close when JARVIS (or the dock) says so.
// The server sends {"action": "open"|"close", "id", "kind", ...} as "widget" events;
// see jarvis/widgets.py. Everything from the server is shown as plain text only.
const $ = (id) => document.getElementById(id);
const svg = (path) => `<svg viewBox="0 0 24 24"><path d="${path}"/></svg>`;
const ICONS = {
  chat: "M4 4h16v12H7l-3 3V4Zm3 4v2h10V8H7Zm0 3v2h7v-2H7Z",
  clock: "M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20Zm1 5h-2v6l5 3 1-1.7-4-2.3V7Z",
  system: "M3 4h18v12H3V4Zm2 2v8h14V6H5Zm3 12h8v2H8v-2Zm-1-5 3-4 3 3 2-2 2 3H7Z",
  timers: "M9 1h6v2H9V1Zm3 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Zm1 4v5.4l3.5 2.1-1 1.7L11 14.5V8h2Z",
  media: "M12 3v10.6A4 4 0 1 0 14 17V7h4V3h-6Z",
  notes: "M5 3h10l4 4v14H5V3Zm9 1.5V8h3.5L14 4.5ZM8 11v2h8v-2H8Zm0 4v2h6v-2H8Z",
};
const DOCK = ["chat", "clock", "system", "timers", "media", "notes"];
// Where each widget first appears (fractions of the window), and its size
const SPOTS = {
  chat:   { x: 0.03, y: 0.12, w: 380, h: 430 },
  clock:  { x: 0.76, y: 0.10, w: 260, h: 150 },
  system: { x: 0.76, y: 0.33, w: 280, h: 230 },
  timers: { x: 0.52, y: 0.10, w: 240, h: 180 },
  media:  { x: 0.40, y: 0.66, w: 280, h: 140 },
  notes:  { x: 0.30, y: 0.14, w: 320, h: 300 },
  host:   { x: 0.36, y: 0.20, w: 340, h: 260 },
};

// Two views: "free" (widgets float where you put them) and "focus" (one widget
// fills the window and the dock switches between them; JARVIS waits in the corner).
export function initWidgets(api, { onCorner } = {}) {
  const layer = $("widgets");
  const open = new Map();        // id -> { el, stop }
  let top = 10;
  let view = localStorage.getItem("view") === "focus" ? "focus" : "free";
  let focused = null;            // the widget shown in the focus view

  // ---------- the dock ----------
  DOCK.forEach((kind, i) => {
    if (i === 1) $("dock").append(Object.assign(document.createElement("span"), { className: "sep" }));
    const b = document.createElement("button");
    b.innerHTML = svg(ICONS[kind]);
    b.title = kind.charAt(0).toUpperCase() + kind.slice(1);
    b.dataset.kind = kind;
    b.addEventListener("click", () => {
      if (view === "focus" && open.has(kind) && focused !== kind) return focus(kind);
      api(open.has(kind) ? "widget_close" : "widget_open", { id: kind });
    });
    $("dock").append(b);
  });
  const markDock = () => document.querySelectorAll("#dock button").forEach((b) => {
    b.classList.toggle("on", open.has(b.dataset.kind));
    b.classList.toggle("focused", view === "focus" && focused === b.dataset.kind);
  });

  // ---------- the views ----------
  const pageIds = () => [...open.keys()].filter((id) => open.get(id).el);
  function applyView() {
    if (view === "focus" && !open.has(focused)) focused = pageIds().at(-1) || null;
    document.body.classList.toggle("view-focus", view === "focus");
    for (const [id, w] of open) if (w.el) w.el.classList.toggle("focused", id === focused);
    const button = $("view");
    if (button) {
      button.classList.toggle("on", view === "focus");
      button.title = view === "focus" ? "Free view: widgets float" : "Focus view: one widget at a time";
    }
    markDock();
    markFace();
    report();
  }
  function focus(id) {
    focused = id;
    const widget = open.get(id);
    if (widget && widget.el) bringToFront(widget.el);
    applyView();
  }
  if ($("view")) $("view").addEventListener("click", () => {
    view = view === "focus" ? "free" : "focus";
    localStorage.setItem("view", view);
    applyView();
  });

  // ---------- placing and moving ----------
  function place(el, id, kind) {
    const saved = JSON.parse(localStorage.getItem(`widget:${id}`) || "null");
    const spot = SPOTS[kind] || SPOTS.host;
    const offset = kind === "host" ? (open.size % 5) * 28 : 0;
    const W = Math.max(innerWidth, 720), H = Math.max(innerHeight, 560);   // 0 while hidden
    const box = saved || { x: spot.x * W + offset, y: spot.y * H + offset, w: spot.w, h: spot.h };
    box.w = Math.max(200, Math.min(box.w, W - 20));
    box.h = Math.max(110, Math.min(box.h, H - 160));
    box.x = Math.max(0, Math.min(box.x, W - box.w));
    box.y = Math.max(56, Math.min(box.y, H - box.h - 100));
    setBox(el, [box.x, box.y, box.w, box.h]);
  }
  const setBox = (el, [x, y, w, h]) => Object.assign(el.style,
    { left: `${x}px`, top: `${y}px`, width: `${w}px`, height: `${h}px` });
  const boxOf = (el) => [el.offsetLeft, el.offsetTop, el.offsetWidth, el.offsetHeight];
  const remember = (el, id, [x, y, w, h] = boxOf(el)) => w && localStorage.setItem(
    `widget:${id}`, JSON.stringify({ x, y, w, h }));

  // Tell JARVIS where the page's widgets are; hear back where the app widgets are
  let appBoxes = {};
  const report = () => {
    const page = {};
    for (const [id, w] of open) {
      if (w.el && !w.el.classList.contains("closing") && w.el.offsetWidth) page[id] = boxOf(w.el);
    }
    return api("widget_boxes", { page, size: [innerWidth, innerHeight] })
      .then((boxes) => { if (boxes && !boxes.error) appBoxes = boxes; });
  };
  addEventListener("resize", () => { clearTimeout(report.timer); report.timer = setTimeout(report, 300); });
  const othersThan = (el) => [...[...open.values()].filter((w) => w.el && w.el !== el).map((w) => boxOf(w.el)),
                               ...Object.values(appBoxes)];

  // The outline that shows where a widget will snap to when it's let go
  const preview = el("div", "snap-preview hidden");
  layer.append(preview);
  const showPreview = (box) => {
    preview.classList.toggle("hidden", !box);
    if (box) setBox(preview, box);
  };

  function bringToFront(el) {
    layer.querySelectorAll(".widget.front").forEach((w) => w.classList.remove("front"));
    el.classList.add("front");
    el.style.zIndex = ++top;
  }

  // Dragging by the title bar moves it; the corner grip resizes it. Edges stick to
  // other widgets' edges, and dragging to the window's edge snaps it to a half or
  // quarter, like Windows (the sums are in jarvis/widgets.py too).
  function makeDraggable(el, handle, grip, id) {
    const drag = (target, mode) => target.addEventListener("pointerdown", (event) => {
      if (event.button !== 0 || event.target.closest("button") || view === "focus") return;
      event.preventDefault();
      report();
      const start = boxOf(el), sx = event.clientX, sy = event.clientY;
      let spot = null;
      target.setPointerCapture(event.pointerId);
      const move = (e) => {
        const dx = e.clientX - sx, dy = e.clientY - sy;
        const free = area(innerWidth, innerHeight), others = othersThan(el);
        if (mode === "move") {
          setBox(el, snapMove([start[0] + dx, start[1] + dy, start[2], start[3]], others, free));
          const name = edgeSpot(e.clientX, e.clientY, innerWidth, innerHeight);
          spot = name && spotBox(PLACES[name], free);
          showPreview(spot);
        } else {
          setBox(el, snapResize([start[0], start[1], Math.max(200, start[2] + dx),
                                 Math.max(110, start[3] + dy)], others, free));
        }
      };
      const up = () => {
        target.removeEventListener("pointermove", move);
        target.removeEventListener("pointerup", up);
        target.removeEventListener("pointercancel", up);
        if (spot) setBox(el, spot);
        showPreview(null);
        remember(el, id);
        report();
      };
      target.addEventListener("pointermove", move);
      target.addEventListener("pointerup", up);
      target.addEventListener("pointercancel", up);
    });
    drag(handle, "move");
    drag(grip, "resize");
    el.addEventListener("pointerdown", () => bringToFront(el));
  }

  // ---------- opening and closing ----------
  function openWidget(data) {
    if (data.kind === "app") {           // drawn by JARVIS as a window of its own (docking.py)
      open.set(data.id, { el: null });
      markFace();
      return;
    }
    const build = BUILDERS[data.kind];
    if (!build) return;
    if (open.has(data.id)) {                     // already open: refresh it
      const { el, stop } = open.get(data.id);
      if (stop) stop();
      el.querySelector(".w-tab").textContent = data.title;
      const body = el.querySelector(".w-body");
      body.replaceChildren();
      open.get(data.id).stop = build(body, data, api);
      bringToFront(el);
      if (view === "focus" && !data.quiet) focus(data.id);
      return;
    }
    const el = document.createElement("section");
    el.className = "widget";
    el.innerHTML = `<div class="w-head"><span class="w-tab"></span><span class="grow"></span>
      <button title="Close" aria-label="Close">&times;</button></div><div class="w-body"></div>
      <div class="w-grip" title="Resize"></div>`;
    el.querySelector(".w-tab").textContent = data.title;
    el.querySelector("button").addEventListener("click", () => api("widget_close", { id: data.id }));
    layer.append(el);
    place(el, data.id, data.kind);
    makeDraggable(el, el.querySelector(".w-head"), el.querySelector(".w-grip"), data.id);
    bringToFront(el);
    open.set(data.id, { el, stop: build(el.querySelector(".w-body"), data, api) });
    if (view === "focus") focused = data.id;    // a newly opened widget takes the focus
    applyView();
  }

  // JARVIS moves or resizes a widget ("put the notes on the left")
  function placeWidget(id, box) {
    const widget = open.get(id);
    if (!widget || !widget.el || !Array.isArray(box)) return;
    widget.el.classList.add("gliding");
    box = box.map(Number);
    setBox(widget.el, box);
    setTimeout(() => widget.el.classList.remove("gliding"), 260);
    bringToFront(widget.el);
    remember(widget.el, id, box);          // where it's going, not where it is mid-glide
  }

  // JARVIS's face moves aside to the corner while an app is shown, or while a
  // widget fills the window in the focus view
  const markFace = () => {
    const corner = [...open.keys()].some((id) => id.startsWith("app_")) ||
                   (view === "focus" && focused !== null);
    document.body.classList.toggle("face-corner", corner);
    if (onCorner) onCorner(corner);
  };

  function closeWidget(id) {
    const widget = open.get(id);
    if (!widget) return;
    open.delete(id);
    if (!widget.el) { markFace(); return; }
    if (widget.stop) widget.stop();
    widget.el.classList.add("closing");
    setTimeout(() => { widget.el.remove(); report(); }, 200);
    if (focused === id) focused = null;        // the next open one takes the focus
    applyView();
  }

  api("widgets").then((list) => { list.forEach(openWidget); applyView(); });
  return {
    handle(value) {
      if (value.action === "open") openWidget(value);
      else if (value.action === "close") closeWidget(value.id);
      else if (value.action === "place") placeWidget(value.id, value.box);
      else if (value.action === "preview") showPreview(Array.isArray(value.box) ? value.box.map(Number) : null);
      else if (value.action === "refresh") {           // its content changed (e.g. JARVIS wrote a note)
        const widget = open.get(value.id);
        if (widget && widget.el) openWidget({ id: value.id, kind: value.id, quiet: true,
                                              title: widget.el.querySelector(".w-tab").textContent });
      }
    },
  };
}

// ---------- snapping (the same sums as jarvis/widgets.py) ----------
const MARGINS = [8, 56, 8, 104], SNAP = 14, GAP = 6, EDGE = 6;
const PLACES = {
  full: [0, 0, 1, 1], left: [0, 0, .5, 1], right: [.5, 0, .5, 1],
  top: [0, 0, 1, .5], bottom: [0, .5, 1, .5],
  top_left: [0, 0, .5, .5], top_right: [.5, 0, .5, .5],
  bottom_left: [0, .5, .5, .5], bottom_right: [.5, .5, .5, .5],
};
const area = (w, h) => [MARGINS[0], MARGINS[1], Math.max(MARGINS[0] + 1, w - MARGINS[2]),
                        Math.max(MARGINS[1] + 1, h - MARGINS[3])];

function spotBox([fx, fy, fw, fh], [x0, y0, x1, y1]) {
  const W = x1 - x0, H = y1 - y0, half = Math.round(GAP / 2);
  let left = x0 + Math.round(fx * W), topEdge = y0 + Math.round(fy * H);
  let right = x0 + Math.round((fx + fw) * W), bottom = y0 + Math.round((fy + fh) * H);
  if (fx > 0) left += half;
  if (fy > 0) topEdge += half;
  if (fx + fw < 1) right -= half;
  if (fy + fh < 1) bottom -= half;
  return [left, topEdge, Math.max(1, right - left), Math.max(1, bottom - topEdge)];
}

function edgeSpot(x, y, w, h) {
  const corner = h * 0.25;
  if (x <= EDGE || x >= w - EDGE) {
    const side = x <= EDGE ? "left" : "right";
    return y < corner ? `top_${side}` : y > h - corner ? `bottom_${side}` : side;
  }
  return y <= EDGE ? "full" : null;
}

function nearest(value, targets) {
  let best = null;
  for (const t of targets) {
    if (Math.abs(value - t) <= SNAP && (best === null || Math.abs(value - t) < Math.abs(best))) best = t - value;
  }
  return best;
}

function edges(box, others, free, i) {     // i = 0 across, 1 up and down
  const j = 1 - i, starts = [free[i]], ends = [free[i + 2]];
  for (const o of others) {
    if (o[j] - SNAP - GAP < box[j] + box[j + 2] && box[j] < o[j] + o[j + 2] + SNAP + GAP) {
      starts.push(o[i] + o[i + 2] + GAP, o[i]);
      ends.push(o[i] - GAP, o[i] + o[i + 2]);
    }
  }
  return [starts, ends];
}

function snapMove(box, others, free) {
  box = [...box];
  for (const i of [0, 1]) {
    const [starts, ends] = edges(box, others, free, i);
    const a = nearest(box[i], starts), b = nearest(box[i] + box[i + 2], ends);
    if (a !== null && (b === null || Math.abs(a) <= Math.abs(b))) box[i] += a;
    else if (b !== null) box[i] += b;
  }
  return box;
}

function snapResize(box, others, free) {
  box = [...box];
  for (const [i, least] of [[0, 200], [1, 110]]) {
    const b = nearest(box[i] + box[i + 2], edges(box, others, free, i)[1]);
    if (b !== null && box[i + 2] + b >= least) box[i + 2] += b;
  }
  return box;
}

// ---------- what each kind of widget shows ----------
// build(body, data, api) fills the body and returns a function that stops it.
const pad = (n) => String(n).padStart(2, "0");
const el = (tag, cls, text) => Object.assign(document.createElement(tag), cls ? { className: cls } : {},
                                             text !== undefined ? { textContent: text } : {});

const BUILDERS = {
  chat(body) {
    const transcript = $("transcript");
    body.append(transcript);
    transcript.scrollTop = transcript.scrollHeight;
    return () => $("holder").append(transcript);   // keep the history while it's closed
  },

  clock(body) {
    const box = el("div", "w-clock"), inner = el("div");
    const time = el("div", "time mono"), date = el("div", "date");
    inner.append(time, date);
    box.append(inner);
    body.append(box);
    const tick = () => {
      const now = new Date();
      time.textContent = `${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;
      date.textContent = now.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
    };
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  },

  system(body, _, api) {
    const bars = {};
    for (const [key, label] of [["cpu", "CPU"], ["memory", "Memory"], ["disk", "Disk C:"], ["battery", "Battery"]]) {
      const row = el("div", "w-stat");
      const bar = el("div", "bar");
      bar.append(el("div"));
      const value = el("span", "val mono", "--");
      row.append(el("span", "", label), bar, value);
      body.append(row);
      bars[key] = { row, bar, value };
    }
    const spark = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    spark.setAttribute("class", "spark");
    spark.setAttribute("viewBox", "0 0 100 40");
    spark.setAttribute("preserveAspectRatio", "none");
    spark.innerHTML = "<polygon/><polyline/>";
    body.append(spark);
    const history = [];
    let stopped = false, timer;
    const poll = async () => {
      const s = await api("system");
      if (stopped) return;
      for (const key in bars) {
        const v = s[key];
        bars[key].row.classList.toggle("hidden", v === null || v === undefined);
        if (v === null || v === undefined) continue;
        bars[key].bar.firstChild.style.width = `${v}%`;
        bars[key].bar.classList.toggle("hot", key === "battery" ? v < 20 && !s.charging : v > 85);
        bars[key].value.textContent = `${Math.round(v)}%`;
      }
      history.push(s.cpu);
      if (history.length > 40) history.shift();
      const pts = history.map((v, i) => `${(i / 39) * 100},${40 - (v / 100) * 38}`).join(" ");
      spark.querySelector("polyline").setAttribute("points", pts);
      spark.querySelector("polygon").setAttribute("points",
        `0,40 ${pts} ${((history.length - 1) / 39) * 100},40`);
      timer = setTimeout(poll, 2000);
    };
    poll();
    return () => { stopped = true; clearTimeout(timer); };
  },

  timers(body, _, api) {
    const list = el("ul", "w-list");
    body.append(list);
    let timers = [], stopped = false;
    const draw = () => {
      const now = Date.now() / 1000;
      const live = timers.filter((t) => t.ends_at > now);
      list.replaceChildren(...live.map((t) => {
        const left = Math.round(t.ends_at - now);
        const h = Math.floor(left / 3600), m = Math.floor((left % 3600) / 60), s = left % 60;
        const li = el("li");
        li.append(el("span", "", t.label), el("span", "mono", h ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`));
        return li;
      }));
      if (!live.length) list.append(el("li", "empty", "No timers running. Ask JARVIS to set one."));
    };
    const load = async () => { const t = await api("timers"); if (!stopped) { timers = t; draw(); } };
    load();
    const tick = setInterval(draw, 1000), refresh = setInterval(load, 5000);
    return () => { stopped = true; clearInterval(tick); clearInterval(refresh); };
  },

  media(body, _, api) {
    const box = el("div", "w-media");
    const row1 = el("div", "row"), row2 = el("div", "row");
    const button = (path, action, title, big) => {
      const b = el("button", big ? "big" : "");
      b.innerHTML = svg(path);
      b.title = title;
      b.addEventListener("click", () => api("media", { action }));
      return b;
    };
    row1.append(
      button("M6 6h2v12H6V6Zm3.5 6L18 18V6l-8.5 6Z", "previous", "Previous"),
      button("M7 5v14l6-7-6-7Zm7 0h3v14h-3V5Z", "play_pause", "Play / pause", true),
      button("M16 6h2v12h-2V6ZM6 18l8.5-6L6 6v12Z", "next", "Next"));
    row2.append(
      button("M5 9v6h4l5 5V4L9 9H5Zm11 2h6v2h-6v-2Z", "down", "Volume down"),
      button("M5 9v6h4l5 5V4L9 9H5Zm12.6 3 2.7-2.7-1.4-1.4L16.2 10.6 13.5 7.9l-1.4 1.4 2.7 2.7-2.7 2.7 1.4 1.4 2.7-2.7 2.7 2.7 1.4-1.4L17.6 12Z", "mute", "Mute"),
      button("M5 9v6h4l5 5V4L9 9H5Zm13 2V8h-2v3h-3v2h3v3h2v-3h3v-2h-3Z", "up", "Volume up"));
    box.append(row1, row2);
    body.append(box);
  },

  notes(body, _, api) {
    const area = el("textarea", "w-notes");
    area.placeholder = "Notes. They're saved as you type.";
    area.disabled = true;
    body.append(area);
    api("notes").then((r) => { area.value = r.text || ""; area.disabled = false; });
    let timer;
    const save = () => api("notes", { text: area.value });
    area.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(save, 600); });
    return () => { if (timer) { clearTimeout(timer); save(); } };
  },

  host(body, data) {
    const box = el("div", "w-host");
    if (data.text) box.append(el("p", "", data.text));
    if (data.rows && data.rows.length) {
      const table = el("table");
      for (const [k, v] of data.rows) {
        const tr = el("tr");
        tr.append(el("td", "", k), el("td", "", v));
        table.append(tr);
      }
      box.append(table);
    }
    if (data.items && data.items.length) {
      const list = el("ul", "w-list");
      data.items.forEach((item) => list.append(el("li", "", item)));
      box.append(list);
    }
    body.append(box);
  },
};
