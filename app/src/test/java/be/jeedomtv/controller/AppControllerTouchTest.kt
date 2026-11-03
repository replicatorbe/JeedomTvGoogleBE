package be.jeedomtv.controller

import be.jeedomtv.controller.RemoteCommand.Back
import be.jeedomtv.controller.RemoteCommand.Down
import be.jeedomtv.controller.RemoteCommand.Left
import be.jeedomtv.controller.RemoteCommand.Ok
import be.jeedomtv.controller.RemoteCommand.Right
import be.jeedomtv.controller.RemoteCommand.Up
import be.jeedomtv.model.Adjust
import be.jeedomtv.model.AppModel
import be.jeedomtv.model.AppState
import be.jeedomtv.model.Choice
import be.jeedomtv.model.FocusZone
import be.jeedomtv.model.JeedomConfig
import be.jeedomtv.model.Layout
import be.jeedomtv.model.Overlay
import be.jeedomtv.model.Page
import be.jeedomtv.model.QuestionStatus
import be.jeedomtv.model.Screen
import be.jeedomtv.model.Tile
import be.jeedomtv.model.TileAction
import be.jeedomtv.model.TileIcon
import be.jeedomtv.model.TileType
import be.jeedomtv.model.TvCommand
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * Écran tactile (boîtier de voiture) : chaque appui reprend le chemin de la touche équivalente,
 * focus compris. Pages de l'exemple : Salon (6 tuiles du contrat), Cuisine (2), Garage (1).
 */
class AppControllerTouchTest {

    private val config = JeedomConfig(host = "192.168.1.10", key = "cle")

    private fun TestScope.started(
        factory: FakeDriverFactory = FakeDriverFactory(),
        visible: Boolean = true,
    ): AppController {
        val c = AppController(
            AppModel(AppState(uiVisible = visible)),
            FakeSettings(stored = config),
            factory,
            backgroundScope,
            OverlayPermission { true },
        )
        c.start()
        runCurrent()
        assertEquals(Screen.Pages, c.state.value.screen)
        return c
    }

    private fun FakeDriverFactory.send(vararg commands: TvCommand) {
        pushChanges(commands("c${changesCalls.size}", *commands))
    }

    private fun AppController.tap(touch: TouchCommand) = onTouch(touch)
    private fun AppController.tapKey(command: RemoteCommand) = onTouch(TouchCommand.Key(command))

    // --- Onglets -------------------------------------------------------------------------------

    @Test
    fun `onglet touche - la page s'affiche, focus dans les onglets`() = runTest {
        val c = started()
        assertTrue(c.tap(TouchCommand.Tab(2)))
        assertEquals(2, c.state.value.pageIndex)
        assertEquals(FocusZone.Tabs, c.state.value.focusZone)
        assertEquals(0, c.state.value.focusedIndex)
        // La télécommande reprend de là : ▼ descend sur la première tuile de la page touchée.
        c.onCommand(Down)
        assertEquals(FocusZone.Tiles, c.state.value.focusZone)
        assertEquals(2, c.state.value.pageIndex)
    }

    @Test
    fun `onglet d'une page cachee ou inconnue - ignore`() = runTest {
        val factory = FakeDriverFactory(onLayout = {
            contractLayout().let { Layout(it.revision, it.pages + Page("p4", "Cachée", emptyList(), hidden = true)) }
        })
        val c = started(factory)
        assertFalse(c.tap(TouchCommand.Tab(3)))
        assertFalse(c.tap(TouchCommand.Tab(9)))
        assertEquals(0, c.state.value.pageIndex)
    }

    // --- Tuiles --------------------------------------------------------------------------------

    @Test
    fun `tuile interrupteur touchee - focus dessus et bascule, comme OK`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory)
        c.tap(TouchCommand.Tab(1))
        assertTrue(c.tap(TouchCommand.Tile(1)))
        assertEquals(FocusZone.Tiles, c.state.value.focusZone)
        assertEquals(1, c.state.value.focusedIndex)
        runCurrent()
        assertEquals(listOf(ExecCall("k2", TileAction.Toggle)), factory.execCalls)
    }

    @Test
    fun `tuile avec confirmation - Confirmer et Annuler touches, voile compris`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory)
        c.tap(TouchCommand.Tile(5))
        assertNotNull("confirmation affichée", c.state.value.confirm)
        // Grille sous le voile : une tuile touchée ne fait rien.
        assertFalse(c.tap(TouchCommand.Tile(0)))
        c.tapKey(Back) // Voile ou pilule « Annuler ».
        assertNull(c.state.value.confirm)
        c.tap(TouchCommand.Tile(5))
        c.tapKey(Ok) // Pilule « Confirmer ».
        runCurrent()
        assertEquals(listOf(ExecCall("t6", TileAction.Run)), factory.execCalls)
    }

    @Test
    fun `curseur touche - reglage, plus, moins, min, max, envoyer`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory)
        c.tap(TouchCommand.Tile(3))
        assertEquals(Adjust("t4", 20.5), c.state.value.adjust)
        c.tapKey(Up)
        c.tapKey(Up)
        c.tapKey(Down)
        assertEquals(21.0, c.state.value.adjust?.pending)
        c.tapKey(Right)
        assertEquals("max", 25.0, c.state.value.adjust?.pending)
        c.tapKey(Left)
        assertEquals("min", 15.0, c.state.value.adjust?.pending)
        c.tapKey(Ok)
        runCurrent()
        assertNull(c.state.value.adjust)
        assertEquals(listOf(ExecCall("t4", TileAction.Set, 15.0)), factory.execCalls)
    }

    @Test
    fun `volet sans position touche - ordres directs, puis fermer`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory)
        c.tap(TouchCommand.Tile(2))
        assertEquals(Adjust("t3", null), c.state.value.adjust)
        c.tapKey(Up)
        c.tapKey(Ok)
        c.tapKey(Down)
        runCurrent()
        assertEquals(
            listOf(ExecCall("t3", TileAction.Up), ExecCall("t3", TileAction.Stop), ExecCall("t3", TileAction.Down)),
            factory.execCalls,
        )
        c.tapKey(Back)
        assertNull(c.state.value.adjust)
    }

    @Test
    fun `choix touche - selectionne et envoye aussitot`() = runTest {
        val choices = listOf(Choice("auto", "Auto"), Choice("cold", "Froid"), Choice("heat", "Chauffage"))
        val mode = Tile("t50", TileType.Select, "Mode clim", TileIcon.Thermostat, value = "cold", choices = choices)
        val factory = FakeDriverFactory(onLayout = { Layout("r", listOf(Page("p1", "Clim", listOf(mode)))) })
        val c = started(factory)
        c.tap(TouchCommand.Tile(0))
        assertEquals(1, c.state.value.choice?.selected)
        assertFalse("hors de la liste", c.tap(TouchCommand.Choice(5)))
        assertTrue(c.tap(TouchCommand.Choice(2)))
        assertNull(c.state.value.choice)
        runCurrent()
        assertEquals(listOf(ExecCall("t50", TileAction.Set, null, "heat")), factory.execCalls)
    }

    @Test
    fun `tuile info touchee - focus seulement`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory)
        assertTrue(c.tap(TouchCommand.Tile(4)))
        assertEquals(4, c.state.value.focusedIndex)
        runCurrent()
        assertTrue(factory.execCalls.isEmpty())
        assertFalse("tuile inexistante", c.tap(TouchCommand.Tile(42)))
    }

    // --- Question, notification, Retour --------------------------------------------------------

    @Test
    fun `reponse touchee - envoyee aussitot, une tuile ne passe pas pendant la question`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory)
        factory.send(TvCommand.Ask(1, "jeton-1", "Sonnette", "Ouvrir ?", listOf("Ouvrir", "Ignorer"), 30))
        runCurrent()
        assertNotNull(c.state.value.question)
        assertFalse(c.tap(TouchCommand.Tile(0)))
        assertFalse(c.tap(TouchCommand.Tab(1)))
        assertTrue(c.tap(TouchCommand.Answer(1)))
        runCurrent()
        assertEquals(listOf("jeton-1" to "Ignorer"), factory.answers)
        assertTrue(c.state.value.question?.status is QuestionStatus.Sent)
        assertTrue("aucun ordre de tuile", factory.execCalls.isEmpty())
    }

    @Test
    fun `fermer la question - comme Retour, sans repondre`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory)
        factory.send(TvCommand.Ask(1, "jeton-1", "Sonnette", "Ouvrir ?", listOf("Ouvrir", "Ignorer"), 30))
        runCurrent()
        c.tapKey(Back)
        assertNull(c.state.value.question)
        assertTrue(factory.answers.isEmpty())
    }

    @Test
    fun `notification touchee - fermee, la suivante s'affiche`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory)
        factory.send(TvCommand.Notify(1, "Lave-linge", "Terminé"), TvCommand.Notify(2, "Porte", "Ouverte"))
        runCurrent()
        assertEquals("Lave-linge", c.state.value.banner?.title)
        assertTrue(c.tap(TouchCommand.DismissNotification))
        assertEquals("Porte", c.state.value.banner?.title)
        c.tap(TouchCommand.DismissNotification)
        assertNull(c.state.value.banner)
        assertFalse("plus rien à fermer", c.tap(TouchCommand.DismissNotification))
    }

    @Test
    fun `Retour touche sur la grille - non traite, l'activite quitte comme avec la touche`() = runTest {
        val c = started()
        assertFalse(c.tapKey(Back))
        assertEquals(c.onCommand(Back), c.tapKey(Back))
    }

    // --- Panneau en superposition --------------------------------------------------------------

    @Test
    fun `panneau - onglet touche abandonne le reglage, tuile touchee agit`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory, visible = false)
        factory.send(TvCommand.Show(1, "p1", durationSec = 40))
        runCurrent()
        assertTrue(c.state.value.overlay is Overlay.Panel)
        c.tap(TouchCommand.Tile(3))
        assertNotNull(c.state.value.adjust)
        assertTrue(c.tap(TouchCommand.Tab(1)))
        assertNull("réglage abandonné", c.state.value.adjust)
        assertEquals(1, c.state.value.pageIndex)
        c.tap(TouchCommand.Tile(0))
        runCurrent()
        assertEquals(listOf(ExecCall("k1", TileAction.Toggle)), factory.execCalls)
        // « Fermer » : le panneau se ferme.
        assertTrue(c.tap(TouchCommand.ClosePanel))
        assertEquals(Overlay.None, c.state.value.overlay)
    }

    @Test
    fun `panneau - Fermer ferme aussi depuis les onglets, ou Retour ne ramenerait qu'aux tuiles`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory, visible = false)
        factory.send(TvCommand.Show(1, "p1", durationSec = 40))
        runCurrent()
        c.tap(TouchCommand.Tab(1))
        assertEquals(FocusZone.Tabs, c.state.value.focusZone)
        assertTrue(c.tap(TouchCommand.ClosePanel))
        assertEquals(Overlay.None, c.state.value.overlay)
        assertFalse("plus de panneau", c.tap(TouchCommand.ClosePanel))
    }

    @Test
    fun `jauge touchee - valeur en attente au doigt, sur le pas, rien n'est envoye`() = runTest {
        val factory = FakeDriverFactory()
        val c = started(factory)
        assertFalse("pas de réglage en cours", c.tap(TouchCommand.Gauge(0.5)))
        c.tap(TouchCommand.Tile(3)) // Consigne 15 à 25, pas de 0,5.
        assertTrue(c.tap(TouchCommand.Gauge(0.62)))
        assertEquals(21.0, c.state.value.adjust?.pending)
        c.tap(TouchCommand.Gauge(1.7))
        assertEquals("borné", 25.0, c.state.value.adjust?.pending)
        runCurrent()
        assertTrue(factory.execCalls.isEmpty())
        c.tap(TouchCommand.Tile(2)) // Sous le voile : sans effet.
        assertEquals("t4", c.state.value.adjust?.tileId)
    }
}
