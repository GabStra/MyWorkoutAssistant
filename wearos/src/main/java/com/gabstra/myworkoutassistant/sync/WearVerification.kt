package com.gabstra.myworkoutassistant.sync

import com.gabstra.myworkoutassistant.shared.datalayer.SyncVerification
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

/** Ephemeral UI only. A stale probe or a lost final cue can never announce success. */
internal object WearVerification {
    data class Display(val transaction: String, val node: String, val status: SyncVerification)

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private val current = MutableStateFlow<Display?>(null)
    val display = current.asStateFlow()

    fun checking(transaction: String, node: String) {
        val checking = Display(transaction, node, SyncVerification.VERIFYING)
        current.value = checking
        expire(checking, 5000)
    }

    fun completed(transaction: String, node: String) {
        val checking = Display(transaction, node, SyncVerification.VERIFYING)
        val done = checking.copy(status = SyncVerification.UNCHANGED)
        if (current.compareAndSet(checking, done)) expire(done, 1800)
    }

    fun clear() { current.value = null }

    private fun expire(display: Display, duration: Long) {
        scope.launch {
            delay(duration)
            current.compareAndSet(display, null)
        }
    }
}
