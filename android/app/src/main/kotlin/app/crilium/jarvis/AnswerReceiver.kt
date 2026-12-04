package app.crilium.jarvis

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/** The Yes / No buttons on a question notification: sends the answer to JARVIS. */
class AnswerReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val id = intent.getStringExtra("id") ?: return
        val pending = goAsync()
        val yes = intent.getBooleanExtra("yes", false)
        Thread {
            try {
                val c = URL(Store.address(context) + "/api/v1/answer").openConnection() as HttpURLConnection
                c.requestMethod = "POST"
                c.doOutput = true
                c.setRequestProperty("Authorization", "Bearer " + Store.token(context))
                c.setRequestProperty("Content-Type", "application/json")
                c.outputStream.use { it.write(JSONObject().put("id", id).put("yes", yes).toString().toByteArray()) }
                c.responseCode
            } catch (e: Exception) { /* the question will time out as "no" after 10 minutes */ }
            context.getSystemService(android.app.NotificationManager::class.java)
                .cancel(("q$id").hashCode())
            pending.finish()
        }.start()
    }
}
