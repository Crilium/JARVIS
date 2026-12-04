package app.crilium.jarvis

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/** Starts the background connection again after the phone restarts or the app is updated. */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (Store.token(context).isNotEmpty()) WatchService.start(context)
    }
}
