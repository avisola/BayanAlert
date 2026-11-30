package com.example.myapplication

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.provider.Telephony
import com.example.myapplication.core.LabEvents

class FloodSmsReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Telephony.Sms.Intents.SMS_RECEIVED_ACTION) return
        val receivedAt = System.currentTimeMillis()
        val body = Telephony.Sms.Intents.getMessagesFromIntent(intent)
            .joinToString("") { it.messageBody.orEmpty() }
        val match = floodMessage.matchEntire(body.trim()) ?: return
        LabEvents.record("sms_received", details = "level=${match.groupValues[1]}", atMs = receivedAt)
    }

    companion object {
        private val floodMessage = Regex("""FLOOD LEVEL ([1-3]): (?:[0-9]+\.[0-9]m, rising|water rising)\. Evacuate\.""")
    }
}
