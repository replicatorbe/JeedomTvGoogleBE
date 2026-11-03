package be.jeedomtv.controller

import be.jeedomtv.model.AppModel
import be.jeedomtv.model.AppState
import be.jeedomtv.model.Capabilities
import be.jeedomtv.model.JeedomConfig
import be.jeedomtv.model.TvCommand
import be.jeedomtv.model.WokeBy
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Contrat, « Toucher = présence » : un toucher compte comme une touche de la télécommande. */
class TouchPresenceTest {

    // --- Machine à états (pure) ---------------------------------------------------------------

    private val car = Capabilities(foreground = true, touch = true)

    private fun tracker(capabilities: Capabilities) = PresenceTracker("be.jeedomtv").apply {
        onCapabilities(capabilities)
        onScreen(true, 0)
    }

    @Test
    fun `ecran tactile sans accessibilite - keys faux, puis vrai des le premier toucher`() {
        val t = tracker(car)
        assertFalse(t.report(0).capabilities.keys)
        assertNull("touches pas encore observables", t.idleSeconds(5_000))
        t.onTouch(10_000)
        assertTrue(t.report(10_000).capabilities.keys)
        assertEquals("mesuré sur les touchers", 5, t.idleSeconds(15_000))
        assertTrue("touché il y a moins de 10 min", t.inUse(15_000))
        assertFalse(t.inUse(10_000 + PresenceTracker.KEY_IN_USE_MS))
    }

    @Test
    fun `releve periodique des permissions - les touchers observes restent valables`() {
        val t = tracker(car)
        t.onTouch(1_000)
        // PresenceMonitor relit les permissions toutes les 5 s (accessibilité toujours absente).
        t.onCapabilities(car)
        assertTrue(t.report(2_000).capabilities.keys)
        assertEquals(1, t.idleSeconds(2_000))
        assertTrue(t.inUse(2_000))
    }

    @Test
    fun `TV sans ecran tactile - un toucher compte pour la presence, sans rendre les touches observables`() {
        val t = tracker(Capabilities(foreground = true))
        t.onTouch(1_000)
        assertTrue(t.inUse(1_000))
        assertFalse(t.report(1_000).capabilities.keys)
        assertNull(t.idleSeconds(1_000))
    }

    @Test
    fun `avec accessibilite - toucher et touche se valent`() {
        val t = tracker(car.copy(keys = true))
        t.onKey(1_000)
        t.onTouch(4_000)
        assertEquals(1, t.idleSeconds(5_000))
    }

    @Test
    fun `apres un allumage par Jeedom - un toucher est une reprise en main`() {
        val t = PresenceTracker("be.jeedomtv").apply { onCapabilities(car) }
        t.onScreen(false, 0)
        t.onWakeRequested(1_000)
        t.onScreen(true, 1_500)
        assertEquals(WokeBy.Jeedom, t.ownership.wokeBy)
        assertFalse(t.ownership.humanTookOver)
        t.onTouch(10_000)
        assertTrue(t.ownership.humanTookOver)
    }

    @Test
    fun `ecran eteint - toucher ignore`() {
        val t = tracker(car)
        t.onScreen(false, 1_000)
        t.onTouch(2_000)
        assertNull(t.lastKeyAt)
        assertFalse(t.report(2_000).capabilities.keys)
    }

    // --- Contrôleur : règle d'envoi -----------------------------------------------------------

    private val config = JeedomConfig(host = "192.168.1.10", key = "cle")

    private fun TestScope.started(factory: FakeDriverFactory, capabilities: Capabilities): AppController {
        val c = AppController(
            AppModel(AppState(uiVisible = true)), FakeSettings(stored = config), factory, backgroundScope,
            elapsedMs = { testScheduler.currentTime },
        )
        c.start()
        runCurrent()
        c.onScreenChanged(true)
        c.onCapabilities(capabilities, emptyList())
        runCurrent()
        return c
    }

    @Test
    fun `touchers - comme les touches, jamais un etat par toucher, au plus un par minute`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory, car.copy(keys = true))
        c.onForegroundApp("com.example.navigation") // déjà en usage
        advanceTimeBy(1_000)
        val before = factory.states.size
        repeat(120) {
            c.onTouchObserved()
            advanceTimeBy(1_000)
        }
        assertEquals("2 min de touchers : le premier, puis un par minute", 2, factory.states.size - before)
        assertEquals(0, factory.states.last().idleSeconds)
    }

    @Test
    fun `premier toucher sans accessibilite - etat aussitot avec keys vrai et idleSeconds`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory, car)
        advanceTimeBy(1_000)
        assertNull(factory.states.last().idleSeconds)
        assertFalse(factory.states.last().presence!!.capabilities.keys)
        c.onTouchObserved()
        advanceTimeBy(1_000)
        val last = factory.states.last()
        assertTrue(last.presence!!.capabilities.keys)
        assertTrue(last.presence!!.capabilities.touch)
        assertTrue(last.presence!!.inUse)
        assertEquals(0, last.idleSeconds)
    }

    @Test
    fun `toucher apres un reveil par Jeedom - reprise en main, sleep refuse`() = runTest {
        val factory = FakeDriverFactory()
        val power = object : ScreenPower {
            override fun wake() = true
            override fun sleep() = true
        }
        val c = AppController(
            AppModel(AppState(uiVisible = true)), FakeSettings(stored = config), factory, backgroundScope,
            elapsedMs = { testScheduler.currentTime }, screenPower = power,
        )
        c.start()
        runCurrent()
        c.onScreenChanged(false)
        c.onCapabilities(car.copy(wake = true, sleep = true), emptyList())
        factory.pushChanges(commands("1", TvCommand.Wake(id = 1)))
        runCurrent()
        advanceTimeBy(1_000)
        c.onScreenChanged(true)
        advanceTimeBy(3_000)
        assertEquals(WokeBy.Jeedom, c.state.value.presence!!.wokeBy)
        c.onTouchObserved()
        runCurrent()
        assertTrue(c.state.value.presence!!.humanTookOver)
    }
}
