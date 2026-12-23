"""Règles des trains, avec des réponses d'iRail fictives."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.tv_maison import trains as t
from custom_components.tv_maison.layout import ConfigError

TZ = ZoneInfo("Europe/Brussels")
RAW = {"from": "Ville A", "to": "Ville B", "start": "06:30", "end": "08:30", "days": ["mon", "tue"], "threshold": 3}


def at(text, day=12):  # le 12/01/2026 est un lundi
    return datetime.fromisoformat(f"2026-01-{day:02d}T{text}").replace(tzinfo=TZ)


def connection(when, vehicle="IC 1", delay=0, **kw):
    departure = {
        "time": str(int(when.timestamp())),
        "delay": str(delay),
        "station": "Ville A",
        "vehicleinfo": {"shortname": vehicle},
        "platform": "1",
        "platforminfo": {"normal": "1"},
        "canceled": "0",
        "left": "0",
        "direction": {"name": "Ville C"},
        **kw.pop("departure", {}),
    }
    return {"departure": departure, "arrival": {"station": "Ville B", "canceled": "0"}, "duration": "1500", **kw}


def section(**kw):
    return t.parse_section({**RAW, **kw}, "Trajet")


def read(items, now, sec=None):
    route = (sec or section()).route
    found = {}
    for slot in t.slots(route, now):
        got, names = t.parse_connections({"connection": items}, slot, now)
        found[slot.start] = t.merge([], got, slot)
    return t.succeeded(t.Reading(), now, found, names)


def test_reglages():
    sec = section()
    assert (sec.title, sec.threshold, sec.route.days, sec.route.first) == ("Ville A → Ville B", 3, (0, 1), 390)
    for bad in (
        {"to": "ville a"},
        {"from": None},
        {"start": "8h"},
        {"end": "06:30"},
        {"days": ["lundi"]},
        {"days": []},
        {"days": "mon"},
        {"threshold": 0},
        {"watch_before": 999},
        {"autre": 1},
    ):
        with pytest.raises(ConfigError):
            section(**bad)


def test_creneaux():
    route = section().route
    assert [s.start for s in t.slots(route, at("07:00"))] == [at("06:30"), at("06:30", 13)]
    assert [s.start for s in t.slots(route, at("09:00", 13))] == [at("06:30", 19), at("06:30", 20)]
    night = section(start="22:00", end="01:00").route
    assert t.slots(night, at("00:30", 13))[0].start == at("22:00")
    assert t.watching(route, at("05:30")) and not t.watching(route, at("05:29")) and not t.watching(route, at("08:31"))


def test_rythme():
    route, reading = section().route, t.Reading(read_at=at("07:00"))
    assert t.due(route, t.Reading(), at("03:00"))
    assert not t.due(route, reading, at("07:00:30")) and t.due(route, reading, at("07:00:56"))
    assert not t.due(route, t.Reading(read_at=at("10:00")), at("10:30"))
    assert t.due(route, t.Reading(read_at=at("10:00")), at("11:00"))
    assert not t.due(route, t.Reading(read_at=at("00:00")), at("03:00"))
    # En panne : de plus en plus rare, mais jamais plus de 2 min quand quelqu'un attend son train.
    down = t.Reading(read_at=at("06:00"), failures=8, failed_at=at("07:00"))
    assert not t.due(route, down, at("07:01")) and t.due(route, down, at("07:02"))
    down.failed_at = at("10:00")
    assert not t.due(route, down, at("10:50")) and t.due(route, down, at("11:00"))
    down.failed_at, down.error = at("07:00"), "introuvable"
    assert not t.due(route, down, at("07:02"))


def test_creneau_suivant_relu_rarement():
    route = section().route
    reading = read([], at("07:00"))
    assert [s.start for s in t.slots_to_read(route, reading, at("07:01"))] == [at("06:30")]
    # Le créneau du jour fini, celui de la semaine suivante n'a encore jamais été lu.
    assert len(t.slots_to_read(route, reading, at("08:31"))) == 2
    assert len(t.slots_to_read(route, t.Reading(), at("07:00"))) == 2


def test_section():
    now = at("07:10")
    items = [
        connection(at("06:40"), "P 1"),
        connection(at("07:00"), "P 2", delay=900, departure={"platforminfo": {"normal": "0"}, "platform": "4"}),
        connection(at("07:15"), "P 3", departure={"canceled": "1"}),
        connection(at("07:20"), "P 4", delay=60, departure={"platform": "?"}, vias={"number": "1"}),
        connection(at("07:25"), "P 5", departure={"left": "1"}),
        connection(at("08:45"), "P 6"),
        connection(at("07:00", 13), "P 7"),
    ]
    got = t.build_section(1, section(), read(items, now), [], now)
    assert [(r["vehicle"], r["status"], r["next"]) for r in got["trains"]] == [
        ("P 2", "delayed", True),
        ("P 3", "canceled", False),
        ("P 4", "slight", False),
    ]
    first, _, last = got["trains"]
    assert (first["time"], first["real"], first["delay"], first["platform"]) == ("07:00", "07:15", 15, "4")
    assert first["platformChanged"] and last["platform"] == "" and last["transfers"] == 1
    assert (got["day"], got["updated"], got["notes"]) == ("", "07:10", [])
    # Sans nouvelle lecture, le temps fait disparaître les trains partis.
    later = t.build_section(1, section(), read(items, now), [], at("07:17"))
    assert [(r["vehicle"], r["next"]) for r in later["trains"]] == [("P 4", True)]


def test_jour_suivant():
    now = at("09:00")
    got = t.build_section(1, section(), read([connection(at("07:00", 13))], now), [], now)
    assert got["day"] == "Demain" and len(got["trains"]) == 1
    now = at("09:00", 13)
    got = t.build_section(1, section(), read([connection(at("07:00", 19)), connection(at("07:00", 20))], now), [], now)
    assert got["day"] == "19/01" and len(got["trains"]) == 1


def test_doublon_et_limite():
    now = at("06:00")
    twice = [connection(at("07:00")), {**connection(at("07:00")), "duration": "900"}]
    slot = t.slots(section().route, now)[0]
    got, names = t.parse_connections({"connection": twice}, slot, now)
    assert [x.duration for x in t.merge([], got, slot)] == [900] and names == ("Ville A", "Ville B")
    many = [connection(at("07:00") + timedelta(minutes=n), f"P {n}") for n in range(9)]
    assert len(t.build_section(1, section(), read(many, now), [], now)["trains"]) == 6


def test_notes():
    now = at("07:00")
    alert = {"alert": {"header": "Rame\ncourte", "startTime": "1", "endTime": "0"}, "number": "1"}
    later = {"alert": [{"header": "Travaux", "startTime": str(int(at("07:00", 25).timestamp()))}]}
    items = [connection(at("07:10"), alerts=alert), connection(at("07:20"), alerts=later)]
    raw = [
        {"title": "Ville A : panne", "description": "x", "type": "disturbance"},
        {"title": "Travaux", "description": "Ville A", "type": "planned"},
        {"title": "Ailleurs", "description": "Ville Abbaye", "type": "disturbance"},
    ]
    incidents = t.disturbances({"disturbance": raw})
    assert len(incidents) == 2 and t.about(("Ans",), [("x", "dans ans")]) == []
    got = t.build_section(1, section(), read(items, now), incidents, now)
    assert got["notes"] == ["Ville A : panne", "Rame courte"]
    old = t.build_section(1, section(), read(items, at("06:40")), incidents, now)
    assert old["notes"][0] == "Horaires non relus depuis 06:40 : iRail injoignable ?" and len(old["notes"]) == 2
    assert t.build_section(1, section(), t.Reading(), [], now)["notes"] == ["Horaires pas encore lus"]
    lost = t.failed(t.Reading(), now, "Trajet introuvable")
    assert t.build_section(1, section(), lost, [], now)["notes"] == ["Trajet introuvable"]


@pytest.mark.parametrize("data", [None, [], {}, {"error": 1}])
def test_reponse_incomplete(data):
    with pytest.raises(ValueError):
        t.parse_connections(data, t.slots(section().route, at("07:00"))[0], at("07:00"))


@pytest.mark.parametrize(
    "raw", ["x", [1], [{}], [{"departure": {"time": "abc"}}], [{"departure": {"time": "1e30"}}], ""]
)
def test_donnees_abimees(raw):
    assert t.parse_connections({"connection": raw}, t.slots(section().route, at("07:00"))[0], at("07:00"))[0] == []


def test_changement_d_heure():
    """Nuit du 28 au 29 mars 2026 : le créneau reste à 06:30, heure de la maison."""
    now = datetime(2026, 3, 28, 20, 0, tzinfo=TZ)
    slot = t.slots(section(days=["sun"]).route, now)[0]
    assert slot.start.isoformat() == "2026-03-29T06:30:00+02:00"


def test_etat_du_trajet():
    now = at("06:35")
    arrival = {"time": str(int(at("07:02").timestamp())), "delay": "120", "canceled": "0"}
    items = [
        connection(at("06:31"), "IC 0"),
        connection(at("06:37"), "IC 1", 240, arrival=arrival, departure={"occupancy": {"name": "low"}}),
        connection(at("06:44"), "IC 2", departure={"canceled": "1"}),
        connection(at("06:52"), "P 3", 60, alerts={"alert": {"header": "Travaux"}}),
    ]
    sec = section()
    state = t.overview(sec, read(items, now, sec), [("Incident", "ville a")], now)
    assert [train.vehicle for train in state.trains] == ["IC 1", "IC 2", "P 3"]
    assert (state.fallback.vehicle, state.late, state.canceled, state.worst, state.disturbed) == ("P 3", 2, 1, 4, True)
    assert state.alerts == ("P 3 : Travaux", "Incident")
    assert (state.trains[0].arrival, state.trains[0].occupancy) == (at("07:04"), "Faible")


@pytest.mark.parametrize(
    ("departure", "delay", "expected"),
    [({}, 0, False), ({}, 120, False), ({}, 180, True), ({"platforminfo": {"normal": "0"}}, 0, True)],
)
def test_trajet_perturbe(departure, delay, expected):
    now, sec = at("06:35"), section()
    reading = read([connection(at("06:37"), delay=delay, departure=departure)], now, sec)
    state = t.overview(sec, reading, [("Incident", "ville a")], now)
    assert (state.disturbed, state.fallback) == (expected, None)


def test_sans_train():
    sec = section()
    state = t.overview(sec, t.Reading(), [], at("06:35"))
    assert (state.trains, state.fallback, state.disturbed, state.worst) == ([], None, False, 0)


def test_lecture_demandee():
    now = at("06:35")
    assert t.may_force(t.Reading(), now)
    assert not t.may_force(t.Reading(read_at=now - timedelta(seconds=10)), now)
    assert t.may_force(t.Reading(read_at=now - timedelta(seconds=20)), now)
    assert not t.may_force(t.Reading(failed_at=now - timedelta(seconds=5)), now)
