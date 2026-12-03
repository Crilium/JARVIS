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
const firstState = await api("state");
const faceStyle = firstState.face_style;

// ---------------- sound effects and animations (settings) ----------------
const { sounds, setSoundPrefs } = await import("/sounds.js");
function applyUiPrefs(prefs) {
  if (!prefs) return;
  setSoundPrefs(prefs);
  document.documentElement.classList.toggle("no-anim", !prefs.animations);
}
applyUiPrefs(firstState.ui);
document.addEventListener("click", (event) => {         // every button clicks softly
  if (event.target.closest("button:not([type=submit])")) sounds.click();   // Send has its own
});
$("preview-sounds")?.addEventListener("click", async () => {   // play each sound in turn
  for (const name of ["listening", "thinking", "ask", "click", "sent", "widget"]) {
    sounds[name]();
    await new Promise((resolve) => setTimeout(resolve, 700));
  }
});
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

// ---------------- the activity box: what he's doing for this request ----------------
const MARKS = { running: "", ok: "\u2713", failed: "\u2717", skipped: "\u2013" };
let job = null;              // { box, head, since, waiting, steps: Map }
let jobClock = null;
let faceState = "idle";      // what the pill goes back to afterwards
const seconds = (since) => `${Math.round((Date.now() - since) / 1000)}s`;
function el(cls, text = "") {
  const node = document.createElement("div");
  node.className = cls;
  node.textContent = text;          // text only: steps can contain outside text
  return node;
}
function startJob() {
  if (job) endJob("Stopped");
  const box = el("activity running");
  const head = el("head");
  box.append(head);
  $("transcript").append(box);
  job = { box, head, since: Date.now(), waiting: false, steps: new Map() };
  jobClock = setInterval(drawJob, 1000);
  drawJob();
  $("transcript").scrollTop = $("transcript").scrollHeight;
}
function drawJob() {
  if (!job) return;
  const running = [...job.steps.values()].filter((step) => !step.done);
  const now = job.waiting ? "Waiting for your OK"
    : running.length ? running[running.length - 1].label
    : job.steps.size ? "Working" : "Thinking";
  job.head.textContent = `${job.waiting ? now : job.steps.size ? "Working" : "Thinking"}... ${seconds(job.since)}`;
  for (const step of running) step.time.textContent = seconds(step.since);
  if (status === "ready") showStatus(now, "thinking");
}
function addStep({ id, label }) {
  if (!job) startJob();            // the page opened part-way through
  const row = el("step running");
  const mark = el("mark", MARKS.running);
  const time = el("time");
  row.append(mark, el("label", label), time);
  job.box.append(row);
  job.steps.set(id, { label, row, mark, time, since: Date.now(), done: false });
  drawJob();
  $("transcript").scrollTop = $("transcript").scrollHeight;
}
function finishStep({ id, outcome, detail }) {
  const step = job && job.steps.get(id);
  if (!step) return;
  step.done = true;
  step.row.className = `step ${outcome}`;
  step.mark.textContent = MARKS[outcome];
  step.time.textContent = "";
  if (detail) step.row.append(el("detail", detail));
  drawJob();
}
function endJob(summary) {
  if (!job) return;
  clearInterval(jobClock);
  if (summary) {
    const bad = [...job.box.querySelectorAll(".step.failed")].length || summary === "Something went wrong";
    job.box.className = `activity ${bad ? "failed" : "done"}`;
    job.head.textContent = `${summary} (${seconds(job.since)})`;
  } else job.box.remove();         // nothing was done: no box to keep
  job = null;
  if (status === "ready") showStatus(LABELS[faceState] || faceState, faceState);
}
function showRequest({ phase, summary }) {
  if (phase === "start") startJob();
  else if (phase === "end") endJob(summary);
  else if (job) { job.waiting = phase === "waiting"; drawJob(); }
}

// ---------------- live events from JARVIS ----------------
const events = new EventSource(`/events?token=${encodeURIComponent(window.JARVIS_TOKEN)}`);
events.onmessage = (message) => {
  const { type, value } = JSON.parse(message.data);
  if (type === "state") {
    showFace(value);
    faceState = value;
    if (value === "listening") sounds.listening();
    else if (value === "thinking") sounds.thinking();
    if (status === "ready") showStatus(LABELS[value] || value, value);
    drawJob();                       // while he works, the pill shows the step
  } else if (type === "level") {
    if (orb) orb.setLevel(value[0], value[1]);
  } else if (type === "memory") {
    if (orb && orb.onMemory) orb.onMemory(value.kind, value.data);
  } else if (type === "tool") {
    if (orb && orb.onTool) orb.onTool(value);
  } else if (type === "request") {
    showRequest(value);
  } else if (type === "step") {
    addStep(value);
  } else if (type === "step_done") {
    finishStep(value);
  } else if (type === "status") {
    status = value;
    if (value !== "ready") endJob("Stopped");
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
  } else if (type === "ask") {
    if (value) sounds.ask();
    showQuestion(value);
  } else if (type === "ui") {
    applyUiPrefs(value);
  } else if (type === "widget") {
    if (value.action === "open" && !value.quiet) sounds.widget();
    widgets.handle(value);
  } else if (type === "download") {
    showDownload(value);
  } else if (type === "google") {
    showGoogle(value);
  } else if (type === "update") {
    showUpdate(value);
  }
};
events.onerror = () => { endJob("Connection lost"); showStatus("Reconnecting..."); };

// ---------------- yes/no questions (asking permission) ----------------
// JARVIS asks out loud too: answer by voice, or with these buttons.
function showQuestion(question) {
  $("ask").classList.toggle("hidden", !question);
  if (question) { $("ask-text").textContent = question; $("ask-yes").focus(); }
}
async function answerQuestion(yes) {
  showQuestion(null);
  await api("answer", { yes });
}
$("ask-yes").addEventListener("click", () => answerQuestion(true));
$("ask-no").addEventListener("click", () => answerQuestion(false));

// ---------------- typing and the mic ----------------
$("composer").addEventListener("submit", async (event) => {
  event.preventDefault();
  const text = $("message").value.trim();
  if (!text) return;
  $("message").value = "";
  sounds.sent();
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

// One dot per step, so adding a step never needs counting by hand
const LAST_STEP = document.querySelectorAll(".step").length - 1;
$("setup").querySelector(".dots").replaceChildren(
  ...Array.from({ length: LAST_STEP + 1 }, () => document.createElement("li")));

function openSetup() {
  $("setup").classList.remove("hidden");
  fillSetupSettings();
  $("s-claude-code").textContent = state.claude_code ? "Claude Code found." : "Claude Code isn't installed yet.";
  $("s-ollama").textContent = ollamaText();
  showStep(0);
}
function hideSetupWhenStarted() { if (!$("setup").classList.contains("hidden") && step === LAST_STEP) $("setup").classList.add("hidden"); }

function showStep(n) {
  step = n;
  document.querySelectorAll(".step").forEach((el) => el.classList.toggle("active", +el.dataset.step === n));
  document.querySelectorAll(".dots li").forEach((el, i) => el.classList.toggle("on", i <= n));
  clearTimeout(micPoll);
  if (n === 2) loadMics();
  if (n === 3) updateGemmaBox();
  if (n >= 5 && n <= 7) loadExtras();
}

// The wizard's settings (marked data-setting) start at their current values and
// are saved through the normal settings when setup finishes.
async function fillSetupSettings() {
  for (const s of await api("settings")) {
    $("setup").querySelectorAll(`[data-setting="${s.name}"]`).forEach((input) => {
      if (input.type === "checkbox") input.checked = !!s.value;
      else if (input.type === "radio") input.checked = input.value === s.value;
      else input.value = s.value;
    });
  }
}
function setupSettings() {
  const chosen = {};
  $("setup").querySelectorAll("[data-setting]").forEach((input) => {
    if (input.type === "checkbox") chosen[input.dataset.setting] = input.checked ? "on" : "off";
    else if (input.type !== "radio" || input.checked) chosen[input.dataset.setting] = input.value;
  });
  return chosen;
}

// What the voice and extras steps can offer on this PC
let extras = null;
async function loadExtras() {
  extras = await api("setup_extras");
  $("s-learn-voice").disabled = !extras.speaker_model;
  if (!extras.speaker_model) $("s-learn-voice").checked = false;
  $("s-learn-missing").classList.toggle("hidden", extras.speaker_model);
  // Meaning search needs a small Ollama model
  const embedReady = extras.local_models.some((n) => n.split(":")[0] === extras.embed_model);
  $("s-embed-box").classList.toggle("hidden", embedReady || extras.ollama !== "running");
  $("s-embed-status").textContent = embedReady ? `${extras.embed_model} is ready.`
    : extras.ollama === "running" ? "It needs a small download through Ollama."
    : "It needs Ollama (ollama.com). Without it I still search by words.";
  // Remembering on my own needs the local model; the advisor needs Claude
  $("s-auto-row").classList.toggle("hidden", extras.ollama !== "running");
  $("s-advisor-row").classList.toggle("hidden", chosenBrain() === "gemma");
  showGoogle(extras.google);
  // The voice step: which keys are already saved, and whether Fish Speech is ready
  const saved = (have) => have ? "A key is already saved; leave the box empty to keep it." : "";
  $("s-fish-key-status").textContent = saved(extras.voice_keys.fish_online);
  $("s-eleven-key-status").textContent = saved(extras.voice_keys.elevenlabs);
  $("s-fish-local").textContent = extras.fish_local ? `Not ready yet: ${extras.fish_local}.` : "Ready.";
}
const chosenVoice = () => document.querySelector("input[name=set-voice_engine]:checked")?.value;
// The online voices' keys, typed in the voice step (empty boxes keep a saved key)
const voiceKeys = () => ({ fish_online: $("s-fish-key").value.trim(), elevenlabs: $("s-eleven-key").value.trim() });
$("s-embed-download").addEventListener("click", async () => {
  $("s-embed-download").disabled = true;
  const result = await api("download_gemma", { model: extras.embed_model });
  if (result.error) { $("s-embed-status").textContent = result.error; $("s-embed-download").disabled = false; }
});
function showGoogle(status) {
  $("s-google-status").textContent = {
    connected: "Connected: I can read your email and calendar, and I ask before sending or adding anything.",
    ready: "Ready to connect: sign in once and I can read your email and calendar (I ask before sending or adding anything).",
    signing_in: "Finish signing in in your browser...",
    failed: "Signing in didn't work. You can try again, or skip it for now.",
    needs_client: `To connect, create a Google "Desktop app" sign-in client with the Gmail and Calendar APIs ` +
      `turned on (console.cloud.google.com), download its file as google_client.json into ` +
      `${extras ? extras.data_dir : "your JARVIS data folder"}, then come back to this step. Or skip it for now.`,
  }[status] || "";
  $("s-google-login").classList.toggle("hidden", !["ready", "failed"].includes(status));
}
$("s-google-login").addEventListener("click", async () => {
  showGoogle("signing_in");
  const result = await api("google_login");
  if (result.error) { $("s-google-status").textContent = result.error; $("s-google-login").classList.remove("hidden"); }
});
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
  if (b.dataset.check === "voice") {
    const engine = chosenVoice();
    const needsKey = engine in voiceKeys() && !voiceKeys()[engine] && !extras?.voice_keys[engine];
    $("s-voice-error").textContent = needsKey ? "That voice needs its API key (or pick another voice)." : "";
    if (needsKey) return;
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
function showDownload(value) {
  if (extras && value.model === extras.embed_model) return showEmbedDownload(value);
  showModelDownload(value);
}
function showEmbedDownload({ status: text, done, total }) {
  $("s-embed-status").textContent = text;
  if (total) $("s-embed-bar").style.width = `${Math.round((done / total) * 100)}%`;
  if (text.startsWith("error")) $("s-embed-download").disabled = false;
  if (text === "success") { $("s-embed-status").textContent = `${extras.embed_model} is ready.`; $("s-embed-box").classList.add("hidden"); }
}
function showModelDownload({ status: text, done, total }) {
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
    interview: $("s-interview").checked, learn_voice: $("s-learn-voice").checked,
    settings: setupSettings(), voice_keys: voiceKeys(),
  });
  if (result.error) { $("s-finish-error").textContent = result.error; return; }
  $("s-finish").disabled = true;
  $("s-finish").textContent = "Starting...";
});

// ---------------- settings ----------------
$("open-settings").addEventListener("click", openSettings);
$("close-settings").addEventListener("click", () => $("settings").classList.add("hidden"));

// Which tab each setting goes in ("mic" and "api_key" are the boxes in index.html).
// Anything not listed lands in the last tab, so a new setting never goes missing.
const updateBox = $("set-update-box");
const updateStatus = $("update-status"), updateInstall = $("update-install");
let updateInfo = null;
function showUpdate(found) {          // found: { current, latest } from the startup check
  updateInfo = found;
  addMessage("note", `Version ${found.latest} is available (you have ${found.current}). Settings > General > Updates.`);
  renderUpdate();
}
function renderUpdate(text) {
  updateStatus.textContent = text || (updateInfo
    ? `Version ${updateInfo.latest} is available (you have ${updateInfo.current}).`
    : "Checks GitHub for a newer JARVIS.");
  updateInstall.classList.toggle("hidden", !updateInfo);
}
$("update-check").addEventListener("click", async () => {
  renderUpdate("Checking...");
  const found = await api("update_check");
  updateInfo = found.available && !found.git ? found : null;
  renderUpdate(found.error ? found.error
    : found.available ? (found.git ? `Version ${found.latest} is out. This is a git copy: run "git pull" in JARVIS's folder.`
                                   : `Version ${found.latest} is available (you have ${found.current}).`)
    : found.why || `You're on the latest version (${found.current}).`);
});
updateInstall.addEventListener("click", async () => {
  updateInstall.disabled = true;
  renderUpdate("Downloading and installing... JARVIS will restart.");
  const result = await api("update_install");
  if (result.error) { renderUpdate(result.error); updateInstall.disabled = false; }
});

const TABS = [
  ["General", ["user_name", "call_me", "log_conversations", "check_for_updates", "update_box"]],
  ["Look & sound", ["face", "show_orb", "show_moods", "animations", "sound_effects", "sound_volume", "preview_sounds"]],
  ["Brain", ["brain", "claude_connection", "api_key", "claude_effort", "model_routing", "claude_advisor",
             "local_model", "deep_thinking", "fresh_session_minutes", "private_mode", "cloud_eyes"]],
  ["Voice", ["voice_replies", "pause_media", "voice_engine", "speaking_speed",
             "fish_speech_folder", "fish_voice_sample", "fish_compile", "fish_online_voice",
             "fish_online_model", "elevenlabs_voice", "elevenlabs_model"]],
  ["Listening", ["mic", "speech_hints", "pause_seconds", "follow_up_seconds", "barge_in",
                 "resume_after_interrupt", "only_my_voice", "voice_match"]],
  ["Permissions", ["ask_permission", "real_mouse"]],
  ["Memory & skills", ["semantic_memory", "auto_remember", "skills", "claude_code_skills"]],
  ["Proactive & phone", ["proactive", "meeting_reminder_minutes", "email_watch_minutes",
                         "curiosity", "curiosity_quiet_hours", "phone_messages", "phone_alerts"]],
];
let settingsTab = 0;
// Kept here: while another tab is showing, these boxes aren't in the page
const micBox = $("set-mic-box"), keyBox = $("set-key-box"), previewBox = $("set-preview-box");
const micSelect = $("set-mic"), keyInput = $("set-key"), keyStatus = $("set-key-status");

async function openSettings() {
  $("settings").classList.remove("hidden");
  const mics = await api("mics");
  micSelect.innerHTML = "";
  mics.forEach((mic) => micSelect.append(new Option(mic.name, mic.name, false, mic.saved)));
  const rows = { mic: micBox, api_key: keyBox, preview_sounds: previewBox, update_box: updateBox };
  for (const s of await api("settings")) rows[s.name] = settingRow(s);
  const panels = TABS.map(([, names]) => names.filter((n) => rows[n]).map((n) => rows[n]));
  const listed = new Set(TABS.flatMap(([, names]) => names));
  for (const name in rows) if (!listed.has(name)) panels.at(-1).push(rows[name]);

  const show = (i) => {
    settingsTab = i;
    $("settings-tabs").querySelectorAll("button").forEach((b, j) => b.setAttribute("aria-selected", i === j));
    $("settings-list").replaceChildren(...panels[i]);
  };
  $("settings-tabs").replaceChildren(...TABS.map(([title], i) => {
    const tab = Object.assign(document.createElement("button"), { type: "button", textContent: title });
    tab.setAttribute("role", "tab");
    tab.addEventListener("click", () => show(i));
    return tab;
  }));
  show(settingsTab);
}
micSelect.addEventListener("change", () => api("set_mic", { name: micSelect.value }));
$("save-key").addEventListener("click", async () => {
  const result = await api("save_api_key", { api_key: keyInput.value.trim() });
  keyStatus.textContent = result.error || "Saved.";
  keyStatus.classList.toggle("error", !!result.error);
  if (!result.error) keyInput.value = "";
});

function nice(name) { return name.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase()); }
// A number setting: a slider that snaps to whole steps, plus a box showing the exact number
// (type in it to set a value precisely). Both stay in step with each other.
function numberControl(s) {
  const step = s.step || (s.high - s.low) / 100;
  const places = (String(step).split(".")[1] || "").length;
  const snap = (v) => {
    const n = Math.min(s.high, Math.max(s.low, Math.round((Number(v) - s.low) / step) * step + s.low));
    return Number(n.toFixed(places));
  };
  const wrap = document.createElement("div");
  wrap.className = "number-control";
  const slider = Object.assign(document.createElement("input"), {
    type: "range", min: s.low, max: s.high, step, value: snap(s.value) });
  const box = Object.assign(document.createElement("input"), {
    type: "number", min: s.low, max: s.high, step, value: snap(s.value).toFixed(places) });
  const save = (v) => {
    const n = snap(v);
    slider.value = n;
    box.value = n.toFixed(places);
    api("set_setting", { name: s.name, value: String(n) });
  };
  slider.addEventListener("input", () => { box.value = Number(slider.value).toFixed(places); });
  slider.addEventListener("change", () => save(slider.value));
  box.addEventListener("change", () => save(box.value === "" ? s.value : box.value));
  wrap.append(slider, box);
  return wrap;
}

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
    input = numberControl(s);
  } else {
    input = Object.assign(document.createElement("input"), { value: s.value ?? "" });
    input.addEventListener("change", () => api("set_setting", { name: s.name, value: input.value }));
  }
  row.querySelector(".control").append(input);
  if (s.name === "fish_voice_sample") row.append(voiceSampleBox(input));
  if (s.name === "voice_engine") row.append(voiceKeyBox());
  return row;
}

// Under the voice choice: boxes for the online voices' API keys
function voiceKeyBox() {
  const box = document.createElement("div");
  box.className = "voice-files";
  for (const [engine, label] of [["fish_online", "Fish Audio"], ["elevenlabs", "ElevenLabs"]]) {
    const line = document.createElement("div");
    line.className = "row";
    const input = Object.assign(document.createElement("input"), {
      type: "password", placeholder: `${label} API key`, autocomplete: "off" });
    const save = Object.assign(document.createElement("button"), { type: "button", textContent: "Save key" });
    const status = Object.assign(document.createElement("span"), { className: "hint" });
    save.addEventListener("click", async () => {
      const result = await api("save_voice_key", { engine, key: input.value });
      status.textContent = result.error || "Saved.";
      status.classList.toggle("error", !!result.error);
      if (!result.error) input.value = "";
    });
    line.append(input, save, status);
    box.append(line);
  }
  return box;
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
