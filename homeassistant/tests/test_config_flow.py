"""Ajout d'une TV dans l'interface."""

from unittest.mock import patch

from homeassistant.config_entries import SOURCE_USER

from custom_components.tv_maison.const import DOMAIN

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
