"""Barre d'état et indicateurs."""

import pytest

from custom_components.tv_maison import status as s
from custom_components.tv_maison.layout import ConfigError


def bar(*indicators, **kw):
    return s.parse_status({"indicators": list(indicators), **kw})


def test_defauts():
    assert s.parse_status(None) is None
    assert s.build(None, s.Temporary(), str) is None
    assert s.build(s.parse_status({}), s.Temporary(), str) == {
        "corner": "bottom_start",
        "clock": True,
        "opacity": 85,
        "items": [],
    }


@pytest.mark.parametrize(
    "raw",
    [
        {"corner": "milieu"},
        {"opacity": 101},
        {"clock": "oui"},
        {"autre": 1},
        {"indicators": [{}]},
        {"indicators": [{"id": "a"}, {"id": "a"}]},
        {"indicators": [{"id": "a", "shape": "étoile"}]},
        {"indicators": [{"id": "a", "icon": "http://x"}]},
        {"indicators": [{"id": "a", "icon_color": "rouge"}]},
        {"indicators": [{"id": str(i)} for i in range(31)]},
    ],
)
def test_refus(raw):
    with pytest.raises(ConfigError):
        s.parse_status(raw)


def test_modeles():
    results = {"{{ v }}": True, "{{ t }}": 18, "{{ c }}": "#f00", "{{ faux }}": "off", "{{ err }}": None}
    config = bar(
        {"id": "a", "visible": "{{ v }}", "text": "{{ t }}", "icon": "mdi:sun", "icon_color": "{{ c }}"},
        {"id": "b", "visible": "{{ faux }}"},
        {"id": "c", "visible": "{{ err }}"},
        {"id": "d", "text": "{{ err }}"},
        {"id": "e", "icon": "{{ err }}", "visible": True},
    )
    items = s.build(config, s.Temporary(), results.get)["items"]
    assert [i["id"] for i in items] == ["a", "e"]
    assert (items[0]["text"], items[0]["icon"], items[0]["iconColor"]) == ("18", "mdi:sun", "#FF0000")
    assert items[1]["icon"] == s.DEFAULT_ICON


def test_temporaires():
    temporary = s.Temporary()
    temporary.put("a", s.item("a", {"text": "T"}), 50)
    temporary.put("z", s.item("z", {}), None)
    items = s.build(bar({"id": "a", "text": "fixe"}, {"id": "b"}), temporary, str)["items"]
    assert [(i["id"], i["text"]) for i in items] == [("a", "T"), ("b", ""), ("z", "")]
    assert temporary.next_expiry() == 50 and s.Temporary(temporary.items).items == temporary.items
    assert temporary.purge(50) and list(temporary.items) == ["z"]
    assert temporary.remove("z") and not temporary.remove("z")
    for i in range(25):
        temporary.put(str(i), {}, None)
    assert len(temporary.items) == s.MAX_TEMPORARY
