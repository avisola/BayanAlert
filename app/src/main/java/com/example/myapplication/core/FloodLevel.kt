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
    val shortLabel: String,
    val badgeLabel: String,
    val defaultAdvice: String,
    val calloutTitle: String,
    val calloutBody: String,
    val hexColor: String,
    val isEmergency: Boolean
) {
    NORMAL(
        code = "NORMAL",
        minHeightMeters = 0.0,
        title = "Normal",
        shortLabel = "Normal",
        badgeLabel = "NORMAL",
        defaultAdvice = "Water level is within safe limits",
        calloutTitle = "Within safe limits",
        calloutBody = "Water level has returned to normal. Continue monitoring local updates.",
        hexColor = "#52A634",
        isEmergency = false
    ),
    LEVEL_1(
        code = "LEVEL 1",
        minHeightMeters = 0.5,
        title = "LEVEL 1",
        shortLabel = "Lvl 1",
        badgeLabel = "LVL 1",
        defaultAdvice = "Water level rising",
        calloutTitle = "Monitor flood conditions",
        calloutBody = "Rising water detected in your area. Keep emergency kits and valuables ready.",
        hexColor = "#F58216",
        isEmergency = true
    ),
    LEVEL_2(
        code = "LEVEL 2",
        minHeightMeters = 1.0,
        title = "LEVEL 2",
        shortLabel = "Lvl 2",
        badgeLabel = "LVL 2",
        defaultAdvice = "Water level rising",
        calloutTitle = "Prepare to evacuate",
        calloutBody = "Move family members, documents and valuables to higher ground now.",
        hexColor = "#DC4E07",
        isEmergency = true
    ),
    LEVEL_3(
        code = "LEVEL 3",
        minHeightMeters = 1.5,
        title = "LEVEL 3",
        shortLabel = "Lvl 3",
        badgeLabel = "LVL 3",
        defaultAdvice = "Critical flood level reached",
        calloutTitle = "Evacuate immediately",
        calloutBody = "Immediate danger! Proceed to your designated barangay evacuation center now.",
        hexColor = "#C42424",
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
            val normalized = code.trim().uppercase().replace('_', ' ')
            return when {
                normalized in setOf("3", "LEVEL 3", "LVL 3") -> LEVEL_3
                normalized in setOf("2", "LEVEL 2", "LVL 2") -> LEVEL_2
                normalized in setOf("1", "LEVEL 1", "LVL 1") -> LEVEL_1
                else -> NORMAL
            }
        }
    }
}
