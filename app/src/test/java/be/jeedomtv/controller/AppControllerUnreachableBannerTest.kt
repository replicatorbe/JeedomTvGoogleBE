package be.jeedomtv.controller

import be.jeedomtv.model.AppModel
import be.jeedomtv.model.AppState
import be.jeedomtv.model.JeedomConfig
import be.jeedomtv.model.Screen
import be.jeedomtv.model.driver.AuthenticationException
import be.jeedomtv.model.driver.JeedomException
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.io.IOException

/** Bandeau « Jeedom injoignable depuis N min » : erreurs réseau seulement, plus de 2 min. */
class AppControllerUnreachableBannerTest {

    private val config = JeedomConfig(host = "192.168.1.10", key = "cle")

    private fun TestScope.started(factory: FakeDriverFactory, visible: Boolean = true): AppController {
        val c = AppController(
            AppModel(AppState(uiVisible = visible)), FakeSettings(stored = config), factory, backgroundScope,
            elapsedMs = { testScheduler.currentTime },
        )
        c.start()
        runCurrent()
        return c
    }

    private fun network() = JeedomException("Jeedom injoignable (192.168.1.10)", IOException("Network is unreachable"))

    /** Fait échouer chaque appel à `changes` pendant [ms], au rythme des nouveaux essais (une erreur par appel). */
    private fun TestScope.failFor(factory: FakeDriverFactory, ms: Long, error: () -> Exception) {
        val end = testScheduler.currentTime + ms
        while (testScheduler.currentTime < end) {
            if (factory.changesCalls.size > answered) {
                answered = factory.changesCalls.size
                factory.failChanges(error())
            }
            advanceTimeBy(1_000)
        }
    }

    /** Appels à `changes` déjà servis par le test. */
    private var answered = 0

    private fun FakeDriverFactory.answer(changes: be.jeedomtv.model.Changes) {
        answered = changesCalls.size
        pushChanges(changes)
    }

    private fun FakeDriverFactory.fail(error: Exception) {
        answered = changesCalls.size
        failChanges(error)
    }

    private val AppController.minutes get() = state.value.unreachableMinutes

    @Test
    fun `erreurs reseau - bandeau apres 2 min, mis a jour, retire a la premiere reponse`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory)
        // (L'état envoyé au démarrage, réussi, compte comme une réponse : le compte part juste après.)
        failFor(factory, 115_000, ::network)
        assertNull("moins de 2 min", c.minutes)
        failFor(factory, 10_000, ::network)
        assertEquals(2, c.minutes)
        failFor(factory, 60_000, ::network)
        assertEquals(3, c.minutes)
        // Un appel réussi : plus de bandeau.
        while (factory.changesCalls.size <= answered) advanceTimeBy(1_000)
        factory.answer(changes("10"))
        runCurrent()
        advanceTimeBy(1_000)
        assertNull(c.minutes)
        assertEquals(Screen.Pages, c.state.value.screen)
    }

    @Test
    fun `cle refusee - jamais de bandeau (son propre message)`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory, visible = false)
        failFor(factory, 5 * 60_000L) { AuthenticationException("Clé refusée par Jeedom") }
        assertNull(c.minutes)
    }

    @Test
    fun `erreur HTTP - Jeedom repond, le compte repart`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory)
        failFor(factory, 100_000, ::network)
        while (factory.changesCalls.size <= answered) advanceTimeBy(1_000)
        factory.fail(JeedomException("Erreur de Jeedom (HTTP 500)", httpCode = 500))
        advanceTimeBy(1_000)
        failFor(factory, 100_000, ::network)
        assertNull("100 s seulement depuis la dernière réponse", c.minutes)
    }

    @Test
    fun `exec reussi - le bandeau disparait aussi`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory)
        factory.answer(changes("1"))
        runCurrent()
        failFor(factory, 150_000, ::network)
        assertEquals(2, c.minutes)
        c.onTouch(TouchCommand.Tile(0)) // interrupteur « Plafond salon »
        runCurrent()
        assertNull(c.minutes)
    }

    @Test
    fun `nuit sans reseau - au rallumage, pas de bandeau avant 2 min d'echecs`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory)
        failFor(factory, 150_000, ::network)
        assertEquals(2, c.minutes)
        c.onScreenChanged(false)
        runCurrent()
        assertNull("écran éteint : plus de bandeau", c.minutes)
        failFor(factory, 9 * 3_600_000L, ::network)
        assertNull(c.minutes)
        c.onScreenChanged(true)
        runCurrent()
        assertNull("rallumé : le compte repart de zéro", c.minutes)
        failFor(factory, 60_000, ::network)
        assertNull(c.minutes)
        failFor(factory, 75_000, ::network)
        assertEquals("pas « depuis 540 min »", 2, c.minutes)
    }
}
