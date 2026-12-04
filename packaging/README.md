# Packaging JARVIS as a downloadable app

## What this gives you today

A tagged release (`v0.3.0`) builds a per-user Windows installer, `JARVIS-Setup-<version>.exe`:

1. `packaging/build_release.py` copies only the app's tracked files into `packaging/dist/JARVIS-<version>/` (no tests, no private data, no engines) and checks the tag matches `jarvis/__init__.py`.
2. `packaging/jarvis.iss` (Inno Setup) installs that folder to `%LOCALAPPDATA%\Programs\JARVIS`. It needs no admin rights, so JARVIS can download engines there and the in-app updater (`jarvis/updater.py`) can replace his code.
3. After copying, the installer runs `install.ps1 -Yes -NoShortcuts`: Python 3.12 (via winget if missing), `.venv`, packages, Kokoro voice, speaker model, Claude Code. It then makes the Desktop and Start menu icons itself.
4. `.github/workflows/release.yml` does all of this on a Windows runner when a `v*` tag is pushed, and attaches the `.exe` to the GitHub release.

Uninstalling removes the code and engines. It asks before deleting `~\.jarvis` (memories, settings).

To try it: run `python packaging\build_release.py`, then `iscc /DAppVersion=0.2.0 packaging\jarvis.iss` on a Windows PC with Inno Setup 6 (not tested yet, since it was written without Windows access).

## Why not PyInstaller / a single frozen exe

JARVIS relies on a real folder: Kokoro and Whisper run under their own interpreter, `agent.py` launches `google_mcp.py` by file path, and the updater copies source files. Freezing would break each of these. Wrapping the existing layout keeps the updater and all paths working.

## Next steps, in order

1. **Try the installer on a clean Windows 11 VM** (no Python, no Claude Code). Fix whatever the first run shows; expect `install.ps1` output to need a visible progress window rather than `runhidden`.
2. **Bundle Python.** Today a missing Python 3.12 depends on winget. Ship the python.org 3.12 installer inside the setup and run it per-user and silently, so the install works offline for that step.
3. **First-run engine downloads in the app.** The 350 MB voice model is fetched by the installer script. Move it into the setup wizard (`app/ui`) with a progress bar, so the installer itself is small and fast.
4. **Code signing.** An unsigned `.exe` triggers SmartScreen. Get a certificate (Azure Trusted Signing is the cheapest route) and enable `SignTool` in `jarvis.iss` and a signing step in the workflow.
5. **Updater and installer together.** Updates keep using the release's source zip (no re-download of engines). Decide when a release needs a full reinstall (new Python version, new engine) and have the updater say so.
6. **Pre-release channel / checksums.** Publish a SHA-256 next to the `.exe`; add a `-beta` tag convention (the updater already ignores pre-releases).
7. **Other platforms** are out of scope: JARVIS depends on pywin32, winrt and uiautomation.
