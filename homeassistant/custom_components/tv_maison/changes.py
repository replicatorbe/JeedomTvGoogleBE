"""Curseur et suivi des valeurs servies à une TV. Aucune dépendance à Home Assistant."""

from __future__ import annotations

import time
from collections.abc import Callable


class Clock:
    """Curseur du contrat : un instant, strictement croissant à chaque changement."""

    def __init__(self, now: Callable[[], float] = time.time) -> None:
        self._now = now
        self.last = round(now(), 6)

    def tick(self) -> float:
        self.last = round(max(self._now(), self.last + 0.000002), 6)
        return self.last


class Tracker:
    """Dernière valeur de chaque élément (tuile ou bandeau) et instant de son changement."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._items: dict[str, tuple[str | None, float]] = {}

    def reset(self, values: dict[str, str | None]) -> None:
        """Nouvelle configuration : tout est à renvoyer à une TV dont le curseur est plus ancien."""
        at = self._clock.tick()
        self._items = {item: (value, at) for item, value in values.items()}

    def update(self, item: str, value: str | None) -> bool:
        if item in self._items and self._items[item][0] == value:
            return False
        self._items[item] = (value, self._clock.tick())
        return True

    def since(self, cursor: float) -> list[dict[str, str | None]]:
        """Changements postérieurs au curseur, dans l'ordre, une seule valeur par élément."""
        changed = [(at, item, value) for item, (value, at) in self._items.items() if at > cursor]
        changed.sort(key=lambda entry: entry[0])
        return [{"tile": item, "value": value} for _, item, value in changed]


def parse_since(raw: str | None) -> float | None:
    """Curseur reçu : None s'il est absent ou nul. Lève ValueError s'il est mal formé."""
    if raw is None or raw == "":
        return None
    value = float(raw)
    if not 0 <= value < 1e15:
        raise ValueError(raw)
    return round(value, 6) or None
