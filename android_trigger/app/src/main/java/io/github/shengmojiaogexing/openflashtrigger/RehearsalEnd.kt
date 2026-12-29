package io.github.shengmojiaogexing.openflashtrigger

import java.util.concurrent.atomic.AtomicReference

/** Only the local rehearsal can atomically accept Stop or commit its result, never both. */
internal class RehearsalEnd {
    private enum class State { RUNNING, STOPPED, TERMINAL }
    private val state = AtomicReference(State.RUNNING)

    val stopped: Boolean get() = state.get() == State.STOPPED

    fun requestStop(): Boolean = state.compareAndSet(State.RUNNING, State.STOPPED)
    fun finish(): Boolean = state.compareAndSet(State.RUNNING, State.TERMINAL)
}
