package be.jeedomtv.controller

import be.jeedomtv.model.driver.AuthenticationException
import be.jeedomtv.model.driver.JeedomException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.IOException
import java.net.SocketTimeoutException

/** Bandeau « Jeedom injoignable depuis N min » : au-delà de 2 min d'erreurs réseau. */
class UnreachableTimerTest {

    @Test
    fun `rien avant 2 min d'echecs, puis les minutes entieres`() {
        val t = UnreachableTimer()
        t.onNetworkFailure(1_000)
        t.onNetworkFailure(30_000)
        assertNull(t.minutes(1_000 + 119_999))
        assertEquals(2, t.minutes(1_000 + 120_000))
        assertEquals(2, t.minutes(1_000 + 179_999))
        assertEquals(3, t.minutes(1_000 + 180_000))
        assertEquals(60, t.minutes(1_000 + 3_600_000))
    }

    @Test
    fun `une reponse remet a zero`() {
        val t = UnreachableTimer()
        t.onNetworkFailure(0)
        assertEquals(2, t.minutes(150_000))
        t.onAnswered()
        assertNull(t.minutes(150_000))
        assertNull(t.nextChangeInMs(150_000))
        t.onNetworkFailure(200_000)
        assertNull("nouveau compte", t.minutes(300_000))
    }

    @Test
    fun `veille - rien compte ecran eteint, le compte repart au rallumage`() {
        val t = UnreachableTimer()
        t.onNetworkFailure(0)
        assertEquals(2, t.minutes(150_000))
        t.onScreen(false)
        assertNull("écran éteint : pas de bandeau", t.minutes(200_000))
        t.onNetworkFailure(300_000)
        assertNull("échecs de la nuit ignorés", t.minutes(9 * 3_600_000L))
        assertNull(t.nextChangeInMs(9 * 3_600_000L))
        // Rallumé le matin : seuls les échecs suivants comptent.
        val morning = 9 * 3_600_000L
        t.onScreen(true)
        assertNull(t.minutes(morning))
        t.onNetworkFailure(morning + 1_000)
        assertNull(t.minutes(morning + 60_000))
        assertEquals("pas « depuis 540 min »", 2, t.minutes(morning + 1_000 + 120_000))
    }

    @Test
    fun `prochain changement - apparition puis chaque minute`() {
        val t = UnreachableTimer()
        assertNull(t.nextChangeInMs(0))
        t.onNetworkFailure(0)
        assertEquals(120_000L, t.nextChangeInMs(0))
        assertEquals(20_000L, t.nextChangeInMs(100_000))
        assertEquals(60_000L, t.nextChangeInMs(120_000))
        assertEquals(15_000L, t.nextChangeInMs(165_000))
    }

    @Test
    fun `erreur reseau - seulement sans code HTTP et sur une IOException`() {
        assertTrue(isNetworkFailure(JeedomException("Jeedom injoignable (h)", IOException())))
        assertTrue(isNetworkFailure(JeedomException("Jeedom ne répond pas (h)", SocketTimeoutException())))
        assertFalse("clé refusée", isNetworkFailure(AuthenticationException("Clé refusée par Jeedom")))
        assertFalse("HTTP 500", isNetworkFailure(JeedomException("Erreur", httpCode = 500)))
        assertFalse("réponse illisible", isNetworkFailure(JeedomException("Réponse de Jeedom illisible", IllegalArgumentException())))
        assertFalse(isNetworkFailure(IllegalStateException()))
    }
}
