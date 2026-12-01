package com.example.backgroundservicelab

import android.content.Intent
import android.os.Bundle
import android.widget.Button
import android.widget.TextView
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

        val statusText = findViewById<TextView>(R.id.statusText)
        val serviceIntent = Intent(this, LogService::class.java)

        findViewById<Button>(R.id.btnStart).setOnClickListener {
            startService(serviceIntent)
            statusText.text = "Service started. Open Logcat to watch it."
        }

        findViewById<Button>(R.id.btnStop).setOnClickListener {
            stopService(serviceIntent)
            statusText.text = "Service stopped."
        }
    }
}
