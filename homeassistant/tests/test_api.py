"""Contrat HTTP de bout en bout, avec de vraies entités."""

import asyncio
import logging
import time

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.tv_maison import television as tv_module
from custom_components.tv_maison.const import DOMAIN

from .conftest import TOKEN


async def test_cle(api, caplog):
    caplog.set_level(logging.DEBUG)
    bad = "f" * 32
    assert await api.get("ping", key=None) == (401, {"error": "Clé invalide"})
    assert await api.get("ping", key=bad) == (401, {"error": "Clé invalide"})
    assert (await api.get("ping", key="é"))[0] == 401
    status, body = await api.get("ping")
    assert status == 200 and body["ok"] and body["schema"] == 1 and body["tv"]["name"] == "TV test"
    assert isinstance(body["tv"]["id"], int)
    ours = [m.getMessage() for m in caplog.records if m.name.startswith("custom_components")]
    assert not any(TOKEN in m or bad in m for m in ours)


async def test_action_inconnue(api):
    assert await api.get("zzz") == (400, {"error": "Action inconnue"})
    assert await api.get("") == (400, {"error": "Action absente"})


async def test_layout(api):
    status, body = await api.get("layout")
    assert status == 200 and body["schema"] == 1 and body["keys"] == {"red": "maison"}
    assert body["header"] == [{"id": "h1", "label": "Dehors", "icon": "temperature", "value": "7.5", "unit": "°C"}]
    tiles = {t["id"]: t for t in body["pages"][0]["tiles"]}
    assert tiles["lampe"]["value"] == "0"
    assert (tiles["consigne"]["min"], tiles["consigne"]["max"], tiles["consigne"]["step"]) == (15, 25, 0.5)
    assert tiles["mode"]["choices"] == [{"value": "Jour", "label": "Jour"}, {"value": "Nuit", "label": "Nuit"}]
    assert body["pages"][1]["hidden"] is True
    assert "input_boolean" not in str(body)


async def test_exec(hass, api):
    assert await api.exec("lampe", "toggle") == (200, {"ok": True, "value": "1"})
    assert hass.states.get("input_boolean.lampe").state == "on"
    assert await api.exec("consigne", "set", value=99) == (200, {"ok": True, "value": "25"})
    assert hass.states.get("input_number.consigne").state == "25.0"
    assert (await api.exec("mode", "set", value="Nuit"))[1]["value"] == "Nuit"


async def test_exec_refus(hass, api):
    assert await api.exec("zzz", "on") == (404, {"error": "Tuile inconnue"})
    assert await api.exec("h1", "on") == (404, {"error": "Tuile inconnue"})
    assert (await api.exec("temperature", "on"))[0] == 422
    assert (await api.exec("mode", "set", value="Été"))[0] == 422
    assert (await api.exec("consigne", "set", value="x"))[0] == 400
    assert await api.post("exec", json={"action": "on"}) == (400, {"error": "Paramètre « tile » manquant"})
    assert await api.post("exec", json={"tile": "lampe"}) == (400, {"error": "Paramètre « action » manquant"})
    assert await api.post("exec", data="[]") == (400, {"error": "JSON invalide"})
    assert await api.post("exec", data="{") == (400, {"error": "JSON invalide"})
    assert await api.post("exec", data="x" * 70000) == (400, {"error": "Requête trop volumineuse"})
    assert await api.get("exec") == (400, {"error": "exec attend une requête POST"})


async def test_exec_echec(hass, api):
    async def fail(_call):
        raise HomeAssistantError("appareil muet")

    hass.services.async_register("test", "panne", fail)
    status, body = await api.exec("panne", "press")
    assert status == 500 and "appareil muet" in body["error"]


async def test_exec_action_longue(hass, api, monkeypatch):
    monkeypatch.setattr(tv_module, "EXEC_WAIT_SECONDS", 0.05)
    release = asyncio.Event()

    async def slow(_call):
        await release.wait()

    hass.services.async_register("test", "panne", slow)
    assert (await api.exec("panne", "press"))[0] == 200
    release.set()


async def test_changes(hass, api):
    assert (await api.get("changes", since="abc"))[0] == 400
    revision = (await api.get("layout"))[1]["revision"]
    hass.states.async_set("sensor.dehors", "8", {"unit_of_measurement": "°C"})
    _, first = await api.get("changes")
    assert first["changes"] == [] and first["commands"] == [] and first["revision"] == revision
    # Le changement survenu entre layout et le premier changes n'est pas perdu.
    _, second = await api.get("changes", since=first["since"])
    assert {c["tile"]: c["value"] for c in second["changes"]} == {"h1": "8", "temperature": "8"}

    waiting = asyncio.create_task(api.get("changes", since=second["since"]))
    await asyncio.sleep(0.05)
    assert not waiting.done()
    started = time.monotonic()
    hass.states.async_set("input_boolean.lampe", "on")
    _, third = await waiting
    assert third["changes"] == [{"tile": "lampe", "value": "1"}]
    assert time.monotonic() - started < 1


async def test_changes_echeance_et_remplacement(api, monkeypatch):
    await api.get("layout")
    since = (await api.get("changes"))[1]["since"]
    old = asyncio.create_task(api.get("changes", since=since))
    await asyncio.sleep(0.05)
    monkeypatch.setattr(tv_module, "LONGPOLL_SECONDS", 0.1)
    new = await api.get("changes", since=since)
    assert (await asyncio.wait_for(old, 1))[1]["changes"] == []
    assert new[0] == 200 and new[1]["since"] == since
    # Un curseur du futur est ramené à maintenant.
    assert (await api.get("changes", since="99999999999"))[1]["since"] == since


async def test_rechargement(hass, api, pages):
    before = (await api.get("layout"))[1]["revision"]
    since = (await api.get("changes"))[1]["since"]
    waiting = asyncio.create_task(api.get("changes", since=since))
    await asyncio.sleep(0.05)
    good = pages.read_text(encoding="utf-8")
    pages.write_text("pages: 3", encoding="utf-8")
    with pytest.raises(HomeAssistantError, match="liste"):
        await hass.services.async_call(DOMAIN, "reload", blocking=True)
    assert (await api.get("layout"))[1]["revision"] == before and not waiting.done()
    pages.write_text("pages: [", encoding="utf-8")
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(DOMAIN, "reload", blocking=True)
    pages.write_text(good.replace("name: Maison", "name: Accueil"), encoding="utf-8")
    await hass.services.async_call(DOMAIN, "reload", blocking=True)
    assert (await asyncio.wait_for(waiting, 1))[1]["revision"] != before


async def test_state(hass, api):
    body = {"visible": True, "screenOn": 1, "page": "maison", "appVersion": "0.14.0", "battery": 3}
    assert await api.post("state", json=body) == (200, {"ok": True})
    assert await api.post("state") == (200, {"ok": True})
    await hass.async_block_till_done()
    state = {key: hass.states.get(key).state for key in hass.states.async_entity_ids() if "tv_test" in key}
    assert state["binary_sensor.tv_test_online"] == state["binary_sensor.tv_test_screen_on"] == "on"
    assert state["binary_sensor.tv_test_app_visible"] == "on"
    assert state["sensor.tv_test_displayed_page"] == "Maison" and state["sensor.tv_test_app_version"] == "0.14.0"
    assert (await api.post("state", json={"visible": "x"}))[1]["error"] == "Champ « visible » : booléen attendu"
    assert (await api.post("state", json={"page": 3}))[0] == 400
    assert (await api.post("state", json={"appVersion": " "}))[0] == 400


async def test_retrait(hass, api, entry):
    waiting = asyncio.create_task(api.get("changes", since=(await api.get("changes"))[1]["since"]))
    await asyncio.sleep(0.05)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await asyncio.wait_for(waiting, 1)
    assert hass.data[DOMAIN] == {}
