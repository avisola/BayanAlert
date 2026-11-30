package com.example.myapplication.ui

import android.content.Intent
import android.content.res.ColorStateList
import android.graphics.Color
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.View
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.enableEdgeToEdge
import androidx.appcompat.app.AppCompatActivity
import androidx.constraintlayout.widget.ConstraintLayout
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import com.example.myapplication.R
import com.example.myapplication.core.AlertManager
import com.example.myapplication.core.AlertPayload
import com.example.myapplication.core.FloodLevel
import com.google.android.material.button.MaterialButton
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Full-screen emergency flood alert screen shown during active Level 1/2/3 events.
 * Allows immediate resident confirmation ("I am safe" or "I need rescue")
 * before the 15-second SMS fallback window expires.
 */
class EmergencyAlertActivity : AppCompatActivity() {

    companion object {
        const val EXTRA_ALERT_ID = "extra_alert_id"
        const val EXTRA_WATER_LEVEL = "extra_water_level"
        const val EXTRA_ALERT_LEVEL = "extra_alert_level"
        const val EXTRA_NODE_LABEL = "extra_node_label"
        const val EXTRA_RECEIVED_TIME = "extra_received_time"
        const val EXTRA_IS_SIMULATED = "extra_is_simulated"
        const val EXTRA_ACK_RESULT = "extra_ack_result"
        private const val POLL_INTERVAL_MS = 2000L
    }

    private lateinit var rootLayout: ConstraintLayout
    private lateinit var tvEmergencyNode: TextView
    private lateinit var tvAlertReceivedAt: TextView
    private lateinit var tvEmergencyLevelTitle: TextView
    private lateinit var tvEmergencyWaterLevel: TextView
    private lateinit var tvEmergencySubtitle: TextView
    private lateinit var tvEmergencyUpdatedAt: TextView
    private lateinit var tvCalloutTitle: TextView
    private lateinit var tvCalloutBody: TextView
    private lateinit var btnEmergencySafe: MaterialButton
    private lateinit var btnEmergencyRescue: MaterialButton
    private lateinit var tvEmergencyCountdown: TextView
    private lateinit var tvEmergencySmsNotice: TextView

    private val alertManager by lazy { AlertManager.getInstance(this) }
    private val mainHandler = Handler(Looper.getMainLooper())

    private var currentAlertId: String = ""
    private var receivedTimeText: String = ""
    private var isSimulated: Boolean = false

    private val alertListener: (AlertPayload) -> Unit = { payload ->
        mainHandler.post {
            currentAlertId = payload.alertId
            renderAlert(payload.waterLevelMeters, payload.floodLevel)
        }
    }

    private val pollRunnable = object : Runnable {
        override fun run() {
            alertManager.fetchServerStatus { status ->
                mainHandler.post {
                    if (status != null) {
                        tvEmergencyNode.text = AlertManager.formatNodeLabel(status.lastNodeId)
                        val active = status.activeAlert
                        if (active == null || !FloodLevel.fromCode(active.status).isEmergency) {
                            finish()
                            return@post
                        }

                        currentAlertId = active.alertId
                        renderAlert(active.level, FloodLevel.fromCode(active.status))

                        if (active.acknowledged) {
                            tvEmergencyCountdown.visibility = View.GONE
                        } else if (active.smsFallbackFired) {
                            tvEmergencyCountdown.visibility = View.VISIBLE
                            tvEmergencyCountdown.text = "SMS fallback dispatched to your number"
                        } else {
                            tvEmergencyCountdown.visibility = View.VISIBLE
                            tvEmergencyCountdown.text = "Confirm within ${active.timerRemaining}s to cancel SMS"
                        }
                    }
                }
            }
            mainHandler.postDelayed(this, POLL_INTERVAL_MS)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContentView(R.layout.activity_emergency_alert)
        WindowCompat.getInsetsController(window, window.decorView).isAppearanceLightStatusBars = false

        val content = findViewById<LinearLayout>(R.id.emergencyContent)
        val padLeft = content.paddingLeft
        val padTop = content.paddingTop
        val padRight = content.paddingRight
        val padBottom = content.paddingBottom

        ViewCompat.setOnApplyWindowInsetsListener(findViewById(R.id.emergencyAlertRoot)) { _, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars())
            content.setPadding(
                padLeft + bars.left,
                padTop + bars.top,
                padRight + bars.right,
                padBottom + bars.bottom
            )
            insets
        }

        initViews()
        applyIntentData(intent)
        setupListeners()
    }

    override fun onStart() {
        super.onStart()
        alertManager.addAlertListener(alertListener)
        if (!isSimulated) {
            mainHandler.post(pollRunnable)
        }
    }

    override fun onStop() {
        super.onStop()
        alertManager.removeAlertListener(alertListener)
        mainHandler.removeCallbacks(pollRunnable)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        applyIntentData(intent)
    }

    private fun initViews() {
        rootLayout = findViewById(R.id.emergencyAlertRoot)
        tvEmergencyNode = findViewById(R.id.tvEmergencyNode)
        tvAlertReceivedAt = findViewById(R.id.tvAlertReceivedAt)
        tvEmergencyLevelTitle = findViewById(R.id.tvEmergencyLevelTitle)
        tvEmergencyWaterLevel = findViewById(R.id.tvEmergencyWaterLevel)
        tvEmergencySubtitle = findViewById(R.id.tvEmergencySubtitle)
        tvEmergencyUpdatedAt = findViewById(R.id.tvEmergencyUpdatedAt)
        tvCalloutTitle = findViewById(R.id.tvCalloutTitle)
        tvCalloutBody = findViewById(R.id.tvCalloutBody)
        btnEmergencySafe = findViewById(R.id.btnEmergencySafe)
        btnEmergencyRescue = findViewById(R.id.btnEmergencyRescue)
        tvEmergencyCountdown = findViewById(R.id.tvEmergencyCountdown)
        tvEmergencySmsNotice = findViewById(R.id.tvEmergencySmsNotice)
    }

    private fun applyIntentData(intent: Intent) {
        isSimulated = intent.getBooleanExtra(EXTRA_IS_SIMULATED, false)
        currentAlertId = intent.getStringExtra(EXTRA_ALERT_ID)
            ?: alertManager.getCurrentAlert()?.alertId
            ?: System.currentTimeMillis().toString()

        val waterLevel = intent.getDoubleExtra(EXTRA_WATER_LEVEL, 1.25)
        val levelCode = intent.getStringExtra(EXTRA_ALERT_LEVEL) ?: "LEVEL 2"
        val nodeLabel = intent.getStringExtra(EXTRA_NODE_LABEL) ?: getString(R.string.default_node_label)

        val nowText = SimpleDateFormat("h:mm a", Locale.getDefault()).format(Date())
        receivedTimeText = intent.getStringExtra(EXTRA_RECEIVED_TIME) ?: nowText

        tvEmergencyNode.text = nodeLabel
        tvAlertReceivedAt.text = getString(R.string.alert_received_prefix, receivedTimeText)
        tvEmergencySmsNotice.text = getString(
            R.string.alert_sms_warning_format,
            alertManager.getMaskedPhoneNumber()
        )

        renderAlert(waterLevel, FloodLevel.fromCode(levelCode))
    }

    private fun renderAlert(waterLevelMeters: Double, floodLevel: FloodLevel) {
        val bgColor = Color.parseColor(floodLevel.hexColor)
        rootLayout.setBackgroundColor(bgColor)
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.VANILLA_ICE_CREAM) {
            @Suppress("DEPRECATION")
            window.statusBarColor = bgColor
            @Suppress("DEPRECATION")
            window.navigationBarColor = bgColor
        }

        tvEmergencyLevelTitle.text = floodLevel.title
        tvEmergencyWaterLevel.text = String.format(Locale.US, "%.2f m", waterLevelMeters)
        tvEmergencySubtitle.text = floodLevel.defaultAdvice
        tvCalloutTitle.text = floodLevel.calloutTitle
        tvCalloutBody.text = floodLevel.calloutBody

        val updatedTime = SimpleDateFormat("h:mm a", Locale.getDefault()).format(Date())
        tvEmergencyUpdatedAt.text = "Updated $updatedTime"

        // Add subtle white outline to "I need rescue" button when screen itself is Level 3 red
        if (floodLevel == FloodLevel.LEVEL_3) {
            btnEmergencyRescue.strokeColor = ColorStateList.valueOf(Color.WHITE)
            btnEmergencyRescue.strokeWidth = (2 * resources.displayMetrics.density).toInt()
        } else {
            btnEmergencyRescue.strokeWidth = 0
        }
    }

    private fun setupListeners() {
        findViewById<TextView>(R.id.tvEmergencyDismiss).setOnClickListener {
            finish()
        }

        btnEmergencySafe.setOnClickListener {
            sendAck("ACKNOWLEDGED_SAFE", "Confirmed safe — SMS fallback cancelled")
        }

        btnEmergencyRescue.setOnClickListener {
            sendAck("NEED_RESCUE", "Rescue request sent to barangay responders")
        }
    }

    private fun sendAck(status: String, toastMessage: String) {
        btnEmergencySafe.isEnabled = false
        btnEmergencyRescue.isEnabled = false

        alertManager.acknowledgeAlert(currentAlertId, status) { result ->
            mainHandler.post {
                val msg = if (result.isSuccess) toastMessage else "$toastMessage (Offline logged)"
                Toast.makeText(this, msg, Toast.LENGTH_SHORT).show()
                setResult(RESULT_OK, Intent().putExtra(EXTRA_ACK_RESULT, status))
                finish()
            }
        }
    }
}
