"""Une TV fictive et un client HTTP branché sur son serveur."""

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.tv_maison.const import API_PATH, DOMAIN, KEY_HEADER
from custom_components.tv_maison.server import TvServer

TOKEN = "0123456789abcdef0123456789abcdef"

PAGES = """
header:
  - {label: Dehors, icon: temperature, entity: sensor.dehors}
keys: {red: maison}
pages:
  - id: maison
    name: Maison
    tiles:
      - {id: lampe, type: switch, name: Lampe, icon: light, entity: input_boolean.lampe}
      - {id: consigne, type: slider, name: Consigne, entity: input_number.consigne, unit: "°C"}
      - {id: mode, type: select, name: Mode, entity: input_select.mode}
      - {id: temperature, name: Dehors, entity: sensor.dehors}
      - {id: panne, type: button, name: Panne, actions: {press: {action: test.panne}}}
  - id: cachee
    name: Cachée
    hidden: true
    tiles: []
"""


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations):
    return


@pytest.fixture
def pages(tmp_path, hass):
    hass.config.config_dir = str(tmp_path)
    folder = tmp_path / "tv_maison"
    folder.mkdir()
    path = folder / "tv_test.yaml"
    path.write_text(PAGES, encoding="utf-8")
    return path


@pytest.fixture
async def entry(hass, pages, monkeypatch):
    async def no_port(self):
        return None

    monkeypatch.setattr(TvServer, "start", no_port)
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "input_boolean", {"input_boolean": {"lampe": {}}})
    assert await async_setup_component(
        hass, "input_number", {"input_number": {"consigne": {"min": 15, "max": 25, "step": 0.5, "initial": 20}}}
    )
    assert await async_setup_component(
        hass, "input_select", {"input_select": {"mode": {"options": ["Jour", "Nuit"], "initial": "Jour"}}}
    )
    hass.states.async_set("sensor.dehors", "7.5", {"unit_of_measurement": "°C"})
    mock = MockConfigEntry(domain=DOMAIN, title="TV test", data={"name": "TV test", "token": TOKEN, "port": 8124})
    mock.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock.entry_id)
    await hass.async_block_till_done()
    return mock


class Api:
    def __init__(self, client):
        self.client = client

    async def get(self, action, key=TOKEN, **params):
        headers = {KEY_HEADER: key} if key else {}
        reply = await self.client.get(API_PATH, params={"action": action, **params}, headers=headers)
        return reply.status, await reply.json()

    async def post(self, action, **kwargs):
        reply = await self.client.post(API_PATH, params={"action": action}, headers={KEY_HEADER: TOKEN}, **kwargs)
        return reply.status, await reply.json()

    async def exec(self, tile, action, **extra):
        return await self.post("exec", json={"tile": tile, "action": action, **extra})


@pytest.fixture
async def api(hass, entry, socket_enabled, aiohttp_client):
    return Api(await aiohttp_client(hass.data[DOMAIN][8124].application()))
