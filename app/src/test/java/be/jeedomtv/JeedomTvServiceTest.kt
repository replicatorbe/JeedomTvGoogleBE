package be.jeedomtv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** Premier plan du service : nouvel essai sans le type « position » après un refus. */
class JeedomTvServiceTest {

    private val specialUse = 0x40000000
    private val location = 0x8

    @Test
    fun `refus avec la position - nouvel essai sans elle`() {
        assertEquals(specialUse, foregroundRetryType(specialUse or location, location))
        assertEquals("avant Android 14 : aucun type", 0, foregroundRetryType(location, location))
    }

    @Test
    fun `TV sans type position - pas de nouvel essai`() {
        assertNull(foregroundRetryType(specialUse, 0))
    }
}
