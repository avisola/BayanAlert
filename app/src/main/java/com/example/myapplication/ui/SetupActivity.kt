package com.example.myapplication.ui

import android.Manifest
import android.annotation.SuppressLint
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import com.example.myapplication.MainActivity
import com.example.myapplication.R
import com.example.myapplication.core.AlertManager
import com.google.android.material.button.MaterialButton

/**
 * First-time resident setup screen: collects Full Name, Barangay, Mobile Number,
 * and verifies Notifications & Battery Optimization permissions.
 */
class SetupActivity : AppCompatActivity() {

    companion object {
        const val EXTRA_EDIT_MODE = "extra_edit_mode"
    }

    private lateinit var etFullName: EditText
    private lateinit var etBarangay: EditText
    private lateinit var etMobileNumber: EditText
    private lateinit var tvNotificationStatus: TextView
    private lateinit var btnOpenBatterySettings: TextView
    private lateinit var btnCompleteSetup: MaterialButton

    private val alertManager by lazy { AlertManager.getInstance(this) }
    private var isEditMode = false

    private val notificationPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) {
        refreshPermissionStates()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContentView(R.layout.activity_setup)
        WindowCompat.getInsetsController(window, window.decorView).isAppearanceLightStatusBars = false

        isEditMode = intent.getBooleanExtra(EXTRA_EDIT_MODE, false)

        val header = findViewById<LinearLayout>(R.id.setupHeader)
        val scroll = findViewById<android.widget.ScrollView>(R.id.setupScroll)
        val initialHeaderTop = header.paddingTop
        val initialScrollBottom = scroll.paddingBottom

        ViewCompat.setOnApplyWindowInsetsListener(findViewById(R.id.setupRoot)) { _, insets ->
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

        initViews()
        populateExistingProfile()
        setupListeners()
        refreshPermissionStates()
    }

    override fun onResume() {
        super.onResume()
        refreshPermissionStates()
    }

    private fun initViews() {
        etFullName = findViewById(R.id.etFullName)
        etBarangay = findViewById(R.id.etBarangay)
        etMobileNumber = findViewById(R.id.etMobileNumber)
        tvNotificationStatus = findViewById(R.id.tvNotificationStatus)
        btnOpenBatterySettings = findViewById(R.id.btnOpenBatterySettings)
        btnCompleteSetup = findViewById(R.id.btnCompleteSetup)
    }

    private fun populateExistingProfile() {
        alertManager.getFullName()?.let { etFullName.setText(it) }
        alertManager.getBarangay()?.let { etBarangay.setText(it) }
        alertManager.getStoredPhoneNumber()?.let { etMobileNumber.setText(it) }
    }

    private fun setupListeners() {
        findViewById<LinearLayout>(R.id.rowNotificationPermission).setOnClickListener {
            requestOrOpenNotificationSettings()
        }

        btnOpenBatterySettings.setOnClickListener {
            openBatteryOptimizationSettings()
        }

        btnCompleteSetup.setOnClickListener {
            saveAndContinue()
        }
    }

    private fun isNotificationAllowed(): Boolean {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            ContextCompat.checkSelfPermission(
                this,
                Manifest.permission.POST_NOTIFICATIONS
            ) == PackageManager.PERMISSION_GRANTED
        } else {
            NotificationManagerCompat.from(this).areNotificationsEnabled()
        }
    }

    private fun isBatteryOptimizationExempt(): Boolean {
        val pm = getSystemService(POWER_SERVICE) as PowerManager
        return pm.isIgnoringBatteryOptimizations(packageName)
    }

    private fun refreshPermissionStates() {
        if (isNotificationAllowed()) {
            tvNotificationStatus.text = getString(R.string.permission_allowed)
            tvNotificationStatus.setTextColor(
                ContextCompat.getColor(this, R.color.permission_allowed_green)
            )
        } else {
            tvNotificationStatus.text = getString(R.string.permission_allow)
            tvNotificationStatus.setTextColor(
                ContextCompat.getColor(this, R.color.level_warning)
            )
        }

        btnOpenBatterySettings.text = if (isBatteryOptimizationExempt()) {
            getString(R.string.permission_exempted)
        } else {
            getString(R.string.permission_open)
        }
    }

    private fun requestOrOpenNotificationSettings() {
        if (isNotificationAllowed()) return

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            notificationPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
        } else {
            val intent = Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).apply {
                putExtra(Settings.EXTRA_APP_PACKAGE, packageName)
            }
            startActivity(intent)
        }
    }

    @SuppressLint("BatteryLife")
    private fun openBatteryOptimizationSettings() {
        try {
            val intent = Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS).apply {
                data = Uri.parse("package:$packageName")
            }
            startActivity(intent)
        } catch (_: Exception) {
            try {
                startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
            } catch (_: Exception) {
                Toast.makeText(
                    this,
                    "Please disable battery optimization in system settings.",
                    Toast.LENGTH_SHORT
                ).show()
            }
        }
    }

    private fun saveAndContinue() {
        val fullName = etFullName.text.toString().trim()
        val barangay = etBarangay.text.toString().trim()
        val mobile = etMobileNumber.text.toString().trim()

        if (fullName.isEmpty()) {
            etFullName.error = "Enter your full name"
            etFullName.requestFocus()
            return
        }
        if (barangay.isEmpty()) {
            etBarangay.error = "Enter your barangay"
            etBarangay.requestFocus()
            return
        }
        if (mobile.isEmpty()) {
            etMobileNumber.error = "Enter mobile number for SMS alerts"
            etMobileNumber.requestFocus()
            return
        }

        alertManager.saveResidentProfile(fullName, barangay, mobile)

        // Sync token & phone number immediately if Firebase is initialized
        alertManager.fetchFcmTokenIfAvailable { token ->
            if (token != null) {
                alertManager.registerDeviceToken(token, mobile) { _, _ -> }
            }
        }

        if (isEditMode) {
            setResult(RESULT_OK)
            finish()
        } else {
            val intent = Intent(this, MainActivity::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK
            }
            startActivity(intent)
            finish()
        }
    }
}
