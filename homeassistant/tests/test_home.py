"""Centre d'info de bout en bout : ce que la TV reçoit, et surtout ce qu'elle ne reçoit pas."""

import asyncio
from datetime import timedelta

import pytest
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed, async_mock_service

from custom_components.tv_maison.const import DOMAIN
from custom_components.tv_maison.server import TvServer

CAPABLE = {"keys": True, "wake": True, "sleep": True}
OFF = {"screenOn": False, "wokeBy": None, "humanTookOver": False, "capabilities": CAPABLE}
BY_HOME = {"screenOn": True, "wokeBy": "jeedom", "humanTookOver": False}
FILE = "pages:\n  - {id: trains, name: Trains, tiles: []}\nstatus: {}\n"


class House:
    def __init__(self, hass, api, entry, pages, freezer):
        self.hass, self.api, self.entry, self.pages, self.freezer = hass, api, entry, pages, freezer
        self.received = []

    async def file(self, extra=""):
        self.pages.write_text(FILE + extra, encoding="utf-8")
        await self.call("reload", tv=None)

    async def call(self, name, tv="TV test", **data):
        if tv:
            data["tv"] = tv
        await self.hass.services.async_call(DOMAIN, name, data, blocking=True)
        await self.hass.async_block_till_done()

    async def state(self, *parts, **values):
        body = {}
        for part in parts:
            body.update(part)
        assert (await self.api.post("state", json={**body, **values}))[0] == 200
        await self.hass.async_block_till_done()

    async def orders(self):
        await self.poll()
        received, self.received = self.received, []
        return received

    async def poll(self):
        self.received += (await self.api.get("changes"))[1]["commands"]

    async def types(self):
        return [order["type"] for order in await self.orders()]

    async def later(self, seconds, online=True):
        """Le temps passe, minute par minute ; une TV en ligne vient chercher ses ordres."""
        while seconds > 0:
            if online:
                await self.poll()
            self.freezer.tick(min(60, seconds))
            seconds -= 60
            if online:
                self.entry.runtime_data.mark_seen()
            async_fire_time_changed(self.hass, dt_util.utcnow())
            await self.hass.async_block_till_done()
            if online:
                await self.poll()


@pytest.fixture
async def house(hass, api, entry, pages, freezer):
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to("2026-01-10 12:00:00+00:00")
    box = House(hass, api, entry, pages, freezer)
    await box.file()
    return box


async def test_cycle_complet(house):
    await house.state(OFF)
    await house.call("info", title="Poubelles", priority="important", duration={"minutes": 2})
    order = (await house.orders())[0]
    assert (order["type"], order["wake"], order["tag"]) == ("notify", True, "info-poubelles")
    layout = (await house.api.get("layout"))[1]
    assert [i["id"] for i in layout["status"]["items"]] == ["info-poubelles"]
    await house.state(BY_HOME)
    assert await house.types() == []
    await house.later(180)
    got = await house.orders()
    assert [o["type"] for o in got] == ["dismiss", "sleep"] and "force" not in got[1]
    assert (await house.api.get("layout"))[1]["status"]["items"] == []


async def test_info_ordinaire_attend(house):
    await house.state(OFF)
    await house.call("info", title="Pluie", duration={"hours": 1})
    await house.later(120)
    assert await house.types() == []
    await house.state(screenOn=True, wokeBy="human")
    order = (await house.orders())[0]
    assert order["type"] == "notify" and "wake" not in order
    # Allumée par une personne : jamais de veille à la fin.
    await house.later(3700)
    assert await house.types() == ["dismiss"]


async def test_heures_calmes_et_condition(house, hass):
    hass.states.async_set("person.a", "not_home")
    extra = 'presence:\n  wake_if: "{{ is_state(\'person.a\', \'home\') }}"\n  quiet: {from: "22:30", to: "07:00"}\n'
    await house.file(extra)
    await house.state(OFF)
    await house.call("info", title="A", priority="important", until="13:00")
    assert await house.types() == []
    hass.states.async_set("person.a", "home")
    await house.later(60)
    assert await house.types() == ["notify"]
    house.freezer.move_to("2026-01-10 23:00:00+00:00")
    await house.state(OFF)
    await house.call("info", title="B", priority="important", until="07:30")
    assert "notify" not in await house.types()
    await house.call("info", title="C", priority="urgent")
    assert "notify" in await house.types()


async def test_page(house):
    await house.state(OFF)
    await house.call("info", title="Départ", page="trains", priority="urgent")
    order = (await house.orders())[0]
    assert (order["type"], order["page"], order["mode"], order["wake"]) == ("show", "trains", "auto", True)
    await house.state(BY_HOME, visible=True, page="trains")
    await house.call("remove_info", key="Départ")
    assert await house.types() == ["exit", "sleep"]
    with pytest.raises(ServiceValidationError):
        await house.call("info", title="x", page="zzz")
    with pytest.raises(ServiceValidationError):
        await house.call("info")


async def test_page_reprise_en_main(house):
    await house.state(OFF)
    await house.call("info", title="Départ", page="trains", priority="urgent")
    await house.orders()
    await house.state(BY_HOME, visible=True, page="trains", humanTookOver=True)
    await house.call("remove_info", tv=None, key="depart")
    # La TV revérifie la règle d'or : l'ordre part sans force, et la page n'est pas fermée.
    got = await house.orders()
    assert [o["type"] for o in got] == ["sleep"] and "force" not in got[0]


async def test_repetition_sans_clignoter(house):
    await house.state(OFF)
    await house.state(screenOn=True)
    for _ in range(3):
        await house.call("info", title="Linge", duration={"minutes": 5})
        await house.later(60)
    assert await house.types() == ["notify"]
    await house.later(180)
    assert await house.types() == []
    await house.call("info", title="Linge", message="Sorti ?")
    assert await house.types() == ["notify"]


async def test_question_garde_la_tv_allumee(house, hass):
    await house.state(OFF)
    await house.call("info", title="A", priority="urgent", duration={"minutes": 1})
    await house.state(BY_HOME)
    await house.orders()
    data = {"message": "?", "answers": ["Oui"], "timeout": 3600}
    waiting = asyncio.create_task(hass.services.async_call(DOMAIN, "ask", data, blocking=True, return_response=True))
    # L'horloge est figée : une vraie pause ne finirait jamais.
    television = house.entry.runtime_data
    for _ in range(1000):
        if television.questions.pending(television.id):
            break
        await asyncio.sleep(0)
    token = (await house.orders())[0]["ask"]
    # Pas `later` : il attendrait la fin de la question.
    house.freezer.tick(120)
    house.entry.runtime_data.mark_seen()
    house.entry.runtime_data.home.tick()
    assert await house.types() == ["dismiss"]
    await house.api.post("answer", json={"ask": token, "answer": "Oui"})
    assert (await waiting)["answer"] == "Oui"
    await house.later(60)
    assert await house.types() == ["sleep"]


async def test_appareil_associe(house, hass):
    on, off = async_mock_service(hass, "remote", "turn_on"), async_mock_service(hass, "remote", "turn_off")
    await house.file("presence: {power: remote.tv}\n")
    await house.later(120, online=False)
    assert not house.entry.runtime_data.online
    await house.call("info", title="Alerte", priority="urgent", duration={"minutes": 5})
    await house.later(60, online=False)
    assert len(on) == 1 and on[0].data["entity_id"] == "remote.tv"
    # La TV démarre : l'écran encore éteint ne fait rien oublier, puis l'info part et revendique l'allumage.
    await house.state(screenOn=False)
    await house.state(screenOn=True, wokeBy="human", capabilities={"keys": True})
    got = await house.orders()
    assert [(o["type"], o["wake"]) for o in got] == [("notify", True)]
    await house.state(wokeBy="jeedom", humanTookOver=False)
    await house.later(360)
    assert len(off) == 1


@pytest.mark.parametrize(
    "state",
    [
        {"wokeBy": "human"},
        {"wokeBy": "jeedom", "humanTookOver": True},
        {"wokeBy": "jeedom", "humanTookOver": None},
        {"wokeBy": "jeedom", "humanTookOver": False, "capabilities": {"keys": False}},
        {},
    ],
)
async def test_jamais_eteindre_dans_le_doute(house, hass, state):
    off = async_mock_service(hass, "remote", "turn_off")
    await house.file("presence: {power: remote.tv}\n")
    await house.state({"screenOn": True, "capabilities": {"keys": True}}, state)
    await house.call("sleep")
    assert off == [] and await house.types() == []
    await house.call("sleep", force=True)
    assert len(off) == 1


async def test_veille_ratee(house, hass):
    off = async_mock_service(hass, "remote", "turn_off")
    await house.file("presence: {power: remote.tv}\n")
    await house.state(BY_HOME, capabilities=CAPABLE)
    await house.call("sleep")
    number = (await house.orders())[0]["id"]
    await house.state(humanTookOver=True, lastSleep={"id": number, "result": "failed"})
    assert off == []
    await house.state(humanTookOver=False)
    await house.call("sleep")
    number = (await house.orders())[0]["id"]
    await house.state(lastSleep={"id": number - 1, "result": "failed"})
    assert off == []
    await house.state(lastSleep={"id": number, "result": "failed"})
    await house.state(lastSleep={"id": number, "result": "failed"})
    assert len(off) == 1


async def test_allumer(house, hass):
    await house.state(OFF)
    await house.call("wake")
    assert await house.types() == ["wake"]
    await house.state(screenOn=True)
    await house.call("wake")
    assert await house.types() == []
    await house.state(screenOn=False, capabilities={})
    for name, data in (("wake", {}), ("sleep", {"force": True})):
        with pytest.raises(HomeAssistantError, match="appareil"):
            await house.call(name, **data)


async def test_ecran_inconnu_apres_redemarrage(house, hass):
    on = async_mock_service(hass, "remote", "turn_on")
    await house.file("presence: {power: remote.tv}\n")
    await house.api.get("ping")
    await house.call("info", title="A", priority="urgent")
    assert on == [] and await house.types() == []
    await house.state(screenOn=True)
    assert await house.types() == ["notify"]


async def test_redemarrage(house, hass, hass_storage):
    await house.state(OFF)
    await house.call("info", title="A", priority="urgent", duration={"minutes": 5})
    await house.call("info", title="B")
    await house.orders()
    house.freezer.tick(timedelta(seconds=5))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(house.entry.entry_id)
    home = house.entry.runtime_data.home
    assert [(i["key"], i["shown"]) for i in home.infos.items.values()] == [("a", True), ("b", False)]
    assert home.woke_at is not None


async def test_entites(house, hass):
    await house.state(BY_HOME, inUse=False, playing=None, foreground="be.jeedomtv", capabilities=CAPABLE)
    states = {key.removeprefix("binary_"): hass.states.get(key).state for key in hass.states.async_entity_ids()}
    assert states["sensor.tv_test_in_use"] == "off" and states["sensor.tv_test_playing"] == "unknown"
    assert states["sensor.tv_test_turned_on_by"] == "home"
    assert states["sensor.tv_test_foreground_app"] == "be.jeedomtv"
    await house.call("info", title="A")
    assert hass.states.get("sensor.tv_test_active_infos").state == "1"
    await house.orders()
    press = {"entity_id": "button.tv_test_sleep_if_free"}
    await hass.services.async_call("button", "press", press, blocking=True)
    assert await house.types() == ["sleep"]


async def test_champ_illisible_ne_refuse_pas_l_etat(house, caplog):
    await house.state(screenOn=True, inUse="peut-être")
    assert "inUse" in caplog.text and house.entry.runtime_data.reported["screenOn"] is True


async def test_info_echue_puis_renvoyee(house):
    await house.state(OFF)
    await house.call("info", title="A", priority="urgent", page="trains", duration=30)
    await house.orders()
    # Échue, mais la vérification de la minute n'est pas encore passée.
    house.freezer.tick(40)
    await house.call("info", title="A", priority="urgent", page="trains", duration=30)
    assert await house.types() == ["show"]


async def test_tv_revenue_sans_etat(house, hass):
    """Rallumée par une personne après une coupure : l'ancien « allumée par la maison » ne vaut plus rien."""
    off = async_mock_service(hass, "remote", "turn_off")
    await house.file("presence: {power: remote.tv}\n")
    await house.state(BY_HOME, capabilities={"keys": True})
    await house.later(120, online=False)
    await house.api.get("ping")
    assert house.entry.runtime_data.online
    await house.call("sleep")
    await house.call("info", title="A")
    assert off == [] and await house.types() == []
    await house.state(screenOn=True, wokeBy="human")
    assert await house.types() == ["notify"]


async def test_ordre_jamais_pris(house, hass):
    """TV tout juste tombée en veille profonde : l'info urgente repart par l'appareil associé."""
    on = async_mock_service(hass, "remote", "turn_on")
    await house.file("presence: {power: remote.tv}\n")
    await house.state(OFF)
    await house.call("info", title="Fumée", priority="urgent", duration={"minutes": 30})
    assert on == []
    await house.later(120, online=False)
    assert len(on) == 1
    await house.state(screenOn=True)
    assert await house.types() == ["notify"]
    await house.later(120)
    assert await house.types() == []


async def test_allumages_limites(house, hass):
    on = async_mock_service(hass, "remote", "turn_on")
    await house.file("presence: {power: remote.tv}\n")
    await house.call("info", title="A", priority="urgent", duration={"hours": 2})
    await house.later(3600, online=False)
    assert len(on) == 3
    await house.call("info", title="B", priority="urgent")
    assert len(on) == 4


async def test_rechargement_immediat(house, hass, hass_storage):
    await house.call("info", title="A")
    assert await hass.config_entries.async_reload(house.entry.entry_id)
    assert list(house.entry.runtime_data.home.infos.items) == ["a"]


async def test_fichier_mal_forme(house, hass):
    house.pages.write_text("pages:\n  - tiles: [{type: [switch], entity: light.a}]\n", encoding="utf-8")
    with pytest.raises(HomeAssistantError, match="mal placée"):
        await hass.services.async_call(DOMAIN, "reload", {}, blocking=True)


def test_cle_illisible():
    server = TvServer(8124)
    server.televisions["a" * 32] = object()
    assert server._television("\udcff") is None
