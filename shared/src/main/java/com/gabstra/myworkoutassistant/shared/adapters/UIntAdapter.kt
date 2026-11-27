package com.gabstra.myworkoutassistant.shared.adapters

import com.google.gson.JsonDeserializationContext
import com.google.gson.JsonDeserializer
import com.google.gson.JsonElement
import com.google.gson.JsonObject
import com.google.gson.JsonParseException
import com.google.gson.JsonPrimitive
import com.google.gson.JsonSerializationContext
import com.google.gson.JsonSerializer
import java.lang.reflect.Type

/**
 * Gson adapter for Kotlin [UInt].
 *
 * Gson has no native support for unsigned integer value classes. A non-null `UInt` property is
 * inlined to a primitive `int` field and already round-trips as a JSON number, but a nullable
 * `UInt?` property is boxed as `kotlin.UInt` and Gson falls back to reflectively (de)serializing
 * its private `data` field. On Android that reflective write did not restore the field, so every
 * transferred value silently became `0` (lost execution order, superset round/index and rest
 * sequence across the Wear-to-phone data-layer sync).
 *
 * Minified builds make this worse: R8 renames `kotlin.UInt.data`, so the wire shape depends on the
 * exact APK mapping (`mobile` mapped it to `c`, `wear` to `d`). This adapter therefore owns a
 * stable wire name on write and accepts every shape that has legitimately been produced:
 *  - the legacy reflective object `{"data": N}` / `{"value": N}`;
 *  - any single-numeric-field object such as `{"c": N}` or `{"d": N}` from an obfuscated release,
 *    but only when it has exactly one member and that member is a JSON number (never guessed from
 *    an ambiguous multi-field object); and
 *  - a plain JSON number or numeric string, as accepted by earlier versions of this adapter.
 *
 * It still serializes to `{"data": N}` so payloads stay readable by peers that already ship an
 * adapter expecting that field. Serializing a bare number would break older reflective peers that
 * expect an object, so the object shape is kept deliberately.
 */
class UIntAdapter : JsonSerializer<UInt>, JsonDeserializer<UInt> {
    override fun serialize(src: UInt, typeOfSrc: Type, context: JsonSerializationContext): JsonElement =
        JsonObject().apply { addProperty(DATA_FIELD, src.toInt()) }

    override fun deserialize(json: JsonElement, typeOfT: Type, context: JsonDeserializationContext): UInt {
        val primitive = when {
            json.isJsonPrimitive -> json.asJsonPrimitive
            json.isJsonObject -> json.asJsonObject.toUIntPrimitive(json)
            else -> null
        } ?: throw JsonParseException("Unsupported UInt JSON: $json")

        return when {
            primitive.isNumber -> primitive.asLongOrThrow(json).toUIntChecked(json)
            primitive.isString -> primitive.asString.toUIntOrNull()
                ?: throw JsonParseException("Unsupported UInt string: $primitive")
            else -> throw JsonParseException("Unsupported UInt JSON: $json")
        }
    }

    /**
     * Extracts the numeric payload of a boxed-`UInt` object.
     *
     * A known field name wins. Otherwise a legacy obfuscated payload is accepted only when the
     * object has exactly one member and that member is numeric; anything else is ambiguous and is
     * left to the caller to reject with the original JSON for diagnostics.
     */
    private fun JsonObject.toUIntPrimitive(json: JsonElement): JsonPrimitive? {
        val named = get(DATA_FIELD) ?: get(VALUE_FIELD)
        if (named != null) {
            return named.takeIf { it.isJsonPrimitive }?.asJsonPrimitive
                ?: throw JsonParseException("Unsupported UInt JSON: $json")
        }
        if (size() != 1) return null
        val only = entrySet().single().value
        if (!only.isJsonPrimitive) return null
        return only.asJsonPrimitive.takeIf { it.isNumber }
    }

    private fun JsonPrimitive.asLongOrThrow(json: JsonElement): Long = try {
        asLong
    } catch (exception: NumberFormatException) {
        throw JsonParseException("Unsupported UInt JSON: $json", exception)
    }

    /**
     * Accepts the full unsigned 32-bit range plus the negative `Int` range that `addProperty(Int)`
     * / reflective `int` serialization can produce for values above [Int.MAX_VALUE]. Anything wider
     * would silently truncate and is rejected.
     */
    private fun Long.toUIntChecked(json: JsonElement): UInt {
        if (this < Int.MIN_VALUE.toLong() || this > UInt.MAX_VALUE.toLong()) {
            throw JsonParseException("UInt JSON out of range: $json")
        }
        return toUInt()
    }

    private companion object {
        // Mirrors the field name Gson reflects from kotlin.UInt's private `data` backing field.
        const val DATA_FIELD = "data"
        const val VALUE_FIELD = "value"
    }
}
