package com.gabstra.myworkoutassistant.shared.sync

import java.lang.reflect.Field
import java.lang.reflect.Modifier
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap

/**
 * Deterministic textual projection of a model value graph, used as the canonical form for the
 * phone -> Wear payload identity.
 *
 * Gson output cannot be used directly as a sync identity:
 * - DAO row lists have no `ORDER BY`, so their row order is not stable;
 * - `Map` fields are written in map iteration (hash) order;
 * - `Set` fields are written in hash order, and `Enum.hashCode` is identity based.
 *
 * This writer normalizes exactly those unordered containers while preserving every ordered
 * collection: set rows, heart-rate samples, route points, workout component order, and any other
 * `List` whose order is part of the model.
 *
 * Object fields are sorted by name and prefixed with the fully-qualified runtime type name, so
 * distinct subtypes that happen to share field names never collapse to the same representation.
 * A renamed/minified class changes the identity and can trigger one extra resend; it can never
 * cause two different payloads to be treated as equal. The whole
 * reachable model graph is covered, which is a superset of the fields the Gson transport
 * serializes. Static, synthetic and transient fields are skipped, matching Gson's default
 * exclusion of runtime/synthetic state.
 */
internal object CanonicalSyncJson {

    private val fieldCache = ConcurrentHashMap<Class<*>, List<Field>>()

    fun write(value: Any?): String {
        val builder = StringBuilder(1024)
        appendValue(builder, value)
        return builder.toString()
    }

    private fun appendValue(builder: StringBuilder, value: Any?) {
        when (value) {
            null -> builder.append("null")
            is String -> appendJsonString(builder, value)
            is Char -> appendJsonString(builder, value.toString())
            is Boolean -> builder.append(if (value) "true" else "false")
            is UInt -> builder.append(value.toString())
            is ULong -> builder.append(value.toString())
            is UShort -> builder.append(value.toString())
            is UByte -> builder.append(value.toString())
            is Double -> appendFloatingPoint(builder, value.isFinite(), value.toString())
            is Float -> appendFloatingPoint(builder, value.isFinite(), value.toString())
            is Number -> builder.append(value.toString())
            is Enum<*> -> appendJsonString(builder, "${value.javaClass.name}#${value.name}")
            is UUID -> appendJsonString(builder, value.toString())
            is LocalDate -> appendJsonString(builder, value.toString())
            is LocalTime -> appendJsonString(builder, value.toString())
            is LocalDateTime -> appendJsonString(builder, value.toString())
            is Map<*, *> -> appendMap(builder, value)
            is Set<*> -> appendUnorderedSet(builder, value)
            is Collection<*> -> appendOrderedCollection(builder, value)
            is Array<*> -> appendOrderedCollection(builder, value.asList())
            is ByteArray -> appendOrderedCollection(builder, value.toList())
            is ShortArray -> appendOrderedCollection(builder, value.toList())
            is IntArray -> appendOrderedCollection(builder, value.toList())
            is LongArray -> appendOrderedCollection(builder, value.toList())
            is FloatArray -> appendOrderedCollection(builder, value.toList())
            is DoubleArray -> appendOrderedCollection(builder, value.toList())
            is CharArray -> appendOrderedCollection(builder, value.toList())
            is BooleanArray -> appendOrderedCollection(builder, value.toList())
            else -> appendObject(builder, value)
        }
    }

    private fun appendFloatingPoint(builder: StringBuilder, finite: Boolean, text: String) {
        require(finite) { "Non-finite floating point value cannot be part of a sync payload identity" }
        builder.append(text)
    }

    private fun appendMap(builder: StringBuilder, map: Map<*, *>) {
        val entries = map.entries
            .map { entry -> canonicalKeyString(entry.key) to entry.value }
            .sortedBy { it.first }
        builder.append('{')
        entries.forEachIndexed { index, (key, entryValue) ->
            if (index > 0) {
                require(entries[index - 1].first != key) {
                    "Canonical sync JSON map key collision: $key"
                }
                builder.append(',')
            }
            appendJsonString(builder, key)
            builder.append(':')
            appendValue(builder, entryValue)
        }
        builder.append('}')
    }

    private fun appendUnorderedSet(builder: StringBuilder, set: Set<*>) {
        val rendered = set.map { element -> write(element) }.sorted()
        builder.append('[')
        rendered.forEachIndexed { index, element ->
            if (index > 0) builder.append(',')
            builder.append(element)
        }
        builder.append(']')
    }

    private fun appendOrderedCollection(builder: StringBuilder, collection: Collection<*>) {
        builder.append('[')
        collection.forEachIndexed { index, element ->
            if (index > 0) builder.append(',')
            appendValue(builder, element)
        }
        builder.append(']')
    }

    private fun appendObject(builder: StringBuilder, value: Any) {
        val fields = fieldsOf(value.javaClass)
        builder.append('{')
        appendJsonString(builder, "@type")
        builder.append(':')
        appendJsonString(builder, value.javaClass.name)
        for (field in fields) {
            builder.append(',')
            appendJsonString(builder, field.name)
            builder.append(':')
            val fieldValue = try {
                field.get(value)
            } catch (exception: IllegalAccessException) {
                throw IllegalStateException(
                    "Cannot read ${value.javaClass.name}.${field.name} for the sync payload identity",
                    exception,
                )
            }
            appendValue(builder, fieldValue)
        }
        builder.append('}')
    }

    private fun canonicalKeyString(key: Any?): String = when (key) {
        null -> "null"
        is String -> key
        is UUID -> key.toString()
        is Enum<*> -> "${key.javaClass.name}#${key.name}"
        else -> write(key)
    }

    private fun appendJsonString(builder: StringBuilder, text: String) {
        builder.append('"')
        for (character in text) {
            when (character) {
                '"' -> builder.append("\\\"")
                '\\' -> builder.append("\\\\")
                '\b' -> builder.append("\\b")
                '\u000C' -> builder.append("\\f")
                '\n' -> builder.append("\\n")
                '\r' -> builder.append("\\r")
                '\t' -> builder.append("\\t")
                else -> if (character < ' ') {
                    builder.append("\\u")
                    builder.append(character.code.toString(16).padStart(4, '0'))
                } else {
                    builder.append(character)
                }
            }
        }
        builder.append('"')
    }

    /**
     * Only skip names that Kotlin/Java does not intentionally declare. A blanket `$` filter
     * would silently drop a real model field whose name contains a dollar sign, which would
     * make two different payloads hash identically.
     */
    private fun isCompilerGeneratedFieldName(name: String): Boolean =
        name == "this\$0" || name.endsWith("\$delegate")

    private fun fieldsOf(type: Class<*>): List<Field> {
        fieldCache[type]?.let { return it }
        val byName = LinkedHashMap<String, Field>()
        var current: Class<*>? = type
        while (current != null && current != Any::class.java) {
            for (field in current.declaredFields) {
                if (Modifier.isStatic(field.modifiers) ||
                    Modifier.isTransient(field.modifiers) ||
                    field.isSynthetic ||
                    isCompilerGeneratedFieldName(field.name)
                ) {
                    continue
                }
                // Most-derived declaration wins: a base class may declare the same property.
                byName.putIfAbsent(field.name, field)
            }
            current = current.superclass
        }
        val fields = byName.values.sortedBy { it.name }
        fields.forEach { field ->
            try {
                field.isAccessible = true
            } catch (exception: RuntimeException) {
                throw IllegalStateException(
                    "Cannot access ${type.name}.${field.name} for the sync payload identity",
                    exception,
                )
            }
        }
        return fields.also { fieldCache[type] = it }
    }
}
