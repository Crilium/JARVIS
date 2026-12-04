package app.crilium.jarvis

import android.content.Context
import android.content.SharedPreferences

/** The few things the app remembers: the PC's address, the sign-in token, and the last message seen. */
object Store {
    private fun prefs(c: Context): SharedPreferences =
        c.applicationContext.getSharedPreferences("jarvis", Context.MODE_PRIVATE)

    fun address(c: Context): String = prefs(c).getString("address", "") ?: ""
    fun setAddress(c: Context, v: String) = prefs(c).edit().putString("address", v.trim().trimEnd('/')).apply()

    fun token(c: Context): String = prefs(c).getString("token", "") ?: ""
    fun setToken(c: Context, v: String) = prefs(c).edit().putString("token", v).apply()

    fun lastId(c: Context): Long = prefs(c).getLong("last_id", 0)
    fun setLastId(c: Context, v: Long) = prefs(c).edit().putLong("last_id", v).apply()
}
