"""Règles de la bande météo."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from custom_components.tv_maison import weather as w

TZ = ZoneInfo("Europe/Brussels")
NOW = datetime(2026, 1, 12, 6, 50, tzinfo=TZ)


def hours(start, count, **kw):
    return [
        {
            "datetime": (start + timedelta(hours=n)).isoformat(),
            "condition": "rainy",
            "temperature": n,
            "precipitation_probability": n,
            **kw,
        }
        for n in range(count)
    ]


def build(**kw):
    data = {
        "city": "Ville A", "condition": "cloudy", "temperature": 6.6, "hourly": [], "daily": [], "rain": None,
        "warnings": None, "read_at": NOW, "now": NOW,
    }  # fmt: skip
    return w.build_weather(**{**data, **kw})


def test_colonnes():
    got = w.columns(hours(NOW.replace(hour=5, minute=0), 30), NOW)
    # 05 h est finie, 06 h court encore ; 16 heures en 6 colonnes de 3, au pire risque de chacune.
    assert [c["h"] for c in got] == ["06", "09", "12", "15", "18", "21"]
    assert [c["rain"] for c in got] == [3, 6, 9, 12, 15, 16] and got[0]["temp"] == 1
    evening = NOW.replace(hour=21)
    assert [c["h"] for c in w.columns(hours(evening.replace(minute=0), 7), evening)][:4] == ["21", "23", "01", "03"]
    assert w.columns([], NOW) == [] and w.columns([{"datetime": "x"}], NOW) == []


def test_minimum_maximum():
    daily = [
        {"datetime": "2026-01-12", "temperature": None, "templow": 2},
        {"datetime": "2026-01-13", "temperature": 9},
    ]
    assert w.extremes(daily, hours(NOW.replace(minute=0), 5), NOW) == (2, 4)
    # Certaines intégrations donnent des instants UTC : le 11 à 23:00 UTC est déjà le 12 ici.
    daily = [{"datetime": "2026-01-11T23:00:00+00:00", "temperature": 8, "templow": 1}]
    assert w.extremes(daily, [], NOW) == (1, 8)
    assert w.extremes([], [], NOW) == (None, None)


def test_vigilance():
    def item(level, name, start=-1, end=1):
        return {
            "level": level,
            "friendly_name": name,
            "starts_at": NOW + timedelta(hours=start),
            "ends_at": (NOW + timedelta(hours=end)).isoformat(),
        }

    items = [item(1, "Brouillard"), item(2, "Vent"), item(3, "Neige", 2, 5), item(None, "x"), "abîmé"]
    assert w.warning(items, NOW) == ("Vigilance orange — Vent", 2)
    assert w.warning([], NOW) == w.warning(None, NOW) == ("", 0)


def test_bande():
    got = build(rain="Pluie dans 20 min")
    assert (got["temp"], got["icon"], got["condition"], got["rain"]) == (
        7, "mdi:weather-cloudy", "Couvert", "Pluie dans 20 min",
    )  # fmt: skip
    assert (got["updated"], got["note"]) == ("06:50", "")
    assert build(rain="Pas de pluie prévue prochainement")["rain"] == ""
    old = build(rain="Pluie dans 20 min", read_at=NOW - timedelta(hours=8))
    assert (old["rain"], old["note"]) == ("", "Météo non relue depuis le 11/01 à 22:50")
    assert build(condition="inconnue", temperature="abc")["temp"] is None
