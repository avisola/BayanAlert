package com.example.myapplication

import android.Manifest
import android.annotation.SuppressLint
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.graphics.Color
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.enableEdgeToEdge
import androidx.appcompat.app.AppCompatActivity
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import com.example.myapplication.core.AlertManager
import com.example.myapplication.core.AlertPayload
import com.example.myapplication.core.FloodLevel
import com.example.myapplication.core.ServerStatus
import com.google.firebase.messaging.FirebaseMessaging
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class MainActivity : AppCompatActivity() {

    companion object {
        const val TAG = "BayanAlert_Main"
        const val PERMISSION_REQUEST_POST_NOTIFICATIONS = 101

        /** How often to poll GET /api/status (milliseconds). */
        const val POLL_INTERVAL_MS = 3000L
    }

    // -----------------------------------------------------------------------
    // Views
    // -----------------------------------------------------------------------
    private lateinit var layoutAlertBanner: LinearLayout
    private lateinit var tvAlertLevelTitle: TextView
    private lateinit var tvWaterLevelValue: TextView
    private lateinit var tvAlertMessage: TextView
    private lateinit var tvLastUpdated: TextView
    private lateinit var tvLocation: TextView
    private lateinit var tvServerConnStatus: TextView
    private lateinit var tvAckCountdown: TextView
    private lateinit var btnAcknowledge: Button
    private lateinit var tvAckStatus: TextView
    private lateinit var etServerUrl: EditText
    private lateinit var etPhoneNumber: EditText
    private lateinit var btnSaveServer: Button
    private lateinit var btnRegisterToken: Button
    private lateinit var tvFcmTokenStatus: TextView

    // Simulation buttons
    private lateinit var btnSimNormal: Button
    private lateinit var btnSimLevel1: Button
    private lateinit var btnSimLevel2: Button
    private lateinit var btnSimLevel3: Button

    // -----------------------------------------------------------------------
    // State
    // -----------------------------------------------------------------------
    private var currentAlertId: String? = null
    private var currentFcmToken: String? = null
    private val mainHandler = Handler(Looper.getMainLooper())

    private val alertManager by lazy { AlertManager.getInstance(this) }

    /** Periodic polling runnable — calls GET /api/status every POLL_INTERVAL_MS. */
    private val pollRunnable = object : Runnable {
        override fun run() {
            pollServerStatus()
            mainHandler.postDelayed(this, POLL_INTERVAL_MS)
        }
    }

    // -----------------------------------------------------------------------
    // Alert listener (for in-process FCM data delivered while app is open)
    // -----------------------------------------------------------------------
    private val alertListener: (AlertPayload) -> Unit = { alert ->
        mainHandler.post {
            updateFloodUi(alert.waterLevelMeters, alert.floodLevel.code, alert.message)
            currentAlertId = alert.alertId
        }
    }

    private val alertReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            intent?.let { handleAlertIntent(it) }
        }
    }

    // -----------------------------------------------------------------------
    // Lifecycle
    // -----------------------------------------------------------------------

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContentView(R.layout.activity_main)

        ViewCompat.setOnApplyWindowInsetsListener(findViewById(R.id.main)) { v, insets ->
            val systemBars = insets.getInsets(WindowInsetsCompat.Type.systemBars())
            v.setPadding(systemBars.left, systemBars.top, systemBars.right, systemBars.bottom)
            insets
        }

        initViews()
        requestNotificationPermission()
        loadPreferences()
        setupListeners()
        fetchFcmToken()

        // Handle intent if opened from a notification tap
        intent?.let { handleAlertIntent(it) }
    }

    @SuppressLint("UnspecifiedRegisterReceiverFlag")
    override fun onStart() {
        super.onStart()
        alertManager.addAlertListener(alertListener)

        val filter = IntentFilter(MyFirebaseMessagingService.ACTION_ALERT_RECEIVED)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            registerReceiver(alertReceiver, filter, Context.RECEIVER_NOT_EXPORTED)
        } else {
            registerReceiver(alertReceiver, filter)
        }

        // Start periodic polling so we catch missed FCM pushes + drive countdown
        mainHandler.post(pollRunnable)
    }

    override fun onStop() {
        super.onStop()
        alertManager.removeAlertListener(alertListener)
        mainHandler.removeCallbacks(pollRunnable)
        try {
            unregisterReceiver(alertReceiver)
        } catch (_: Exception) {}
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleAlertIntent(intent)
    }

    // -----------------------------------------------------------------------
    // View init & preferences
    // -----------------------------------------------------------------------

    private fun initViews() {
        layoutAlertBanner   = findViewById(R.id.layoutAlertBanner)
        tvAlertLevelTitle   = findViewById(R.id.tvAlertLevelTitle)
        tvWaterLevelValue   = findViewById(R.id.tvWaterLevelValue)
        tvAlertMessage      = findViewById(R.id.tvAlertMessage)
        tvLastUpdated       = findViewById(R.id.tvLastUpdated)
        tvLocation          = findViewById(R.id.tvLocation)
        tvServerConnStatus  = findViewById(R.id.tvServerConnStatus)
        tvAckCountdown      = findViewById(R.id.tvAckCountdown)
        btnAcknowledge      = findViewById(R.id.btnAcknowledge)
        tvAckStatus         = findViewById(R.id.tvAckStatus)
        etServerUrl         = findViewById(R.id.etServerUrl)
        etPhoneNumber       = findViewById(R.id.etPhoneNumber)
        btnSaveServer       = findViewById(R.id.btnSaveServer)
        btnRegisterToken    = findViewById(R.id.btnRegisterToken)
        tvFcmTokenStatus    = findViewById(R.id.tvFcmTokenStatus)

        btnSimNormal  = findViewById(R.id.btnSimNormal)
        btnSimLevel1  = findViewById(R.id.btnSimLevel1)
        btnSimLevel2  = findViewById(R.id.btnSimLevel2)
        btnSimLevel3  = findViewById(R.id.btnSimLevel3)
    }

    private fun loadPreferences() {
        etServerUrl.setText(alertManager.getServerUrl())
        // Restore saved phone number
        alertManager.getStoredPhoneNumber()?.let { etPhoneNumber.setText(it) }
    }

    private fun saveServerUrl(): String {
        var url = etServerUrl.text.toString().trim()
        if (url.endsWith("/")) url = url.substring(0, url.length - 1)
        alertManager.setServerUrl(url)
        return url
    }

    private fun savePhoneNumber(): String? {
        val number = etPhoneNumber.text.toString().trim()
        return if (number.isNotBlank()) {
            alertManager.savePhoneNumber(number)
            number
        } else null
    }

    // -----------------------------------------------------------------------
    // Listeners
    // -----------------------------------------------------------------------

    private fun setupListeners() {
        // Ping Alert Server
        btnSaveServer.setOnClickListener {
            saveServerUrl()
            savePhoneNumber()
            tvAckStatus.text = "Pinging alert server…"
            alertManager.pingServer { success, msg ->
                mainHandler.post {
                    if (success) {
                        Toast.makeText(this, "Alert Server Online!", Toast.LENGTH_SHORT).show()
                        tvAckStatus.text = "Server Online — $msg"
                        tvAckStatus.setTextColor(Color.parseColor("#2E7D32"))
                    } else {
                        Toast.makeText(this, "Server unreachable: $msg", Toast.LENGTH_SHORT).show()
                        tvAckStatus.text = "Unreachable ($msg)"
                        tvAckStatus.setTextColor(Color.parseColor("#C62828"))
                    }
                }
            }
        }

        // Register / Resync Token (includes phone number)
        btnRegisterToken.setOnClickListener {
            val token = currentFcmToken
            val phone = savePhoneNumber()
            if (token != null) {
                alertManager.registerDeviceToken(token, phone) { success, msg ->
                    mainHandler.post {
                        tvFcmTokenStatus.text = if (success)
                            "Token: Synced ✓  SMS: ${phone ?: "not set"}"
                        else
                            "Token: Offline mode ($msg)"
                    }
                }
            } else {
                fetchFcmToken()
            }
        }

        // Acknowledge Alert Button
        btnAcknowledge.setOnClickListener {
            val alertId = currentAlertId ?: System.currentTimeMillis().toString()
            tvAckStatus.text = "Transmitting ACK…"
            alertManager.acknowledgeAlert(alertId) { result ->
                mainHandler.post {
                    val timeStr = SimpleDateFormat("h:mm:ss a", Locale.getDefault()).format(Date())
                    if (result.isSuccess) {
                        Toast.makeText(this, "ACK Confirmed by Server!", Toast.LENGTH_SHORT).show()
                        tvAckStatus.text = "ACK Confirmed at $timeStr (SMS fallback cancelled)"
                        tvAckStatus.setTextColor(Color.parseColor("#2E7D32"))
                        tvAckCountdown.visibility = View.GONE
                    } else {
                        Toast.makeText(this, "Offline ACK logged at $timeStr", Toast.LENGTH_SHORT).show()
                        tvAckStatus.text = "Locally Acknowledged at $timeStr (Offline)"
                        tvAckStatus.setTextColor(Color.parseColor("#2E7D32"))
                    }
                }
            }
        }

        // Demo Simulation Buttons
        btnSimNormal.setOnClickListener {
            val alert = alertManager.processIncomingData(mapOf("level" to "0.25", "alert_level" to "NORMAL"))
            updateFloodUi(alert.waterLevelMeters, alert.floodLevel.code, alert.message)
        }
        btnSimLevel1.setOnClickListener {
            val alert = alertManager.processIncomingData(mapOf("level" to "0.65", "alert_level" to "LEVEL 1"))
            updateFloodUi(alert.waterLevelMeters, alert.floodLevel.code, alert.message)
        }
        btnSimLevel2.setOnClickListener {
            val alert = alertManager.processIncomingData(mapOf("level" to "1.20", "alert_level" to "LEVEL 2"))
            updateFloodUi(alert.waterLevelMeters, alert.floodLevel.code, alert.message)
        }
        btnSimLevel3.setOnClickListener {
            val alert = alertManager.processIncomingData(mapOf("level" to "1.85", "alert_level" to "LEVEL 3"))
            updateFloodUi(alert.waterLevelMeters, alert.floodLevel.code, alert.message)
        }
    }

    // -----------------------------------------------------------------------
    // Notification permission
    // -----------------------------------------------------------------------

    private fun requestNotificationPermission() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED
            ) {
                ActivityCompat.requestPermissions(
                    this,
                    arrayOf(Manifest.permission.POST_NOTIFICATIONS),
                    PERMISSION_REQUEST_POST_NOTIFICATIONS
                )
            }
        }
    }

    // -----------------------------------------------------------------------
    // FCM token
    // -----------------------------------------------------------------------

    private fun fetchFcmToken() {
        try {
            FirebaseMessaging.getInstance().token.addOnCompleteListener { task ->
                if (task.isSuccessful) {
                    val token = task.result
                    currentFcmToken = token
                    Log.d(TAG, "FCM Token: $token")
                    tvFcmTokenStatus.text = "FCM Token: …${token.takeLast(12)} (Ready)"

                    val phone = alertManager.getStoredPhoneNumber()
                    alertManager.registerDeviceToken(token, phone) { success, _ ->
                        mainHandler.post {
                            if (success) {
                                tvFcmTokenStatus.text = "Token: Synced ✓  SMS: ${phone ?: "not set"}"
                            }
                        }
                    }
                } else {
                    Log.e(TAG, "Failed to get FCM token", task.exception)
                    tvFcmTokenStatus.text = "FCM Token: Offline / Simulated mode"
                }
            }
        } catch (e: Exception) {
            Log.w(TAG, "Firebase not configured (google-services.json missing); using offline/polling mode", e)
            tvFcmTokenStatus.text = "FCM Token: Offline / Simulated mode"
        }
    }

    // -----------------------------------------------------------------------
    // Server status polling  (catches missed alerts + drives countdown)
    // -----------------------------------------------------------------------

    private fun pollServerStatus() {
        alertManager.fetchServerStatus { status ->
            mainHandler.post {
                if (status != null) {
                    applyServerStatus(status)
                } else {
                    tvServerConnStatus.text = "Server: Offline"
                    tvServerConnStatus.setTextColor(Color.parseColor("#C62828"))
                }
            }
        }
    }

    /**
     * Apply a ServerStatus snapshot to the UI.
     * - Updates sensor node label
     * - Shows / hides ACK countdown timer
     * - Catches alerts missed by FCM (phone was offline)
     */
    private fun applyServerStatus(status: ServerStatus) {
        // Update connection badge
        tvServerConnStatus.text = if (status.mqttConnected)
            "Server: Online  ●  MQTT Connected"
        else
            "Server: Online  ●  MQTT Offline"
        tvServerConnStatus.setTextColor(Color.parseColor("#2E7D32"))

        // Update sensor node label
        tvLocation.text = "Node: ${status.lastNodeId}"

        val alert = status.activeAlert ?: run {
            // No active alert on server — make sure countdown is hidden
            tvAckCountdown.visibility = View.GONE
            return
        }

        // --- Active alert exists on server ---
        // If we don't already know about this alert (FCM was missed), adopt it
        if (currentAlertId != alert.alertId) {
            currentAlertId = alert.alertId
            updateFloodUi(alert.level, alert.status, alert.message)
        }

        // Update live ACK countdown
        if (alert.acknowledged) {
            tvAckCountdown.visibility = View.GONE
            tvAckStatus.text = "✓ Acknowledged at ${alert.ackTime ?: "—"} (SMS cancelled)"
            tvAckStatus.setTextColor(Color.parseColor("#2E7D32"))
        } else if (alert.smsFallbackFired) {
            tvAckCountdown.text = "⚠ SMS Fallback Dispatched!"
            tvAckCountdown.setTextColor(Color.parseColor("#C62828"))
            tvAckCountdown.visibility = View.VISIBLE
            tvAckStatus.text = "15s timeout expired — SMS sent to residents"
            tvAckStatus.setTextColor(Color.parseColor("#C62828"))
        } else {
            // Countdown is still running
            val remaining = alert.timerRemaining
            tvAckCountdown.text = "⏳ ${remaining}s remaining"
            tvAckCountdown.setTextColor(
                if (remaining <= 5) Color.parseColor("#C62828")
                else Color.parseColor("#E65100")
            )
            tvAckCountdown.visibility = View.VISIBLE
            tvAckStatus.text = "Waiting for your acknowledgement…"
            tvAckStatus.setTextColor(Color.parseColor("#E65100"))
        }
    }

    // -----------------------------------------------------------------------
    // Alert intent (from notification tap or broadcast)
    // -----------------------------------------------------------------------

    private fun handleAlertIntent(intent: Intent) {
        val levelStr   = intent.getStringExtra("level")
        val alertLevel = intent.getStringExtra("alert_level")
        val message    = intent.getStringExtra("message")
        val alertId    = intent.getStringExtra("alert_id")

        if (alertId != null) currentAlertId = alertId

        if (levelStr != null || alertLevel != null) {
            val waterLevel = levelStr?.toDoubleOrNull() ?: 1.0
            val lvl = alertLevel ?: "LEVEL 2"
            val msg = message ?: "Rising water level detected."
            updateFloodUi(waterLevel, lvl, msg)
        }
    }

    // -----------------------------------------------------------------------
    // UI update
    // -----------------------------------------------------------------------

    private fun updateFloodUi(waterLevel: Double, alertLevelCode: String, message: String) {
        currentAlertId = currentAlertId ?: System.currentTimeMillis().toString()
        val floodLevel = FloodLevel.fromCode(alertLevelCode)

        tvWaterLevelValue.text = String.format(Locale.US, "%.2f m", waterLevel)
        tvAlertLevelTitle.text = floodLevel.title
        tvAlertMessage.text    = message

        val timeFormat = SimpleDateFormat("h:mm:ss a", Locale.getDefault())
        tvLastUpdated.text = "Updated: ${timeFormat.format(Date())}"

        val color = Color.parseColor(floodLevel.hexColor)
        layoutAlertBanner.setBackgroundColor(color)

        if (floodLevel.isEmergency) {
            btnAcknowledge.visibility = View.VISIBLE
            btnAcknowledge.setBackgroundColor(color)
            tvAckStatus.text = when (floodLevel) {
                FloodLevel.LEVEL_3 -> "Status: URGENT — Immediate evacuation required!"
                FloodLevel.LEVEL_2 -> "Status: WARNING — Please acknowledge within 15s!"
                FloodLevel.LEVEL_1 -> "Status: Advisory issued — Acknowledge receipt"
                else -> "Status: Standing by"
            }
            tvAckStatus.setTextColor(color)
        } else {
            btnAcknowledge.visibility = View.VISIBLE
            btnAcknowledge.setBackgroundColor(Color.parseColor("#0288D1"))
            tvAckStatus.text = "Status: Normal — No active emergency"
            tvAckStatus.setTextColor(Color.parseColor("#757575"))
            tvAckCountdown.visibility = View.GONE
        }
    }
}
