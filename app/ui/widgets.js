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
  app:    { x: 0.22, y: 0.10, w: 900, h: 600 },
};

export function initWidgets(api) {
  const layer = $("widgets");
  const open = new Map();        // id -> { el, stop }
  let top = 10;

  // ---------- the dock ----------
  DOCK.forEach((kind, i) => {
    if (i === 1) $("dock").append(Object.assign(document.createElement("span"), { className: "sep" }));
    const b = document.createElement("button");
    b.innerHTML = svg(ICONS[kind]);
    b.title = kind.charAt(0).toUpperCase() + kind.slice(1);
    b.dataset.kind = kind;
    b.addEventListener("click", () => api(open.has(kind) ? "widget_close" : "widget_open", { id: kind }));
    $("dock").append(b);
  });
  const markDock = () => document.querySelectorAll("#dock button").forEach(
    (b) => b.classList.toggle("on", open.has(b.dataset.kind)));

  // ---------- placing and moving ----------
  function place(el, id, kind) {
    const saved = JSON.parse(localStorage.getItem(`widget:${id}`) || "null");
    const spot = SPOTS[kind] || SPOTS.host;
    const offset = kind === "host" || kind === "app" ? (open.size % 5) * 28 : 0;
    const W = Math.max(innerWidth, 720), H = Math.max(innerHeight, 560);   // 0 while hidden
    const box = saved || { x: spot.x * W + offset, y: spot.y * H + offset, w: spot.w, h: spot.h };
    box.w = Math.max(200, Math.min(box.w, W - 20));
    box.h = Math.max(110, Math.min(box.h, H - 160));
    box.x = Math.max(0, Math.min(box.x, W - box.w));
    box.y = Math.max(56, Math.min(box.y, H - box.h - 100));
    Object.assign(el.style, { left: `${box.x}px`, top: `${box.y}px`, width: `${box.w}px`, height: `${box.h}px` });
  }
  const remember = (el, id) => el.offsetWidth && localStorage.setItem(`widget:${id}`, JSON.stringify(
    { x: el.offsetLeft, y: el.offsetTop, w: el.offsetWidth, h: el.offsetHeight }));

  function bringToFront(el) {
    layer.querySelectorAll(".widget.front").forEach((w) => w.classList.remove("front"));
    el.classList.add("front");
    el.style.zIndex = ++top;
  }

  // An app widget's real window follows the mouse itself while the widget is
  // dragged or resized (jarvis/docking.py), instead of trailing behind the page.
  function appFollows(el, id, event, mode) {
    const slot = el.querySelector(".w-app-slot");
    if (!slot) return;
    const r = slot.getBoundingClientRect();
    api("app_follow", {
      id, mode, x: r.left, y: r.top, w: r.width, h: r.height,
      mx: event.clientX, my: event.clientY, scale: devicePixelRatio,
      min_x: -el.offsetLeft, max_x: innerWidth - 60 - el.offsetLeft,
      min_y: -el.offsetTop, max_y: innerHeight - 40 - el.offsetTop,
      min_w: 200 - (el.offsetWidth - r.width), min_h: 110 - (el.offsetHeight - r.height),
    });
    // Swap the app for a picture of it while dragging, so frame and app move as one
    api("app_hold", { id }).then(({ image }) => {
      if (!image) return;
      slot.style.backgroundImage = `url(${image})`;
      slot.classList.add("held");
      requestAnimationFrame(() => requestAnimationFrame(() => api("app_hide", { id })));
    });
  }
  function appBack(id) {          // the real app is showing again: drop the picture
    const slot = open.get(id)?.el.querySelector(".w-app-slot");
    if (slot) setTimeout(() => { slot.classList.remove("held"); slot.style.backgroundImage = ""; }, 80);
  }

  function makeDraggable(el, handle, id) {
    handle.addEventListener("pointerdown", (event) => {
      if (event.target.closest("button")) return;
      const dx = event.clientX - el.offsetLeft, dy = event.clientY - el.offsetTop;
      handle.setPointerCapture(event.pointerId);
      let started = false;
      const move = (e) => {
        if (!started && Math.hypot(e.clientX - event.clientX, e.clientY - event.clientY) < 3) return;
        if (!started) { started = true; appFollows(el, id, event, "move"); }   // a real drag
        el.style.left = `${Math.max(0, Math.min(e.clientX - dx, innerWidth - 60))}px`;
        el.style.top = `${Math.max(0, Math.min(e.clientY - dy, innerHeight - 40))}px`;
        el.dispatchEvent(new Event("moved"));
      };
      const up = () => {
        handle.removeEventListener("pointermove", move);
        handle.removeEventListener("pointerup", up);
        remember(el, id);
      };
      handle.addEventListener("pointermove", move);
      handle.addEventListener("pointerup", up);
    });
    el.addEventListener("pointerdown", (event) => {
      bringToFront(el);
      const r = el.getBoundingClientRect();     // the resize grip, bottom-right
      if (event.clientX > r.right - 18 && event.clientY > r.bottom - 18) appFollows(el, id, event, "resize");
    });
    // Save the size after the user resizes it from the corner
    let timer;
    new ResizeObserver(() => {
      el.dispatchEvent(new Event("moved"));
      clearTimeout(timer); timer = setTimeout(() => remember(el, id), 400);
    }).observe(el);
  }

  // ---------- opening and closing ----------
  function openWidget(data) {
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
      return;
    }
    const el = document.createElement("section");
    el.className = "widget";
    el.innerHTML = `<div class="w-head"><span class="w-tab"></span><span class="grow"></span>
      <button title="Close" aria-label="Close">&times;</button></div><div class="w-body"></div>`;
    el.querySelector(".w-tab").textContent = data.title;
    el.querySelector("button").addEventListener("click", () => api("widget_close", { id: data.id }));
    layer.append(el);
    place(el, data.id, data.kind);
    makeDraggable(el, el.querySelector(".w-head"), data.id);
    bringToFront(el);
    open.set(data.id, { el, stop: build(el.querySelector(".w-body"), data, api) });
    markDock();
    markFace();
  }

  // JARVIS's face moves aside to the corner while an app is shown
  const markFace = () => document.body.classList.toggle(
    "face-corner", [...open.keys()].some((id) => id.startsWith("app_")));

  function closeWidget(id) {
    const widget = open.get(id);
    if (!widget) return;
    open.delete(id);
    if (widget.stop) widget.stop();
    widget.el.classList.add("closing");
    setTimeout(() => widget.el.remove(), 200);
    markDock();
    markFace();
  }

  api("widgets").then((list) => list.forEach(openWidget));
  return {
    handle(value) {
      if (value.action === "open") openWidget(value);
      else if (value.action === "close") closeWidget(value.id);
      else if (value.action === "app_shown") appBack(value.id);
    },
  };
}

// ---------- what each kind of widget shows ----------
// build(body, data, api) fills the body and returns a function that stops it.
const pad = (n) => String(n).padStart(2, "0");
const el = (tag, cls, text) => Object.assign(document.createElement(tag), cls ? { className: cls } : {},
                                             text !== undefined ? { textContent: text } : {});

const BUILDERS = {
  // A real app window (see jarvis/docking.py) sits exactly over the slot; we only
  // tell JARVIS where the slot is whenever it moves or changes size.
  app(body, data, api) {
    body.classList.add("w-app");
    const slot = el("div", "w-app-slot", "Connecting...");
    body.append(slot);
    const widget = body.closest(".widget");
    let queued = false, stopped = false;
    const report = () => {
      if (queued || stopped) return;
      queued = true;
      requestAnimationFrame(() => {
        queued = false;
        const r = slot.getBoundingClientRect();
        api("app_rect", { id: data.id, x: r.left, y: r.top, w: r.width, h: r.height,
                          scale: devicePixelRatio });
      });
    };
    widget.addEventListener("moved", report);
    window.addEventListener("resize", report);
    setTimeout(report, 300);               // after the opening animation
    return () => { stopped = true; window.removeEventListener("resize", report); };
  },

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
