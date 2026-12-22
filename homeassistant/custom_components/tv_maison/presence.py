"""Présence humaine : ce que la TV mesure, et le droit de l'éteindre. Aucune dépendance à Home Assistant.

Règle d'or : on n'éteint que ce que la maison a allumé, si personne n'y a touché. Le doute vaut non.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .layout import ConfigError, known_keys, mapping

# « jeedom » est la valeur du contrat : la maison a allumé l'écran.
WOKE_BY_HOME = "jeedom"
CAPABILITIES = ("keys", "foreground", "media", "wake", "sleep", "touch", "location")
SLEEP_RESULTS = ("done", "refused", "failed")
POWER_DOMAINS = ("remote", "media_player", "switch")

_PACKAGE = re.compile(r"[A-Za-z0-9_.]{1,200}")
_TIME = re.compile(r"(\d{1,2}):(\d{2})(?::\d{2})?")


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def parse_presence(body: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Champs lisibles d'un état, et champs ignorés. Un champ illisible ne fait jamais refuser l'état."""
    values: dict[str, Any] = {}
    ignored: list[str] = []
    for name in ("inUse", "playing", "dreaming", "humanTookOver"):
        if name in body:
            if body[name] is None or isinstance(body[name], bool):
                values[name] = body[name]
            else:
                ignored.append(name)
    if "idleSeconds" in body:
        idle = body["idleSeconds"]
        if isinstance(idle, float) and idle.is_integer():
            idle = int(idle)
        if idle is None or (_is_int(idle) and idle >= 0):
            values["idleSeconds"] = idle
        else:
            ignored.append("idleSeconds")
    if "foreground" in body:
        package = body["foreground"]
        if package is None or (isinstance(package, str) and _PACKAGE.fullmatch(package)):
            values["foreground"] = package
        else:
            ignored.append("foreground")
    if "wokeBy" in body:
        known = body["wokeBy"] in (WOKE_BY_HOME, "human", None)
        # Valeur inconnue : « inconnu », jamais « la maison ».
        values["wokeBy"] = body["wokeBy"] if known else None
        if not known:
            ignored.append("wokeBy")
    if body.get("capabilities") is not None:
        if isinstance(body["capabilities"], dict):
            values["capabilities"] = {name: body["capabilities"].get(name) is True for name in CAPABILITIES}
        else:
            ignored.append("capabilities")
    if (last := body.get("lastSleep")) is not None:
        if isinstance(last, dict) and _is_int(last.get("id")) and last.get("result") in SLEEP_RESULTS:
            values["lastSleep"] = {"id": last["id"], "result": last["result"]}
        else:
            ignored.append("lastSleep")
    return values, ignored


def capable(presence: dict[str, Any], name: str) -> bool:
    return presence.get("capabilities", {}).get(name) is True


def golden_rule(presence: dict[str, Any], question_pending: bool) -> bool:
    return presence.get("wokeBy") == WOKE_BY_HOME and presence.get("humanTookOver") is False and not question_pending


def sleep_route(presence: dict[str, Any], online: bool, has_power: bool, force: bool, question_pending: bool) -> str:
    """Par où mettre en veille : « app », « power » (appareil associé) ou « none ».

    La TV applique elle-même la règle d'or. L'appareil associé ne la connaît pas : il faut donc une TV en ligne, qui
    aurait signalé une reprise en main, et dont les touches sont observées.
    """
    if online and capable(presence, "sleep"):
        return "app"
    if has_power and (force or (online and capable(presence, "keys") and golden_rule(presence, question_pending))):
        return "power"
    return "none"


def minutes(value: Any) -> int | None:
    """« HH:MM » en minutes depuis minuit. YAML lit parfois 22:30 comme un nombre en base 60."""
    if _is_int(value):
        return value if 0 <= value < 1440 else None
    match = _TIME.fullmatch(value.strip()) if isinstance(value, str) else None
    if match is None or int(match[1]) > 23 or int(match[2]) > 59:
        return None
    return int(match[1]) * 60 + int(match[2])


@dataclass(frozen=True, slots=True)
class PresenceConfig:
    power: str | None = None
    wake_if: str | None = None
    quiet: tuple[int, int] | None = None

    def is_quiet(self, minute: int) -> bool:
        if self.quiet is None:
            return False
        start, end = self.quiet
        return start <= minute < end if start < end else minute >= start or minute < end


def parse_presence_config(raw: Any) -> PresenceConfig:
    """Bloc `presence` du fichier d'une TV ; tout y est facultatif."""
    if raw is None:
        return PresenceConfig()
    block = mapping(raw, "presence")
    known_keys(block, {"power", "wake_if", "quiet"}, "presence")
    power = block.get("power")
    if power is not None and not re.fullmatch(rf"({'|'.join(POWER_DOMAINS)})\.[a-z0-9_]+", str(power)):
        raise ConfigError(f"presence : « power » attend une entité {', '.join(POWER_DOMAINS)}")
    quiet = None
    if block.get("quiet") is not None:
        hours = mapping(block["quiet"], "presence quiet")
        known_keys(hours, {"from", "to"}, "presence quiet")
        start, end = minutes(hours.get("from")), minutes(hours.get("to"))
        if start is None or end is None or start == end:
            raise ConfigError('presence : « quiet » attend from et to, différents, comme "22:30"')
        quiet = (start, end)
    wake_if = block.get("wake_if")
    return PresenceConfig(power, None if wake_if is None else str(wake_if), quiet)
