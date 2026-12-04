// The JARVIS phone app's page. It only talks to the PC through /api/v1 (see
// docs/PHONE_API.md), so a native Android app can do exactly the same things.
"use strict";

const $ = id => document.getElementById(id);
const TOKEN_KEY = "jarvis_token", SPEAKER_KEY = "jarvis_speaker";

function stored(key) { try { return localStorage.getItem(key); } catch (e) { return null; } }
function store(key, value) {
  try { value === null ? localStorage.removeItem(key) : localStorage.setItem(key, value); }
  catch (e) { /* private browsing: the app just asks again next time */ }
}

let token = stored(TOKEN_KEY);
let speakerOn = stored(SPEAKER_KEY) !== "off";
let lastEvent = 0, live = false, streamRun = 0, activeReader = null;
let currentQuestion = null;
let liveBubble = null;               // the reply JARVIS is still writing

// ---------------------------------------------------------------- talking to the PC

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (token) headers.Authorization = "Bearer " + token;
  if (options.json !== undefined) {
    headers["Content-Type"] = "application/json";
    options = { ...options, body: JSON.stringify(options.json) };
  }
  const response = await fetch("/api/v1/" + path, { ...options, headers });
  if (response.status === 401 && token) { signedOut(); }
  return response;
}

// ---------------------------------------------------------------- signing in

function show(screen) {
  $("login").hidden = screen !== "login";
  $("app").hidden = screen !== "app";
}

function signedOut() {
  token = null; store(TOKEN_KEY, null);
  streamRun++;                      // stops the live stream
  show("login");
}

$("login-form").addEventListener("submit", async event => {
  event.preventDefault();
  $("login-error").textContent = "";
  try {
    const response = await fetch("/api/v1/login", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password: $("password").value, device: deviceName() }),
    });
    const data = await response.json();
    if (!response.ok) { $("login-error").textContent = data.error || "Couldn't sign in."; return; }
    token = data.token; store(TOKEN_KEY, token);
    $("password").value = "";
    begin();
  } catch (e) {
    $("login-error").textContent = "Can't reach JARVIS. Is the PC on, and Tailscale connected?";
  }
});

function deviceName() {
  const match = /Android[^;)]*;\s*([^;)]+)/.exec(navigator.userAgent);
  return match ? match[1].trim() : "phone";
}

$("logout").addEventListener("click", async () => {
  try { await api("logout", { method: "POST", json: {} }); } catch (e) { /* offline: forget it anyway */ }
  signedOut();
});

// ---------------------------------------------------------------- the conversation

function addMessage(kind, text, replyId) {
  const box = $("messages");
  const nearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
  const div = document.createElement("div");
  div.className = "msg " + kind;
  div.textContent = text;
  if (replyId) {
    const replay = document.createElement("button");
    replay.className = "replay"; replay.textContent = "🔊"; replay.title = "Play again";
    replay.addEventListener("click", () => speak(replyId, text, true));
    div.appendChild(replay);
  }
  box.appendChild(div);
  if (nearBottom || kind === "user") box.scrollTop = box.scrollHeight;
}

// The reply as it is being written: one bubble that grows, then is replaced by the finished reply
function showLive(text) {
  if (!text) { dropLive(); return; }
  const box = $("messages");
  const nearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
  if (!liveBubble) {
    liveBubble = document.createElement("div");
    liveBubble.className = "msg jarvis live";
    box.appendChild(liveBubble);
  }
  liveBubble.textContent = text;
  if (nearBottom) box.scrollTop = box.scrollHeight;
}

function dropLive() {
  if (liveBubble) { liveBubble.remove(); liveBubble = null; }
}

function handle(event) {
  switch (event.type) {
    case "user": addMessage("user", event.text); break;
    case "partial": showLive(event.text); break;
    case "reply":
      dropLive();
      addMessage("jarvis", event.text, event.id);
      if (live && speakerOn) speak(event.id, event.text, false);
      break;
    case "state": setStatus(event.value === "thinking" ? "thinking…" : "ready"); break;
    case "question": showQuestion(event); break;
    case "question_done": hideQuestion(event.id); break;
    case "live": live = true; break;     // everything before this was missed while away
  }
}

function setStatus(text) { $("status").textContent = text; }
function setConnection(on) { $("dot").className = "dot " + (on ? "on" : "off"); if (!on) setStatus("offline"); }

async function stream() {
  const run = ++streamRun;
  if (activeReader) activeReader.cancel().catch(() => {});   // the older stream ends
  let delay = 1000;
  while (run === streamRun) {
    try {
      live = false;
      const response = await api("events?after=" + lastEvent);
      if (!response.ok) throw new Error("status " + response.status);
      setConnection(true); setStatus("ready"); delay = 1000;
      const reader = activeReader = response.body.getReader(), decoder = new TextDecoder();
      let buffer = "";
      while (run === streamRun) {
        const { done, value } = await reader.read();
        if (done || run !== streamRun) break;
        buffer += decoder.decode(value, { stream: true });
        let end;
        while ((end = buffer.indexOf("\n\n")) >= 0) {
          const block = buffer.slice(0, end); buffer = buffer.slice(end + 2);
          const id = /^id: (\d+)/m.exec(block), data = /^data: (.*)$/m.exec(block);
          if (id) lastEvent = Math.max(lastEvent, +id[1]);
          if (data) { try { handle(JSON.parse(data[1])); } catch (e) { /* ignore a bad line */ } }
        }
      }
    } catch (e) { /* fall through to retry */ }
    if (run !== streamRun) return;
    setConnection(false);
    await new Promise(resolve => setTimeout(resolve, delay));
    delay = Math.min(delay * 2, 15000);
  }
}

$("composer").addEventListener("submit", async event => {
  event.preventDefault();
  const text = $("text").value.trim();
  if (!text) return;
  $("text").value = "";
  await send("chat", { text });
});

async function send(path, json) {
  try {
    const response = await api(path, { method: "POST", json });
    const data = await response.json();
    if (!response.ok) addMessage("note", data.error || "That didn't go through.");
    return data;
  } catch (e) {
    addMessage("note", "Can't reach JARVIS right now.");
  }
}

// ---------------------------------------------------------------- yes/no questions

function showQuestion(event) {
  currentQuestion = event.id;
  $("question-text").textContent = event.text;
  $("yesno").hidden = !event.yesno;
  $("answer-form").hidden = event.yesno;
  $("question").hidden = false;
}

function hideQuestion(id) {
  if (id === currentQuestion) { currentQuestion = null; $("question").hidden = true; }
}

function answerQuestion(json) {
  if (currentQuestion !== null) send("answer", { id: currentQuestion, ...json });
}
$("yes").addEventListener("click", () => answerQuestion({ yes: true }));
$("no").addEventListener("click", () => answerQuestion({ yes: false }));
$("answer-form").addEventListener("submit", event => {
  event.preventDefault();
  answerQuestion({ text: $("answer-text").value }); $("answer-text").value = "";
});

// ---------------------------------------------------------------- spoken replies

const player = new Audio();
let speaking = Promise.resolve();
let speechRun = 0;                  // changes when speech is stopped, so a reply being read stops too

function speak(replyId, text, force) {
  // One reply at a time, in order
  const run = speechRun;           // stopping speech cancels replies already queued
  speaking = speaking.then(() => playReply(replyId, text, run)).catch(() => {});
}

// One spoken piece of a reply, from the PC (it says how many pieces there are)
async function fetchPiece(replyId, number) {
  const response = await api("speech/" + replyId + "?part=" + number);
  if (!response.ok) throw new Error("no voice");
  return { blob: await response.blob(), total: +response.headers.get("X-Speech-Parts") || 1 };
}

function playBlob(blob) {
  player.src = URL.createObjectURL(blob);
  return player.play().then(() => new Promise(resolve => {
    player.onended = player.onerror = player.onpause = resolve;
  }));
}

// The voice starts with the first sentence or two; the PC makes the rest, and the next
// piece is already on its way while this one plays.
async function playReply(replyId, text, run) {
  try {
    let piece = fetchPiece(replyId, 0), total = 1;
    piece.catch(() => {});
    for (let number = 0; number < total && run === speechRun; number++) {
      const got = await piece;
      total = got.total;
      if (number + 1 < total) { piece = fetchPiece(replyId, number + 1); piece.catch(() => {}); }
      if (run !== speechRun) return;
      await playBlob(got.blob);
    }
  } catch (e) {
    // The PC's voice isn't available (or the browser blocked it): use the phone's own
    if (run === speechRun && "speechSynthesis" in window) {
      await new Promise(resolve => {
        const utterance = new SpeechSynthesisUtterance(text);
        utterance.onend = utterance.onerror = resolve;
        speechSynthesis.speak(utterance);
      });
    }
  }
}

function stopSpeaking() {
  speechRun++;
  player.pause();
  if ("speechSynthesis" in window) speechSynthesis.cancel();
}

$("speaker").addEventListener("click", () => {
  speakerOn = !speakerOn;
  store(SPEAKER_KEY, speakerOn ? "on" : "off");
  $("speaker").setAttribute("aria-pressed", String(speakerOn));
  if (!speakerOn) stopSpeaking();
});

// ---------------------------------------------------------------- push-to-talk

let recording = null;       // {context, stream, node, chunks, rate} while a button is held
let wantStop = false;

async function startRecording() {
  wantStop = false;
  stopSpeaking();
  try {
    if (!navigator.mediaDevices || !window.AudioWorkletNode) throw new Error("unsupported");
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 } });
    const context = new AudioContext();
    await context.audioWorklet.addModule("recorder-worklet.js");
    const node = new AudioWorkletNode(context, "recorder");
    const chunks = [];
    node.port.onmessage = event => chunks.push(event.data);
    context.createMediaStreamSource(stream).connect(node);
    recording = { context, stream, node, chunks, rate: context.sampleRate };
    if (wantStop) return finishRecording();
    $("talk").classList.add("recording"); $("talk").textContent = "Listening… release to send";
  } catch (e) {
    recording = null;
    addMessage("note", e.name === "NotAllowedError"
      ? "The microphone is blocked. Allow it for this app in Android's site settings."
      : "Can't use the microphone here (it needs the https:// Tailscale address).");
    resetTalk();
  }
}

function resetTalk() {
  $("talk").classList.remove("recording"); $("talk").textContent = "Hold to talk";
  $("talk").disabled = false;
}

async function finishRecording() {
  const taken = recording; recording = null;
  if (!taken) return;
  taken.stream.getTracks().forEach(track => track.stop());
  taken.node.disconnect();
  await taken.context.close();
  resetTalk();
  const wav = toWav16k(taken.chunks, taken.rate);
  if (wav.byteLength < 44 + 16000 * 2 * 0.3) return;      // a tap, not speech
  $("talk").disabled = true; $("talk").textContent = "Understanding…";
  try {
    const response = await api("voice", { method: "POST", body: wav,
                                          headers: { "Content-Type": "audio/wav" } });
    const data = await response.json();
    if (!response.ok) addMessage("note", data.error || "That didn't go through.");
    else if (!data.ok) addMessage("note", data.message || "I didn't catch that.");
  } catch (e) {
    addMessage("note", "Can't reach JARVIS right now.");
  }
  resetTalk();
}

// Raw microphone sound -> a WAV file at 16,000 samples a second, the way JARVIS's
// speech recognition wants it.
function toWav16k(chunks, rate) {
  let length = 0; chunks.forEach(c => length += c.length);
  const input = new Float32Array(length);
  let at = 0; chunks.forEach(c => { input.set(c, at); at += c.length; });
  const ratio = rate / 16000, count = Math.floor(length / ratio);
  const buffer = new ArrayBuffer(44 + count * 2), view = new DataView(buffer);
  const text = (offset, s) => { for (let i = 0; i < s.length; i++) view.setUint8(offset + i, s.charCodeAt(i)); };
  text(0, "RIFF"); view.setUint32(4, 36 + count * 2, true); text(8, "WAVEfmt ");
  view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
  view.setUint32(24, 16000, true); view.setUint32(28, 32000, true);
  view.setUint16(32, 2, true); view.setUint16(34, 16, true); text(36, "data");
  view.setUint32(40, count * 2, true);
  for (let i = 0; i < count; i++) {
    const from = Math.floor(i * ratio), to = Math.max(from + 1, Math.floor((i + 1) * ratio));
    let sum = 0; for (let j = from; j < to && j < length; j++) sum += input[j];
    const sample = Math.max(-1, Math.min(1, sum / (to - from)));
    view.setInt16(44 + i * 2, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true);
  }
  return buffer;
}

const talk = $("talk");
talk.addEventListener("pointerdown", event => {
  event.preventDefault(); talk.setPointerCapture(event.pointerId);
  talk.textContent = "Starting…"; startRecording();
});
const release = () => { wantStop = true; if (recording) finishRecording(); };
talk.addEventListener("pointerup", release);
talk.addEventListener("pointercancel", release);
talk.addEventListener("contextmenu", event => event.preventDefault());

// ---------------------------------------------------------------- notes

let notesVersion = null;

function showView(name) {
  $("chat-view").hidden = name !== "chat"; $("notes-view").hidden = name !== "notes";
  $("tab-chat").classList.toggle("active", name === "chat");
  $("tab-notes").classList.toggle("active", name === "notes");
  if (name === "notes") loadNotes();
}
$("tab-chat").addEventListener("click", () => showView("chat"));
$("tab-notes").addEventListener("click", () => showView("notes"));

async function loadNotes() {
  $("notes").disabled = true;          // so typing can't be overwritten by the load
  try {
    const response = await api("notes");
    const data = await response.json();
    if (!response.ok) throw new Error(data.error);
    $("notes").value = data.text; notesVersion = data.version;
    $("notes-status").textContent = "";
  } catch (e) {
    $("notes-status").textContent = "Couldn't load the notes.";
  } finally {
    $("notes").disabled = false;
  }
}

$("notes-reload").addEventListener("click", loadNotes);
$("notes-save").addEventListener("click", async () => {
  try {
    const response = await api("notes", { method: "PUT",
      json: { text: $("notes").value, version: notesVersion } });
    const data = await response.json();
    if (response.status === 409) {
      notesVersion = data.version;       // saving again overwrites what changed on the PC
      $("notes-status").textContent = "Changed on the PC. Reload to see it, or Save again to overwrite.";
    } else if (!response.ok) {
      $("notes-status").textContent = data.error || "Couldn't save.";
    } else {
      notesVersion = data.version; $("notes-status").textContent = "Saved.";
    }
  } catch (e) { $("notes-status").textContent = "Can't reach JARVIS."; }
});

// ---------------------------------------------------------------- start up

function begin() {
  show("app");
  $("speaker").setAttribute("aria-pressed", String(speakerOn));
  stream();
}

document.addEventListener("visibilitychange", () => {
  if (!document.hidden && token) stream();   // reconnect at once when the app comes back
});

if ("serviceWorker" in navigator && (location.protocol === "https:" || location.hostname === "localhost")) {
  navigator.serviceWorker.register("sw.js").catch(() => {});
}

token ? begin() : show("login");
