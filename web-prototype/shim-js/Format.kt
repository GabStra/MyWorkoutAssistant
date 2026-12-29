package com.gabstra.myworkoutassistant.shared.utils

/** String.format is JVM only. The shared code uses it as "%.6f" and, with a locale, "%.2f". */
internal fun String.format(value: Double): String {
    check(this == "%.6f")
    return value.asDynamic().toFixed(6) as String
}

internal fun String.Companion.format(@Suppress("UNUSED_PARAMETER") locale: Any, pattern: String, value: Double): String {
    check(pattern == "%.2f")
    return value.asDynamic().toFixed(2) as String
}
