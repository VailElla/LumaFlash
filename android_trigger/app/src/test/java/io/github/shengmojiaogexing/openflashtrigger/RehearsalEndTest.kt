package io.github.shengmojiaogexing.openflashtrigger

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class RehearsalEndTest {
    @Test fun stopAfterLastLoopCheckStillPreventsSuccess() {
        val attempt = RehearsalEnd()
        assertFalse(attempt.stopped)
        assertTrue(attempt.requestStop())
        assertTrue(attempt.stopped)
        assertFalse(attempt.finish())
        assertFalse(attempt.requestStop())
    }

    @Test fun aTapAfterCompletionCommitCannotBeAccepted() {
        val attempt = RehearsalEnd()
        assertTrue(attempt.finish())
        assertFalse(attempt.requestStop())
        assertFalse(attempt.stopped)
        assertFalse(attempt.finish())
    }
}
