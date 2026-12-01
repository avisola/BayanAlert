package com.example.myapplication.core

import android.os.SystemClock
import com.example.myapplication.BuildConfig
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URI
import kotlin.concurrent.thread

class AlertApiClient {
    companion object {
        fun normalizeUrl(value: String): String? {
            val input = value.trim()
            val candidate = if ("://" in input) input else "http://$input"
            val uri = runCatching { URI(candidate) }.getOrNull() ?: return null
            return candidate.trimEnd('/').takeIf {
                uri.scheme in setOf("http", "https") && uri.host != null &&
                    uri.userInfo == null && uri.query == null && uri.fragment == null &&
                    uri.port in -1..65535 && uri.port != 0
            }
        }
    }

    private fun request(
        baseUrl: String,
        path: String,
        body: JSONObject? = null,
        key: String? = null,
        onSent: () -> Unit = {}
    ): Pair<Int, JSONObject> {
        val connection = URI(baseUrl + path).toURL().openConnection() as HttpURLConnection
        try {
            connection.connectTimeout = 3000
            connection.readTimeout = 3000
            connection.instanceFollowRedirects = false
            if (body != null) {
                connection.requestMethod = "POST"
                connection.doOutput = true
                connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                key?.let { connection.setRequestProperty("X-API-Key", it) }
                onSent()
                connection.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
            }
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val raw = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }
            return code to (runCatching { JSONObject(raw.orEmpty()) }.getOrNull() ?: JSONObject())
        } finally {
            connection.disconnect()
        }
    }

    fun acknowledge(baseUrl: String, alertId: String, deviceId: String, result: (AckOutcome) -> Unit) {
        thread {
            val body = JSONObject()
                .put("alert_id", alertId)
                .put("device_id", deviceId)
                .put("timestamp", System.currentTimeMillis())
            val outcome = runCatching {
                val (code, json) = request(baseUrl, "/api/ack", body, BuildConfig.BAYAN_ACK_API_KEY) {
                    LabEvents.record("ack_sent", alertId)
                }
                when (code) {
                    200 -> if (json.optString("status") in setOf("ack_confirmed", "already_acknowledged")) {
                        AckOutcome.CONFIRMED
                    } else AckOutcome.FAILED
                    401 -> AckOutcome.UNAUTHORIZED
                    404 -> AckOutcome.NOT_FOUND
                    409 -> AckOutcome.EXPIRED
                    else -> AckOutcome.FAILED
                }
            }.getOrDefault(AckOutcome.FAILED)
            LabEvents.record("ack_result", alertId, "outcome=${outcome.name}")
            result(outcome)
        }
    }

    fun register(baseUrl: String, deviceId: String, token: String, phone: String?, result: (String) -> Unit) {
        thread {
            val body = JSONObject().put("device_id", deviceId).put("token", token)
            phone?.let { body.put("phone_number", it) }
            val message = runCatching {
                val (code, json) = request(baseUrl, "/api/register_token", body)
                when {
                    code == 200 && json.optString("status") == "registered" ->
                        if (phone != null && json.optString("sms_fallback") == "enabled") {
                            "Token registered. SMS phone saved."
                        } else "Token registered. No SMS phone number sent."
                    code == 400 -> "Registration rejected. Check the phone number and try again."
                    else -> "Registration failed (HTTP $code)."
                }
            }.getOrDefault("Could not reach the server. Try registering again.")
            result(message)
        }
    }

    fun requestHelp(
        baseUrl: String,
        deviceId: String,
        fullName: String,
        barangay: String,
        phone: String?,
        result: (Boolean, String) -> Unit
    ) {
        thread {
            val body = JSONObject()
                .put("device_id", deviceId)
                .put("full_name", fullName)
                .put("barangay", barangay)
                .put("timestamp", System.currentTimeMillis())
            phone?.let { body.put("phone_number", it) }
            val outcome = runCatching {
                val (code, json) = request(baseUrl, "/api/help", body)
                when (code) {
                    200 -> true to (json.optString("message").takeIf { it.isNotBlank() }
                        ?: "Help request sent for $barangay.")
                    404 -> false to "Help endpoint not available on server (HTTP 404)."
                    else -> false to "Help request failed (HTTP $code)."
                }
            }.getOrElse { false to "Could not reach the server to send help request." }
            result(outcome.first, outcome.second)
        }
    }

    fun fetchStatus(baseUrl: String, result: (ServerStatus?) -> Unit) {
        thread {
            val status = runCatching {
                val (code, json) = request(baseUrl, "/api/status")
                if (code != 200 || !json.has("current_level")) return@runCatching null
                val alert = json.optJSONObject("active_alert")?.let {
                    ActiveAlertStatus(
                        alertId = it.getString("alert_id"),
                        status = it.getString("status"),
                        level = it.getDouble("level"),
                        message = it.getString("message"),
                        acknowledged = it.optBoolean("acknowledged"),
                        smsFallbackFired = it.optBoolean("sms_fallback_fired"),
                        deadlineElapsedMs = SystemClock.elapsedRealtime() +
                            it.optInt("timer_remaining").coerceAtLeast(0) * 1000L
                    )
                }
                val history = json.optJSONArray("history")
                val recent = if (history == null) emptyList() else
                    (history.length() - 1 downTo 0).mapNotNull { index ->
                        val item = history.optJSONObject(index) ?: return@mapNotNull null
                        val level = FloodLevel.fromCode(item.optString("status"))
                        if (!level.isEmergency) return@mapNotNull null
                        AlertHistoryItem(level, "${item.optDouble("level")} m", item.optString("timestamp"))
                    }.take(5)
                ServerStatus(
                    json.getDouble("current_level"),
                    json.optString("last_node_id", "unknown"),
                    json.optString("current_status", "NORMAL"),
                    alert,
                    json.optBoolean("mqtt_connected"),
                    recent,
                    if (json.isNull("last_sensor_update")) null else json.optString("last_sensor_update")
                )
            }.getOrNull()
            result(status)
        }
    }
}
