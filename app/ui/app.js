// JARVIS app window: talks to app/server.py.
const $ = (id) => document.getElementById(id);

async function api(action, body = {}) {
  const response = await fetch(`/api/${action}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Jarvis-Token": window.JARVIS_TOKEN },
    body: JSON.stringify(body),
  });
  return response.json();
}

// ---------------- the face ----------------
// The memory constellation (setting "face"), or the particle orb from the orb
// folder; if neither can run (no WebGL), a simple glow.
let orb = null;
const faceStyle = (await api("state")).face_style;
try {
  if (faceStyle === "orb") {
    const { createOrb } = await import("/face/orb.js");
    orb = createOrb($("orb"));
  } else {
    const { createConstellation } = await import("/constellation/constellation.js");
    orb = createConstellation($("orb"), { loadGraph: () => api("memory_graph"),
                                         label: $("face-label") });
    $("orb").classList.add("moves-itself");   // it goes to the corner itself, kept sharp
  }
} catch (error) {
  console.warn("Face unavailable:", error);
  $("orb").classList.add("hidden");
  $("glow").classList.remove("hidden");
}
function showFace(state) {
  if (orb) orb.setState(state);
  $("glow").className = $("glow").classList.contains("hidden") ? "hidden" : state;
}

// ---------------- widgets and the header clock ----------------
const { initWidgets } = await import("/widgets.js");
const widgets = initWidgets(api, { onCorner: (on) => orb && orb.setCorner && orb.setCorner(on) });
const hudClock = () => { $("hud-clock").textContent = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }); };
hudClock();
setInterval(hudClock, 10000);

// ---------------- status ----------------
const LABELS = { idle: 'Say "JARVIS"', listening: "Listening", thinking: "Thinking",
                 speaking: "Speaking" };
let status = "starting";
function showStatus(text, cls = "") {
  $("status").textContent = text;
  $("status").className = `pill ${cls}`;
}

// ---------------- transcript ----------------
let current = null;          // JARVIS's reply being written
function addMessage(kind, text) {
  const el = document.createElement("div");
  el.className = kind === "note" ? "note" : `msg ${kind}`;
  el.textContent = text;
  $("transcript").append(el);
  $("transcript").scrollTop = $("transcript").scrollHeight;
  return el;
}

// ---------------- live events from JARVIS ----------------
const events = new EventSource(`/events?token=${encodeURIComponent(window.JARVIS_TOKEN)}`);
events.onmessage = (message) => {
  const { type, value } = JSON.parse(message.data);
  if (type === "state") {
    showFace(value);
    if (status === "ready") showStatus(LABELS[value] || value, value);
  } else if (type === "level") {
    if (orb) orb.setLevel(value[0], value[1]);
  } else if (type === "memory") {
    if (orb && orb.onMemory) orb.onMemory(value.kind, value.data);
  } else if (type === "tool") {
    if (orb && orb.onTool) orb.onTool(value);
  } else if (type === "status") {
    status = value;
    if (value === "ready") showStatus(LABELS.idle);
    else showStatus(value.charAt(0).toUpperCase() + value.slice(1));
    if (value === "ready" || value === "starting") hideSetupWhenStarted();
  } else if (type === "heard") {
    current = null;
    addMessage("you", value);
  } else if (type === "said") {
    if (!current) current = addMessage("jarvis", "");
    current.textContent += value;
    $("transcript").scrollTop = $("transcript").scrollHeight;
  } else if (type === "said_end") {
    current = null;
  } else if (type === "note") {
    addMessage("note", value);
  } else if (type === "widget") {
    widgets.handle(value);
  } else if (type === "download") {
    showDownload(value);
  }
};
events.onerror = () => showStatus("Reconnecting...");

// ---------------- typing and the mic ----------------
$("composer").addEventListener("submit", async (event) => {
  event.preventDefault();
  const text = $("message").value.trim();
  if (!text) return;
  $("message").value = "";
  await api("send", { text });
});
let muted = false;
$("mic").addEventListener("click", async () => {
  muted = (await api("mute", { muted: !muted })).muted;
  $("mic").classList.toggle("off", muted);
});

// ---------------- first-run setup ----------------
let step = 0, micPoll = null, state = await api("state");
muted = state.muted;
$("mic").classList.toggle("off", muted);
if (state.needs_setup) openSetup();
else if (state.status === "ready") showStatus(LABELS[state.face] || LABELS.idle);

function openSetup() {
  $("setup").classList.remove("hidden");
  $("s-claude-code").textContent = state.claude_code ? "Claude Code found." : "Claude Code isn't installed yet.";
  $("s-ollama").textContent = ollamaText();
  showStep(0);
}
function hideSetupWhenStarted() { if (!$("setup").classList.contains("hidden") && step === 4) $("setup").classList.add("hidden"); }

function showStep(n) {
  step = n;
  document.querySelectorAll(".step").forEach((el) => el.classList.toggle("active", +el.dataset.step === n));
  document.querySelectorAll(".dots li").forEach((el, i) => el.classList.toggle("on", i <= n));
  clearTimeout(micPoll);
  if (n === 2) loadMics();
  if (n === 3) updateGemmaBox();
}
document.querySelectorAll(".step .next").forEach((b) => b.addEventListener("click", () => {
  if (b.dataset.check === "name" && !$("s-name").value.trim()) {
    $("s-name-error").textContent = "What should I call you? Your name, please."; return;
  }
  if (b.dataset.check === "brain") {
    const brain = chosenBrain();
    const key = $("s-key").value.trim();
    if (brain === "api_key" && key && !key.startsWith("sk-ant-")) {
      $("s-brain-error").textContent = "That doesn't look like a Claude API key (they start with sk-ant-)."; return;
    }
    $("s-brain-error").textContent = "";
  }
  showStep(step + 1);
}));
document.querySelectorAll(".step .back").forEach((b) => b.addEventListener("click", () => showStep(step - 1)));

async function loadMics() {
  const mics = await api("mics");
  $("s-mics").innerHTML = "";
  mics.forEach((mic, i) => {
    const row = document.createElement("label");
    row.className = "mic";
    row.innerHTML = `<input type="radio" name="mic"><span></span><div class="meter"><div></div></div>`;
    row.querySelector("span").textContent = mic.name;
    row.querySelector("input").value = mic.name;
    row.querySelector("input").checked = mic.saved || (i === 0 && !mics.some((m) => m.saved));
    $("s-mics").append(row);
  });
  if (!mics.length) $("s-mics").textContent = "No microphone found. Plug one in, then go Back and Next.";
  // Measure the chosen mic, wait for the answer, then measure again (never overlapping)
  const poll = async () => {
    const chosen = document.querySelector("input[name=mic]:checked");
    if (step !== 2) return;
    if (chosen) {
      const { level } = await api("mic_level", { name: chosen.value });
      chosen.closest(".mic").querySelector(".meter div").style.width = `${Math.round((level || 0) * 100)}%`;
    }
    micPoll = setTimeout(poll, 150);
  };
  poll();
}

const chosenBrain = () => document.querySelector("input[name=brain]:checked").value;
document.querySelectorAll("input[name=brain]").forEach((r) => r.addEventListener("change", updateGemmaBox));
function ollamaText() {
  return {  running: "Ollama is running.", installed: "Ollama is installed (start it to download a model).",
                            missing: "Ollama isn't installed: get it from ollama.com." }[state.ollama];
}
// The local model: any Ollama model; the ones already downloaded are suggested
function chosenModel() { return $("s-model").value.trim(); }
function haveModel(m) { return (state.local_models || []).some((n) => n === m || n === `${m}:latest`); }
$("s-model").addEventListener("input", updateGemmaBox);
function updateGemmaBox() {
  $("s-models").replaceChildren(...(state.local_models || []).map((n) => new Option(n)));
  if (state.gemma_model && !$("s-model").dataset.touched) $("s-model").value = state.gemma_model;
  $("s-model").dataset.touched = "1";
  const model = chosenModel();
  const wantsLocal = chosenBrain() === "gemma";
  $("s-gemma-box").classList.toggle("hidden", !(wantsLocal && state.ollama === "running" && model && !haveModel(model)));
  $("s-gemma-download").textContent = `Download ${model}`;
  $("s-gemma-download").disabled = false;
  $("s-ollama").textContent = wantsLocal && haveModel(model) ? `${model} is ready.` : ollamaText();
}
$("s-gemma-download").addEventListener("click", async () => {
  $("s-gemma-download").disabled = true;
  const result = await api("download_gemma", { model: chosenModel() });
  if (result.error) { $("s-gemma-status").textContent = result.error; $("s-gemma-download").disabled = false; }
});
function showDownload({ status: text, done, total }) {
  $("s-gemma-status").textContent = text;
  if (total) $("s-gemma-bar").style.width = `${Math.round((done / total) * 100)}%`;
  if (text.startsWith("error")) $("s-gemma-download").disabled = false;
  if (text === "success") {
    state.local_models = [...(state.local_models || []), chosenModel()];
    $("s-gemma-status").textContent = `${chosenModel()} is ready.`;
  }
}

$("s-finish").addEventListener("click", async () => {
  const call = $("s-call").value;
  const name = $("s-name").value.trim();
  const result = await api("setup", {
    name, call_me: call === "__name" ? name : call, hints: $("s-hints").value,
    mic: document.querySelector("input[name=mic]:checked")?.value || "",
    brain: chosenBrain(), api_key: $("s-key").value.trim(), local_model: chosenModel(),
    interview: $("s-interview").checked,
  });
  if (result.error) { $("s-finish-error").textContent = result.error; return; }
  $("s-finish").disabled = true;
  $("s-finish").textContent = "Starting...";
});

// ---------------- settings ----------------
$("open-settings").addEventListener("click", openSettings);
$("close-settings").addEventListener("click", () => $("settings").classList.add("hidden"));

async function openSettings() {
  $("settings").classList.remove("hidden");
  const mics = await api("mics");
  $("set-mic").innerHTML = "";
  mics.forEach((mic) => $("set-mic").append(new Option(mic.name, mic.name, false, mic.saved)));
  const list = await api("settings");
  $("settings-list").innerHTML = "";
  for (const s of list) $("settings-list").append(settingRow(s));
}
$("set-mic").addEventListener("change", () => api("set_mic", { name: $("set-mic").value }));
$("save-key").addEventListener("click", async () => {
  const result = await api("save_api_key", { api_key: $("set-key").value.trim() });
  $("set-key-status").textContent = result.error || "Saved.";
  if (!result.error) $("set-key").value = "";
});

function nice(name) { return name.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase()); }
function settingRow(s) {
  const row = document.createElement("div");
  row.className = "setting";
  row.innerHTML = `<div class="name"></div><div class="desc"></div><div class="control"></div>`;
  row.querySelector(".name").textContent = nice(s.name);
  row.querySelector(".desc").textContent = s.description;
  let input;
  if (s.kind === "bool") {
    input = Object.assign(document.createElement("input"), { type: "checkbox", checked: !!s.value });
    input.addEventListener("change", () => api("set_setting", { name: s.name, value: input.checked ? "on" : "off" }));
  } else if (s.kind === "choice") {
    input = document.createElement("select");
    s.choices.forEach((c) => input.append(new Option(nice(c), c, false, c === s.value)));
    input.addEventListener("change", () => api("set_setting", { name: s.name, value: input.value }));
  } else if (s.kind === "number") {
    input = Object.assign(document.createElement("input"), {
      type: "range", min: s.low, max: s.high, step: (s.high - s.low) / 100, value: s.value });
    input.title = s.value;
    input.addEventListener("change", () => { input.title = input.value; api("set_setting", { name: s.name, value: input.value }); });
  } else {
    input = Object.assign(document.createElement("input"), { value: s.value ?? "" });
    input.addEventListener("change", () => api("set_setting", { name: s.name, value: input.value }));
  }
  row.querySelector(".control").append(input);
  if (s.name === "fish_voice_sample") row.append(voiceSampleBox(input));
  return row;
}

// Under the voice sample: buttons to import the recording and its words
function voiceSampleBox(pathInput) {
  const box = document.createElement("div");
  box.className = "voice-files";
  box.innerHTML = `<div class="row"><button type="button" data-which="wav">Import recording (.wav)</button>
    <button type="button" data-which="txt">Import words (.txt)</button></div><p class="hint"></p>`;
  const status = box.querySelector(".hint");
  const show = (result) => {
    status.classList.toggle("error", !!result.error);
    status.textContent = [result.error || result.note, result.status].filter(Boolean).join(" ");
    if (result.path !== undefined) pathInput.value = result.path;
  };
  api("voice_sample_status").then(show);
  box.querySelectorAll("button").forEach((button) => button.addEventListener("click", async () => {
    button.disabled = true;
    try { show(await api("import_voice_file", { which: button.dataset.which })); }
    finally { button.disabled = false; }
  }));
  return box;
}
