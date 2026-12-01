# J.A.R.V.I.S.

A voice assistant for Windows.

## Starting him

Double-click **JARVIS** on your Desktop (or find it in the Start menu). His window
opens and he greets you when he's ready. Say "Jarvis" or type in the box.

If the icon isn't there, make it once:

```
.venv\Scripts\python extras\make_shortcuts.py
```

Starting him while he's already open just brings his window back to the front.

## Stopping him

Close the window, or say "Jarvis, power down".

## Settings

The gear button in his window. Or just ask him ("Jarvis, turn curiosity down").
The first time he starts, a short setup asks your name, microphone and how he
should think.

### Fish Speech voice (optional)

A voice cloned from a sample you choose. Needs Fish Speech installed separately and
about 4.5 GB of free graphics memory; otherwise he speaks with Kokoro.

1. In Settings, set `fish_speech_folder` (e.g. `C:\FishSpeech`; on a fast SSD it loads much quicker) and turn on
   `fish_compile` (needs `triton-windows` in Fish Speech's Python; without it Fish
   is too slow).
2. Set `fish_voice_sample` to a clean 10 to 30 second `.wav`, with the exact words
   in a `.txt` file of the same name next to it.
3. Set `voice_engine` to `fish`. Kokoro speaks while Fish loads.

## For developers

- Terminal version, no window: `.venv\Scripts\python main.py`
- Tests: `.venv\Scripts\python -m pytest` (add `--live` for the ones that use real Claude)
- Logs: `logs\jarvis.log` in his data folder
- Safety rules: [SECURITY.md](SECURITY.md)
