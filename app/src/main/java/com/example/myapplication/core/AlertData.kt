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
     * Latency in milliseconds between server dispatch and client app receipt.
     * Evaluates Specific Objective 2 from the proposal:
     * "Deliver a push alert to the resident app within 10 seconds in at least 90% of trials."
     */
    val deliveryLatencyMs: Long
        get() = if (serverTimestamp > 0) (receivedAtMs - serverTimestamp).coerceAtLeast(0) else 0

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
 */
data class DeviceRegistration(
    val token: String,
    val deviceId: String,
    val deviceModel: String,
    val timestamp: Long = System.currentTimeMillis()
)
