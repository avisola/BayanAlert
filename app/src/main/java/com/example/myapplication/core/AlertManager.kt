package com.example.myapplication.core

import android.content.Context
import android.os.Build
import android.provider.Settings
import com.example.myapplication.BuildConfig
import com.example.myapplication.FloodNotifications
import com.google.firebase.FirebaseApp
import com.google.firebase.messaging.FirebaseMessaging
import java.util.UUID
import java.util.concurrent.CopyOnWriteArraySet

class AlertManager private constructor(private val context: Context) {
    companion object {
        const val DEFAULT_SERVER_URL = "http://10.0.2.2:5000"
        @Volatile private var instance: AlertManager? = null

        fun getInstance(context: Context): AlertManager = instance ?: synchronized(this) {
            instance ?: AlertManager(context.applicationContext).also { instance = it }
        }
    }

    private val prefs = context.getSharedPreferences("BayanAlertPrefs", Context.MODE_PRIVATE)
    private val api = AlertApiClient()
    val listeners = CopyOnWriteArraySet<(AlertPayload) -> Unit>()

    @Volatile var latestPush: AlertPayload? = null
        private set

    @Suppress("HardwareIds")
    private val deviceId by lazy {
        prefs.getString("device_id", null) ?: run {
            val ssaid = Settings.Secure.getString(context.contentResolver, Settings.Secure.ANDROID_ID)
                ?: UUID.randomUUID().toString()
            "${Build.MANUFACTURER.lowercase().replace(" ", "_").take(10)}_$ssaid".also {
                prefs.edit().putString("device_id", it).apply()
            }
        }
    }

    fun serverUrl(): String = prefs.getString("server_url", DEFAULT_SERVER_URL)
        ?.let { AlertApiClient.normalizeUrl(it) } ?: DEFAULT_SERVER_URL
    @Synchronized
    fun setServerUrl(url: String) {
        if (url != serverUrl()) {
            latestPush = null
            resolutions.clear()
            prefs.edit().putString("server_url", url)
                .remove("last_alert_id").remove("last_push_sent_ms").remove("ack_api_key").apply()
        }
    }

    fun phone(): String? = prefs.getString("phone_number", null)?.takeIf { it.isNotBlank() }
    fun setPhone(phone: String) { prefs.edit().putString("phone_number", phone).apply() }

    fun isSetupCompleted() = prefs.getBoolean("setup_completed", false)
    fun getFullName() = prefs.getString("full_name", null)
    fun getBarangay() = prefs.getString("barangay", null)

    fun saveResidentProfile(name: String, barangay: String, phone: String) {
        prefs.edit().putString("full_name", name).putString("barangay", barangay)
            .putString("phone_number", phone).putBoolean("setup_completed", true).apply()
    }

    fun fetchToken(result: (String?) -> Unit) {
        if (FirebaseApp.getApps(context).none { it.name == FirebaseApp.DEFAULT_APP_NAME }) {
            result(null)
            return
        }
        FirebaseMessaging.getInstance().token.addOnCompleteListener {
            result(if (it.isSuccessful) it.result else null)
        }
    }

    fun register(token: String, result: (String) -> Unit) = api.register(serverUrl(), deviceId, token, phone(), result)
    fun status(url: String, result: (ServerStatus?) -> Unit) = api.fetchStatus(url, result)
    private val resolutions = LinkedHashMap<String, AckOutcome>()

    @Synchronized fun resolution(id: String) = resolutions[id]

    fun setAckKey(value: String) {
        prefs.edit().putString("ack_api_key", value).apply()
    }

    fun acknowledge(id: String, result: (AckOutcome) -> Unit) {
        FloodNotifications.cancel(context, id)
        api.acknowledge(serverUrl(), id, deviceId, prefs.getString("ack_api_key", null)
            ?: BuildConfig.BAYAN_ACK_API_KEY) { outcome ->
            if (outcome in setOf(AckOutcome.CONFIRMED, AckOutcome.EXPIRED, AckOutcome.NOT_FOUND)) {
                synchronized(this) {
                    resolutions[id] = outcome
                    if (resolutions.size > 32) resolutions.remove(resolutions.keys.first())
                }
            }
            result(outcome)
        }
    }

    @Synchronized
    fun acceptPush(alert: AlertPayload, event: String): Boolean {
        if (prefs.getString("last_alert_id", null) == alert.alertId) return false
        val lastSent = prefs.getLong("last_push_sent_ms", 0L)
        if (alert.serverTimestampMs in 1 until lastSent || resolutions.containsKey(alert.alertId)) return false
        latestPush = alert
        prefs.edit().putString("last_alert_id", alert.alertId)
            .putLong("last_push_sent_ms", maxOf(lastSent, alert.serverTimestampMs)).apply()
        LabEvents.record(event, alert.alertId, "server_sent_ms=${alert.serverTimestampMs}", alert.receivedAtMs)
        listeners.forEach { it(alert) }
        return true
    }

    fun clearPush(alertId: String) {
        synchronized(this) {
            if (latestPush?.alertId == alertId) latestPush = null
        }
    }
}
