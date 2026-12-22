"""Ajout d'une TV dans l'interface."""

import asyncio
from unittest.mock import patch

from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.tv_maison.const import DOMAIN
from custom_components.tv_maison.server import TvServer

from .conftest import TOKEN


async def test_ajout_et_doublons(hass, entry):
    async def submit(**data):
        flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        assert flow["errors"] == {}
        return await hass.config_entries.flow.async_configure(flow["flow_id"], data)

    assert (await submit(name="B", token="court", port=8124))["errors"] == {"token": "invalid_token"}
    assert (await submit(name="B", token=TOKEN, port=8124))["errors"] == {"token": "token_used"}
    assert (await submit(name="tv TEST", token="b" * 32, port=8124))["errors"] == {"name": "name_used"}
    with patch("custom_components.tv_maison.async_setup_entry", return_value=True):
        done = await submit(name=" Chambre ", token="b" * 32, port=8124)
    assert done["type"] == "create_entry" and done["data"]["name"] == "Chambre"


async def test_reconfiguration(hass, entry):
    flow = await entry.start_reconfigure_flow(hass)
    done = await hass.config_entries.flow.async_configure(flow["flow_id"], {"token": "c" * 32, "port": 8125})
    assert done["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert list(hass.data[DOMAIN]) == [8125]
    assert list(hass.data[DOMAIN][8125].televisions) == ["c" * 32]


async def test_port_occupe_puis_libre(hass, pages, monkeypatch):
    """Deux TV sur un port occupé : une fois libéré, les deux sont servies par le même serveur."""
    free = False

    async def start(self):
        await asyncio.sleep(0)
        if not free:
            raise OSError(48, "occupé")

    monkeypatch.setattr(TvServer, "start", start)
    entries = [
        MockConfigEntry(domain=DOMAIN, data={"name": name, "token": letter * 32, "port": 8124})
        for name, letter in (("TV test", "a"), ("Chambre", "b"))
    ]
    for entry in entries:
        entry.add_to_hass(hass)
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    assert {entry.state for entry in entries} == {ConfigEntryState.SETUP_RETRY}
    free = True
    for entry in entries:
        assert await hass.config_entries.async_reload(entry.entry_id)
    assert len(hass.data[DOMAIN][8124].televisions) == 2
