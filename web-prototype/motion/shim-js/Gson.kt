package com.google.gson

// The part of Gson's tree API the renderer sources use, over the browser's own JSON parser.
open class JsonElement internal constructor(internal val raw: dynamic) {
    val isJsonNull: Boolean get() = raw == null
    val isJsonArray: Boolean get() = js("Array").isArray(raw) as Boolean
    val isJsonObject: Boolean get() = !isJsonNull && !isJsonArray && jsTypeOf(raw) == "object"
    val isJsonPrimitive: Boolean get() = jsTypeOf(raw).let { it == "string" || it == "number" || it == "boolean" }
    val asJsonObject: JsonObject get() = this as JsonObject
    val asJsonArray: JsonArray get() = this as JsonArray
    val asJsonPrimitive: JsonPrimitive get() = this as JsonPrimitive
    private fun number(): Double {
        val result = js("Number")(raw) as Double
        if (!isJsonPrimitive || result.isNaN()) throw NumberFormatException("Not a number: $raw")
        return result
    }
    val asDouble: Double get() = number()
    val asFloat: Float get() = number().toFloat()
    val asInt: Int get() = number().toInt()
    val asLong: Long get() = number().toLong()
    val asBoolean: Boolean get() = raw == true || raw == "true"
    val asString: String get() { check(isJsonPrimitive) { "Not a string" }; return "$raw" }
    fun deepCopy(): JsonElement = JsonParser.parseString(toString())
    override fun toString(): String = js("JSON").stringify(raw) as String
    override fun equals(other: Any?): Boolean = other is JsonElement && other.toString() == toString()
    override fun hashCode(): Int = toString().hashCode()
}

class JsonNull internal constructor() : JsonElement(null)
class JsonPrimitive internal constructor(raw: dynamic) : JsonElement(raw as Any?) {
    val isNumber: Boolean get() = jsTypeOf(raw) == "number"
    val isString: Boolean get() = jsTypeOf(raw) == "string"
    val isBoolean: Boolean get() = jsTypeOf(raw) == "boolean"
}

class JsonArray internal constructor(raw: dynamic) : JsonElement(raw as Any?), Iterable<JsonElement> {
    private val items: List<JsonElement> by lazy { (raw.unsafeCast<Array<Any?>>()).map { wrap(it) } }
    fun size(): Int = items.size
    operator fun get(index: Int): JsonElement = items[index]
    override fun iterator(): Iterator<JsonElement> = items.iterator()
}

class JsonObject internal constructor(raw: dynamic) : JsonElement(raw as Any?) {
    private val members: LinkedHashMap<String, JsonElement> by lazy {
        val keys = js("Object").keys(raw).unsafeCast<Array<String>>()
        LinkedHashMap<String, JsonElement>().also { map -> keys.forEach { map[it] = wrap(raw[it]) } }
    }
    // Java's get is a platform type: a missing member is a null the caller may or may not check.
    operator fun get(name: String): JsonElement = members[name].unsafeCast<JsonElement>()
    fun has(name: String): Boolean = name in members
    fun size(): Int = members.size
    fun keySet(): Set<String> = members.keys
    fun entrySet(): Set<Map.Entry<String, JsonElement>> = members.entries
    // Java returns null here for a missing member; callers treat it that way.
    fun getAsJsonObject(name: String): JsonObject = (members[name] as JsonObject?).unsafeCast<JsonObject>()
    fun getAsJsonPrimitive(name: String): JsonPrimitive = (members[name] as JsonPrimitive?).unsafeCast<JsonPrimitive>()
    fun getAsJsonArray(name: String): JsonArray = (members[name] as JsonArray?).unsafeCast<JsonArray>()
}

private fun wrap(raw: dynamic): JsonElement = when {
    raw == null -> JsonNull()
    js("Array").isArray(raw) as Boolean -> JsonArray(raw)
    jsTypeOf(raw) == "object" -> JsonObject(raw)
    else -> JsonPrimitive(raw)
}

object JsonParser {
    fun parseString(json: String): JsonElement = wrap(js("JSON").parse(json))
}
