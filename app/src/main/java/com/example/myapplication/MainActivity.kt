package com.example.myapplication

import android.content.Intent
import android.content.res.ColorStateList
import android.graphics.Color
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.View
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.enableEdgeToEdge
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import com.example.myapplication.core.AckOutcome
import com.example.myapplication.core.AlertManager
import com.example.myapplication.core.AlertPayload
import com.example.myapplication.core.FloodLevel
import com.example.myapplication.core.LabEvents
import com.example.myapplication.core.ServerStatus
import com.example.myapplication.ui.RecentAlertsRenderer
import com.example.myapplication.ui.ServerSettingsBottomSheet
import com.google.android.material.button.MaterialButton
import java.util.Locale
import java.util.Date

class ResidentAlertState : ViewModel() {
    var alert: AlertPayload? = null
    var deadline = 0L
    var resolution: AckOutcome? = null
    var smsTriggered = false
    var inFlight = false
    var demo = false
    var arrival = 0L
    var snapshot: ServerStatus? = null
    var serverReachable: Boolean? = null
}

open class MainActivity : AppCompatActivity(), ServerSettingsBottomSheet.Listener {
    protected open val emergencyScreen = false
    private val manager by lazy { AlertManager.getInstance(this) }
    private val state by lazy { ViewModelProvider(this)[ResidentAlertState::class.java] }
    private val main = Handler(Looper.getMainLooper())
    private var foreground = false
    private var pollGeneration = 0

    private val pushListener: (AlertPayload) -> Unit = { alert ->
        main.post {
            if (foreground && manager.latestPush?.alertId == alert.alertId) showPush(alert)
        }
    }

    private val poll = object : Runnable {
        override fun run() {
            if (!foreground) return
            val generation = pollGeneration
            val url = manager.serverUrl()
            val requested = SystemClock.elapsedRealtime()
            manager.status(url) { status ->
                main.post {
                    if (foreground && generation == pollGeneration && url == manager.serverUrl()) {
                        state.serverReachable = status != null
                        if (status != null && requested >= state.arrival) showStatus(status) else render()
                        main.postDelayed(this, 2000)
                    }
                }
            }
        }
    }

    private val ticker = object : Runnable {
        override fun run() {
            renderAck()
            main.postDelayed(this, 200)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContentView(if (emergencyScreen) R.layout.activity_emergency_alert else R.layout.activity_main)
        val content = findViewById<View>(if (emergencyScreen) R.id.emergencyContent else R.id.dashboardHeader)
        val top = content.paddingTop
        val bottom = content.paddingBottom
        ViewCompat.setOnApplyWindowInsetsListener(content) { view, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars())
            view.setPadding(view.paddingLeft, top + bars.top, view.paddingRight,
                bottom + if (emergencyScreen) bars.bottom else 0)
            if (!emergencyScreen) findViewById<View>(R.id.dashboardScroll).setPadding(0, 0, 0, bars.bottom)
            insets
        }
        FloodNotifications.createChannel(this)
        ackButton().setOnClickListener { acknowledge() }
        rescueButton().setOnClickListener { requestHelp() }
        if (emergencyScreen) {
            findViewById<View>(R.id.tvEmergencyDismiss).setOnClickListener { finish() }
        } else {
            findViewById<View>(R.id.btnOpenSettings).setOnClickListener {
                ServerSettingsBottomSheet().show(supportFragmentManager, "server_settings")
            }
        }
        if (savedInstanceState == null && !handleAlertIntent(intent) && !emergencyScreen &&
            !manager.isSetupCompleted()) {
            startActivity(Intent(this, com.example.myapplication.ui.SetupActivity::class.java))
        }
        render()
    }

    override fun onStart() {
        super.onStart()
        foreground = true
        manager.listeners.add(pushListener)
        manager.latestPush?.let(::showPush)
        main.post(poll)
        main.post(ticker)
    }

    override fun onStop() {
        foreground = false
        pollGeneration++
        manager.listeners.remove(pushListener)
        main.removeCallbacks(poll)
        main.removeCallbacks(ticker)
        super.onStop()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleAlertIntent(intent)
    }

    private fun handleAlertIntent(intent: Intent): Boolean {
        val alert = FloodNotifications.readExtras(intent, System.currentTimeMillis()) ?: return false
        if (!emergencyScreen) {
            // FCM delivers background notification+data extras only when the user opens the tray item.
            if (!manager.acceptPush(alert, "push_opened") && manager.latestPush?.alertId != alert.alertId) {
                return true
            }
        }
        showPush(alert)
        return true
    }

    private fun showPush(alert: AlertPayload) {
        val current = state.alert
        if (current?.alertId == alert.alertId) return
        if (!state.demo && current != null && current.serverTimestampMs > 0 &&
            alert.serverTimestampMs in 1 until current.serverTimestampMs) return
        val remaining = (alert.deadlineMs - System.currentTimeMillis()).coerceIn(0, AlertPayload.ACK_WINDOW_MS)
        setAlert(alert, SystemClock.elapsedRealtime() + remaining)
    }

    private fun setAlert(alert: AlertPayload, deadline: Long, demo: Boolean = false) {
        state.alert = alert
        state.deadline = deadline
        state.resolution = if (demo) null else manager.resolution(alert.alertId)
        state.smsTriggered = false
        state.inFlight = false
        state.demo = demo
        state.arrival = SystemClock.elapsedRealtime()
        render()
    }

    private fun showStatus(status: ServerStatus) {
        state.snapshot = status
        val active = status.activeAlert
        if (active == null || (emergencyScreen && state.alert?.alertId?.let { it != active.alertId } == true)) {
            if (!state.demo && !emergencyScreen) {
                state.alert?.let {
                    manager.clearPush(it.alertId)
                    FloodNotifications.cancel(this, it.alertId)
                }
                state.alert = null
            }
            render()
            return
        }
        if (state.alert?.alertId != active.alertId) {
            val now = System.currentTimeMillis()
            val level = FloodLevel.fromCode(active.status)
            val alert = AlertPayload(active.alertId, level, active.level,
                "BayanAlert: ${level.title}", active.message, 0, now + (active.deadlineElapsedMs -
                    SystemClock.elapsedRealtime()).coerceAtLeast(0), now)
            setAlert(alert, active.deadlineElapsedMs)
            LabEvents.record("poll_alert_received", active.alertId)
            if (!active.acknowledged && !active.smsFallbackFired && state.resolution == null &&
                active.deadlineElapsedMs > SystemClock.elapsedRealtime()) {
                FloodNotifications.show(this, alert)
            }
        }
        state.deadline = active.deadlineElapsedMs
        if (active.acknowledged) state.resolution = AckOutcome.CONFIRMED
        if (active.smsFallbackFired) state.smsTriggered = true
        if (active.acknowledged || active.smsFallbackFired) {
            FloodNotifications.cancel(this, active.alertId)
            manager.clearPush(active.alertId)
        }
        render()
    }

    private fun acknowledge() {
        val alert = state.alert ?: return
        if (state.inFlight || state.smsTriggered || state.resolution in
            setOf(AckOutcome.CONFIRMED, AckOutcome.EXPIRED, AckOutcome.NOT_FOUND)) return
        state.resolution = null
        FloodNotifications.cancel(this, alert.alertId)
        if (state.demo) {
            state.resolution = if (timeRemaining() > 0) AckOutcome.CONFIRMED else AckOutcome.EXPIRED
            LabEvents.record("demo_ack", alert.alertId)
            renderAck()
            return
        }
        state.inFlight = true
        renderAck()
        val id = alert.alertId
        manager.acknowledge(id) { outcome ->
            main.post {
                if (state.alert?.alertId == id) {
                    state.inFlight = false
                    if (state.resolution != AckOutcome.CONFIRMED && !state.smsTriggered) state.resolution = outcome
                    if (!isDestroyed) renderAck()
                }
            }
        }
    }

    private fun timeRemaining() = ((state.deadline - SystemClock.elapsedRealtime() + 999) / 1000).coerceAtLeast(0)

    private fun ackButton() = findViewById<MaterialButton>(
        if (emergencyScreen) R.id.btnEmergencySafe else R.id.btnIamSafe
    )

    private fun rescueButton() = findViewById<MaterialButton>(
        if (emergencyScreen) R.id.btnEmergencyRescue else R.id.btnNeedRescue
    )

    private fun requestHelp() {
        val button = rescueButton()
        if (!button.isEnabled) return
        button.isEnabled = false
        val status = findViewById<TextView>(if (emergencyScreen) R.id.tvEmergencySmsNotice else R.id.tvAckStatus)
        status.visibility = View.VISIBLE
        status.text = "Sending help request for ${manager.getBarangay() ?: "your location"}…"
        manager.requestHelp { _, message ->
            main.post {
                if (isDestroyed) return@post
                button.isEnabled = true
                status.visibility = View.VISIBLE
                status.text = message
                Toast.makeText(this, message, Toast.LENGTH_LONG).show()
            }
        }
    }

    private fun renderAck() {
        val alert = state.alert
        val pending = alert != null && !state.smsTriggered && state.resolution !in
            setOf(AckOutcome.CONFIRMED, AckOutcome.EXPIRED, AckOutcome.NOT_FOUND)
        ackButton().visibility = if (alert != null) View.VISIBLE else View.GONE
        ackButton().isEnabled = pending && !state.inFlight
        ackButton().text = "I AM SAFE / ACKNOWLEDGE"
        val countdown = findViewById<TextView>(if (emergencyScreen) R.id.tvEmergencyCountdown else R.id.tvAckCountdown)
        countdown.visibility = if (pending) View.VISIBLE else View.GONE
        countdown.text = "${timeRemaining()}s remaining"
        val status = findViewById<TextView>(if (emergencyScreen) R.id.tvEmergencySmsNotice else R.id.tvAckStatus)
        status.text = when {
            alert == null -> "Standing by"
            state.inFlight -> "Sending acknowledgement…"
            state.resolution == AckOutcome.CONFIRMED ->
                if (state.demo) "Demo acknowledgement saved on this phone." else "Acknowledged by server. SMS fallback cancelled."
            state.smsTriggered -> "SMS fallback triggered."
            state.resolution == AckOutcome.EXPIRED ->
                if (state.demo) "Demo acknowledgement window expired." else "The server’s ACK window expired. SMS fallback is due or has started."
            state.resolution == AckOutcome.NOT_FOUND -> "This alert is no longer available on the server."
            state.resolution == AckOutcome.UNAUTHORIZED -> "ACK rejected. Check the app’s configured ACK key."
            state.resolution == AckOutcome.FAILED -> "ACK could not be confirmed. Tap to retry."
            state.demo -> "Local test. The acknowledgement stays on this phone."
            timeRemaining() == 0L -> "ACK window elapsed. Waiting for server status."
            else -> "Acknowledge receipt to cancel SMS fallback."
        }
    }

    private fun render() {
        val alert = state.alert
        val snapshot = state.snapshot
        val severity = alert?.floodLevel ?: FloodLevel.fromCode(snapshot?.currentStatus)
        val height = alert?.waterLevelMeters ?: snapshot?.currentLevel ?: 0.25
        val color = Color.parseColor(severity.hexColor)
        fun label(id: Int, value: String) { findViewById<TextView>(id).text = value }
        fun meters() = String.format(Locale.US, "%.2f m", height)
        if (emergencyScreen) {
            label(R.id.tvEmergencyNode, snapshot?.lastNodeId ?: "Flood monitoring node")
            label(R.id.tvAlertReceivedAt, alert?.let {
                "Alert received ${android.text.format.DateFormat.getTimeFormat(this).format(Date(it.receivedAtMs))}"
            }.orEmpty())
            label(R.id.tvEmergencyLevelTitle, severity.title)
            label(R.id.tvEmergencyWaterLevel, meters())
            label(R.id.tvEmergencySubtitle, alert?.message ?: severity.defaultAdvice)
            label(R.id.tvEmergencyUpdatedAt, snapshot?.lastSensorUpdate?.let { "Sensor updated $it" }.orEmpty())
            label(R.id.tvCalloutTitle, severity.calloutTitle)
            label(R.id.tvCalloutBody, severity.calloutBody)
            findViewById<View>(R.id.emergencyAlertRoot).setBackgroundColor(color)
        } else {
            label(R.id.tvLocation, snapshot?.lastNodeId ?: "Pallocan West")
            label(R.id.tvAlertLevelTitle, severity.title)
            label(R.id.tvWaterLevelValue, meters())
            label(R.id.tvAlertMessage, alert?.message ?: severity.defaultAdvice)
            label(R.id.tvLastUpdated, when {
                state.demo -> "Local threshold test"
                state.serverReachable == false -> "Server unreachable"
                snapshot == null -> "Waiting for live status"
                snapshot.mqttConnected -> "Live status • MQTT connected"
                else -> "Live status • HTTP polling"
            })
            findViewById<View>(R.id.layoutAlertBanner).setBackgroundColor(color)
            listOf(R.id.segNormal, R.id.segLevel1, R.id.segLevel2, R.id.segLevel3)
                .forEachIndexed { index, id -> findViewById<View>(id).alpha = if (index == severity.ordinal) 1f else 0.4f }
            RecentAlertsRenderer.render(
                findViewById<LinearLayout>(R.id.layoutRecentAlertsList),
                findViewById<TextView>(R.id.tvRecentAlertsEmpty), snapshot?.history.orEmpty()
            )
        }
        ackButton().backgroundTintList = ColorStateList.valueOf(color)
        renderAck()
    }

    override fun onServerUrlUpdated() {
        state.alert?.let { FloodNotifications.cancel(this, it.alertId) }
        state.alert = null
        state.snapshot = null
        state.serverReachable = null
        state.demo = false
        pollGeneration++
        main.removeCallbacks(poll)
        if (foreground) main.post(poll)
        render()
    }

    override fun onSimulateFloodLevel(height: Double) {
        val level = FloodLevel.fromWaterLevel(height)
        if (!level.isEmergency) {
            state.alert = null
            state.snapshot = null
            state.demo = true
            render()
            return
        }
        val now = System.currentTimeMillis()
        setAlert(AlertPayload("demo_$now", level, height, "BayanAlert demo", level.defaultAdvice,
            now, now + AlertPayload.ACK_WINDOW_MS, now),
            SystemClock.elapsedRealtime() + AlertPayload.ACK_WINDOW_MS, demo = true)
    }
}
