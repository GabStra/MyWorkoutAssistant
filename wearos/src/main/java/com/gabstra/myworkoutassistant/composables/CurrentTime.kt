package com.gabstra.myworkoutassistant.composables

import android.annotation.SuppressLint
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.withStyle
import androidx.wear.compose.material3.MaterialTheme
import kotlinx.coroutines.delay
import java.time.Duration
import java.time.LocalDateTime
import java.time.temporal.ChronoUnit
import com.gabstra.myworkoutassistant.presentation.theme.numeralMicro

@SuppressLint("DefaultLocale")
@Composable
fun CurrentTime() {
    var currentTime by remember { mutableStateOf(LocalDateTime.now()) }
    var showDots by remember { mutableStateOf(true) }

    val blink = decorativeAnimationsEnabled
    LaunchedEffect(blink) {
        while (true) {
            val now = LocalDateTime.now()
            currentTime = now
            showDots = !blink || now.nano < 500_000_000
            // The dimmed clock has no seconds field. Sleep until its text changes.
            val nextUpdate = when {
                !blink -> now.truncatedTo(ChronoUnit.MINUTES).plusMinutes(1)
                showDots -> now.withNano(500_000_000)
                else -> now.truncatedTo(ChronoUnit.SECONDS).plusSeconds(1)
            }
            delay((Duration.between(now, nextUpdate).toNanos() + 999_999L) / 1_000_000L)
        }
    }

    val colonColor = if (showDots) MaterialTheme.colorScheme.onBackground else MaterialTheme.colorScheme.surfaceContainerHigh
    val textColor = MaterialTheme.colorScheme.onBackground

    val annotatedText = remember(currentTime.hour, currentTime.minute, colonColor, textColor) {
        buildAnnotatedString {
            withStyle(SpanStyle(color = textColor)) {
                append(String.format("%02d", currentTime.hour))
            }
            withStyle(SpanStyle(color = colonColor)) {
                append(":")
            }
            withStyle(SpanStyle(color = textColor)) {
                append(String.format("%02d", currentTime.minute))
            }
        }
    }

    TightNumericText(
        text = annotatedText,
        style = MaterialTheme.typography.numeralMicro,
        textAlign = TextAlign.Center
    )
}

