"""Adaptateur : traduit les entités de Home Assistant en lectures de tuiles, et les actions en appels."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import async_rounded_state
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State, split_entity_id

from .layout import Reading, Ref, Tile, fill, number, sensitive, text

COVER_SET_POSITION = 4
MISSING = (STATE_UNAVAILABLE, STATE_UNKNOWN)

HVAC_LABELS = {
    "off": "Arrêt",
    "auto": "Auto",
    "heat_cool": "Chaud et froid",
    "heat": "Chauffage",
    "cool": "Froid",
    "dry": "Déshumidification",
    "fan_only": "Ventilation",
}
INFO_LABELS = {
    "binary_sensor": {"on": "Oui", "off": "Non"},
    "input_boolean": {"on": "Oui", "off": "Non"},
    "switch": {"on": "Allumé", "off": "Éteint"},
    "light": {"on": "Allumé", "off": "Éteint"},
    "lock": {
        "locked": "Verrouillé",
        "unlocked": "Déverrouillé",
        "locking": "Verrouillage",
        "unlocking": "Déverrouillage",
        "jammed": "Bloqué",
        "open": "Ouvert",
    },
    "cover": {"open": "Ouvert", "closed": "Fermé", "opening": "Ouverture", "closing": "Fermeture"},
    "climate": HVAC_LABELS,
    "alarm_control_panel": {
        "disarmed": "Désarmée",
        "armed_home": "Armée (présent)",
        "armed_away": "Armée",
        "armed_night": "Mode nuit",
        "arming": "Armement",
        "pending": "En attente",
        "triggered": "Déclenchée",
    },
}

# Attribut de réglage d'un climatiseur : liste des choix, action et paramètre.
CLIMATE_SELECT = {
    "hvac_mode": ("hvac_modes", "climate.set_hvac_mode"),
    "fan_mode": ("fan_modes", "climate.set_fan_mode"),
    "swing_mode": ("swing_modes", "climate.set_swing_mode"),
    "swing_horizontal_mode": ("swing_horizontal_modes", "climate.set_swing_horizontal_mode"),
    "preset_mode": ("preset_modes", "climate.set_preset_mode"),
}
# Curseur par domaine : attribut lu, action, donnée envoyée.
SLIDERS: dict[str, tuple[str | None, str, dict[str, Any]]] = {
    "climate": ("temperature", "climate.set_temperature", {"temperature": "$value"}),
    "number": (None, "number.set_value", {"value": "$value"}),
    "input_number": (None, "input_number.set_value", {"value": "$value"}),
    "light": ("brightness", "light.turn_on", {"brightness_pct": "$value"}),
    "fan": ("percentage", "fan.set_percentage", {"percentage": "$value"}),
    "cover": ("current_position", "cover.set_cover_position", {"position": "$value"}),
}
PRESS = {
    "button": "button.press",
    "input_button": "input_button.press",
    "script": "script.turn_on",
    "scene": "scene.turn_on",
    "automation": "automation.trigger",
}
SWITCHABLE = frozenset(
    [
        "light",
        "switch",
        "fan",
        "input_boolean",
        "automation",
        "climate",
        "media_player",
        "humidifier",
        "siren",
        "remote",
    ]
)


def _call(action: str, entity: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"action": action, "target": {"entity_id": entity}, "data": data or {}}


def default_actions(tile: Tile, attributes: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Actions déduites de l'entité d'une tuile, sans rien à écrire dans le cas courant."""
    entity = tile.entity
    if entity is None:
        return {}
    domain = split_entity_id(entity)[0]
    if tile.type == "switch":
        if domain == "lock":
            return {"on": _call("lock.lock", entity), "off": _call("lock.unlock", entity)}
        if domain == "cover":
            return {"on": _call("cover.open_cover", entity), "off": _call("cover.close_cover", entity)}
        if domain in SWITCHABLE:
            return {"on": _call(f"{domain}.turn_on", entity), "off": _call(f"{domain}.turn_off", entity)}
    elif tile.type == "shutter" and domain == "cover":
        actions = {
            "up": _call("cover.open_cover", entity),
            "down": _call("cover.close_cover", entity),
            "stop": _call("cover.stop_cover", entity),
        }
        if int(attributes.get("supported_features") or 0) & COVER_SET_POSITION:
            actions["set"] = _call("cover.set_cover_position", entity, {"position": "$value"})
        return actions
    elif tile.type == "slider" and domain in SLIDERS:
        _, action, data = SLIDERS[domain]
        return {"set": _call(action, entity, data)}
    elif tile.type == "select":
        if domain in ("select", "input_select"):
            return {"set": _call(f"{domain}.select_option", entity, {"option": "$value"})}
        if domain == "climate" and (attribute := _climate_attribute(tile)) in CLIMATE_SELECT:
            return {"set": _call(CLIMATE_SELECT[attribute][1], entity, {attribute: "$value"})}
    elif tile.type in ("button", "scene") and domain in PRESS:
        return {"press" if tile.type == "button" else "run": _call(PRESS[domain], entity)}
    return {}


def _climate_attribute(tile: Tile) -> str:
    return (tile.state.attribute if tile.state else None) or "hvac_mode"


class Entities:
    """Lit les entités d'une TV. Garde leurs derniers attributs connus quand elles sont indisponibles."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._known: dict[str, dict[str, Any]] = {}

    def watched(self, tile: Tile) -> set[str]:
        """Entités dont un changement peut modifier la tuile."""
        found = {tile.entity} if tile.entity else set()
        if tile.state:
            found.add(tile.state.entity)
        return found

    def confirm(self, tile: Tile) -> bool:
        device_class = self._attributes(tile.entity).get("device_class") if tile.entity else None
        return tile.confirm or sensitive(tile, device_class)

    def calls(self, tile: Tile) -> dict[str, dict[str, Any]]:
        return {**default_actions(tile, self._attributes(tile.entity)), **tile.actions}

    async def execute(self, tile: Tile, role: str, value: Any) -> None:
        call = self.calls(tile)[role]
        domain, service = call["action"].split(".", 1)
        await self._hass.services.async_call(
            domain,
            service,
            fill(call["data"], value),
            target=call["target"] or None,
            blocking=True,
        )

    def read(self, tile: Tile) -> Reading:
        attributes = self._attributes(tile.entity)
        low = high = step = None
        if tile.type == "slider" and tile.entity:
            domain = split_entity_id(tile.entity)[0]
            names = ("min_temp", "max_temp", "target_temp_step") if domain == "climate" else ("min", "max", "step")
            low, high, step = (number(attributes.get(name)) for name in names)
            if domain == "climate" and step is None:
                step = 0.5
        value, unit = self._value(tile)
        return Reading(
            value=value,
            unit=unit,
            min=low,
            max=high,
            step=step,
            choices=self._choices(tile, attributes),
            roles=frozenset(self.calls(tile)),
        )

    def _attributes(self, entity: str | None) -> dict[str, Any]:
        if entity is None:
            return {}
        state = self._hass.states.get(entity)
        if state is not None and state.state != STATE_UNAVAILABLE:
            self._known[entity] = dict(state.attributes)
        return self._known.get(entity) or (dict(state.attributes) if state else {})

    def _choices(self, tile: Tile, attributes: dict[str, Any]) -> tuple[tuple[str, str], ...]:
        if tile.type != "select":
            return ()
        if tile.choices:
            return tile.choices
        if tile.entity is None:
            return ()
        labels: dict[str, str] = {}
        source = "options"
        if split_entity_id(tile.entity)[0] == "climate":
            attribute = _climate_attribute(tile)
            source = CLIMATE_SELECT.get(attribute, ("", ""))[0]
            labels = HVAC_LABELS if attribute == "hvac_mode" else {}
        found = [str(getattr(option, "value", option)) for option in attributes.get(source) or []]
        return tuple((option, tile.labels.get(option) or labels.get(option) or option) for option in found[:50])

    def _value(self, tile: Tile) -> tuple[str | None, str]:
        """Valeur brute et unité, dans la forme attendue par le type de tuile."""
        ref = tile.state
        if ref is None:
            # Un bouton ou une scène ne montre un état que s'il est demandé.
            if tile.entity is None or tile.type in ("button", "scene"):
                return None, ""
            ref = Ref(tile.entity)
        state = self._hass.states.get(ref.entity)
        if state is None or state.state == STATE_UNAVAILABLE:
            return None, self._unit(tile, ref, state)
        unit = self._unit(tile, ref, state)
        domain = state.domain

        if ref.attribute is not None and not (domain == "climate" and ref.attribute == "hvac_mode"):
            return self._labelled(tile, text(state.attributes.get(ref.attribute))), unit
        if tile.type == "slider" and domain in SLIDERS and SLIDERS[domain][0]:
            raw = state.attributes.get(SLIDERS[domain][0])
            if domain == "light":
                raw = 0 if state.state == "off" else (None if raw is None else round(raw * 100 / 255))
            return text(number(raw)), unit
        if domain == "cover" and tile.type == "shutter":
            position = number(state.attributes.get("current_position"))
            if position is not None:
                return text(position), "%"
        if state.state == STATE_UNKNOWN:
            return None, unit
        if tile.type in ("switch", "shutter"):
            return self._switch(state), unit
        if tile.type == "slider":
            return text(number(state.state)), unit
        if domain == "sensor":
            return self._labelled(tile, async_rounded_state(self._hass, ref.entity, state)), unit
        if tile.type in ("info", "button"):
            return self._labelled(tile, INFO_LABELS.get(domain, {}).get(state.state, state.state), state.state), unit
        return state.state, unit

    @staticmethod
    def _switch(state: State) -> str:
        if (parsed := number(state.state)) is not None:
            return "1" if parsed > 0 else "0"
        if state.domain in ("climate", "media_player"):
            return "0" if state.state in ("off", "standby") else "1"
        return "1" if state.state in ("on", "open", "opening", "locked", "home", "active") else "0"

    @staticmethod
    def _labelled(tile: Tile, value: str | None, raw: str | None = None) -> str | None:
        if tile.type not in ("info", "button"):
            return value
        return tile.labels.get(raw if raw is not None else value or "", value)

    def _unit(self, tile: Tile, ref: Ref, state: State | None) -> str:
        domain = split_entity_id(ref.entity)[0]
        if domain == "climate":
            temperature = ref.attribute in ("temperature", "current_temperature") or tile.type == "slider"
            return self._hass.config.units.temperature_unit if temperature else ""
        if ref.attribute is None and tile.type == "slider" and domain in ("light", "fan", "cover"):
            return "%"
        if state is None or ref.attribute is not None:
            return ""
        return str(state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) or "")
