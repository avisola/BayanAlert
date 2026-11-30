package com.example.myapplication

import android.annotation.SuppressLint
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.graphics.Color
import android.graphics.Typeface
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.view.View
import android.widget.ImageButton
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import com.example.myapplication.core.AlertHistoryItem
import com.example.myapplication.core.AlertManager
import com.example.myapplication.core.AlertPayload
import com.example.myapplication.core.FloodLevel
import com.example.myapplication.core.ServerStatus
import com.example.myapplication.ui.EmergencyAlertActivity
import com.example.myapplication.ui.RecentAlertsRenderer
import com.example.myapplication.ui.ServerSettingsBottomSheet
import com.example.myapplication.ui.SetupActivity
import com.google.android.material.button.MaterialButton
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class MainActivity : AppCompatActivity(), ServerSettingsBottomSheet.Listener {

    companion object {
        const val TAG = "BayanAlert_Main"
        const val POLL_INTERVAL_MS = 3000L
    }

    // -----------------------------------------------------------------------
    // Views
    // -----------------------------------------------------------------------
    private lateinit var tvLocation: TextView
    private lateinit var btnOpenSettings: ImageButton
    private lateinit var layoutAlertBanner: LinearLayout
    private lateinit var tvAlertLevelTitle: TextView
    private lateinit var tvWaterLevelValue: TextView
    private lateinit var tvAlertMessage: TextView
    private lateinit var tvLastUpdated: TextView

    private lateinit var segNormal: TextView
    private lateinit var segLevel1: TextView
    private lateinit var segLevel2: TextView
    private lateinit var segLevel3: TextView

    private lateinit var tvAckCountdown: TextView
    private lateinit var btnIamSafe: MaterialButton
    private lateinit var btnNeedRescue: MaterialButton
    private lateinit var tvAckStatus: TextView

    private lateinit var layoutRecentAlertsList: LinearLayout
    private lateinit var tvRecentAlertsEmpty: TextView

    // -----------------------------------------------------------------------
    // State
    // -----------------------------------------------------------------------
    private var currentAlertId: String? = null
    private var lastLaunchedEmergencyAlertId: String? = null
    private var currentNodeLabel: String = "Node: Pallocan West (Sensor Node 1)"
    private val mainHandler = Handler(Looper.getMainLooper())

    private val alertManager by lazy { AlertManager.getInstance(this) }

    private val emergencyAlertLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { result ->
        if (result.resultCode == RESULT_OK) {
            val ackType = result.data?.getStringExtra(EmergencyAlertActivity.EXTRA_ACK_RESULT)
            val timeStr = SimpleDateFormat("h:mm a", Locale.getDefault()).format(Date())
            tvAckCountdown.visibility = View.GONE
            tvAckStatus.visibility = View.VISIBLE
            if (ackType == "NEED_RESCUE") {
                tvAckStatus.text = "Rescue requested at $timeStr"
                tvAckStatus.setTextColor(Color.parseColor("#C42424"))
            } else {
                tvAckStatus.text = "Confirmed safe at $timeStr (SMS fallback cancelled)"
                tvAckStatus.setTextColor(Color.parseColor("#529E38"))
            }
        }
    }

    private val pollRunnable = object : Runnable {
        override fun run() {
            pollServerStatus()
            mainHandler.postDelayed(this, POLL_INTERVAL_MS)
        }
    }

    private val alertListener: (AlertPayload) -> Unit = { alert ->
        mainHandler.post {
            currentAlertId = alert.alertId
            updateFloodUi(alert.waterLevelMeters, alert.floodLevel.code, alert.message)
            refreshRecentAlerts(null)
            if (alert.floodLevel.isEmergency && lastLaunchedEmergencyAlertId != alert.alertId) {
                lastLaunchedEmergencyAlertId = alert.alertId
                launchEmergencyAlertScreen(
                    alertId = alert.alertId,
                    waterLevel = alert.waterLevelMeters,
                    alertLevelCode = alert.floodLevel.code
                )
            }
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

        val launchedFromAlert = intent?.hasExtra("alert_level") == true ||
            intent?.hasExtra("level") == true

        if (!alertManager.isSetupCompleted() && !launchedFromAlert) {
            startActivity(Intent(this, SetupActivity::class.java))
            finish()
            return
        }

        enableEdgeToEdge()
        setContentView(R.layout.activity_main)
        WindowCompat.getInsetsController(window, window.decorView).isAppearanceLightStatusBars = false

        applySystemBarInsets()
        initViews()
        setupListeners()
        refreshRecentAlerts(null)
        fetchFcmToken()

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

        mainHandler.post(pollRunnable)
    }

    override fun onStop() {
        super.onStop()
        alertManager.removeAlertListener(alertListener)
        mainHandler.removeCallbacks(pollRunnable)
        try {
            unregisterReceiver(alertReceiver)
        } catch (_: Exception) {
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleAlertIntent(intent)
    }

    // -----------------------------------------------------------------------
    // Setup & Insets
    // -----------------------------------------------------------------------

    private fun applySystemBarInsets() {
        val header = findViewById<LinearLayout>(R.id.dashboardHeader)
        val scroll = findViewById<ScrollView>(R.id.dashboardScroll)
        val initialHeaderTop = header.paddingTop
        val initialScrollBottom = scroll.paddingBottom

        ViewCompat.setOnApplyWindowInsetsListener(findViewById(R.id.main)) { _, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars())
            header.setPadding(
                header.paddingLeft,
                initialHeaderTop + bars.top,
                header.paddingRight,
                header.paddingBottom
            )
            scroll.setPadding(
                scroll.paddingLeft,
                scroll.paddingTop,
                scroll.paddingRight,
                initialScrollBottom + bars.bottom
            )
            insets
        }
    }

    private fun initViews() {
        tvLocation = findViewById(R.id.tvLocation)
        btnOpenSettings = findViewById(R.id.btnOpenSettings)
        layoutAlertBanner = findViewById(R.id.layoutAlertBanner)
        tvAlertLevelTitle = findViewById(R.id.tvAlertLevelTitle)
        tvWaterLevelValue = findViewById(R.id.tvWaterLevelValue)
        tvAlertMessage = findViewById(R.id.tvAlertMessage)
        tvLastUpdated = findViewById(R.id.tvLastUpdated)

        segNormal = findViewById(R.id.segNormal)
        segLevel1 = findViewById(R.id.segLevel1)
        segLevel2 = findViewById(R.id.segLevel2)
        segLevel3 = findViewById(R.id.segLevel3)

        tvAckCountdown = findViewById(R.id.tvAckCountdown)
        btnIamSafe = findViewById(R.id.btnIamSafe)
        btnNeedRescue = findViewById(R.id.btnNeedRescue)
        tvAckStatus = findViewById(R.id.tvAckStatus)

        layoutRecentAlertsList = findViewById(R.id.layoutRecentAlertsList)
        tvRecentAlertsEmpty = findViewById(R.id.tvRecentAlertsEmpty)
    }

    private fun setupListeners() {
        btnOpenSettings.setOnClickListener {
            ServerSettingsBottomSheet().apply {
                listener = this@MainActivity
            }.show(supportFragmentManager, "ServerSettings")
        }

        btnIamSafe.setOnClickListener {
            sendAcknowledgement(
                ackStatus = "ACKNOWLEDGED_SAFE",
                successMsg = "Confirmed safe — SMS fallback cancelled"
            )
        }

        btnNeedRescue.setOnClickListener {
            sendAcknowledgement(
                ackStatus = "NEED_RESCUE",
                successMsg = "Rescue alert sent to barangay responders"
            )
        }
    }

    private fun sendAcknowledgement(ackStatus: String, successMsg: String) {
        val alertId = currentAlertId ?: System.currentTimeMillis().toString()
        tvAckStatus.visibility = View.VISIBLE
        tvAckStatus.text = "Sending confirmation…"
        tvAckStatus.setTextColor(Color.parseColor("#666666"))

        alertManager.acknowledgeAlert(alertId, ackStatus) { result ->
            mainHandler.post {
                val timeStr = SimpleDateFormat("h:mm a", Locale.getDefault()).format(Date())
                val colorHex = if (ackStatus == "NEED_RESCUE") "#C42424" else "#529E38"
                tvAckStatus.setTextColor(Color.parseColor(colorHex))
                tvAckCountdown.visibility = View.GONE

                if (result.isSuccess) {
                    Toast.makeText(this, successMsg, Toast.LENGTH_SHORT).show()
                    tvAckStatus.text = "$successMsg ($timeStr)"
                } else {
                    Toast.makeText(this, "$successMsg (Offline logged)", Toast.LENGTH_SHORT).show()
                    tvAckStatus.text = "Recorded locally at $timeStr (Offline)"
                }
            }
        }
    }

    // -----------------------------------------------------------------------
    // FCM token
    // -----------------------------------------------------------------------

    private fun fetchFcmToken() {
        alertManager.fetchFcmTokenIfAvailable { token ->
            if (token != null) {
                Log.d(TAG, "FCM Token: $token")
                val phone = alertManager.getStoredPhoneNumber()
                alertManager.registerDeviceToken(token, phone) { _, _ -> }
            }
        }
    }

    // -----------------------------------------------------------------------
    // Server polling
    // -----------------------------------------------------------------------

    private fun pollServerStatus() {
        alertManager.fetchServerStatus { status ->
            mainHandler.post {
                if (status != null) {
                    applyServerStatus(status)
                }
            }
        }
    }

    private fun applyServerStatus(status: ServerStatus) {
        currentNodeLabel = AlertManager.formatNodeLabel(status.lastNodeId)
        tvLocation.text = currentNodeLabel

        updateFloodUi(
            waterLevel = status.currentLevel,
            alertLevelCode = status.currentStatus,
            customMessage = null,
            updatedTimeText = status.lastSensorUpdate?.let {
                AlertManager.formatTimestampForDisplay(it)
            }
        )

        refreshRecentAlerts(status.history)

        val alert = status.activeAlert ?: run {
            tvAckCountdown.visibility = View.GONE
            return
        }

        if (currentAlertId != alert.alertId) {
            currentAlertId = alert.alertId
            updateFloodUi(alert.level, alert.status, alert.message)
        }

        val floodLevel = FloodLevel.fromCode(alert.status)
        if (!alert.acknowledged &&
            floodLevel.isEmergency &&
            lastLaunchedEmergencyAlertId != alert.alertId
        ) {
            lastLaunchedEmergencyAlertId = alert.alertId
            launchEmergencyAlertScreen(
                alertId = alert.alertId,
                waterLevel = alert.level,
                alertLevelCode = alert.status
            )
        }

        if (alert.acknowledged) {
            tvAckCountdown.visibility = View.GONE
            tvAckStatus.visibility = View.VISIBLE
            tvAckStatus.text = "Confirmed at ${alert.ackTime ?: "—"} (SMS cancelled)"
            tvAckStatus.setTextColor(Color.parseColor("#529E38"))
        } else if (alert.smsFallbackFired) {
            tvAckCountdown.visibility = View.VISIBLE
            tvAckCountdown.text = "SMS fallback dispatched to residents"
            tvAckCountdown.setTextColor(Color.parseColor("#C42424"))
            tvAckStatus.visibility = View.GONE
        } else {
            val remaining = alert.timerRemaining
            tvAckCountdown.visibility = View.VISIBLE
            tvAckCountdown.text = "${remaining}s remaining to confirm"
            tvAckCountdown.setTextColor(
                if (remaining <= 5) Color.parseColor("#C42424")
                else Color.parseColor("#DC4E07")
            )
        }
    }

    // -----------------------------------------------------------------------
    // Alert Intent & Full-Screen Emergency Overlay
    // -----------------------------------------------------------------------

    private fun handleAlertIntent(intent: Intent) {
        val levelStr = intent.getStringExtra("level")
        val alertLevel = intent.getStringExtra("alert_level")
        val message = intent.getStringExtra("message")
        val alertId = intent.getStringExtra("alert_id")
        val nodeId = intent.getStringExtra("node_id")

        if (!nodeId.isNullOrBlank()) {
            currentNodeLabel = AlertManager.formatNodeLabel(nodeId)
            tvLocation.text = currentNodeLabel
        }

        if (alertId != null) currentAlertId = alertId

        if (levelStr != null || alertLevel != null) {
            val waterLevel = levelStr?.toDoubleOrNull() ?: 1.0
            val lvl = alertLevel ?: FloodLevel.fromWaterLevel(waterLevel).code
            updateFloodUi(waterLevel, lvl, message)
            refreshRecentAlerts(null)

            val floodLevel = FloodLevel.fromCode(lvl)
            val resolvedId = alertId ?: "intent_${System.currentTimeMillis()}"
            if (floodLevel.isEmergency && lastLaunchedEmergencyAlertId != resolvedId) {
                lastLaunchedEmergencyAlertId = resolvedId
                launchEmergencyAlertScreen(resolvedId, waterLevel, lvl)
            }
        }
    }

    private fun launchEmergencyAlertScreen(
        alertId: String,
        waterLevel: Double,
        alertLevelCode: String,
        isSimulated: Boolean = false
    ) {
        val nowText = SimpleDateFormat("h:mm a", Locale.getDefault()).format(Date())
        val intent = Intent(this, EmergencyAlertActivity::class.java).apply {
            putExtra(EmergencyAlertActivity.EXTRA_ALERT_ID, alertId)
            putExtra(EmergencyAlertActivity.EXTRA_WATER_LEVEL, waterLevel)
            putExtra(EmergencyAlertActivity.EXTRA_ALERT_LEVEL, alertLevelCode)
            putExtra(EmergencyAlertActivity.EXTRA_NODE_LABEL, currentNodeLabel)
            putExtra(EmergencyAlertActivity.EXTRA_RECEIVED_TIME, nowText)
            putExtra(EmergencyAlertActivity.EXTRA_IS_SIMULATED, isSimulated)
        }
        emergencyAlertLauncher.launch(intent)
    }

    // -----------------------------------------------------------------------
    // UI Update Helpers
    // -----------------------------------------------------------------------

    private fun updateFloodUi(
        waterLevel: Double,
        alertLevelCode: String,
        customMessage: String?,
        updatedTimeText: String? = null
    ) {
        val floodLevel = FloodLevel.fromCode(alertLevelCode)

        tvWaterLevelValue.text = String.format(Locale.US, "%.2f m", waterLevel)
        tvAlertLevelTitle.text = floodLevel.title
        tvAlertMessage.text = if (!customMessage.isNullOrBlank() && floodLevel.isEmergency) {
            floodLevel.defaultAdvice
        } else {
            floodLevel.defaultAdvice
        }

        val timeStr = updatedTimeText ?: SimpleDateFormat("h:mm a", Locale.getDefault()).format(Date())
        tvLastUpdated.text = "Updated $timeStr"

        layoutAlertBanner.setBackgroundColor(Color.parseColor(floodLevel.hexColor))
        highlightActiveSegment(floodLevel)
    }

    private fun highlightActiveSegment(activeLevel: FloodLevel) {
        val segments = mapOf(
            FloodLevel.NORMAL to segNormal,
            FloodLevel.LEVEL_1 to segLevel1,
            FloodLevel.LEVEL_2 to segLevel2,
            FloodLevel.LEVEL_3 to segLevel3
        )
        segments.forEach { (level, view) ->
            view.setTypeface(null, if (level == activeLevel) Typeface.BOLD else Typeface.NORMAL)
            view.alpha = if (level == activeLevel) 1.0f else 0.88f
        }
    }

    private fun refreshRecentAlerts(serverHistory: List<AlertHistoryItem>?) {
        val items = if (!serverHistory.isNullOrEmpty()) {
            serverHistory
        } else {
            alertManager.getRecentAlerts()
        }
        RecentAlertsRenderer.render(layoutRecentAlertsList, tvRecentAlertsEmpty, items)
    }

    // -----------------------------------------------------------------------
    // ServerSettingsBottomSheet.Listener
    // -----------------------------------------------------------------------

    override fun onSimulateFloodLevel(waterLevel: Double, alertLevelCode: String) {
        val simId = "sim_${System.currentTimeMillis()}"
        currentAlertId = simId
        val alert = alertManager.processIncomingData(
            mapOf(
                "alert_id" to simId,
                "level" to waterLevel.toString(),
                "alert_level" to alertLevelCode
            )
        )
        updateFloodUi(alert.waterLevelMeters, alert.floodLevel.code, alert.message)
        refreshRecentAlerts(null)
        if (alert.floodLevel.isEmergency) {
            lastLaunchedEmergencyAlertId = simId
            launchEmergencyAlertScreen(
                alertId = simId,
                waterLevel = alert.waterLevelMeters,
                alertLevelCode = alert.floodLevel.code,
                isSimulated = true
            )
        }
    }

    override fun onServerUrlUpdated() {
        pollServerStatus()
    }
}
