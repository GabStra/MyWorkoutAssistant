package com.gabstra.myworkoutassistant.e2e

import android.util.Log
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.wear.compose.material3.MaterialTheme
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import org.junit.Rule
import org.junit.Test
import org.junit.Assert.assertTrue
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class WearTimedCueCapacityE2ETest {
    @get:Rule val composeRule = createComposeRule()

    @Test fun measureCueCapacity() {
        composeRule.setContent {
            MyWorkoutAssistantTheme {
                val measurer = rememberTextMeasurer()
                val style = MaterialTheme.typography.bodySmall.copy(fontSize = 10.sp, lineHeight = 10.sp)
                val width = with(LocalDensity.current) { 112.dp.roundToPx() }
                fun fits(text: String): Boolean = !measurer.measure(text, style = style,
                    constraints = Constraints(maxWidth = width), maxLines = 3).hasVisualOverflow
                val widest = (33..126).map { it.toChar() }.maxBy { char ->
                    measurer.measure(char.toString(), style = style).size.width
                }
                val repeated = (1..200).takeWhile { fits(widest.toString().repeat(it)) }.last()
                var shortestWrappedOverflow = Int.MAX_VALUE
                for (a in 1..12) for (b in 1..12) for (c in 1..12) for (d in 1..12) {
                    val length = a + b + c + d + 3
                    if (length >= shortestWrappedOverflow) continue
                    val candidate = listOf(a, b, c, d).joinToString(" ") { widest.toString().repeat(it) }
                    if (!fits(candidate)) shortestWrappedOverflow = length
                }
                assertTrue("The 26-character cue guideline no longer fits the measured layout", shortestWrappedOverflow >= 27)
                val examples = listOf("Hold steady and keep your cadence smooth.",
                    "Hold steady and keep your cadence smooth. Make tiny knob turns as the pad warms up.")
                Log.i("CueCapacity", "widthPx=$width widest=$widest repeated=$repeated shortestWrappedOverflow=$shortestWrappedOverflow examples=" +
                    examples.joinToString { "${it.length}:${fits(it)}" })
            }
        }
        composeRule.waitForIdle()
    }
}
