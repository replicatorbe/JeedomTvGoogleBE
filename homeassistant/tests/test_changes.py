"""Curseur et suivi des valeurs."""

import pytest

from custom_components.tv_maison.changes import Clock, Tracker, parse_since


def test_curseur_croissant_meme_si_l_heure_recule():
    times = iter([100.0, 100.0, 50.0])
    clock = Clock(lambda: next(times))
    first = clock.tick()
    assert clock.tick() > first > 100.0


def test_fusion_et_ordre():
    clock = Clock()
    tracker = Tracker(clock)
    tracker.reset({"a": "1", "b": "1"})
    start = clock.last
    assert tracker.since(start) == []
    assert not tracker.update("a", "1")
    tracker.update("a", "2")
    tracker.update("b", "3")
    tracker.update("a", "4")
    assert tracker.since(start) == [{"tile": "b", "value": "3"}, {"tile": "a", "value": "4"}]
    assert tracker.since(clock.last) == []


@pytest.mark.parametrize(("raw", "expected"), [(None, None), ("", None), ("0", None), ("12.5", 12.5)])
def test_parse_since(raw, expected):
    assert parse_since(raw) == expected


@pytest.mark.parametrize("raw", ["abc", "-1", "nan", "inf", "1e20"])
def test_parse_since_invalide(raw):
    with pytest.raises(ValueError):
        parse_since(raw)
