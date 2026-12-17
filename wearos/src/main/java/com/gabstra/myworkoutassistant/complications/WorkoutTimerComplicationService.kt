package com.gabstra.myworkoutassistant.complications

import android.app.PendingIntent
import android.content.Intent
import androidx.wear.watchface.complications.data.ComplicationData
import androidx.wear.watchface.complications.data.ComplicationText
import androidx.wear.watchface.complications.data.ComplicationType
import androidx.wear.watchface.complications.data.LongTextComplicationData
import androidx.wear.watchface.complications.data.NoDataComplicationData
import androidx.wear.watchface.complications.data.PlainComplicationText
import androidx.wear.watchface.complications.data.ShortTextComplicationData
import androidx.wear.watchface.complications.datasource.ComplicationDataSourceService
import androidx.wear.watchface.complications.datasource.ComplicationRequest
import com.gabstra.myworkoutassistant.MainActivity
import com.gabstra.myworkoutassistant.R

/**
 * Exposes the active workout timer as complication data, so any watch face slot can show the
 * countdown (the Now Bar cue itself is icon-only).
 */
class WorkoutTimerComplicationService : ComplicationDataSourceService() {

    override fun onComplicationRequest(
        request: ComplicationRequest,
        listener: ComplicationRequestListener,
    ) {
        val text = WorkoutComplication.currentText(this)
        val description = WorkoutComplication.currentText(this, description = true)
        if (text == null || description == null) {
            listener.onComplicationData(NoDataComplicationData())
            return
        }
        listener.onComplicationData(
            buildData(request.complicationType, WorkoutComplication.currentLabel(this), text, description)
        )
    }

    override fun getPreviewData(type: ComplicationType): ComplicationData {
        val label = getString(R.string.wear_complication_set)
        return buildData(
            type, label, PlainComplicationText.Builder("12:34").build(),
            PlainComplicationText.Builder(getString(R.string.wear_complication_cd, label, "12:34")).build()
        )
    }

    private fun buildData(
        type: ComplicationType,
        label: String,
        text: ComplicationText,
        contentDescription: ComplicationText
    ): ComplicationData {
        val title = PlainComplicationText.Builder(label).build()
        val tapAction = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        return when (type) {
            ComplicationType.LONG_TEXT ->
                LongTextComplicationData.Builder(text, contentDescription)
                    .setTitle(title)
                    .setTapAction(tapAction)
                    .build()

            else ->
                ShortTextComplicationData.Builder(text, contentDescription)
                    .setTitle(title)
                    .setTapAction(tapAction)
                    .build()
        }
    }
}
