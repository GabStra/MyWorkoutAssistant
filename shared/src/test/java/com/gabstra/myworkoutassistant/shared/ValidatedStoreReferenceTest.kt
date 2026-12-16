package com.gabstra.myworkoutassistant.shared

import com.gabstra.myworkoutassistant.shared.sync.ValidatedStoreReference
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementRef
import java.util.UUID
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class ValidatedStoreReferenceTest {
    @get:Rule val temp = TemporaryFolder()

    @Test fun onlyAnUnchangedValidatedPairCanSkipAndAssetFailuresAreNotCacheMisses() {
        val shared = temp.newFolder("shared")
        val personal = temp.newFolder("personal")
        val repo = WorkoutStoreRepository(personal, shared)
        val asset = ExerciseMovementRef.forWearSkeletonJson("fixture", "{}")
        val exercise = ExerciseDefinition(
            UUID.randomUUID(), name = "fixture", exerciseType = ExerciseType.WEIGHT, movementRef = asset,
        )
        val store = WorkoutStore(
            birthDateYear = 1989, weightKg = 70.0, progressionPercentageAmount = 2.5,
            exerciseDefinitions = listOf(exercise),
        )
        repo.saveWorkoutStore(store)
        val cache = temp.newFile()
        var valid = true
        fun reference(key: Int = 1) = ValidatedStoreReference(cache, byteArrayOf(key.toByte())) {
            assertEquals(listOf(asset), it.toList())
            check(valid)
        }
        assertFalse(repo.applySyncSnapshot(reference()) { store })
        assertTrue(repo.applySyncSnapshot(reference()) { error("decoded unchanged files") })
        valid = false
        assertThrows(IllegalStateException::class.java) { repo.applySyncSnapshot(reference()) { store } }
        valid = true
        assertFalse(repo.applySyncSnapshot(reference(2)) { null })
        cache.writeBytes(cache.readBytes().dropLast(1).toByteArray())
        assertFalse(repo.applySyncSnapshot(reference()) { store })
        for (dir in listOf(shared, personal)) {
            val file = dir.resolve("workout_store.json")
            val original = file.readBytes()
            file.appendText(" ")
            assertFalse(repo.applySyncSnapshot(reference()) { null })
            file.writeBytes(original)
            assertTrue(repo.applySyncSnapshot(reference()) { error("expected exact match") })
        }
        val changed = store.copy(weightKg = 72.0)
        assertFalse(repo.applySyncSnapshot(reference(2)) { changed })
        assertEquals(72.0, repo.getWorkoutStore().weightKg, 0.0)
        assertFalse(repo.applySyncSnapshot(reference(2)) { changed })
        assertTrue(repo.applySyncSnapshot(reference(2)) { error("expected warmed proof") })
    }
}
