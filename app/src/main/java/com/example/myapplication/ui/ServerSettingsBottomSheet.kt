package com.example.myapplication.ui

import android.Manifest
import android.app.NotificationManager
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.view.View
import android.widget.EditText
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.ContextCompat
import com.example.myapplication.R
import com.example.myapplication.core.AlertApiClient
import com.example.myapplication.core.AlertManager
import com.google.android.material.bottomsheet.BottomSheetDialogFragment

class ServerSettingsBottomSheet : BottomSheetDialogFragment(R.layout.bottom_sheet_server_settings) {
    interface Listener {
        fun onServerUrlUpdated()
        fun onSimulateFloodLevel(height: Double)
    }

    private val manager by lazy { AlertManager.getInstance(requireContext()) }
    private val requestSms = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        view?.findViewById<TextView>(R.id.btnSmsLogging)?.text =
            if (granted) "SMS lab logging enabled" else "Enable SMS lab logging"
    }
    private val editProfile = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) {
        view?.findViewById<EditText>(R.id.etSheetPhone)?.setText(manager.phone())
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        super.onViewCreated(view, savedInstanceState)
        val url = view.findViewById<EditText>(R.id.etSheetServerUrl)
        val phone = view.findViewById<EditText>(R.id.etSheetPhone)
        val ackKey = view.findViewById<EditText>(R.id.etSheetAckKey)
        val connection = view.findViewById<TextView>(R.id.tvSheetConnStatus)
        val registration = view.findViewById<TextView>(R.id.tvSheetTokenStatus)
        url.setText(manager.serverUrl())
        phone.setText(manager.phone())
        connection.text = "Test the server connection"
        registration.text = "Register this device for push and optional SMS fallback"
        val listener = activity as? Listener

        fun saveUrl(): String? {
            val value = AlertApiClient.normalizeUrl(url.text.toString())
            if (value == null) {
                url.error = "Enter an HTTP or HTTPS server address"
                return null
            }
            val key = ackKey.text.toString().trim()
            if (key.any { it !in ' '..'~' }) {
                ackKey.error = "Enter a valid HTTP ACK key"
                return null
            }
            if (manager.serverUrl() != value) {
                manager.setServerUrl(value)
                listener?.onServerUrlUpdated()
            }
            if (key.isNotEmpty()) {
                manager.setAckKey(key)
                ackKey.text.clear()
                ackKey.hint = "ACK key saved for this server"
            }
            url.setText(value)
            return value
        }

        view.findViewById<View>(R.id.btnSheetPing).setOnClickListener {
            val target = saveUrl() ?: return@setOnClickListener
            connection.text = "Checking server…"
            manager.status(target) { status ->
                activity?.runOnUiThread {
                    if (this.view === view && manager.serverUrl() == target) {
                        connection.text = if (status == null) "Server unreachable."
                        else "Server online • ${status.currentStatus}"
                    }
                }
            }
        }
        val register = view.findViewById<TextView>(R.id.btnSheetSyncToken)
        register.text = "Register Token"
        register.setOnClickListener {
            val target = saveUrl() ?: return@setOnClickListener
            val number = phone.text.toString().trim().replace(Regex("[ ().-]"), "")
            if (number.isNotEmpty() && !number.matches(Regex("\\+?[0-9]{7,15}"))) {
                phone.error = "Enter a valid SMS phone number"
                return@setOnClickListener
            }
            manager.setPhone(number)
            register.isEnabled = false
            registration.text = "Getting Firebase token…"
            manager.fetchToken { token ->
                activity?.runOnUiThread {
                    if (this.view !== view) return@runOnUiThread
                    if (target != manager.serverUrl()) {
                        register.isEnabled = true
                        registration.text = "Server changed. Register again."
                    } else if (token == null) {
                        register.isEnabled = true
                        registration.text = "FCM token unavailable. Live status polling still works."
                    } else {
                        registration.text = "Registering…"
                        manager.register(token) { message ->
                            activity?.runOnUiThread {
                                if (this.view === view) {
                                    register.isEnabled = true
                                    registration.text = if (target == manager.serverUrl()) message
                                    else "Server changed. Register again."
                                }
                            }
                        }
                    }
                }
            }
        }
        view.findViewById<View>(R.id.btnSheetEditProfile).setOnClickListener {
            editProfile.launch(Intent(requireContext(), SetupActivity::class.java)
                .putExtra(SetupActivity.EXTRA_EDIT_MODE, true))
        }
        val sms = view.findViewById<TextView>(R.id.btnSmsLogging)
        if (ContextCompat.checkSelfPermission(requireContext(), Manifest.permission.RECEIVE_SMS) ==
            PackageManager.PERMISSION_GRANTED) sms.text = "SMS lab logging enabled"
        sms.setOnClickListener { requestSms.launch(Manifest.permission.RECEIVE_SMS) }
        val fullScreen = view.findViewById<View>(R.id.btnFullScreenAlerts)
        if (Build.VERSION.SDK_INT >= 34) {
            fullScreen.setOnClickListener {
                val context = requireContext()
                if (context.getSystemService(NotificationManager::class.java)?.canUseFullScreenIntent() != true) {
                    val intent = Intent(Settings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT,
                        Uri.parse("package:${context.packageName}"))
                    runCatching { startActivity(intent) }
                }
            }
        } else fullScreen.visibility = View.GONE

        mapOf(R.id.btnSimNormal to 0.25, R.id.btnSimLevel1 to 0.65,
            R.id.btnSimLevel2 to 1.25, R.id.btnSimLevel3 to 1.85).forEach { (id, height) ->
            view.findViewById<View>(id).setOnClickListener {
                listener?.onSimulateFloodLevel(height)
                dismiss()
            }
        }
    }
}
