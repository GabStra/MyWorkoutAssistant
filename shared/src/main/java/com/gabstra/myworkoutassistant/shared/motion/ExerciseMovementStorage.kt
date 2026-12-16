package com.gabstra.myworkoutassistant.shared.motion

import android.content.Context
import com.gabstra.myworkoutassistant.shared.compressString
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.InputStream
import java.util.UUID
import java.util.zip.GZIPInputStream

object ExerciseMovementStorage {
    private const val DIRECTORY_NAME = "exercise_movements"
    private const val LEGACY_JSON_EXTENSION = ".json"
    private const val COMPRESSED_JSON_EXTENSION = ".json.gz"

    /** File names are hints only. The receiver must still validate the referenced contents. */
    internal fun cachedContentHashes(context: Context): List<String> =
        File(context.filesDir, DIRECTORY_NAME).list().orEmpty().asSequence()
            .filter { it.endsWith(COMPRESSED_JSON_EXTENSION) }
            .map { it.removeSuffix(COMPRESSED_JSON_EXTENSION) }
            .filter { it.length == 64 && it.all { c -> c in '0'..'9' || c in 'a'..'f' } }
            .take(400).toList()

    fun readMovementJson(context: Context, movementRef: ExerciseMovementRef): String? {
        if (!ExerciseMovementRef.supports(movementRef)) {
            return null
        }

        listOf(compressedMovementFile(context, movementRef), legacyCompressedMovementFile(context, movementRef))
            .distinctBy { it.path }.forEach { compressedMovementFile ->
                if (compressedMovementFile.exists()) {
                    val json = if (compressedMovementFile.length() > ExerciseMovementBundleCodec.MAX_BUNDLE_BYTES * 2L) {
                        null
                    } else {
                        runCatching { decompressMovement(compressedMovementFile.inputStream()) }.getOrNull()
                    }
                    if (json != null && validPayload(json, movementRef)) return json
                }
            }

        val legacyMovementFile = legacyMovementFile(context, movementRef)
        if (!legacyMovementFile.exists()) {
            return null
        }

        if (legacyMovementFile.length() > ExerciseMovementBundleCodec.MAX_BUNDLE_BYTES) return null
        val json = runCatching { legacyMovementFile.readText(Charsets.UTF_8) }.getOrNull() ?: return null
        return json.takeIf { validPayload(json, movementRef) }
    }

    fun readCompressedMovementJsonBytes(context: Context, movementRef: ExerciseMovementRef): ByteArray? {
        if (!ExerciseMovementRef.supports(movementRef)) {
            return null
        }

        val compressedMovementFile = listOf(compressedMovementFile(context, movementRef),
            legacyCompressedMovementFile(context, movementRef)).firstOrNull { it.exists() }
        if (compressedMovementFile != null) {
            if (compressedMovementFile.length() > ExerciseMovementBundleCodec.MAX_BUNDLE_BYTES * 2L) return null
            val compressedBytes = runCatching {
                compressedMovementFile.inputStream().use { input ->
                    val output = ByteArrayOutputStream()
                    val buffer = ByteArray(DEFAULT_BUFFER_SIZE)
                    var totalBytes = 0
                    while (true) {
                        val count = input.read(buffer)
                        if (count < 0) break
                        totalBytes += count
                        if (totalBytes > ExerciseMovementBundleCodec.MAX_BUNDLE_BYTES * 2) {
                            return null
                        }
                        output.write(buffer, 0, count)
                    }
                    output.toByteArray()
                }
            }.getOrNull() ?: return null
            val json = runCatching { decompressMovement(compressedBytes.inputStream()) }.getOrNull()
            if (json != null && validPayload(json, movementRef)) {
                return compressedBytes
            }
        }

        return readMovementJson(context, movementRef)?.let { json -> compressString(json) }
    }

    fun writeMovementJson(
        context: Context,
        movementRef: ExerciseMovementRef,
        json: String,
    ) {
        require(ExerciseMovementRef.supports(movementRef)) {
            "Unsupported exercise movement format: ${movementRef.format}"
        }
        require(movementRef.contentHash.equals(ExerciseMovementRef.contentHashFor(json), ignoreCase = true)) {
            "Exercise movement content hash does not match the provided reference"
        }
        validatePayload(json, movementRef)

        writeCompressedMovementJsonBytes(
            context = context,
            movementRef = movementRef,
            compressedJson = compressString(json),
        )
    }

    fun writeCompressedMovementJsonBytes(
        context: Context,
        movementRef: ExerciseMovementRef,
        compressedJson: ByteArray,
    ) {
        require(ExerciseMovementRef.supports(movementRef)) {
            "Unsupported exercise movement format: ${movementRef.format}"
        }
        require(compressedJson.size <= ExerciseMovementBundleCodec.MAX_BUNDLE_BYTES * 2) {
            "Compressed exercise movement exceeds size limit."
        }
        val json = decompressMovement(compressedJson.inputStream())
        require(contentHashMatches(json, movementRef)) {
            "Exercise movement content hash does not match the provided reference"
        }
        validatePayload(json, movementRef)

        val movementFile = compressedMovementFile(context, movementRef)
        movementFile.parentFile?.mkdirs()
        val tempFile = File.createTempFile("${movementFile.name}.${UUID.randomUUID()}.", ".tmp", movementFile.parentFile)
        try {
            tempFile.writeBytes(compressedJson)
            if (!movementFile.exists() && !tempFile.renameTo(movementFile) && !movementFile.exists()) {
                error("Could not commit exercise movement file: ${movementFile.name}")
            }
        } finally {
            tempFile.delete()
        }
    }

    private fun decompressMovement(input: InputStream): String {
        val output = ByteArrayOutputStream()
        GZIPInputStream(input).use { gzip ->
            val buffer = ByteArray(DEFAULT_BUFFER_SIZE)
            var totalBytes = 0
            while (true) {
                val count = gzip.read(buffer)
                if (count < 0) break
                totalBytes += count
                require(totalBytes <= ExerciseMovementBundleCodec.MAX_BUNDLE_BYTES) {
                    "Exercise movement exceeds size limit."
                }
                output.write(buffer, 0, count)
            }
        }
        return output.toByteArray().toString(Charsets.UTF_8)
    }

    private fun compressedMovementFile(context: Context, movementRef: ExerciseMovementRef): File {
        val directory = File(context.filesDir, DIRECTORY_NAME)
        return File(directory, "${movementRef.contentHash.lowercase()}$COMPRESSED_JSON_EXTENSION")
    }

    private fun legacyCompressedMovementFile(context: Context, movementRef: ExerciseMovementRef): File =
        File(File(context.filesDir, DIRECTORY_NAME), movementFileName(movementRef, COMPRESSED_JSON_EXTENSION))

    private fun legacyMovementFile(context: Context, movementRef: ExerciseMovementRef): File =
        File(File(context.filesDir, DIRECTORY_NAME), movementFileName(movementRef, LEGACY_JSON_EXTENSION))

    private fun movementFileName(movementRef: ExerciseMovementRef, extension: String): String {
        val movementId = movementRef.movementId
        val safeName = sanitizeMovementId(movementId)
        val suffix = ExerciseMovementRef.contentHashFor("${movementRef.format}:$movementId").take(12)
        return "$safeName-$suffix$extension"
    }

    private fun sanitizeMovementId(movementId: String): String {
        val safeName = movementId
            .map { char ->
                when {
                    char.isLetterOrDigit() || char == '.' || char == '_' || char == '-' -> char
                    else -> '_'
                }
            }
            .joinToString(separator = "")
            .trim('_', '.', '-')
            .take(80)

        return safeName.ifBlank { "movement" }
    }

    private fun contentHashMatches(json: String, movementRef: ExerciseMovementRef): Boolean {
        val expectedHash = movementRef.contentHash
        if (expectedHash.isBlank()) return false
        val actualHash = ExerciseMovementRef.contentHashFor(json)
        return actualHash.equals(expectedHash, ignoreCase = true)
    }

    private fun validPayload(json: String, movementRef: ExerciseMovementRef): Boolean =
        contentHashMatches(json, movementRef) && runCatching { validatePayload(json, movementRef) }.isSuccess

    private fun validatePayload(json: String, movementRef: ExerciseMovementRef) {
        when (movementRef.format) {
            ExerciseMovementRef.FORMAT_WEAR_SKELETON_JSON -> {
                require(movementRef.version == 1) { "Unsupported exercise movement version: ${movementRef.version}" }
            }
            ExerciseMovementBundleCodec.FORMAT -> {
                require(movementRef.version == ExerciseMovementBundleCodec.VERSION) {
                    "Unsupported exercise movement version: ${movementRef.version}"
                }
                ExerciseMovementBundleCodec.decode(json)
            }
            else -> error("Unsupported exercise movement format: ${movementRef.format}")
        }
    }
}
