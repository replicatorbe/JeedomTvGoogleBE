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

    @Test
    fun `retrait des recentes - seulement sur un ecran tactile seul`() {
        assertTrue("boîtier de voiture", excludesFromRecents(television = false, leanback = false, touchscreen = true))
        assertTrue(isTouchOnly(television = false, leanback = false, touchscreen = true))
        assertFalse("TV", excludesFromRecents(television = true, leanback = true, touchscreen = false))
        assertFalse("TV avec écran tactile", excludesFromRecents(television = true, leanback = false, touchscreen = true))
        assertFalse("leanback", excludesFromRecents(television = false, leanback = true, touchscreen = true))
        assertFalse("sans écran tactile", excludesFromRecents(television = false, leanback = false, touchscreen = false))
    }
}

/** Repli de la vidéo et bandeau « Jeedom injoignable ». */
class VideoFallbackTextTest {

    @Test
    fun `video indisponible - apres un echec ou un delai, ou sans lecteur`() {
        assertFalse("première tentative en cours", videoUnavailable(alreadyFailed = false, failedNow = false, noPlayer = false))
        assertTrue("erreur", videoUnavailable(alreadyFailed = false, failedNow = true, noPlayer = false))
        assertTrue("nouvelle tentative après un échec", videoUnavailable(alreadyFailed = true, failedNow = false, noPlayer = false))
        assertTrue("tentatives épuisées", videoUnavailable(alreadyFailed = false, failedNow = false, noPlayer = true))
        assertTrue(VIDEO_START_TIMEOUT_MS in 5_000L..10_000L)
    }

    @Test
    fun `texte du bandeau`() {
        org.junit.Assert.assertEquals("Jeedom injoignable depuis 3 min", unreachableText(3))
    }
}
