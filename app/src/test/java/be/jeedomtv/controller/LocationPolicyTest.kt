package be.jeedomtv.controller

import be.jeedomtv.model.LocationFix
import be.jeedomtv.model.LocationReport
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Contrat, `state.location` : quand envoyer la position. */
class LocationPolicyTest {

    /** ~1,11 m par 0,00001° de latitude. */
    private fun fix(at: Long, northM: Double = 0.0, accuracy: Float? = 10f) =
        LocationFix(lat = 50.8503 + northM / 111_195.0, lon = 4.3517, accuracyM = accuracy, speedMs = null, atMs = at)

    /** Applique la décision comme le contrôleur : ce qui est décidé part aussitôt. */
    private fun LocationPolicy.send(now: Long): LocationReport? = decide(now)?.also { onSent(it, now) }

    @Test
    fun `premier releve - envoye aussitot`() {
        val p = LocationPolicy(startedAt = 0)
        assertNull("aucun relevé", p.send(1_000))
        val first = fix(2_000)
        p.onFix(first)
        assertEquals(LocationReport.At(first), p.send(2_000))
    }

    @Test
    fun `deplacement de 50 m - envoye, mais au plus une fois par 15 s`() {
        val p = LocationPolicy(startedAt = 0)
        p.onFix(fix(0))
        p.send(0)
        p.onFix(fix(5_000, northM = 80.0))
        assertNull("5 s après l'envoi : trop tôt", p.send(5_000))
        val moved = fix(14_000, northM = 120.0)
        p.onFix(moved)
        assertNull(p.send(14_999))
        assertEquals("15 s : le dernier relevé part", LocationReport.At(moved), p.send(15_000))
    }

    @Test
    fun `moins de 50 m - rien, sauf le rappel des 10 min`() {
        val p = LocationPolicy(startedAt = 0)
        p.onFix(fix(0))
        p.send(0)
        var t = 0L
        while (t < 10 * 60_000L - 15_000L) {
            t += 15_000L
            p.onFix(fix(t, northM = 30.0))
            assertNull("immobile ($t ms)", p.send(t))
        }
        t = 10 * 60_000L
        val still = fix(t, northM = 30.0)
        p.onFix(still)
        assertEquals("10 min immobile : rappel", LocationReport.At(still), p.send(t))
    }

    @Test
    fun `dernier releve vieux de 10 min - perdue plutot que rappelee`() {
        val p = LocationPolicy(startedAt = 0)
        val only = fix(0)
        p.onFix(only)
        p.send(0)
        assertNull(p.send(9 * 60_000L))
        // Plus de 10 min sans relevé : la position est perdue, pas rappelée.
        assertEquals(LocationReport.Lost, p.send(10 * 60_000L))
    }

    @Test
    fun `rappel des 10 min avec le dernier releve encore frais`() {
        val p = LocationPolicy(startedAt = 0)
        p.onFix(fix(0))
        p.send(0)
        val last = fix(9 * 60_000L, northM = 10.0)
        p.onFix(last)
        assertNull(p.send(9 * 60_000L))
        assertEquals(LocationReport.At(last), p.send(10 * 60_000L))
    }

    @Test
    fun `releve de plus de 2 min - jamais envoye, meme pour le rappel`() {
        val p = LocationPolicy(startedAt = 0)
        p.onFix(fix(0))
        p.send(0)
        val old = fix(5 * 60_000L, northM = 10.0)
        p.onFix(old)
        assertNull("rappel des 10 min : relevé vieux de 5 min", p.send(10 * 60_000L))
        // Premier relevé déjà vieux (dernier relevé connu au démarrage) : on attend un frais.
        val q = LocationPolicy(startedAt = 10 * 60_000L)
        q.onFix(fix(0))
        assertNull(q.send(10 * 60_000L))
        val fresh = fix(10 * 60_000L + 5_000)
        q.onFix(fresh)
        assertEquals(LocationReport.At(fresh), q.send(10 * 60_000L + 5_000))
    }

    @Test
    fun `envoi - la position de l'etat retiree si son releve a plus de 2 min`() {
        val at = LocationReport.At(fix(0))
        assertEquals(at, LocationPolicy.sendable(at, 2 * 60_000L))
        assertNull(LocationPolicy.sendable(at, 2 * 60_000L + 1))
        assertEquals("perte : toujours envoyée", LocationReport.Lost, LocationPolicy.sendable(LocationReport.Lost, 60 * 60_000L))
        assertNull(LocationPolicy.sendable(null, 0))
    }

    @Test
    fun `reveil - le premier releve frais part aussitot, meme a moins de 50 m`() {
        val p = LocationPolicy(startedAt = 0)
        p.onFix(fix(0))
        p.send(0)
        p.onScreen(false, 1_000)
        p.onScreen(true, 5 * 60_000L)
        assertNull("vieux relevé d'avant la veille", p.send(5 * 60_000L))
        val fresh = fix(5 * 60_000L + 3_000, northM = 5.0)
        p.onFix(fresh)
        assertEquals(LocationReport.At(fresh), p.send(5 * 60_000L + 3_000))
    }

    @Test
    fun `plus de releve depuis 10 min - location null une seule fois, puis le releve suivant repart`() {
        val p = LocationPolicy(startedAt = 0)
        p.onFix(fix(0))
        p.send(0)
        assertNull(p.send(10 * 60_000L - 1))
        assertEquals(LocationReport.Lost, p.send(10 * 60_000L))
        assertNull("une seule fois", p.send(11 * 60_000L))
        val back = fix(12 * 60_000L)
        p.onFix(back)
        assertEquals("retrouvée : comme un premier relevé", LocationReport.At(back), p.send(12 * 60_000L))
    }

    @Test
    fun `aucun releve depuis le demarrage - null apres 10 min`() {
        val p = LocationPolicy(startedAt = 1_000)
        assertNull(p.send(10 * 60_000L))
        assertEquals(LocationReport.Lost, p.send(10 * 60_000L + 1_000))
    }

    @Test
    fun `ecran eteint - aucun envoi, rallume, le delai de perte repart`() {
        val p = LocationPolicy(startedAt = 0)
        p.onFix(fix(0))
        p.send(0)
        p.onScreen(false, 1_000)
        p.onFix(fix(60_000, northM = 500.0))
        assertNull("écran éteint", p.send(60_000))
        assertNull(p.send(30 * 60_000L))
        // Rallumé une heure plus tard : le vieux relevé ne part pas, la perte attend 10 min.
        p.onScreen(true, 60 * 60_000L)
        assertNull(p.send(60 * 60_000L))
        val fresh = fix(61 * 60_000L, northM = 2_000.0)
        p.onFix(fresh)
        assertEquals(LocationReport.At(fresh), p.send(61 * 60_000L))
    }

    @Test
    fun `rallume sans releve - perdue 10 min apres l'allumage`() {
        val p = LocationPolicy(startedAt = 0)
        p.onFix(fix(0))
        p.send(0)
        p.onScreen(false, 1_000)
        p.onScreen(true, 60 * 60_000L)
        assertNull(p.send(69 * 60_000L))
        assertEquals(LocationReport.Lost, p.send(70 * 60_000L))
    }

    @Test
    fun `distance - haversine`() {
        val d = LocationPolicy.distanceM(fix(0), fix(0, northM = 100.0))
        assertEquals(100.0, d, 0.5)
        // Bruxelles (Grand-Place) → Anvers (gare centrale) : ~ 41 km.
        val bruxelles = LocationFix(50.8467, 4.3525, null, null, 0)
        val anvers = LocationFix(51.2172, 4.4211, null, null, 0)
        assertEquals(41_500.0, LocationPolicy.distanceM(bruxelles, anvers), 1_500.0)
    }

    @Test
    fun `meilleur releve - le plus recent, sauf un releve reseau imprecis juste apres le GPS`() {
        val gps = fix(10_000, accuracy = 5f)
        assertTrue(LocationPolicy.betterFix(null, gps))
        assertFalse("réseau à 800 m, 3 s après le GPS", LocationPolicy.betterFix(gps, fix(13_000, accuracy = 800f)))
        assertTrue("réseau quand le GPS se tait depuis 30 s", LocationPolicy.betterFix(gps, fix(40_000, accuracy = 800f)))
        assertTrue("GPS suivant", LocationPolicy.betterFix(gps, fix(15_000, accuracy = 6f)))
        assertFalse("plus ancien", LocationPolicy.betterFix(gps, fix(5_000, accuracy = 3f)))
    }
}
