# JARVIS for Android

A small app that wraps the phone web page (`mobile/ui`) and adds two things a web page can't do alone:

- **Always on.** `WatchService` is a foreground service that keeps JARVIS's live event stream (`/api/v1/events`) open, even with the app closed. `BootReceiver` starts it again after a restart or an app update. The app asks once to be exempt from battery saving, because Android otherwise stops background connections.
- **Notifications.** Replies arrive as notifications. Approval questions arrive with **Yes / No** buttons that answer straight from the notification (`AnswerReceiver`). Nothing is shown while the app window is open.

No server changes were needed: it uses the existing API in `docs/PHONE_API.md`.

## How it works

1. First start: tap **Scan QR** and point the camera at the code `extras/set_phone_app.py` shows (or type the `https://<pc>.<tailnet>.ts.net` address). Scanning uses Google's built-in scanner, so it needs Google Play services.
2. The page loads and you sign in on the page as usual. The app copies the page's sign-in token so the service can use it (stored in the app's private storage).
3. If the token stops working (30 days, or you revoked it), the service stops and a notification asks you to sign in again.

To point the app at a different PC later, use the three-dot menu at the top, **Change address / scan QR**.

## Build

Needs the Android SDK, or just let GitHub do it: `.github/workflows/android.yml` builds a debug APK on every change under `android/` and attaches it to the run.

```bash
gradle -p android assembleDebug
```

## Signing and releasing

A signed app can update over the previous one; the test builds can't promise that. Do this once:

1. **Make a key** (on your PC, needs Java; keep the file and passwords safe, and **back them up**: if you lose the key, everyone has to uninstall before updating):
   ```bash
   keytool -genkeypair -v -keystore jarvis-release.jks -alias jarvis -keyalg RSA -keysize 4096 -validity 10000
   ```
2. **Give GitHub the key** as four repository secrets (Settings, Secrets and variables, Actions):
   - `ANDROID_KEYSTORE_BASE64`: the file, as text. In PowerShell: `[Convert]::ToBase64String([IO.File]::ReadAllBytes("jarvis-release.jks")) | Set-Clipboard`
   - `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS` (`jarvis` above), `ANDROID_KEY_PASSWORD`
3. **Release:** raise `versionCode` and `versionName` in `android/app/build.gradle.kts`, merge, then push a tag that matches, e.g. `android-v0.1.1`. `.github/workflows/android-release.yml` builds the signed `.apk` and attaches it (plus a checksum) to a GitHub pre-release.

The release is a *pre-release* on purpose: JARVIS's own updater looks at the latest normal release, and an Android one would confuse it. Never commit the `.jks` file (it's in `.gitignore`).

## Status: not yet compiled or run

Written without an Android SDK, so the first CI build may need small fixes. After it builds, test on a real phone: sign-in, a reply while the app is closed, the Yes/No buttons, and a reboot.

## Next steps

1. Get the CI build green, then test on a phone.
2. Sign release builds with a real key (debug builds can't update each other across machines) and attach the APK to releases.
3. Android 15 limits some background services. This one uses the `specialUse` type, which suits sideloading but would need a justification for Google Play.
4. Optional later: real push through Firebase so notifications work even if Android kills the service (needs a Google account and a small server-side sender).
