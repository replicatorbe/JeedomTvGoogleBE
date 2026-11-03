package be.jeedomtv.model.driver

import be.jeedomtv.model.Capabilities
import be.jeedomtv.model.JeedomConfig
import be.jeedomtv.model.LocationFix
import be.jeedomtv.model.LocationReport
import be.jeedomtv.model.PresenceReport
import be.jeedomtv.model.TvState
import kotlinx.coroutines.runBlocking
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Before
import org.junit.Test
import java.util.concurrent.TimeUnit

/** Contrat, « Écran tactile et position » : `state.location` et `capabilities.touch` / `location`. */
class JeedomHttpDriverLocationTest {

    private lateinit var server: MockWebServer

    @Before
    fun setUp() {
        server = MockWebServer().apply { start() }
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    private fun driver() = JeedomHttpDriver(
        JeedomConfig(host = "192.168.1.10", key = "cle-de-la-tv"),
        OkHttpClient.Builder().readTimeout(2, TimeUnit.SECONDS).build(),
        server.url("/"),
    )

    private fun ok() = MockResponse().setResponseCode(200).setHeader("Content-Type", "application/json").setBody("""{"ok": true}""")

    private val car = PresenceReport(
        inUse = true, foreground = null, playing = null, dreaming = false, wokeBy = null, humanTookOver = false,
        capabilities = Capabilities(keys = true, touch = true, location = true),
    )

    @Test
    fun `position de l'exemple du contrat`() = runBlocking {
        server.enqueue(ok())
        driver().state(
            TvState(
                visible = true, screenOn = true, page = "p1", presence = car, idleSeconds = 4,
                location = LocationReport.At(LocationFix(50.8503, 4.3517, 12.2f, 13.43f, 0)),
                locationAgeSeconds = 3,
            )
        )
        assertEquals(
            """{"visible":true,"screenOn":true,"page":"p1",""" +
                """"location":{"lat":50.8503,"lon":4.3517,"accuracy":12,"speed":13.4,"ageSeconds":3},""" +
                """"inUse":true,"idleSeconds":4,"foreground":null,"playing":null,"dreaming":false,"wokeBy":null,""" +
                """"humanTookOver":false,"capabilities":{"keys":true,"foreground":false,"media":false,"wake":false,""" +
                """"sleep":false,"touch":true,"location":true}}""",
            server.takeRequest().body.readUtf8(),
        )
    }

    @Test
    fun `position perdue - location null, vitesse et precision inconnues - null`() = runBlocking {
        server.enqueue(ok())
        server.enqueue(ok())
        driver().state(TvState(visible = true, screenOn = true, page = null, location = LocationReport.Lost))
        assertEquals("""{"visible":true,"screenOn":true,"page":null,"location":null}""", server.takeRequest().body.readUtf8())
        driver().state(
            TvState(
                visible = true, screenOn = true, page = null,
                location = LocationReport.At(LocationFix(50.1, 4.2, null, null, 0)), locationAgeSeconds = 0,
            )
        )
        assertEquals(
            """{"visible":true,"screenOn":true,"page":null,"location":{"lat":50.1,"lon":4.2,"accuracy":null,"speed":null,"ageSeconds":0}}""",
            server.takeRequest().body.readUtf8(),
        )
    }

    @Test
    fun `TV - ni location ni touch dans l'etat`() = runBlocking {
        server.enqueue(ok())
        driver().state(TvState(visible = true, screenOn = true, page = null, presence = car.copy(capabilities = Capabilities(keys = true))))
        val body = server.takeRequest().body.readUtf8()
        assertFalse(body.contains("location"))
        assertFalse(body.contains("touch"))
    }
}
