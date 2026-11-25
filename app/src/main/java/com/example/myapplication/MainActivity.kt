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
import com.google.firebase.messaging.FirebaseMessaging
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class MainActivity : AppCompatActivity() {

    companion object {
        const val TAG = "BayanAlert_Main"
        const val PERMISSION_REQUEST_POST_NOTIFICATIONS = 101
    }

    private lateinit var layoutAlertBanner: LinearLayout
    private lateinit var tvAlertLevelTitle: TextView
    private lateinit var tvWaterLevelValue: TextView
    private lateinit var tvAlertMessage: TextView
    private lateinit var tvLastUpdated: TextView
    private lateinit var btnAcknowledge: Button
    private lateinit var tvAckStatus: TextView
    private lateinit var etServerUrl: EditText
    private lateinit var btnSaveServer: Button
    private lateinit var btnRegisterToken: Button
    private lateinit var tvFcmTokenStatus: TextView

    // Simulation buttons
    private lateinit var btnSimNormal: Button
    private lateinit var btnSimLevel1: Button
    private lateinit var btnSimLevel2: Button
    private lateinit var btnSimLevel3: Button

    private var currentAlertId: String? = null
    private var currentFcmToken: String? = null
    private val mainHandler = Handler(Looper.getMainLooper())

    private val alertManager by lazy { AlertManager.getInstance(this) }

    // Core logic listener for alert events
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

        // Handle intent if opened from a notification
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
    }

    override fun onStop() {
        super.onStop()
        alertManager.removeAlertListener(alertListener)
        try {
            unregisterReceiver(alertReceiver)
        } catch (_: Exception) {}
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleAlertIntent(intent)
    }

    private fun initViews() {
        layoutAlertBanner = findViewById(R.id.layoutAlertBanner)
        tvAlertLevelTitle = findViewById(R.id.tvAlertLevelTitle)
        tvWaterLevelValue = findViewById(R.id.tvWaterLevelValue)
        tvAlertMessage = findViewById(R.id.tvAlertMessage)
        tvLastUpdated = findViewById(R.id.tvLastUpdated)
        btnAcknowledge = findViewById(R.id.btnAcknowledge)
        tvAckStatus = findViewById(R.id.tvAckStatus)
        etServerUrl = findViewById(R.id.etServerUrl)
        btnSaveServer = findViewById(R.id.btnSaveServer)
        btnRegisterToken = findViewById(R.id.btnRegisterToken)
        tvFcmTokenStatus = findViewById(R.id.tvFcmTokenStatus)

        btnSimNormal = findViewById(R.id.btnSimNormal)
        btnSimLevel1 = findViewById(R.id.btnSimLevel1)
        btnSimLevel2 = findViewById(R.id.btnSimLevel2)
        btnSimLevel3 = findViewById(R.id.btnSimLevel3)
    }

    private fun loadPreferences() {
        etServerUrl.setText(alertManager.getServerUrl())
    }

    private fun saveServerUrl(): String {
        var url = etServerUrl.text.toString().trim()
        if (url.endsWith("/")) {
            url = url.substring(0, url.length - 1)
        }
        alertManager.setServerUrl(url)
        return url
    }

    private fun setupListeners() {
        // Ping Alert Server
        btnSaveServer.setOnClickListener {
            saveServerUrl()
            tvAckStatus.text = "Pinging alert server..."
            alertManager.pingServer { success, msg ->
                mainHandler.post {
                    if (success) {
                        Toast.makeText(this, "Alert Server Online!", Toast.LENGTH_SHORT).show()
                        tvAckStatus.text = "Server Online (HTTP 200)"
                        tvAckStatus.setTextColor(Color.parseColor("#2E7D32"))
                    } else {
                        Toast.makeText(this, "Server unreachable: $msg", Toast.LENGTH_SHORT).show()
                        tvAckStatus.text = "Unreachable ($msg)"
                        tvAckStatus.setTextColor(Color.parseColor("#C62828"))
                    }
                }
            }
        }

        // Register / Resync Token
        btnRegisterToken.setOnClickListener {
            val token = currentFcmToken
            if (token != null) {
                alertManager.registerDeviceToken(token) { success, msg ->
                    mainHandler.post {
                        tvFcmTokenStatus.text = if (success) "Token: Synced to Server" else "Token: Offline mode"
                    }
                }
            } else {
                fetchFcmToken()
            }
        }

        // Acknowledge Alert Button (stops the 15-second SMS fallback on backend)
        btnAcknowledge.setOnClickListener {
            val alertId = currentAlertId ?: System.currentTimeMillis().toString()
            tvAckStatus.text = "Transmitting ACK..."
            alertManager.acknowledgeAlert(alertId) { result ->
                mainHandler.post {
                    val timeStr = SimpleDateFormat("h:mm:ss a", Locale.getDefault()).format(Date())
                    if (result.isSuccess) {
                        Toast.makeText(this, "ACK Confirmed by Server!", Toast.LENGTH_SHORT).show()
                        tvAckStatus.text = "ACK Confirmed at $timeStr (SMS fallback cancelled)"
                        tvAckStatus.setTextColor(Color.parseColor("#2E7D32"))
                    } else {
                        Toast.makeText(this, "Offline ACK logged at $timeStr", Toast.LENGTH_SHORT).show()
                        tvAckStatus.text = "Locally Acknowledged at $timeStr (Offline)"
                        tvAckStatus.setTextColor(Color.parseColor("#2E7D32"))
                    }
                }
            }
        }

        // Demo Simulation Buttons (invokes same AlertManager threshold logic)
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

    private fun fetchFcmToken() {
        FirebaseMessaging.getInstance().token.addOnCompleteListener { task ->
            if (task.isSuccessful) {
                val token = task.result
                currentFcmToken = token
                Log.d(TAG, "FCM Token: $token")
                tvFcmTokenStatus.text = "FCM Token: ...${token.takeLast(12)} (Ready)"

                // Register to server via AlertManager
                alertManager.registerDeviceToken(token) { success, _ ->
                    mainHandler.post {
                        if (success) tvFcmTokenStatus.text = "Token: Synced to Server (Active)"
                    }
                }
            } else {
                Log.e(TAG, "Failed to get FCM token", task.exception)
                tvFcmTokenStatus.text = "FCM Token: Offline / Simulated mode"
            }
        }
    }

    private fun handleAlertIntent(intent: Intent) {
        val levelStr = intent.getStringExtra("level")
        val alertLevel = intent.getStringExtra("alert_level")
        val message = intent.getStringExtra("message")
        val alertId = intent.getStringExtra("alert_id")

        if (alertId != null) {
            currentAlertId = alertId
        }

        if (levelStr != null || alertLevel != null) {
            val waterLevel = levelStr?.toDoubleOrNull() ?: 1.0
            val lvl = alertLevel ?: "LEVEL 2"
            val msg = message ?: "Rising water level detected."
            updateFloodUi(waterLevel, lvl, msg)
        }
    }

    private fun updateFloodUi(waterLevel: Double, alertLevelCode: String, message: String) {
        currentAlertId = currentAlertId ?: System.currentTimeMillis().toString()
        val floodLevel = FloodLevel.fromCode(alertLevelCode)

        tvWaterLevelValue.text = String.format(Locale.US, "%.2f m", waterLevel)
        tvAlertLevelTitle.text = floodLevel.title
        tvAlertMessage.text = message

        val timeFormat = SimpleDateFormat("h:mm:ss a", Locale.getDefault())
        tvLastUpdated.text = "Updated: ${timeFormat.format(Date())}"

        // Set banner color & acknowledge button visibility based on domain logic
        val color = Color.parseColor(floodLevel.hexColor)
        layoutAlertBanner.setBackgroundColor(color)

        if (floodLevel.isEmergency) {
            btnAcknowledge.visibility = View.VISIBLE
            btnAcknowledge.setBackgroundColor(color)
            tvAckStatus.text = when (floodLevel) {
                FloodLevel.LEVEL_3 -> "Status: URGENT - Immediate evacuation required!"
                FloodLevel.LEVEL_2 -> "Status: WARNING - Please acknowledge within 15s!"
                FloodLevel.LEVEL_1 -> "Status: Advisory issued - Acknowledge receipt"
                else -> "Status: Standing by"
            }
            tvAckStatus.setTextColor(color)
        } else {
            btnAcknowledge.visibility = View.VISIBLE
            btnAcknowledge.setBackgroundColor(Color.parseColor("#0288D1"))
            tvAckStatus.text = "Status: Normal - No active emergency"
            tvAckStatus.setTextColor(Color.parseColor("#757575"))
        }
    }
}
