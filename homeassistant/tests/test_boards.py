"""Tableau de bout en bout : iRail et météo fictifs, jusqu'à ce que la TV reçoit."""

from datetime import datetime, timedelta

import pytest
from homeassistant.core import SupportsResponse
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.tv_maison.const import DATA_TRAINS, DOMAIN

from .test_trains import connection

FILE = """
pages:
  - id: trains
    name: Trains
    type: board
    hidden: true
    trains:
      - {from: Ville A, to: Ville B, title: Matin, start: "06:30", end: "08:30"}
    weather: {entity: weather.maison, city: Ville A, warning: binary_sensor.alerte, rain: {entity: camera.radar, attribute: hint}}
"""  # noqa: E501
CONNECTIONS = "https://api.irail.be/v1/connections"
INCIDENTS = "https://api.irail.be/v1/disturbances"


class Station:
    def __init__(self, hass, api, entry, pages, freezer, mock):
        self.hass, self.api, self.entry, self.pages, self.freezer, self.mock = hass, api, entry, pages, freezer, mock

    def answer(self, *items, **kw):
        self.mock.clear_requests()
        self.mock.get(CONNECTIONS, **(kw or {"json": {"connection": list(items)}}))
        self.mock.get(INCIDENTS, json={"disturbance": []})

    def calls(self, url=CONNECTIONS):
        return [call for call in self.mock.mock_calls if str(call[1]).startswith(url)]

    async def settle(self):
        await self.hass.async_block_till_done(wait_background_tasks=True)

    async def load(self, text=FILE):
        self.pages.write_text(text, encoding="utf-8")
        await self.hass.services.async_call(DOMAIN, "reload", {}, blocking=True)
        await self.settle()

    async def minute(self):
        self.freezer.tick(60)
        async_fire_time_changed(self.hass, dt_util.utcnow())
        await self.settle()

    async def board(self):
        page = (await self.api.get("layout"))[1]["pages"][0]
        return page["board"]


def at(hour, minute=0):
    return datetime(2026, 1, 12, hour, minute, tzinfo=dt_util.get_default_time_zone())


@pytest.fixture
async def station(hass, api, entry, pages, freezer, aioclient_mock, monkeypatch):
    monkeypatch.setattr("custom_components.tv_maison.irail.MIN_GAP", 0)
    await hass.config.async_set_time_zone("Europe/Brussels")
    freezer.move_to("2026-01-12 06:00:00+00:00")

    async def forecasts(call):
        start = dt_util.now().replace(minute=0, second=0, microsecond=0)
        hourly = [
            {"datetime": (start + timedelta(hours=n)).isoformat(), "condition": "rainy", "temperature": 5}
            for n in range(8)
        ]
        daily = [{"datetime": "2026-01-12", "temperature": 9, "templow": 2}]
        return {"weather.maison": {"forecast": hourly if call.data["type"] == "hourly" else daily}}

    hass.services.async_register("weather", "get_forecasts", forecasts, supports_response=SupportsResponse.ONLY)
    hass.states.async_set("weather.maison", "cloudy", {"temperature": 7})
    hass.states.async_set("camera.radar", "idle", {"hint": "Pluie dans 20 min"})
    box = Station(hass, api, entry, pages, freezer, aioclient_mock)
    box.answer(connection(at(7, 10), "IC 1"), connection(at(7, 40), "IC 2"))
    return box


async def test_tableau(station):
    await station.load()
    status, layout = await station.api.get("layout")
    page = layout["pages"][0]
    assert status == 200 and (page["type"], page["hidden"], page["tiles"]) == ("board", True, [])
    section, weather = page["board"]["sections"][0], page["board"]["weather"]
    assert (section["title"], [r["vehicle"] for r in section["trains"]]) == ("Matin", ["IC 1", "IC 2"])
    assert (weather["temp"], weather["tmin"], weather["tmax"], weather["rain"]) == (7, 2, 9, "Pluie dans 20 min")
    assert len(weather["hours"]) == 4 and weather["warningLevel"] == 0
    assert (await station.api.post("exec", json={"tile": "trains", "action": "on"}))[0] == 404
    sent = station.calls()[0]
    assert dict(sent[1].query)["date"] == "120126" and "Home Assistant" in sent[3]["User-Agent"]


async def test_changements(station):
    await station.load()
    revision = (await station.api.get("layout"))[1]["revision"]
    since = (await station.api.get("changes"))[1]["since"]
    station.answer(connection(at(7, 10), "IC 1", delay=300))
    await station.minute()
    _, got = await station.api.get("changes", since=since)
    assert got["boards"]["trains"]["sections"][0]["trains"][0]["delay"] == 5
    assert got["revision"] == revision
    assert "boards" not in (await station.api.get("changes"))[1]


async def test_panne(station):
    await station.load()
    station.answer(status=504)
    for _ in range(12):
        await station.minute()
    section = (await station.board())["sections"][0]
    assert [r["vehicle"] for r in section["trains"]] == ["IC 2"]
    assert section["notes"][0].startswith("Horaires non relus depuis 07:00")
    # 12 minutes de panne : espacées de 2 min au plus, sans insister chaque minute.
    assert 5 <= len(station.calls()) <= 8
    station.answer(exc=TimeoutError())
    await station.minute()
    await station.minute()
    station.answer(connection(at(7, 40), "IC 2"))
    await station.minute()
    await station.minute()
    assert (await station.board())["sections"][0]["notes"] == []


async def test_gare_inconnue(station):
    station.answer(status=404)
    await station.load()
    assert (await station.board())["sections"][0]["notes"] == ["Trajet introuvable : vérifiez les gares"]


async def test_meteo_absente(station, hass):
    hass.states.async_remove("weather.maison")
    hass.services.async_remove("weather", "get_forecasts")
    await station.load()
    board = await station.board()
    assert board["weather"] == {"note": "Météo indisponible"} and board["sections"][0]["trains"]


async def test_lecture_partagee(station, hass):
    """Deux TV, un trajet : une seule lecture."""
    await station.load()
    before = len(station.calls())
    route = next(iter(station.entry.runtime_data.boards._boards.values())).sections[0].route
    for _ in range(3):
        hass.data[DATA_TRAINS].poll(route)
    await station.settle()
    assert len(station.calls()) == before


async def test_page_pleine(station):
    """Axe chargé : la première page ne rend que des trains partis."""
    first = [connection(at(6, 30) + timedelta(minutes=n), f"P {n}") for n in range(6)]
    station.answer(*first)
    await station.load()
    assert 2 <= len(station.calls()) <= 4


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("type: board", "type: autre"),
        ("trains:", "tiles:"),
        ("weather.maison", "sensor.maison"),
        ("from: Ville A", "from: Ville B"),
    ],
)
async def test_fichier_refuse(station, hass, old, new):
    from homeassistant.exceptions import HomeAssistantError

    station.pages.write_text(FILE.replace(old, new), encoding="utf-8")
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(DOMAIN, "reload", {}, blocking=True)


async def test_next_train_sensor(hass, station, entry):
    """Le capteur suit le premier train non parti, supprimé ou non, puis passe au suivant."""
    station.freezer.move_to(at(6, 20))
    late = connection(at(6, 37), delay=360, vehicle="IC 1")
    station.answer(late, connection(at(6, 52), vehicle="IC 2"))
    await station.load()
    await hass.config_entries.async_reload(entry.entry_id)
    await station.settle()
    sensors = [s for s in hass.states.async_all("sensor") if "canceled" in s.attributes]
    assert len(sensors) == 1
    state = sensors[0]
    assert dt_util.parse_datetime(state.state) == at(6, 37)
    assert state.attributes["delay"] == 6
    assert state.attributes["canceled"] is False
    assert state.attributes["summary"].startswith("IC 1 · 06:37 · +6 min")

    station.answer(
        connection(at(6, 37), departure={"canceled": "1"}, vehicle="IC 1"), connection(at(6, 52), vehicle="IC 2")
    )
    await station.minute()
    state = hass.states.get(state.entity_id)
    assert state.attributes["canceled"] is True
    assert "SUPPRIMÉ" in state.attributes["summary"]

    station.freezer.move_to(at(6, 40))
    await station.minute()
    assert hass.states.get(state.entity_id).attributes["vehicle"] == "IC 2"

    assert hass.states.get(state.entity_id).attributes["fallback"] == ""


async def test_route_disturbed_and_refresh(hass, station, entry):
    station.freezer.move_to(at(6, 20))
    station.answer(connection(at(6, 37), vehicle="IC 1"), connection(at(6, 52), vehicle="IC 2"))
    await station.load()
    await hass.config_entries.async_reload(entry.entry_id)
    await station.settle()
    state = next(s for s in hass.states.async_all("binary_sensor") if "delay_max" in s.attributes)
    assert (state.state, state.attributes["trains"], state.attributes["delayed"]) == ("off", 2, 0)
    train = next(s for s in hass.states.async_all("sensor") if "fallback" in s.attributes)
    assert train.attributes["fallback"].startswith("IC 2 · 06:52")

    station.answer(connection(at(6, 37), delay=600, vehicle="IC 1"), connection(at(6, 52), vehicle="IC 2"))
    button = next(s.entity_id for s in hass.states.async_all("button") if "train" in s.entity_id)
    station.freezer.tick(25)
    await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)
    await station.settle()
    state = hass.states.get(state.entity_id)
    assert (state.state, state.attributes["delay_max"]) == ("on", 10)
