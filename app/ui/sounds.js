// Little sound effects for the app window, made on the spot with the browser's
// audio engine (no sound files). Settings: sound_effects and sound_volume.

let audio = null;
const prefs = { sounds: true, volume: 0.4 };

export function setSoundPrefs(next) { Object.assign(prefs, next); }

// The browser may keep sound off until the first click: wake it then
document.addEventListener("pointerdown", () => audio && audio.resume(), true);

// notes: [frequency (Hz), start (s), length (s), loudness 0..1]
function play(notes, wave = "sine") {
  if (!prefs.sounds || !prefs.volume) return;
  try {
    audio = audio || new AudioContext();
    const now = audio.currentTime;
    for (const [freq, start, length, loud = 1] of notes) {
      const osc = audio.createOscillator(), gain = audio.createGain();
      osc.type = wave;
      osc.frequency.value = freq;
      gain.gain.setValueAtTime(0, now + start);
      gain.gain.linearRampToValueAtTime(0.22 * prefs.volume * loud, now + start + 0.012);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + start + length);
      osc.connect(gain).connect(audio.destination);
      osc.start(now + start);
      osc.stop(now + start + length + 0.05);
    }
  } catch { /* no sound is never a problem */ }
}

export const sounds = {
  listening: () => play([[660, 0, 0.12], [990, 0.08, 0.2]]),              // rising chime
  thinking: () => play([[520, 0, 0.09, 0.45]]),                            // soft blip
  ask: () => play([[880, 0, 0.14], [660, 0.12, 0.14], [880, 0.24, 0.22]]), // attention
  click: () => play([[1300, 0, 0.035, 0.5]], "triangle"),
  sent: () => play([[740, 0, 0.06, 0.6], [1110, 0.05, 0.1, 0.6]]),
  widget: () => play([[440, 0, 0.1, 0.4], [880, 0.05, 0.14, 0.4]], "triangle"),
};
