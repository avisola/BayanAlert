package com.example.myapplication

import android.Manifest
import android.annotation.SuppressLint
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.RingtoneManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import android.content.pm.PackageManager
import com.example.myapplication.core.AlertPayload
import com.example.myapplication.core.FloodLevel
import com.example.myapplication.ui.EmergencyAlertActivity

object FloodNotifications {
    private const val CHANNEL = "bayanalert_flood_alarm"
    private const val NOTIFICATION_ID = 1
    private val pattern = longArrayOf(0, 500, 200, 500, 200, 500)

    fun createChannel(context: Context) {
        val channel = NotificationChannel(CHANNEL, "Flood warning alarm", NotificationManager.IMPORTANCE_HIGH)
        channel.enableVibration(true)
        channel.vibrationPattern = pattern
        channel.setSound(
            RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM),
            AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_ALARM)
                .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                .build()
        )
        context.getSystemService(NotificationManager::class.java)?.createNotificationChannel(channel)
    }

    fun extras(alert: AlertPayload) = Bundle().apply {
        putString("alert_id", alert.alertId)
        putString("alert_level", alert.floodLevel.code)
        putString("level", alert.waterLevelMeters.toString())
        putString("title", alert.title)
        putString("message", alert.message)
        putString("timestamp", alert.serverTimestampMs.toString())
        putString("ack_deadline_ms", alert.deadlineMs.toString())
        putLong("client_received_ms", alert.receivedAtMs)
    }

    fun readExtras(intent: Intent, atMs: Long): AlertPayload? {
        val bundle = intent.extras ?: return null
        val fields = listOf("alert_id", "alert_level", "level", "water_level", "status",
            "title", "message", "timestamp", "ack_deadline_ms")
        return AlertPayload.fromPush(fields.mapNotNull { key ->
            bundle.getString(key)?.let { key to it }
        }.toMap(), if (intent.component?.className == EmergencyAlertActivity::class.java.name) {
            bundle.getLong("client_received_ms", atMs)
        } else atMs)
    }

    @SuppressLint("MissingPermission")
    fun show(context: Context, alert: AlertPayload) {
        if (Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED) return

        createChannel(context)
        val intent = Intent(context, EmergencyAlertActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP
            data = Uri.Builder().scheme("bayanalert").authority("alert").appendPath(alert.alertId).build()
            putExtras(extras(alert))
        }
        val open = PendingIntent.getActivity(context, 0, intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val ackIntent = Intent(context, NotificationReceiver::class.java).apply {
            action = NotificationReceiver.ACK_ACTION
            data = intent.data
            putExtra("alert_id", alert.alertId)
        }
        val acknowledge = PendingIntent.getBroadcast(context, 0, ackIntent, PendingIntent.FLAG_IMMUTABLE)
        val notification = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(alert.title)
            .setContentText(alert.message)
            .setStyle(NotificationCompat.BigTextStyle().bigText(alert.message))
            .setCategory(NotificationCompat.CATEGORY_ALARM)
            .setPriority(NotificationCompat.PRIORITY_MAX)
            .setContentIntent(open)
            .addAction(R.drawable.ic_notification, "Acknowledge", acknowledge)
            .setAutoCancel(true)
            .setOnlyAlertOnce(true)
        val system = context.getSystemService(NotificationManager::class.java)
        if (alert.floodLevel == FloodLevel.LEVEL_3 && alert.deadlineMs > System.currentTimeMillis() &&
            (Build.VERSION.SDK_INT < 34 || system?.canUseFullScreenIntent() == true)) {
            notification.setFullScreenIntent(open, true)
        }
        NotificationManagerCompat.from(context).notify(alert.alertId, NOTIFICATION_ID, notification.build())
    }

    fun cancel(context: Context, alertId: String) =
        NotificationManagerCompat.from(context).cancel(alertId, NOTIFICATION_ID)
}
