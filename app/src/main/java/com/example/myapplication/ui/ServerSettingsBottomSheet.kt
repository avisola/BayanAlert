package com.example.myapplication.ui

import android.content.Intent
import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.EditText
import android.widget.TextView
import android.widget.Toast
import com.example.myapplication.R
import com.example.myapplication.core.AlertManager
import com.google.android.material.bottomsheet.BottomSheetDialogFragment
import com.google.android.material.button.MaterialButton
import com.google.firebase.messaging.FirebaseMessaging

/**
 * Clean modal bottom sheet for server URL configuration, token sync,
 * editing resident details, and local flood level simulation.
 */
class ServerSettingsBottomSheet : BottomSheetDialogFragment() {

    interface Listener {
        fun onSimulateFloodLevel(waterLevel: Double, alertLevelCode: String)
        fun onServerUrlUpdated()
    }

    var listener: Listener? = null

    private val alertManager by lazy { AlertManager.getInstance(requireContext()) }

    override fun onCreateView(
        inflater: LayoutInflater,
        container: ViewGroup?,
        savedInstanceState: Bundle?
    ): View {
        return inflater.inflate(R.layout.bottom_sheet_server_settings, container, false)
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        super.onViewCreated(view, savedInstanceState)

        val tvConnStatus = view.findViewById<TextView>(R.id.tvSheetConnStatus)
        val etServerUrl = view.findViewById<EditText>(R.id.etSheetServerUrl)
        val btnPing = view.findViewById<MaterialButton>(R.id.btnSheetPing)
        val btnSyncToken = view.findViewById<MaterialButton>(R.id.btnSheetSyncToken)
        val tvTokenStatus = view.findViewById<TextView>(R.id.tvSheetTokenStatus)
        val btnEditProfile = view.findViewById<MaterialButton>(R.id.btnSheetEditProfile)

        etServerUrl.setText(alertManager.getServerUrl())
        val storedToken = alertManager.getStoredToken()
        tvTokenStatus.text = if (storedToken != null) {
            "FCM Token: …${storedToken.takeLast(12)} | SMS: ${alertManager.getStoredPhoneNumber() ?: "not set"}"
        } else {
            "FCM Token: Initializing…"
        }

        alertManager.fetchServerStatus { status ->
            activity?.runOnUiThread {
                tvConnStatus.text = if (status != null) {
                    if (status.mqttConnected) "Server: Online • MQTT Connected"
                    else "Server: Online • MQTT Offline"
                } else {
                    "Server: Offline (${alertManager.getServerUrl()})"
                }
            }
        }

        btnPing.setOnClickListener {
            val url = etServerUrl.text.toString().trim()
            if (url.isNotEmpty()) {
                alertManager.setServerUrl(url)
                listener?.onServerUrlUpdated()
            }
            tvConnStatus.text = "Pinging server…"
            alertManager.pingServer { ok, msg ->
                activity?.runOnUiThread {
                    tvConnStatus.text = if (ok) "Online — $msg" else "Unreachable ($msg)"
                    Toast.makeText(
                        requireContext(),
                        if (ok) "Alert Server Online!" else "Server unreachable",
                        Toast.LENGTH_SHORT
                    ).show()
                }
            }
        }

        btnSyncToken.setOnClickListener {
            val url = etServerUrl.text.toString().trim()
            if (url.isNotEmpty()) {
                alertManager.setServerUrl(url)
                listener?.onServerUrlUpdated()
            }
            FirebaseMessaging.getInstance().token.addOnCompleteListener { task ->
                if (task.isSuccessful) {
                    val token = task.result
                    val phone = alertManager.getStoredPhoneNumber()
                    alertManager.registerDeviceToken(token, phone) { ok, msg ->
                        activity?.runOnUiThread {
                            tvTokenStatus.text = if (ok) {
                                "Synced ✓ | SMS: ${phone ?: "not set"}"
                            } else {
                                "Offline ($msg)"
                            }
                        }
                    }
                } else {
                    tvTokenStatus.text = "FCM token unavailable on this device"
                }
            }
        }

        btnEditProfile.setOnClickListener {
            dismiss()
            val intent = Intent(requireContext(), SetupActivity::class.java).apply {
                putExtra(SetupActivity.EXTRA_EDIT_MODE, true)
            }
            startActivity(intent)
        }

        view.findViewById<MaterialButton>(R.id.btnSimNormal).setOnClickListener {
            listener?.onSimulateFloodLevel(0.25, "NORMAL")
            dismiss()
        }
        view.findViewById<MaterialButton>(R.id.btnSimLevel1).setOnClickListener {
            listener?.onSimulateFloodLevel(0.65, "LEVEL 1")
            dismiss()
        }
        view.findViewById<MaterialButton>(R.id.btnSimLevel2).setOnClickListener {
            listener?.onSimulateFloodLevel(1.25, "LEVEL 2")
            dismiss()
        }
        view.findViewById<MaterialButton>(R.id.btnSimLevel3).setOnClickListener {
            listener?.onSimulateFloodLevel(1.85, "LEVEL 3")
            dismiss()
        }
    }
}
