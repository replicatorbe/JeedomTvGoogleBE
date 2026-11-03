package be.jeedomtv.presence

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Relevés de position (écran de voiture) : quand ils tournent, et leur heure. */
class LocationMonitorTest {

    @Test
    fun `releves - seulement position activee et ecran allume`() {
        assertTrue(locationUpdatesWanted(enabled = true, screenOn = true))
        assertFalse("permission pas encore constatée", locationUpdatesWanted(enabled = false, screenOn = true))
        assertFalse("écran éteint", locationUpdatesWanted(enabled = true, screenOn = false))
    }

    @Test
    fun `position - permission ET ecran tactile seul (jamais sur une TV)`() {
        assertTrue(locationAllowed(granted = true, touchOnly = true))
        assertFalse("TV avec la permission par erreur", locationAllowed(granted = true, touchOnly = false))
        assertFalse(locationAllowed(granted = false, touchOnly = true))
    }

    @Test
    fun `heure du releve - date du releve, ramenee a maintenant si future, reception sans date`() {
        assertEquals(9_000L, fixTimeMs(elapsedRealtimeNanos = 9_000_000_000L, nowMs = 10_000L))
        assertEquals("daté du futur", 10_000L, fixTimeMs(elapsedRealtimeNanos = 12_000_000_000L, nowMs = 10_000L))
        assertEquals("sans date (0)", 10_000L, fixTimeMs(elapsedRealtimeNanos = 0L, nowMs = 10_000L))
    }
}
