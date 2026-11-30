package com.example.myapplication

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.RingtoneManager
import android.os.Build
import android.util.Log
import androidx.core.app.NotificationCompat
import com.example.myapplication.core.AlertManager
import com.example.myapplication.core.AlertPayload
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage

class MyFirebaseMessagingService : FirebaseMessagingService() {

    companion object {
        const val TAG = "BayanAlert_FCM"
        const val ACTION_ALERT_RECEIVED = "com.example.myapplication.ACTION_ALERT_RECEIVED"
    }

    override fun onNewToken(token: String) {
        super.onNewToken(token)
        Log.d(TAG, "New FCM Token generated: $token")
        // Delegate token registration logic to AlertManager
        AlertManager.getInstance(this).registerDeviceToken(token) { success, msg ->
            Log.d(TAG, "Token registration result: $success ($msg)")
        }
    }

    override fun onMessageReceived(remoteMessage: RemoteMessage) {
        super.onMessageReceived(remoteMessage)
        Log.d(TAG, "Incoming FCM message from: ${remoteMessage.from}")

        // 1. Process data payload through AlertManager core logic
        val alertData = if (remoteMessage.data.isNotEmpty()) {
            remoteMessage.data
        } else {
            mapOf(
                "title" to (remoteMessage.notification?.title ?: "Flood Alert"),
                "message" to (remoteMessage.notification?.body ?: "Rising water level detected."),
                "level" to "1.0",
                "alert_level" to "LEVEL 2",
                "alert_id" to System.currentTimeMillis().toString()
            )
        }

        val alert = AlertManager.getInstance(this).processIncomingData(alertData)

        // 2. Broadcast to UI if active
        val broadcastIntent = Intent(ACTION_ALERT_RECEIVED).apply {
            putExtra("title", alert.title)
            putExtra("message", alert.message)
            putExtra("level", alert.waterLevelMeters.toString())
            putExtra("alert_level", alert.floodLevel.code)
            putExtra("alert_id", alert.alertId)
            putExtra("node_id", alertData["node_id"])
            setPackage(packageName)
        }
        sendBroadcast(broadcastIntent)

        // 3. Show high-priority notification with sound & vibration
        showNotification(alert, alertData["node_id"])
    }

    private fun showNotification(alert: AlertPayload, nodeId: String?) {
        val channelId = "bayanalert_high_priority_channel"
        val notificationManager =
            getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager

        val soundUri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION)

        // Create Notification Channel for Android 8.0+
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val audioAttributes = AudioAttributes.Builder()
                .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                .setUsage(AudioAttributes.USAGE_ALARM)
                .build()

            val channel = NotificationChannel(
                channelId,
                "BayanAlert Critical Flood Warnings",
                NotificationManager.IMPORTANCE_HIGH
            ).apply {
                description = "High-priority flood alert warnings for residents"
                enableVibration(true)
                vibrationPattern = longArrayOf(0, 500, 200, 500, 200, 500)
                setSound(soundUri, audioAttributes)
            }
            notificationManager.createNotificationChannel(channel)
        }

        // Open MainActivity when tapped
        val intent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP
            putExtra("title", alert.title)
            putExtra("message", alert.message)
            putExtra("level", alert.waterLevelMeters.toString())
            putExtra("alert_level", alert.floodLevel.code)
            putExtra("alert_id", alert.alertId)
            putExtra("node_id", nodeId)
        }

        val pendingIntent = PendingIntent.getActivity(
            this,
            alert.alertId.hashCode(),
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        val notification = NotificationCompat.Builder(this, channelId)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(alert.title)
            .setContentText(alert.message)
            .setStyle(NotificationCompat.BigTextStyle().bigText(alert.message))
            .setPriority(NotificationCompat.PRIORITY_MAX)
            .setCategory(NotificationCompat.CATEGORY_ALARM)
            .setAutoCancel(true)
            .setSound(soundUri)
            .setVibrate(longArrayOf(0, 500, 200, 500, 200, 500))
            .setContentIntent(pendingIntent)
            .build()

        notificationManager.notify(alert.alertId.hashCode(), notification)
    }
}
