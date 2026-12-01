package com.example.backgroundservicelab

import android.app.Service
import android.content.Intent
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.util.Log

class LogService : Service() {

    private val handler = Handler(Looper.getMainLooper())
    private var counter = 0

    // This block of work repeats every 2 seconds until the service is stopped.
    private val logTask = object : Runnable {
        override fun run() {
            counter++
            Log.d(TAG, "Service is running... tick #$counter")
            handler.postDelayed(this, 2000)
        }
    }

    override fun onCreate() {
        super.onCreate()
        Log.d(TAG, "onCreate: service created")
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        Log.d(TAG, "onStartCommand: service started")
        handler.removeCallbacks(logTask) // no duplicate timers
        handler.post(logTask)
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        handler.removeCallbacks(logTask)
        Log.d(TAG, "onDestroy: service stopped after $counter ticks")
        super.onDestroy()
    }

    // This is a started service, not a bound service, so nothing binds to it.
    override fun onBind(intent: Intent?): IBinder? = null

    companion object {
        private const val TAG = "LogService"
    }
}
