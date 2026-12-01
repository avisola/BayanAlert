package com.example.myapplication.core

data class AlertPayload(
    val alertId: String,
    val floodLevel: FloodLevel,
    val waterLevelMeters: Double,
    val title: String,
    val message: String,
    val serverTimestampMs: Long,
    val deadlineMs: Long,
    val receivedAtMs: Long
) {
    companion object {
        const val ACK_WINDOW_MS = 15_000L

        fun fromPush(data: Map<String, String>, receivedAtMs: Long): AlertPayload? {
            val id = data["alert_id"]?.takeIf { it.isNotBlank() && it.length <= 128 } ?: return null
            val height = (data["water_level"] ?: data["level"])?.toDoubleOrNull()
                ?.takeIf { it.isFinite() && it >= 0 } ?: return null
            val code = data["alert_level"] ?: data["status"] ?: data["level"]?.takeIf { "water_level" in data }
            val severity = FloodLevel.fromCode(code).takeIf { it != FloodLevel.NORMAL }
                ?: FloodLevel.fromWaterLevel(height)
            if (!severity.isEmergency) return null
            val sentAt = epochMillis(data["timestamp"])
            val deadline = epochMillis(data["ack_deadline_ms"])
                ?: ((sentAt ?: receivedAtMs).coerceAtMost(receivedAtMs) + ACK_WINDOW_MS)
            return AlertPayload(
                id, severity, height, data["title"] ?: "BayanAlert: ${severity.title}",
                data["message"] ?: severity.defaultAdvice, sentAt ?: 0L, deadline, receivedAtMs
            )
        }

        private fun epochMillis(value: String?): Long? {
            val timestamp = value?.toLongOrNull()?.takeIf { it > 0 } ?: return null
            return if (timestamp < 100_000_000_000L) timestamp * 1000 else timestamp
        }
    }
}

enum class AckOutcome { CONFIRMED, EXPIRED, UNAUTHORIZED, NOT_FOUND, FAILED }

data class ActiveAlertStatus(
    val alertId: String,
    val status: String,
    val level: Double,
    val message: String,
    val acknowledged: Boolean,
    val smsFallbackFired: Boolean,
    val deadlineElapsedMs: Long
)

data class ServerStatus(
    val currentLevel: Double,
    val lastNodeId: String,
    val currentStatus: String,
    val activeAlert: ActiveAlertStatus?,
    val mqttConnected: Boolean,
    val history: List<AlertHistoryItem>,
    val lastSensorUpdate: String?
)

data class AlertHistoryItem(val floodLevel: FloodLevel, val summary: String, val formattedTime: String)
