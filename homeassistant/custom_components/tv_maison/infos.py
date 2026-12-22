"""Infos de la maison : validité, remplacement et façon de les montrer. Aucune dépendance à Home Assistant."""

from __future__ import annotations

import hashlib
import re
from typing import Any

from .layout import fold
from .orders import OrderError

PRIORITIES = ("info", "important", "urgent")
ICONS = {"urgent": "mdi:alert", "important": "mdi:bell-ring", "info": "mdi:information-outline"}
NOTIFY_SECONDS = {"urgent": 60, "important": 30, "info": 15}

DEFAULT_VALIDITY = 600
MAX_VALIDITY = 86400
MIN_SHOW = 30
FALLBACK_SECONDS = 15
MAX_INFOS = 20

_SAME = ("title", "message", "priority", "page")


def clean_key(raw: Any) -> str:
    """« Poubelles PMC ! » donne « poubelles-pmc » ; un texte sans lettre latine, une empreinte stable."""
    text = str(raw or "").strip()
    key = re.sub(r"[^a-z0-9_]+", "-", fold(text)).strip("-")[:40].strip("-")
    return key or (f"k{hashlib.sha1(text.encode(), usedforsecurity=False).hexdigest()[:8]}" if text else "")


def tag(key: str) -> str:
    return f"info-{key}"


def make_info(
    title: str, message: str, key: str | None, priority: str, page: str | None, until: float, now: float
) -> dict[str, Any]:
    title, message = title.strip()[:120], message.strip()[:500]
    if not title and not message:
        raise OrderError("Info vide : un titre ou un message est attendu")
    return {
        "key": clean_key(key or title or message),
        "title": title,
        "message": message,
        "priority": priority,
        "page": page,
        "until": min(until, now + MAX_VALIDITY),
    }


class Infos:
    """Infos actives d'une TV, par clé, dans l'ordre d'arrivée."""

    def __init__(self, stored: Any = None) -> None:
        self.items: dict[str, dict[str, Any]] = {}
        for key, info in stored.items() if isinstance(stored, dict) else ():
            if isinstance(info, dict) and {"key", "until", "shown", *_SAME} <= info.keys():
                self.items[key] = info

    def put(self, info: dict[str, Any]) -> tuple[bool, dict[str, Any] | None]:
        """Ajoute ou remplace. Rend (à montrer ?, info remplacée). Identique et déjà montrée : seulement prolongée."""
        old = self.items.get(info["key"])
        if old and all(old[name] == info[name] for name in _SAME):
            old["until"] = info["until"]
            return not old["shown"], None
        self.items.pop(info["key"], None)
        self.items[info["key"]] = {**info, "shown": False}
        while len(self.items) > MAX_INFOS:
            del self.items[next(iter(self.items))]
        return True, old

    def expire(self, now: float) -> list[dict[str, Any]]:
        gone = [info for info in self.items.values() if info["until"] <= now]
        for info in gone:
            del self.items[info["key"]]
        return gone

    def waiting(self) -> list[dict[str, Any]]:
        return [info for info in self.items.values() if not info["shown"]]


def plan(
    priority: str, *, screen_on: bool | None, app_wake: bool, has_power: bool, allowed: bool, quiet: bool
) -> str | None:
    """Comment montrer une info : « show », « app » ou « power » (allumer d'abord), None (attendre).

    `screen_on` vaut None pour une TV en ligne dont l'écran n'est pas encore connu : on attend qu'elle le dise.
    """
    if screen_on:
        return "show"
    may_wake = priority == "urgent" or (priority == "important" and allowed and not quiet)
    if screen_on is None or not may_wake:
        return None
    if app_wake:
        return "app"
    return "power" if has_power else None


def info_order(info: dict[str, Any], page_id: str | None, wake: bool, now: float) -> dict[str, Any]:
    """Avec une page, la TV choisit : plein écran si elle est libre, message discret si quelqu'un la regarde."""
    order: dict[str, Any]
    if page_id is not None:
        order = {
            "type": "show",
            "page": page_id,
            "duration": max(MIN_SHOW, round(info["until"] - now)),
            "mode": "auto",
            "fallback": {
                "title": info["title"],
                "message": info["message"],
                "icon": ICONS[info["priority"]],
                "duration": FALLBACK_SECONDS,
            },
        }
    else:
        order = {
            "type": "notify",
            "title": info["title"],
            "message": info["message"],
            "icon": ICONS[info["priority"]],
            "duration": NOTIFY_SECONDS[info["priority"]],
            "tag": tag(info["key"]),
        }
    if wake:
        order["wake"] = True
    return order
