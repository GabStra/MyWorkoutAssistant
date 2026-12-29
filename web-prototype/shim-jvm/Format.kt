package com.gabstra.myworkoutassistant.shared.utils

internal fun String.Companion.format(locale: java.util.Locale, pattern: String, value: Double): String =
    java.lang.String.format(locale, pattern, value)
