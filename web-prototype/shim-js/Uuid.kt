package java.util

/** Stand-in for the JVM type: an opaque identifier. */
data class UUID(val value: String) {
    override fun toString() = value
    companion object {
        fun randomUUID() = UUID(js("crypto.randomUUID()") as String)
        fun fromString(value: String) = UUID(value)
    }
}

object Locale { val US = Unit; }
