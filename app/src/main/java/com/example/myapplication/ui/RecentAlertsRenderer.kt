package com.example.myapplication.ui

import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.view.LayoutInflater
import android.view.View
import android.widget.LinearLayout
import android.widget.TextView
import com.example.myapplication.R
import com.example.myapplication.core.AlertHistoryItem

/**
 * Populates the Recent Alerts card container with styled alert history rows.
 */
object RecentAlertsRenderer {

    private const val MAX_VISIBLE_ROWS = 5

    fun render(
        container: LinearLayout,
        emptyView: TextView,
        items: List<AlertHistoryItem>
    ) {
        container.removeAllViews()

        if (items.isEmpty()) {
            emptyView.visibility = View.VISIBLE
            return
        }

        emptyView.visibility = View.GONE
        val inflater = LayoutInflater.from(container.context)

        items.take(MAX_VISIBLE_ROWS).forEach { item ->
            val row = inflater.inflate(R.layout.item_recent_alert, container, false)
            val badge = row.findViewById<TextView>(R.id.tvBadgeLevel)
            val summary = row.findViewById<TextView>(R.id.tvHistorySummary)
            val time = row.findViewById<TextView>(R.id.tvHistoryTime)

            badge.text = item.floodLevel.badgeLabel
            val bg = badge.background.mutate() as? GradientDrawable
            bg?.setColor(Color.parseColor(item.floodLevel.hexColor))

            summary.text = item.summary
            time.text = item.formattedTime

            container.addView(row)
        }
    }
}
