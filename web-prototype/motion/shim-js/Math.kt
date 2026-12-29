package com.gabstra.myworkoutassistant.motionrenderer

// java.lang.Math, which the renderer sources call directly.
object Math {
    const val PI = kotlin.math.PI
    fun pow(a: Double, b: Double): Double = js("Math.pow(a, b)") as Double
    fun ulp(value: Double): Double = kotlin.math.abs(value) * 2.220446049250313E-16
}
