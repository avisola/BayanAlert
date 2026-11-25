package com.example.myapplication.core

/**
 * BayanAlert Flood Severity Levels
 * Derived from Project Proposal Part 4 (Batangas City flood monitoring standards):
 * - Level 1: 0.5 m (Advisory)
 * - Level 2: 1.0 m (Warning / Prepare evacuation)
 * - Level 3: 1.5 m (Critical / Immediate evacuation)
 */
enum class FloodLevel(
    val code: String,
    val minHeightMeters: Double,
    val title: String,
    val defaultAdvice: String,
    val hexColor: String,
    val isEmergency: Boolean
) {
    NORMAL(
        code = "NORMAL",
        minHeightMeters = 0.0,
        title = "NORMAL",
        defaultAdvice = "River water level is within safe limits.",
        hexColor = "#2E7D32", // Green
        isEmergency = false
    ),
    LEVEL_1(
        code = "LEVEL 1",
        minHeightMeters = 0.5,
        title = "LEVEL 1 - ADVISORY",
        defaultAdvice = "Advisory: Rising water detected. Monitor conditions closely.",
        hexColor = "#F57F17", // Amber
        isEmergency = true
    ),
    LEVEL_2(
        code = "LEVEL 2",
        minHeightMeters = 1.0,
        title = "LEVEL 2 - WARNING",
        defaultAdvice = "Warning: Floodwaters rising rapidly. Prepare belongings and evacuation documents.",
        hexColor = "#E65100", // Orange
        isEmergency = true
    ),
    LEVEL_3(
        code = "LEVEL 3",
        minHeightMeters = 1.5,
        title = "LEVEL 3 - CRITICAL EVACUATION",
        defaultAdvice = "CRITICAL: Immediate danger! Move to designated barangay evacuation center immediately.",
        hexColor = "#C62828", // Red
        isEmergency = true
    );

    companion object {
        /**
         * Resolves the flood severity level based on ultrasonic sensor water height in meters.
         */
        fun fromWaterLevel(heightMeters: Double): FloodLevel {
            return when {
                heightMeters >= LEVEL_3.minHeightMeters -> LEVEL_3
                heightMeters >= LEVEL_2.minHeightMeters -> LEVEL_2
                heightMeters >= LEVEL_1.minHeightMeters -> LEVEL_1
                else -> NORMAL
            }
        }

        /**
         * Resolves the level from an incoming FCM string code (e.g. "LEVEL 2", "LEVEL_2", "2").
         */
        fun fromCode(code: String?): FloodLevel {
            if (code == null) return NORMAL
            val normalized = code.uppercase()
            return when {
                normalized.contains("3") -> LEVEL_3
                normalized.contains("2") -> LEVEL_2
                normalized.contains("1") -> LEVEL_1
                else -> NORMAL
            }
        }
    }
}
