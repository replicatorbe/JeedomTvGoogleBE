"""Règles du centre d'info."""

import pytest

from custom_components.tv_maison import infos as i
from custom_components.tv_maison.orders import OrderError


def info(title="Poubelles", until=700.0, now=100.0, **kw):
    data = {"message": "", "key": None, "priority": "info", "page": None, **kw}
    return i.make_info(title, data["message"], data["key"], data["priority"], data["page"], until, now)


def test_info():
    assert info("Poubelles PMC !")["key"] == "poubelles-pmc"
    assert info("🔥")["key"].startswith("k") and info("🔥")["key"] == info("🔥")["key"]
    assert info(until=1e9)["until"] == 100 + 86400
    with pytest.raises(OrderError):
        info(" ")


def test_remplacement():
    store = i.Infos()
    assert store.put(info()) == (True, None)
    store.items["poubelles"]["shown"] = True
    assert store.put(info(until=900)) == (False, None)
    assert store.items["poubelles"]["until"] == 900
    show, old = store.put(info(message="Demain"))
    assert show and old["message"] == "" and store.waiting()
    assert i.Infos(store.items).items == store.items and i.Infos({"a": {}}).items == {}
    assert store.expire(699) == [] and [e["key"] for e in store.expire(700)] == ["poubelles"]
    for n in range(25):
        store.put(info(f"n{n}"))
    assert len(store.items) == i.MAX_INFOS


@pytest.mark.parametrize(
    ("priority", "changes", "expected"),
    [
        ("info", {"screen_on": True}, "show"),
        ("info", {}, None),
        ("important", {}, "app"),
        ("important", {"quiet": True}, None),
        ("important", {"allowed": False}, None),
        ("urgent", {"quiet": True, "allowed": False}, "app"),
        ("urgent", {"app_wake": False}, "power"),
        ("urgent", {"app_wake": False, "has_power": False}, None),
        ("urgent", {"screen_on": None}, None),
    ],
)
def test_decision(priority, changes, expected):
    context = {"screen_on": False, "app_wake": True, "has_power": True, "allowed": True, "quiet": False}
    assert i.plan(priority, **{**context, **changes}) == expected


def test_ordres():
    order = i.info_order(info(priority="urgent"), None, True, 100)
    assert (order["type"], order["tag"], order["duration"], order["wake"]) == ("notify", "info-poubelles", 60, True)
    order = i.info_order(info(), "p1", False, 690)
    assert (order["mode"], order["duration"], order["fallback"]["title"]) == ("auto", 30, "Poubelles")
    assert "wake" not in order
