"""Traduction des entités en tuiles."""

import pytest

from custom_components.tv_maison.entities import Entities
from custom_components.tv_maison.layout import parse_config


def tile(**kw):
    return parse_config({"pages": [{"tiles": [kw]}]}).pages[0].tiles[0]


@pytest.mark.parametrize(
    ("kw", "state", "attributes", "value", "unit"),
    [
        ({"type": "switch", "entity": "light.a"}, "on", {}, "1", ""),
        ({"type": "switch", "entity": "climate.a"}, "heat", {}, "1", ""),
        ({"type": "switch", "entity": "climate.a"}, "off", {}, "0", ""),
        ({"type": "switch", "entity": "lock.a"}, "locked", {}, "1", ""),
        ({"type": "switch", "entity": "light.a"}, "unavailable", {}, None, ""),
        ({"type": "slider", "entity": "light.a"}, "on", {"brightness": 128}, "50", "%"),
        ({"type": "slider", "entity": "light.a"}, "off", {}, "0", "%"),
        ({"type": "slider", "entity": "climate.a"}, "heat", {"temperature": 21.0}, "21", "°C"),
        ({"type": "shutter", "entity": "cover.a"}, "open", {"current_position": 40}, "40", "%"),
        ({"type": "shutter", "entity": "cover.a"}, "closed", {}, "0", ""),
        ({"type": "select", "entity": "climate.a"}, "cool", {"hvac_modes": ["off", "cool"]}, "cool", ""),
        ({"entity": "sensor.a"}, "12.3", {"unit_of_measurement": "W"}, "12.3", "W"),
        ({"entity": "binary_sensor.a"}, "on", {}, "Oui", ""),
        ({"entity": "binary_sensor.a", "labels": {True: "Ouverte"}}, "on", {}, "Ouverte", ""),
        ({"entity": "climate.a", "state": {"entity": "climate.a", "attribute": "current_temperature"}},
         "heat", {"current_temperature": 19.5}, "19.5", "°C"),
        ({"type": "scene", "entity": "scene.a"}, "unknown", {}, None, ""),
        ({"type": "button", "entity": "lock.a", "state": "lock.a"}, "unlocked", {}, "Déverrouillé", ""),
        ({"type": "button", "entity": "lock.a", "state": "lock.a", "labels": {"unlocked": "Ouvert"}},
         "unlocked", {}, "Ouvert", ""),
        ({"entity": "sensor.a"}, "unknown", {}, None, ""),
    ],
)  # fmt: skip
async def test_valeur(hass, kw, state, attributes, value, unit):
    hass.states.async_set(kw["entity"], state, attributes)
    reading = Entities(hass).read(tile(**kw))
    assert (reading.value, reading.unit) == (value, unit)


async def test_volet_sans_position(hass):
    hass.states.async_set("cover.a", "open", {"supported_features": 11})
    hass.states.async_set("cover.b", "open", {"supported_features": 15})
    entities = Entities(hass)
    assert entities.read(tile(type="shutter", entity="cover.a")).roles == {"up", "down", "stop"}
    assert "set" in entities.read(tile(type="shutter", entity="cover.b")).roles


async def test_choix_et_bornes_gardes_si_indisponible(hass):
    entities = Entities(hass)
    attributes = {"hvac_modes": ["off", "heat"], "min_temp": 16, "max_temp": 30}
    select, slider = tile(type="select", entity="climate.a"), tile(type="slider", entity="climate.a")
    hass.states.async_set("climate.a", "heat", attributes)
    before = entities.read(select).choices, entities.read(slider).min
    hass.states.async_set("climate.a", "unavailable", {})
    assert (entities.read(select).choices, entities.read(slider).min) == before
    assert before == ((("off", "Arrêt"), ("heat", "Chauffage")), 16)
    assert entities.read(select).value is None
