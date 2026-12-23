"""Prochains trains d'un trajet : créneaux, réponse d'iRail et section du tableau. Aucune dépendance à Home Assistant.

Les heures sont des `datetime` dans le fuseau de la maison : les créneaux suivent les changements d'heure.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any

from .layout import ConfigError, fold, known_keys, mapping, number
from .presence import minutes

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
MAX_TRAINS = 6
MAX_NOTES = 2
MAX_TITLE = 64
MAX_NOTE = 200
MAX_ALERTS = 3
OCCUPANCY = {"low": "Faible", "medium": "Moyenne", "high": "Forte"}

# iRail est un service gratuit : une lecture par minute seulement quand quelqu'un peut prendre le train.
WATCH_SECONDS = 60
IDLE_SECONDS = 3600
QUIET_HOURS = range(1, 5)
BACKOFF_SECONDS = 60
BACKOFF_WATCHING = 120
# Lecture demandée à la main : jamais deux de suite.
FORCE_SECONDS = 20
# Un créneau lointain ne change guère : on le relit rarement.
NEXT_SLOT_SECONDS = 1800
FAR_SLOT_SECONDS = 10800
FAR = timedelta(hours=6)

LOOKBACK = timedelta(minutes=30)
GONE = timedelta(minutes=1)
STALE_WATCHING = 600
STALE_IDLE = 21600

_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")


@dataclass(frozen=True, slots=True)
class Route:
    start: str  # gare de départ, nom ou identifiant iRail
    end: str
    first: int  # début et fin du créneau, en minutes depuis minuit
    last: int
    days: tuple[int, ...]
    watch_before: int


@dataclass(frozen=True, slots=True)
class Section:
    """Un trajet tel qu'une TV le montre."""

    route: Route
    title: str
    threshold: int


@dataclass(frozen=True, slots=True)
class Slot:
    start: datetime
    end: datetime


@dataclass(frozen=True, slots=True)
class Train:
    time: datetime
    delay: int  # secondes
    vehicle: str
    direction: str
    platform: str
    platform_changed: bool
    canceled: bool
    left: bool
    transfers: int
    duration: int
    alerts: tuple[str, ...]
    slot: datetime  # début du créneau : le « jour » du train, même après minuit
    arrival: datetime | None = None  # retard d'arrivée compris
    occupancy: str = ""

    @property
    def real(self) -> datetime:
        return self.time + timedelta(seconds=self.delay)

    def gone(self, now: datetime) -> bool:
        return self.left or self.real < now - GONE


@dataclass(slots=True)
class Reading:
    """Ce qu'on sait d'un trajet. `slots` : trains et instant de lecture de chaque créneau, par début."""

    slots: dict[datetime, tuple[datetime, list[Train]]] = field(default_factory=dict)
    read_at: datetime | None = None
    names: tuple[str, ...] = ()
    error: str | None = None
    failures: int = 0
    failed_at: datetime | None = None


def clean(value: Any, limit: int = MAX_TITLE) -> str:
    """Texte venu de l'extérieur : sans caractère de contrôle, borné."""
    if value is None or isinstance(value, bool | dict | list):
        return ""
    return _CONTROL.sub(" ", str(value)).strip()[:limit]


# --- réglages ---------------------------------------------------------------


def parse_section(raw: Any, where: str) -> Section:
    block = mapping(raw, where)
    known_keys(block, {"from", "to", "title", "start", "end", "days", "threshold", "watch_before"}, where)
    start, end = clean(block.get("from")), clean(block.get("to"))
    if not start or not end or fold(start) == fold(end):
        raise ConfigError(f"{where} : « from » et « to » attendent deux gares différentes")
    first, last = minutes(block.get("start", "00:00")), minutes(block.get("end", "23:59"))
    if first is None or last is None or first == last:
        raise ConfigError(f'{where} : « start » et « end » attendent deux heures différentes, comme "06:30"')
    days = block.get("days", list(DAYS))
    if not isinstance(days, list) or not days or any(day not in DAYS for day in days):
        raise ConfigError(f"{where} : « days » attend une liste parmi {', '.join(DAYS)}")
    threshold, before = number(block.get("threshold", 5)), number(block.get("watch_before", 60))
    if threshold is None or not 1 <= threshold <= 60:
        raise ConfigError(f"{where} : « threshold » va de 1 à 60 minutes")
    if before is None or not 0 <= before <= 240:
        raise ConfigError(f"{where} : « watch_before » va de 0 à 240 minutes")
    route = Route(start, end, first, last, tuple(sorted({DAYS.index(day) for day in days})), int(before))
    return Section(route, clean(block.get("title")) or f"{start} → {end}"[:MAX_TITLE], int(threshold))


# --- créneaux et rythme -----------------------------------------------------


def slots(route: Route, now: datetime, count: int = 2) -> list[Slot]:
    """Créneau en cours et suivants. La veille compte : un créneau de nuit ouvert hier peut courir encore."""
    found: list[Slot] = []
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0, fold=0)
    for offset in range(-1, 9):
        day = midnight + timedelta(days=offset)
        if day.weekday() not in route.days:
            continue
        start = day.replace(hour=route.first // 60, minute=route.first % 60)
        end = day.replace(hour=route.last // 60, minute=route.last % 60)
        if route.last < route.first:
            end += timedelta(days=1)
        if end >= now:
            found.append(Slot(start, end))
        if len(found) == count:
            break
    return found


def watching(route: Route, now: datetime) -> bool:
    before = timedelta(minutes=route.watch_before)
    return any(slot.start - before <= now <= slot.end for slot in slots(route, now, 1))


def due(route: Route, reading: Reading, now: datetime) -> bool:
    """Faut-il relire iRail maintenant ? 5 s de marge : l'appel vient d'une minuterie d'une minute."""
    live = watching(route, now)
    if reading.failed_at is not None:
        wait = min(IDLE_SECONDS, BACKOFF_SECONDS * 2 ** min(reading.failures - 1, 10))
        if live and not reading.error:
            wait = min(wait, BACKOFF_WATCHING)
        return (now - reading.failed_at).total_seconds() >= wait - 5
    if reading.read_at is None:
        return True
    if not live and now.hour in QUIET_HOURS:
        return False
    return (now - reading.read_at).total_seconds() >= (WATCH_SECONDS if live else IDLE_SECONDS) - 5


def may_force(reading: Reading, now: datetime) -> bool:
    last = max((at for at in (reading.read_at, reading.failed_at) if at), default=None)
    return last is None or (now - last).total_seconds() >= FORCE_SECONDS


def slots_to_read(route: Route, reading: Reading, now: datetime) -> list[Slot]:
    """Le créneau le plus proche à chaque lecture ; le suivant seulement quand ce qu'on en sait a vieilli."""
    wanted = []
    for rank, slot in enumerate(slots(route, now)):
        known = reading.slots.get(slot.start)
        limit = FAR_SLOT_SECONDS if slot.start - now > FAR else NEXT_SLOT_SECONDS
        if rank == 0 or known is None or (now - known[0]).total_seconds() >= limit:
            wanted.append(slot)
    return wanted


def query_from(slot: Slot, now: datetime) -> datetime:
    """Heure demandée à iRail. En plein créneau, un peu en arrière : un train en retard est encore prenable."""
    return max(slot.start, min(now - LOOKBACK, slot.end))


# --- réponse d'iRail --------------------------------------------------------


def _items(parent: dict[str, Any], plural: str, single: str) -> list[dict[str, Any]]:
    """iRail emballe ses listes, et rend l'objet nu quand il n'y en a qu'un."""
    box = parent.get(plural)
    items = box.get(single) if isinstance(box, dict) else None
    if isinstance(items, dict):
        items = [items]
    return [item for item in items or [] if isinstance(item, dict)] if isinstance(items, list) else []


def _int(value: Any, default: int = 0) -> int:
    parsed = number(value)
    return default if parsed is None else int(parsed)


def _train(raw: Any, slot: Slot, now: datetime) -> Train | None:
    departure = raw.get("departure") if isinstance(raw, dict) else None
    if not isinstance(departure, dict) or not 0 < (stamp := _int(departure.get("time"))) < 1e11:
        return None
    arrival = raw["arrival"] if isinstance(raw.get("arrival"), dict) else {}
    info = departure["vehicleinfo"] if isinstance(departure.get("vehicleinfo"), dict) else {}
    direction = departure["direction"] if isinstance(departure.get("direction"), dict) else {}
    occupancy = departure["occupancy"] if isinstance(departure.get("occupancy"), dict) else {}
    platform = clean(departure.get("platform"), 8)
    platform_info = departure["platforminfo"] if isinstance(departure.get("platforminfo"), dict) else {}
    alerts = []
    at = now.timestamp()
    for item in [*_items(raw, "alerts", "alert"), *_items(raw, "remarks", "remark")]:
        # Beaucoup d'alertes annoncent des travaux dans plusieurs semaines.
        if _int(item.get("startTime")) > at or 0 < _int(item.get("endTime")) < at:
            continue
        if text := clean(item.get("header") or item.get("description"), MAX_NOTE):
            alerts.append(text)
    vias = raw["vias"] if isinstance(raw.get("vias"), dict) else {}
    vehicle = clean(info.get("shortname") or str(departure.get("vehicle") or "").removeprefix("BE.NMBS."), 32)
    return Train(
        time=datetime.fromtimestamp(stamp, now.tzinfo),
        # Au-delà d'un jour, ce n'est plus un retard mais une donnée abîmée.
        delay=max(-3600, min(86400, _int(departure.get("delay")))),
        vehicle=vehicle,
        direction=clean(direction.get("name")),
        platform="" if platform == "?" else platform,
        platform_changed=str(platform_info.get("normal", "1")) != "1",
        canceled=str(departure.get("canceled")) == "1" or str(arrival.get("canceled")) == "1",
        left=str(departure.get("left")) == "1",
        transfers=max(0, _int(vias.get("number"))),
        duration=_int(raw.get("duration")),
        alerts=tuple(alerts),
        slot=slot.start,
        arrival=_arrival(arrival, now),
        occupancy=OCCUPANCY.get(str(occupancy.get("name")), ""),
    )


def _arrival(raw: dict[str, Any], now: datetime) -> datetime | None:
    if not 0 < (stamp := _int(raw.get("time"))) < 1e11:
        return None
    delay = max(-3600, min(86400, _int(raw.get("delay"))))
    return datetime.fromtimestamp(stamp + delay, now.tzinfo)


def parse_connections(data: Any, slot: Slot, now: datetime) -> tuple[list[Train], tuple[str, ...]]:
    """Trains d'une réponse, et noms des deux gares. ValueError si la réponse n'en est pas une."""
    if not isinstance(data, dict) or "connection" not in data:
        # « Aucun train » est une liste vide : sans liste, c'est une panne.
        raise ValueError("réponse incomplète d'iRail")
    raw = data["connection"]
    raw = [raw] if isinstance(raw, dict) else raw if isinstance(raw, list) else []
    trains = [train for item in raw if (train := _train(item, slot, now))]
    names: tuple[str, ...] = ()
    if raw and isinstance(raw[0], dict):
        ends = (raw[0].get("departure"), raw[0].get("arrival"))
        names = tuple(clean(end.get("station")) for end in ends if isinstance(end, dict) and end.get("station"))
    return trains, names


def merge(known: list[Train], page: list[Train], slot: Slot) -> list[Train]:
    """Ajoute une page, dans l'ordre des départs. Même train rendu deux fois : le trajet le plus court reste."""
    best = {(train.vehicle, train.time): train for train in known}
    for train in page:
        key = (train.vehicle, train.time)
        if slot.start <= train.time <= slot.end and (key not in best or train.duration < best[key].duration):
            best[key] = train
    return sorted(best.values(), key=lambda train: train.time)


def disturbances(data: Any) -> list[tuple[str, str]]:
    """Incidents en cours (titre, texte où chercher une gare) ; les travaux programmés sont écartés."""
    raw = data.get("disturbance") if isinstance(data, dict) else None
    raw = [raw] if isinstance(raw, dict) else raw if isinstance(raw, list) else []
    return [
        (clean(item.get("title"), MAX_NOTE), _plain(f"{item.get('title')} {item.get('description')}"))
        for item in raw
        if isinstance(item, dict) and item.get("type", "disturbance") == "disturbance"
    ]


def _plain(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", fold(value)).strip()


def about(route_names: tuple[str, ...], incidents: list[tuple[str, str]]) -> list[str]:
    """Incidents qui citent une des gares, en mot entier. « Ans » est ignoré : il se confondrait avec trop de mots."""
    names = [name for name in map(_plain, route_names) if len(name) >= 4]
    return [title for title, text in incidents if title and any(f" {name} " in f" {text} " for name in names)]


# --- section du tableau -----------------------------------------------------


def day_label(at: datetime, now: datetime) -> str:
    gap = (at.date() - now.date()).days
    return "" if gap == 0 else "Demain" if gap == 1 else at.strftime("%d/%m")


def when(at: datetime, now: datetime) -> str:
    return at.strftime("%H:%M") if at.date() == now.date() else at.strftime("le %d/%m à %H:%M")


def _stale(route: Route, reading: Reading, now: datetime) -> str | None:
    if reading.error:
        return reading.error
    if reading.read_at is None:
        return "Horaires pas encore lus"
    limit = STALE_WATCHING if watching(route, now) else STALE_IDLE
    if (now - reading.read_at).total_seconds() <= limit:
        return None
    return f"Horaires non relus depuis {when(reading.read_at, now)} : iRail injoignable ?"


def upcoming(section: Section, reading: Reading, now: datetime) -> list[Train]:
    """Trains d'un seul créneau, sans ceux déjà partis. Le premier peut être supprimé."""
    waiting = [
        train
        for slot in slots(section.route, now)
        for train in reading.slots.get(slot.start, (now, []))[1]
        if not train.gone(now)
    ]
    return [train for train in waiting if train.slot == waiting[0].slot]


def waiting_trains(section: Section, reading: Reading, now: datetime) -> list[Train]:
    return upcoming(section, reading, now)[:MAX_TRAINS]


def fallback(trains: list[Train], now: datetime) -> Train | None:
    """Premier train encore prenable après le prochain, le même jour."""
    return next((train for train in trains[1:] if not train.canceled and train.real >= now), None)


@dataclass(frozen=True, slots=True)
class Overview:
    """État d'un trajet : ses trains à venir et ce qui les perturbe."""

    trains: list[Train]
    fallback: Train | None
    late: int
    canceled: int
    worst: int  # minutes
    disturbed: bool
    alerts: tuple[str, ...]


def overview(section: Section, reading: Reading, incidents: list[tuple[str, str]], now: datetime) -> Overview:
    trains = upcoming(section, reading, now)
    delays = [late_minutes(train) for train in trains]
    canceled = sum(train.canceled for train in trains)
    worst = max(delays, default=0)
    first = trains[0] if trains else None
    names = reading.names or (section.route.start, section.route.end)
    alerts = [f"{train.vehicle} : {text}" for train in trains for text in train.alerts] + about(names, incidents)
    return Overview(
        trains=trains,
        fallback=fallback(trains, now),
        late=sum(delay > 0 for delay in delays),
        canceled=canceled,
        worst=worst,
        # Une perturbation du réseau se lit, mais ne dit pas que ce trajet est touché.
        disturbed=canceled > 0
        or worst >= section.threshold
        or (first is not None and (first.platform_changed or bool(first.alerts))),
        alerts=tuple(dict.fromkeys(alerts))[:MAX_ALERTS],
    )


def late_minutes(train: Train) -> int:
    return max(0, round(train.delay / 60))


def summary(train: Train) -> str:
    """Une ligne pour une notification : « IC 3706 · 06:37 · +6 min · voie 1 »."""
    late = late_minutes(train)
    parts = [train.vehicle, train.time.strftime("%H:%M")]
    if train.canceled:
        parts.append("SUPPRIMÉ")
    elif late:
        parts.append(f"+{late} min")
    if train.platform:
        parts.append(f"voie {train.platform}")
    return " · ".join(part for part in parts if part)


def fresh(section: Section, reading: Reading, now: datetime) -> bool:
    """Les horaires lus sont-ils assez récents pour s'y fier ?"""
    return _stale(section.route, reading, now) is None


def build_section(
    index: int, section: Section, reading: Reading, incidents: list[tuple[str, str]], now: datetime
) -> dict[str, Any]:
    """Section du tableau, telle que la TV la montre."""
    waiting = waiting_trains(section, reading, now)
    following = next((train for train in waiting if not train.canceled), None)
    names = reading.names or (section.route.start, section.route.end)
    notes: dict[str, str] = {}
    alerts = following.alerts if following else ()
    for note in (_stale(section.route, reading, now), *about(names, incidents), *alerts):
        if note:
            notes.setdefault(fold(note), note)
    rows = []
    for train in waiting:
        late = late_minutes(train)
        status = "canceled" if train.canceled else "delayed" if late >= section.threshold else "slight"
        rows.append(
            {
                "time": train.time.strftime("%H:%M"),
                "real": train.real.strftime("%H:%M"),
                "delay": late,
                "vehicle": train.vehicle,
                "direction": train.direction,
                "platform": train.platform,
                "platformChanged": train.platform_changed,
                "transfers": train.transfers,
                "status": status if late or train.canceled else "ontime",
                "next": train is following,
            }
        )
    return {
        "id": f"b{index}",
        "title": section.title,
        "day": day_label(waiting[0].time, now) if waiting else "",
        "updated": reading.read_at.strftime("%H:%M") if reading.read_at else "",
        "notes": list(notes.values())[:MAX_NOTES],
        "trains": rows,
    }


def succeeded(reading: Reading, now: datetime, found: dict[datetime, list[Train]], names: tuple[str, ...]) -> Reading:
    kept = {start: known for start, known in reading.slots.items() if start > now - timedelta(days=2)}
    kept.update({start: (now, trains) for start, trains in found.items()})
    return Reading(slots=kept, read_at=now, names=names or reading.names)


def failed(reading: Reading, now: datetime, error: str | None) -> Reading:
    """`error` : seulement pour une demande sans espoir (gare inconnue) ; une panne passagère se voit à l'âge."""
    return replace(reading, error=error, failures=reading.failures + 1, failed_at=now)
