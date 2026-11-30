package com.example.myapplication.core

/**
 * Data model for incoming BayanAlert flood messages.
 */
data class AlertPayload(
    val alertId: String,
    val floodLevel: FloodLevel,
    val waterLevelMeters: Double,
    val title: String,
    val message: String,
    val serverTimestamp: Long,
    val receivedAtMs: Long = System.currentTimeMillis()
) {
    /**
     * Latency in milliseconds between server FCM dispatch and client receipt.
     * Evaluates Specific Objective 2: "Deliver a push alert within 10 seconds
     * in at least 90% of trials."
     * serverTimestamp is a millisecond epoch from the backend FCM dispatcher.
     */
    val deliveryLatencyMs: Long
        get() = if (serverTimestamp > 1_000_000_000_000L) {
            // Backend sends millisecond epoch — use directly
            (receivedAtMs - serverTimestamp).coerceAtLeast(0)
        } else if (serverTimestamp > 0) {
            // Guard against seconds-epoch accidentally sent by old simulator
            (receivedAtMs - serverTimestamp * 1000).coerceAtLeast(0)
        } else 0

    val isEvacuationNotice: Boolean
        get() = floodLevel == FloodLevel.LEVEL_3
}

/**
 * Data model for resident acknowledgement sent back to the alert server.
 */
data class AcknowledgementPayload(
    val alertId: String,
    val deviceId: String,
    val status: String = "ACKNOWLEDGED_SAFE",
    val timestamp: Long = System.currentTimeMillis()
)

/**
 * Result returned after attempting an acknowledgement transmission.
 */
data class AcknowledgementResult(
    val alertId: String,
    val isSuccess: Boolean,
    val isOfflineLogged: Boolean,
    val message: String,
    val timestamp: Long = System.currentTimeMillis()
)

/**
 * Device metadata for token registration on the backend.
 * phoneNumber is optional but required for SMS fallback targeting —
 * residents should supply it so the 15-second fallback reaches them
 * even when their internet connection is down.
 */
data class DeviceRegistration(
    val token: String,
    val deviceId: String,
    val deviceModel: String,
    val phoneNumber: String? = null,          // e.g. "+639171234567"
    val fullName: String? = null,
    val barangay: String? = null,
    val timestamp: Long = System.currentTimeMillis()
)

/**
 * Historical alert entry shown in the Recent Alerts list.
 */
data class AlertHistoryItem(
    val floodLevel: FloodLevel,
    val waterLevelMeters: Double,
    val summary: String,
    val formattedTime: String,
    val rawTimestamp: String = ""
)

// ---------------------------------------------------------------------------
// Server status models  (returned by GET /api/status polling)
// ---------------------------------------------------------------------------

/**
 * Active alert snapshot returned inside ServerStatus.
 */
data class ActiveAlertStatus(
    val alertId: String,
    val status: String,
    val level: Double,
    val message: String,
    val triggeredAt: String,
    val acknowledged: Boolean,
    val ackTime: String?,
    val smsFallbackFired: Boolean,
    val timerRemaining: Int           // seconds left in the 15-s ACK window
)

/**
 * Full server status snapshot returned by GET /api/status.
 * Used for periodic polling so the app catches missed FCM pushes
 * and can display the live ACK countdown.
 */
data class ServerStatus(
    val currentLevel: Double,
    val lastNodeId: String,
    val lastSensorUpdate: String?,
    val currentStatus: String,
    val activeAlert: ActiveAlertStatus?,
    val deviceCount: Int,
    val smsFallbackCount: Int,
    val mqttConnected: Boolean,
    val history: List<AlertHistoryItem> = emptyList()
)
