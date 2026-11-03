package be.jeedomtv.controller

import be.jeedomtv.model.AppModel
import be.jeedomtv.model.AppState
import be.jeedomtv.model.Capabilities
import be.jeedomtv.model.JeedomConfig
import be.jeedomtv.model.LocationFix
import be.jeedomtv.model.LocationReport
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Position dans l'état (`state.location`), selon la permission et la règle d'envoi. */
class AppControllerLocationTest {

    private val config = JeedomConfig(host = "192.168.1.10", key = "cle")
    private val car = Capabilities(foreground = true, touch = true, location = true)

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

    private fun TestScope.fix(northM: Double = 0.0) =
        LocationFix(50.8503 + northM / 111_195.0, 4.3517, 12f, 13.4f, testScheduler.currentTime)

    @Test
    fun `TV sans permission - jamais de champ location, meme si un releve arrivait`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory, Capabilities(keys = true, foreground = true))
        c.onLocationFix(fix())
        advanceTimeBy(30 * 60_000L)
        assertTrue(factory.states.isNotEmpty())
        assertTrue(factory.states.all { it.location == null && it.locationAgeSeconds == null })
    }

    @Test
    fun `premier releve - envoye avec son age, puis deplacement au plus toutes les 15 s`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory, car)
        advanceTimeBy(1_000)
        assertNull("aucun relevé encore : champ absent", factory.states.last().location)
        val first = fix()
        c.onLocationFix(first)
        advanceTimeBy(3_000)
        assertEquals(LocationReport.At(first), factory.states.last().location)
        val count = factory.states.size
        // En voiture : un relevé par seconde, 20 m plus loin à chaque fois.
        repeat(60) {
            advanceTimeBy(1_000)
            c.onLocationFix(fix(northM = 20.0 * (it + 1)))
        }
        advanceTimeBy(1_000)
        val sent = factory.states.drop(count).map { it.location }.distinct()
        assertEquals("une minute de route : 4 envois (15 s)", 4, sent.size)
    }

    @Test
    fun `ecran eteint - pas de position dans l'etat`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory, car)
        c.onLocationFix(fix())
        advanceTimeBy(1_000)
        c.onScreenChanged(false)
        advanceTimeBy(1_000)
        assertNull(factory.states.last().location)
        c.onLocationFix(fix(northM = 500.0))
        advanceTimeBy(60_000)
        assertNull(factory.states.last().location)
    }

    @Test
    fun `plus de releve depuis 10 min - location null`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory, car)
        c.onLocationFix(fix())
        advanceTimeBy(9 * 60_000L)
        assertTrue(factory.states.last().location is LocationReport.At)
        advanceTimeBy(61_000)
        assertEquals(LocationReport.Lost, factory.states.last().location)
        assertEquals(LocationReport.Lost, c.state.value.location)
    }

    @Test
    fun `immobile - rappel au bout de 10 min avec un releve frais`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory, car)
        c.onLocationFix(fix())
        advanceTimeBy(1_000)
        val count = factory.states.size
        repeat(10) {
            advanceTimeBy(60_000)
            c.onLocationFix(fix(northM = 2.0))
        }
        advanceTimeBy(1_000)
        assertEquals("un seul rappel", 1, factory.states.size - count)
        assertTrue("dernier relevé, frais", factory.states.last().locationAgeSeconds!! < 60)
    }

    @Test
    fun `permission retiree - le champ disparait`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory, car)
        c.onLocationFix(fix())
        advanceTimeBy(1_000)
        c.onCapabilities(car.copy(location = false), emptyList())
        advanceTimeBy(1_000)
        assertNull(factory.states.last().location)
        assertEquals(false, factory.states.last().presence!!.capabilities.location)
    }

    @Test
    fun `reveil de l'ecran - le vieux releve n'est jamais renvoye, on attend un releve frais`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory, car)
        c.onLocationFix(fix())
        advanceTimeBy(1_000)
        assertTrue(factory.states.last().location is LocationReport.At)
        c.onScreenChanged(false)
        advanceTimeBy(60 * 60_000L)
        val count = factory.states.size
        c.onScreenChanged(true)
        advanceTimeBy(3_000)
        val woken = factory.states.drop(count)
        assertTrue("l'état du réveil part", woken.isNotEmpty())
        assertTrue("sans le relevé d'il y a une heure", woken.all { it.location == null && it.locationAgeSeconds == null })
        val fresh = fix(northM = 5.0)
        c.onLocationFix(fresh)
        advanceTimeBy(3_000)
        assertEquals(LocationReport.At(fresh), factory.states.last().location)
        assertTrue(factory.states.last().locationAgeSeconds!! < 5)
    }

    @Test
    fun `autre etat envoye 3 min apres le releve - sans la position perimee`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory, car)
        c.onLocationFix(fix())
        advanceTimeBy(3 * 60_000L)
        val count = factory.states.size
        c.onMediaPlaying(true)
        advanceTimeBy(3_000)
        assertTrue("l'état (média en lecture) part", factory.states.size > count)
        val last = factory.states.last()
        assertNull(last.location)
        assertNull(last.locationAgeSeconds)
    }

    @Test
    fun `permission accordee pendant que l'application tourne - les releves sont lances`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory, Capabilities(foreground = true, touch = true))
        val changes = mutableListOf<Boolean>()
        c.onLocationEnabledChanged = { changes += it }
        assertEquals(false, c.locationEnabled)
        // pm grant … ACCESS_FINE_LOCATION : le relevé suivant des permissions le constate.
        c.onCapabilities(car, emptyList())
        assertEquals(listOf(true), changes)
        assertEquals(true, c.locationEnabled)
        c.onCapabilities(car, emptyList())
        assertEquals("pas de nouvel appel sans changement", listOf(true), changes)
        c.onCapabilities(car.copy(location = false), emptyList())
        assertEquals(listOf(true, false), changes)
        assertEquals(false, c.locationEnabled)
    }
}
