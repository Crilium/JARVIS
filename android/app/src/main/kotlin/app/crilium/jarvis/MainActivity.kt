package app.crilium.jarvis

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import android.webkit.PermissionRequest
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.EditText

/**
 * The window: it simply shows the JARVIS phone web page. The page does the
 * talking and signing in; this app adds what a web page can't do alone, which is
 * staying connected in the background (WatchService) and sending notifications.
 */
class MainActivity : Activity() {
    private lateinit var web: WebView

    companion object {
        /** True while the window is open, so notifications aren't shown on top of it. */
        @Volatile var visible = false
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        web = WebView(this)
        setContentView(web)
        web.settings.javaScriptEnabled = true
        web.settings.domStorageEnabled = true
        web.settings.mediaPlaybackRequiresUserGesture = false
        web.webViewClient = object : WebViewClient() {
            // Stay on the JARVIS page: anything else opens in the normal browser
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                if (request.url.host == Uri.parse(Store.address(this@MainActivity)).host) return false
                startActivity(Intent(Intent.ACTION_VIEW, request.url))
                return true
            }
            override fun onPageFinished(view: WebView, url: String) = rememberSignIn()
        }
        web.webChromeClient = object : WebChromeClient() {
            // The microphone (push-to-talk), only for the JARVIS page itself
            override fun onPermissionRequest(request: PermissionRequest) {
                val mine = request.origin.host == Uri.parse(Store.address(this@MainActivity)).host
                if (mine && checkSelfPermission(Manifest.permission.RECORD_AUDIO) == 0) {
                    request.grant(request.resources)
                } else request.deny()
            }
        }
        askForPermissions()
        if (Store.address(this).isBlank()) askForAddress() else web.loadUrl(Store.address(this))
    }

    private fun askForPermissions() {
        val wanted = mutableListOf(Manifest.permission.RECORD_AUDIO)
        if (Build.VERSION.SDK_INT >= 33) wanted += Manifest.permission.POST_NOTIFICATIONS
        requestPermissions(wanted.toTypedArray(), 1)
    }

    private fun askForAddress() {
        val box = EditText(this).apply { hint = "https://your-pc.your-tailnet.ts.net" }
        AlertDialog.Builder(this)
            .setTitle("Your JARVIS address")
            .setMessage("The https:// address from JARVIS's phone setup (extras/set_phone_app.py).")
            .setView(box)
            .setCancelable(false)
            .setPositiveButton("Connect") { _, _ ->
                val text = box.text.toString().trim()
                if (text.startsWith("https://")) {
                    Store.setAddress(this, text)
                    web.loadUrl(Store.address(this))
                } else askForAddress()
            }
            .show()
    }

    /** Copy the page's sign-in token so the background service can use it too. */
    private fun rememberSignIn() {
        web.evaluateJavascript("localStorage.getItem('jarvis_token')") { raw ->
            val token = if (raw == null || raw == "null") "" else raw.trim('"')
            Store.setToken(this, token)
            if (token.isNotEmpty()) {
                WatchService.start(this)
                keepAwakePrompt()
            }
        }
    }

    /** Ask once to be left out of battery saving, or Android will stop the connection. */
    private fun keepAwakePrompt() {
        val power = getSystemService(POWER_SERVICE) as PowerManager
        if (power.isIgnoringBatteryOptimizations(packageName)) return
        val prefs = getSharedPreferences("jarvis", MODE_PRIVATE)
        if (prefs.getBoolean("asked_battery", false)) return
        prefs.edit().putBoolean("asked_battery", true).apply()
        AlertDialog.Builder(this)
            .setTitle("Stay connected")
            .setMessage("So JARVIS can reach you when the app is closed, allow it to run without battery limits.")
            .setPositiveButton("Allow") { _, _ ->
                startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                    Uri.parse("package:$packageName")))
            }
            .setNegativeButton("Not now", null)
            .show()
    }

    override fun onResume() { super.onResume(); visible = true }
    override fun onPause() { visible = false; rememberSignIn(); super.onPause() }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() { if (web.canGoBack()) web.goBack() else super.onBackPressed() }
}
