"""Règles de présence : le doute ne doit jamais éteindre une TV."""

import itertools

import pytest

from custom_components.tv_maison import presence as p
from custom_components.tv_maison.layout import ConfigError

FREE = {"wokeBy": "jeedom", "humanTookOver": False}
KEYS, SLEEP = {"capabilities": {"keys": True}}, {"capabilities": {"sleep": True}}


def test_lecture():
    body = {
        "inUse": True,
        "playing": None,
        "idleSeconds": 12.0,
        "foreground": "com.netflix.ninja",
        "wokeBy": "human",
        "capabilities": {"keys": True, "sleep": 1, "autre": True},
        "lastSleep": {"id": 3, "result": "failed"},
    }
    values, ignored = p.parse_presence(body)
    assert ignored == [] and values["idleSeconds"] == 12 and values["playing"] is None
    assert values["capabilities"]["keys"] is True and values["capabilities"]["sleep"] is False
    assert "dreaming" not in values
    assert p.parse_presence({}) == ({}, [])


@pytest.mark.parametrize(
    "bad",
    [
        {"inUse": 1},
        {"humanTookOver": "false"},
        {"idleSeconds": -1},
        {"idleSeconds": True},
        {"foreground": "a b"},
        {"capabilities": []},
        {"lastSleep": {"id": "3", "result": "done"}},
        {"lastSleep": {"id": 3, "result": "x"}},
    ],
)
def test_champ_illisible(bad):
    values, ignored = p.parse_presence(bad)
    assert values == {} and ignored == list(bad)


def test_allumage_inconnu():
    assert p.parse_presence({"wokeBy": "autre"}) == ({"wokeBy": None}, ["wokeBy"])


def test_regle_d_or():
    allowed = [
        (woke, took, asking)
        for woke, took, asking in itertools.product(["jeedom", "human", None], [False, True, None], [False, True])
        if p.golden_rule({"wokeBy": woke, "humanTookOver": took}, asking)
    ]
    assert allowed == [("jeedom", False, False)]
    assert not p.golden_rule({}, False)


def test_chemin_de_veille():
    assert p.sleep_route(SLEEP, True, True, False, False) == "app"
    assert p.sleep_route({**FREE, **KEYS}, True, True, False, False) == "power"
    # Hors ligne, touches non observées, reprise en main, question, état vide : jamais l'appareil associé.
    for presence, online, asking in (
        ({**FREE, **KEYS}, False, False),
        (FREE, True, False),
        ({**FREE, **KEYS, "humanTookOver": True}, True, False),
        ({**FREE, **KEYS}, True, True),
        ({}, True, False),
        ({**FREE, **SLEEP}, False, False),
    ):
        assert p.sleep_route(presence, online, True, False, asking) == "none"
    assert p.sleep_route({}, False, True, True, True) == "power"
    assert p.sleep_route({}, False, False, True, False) == "none"


def test_reglages():
    assert p.parse_presence_config(None) == p.PresenceConfig()
    config = p.parse_presence_config({"power": "remote.tv", "quiet": {"from": "22:30", "to": "07:00"}})
    assert [config.is_quiet(m) for m in (1349, 1350, 0, 419, 420)] == [False, True, True, True, False]
    day = p.parse_presence_config({"quiet": {"from": "13:00", "to": "14:00"}})
    assert [day.is_quiet(m) for m in (779, 780, 840)] == [False, True, False]
    # 22:30 sans guillemets : YAML 1.1 rend 1350.
    assert p.parse_presence_config({"quiet": {"from": 1350, "to": "07:00"}}).quiet == (1350, 420)
    for bad in (
        {"power": "light.x"},
        {"autre": 1},
        {"quiet": {"from": "25:00", "to": "07:00"}},
        {"quiet": {"from": "07:00", "to": "07:00"}},
        {"quiet": {"from": "07:00"}},
    ):
        with pytest.raises(ConfigError):
            p.parse_presence_config(bad)
