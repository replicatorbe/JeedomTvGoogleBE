package be.jeedomtv.view

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Vidéo en direct : délai de première image et nouvelles tentatives. */
class LiveVideoTest {

    /** Rejoue les événements d'une tentative comme le composable : délai, puis état du lecteur. */
    private fun unavailable(vararg steps: Pair<String, VideoStatus>): Boolean {
        var unavailable = false
        for ((event, status) in steps) {
            unavailable = if (event == "délai") {
                unavailableAfterStartTimeout(status, unavailable)
            } else {
                unavailableOnStatus(status, unavailable)
            }
        }
        return unavailable
    }

    @Test
    fun `delai sans premiere image - Video indisponible, mais pas une tentative echouee`() {
        assertTrue(unavailableAfterStartTimeout(VideoStatus.Connecting, unavailable = false))
        // Le lecteur continue : l'état reste « connexion », aucune nouvelle tentative n'est comptée.
        assertFalse(countsAsFailedAttempt(VideoStatus.Connecting))
    }

    @Test
    fun `flux lent - le mot disparait a la premiere image (apres 13 s par exemple)`() {
        assertTrue(unavailable("état" to VideoStatus.Connecting, "délai" to VideoStatus.Connecting))
        assertFalse(
            unavailable(
                "état" to VideoStatus.Connecting,
                "délai" to VideoStatus.Connecting,
                "état" to VideoStatus.Playing,
            )
        )
    }

    @Test
    fun `delai apres la premiere image - rien a signaler`() {
        assertFalse(unavailableAfterStartTimeout(VideoStatus.Playing, unavailable = false))
        assertFalse(unavailableAfterStartTimeout(VideoStatus.Reconnecting, unavailable = false))
    }

    @Test
    fun `erreur de lecture - seule tentative echouee, le mot reste pendant la tentative suivante`() {
        assertTrue(countsAsFailedAttempt(VideoStatus.Failed))
        assertTrue(unavailableOnStatus(VideoStatus.Failed, unavailable = false))
        assertTrue("nouvelle tentative", unavailableOnStatus(VideoStatus.Connecting, unavailable = true))
        assertFalse("première image", unavailableOnStatus(VideoStatus.Playing, unavailable = true))
    }
}
