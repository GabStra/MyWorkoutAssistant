package com.gabstra.myworkoutassistant.sync

import android.content.Context
import android.util.Log
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSessionEntity
import com.gabstra.myworkoutassistant.shared.motion.isFreeformSession
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.shared.profile.UserProfile
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.flow.catch
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.flatMapLatest
import kotlinx.coroutines.flow.flowOf

data class SensorSessionCatalogItem(
    val profileId: String,
    val profileName: String,
    val isActiveProfile: Boolean,
    val session: MotionCaptureSessionEntity,
    val segmentCount: Int,
) {
    val isFreeform: Boolean = session.isFreeformSession()
}

/**
 * Reads sensor sessions from every profile database, not only the currently selected profile.
 * A watch can record while its local profile differs from the phone's active profile, and the
 * receiver correctly files that payload under the watch profile. The catalog makes those
 * recordings visible instead of silently hiding them.
 */
object SensorSessionCatalog {
    @OptIn(ExperimentalCoroutinesApi::class)
    fun observe(context: Context): Flow<List<SensorSessionCatalogItem>> =
        callbackFlow {
            val handle = Profiles.observeProfileIndex(context) { index ->
                trySend(index)
            }
            awaitClose { handle.close() }
        }
            .distinctUntilChanged()
            .flatMapLatest { index ->
                observeProfiles(context, index.profiles, index.activeProfileId)
            }

    private fun observeProfiles(
        context: Context,
        profiles: List<UserProfile>,
        activeProfileId: String,
    ): Flow<List<SensorSessionCatalogItem>> {
        if (profiles.isEmpty()) return flowOf(emptyList())
        val flows = profiles.map { profile ->
            val dao = AppDatabase.getDatabase(context, profile.id).motionCaptureSyncDao()
            combine(
                dao.observeAllSessions(),
                dao.observeSegmentCounts()
            ) { sessions, segmentCounts ->
                val countBySession = segmentCounts.associate { it.sessionId to it.segmentCount }
                sessions.map { session ->
                    SensorSessionCatalogItem(
                        profileId = profile.id,
                        profileName = profile.name,
                        isActiveProfile = profile.id == activeProfileId,
                        session = session,
                        segmentCount = countBySession[session.id] ?: 0,
                    )
                }
            }.catch { exception ->
                Log.w(TAG, "Could not observe sensor sessions for profile ${profile.id}", exception)
                emit(emptyList())
            }
        }

        return combine(flows) { perProfile ->
            perProfile.flatMap { it }.sortedWith(sessionRecencyComparator)
        }
    }

    /** Returns null for a profile this phone no longer knows; never the active profile. */
    fun profileName(context: Context, profileId: String): String? =
        profileNameFrom(profiles = Profiles.profiles(context), profileId = profileId)

    internal fun profileNameFrom(
        profiles: List<UserProfile>,
        profileId: String,
    ): String? = profiles.firstOrNull { it.id == profileId }?.name

    private val sessionRecencyComparator =
        compareByDescending<SensorSessionCatalogItem> { it.session.startedAtEpochMs }
            .thenByDescending { it.session.endedAtEpochMs ?: Long.MIN_VALUE }

    private const val TAG = "SensorSessionCatalog"
}
