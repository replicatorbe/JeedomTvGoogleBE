"""Ordres vers une TV : numérotation, file, notifications et images jointes. Aucune dépendance à Home Assistant."""

from __future__ import annotations

import re
import secrets
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

ORDER_TTL = 60
CORNERS = ("top_end", "top_start", "bottom_end", "bottom_start")
NOTIFY_MIN, NOTIFY_MAX = 3, 120
MAX_TAG = 64

IMAGE_MAX_BYTES = 5 * 1024 * 1024
IMAGE_LIFETIME = 300
IMAGES_PER_TV = 20

_MDI = re.compile(r"(?:mdi:)?([a-z0-9]+(?:-[a-z0-9]+)*)")
_COLOR = re.compile(r"#(?:[0-9A-F]{6}|[0-9A-F]{8})")
_SHORT_COLOR = re.compile(r"#([0-9A-F])([0-9A-F])([0-9A-F])")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")


def wall_clock() -> float:
    """Lue à chaque appel, et non liée à l'import : les tests peuvent figer l'heure."""
    return time.time()


class OrderError(ValueError):
    """Ordre impossible ; message affichable."""


def mdi_icon(value: Any) -> str:
    """« mdi:nom » ou « nom » donne « mdi:nom » ; tout le reste donne une chaîne vide."""
    match = _MDI.fullmatch(value.strip().lower()) if isinstance(value, str) else None
    return f"mdi:{match[1]}" if match and len(match[1]) <= 64 else ""


def color(value: Any, default: str = "") -> str:
    """#RGB, #RRGGBB ou #AARRGGBB, en majuscules sur 6 ou 8 chiffres."""
    text = value.strip().upper() if isinstance(value, str) else ""
    if short := _SHORT_COLOR.fullmatch(text):
        return "#" + "".join(digit * 2 for digit in short.groups())
    return text if _COLOR.fullmatch(text) else default


def clean_id(value: Any) -> str:
    """Identifiant de notification ou d'indicateur : 1 à 64 caractères imprimables."""
    text = "" if value is None or isinstance(value, bool) else str(value).strip()
    return text if 0 < len(text) <= MAX_TAG and not _CONTROL.search(text) else ""


def notify_order(data: dict[str, Any], image: str | None, video: str | None) -> dict[str, Any]:
    """Ordre `notify` du contrat ; seuls les champs renseignés sont envoyés."""
    order: dict[str, Any] = {
        "type": "notify",
        "title": str(data.get("title") or "").strip(),
        "message": str(data.get("message") or "").strip(),
    }
    if tag := clean_id(data.get("tag")):
        order["tag"] = tag
    if data.get("duration") is not None:
        order["duration"] = round(max(NOTIFY_MIN, min(NOTIFY_MAX, float(data["duration"]))))
    if data.get("corner") in CORNERS:
        order["corner"] = data["corner"]
    if icon := mdi_icon(data.get("icon")):
        order["icon"] = icon
        if icon_color := color(data.get("icon_color")):
            order["iconColor"] = icon_color
    order.update({key: value for key, value in (("image", image), ("video", video)) if value})
    return order


class OrderQueue:
    """File d'une TV. Un ordre part une seule fois, et jamais après son échéance."""

    def __init__(self, now: Callable[[], float] = wall_clock) -> None:
        self._now = now
        self._last_id = 0
        self._waiting: list[tuple[float, float | None, dict[str, Any]]] = []
        self._lost: deque[int] = deque(maxlen=100)

    def push(self, order: dict[str, Any], until: float | None = None) -> dict[str, Any]:
        """`until` : fin d'une question, au-delà de laquelle elle n'a plus de sens."""
        now = self._now()
        # L'heure en millisecondes : la TV ignore un numéro déjà vu, même après un redémarrage du serveur.
        self._last_id = max(self._last_id + 1, int(now * 1000))
        numbered = {**order, "id": self._last_id}
        self._waiting.append((min(now + ORDER_TTL, until or now + ORDER_TTL), until, numbered))
        return numbered

    def __bool__(self) -> bool:
        now = self._now()
        self._lost.extend(order["id"] for limit, _, order in self._waiting if limit <= now)
        self._waiting = [entry for entry in self._waiting if entry[0] > now]
        return bool(self._waiting)

    def lost(self, order_id: int) -> bool:
        """L'ordre a été abandonné : la TV n'est pas venue le chercher à temps."""
        bool(self)  # abandonne les ordres échus
        return order_id in self._lost

    def take(self) -> list[dict[str, Any]]:
        if not self:
            return []
        now = self._now()
        taken, self._waiting = self._waiting, []
        # Une question livrée en retard ne laisse que le temps qui reste.
        return [{**order, "timeout": max(1, int(until - now))} if until else order for _, until, order in taken]


@dataclass(frozen=True, slots=True)
class Picture:
    mime: str
    content: bytes


def picture(content: bytes) -> Picture:
    """Vérifie taille et format d'après le contenu, jamais d'après le nom ou l'en-tête."""
    if len(content) > IMAGE_MAX_BYTES:
        raise OrderError("image de plus de 5 Mo")
    if content.startswith(b"\xff\xd8\xff"):
        return Picture("image/jpeg", content)
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return Picture("image/png", content)
    raise OrderError("ni JPEG ni PNG")


class Pictures:
    """Images d'une TV, en mémoire, jusqu'à leur échéance."""

    def __init__(self, now: Callable[[], float] = wall_clock) -> None:
        self._now = now
        self._items: dict[str, tuple[float, Picture]] = {}

    def add(self, item: Picture, lifetime: float = 0) -> str:
        self._purge()
        while len(self._items) >= IMAGES_PER_TV:
            del self._items[next(iter(self._items))]
        key = secrets.token_hex(16)
        self._items[key] = (self._now() + max(IMAGE_LIFETIME, lifetime), item)
        return key

    def get(self, key: str) -> Picture | None:
        self._purge()
        found = self._items.get(key)
        return found[1] if found else None

    def _purge(self) -> None:
        now = self._now()
        self._items = {key: entry for key, entry in self._items.items() if entry[0] > now}
