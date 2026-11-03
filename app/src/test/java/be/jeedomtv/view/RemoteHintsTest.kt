package be.jeedomtv.view

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Rappels des touches de la télécommande : toujours sur une TV, masqués sur un écran tactile seul. */
class RemoteHintsTest {

    @Test
    fun `TV - rappels affiches, meme avec un ecran tactile`() {
        assertTrue(showsRemoteHints(television = true, leanback = true, touchscreen = false))
        assertTrue(showsRemoteHints(television = true, leanback = false, touchscreen = true))
        assertTrue("leanback seul", showsRemoteHints(television = false, leanback = true, touchscreen = true))
    }

    @Test
    fun `sans ecran tactile - rappels affiches`() {
        assertTrue(showsRemoteHints(television = false, leanback = false, touchscreen = false))
    }

    @Test
    fun `ecran tactile seul (boitier de voiture) - rappels masques`() {
        assertFalse(showsRemoteHints(television = false, leanback = false, touchscreen = true))
    }
}
