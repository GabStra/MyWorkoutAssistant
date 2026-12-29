package androidx.compose.ui.graphics

// The only part of Compose's Color the mesh code uses: a packed sRGB value and its channels.
data class Color(val value: ULong) {
    private fun channel(shift: Int) = ((value.toLong() ushr shift) and 0xFF) / 255f
    val red get() = channel(16)
    val green get() = channel(8)
    val blue get() = channel(0)
    val alpha get() = channel(24)
    companion object { val Black = Color(0xFF000000uL) }
}

// Functions rather than constructors: on the JVM a ULong and a Long constructor would clash.
fun Color(argb: Long): Color = Color(argb.toULong())
fun Color(red: Int, green: Int, blue: Int): Color =
    Color(0xFF000000L or (red.toLong() shl 16) or (green.toLong() shl 8) or blue.toLong())
