"""Bande météo du tableau, d'après les prévisions de Home Assistant. Aucune dépendance à Home Assistant."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from .layout import fold, number
from .trains import clean, when

MAX_TEXT = 120
COLUMNS = 6
# Le soir, trop peu d'heures restent : on déborde sur la nuit et le lendemain.
MIN_HOURS = 6
MAX_HOURS = 16
STALE = timedelta(hours=1)

CONDITIONS = {
    "clear-night": ("mdi:weather-night", "Nuit claire"),
    "cloudy": ("mdi:weather-cloudy", "Couvert"),
    "exceptional": ("mdi:alert-circle-outline", "Temps exceptionnel"),
    "fog": ("mdi:weather-fog", "Brouillard"),
    "hail": ("mdi:weather-hail", "Grêle"),
    "lightning": ("mdi:weather-lightning", "Orage"),
    "lightning-rainy": ("mdi:weather-lightning-rainy", "Orage et pluie"),
    "partlycloudy": ("mdi:weather-partly-cloudy", "Éclaircies"),
    "pouring": ("mdi:weather-pouring", "Forte pluie"),
    "rainy": ("mdi:weather-rainy", "Pluie"),
    "snowy": ("mdi:weather-snowy", "Neige"),
    "snowy-rainy": ("mdi:weather-snowy-rainy", "Pluie et neige"),
    "sunny": ("mdi:weather-sunny", "Ensoleillé"),
    "windy": ("mdi:weather-windy", "Venteux"),
    "windy-variant": ("mdi:weather-windy-variant", "Vent et nuages"),
}
LEVELS = {1: "jaune", 2: "orange", 3: "rouge"}
# Phrases de l'IRM quand il n'y a rien à dire.
DRY = {
    fold(text)
    for text in (
        "Pas de pluie prévue prochainement",
        "Geen regen voorzien op korte termijn",
        "No rain forecasted shortly",
        "Kein Regen erwartet in naher Zukunft",
    )
}


def degrees(value: Any) -> int | None:
    parsed = number(value)
    return None if parsed is None or not -60 <= parsed <= 60 else round(parsed)


def _at(value: Any, now: datetime) -> datetime | None:
    """Instant d'une prévision ou d'une vigilance, dans le fuseau de la maison."""
    try:
        found = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return found.replace(tzinfo=now.tzinfo) if found.tzinfo is None else found.astimezone(now.tzinfo)


def columns(hourly: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    """Le reste de la journée en 6 colonnes au plus. Le risque de pluie est le pire de chaque colonne."""
    coming = [(at, hour) for hour in hourly if (at := _at(hour.get("datetime"), now)) and at + timedelta(hours=1) > now]
    today = [entry for entry in coming if entry[0].date() == now.date()]
    picked = (today if len(today) >= MIN_HOURS else coming)[:MAX_HOURS]
    step = max(1, -(-len(picked) // COLUMNS))
    result = []
    for start in range(0, len(picked), step):
        at, hour = picked[start]
        risks = [number(entry.get("precipitation_probability")) for _, entry in picked[start : start + step]]
        known = [risk for risk in risks if risk is not None]
        result.append(
            {
                "h": at.strftime("%H"),
                "icon": CONDITIONS.get(hour.get("condition") or "", ("", ""))[0],
                "temp": degrees(hour.get("temperature")),
                "rain": max(0, min(100, round(max(known)))) if known else None,
            }
        )
    return result


def extremes(daily: list[dict[str, Any]], hourly: list[dict[str, Any]], now: datetime) -> tuple[int | None, int | None]:
    """Minimum et maximum du jour. Le soir, l'IRM ne donne plus le maximum : les heures restantes le complètent."""
    day = next((d for d in daily if (at := _at(d.get("datetime"), now)) and at.date() == now.date()), {})
    rest = [
        temp
        for hour in hourly
        if (at := _at(hour.get("datetime"), now))
        and at.date() == now.date()
        and at + timedelta(hours=1) > now
        and (temp := degrees(hour.get("temperature"))) is not None
    ]
    low, high = degrees(day.get("templow")), degrees(day.get("temperature"))
    return (
        low if low is not None else min(rest, default=None),
        high if high is not None else max(rest, default=None),
    )


def warning(items: Any, now: datetime) -> tuple[str, int]:
    """Vigilance en cours la plus grave, et son niveau (0 à 3)."""
    active = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        start, end = _at(item.get("starts_at"), now), _at(item.get("ends_at"), now)
        if start and end and start <= now < end and (level := number(item.get("level"))) and level > 0:
            active.append((min(3, int(level)), clean(item.get("friendly_name"), 64)))
    if not active:
        return "", 0
    level, name = max(active, key=lambda entry: entry[0])
    return clean(f"Vigilance {LEVELS[level]}" + (f" — {name}" if name else ""), MAX_TEXT), level


def build_weather(
    city: str,
    condition: str,
    temperature: Any,
    hourly: list[dict[str, Any]],
    daily: list[dict[str, Any]],
    rain: Any,
    warnings: Any,
    read_at: datetime,
    now: datetime,
) -> dict[str, Any]:
    icon, label = CONDITIONS.get(condition, ("", ""))
    low, high = extremes(daily, hourly, now)
    stale = now - read_at > STALE
    text = "" if stale else clean(rain, MAX_TEXT)
    alert, level = warning(warnings, now)
    return {
        "city": clean(city),
        "temp": degrees(temperature),
        "icon": icon,
        "condition": label,
        "tmin": low,
        "tmax": high,
        "rain": "" if fold(text).rstrip(".") in DRY else text,
        "warning": alert,
        "warningLevel": level,
        "updated": read_at.strftime("%H:%M"),
        "note": f"Météo non relue depuis {when(read_at, now)}" if stale else "",
        "hours": columns(hourly, now),
    }
