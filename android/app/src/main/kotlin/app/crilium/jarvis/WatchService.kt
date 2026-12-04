package app.crilium.jarvis

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.IBinder
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/**
 * The "always on" part. A foreground service (Android shows its small quiet
 * notification) that keeps the live event stream from JARVIS open and turns
 * replies and questions into real notifications while the app is closed.
 */
class WatchService : Service() {
    @Volatile private var running = false

    companion object {
        const val QUIET = "status"
        const val LOUD = "messages"

        fun start(c: Context) {
            c.startForegroundService(Intent(c, WatchService::class.java))
        }

        fun channels(c: Context) {
            val m = c.getSystemService(NotificationManager::class.java)
            m.createNotificationChannel(NotificationChannel(QUIET, "Connection", NotificationManager.IMPORTANCE_MIN))
            m.createNotificationChannel(NotificationChannel(LOUD, "JARVIS messages", NotificationManager.IMPORTANCE_HIGH))
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        channels(this)
        startForeground(1, Notification.Builder(this, QUIET)
            .setSmallIcon(R.drawable.ic_stat).setContentTitle("JARVIS is connected").build())
        if (!running) {
            running = true
            Thread { loop() }.start()
        }
        return START_STICKY      // Android restarts it if it is ever stopped
    }

    override fun onDestroy() { running = false }

    private class SignedOut : Exception()

    private fun loop() {
        var wait = 2000L
        while (running) {
            val base = Store.address(this)
            val token = Store.token(this)
            if (base.isBlank() || token.isBlank()) { stopSelf(); return }
            try {
                listen(base, token)
                wait = 2000L
            } catch (e: SignedOut) {
                Store.setToken(this, "")
                say(100, "Sign in again", "JARVIS signed you out. Open the app to sign in.", null)
                stopSelf(); return
            } catch (e: Exception) { /* PC asleep or no signal: try again */ }
            try { Thread.sleep(wait) } catch (e: InterruptedException) { return }
            wait = minOf(wait * 2, 60_000L)
        }
    }

    /** Reads the live stream until it drops. */
    private fun listen(base: String, token: String) {
        val after = Store.lastId(this)
        val connection = URL("$base/api/v1/events?after=$after").openConnection() as HttpURLConnection
        connection.setRequestProperty("Authorization", "Bearer $token")
        connection.readTimeout = 45_000          // JARVIS sends a keep-alive every 15 seconds
        if (connection.responseCode == 401) throw SignedOut()
        // First ever start: the old messages aren't news. After that, anything missed is.
        var caughtUp = after > 0
        var id = 0L
        connection.inputStream.bufferedReader().useLines { lines ->
            for (line in lines) {
                if (!running) return@useLines
                when {
                    line.startsWith("id:") -> id = line.substring(3).trim().toLongOrNull() ?: id
                    line.startsWith("data:") -> {
                        val event = try { JSONObject(line.substring(5)) } catch (e: Exception) { continue }
                        if (event.optString("type") == "live") caughtUp = true
                        else if (id > 0) {
                            Store.setLastId(this, id)
                            if (caughtUp) show(event, id)
                        }
                    }
                }
            }
        }
    }

    private fun show(event: JSONObject, id: Long) {
        if (MainActivity.visible) return            // you're looking at it already
        when (event.optString("type")) {
            "reply" -> say(id.toInt(), "JARVIS", event.optString("text"), null)
            "question" -> say(id.toInt(), "JARVIS needs an answer", event.optString("text"),
                if (event.optBoolean("yesno")) event.optString("id") else null)
            "question_done" -> getSystemService(NotificationManager::class.java)
                .cancel(("q" + event.optString("id")).hashCode())
        }
    }

    private fun say(number: Int, title: String, text: String, yesNoId: String?) {
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val n = Notification.Builder(this, LOUD).setSmallIcon(R.drawable.ic_stat)
            .setContentTitle(title).setContentText(text).setStyle(Notification.BigTextStyle().bigText(text))
            .setContentIntent(open).setAutoCancel(true)
        if (yesNoId != null) {
            for ((label, yes) in listOf("Yes" to true, "No" to false)) {
                val intent = Intent(this, AnswerReceiver::class.java)
                    .putExtra("id", yesNoId).putExtra("yes", yes).setAction("answer-$yesNoId-$yes")
                n.addAction(Notification.Action.Builder(null, label, PendingIntent.getBroadcast(
                    this, 0, intent, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)).build())
            }
        }
        val key = if (yesNoId != null) ("q$yesNoId").hashCode() else number
        getSystemService(NotificationManager::class.java).notify(key, n.build())
    }
}
