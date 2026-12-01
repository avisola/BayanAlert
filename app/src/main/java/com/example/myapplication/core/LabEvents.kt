package com.example.myapplication.core

import android.util.Log

object LabEvents {
    fun record(event: String, alertId: String? = null, details: String = "", atMs: Long = System.currentTimeMillis()) {
        val id = alertId?.replace(Regex("[^A-Za-z0-9_-]"), "_") ?: "-"
        Log.i("BayanAlertLab", "event=$event epoch_ms=$atMs alert_id=$id $details".trimEnd())
    }
}
