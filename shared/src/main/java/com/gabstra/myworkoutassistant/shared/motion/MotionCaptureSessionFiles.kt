package com.gabstra.myworkoutassistant.shared.motion

import java.io.File
import java.io.IOException
import java.nio.file.AtomicMoveNotSupportedException
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.util.UUID

/**
 * Materializes a received motion-capture export without exposing existing recordings to partial
 * writes. A transfer is first validated in full, then each file is copied beside its destination
 * and atomically renamed into place. Files that are not part of the payload are left untouched.
 */
object MotionCaptureSessionFiles {
    fun materialize(
        payloadDirectory: File,
        sessionDirectory: File,
        relativeFileNames: Collection<String>
    ): List<File> {
        require(payloadDirectory.isDirectory) {
            "Payload directory does not exist: ${payloadDirectory.absolutePath}"
        }

        val normalizedNames = relativeFileNames
            .map { normalizeRelativePath(it) }
            .distinct()
        val sources = normalizedNames.associateWith { relativePath ->
            resolveWithin(payloadDirectory, relativePath).also { source ->
                require(source.isFile) {
                    "Referenced file missing from payload: $relativePath"
                }
            }
        }

        sessionDirectory.mkdirs()
        return sources.map { (relativePath, source) ->
            val target = resolveWithin(sessionDirectory, relativePath)
            target.parentFile?.mkdirs()
            copyAtomically(source, target)
            target
        }
    }

    internal fun normalizeRelativePath(relativePath: String): String {
        require(relativePath.isNotBlank()) { "Export file name is blank" }
        require(!relativePath.contains('\\')) {
            "Export file name must use forward slashes: $relativePath"
        }
        val normalized = File(relativePath).invariantSeparatorsPath
        val segments = normalized.split('/')
        require(segments.none { it.isEmpty() || it == "." || it == ".." }) {
            "Unsafe export file path: $relativePath"
        }
        require(!File(normalized).isAbsolute) {
            "Export file path must be relative: $relativePath"
        }
        return segments.joinToString("/")
    }

    private fun resolveWithin(root: File, relativePath: String): File {
        val rootDirectory = root.canonicalFile
        val resolved = File(rootDirectory, relativePath).canonicalFile
        require(resolved == rootDirectory || resolved.path.startsWith(rootDirectory.path + File.separator)) {
            "Export file path escapes its directory: $relativePath"
        }
        return resolved
    }

    private fun copyAtomically(source: File, target: File) {
        val temporary = File(target.parentFile, ".${target.name}.${UUID.randomUUID()}.tmp")
        try {
            source.copyTo(target = temporary, overwrite = false)
            moveIntoPlace(temporary, target)
        } finally {
            if (temporary.exists()) {
                temporary.delete()
            }
        }
    }

    private fun moveIntoPlace(source: File, target: File) {
        try {
            Files.move(
                source.toPath(),
                target.toPath(),
                StandardCopyOption.ATOMIC_MOVE,
                StandardCopyOption.REPLACE_EXISTING
            )
        } catch (exception: AtomicMoveNotSupportedException) {
            Files.move(
                source.toPath(),
                target.toPath(),
                StandardCopyOption.REPLACE_EXISTING
            )
        } catch (exception: IOException) {
            // Some Android filesystems reject ATOMIC_MOVE even for same-directory renames.
            if (source.exists()) {
                Files.move(
                    source.toPath(),
                    target.toPath(),
                    StandardCopyOption.REPLACE_EXISTING
                )
            } else {
                throw exception
            }
        }
    }
}
