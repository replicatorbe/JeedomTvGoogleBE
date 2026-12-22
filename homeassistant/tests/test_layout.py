"""Règles pures : configuration, bornes, révision, actions."""

import pytest

from custom_components.tv_maison import layout as r


def tile(**kw):
    return r.parse_config({"pages": [{"tiles": [{"entity": "switch.a", **kw}]}]}).pages[0].tiles[0]


def served(config, readings=None):
    items = {t.id: t for p in config.pages for t in p.tiles}
    return r.build_layout(config, lambda i: r.build_tile(items[i], (readings or {}).get(i, r.Reading()), False))


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("21,5", 21.5), (3.0, 3), ("1e3", 1000), (True, None), (None, None), ("abc", None), ("nan", None), ("inf", None)],
)
def test_number(raw, expected):
    assert r.number(raw) == expected


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ({"pages": {}}, "liste"),
        ({"page": []}, "clé inconnue"),
        ({"pages": [{"tiles": [{"name": "x"}]}]}, "nécessaire"),
        ({"pages": [{"tiles": [{"entity": "x"}]}]}, "invalide"),
        ({"pages": [{"tiles": [{"entity": "a.b", "type": "zzz"}]}]}, "inconnu"),
        ({"pages": [{"tiles": [{"entity": "a.b", "icon": "zzz"}]}]}, "icône"),
        ({"pages": [{"tiles": [{"entity": "a.b", "min": 5, "max": 5}]}]}, "min"),
        ({"pages": [{"tiles": [{"entity": "a.b", "step": 0}]}]}, "step"),
        ({"pages": [{"id": "a"}, {"id": "a"}]}, "déjà utilisé"),
        ({"pages": [{"id": "a b"}]}, "invalide"),
        ({"pages": [], "keys": {"red": "x"}}, "n'existe pas"),
        ({"header": [{"entity": "a.b"}] * 7}, "6 éléments"),
        ({"pages": [{}] * 51}, "50 éléments"),
        ({"pages": [{"tiles": [{"type": "info", "actions": {"on": {"action": "a.b"}}}]}]}, "impossible"),
        ({"pages": [{"tiles": [{"type": "switch", "actions": {"on": {"action": "ab"}}}]}]}, "domaine.action"),
    ],
)
def test_configuration_refusee(raw, message):
    with pytest.raises(r.ConfigError, match=message):
        r.parse_config(raw)


def test_on_off_yaml_sont_des_booleens():
    assert set(tile(type="switch", actions={True: {"action": "a.b"}, False: {"action": "a.c"}}).actions) == {
        "on",
        "off",
    }


@pytest.mark.parametrize(
    ("kw", "device_class", "expected"),
    [
        ({"type": "switch", "entity": "lock.porte"}, None, True),
        ({"type": "shutter", "entity": "cover.x"}, "garage", True),
        ({"type": "shutter", "entity": "cover.x"}, "shutter", False),
        ({"type": "button", "entity": "button.x", "name": "Ouvrir le Portail"}, None, True),
        ({"type": "switch", "entity": "light.x", "name": "Garage"}, None, False),
        ({"type": "button", "name": "Garage", "icon": "camera", "actions": {"press": {"action": "a.b"}}}, None, False),
        ({"type": "button", "name": "Garage", "actions": {"press": {"action": "a.b"}}}, None, True),
        ({"type": "button", "name": "Portail", "icon": "camera", "entity": "button.x"}, None, True),
        ({"type": "info", "entity": "lock.porte"}, None, False),
        ({"type": "button", "actions": {"press": {"action": "alarm_control_panel.alarm_disarm"}}}, None, True),
        (
            {"type": "button", "actions": {"press": {"action": "script.x", "target": {"entity_id": ["lock.a"]}}}},
            None,
            True,
        ),
    ],
)
def test_commandes_sensibles(kw, device_class, expected):
    if "entity" not in kw:
        kw = {**kw, "entity": None}
    assert r.sensitive(tile(**kw), device_class) is expected


def test_bornes():
    assert r.bounds(tile(type="slider"), r.Reading()) == (0, 100, 1)
    assert r.bounds(tile(type="slider", min=10), r.Reading(min=15, max=25, step=0.5)) == (10, 25, 0.5)
    assert r.bounds(tile(type="shutter"), r.Reading()) is None
    assert r.bounds(tile(type="shutter"), r.Reading(roles=frozenset({"set"}))) == (0, 100, 10)


def test_revision_ignore_les_valeurs():
    config = r.parse_config({"pages": [{"tiles": [{"entity": "a.b"}]}]})
    first = served(config, {"p1t1": r.Reading(value="1")})["revision"]
    assert first == served(config, {"p1t1": r.Reading(value="2")})["revision"]
    assert first != served(config, {"p1t1": r.Reading(unit="W")})["revision"]
    assert len(first) == 8


def test_layout_omet_les_valeurs_par_defaut():
    layout = served(r.parse_config({"pages": [{"name": "A"}, {"name": "B", "hidden": True}]}))
    assert "header" not in layout and "keys" not in layout
    assert layout["pages"] == [
        {"id": "p1", "name": "A", "tiles": []},
        {"id": "p2", "name": "B", "hidden": True, "tiles": []},
    ]


def test_plan():
    roles = frozenset({"on", "off"})
    switch = tile(type="switch")
    assert r.plan(switch, "toggle", None, r.Reading(value="1", roles=roles)) == ("off", None)
    assert r.plan(switch, "toggle", None, r.Reading(value="0", roles=roles)) == ("on", None)
    assert r.plan(switch, "toggle", None, r.Reading(roles=roles | {"toggle"})) == ("toggle", None)
    slider = r.Reading(roles=frozenset({"set"}), min=15, max=25, step=0.5)
    assert r.plan(tile(type="slider"), "set", "99", slider) == ("set", 25)
    assert r.plan(tile(type="slider"), "set", "20,5", slider) == ("set", 20.5)


@pytest.mark.parametrize(
    ("kw", "action", "value", "reading", "code"),
    [
        ({"type": "switch"}, "toggle", None, r.Reading(roles=frozenset({"on", "off"})), 422),
        ({"type": "switch"}, "on", None, r.Reading(), 422),
        ({"type": "switch"}, "up", None, r.Reading(), 422),
        ({"type": "switch"}, "", None, r.Reading(), 400),
        ({"type": "info"}, "on", None, r.Reading(), 422),
        ({"type": "shutter"}, "set", 5, r.Reading(roles=frozenset({"up"})), 422),
        ({"type": "slider"}, "set", True, r.Reading(roles=frozenset({"set"})), 400),
        ({"type": "slider"}, "set", None, r.Reading(roles=frozenset({"set"})), 400),
        ({"type": "select"}, "set", None, r.Reading(roles=frozenset({"set"})), 400),
        ({"type": "select"}, "set", "z", r.Reading(roles=frozenset({"set"}), choices=(("a", "A"),)), 422),
    ],
)
def test_plan_refuse(kw, action, value, reading, code):
    with pytest.raises(r.ActionError) as err:
        r.plan(tile(**kw), action, value, reading)
    assert err.value.code == code


def test_fill():
    assert r.fill({"a": "$value", "b": ["x $value"]}, 5) == {"a": 5, "b": ["x 5"]}
