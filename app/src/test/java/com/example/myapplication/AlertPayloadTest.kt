package com.example.myapplication

import com.example.myapplication.core.AlertPayload
import com.example.myapplication.core.FloodLevel
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test

class AlertPayloadTest {
    private val received = 1_800_000_008_000L

    @Test fun backendDeadlineSurvivesDelayedDelivery() {
        val alert = AlertPayload.fromPush(mapOf(
            "alert_id" to "alert_test", "alert_level" to "LEVEL 3", "level" to "1.5",
            "timestamp" to "1800000002000", "ack_deadline_ms" to "1800000015000"
        ), received)!!
        assertEquals(FloodLevel.LEVEL_3, alert.floodLevel)
        assertEquals(7000L, alert.deadlineMs - received)
    }

    @Test fun acceptsAlternateFieldNamesWithoutResettingTheWindow() {
        val alert = AlertPayload.fromPush(mapOf(
            "alert_id" to "alert_test", "level" to "2", "water_level" to "1.25",
            "timestamp" to "1800000000"
        ), received)!!
        assertEquals(FloodLevel.LEVEL_2, alert.floodLevel)
        assertEquals(1.25, alert.waterLevelMeters, 0.0)
        assertEquals(7000L, alert.deadlineMs - received)
    }

    @Test fun neverFabricatesAnAcknowledgeableIncident() {
        assertNull(AlertPayload.fromPush(mapOf("level" to "1.5"), received))
        assertNull(AlertPayload.fromPush(mapOf("alert_id" to "bad", "level" to "NaN"), received))
        assertNull(AlertPayload.fromPush(mapOf("alert_id" to "normal", "level" to "0.49"), received))
        assertNotNull(AlertPayload.fromPush(mapOf("alert_id" to "first", "level" to "0.5"), received))
    }
}
