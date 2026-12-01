package com.example.myapplication

import com.example.myapplication.core.AlertManager
import com.example.myapplication.core.AlertPayload
import com.example.myapplication.core.LabEvents
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage

class MyFirebaseMessagingService : FirebaseMessagingService() {
    override fun onNewToken(token: String) {
        AlertManager.getInstance(this).register(token) { }
    }

    override fun onMessageReceived(message: RemoteMessage) {
        val receivedAt = System.currentTimeMillis()
        val data = message.data.toMutableMap()
        message.notification?.title?.let { data.putIfAbsent("title", it) }
        message.notification?.body?.let { data.putIfAbsent("message", it) }
        val alert = AlertPayload.fromPush(data, receivedAt)
        if (alert == null) {
            LabEvents.record("push_without_alert_details", atMs = receivedAt)
            return
        }
        if (AlertManager.getInstance(this).acceptPush(alert, "push_received")) {
            FloodNotifications.show(this, alert)
        }
    }
}
