package com.example.broadcastlab

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.Uri
import android.net.wifi.WifiManager
import android.os.Build
import android.os.Bundle
import android.util.Log
import android.widget.Button
import android.widget.TextView
import android.widget.Toast
import androidx.activity.enableEdgeToEdge
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat

class MainActivity : AppCompatActivity() {

    private lateinit var eventText: TextView

    // The receiver: Android calls onReceive() each time a matching broadcast arrives.
    private val receiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            val message = when (intent.action) {
                Intent.ACTION_AIRPLANE_MODE_CHANGED -> {
                    val isOn = intent.getBooleanExtra("state", false)
                    "Airplane mode is now " + if (isOn) "ON" else "OFF"
                }
                WifiManager.WIFI_STATE_CHANGED_ACTION -> {
                    val state = intent.getIntExtra(
                        WifiManager.EXTRA_WIFI_STATE,
                        WifiManager.WIFI_STATE_UNKNOWN
                    )
                    val name = when (state) {
                        WifiManager.WIFI_STATE_ENABLED -> "ENABLED"
                        WifiManager.WIFI_STATE_ENABLING -> "ENABLING"
                        WifiManager.WIFI_STATE_DISABLED -> "DISABLED"
                        WifiManager.WIFI_STATE_DISABLING -> "DISABLING"
                        else -> "UNKNOWN"
                    }
                    "Wi-Fi state changed: $name"
                }
                Intent.ACTION_POWER_CONNECTED -> "Power connected: Device is charging"
                Intent.ACTION_BATTERY_LOW -> "Battery is LOW!"
                else -> "Unhandled broadcast: ${intent.action}"
            }
            showEvent(message)
            Toast.makeText(context, message, Toast.LENGTH_SHORT).show()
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

        eventText = findViewById(R.id.eventText)

        // Part E: Practice an implicit intent
        findViewById<Button>(R.id.btnOpenWeb).setOnClickListener {
            val webIntent = Intent(Intent.ACTION_VIEW, Uri.parse("https://developer.android.com"))
            startActivity(webIntent)
        }
    }

    override fun onStart() {
        super.onStart()
        val filter = IntentFilter().apply {
            addAction(Intent.ACTION_AIRPLANE_MODE_CHANGED)
            addAction(WifiManager.WIFI_STATE_CHANGED_ACTION)
            addAction(Intent.ACTION_POWER_CONNECTED)
            addAction(Intent.ACTION_BATTERY_LOW)
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            registerReceiver(receiver, filter, Context.RECEIVER_EXPORTED)
        } else {
            registerReceiver(receiver, filter)
        }
        showEvent("Receiver registered")
    }

    override fun onStop() {
        super.onStop()
        unregisterReceiver(receiver)
        Log.d(TAG, "Receiver unregistered")
    }

    private fun showEvent(message: String) {
        Log.d(TAG, message)
        eventText.append("$message\n")
    }

    companion object {
        private const val TAG = "BroadcastLab"
    }
}
