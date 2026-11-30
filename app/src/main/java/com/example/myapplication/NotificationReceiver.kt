package com.example.myapplication

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.widget.Toast
import com.example.myapplication.core.AckOutcome
import com.example.myapplication.core.AlertManager

class NotificationReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != ACK_ACTION) return
        val alertId = intent.getStringExtra("alert_id")?.takeIf { it.isNotBlank() } ?: return
        val app = context.applicationContext
        val pending = goAsync()
        AlertManager.getInstance(app).acknowledge(alertId) { outcome ->
            val message = when (outcome) {
                AckOutcome.CONFIRMED -> "Acknowledged by server"
                AckOutcome.EXPIRED -> "The server’s ACK window expired"
                AckOutcome.UNAUTHORIZED -> "ACK rejected. Check the ACK key in Settings."
                AckOutcome.NOT_FOUND -> "This alert is no longer available on the server"
                AckOutcome.FAILED -> "ACK could not be confirmed. Check the server connection."
            }
            Handler(Looper.getMainLooper()).post { Toast.makeText(app, message, Toast.LENGTH_LONG).show() }
            pending.finish()
        }
    }

    companion object {
        const val ACK_ACTION = "com.cs312.lab2.alerts.ACKNOWLEDGE"
    }
}
