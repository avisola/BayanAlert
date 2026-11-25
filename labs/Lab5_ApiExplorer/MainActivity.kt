package com.example.apiexplorer

import android.os.Build
import android.os.Bundle
import android.widget.Button
import android.widget.TextView
import android.widget.Toast
import androidx.activity.enableEdgeToEdge
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat

class MainActivity : AppCompatActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContentView(R.layout.activity_main)
        ViewCompat.setOnApplyWindowInsetsListener(findViewById(R.id.main)) { v, insets ->
            val systemBars = insets.getInsets(WindowInsetsCompat.Type.systemBars())
            v.setPadding(systemBars.left, systemBars.top, systemBars.right, systemBars.bottom)
            insets
        }

        // Build holds information about the device and the Android version it runs.
        // Guide Question B.3: Added Build.BRAND and Build.DEVICE
        val info = """
            Manufacturer: ${Build.MANUFACTURER}
            Brand: ${Build.BRAND}
            Model: ${Build.MODEL}
            Device: ${Build.DEVICE}
            Android version: ${Build.VERSION.RELEASE}
            API level (SDK_INT): ${Build.VERSION.SDK_INT}
        """.trimIndent()
        findViewById<TextView>(R.id.infoText).text = info

        // Apps check the API level at run time before using newer features.
        val feature = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            "API 33+ detected: newer APIs (such as the notification permission) are available."
        } else {
            "Below API 33: the app must use an older approach for these features."
        }
        findViewById<TextView>(R.id.featureText).text = feature

        findViewById<Button>(R.id.btnToast).setOnClickListener {
            Toast.makeText(
                this,
                "Running on ${Build.BRAND} (${Build.MODEL}) - API ${Build.VERSION.SDK_INT}",
                Toast.LENGTH_LONG
            ).show()
        }
    }
}
