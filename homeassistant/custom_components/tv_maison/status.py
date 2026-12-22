"""Barre d'état : réglages, indicateurs et indicateurs temporaires. Aucune dépendance à Home Assistant."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .layout import ConfigError, known_keys, limited_list, mapping, number, yaml_text
from .orders import clean_id, color, mdi_icon

BAR_CORNERS = ("bottom_start", "bottom_end", "top_start", "top_end")
SHAPES = ("circle", "rounded", "rectangular")
MAX_INDICATORS = 30
MAX_TEMPORARY = 20
MAX_TEXT = 40
DEFAULT_ICON = "mdi:information-outline"

# Nom dans le fichier → nom du contrat et valeur par défaut (#00000000 : transparent).
COLORS = {
    "icon_color": ("iconColor", "#FFFFFF"),
    "text_color": ("textColor", "#FFFFFF"),
    "border_color": ("borderColor", "#00000000"),
    "background_color": ("backgroundColor", "#00000000"),
}
# Champs qui acceptent un modèle.
DYNAMIC = ("visible", "text", "icon", *COLORS)

_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")


@dataclass(frozen=True, slots=True)
class Indicator:
    id: str
    shape: str
    fields: dict[str, str]


@dataclass(frozen=True, slots=True)
class Bar:
    corner: str = "bottom_start"
    clock: bool = True
    opacity: int = 85
    indicators: tuple[Indicator, ...] = field(default=())


def is_template(value: str) -> bool:
    return "{{" in value or "{%" in value


def parse_status(raw: Any) -> Bar | None:
    """Bloc `status` du fichier d'une TV ; absent : pas de barre."""
    if raw is None:
        return None
    block = mapping(raw, "status")
    known_keys(block, {"corner", "clock", "opacity", "indicators"}, "status")
    corner = block.get("corner", "bottom_start")
    if corner not in BAR_CORNERS:
        raise ConfigError(f"status : coin « {corner} » inconnu")
    clock = block.get("clock", True)
    if not isinstance(clock, bool):
        raise ConfigError("status : « clock » vaut true ou false")
    opacity = number(block.get("opacity", 85))
    if opacity is None or not 0 <= opacity <= 100:
        raise ConfigError("status : « opacity » va de 0 à 100")
    indicators: dict[str, Indicator] = {}
    for rank, item in enumerate(limited_list(block.get("indicators"), "status indicators", MAX_INDICATORS), 1):
        where = f"Indicateur {rank}"
        entry = mapping(item, where)
        known_keys(entry, {"id", "shape", *DYNAMIC}, where)
        key = clean_id(entry.get("id"))
        if not key or key in indicators:
            raise ConfigError(f"{where} : « id » absent, trop long ou déjà utilisé")
        shape = entry.get("shape", "circle")
        if shape not in SHAPES:
            raise ConfigError(f"{where} : forme « {shape} » inconnue")
        fields = {name: yaml_text(entry[name]) for name in DYNAMIC if entry.get(name) is not None}
        # Une faute dans une valeur fixe se voit ici ; celle d'un modèle seulement à l'affichage.
        if "icon" in fields and not is_template(fields["icon"]) and not mdi_icon(fields["icon"]):
            raise ConfigError(f"{where} : icône « {fields['icon']} » invalide")
        for name in COLORS:
            if name in fields and not is_template(fields[name]) and not color(fields[name]):
                raise ConfigError(f"{where} : couleur « {fields[name]} » invalide (#RRGGBB, entre guillemets)")
        indicators[key] = Indicator(key, shape, fields)
    return Bar(corner, clock, int(opacity), tuple(indicators.values()))


def item(key: str, values: dict[str, Any], shape: str = "circle") -> dict[str, Any]:
    """Élément de la barre, complet, dans la forme du contrat."""
    text = values.get("text")
    out = {
        "id": key,
        "icon": mdi_icon(values.get("icon")) or DEFAULT_ICON,
        "text": _CONTROL.sub(" ", "" if text is None else str(text)).strip()[:MAX_TEXT],
    }
    for name, (served, default) in COLORS.items():
        out[served] = color(values.get(name), default)
    out["shape"] = shape if shape in SHAPES else "circle"
    return out


def indicator_item(indicator: Indicator, render: Callable[[str], Any]) -> dict[str, Any] | None:
    """Élément d'un indicateur, ou None s'il est caché. `render` rend None pour un modèle en erreur."""
    values = {name: render(raw) if is_template(raw) else raw for name, raw in indicator.fields.items()}
    if "visible" in values and not truthy(values["visible"]):
        return None
    if "text" in values and values["text"] is None:
        return None
    return item(indicator.id, values, indicator.shape)


def truthy(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "on", "yes")
    return value is True or (not isinstance(value, bool) and isinstance(value, int | float) and value > 0)


class Temporary:
    """Indicateurs ajoutés par une automatisation, avec une expiration facultative."""

    def __init__(self, stored: Any = None) -> None:
        self.items: dict[str, dict[str, Any]] = {}
        for key, entry in stored.items() if isinstance(stored, dict) else ():
            if isinstance(entry, dict) and isinstance(entry.get("item"), dict):
                self.items[key] = {"item": entry["item"], "expires": entry.get("expires")}

    def put(self, key: str, value: dict[str, Any], expires: float | None) -> None:
        self.items[key] = {"item": value, "expires": expires}
        while len(self.items) > MAX_TEMPORARY:
            del self.items[next(iter(self.items))]

    def remove(self, key: str) -> bool:
        return self.items.pop(key, None) is not None

    def purge(self, now: float) -> bool:
        before = len(self.items)
        self.items = {k: e for k, e in self.items.items() if e["expires"] is None or e["expires"] > now}
        return len(self.items) != before

    def next_expiry(self) -> float | None:
        return min((e["expires"] for e in self.items.values() if e["expires"] is not None), default=None)


def build(bar: Bar | None, temporary: Temporary, render: Callable[[str], Any]) -> dict[str, Any] | None:
    """Barre servie. Un temporaire prend la place de l'indicateur de même id, sinon la fin de la barre."""
    if bar is None:
        return None
    left = {key: entry["item"] for key, entry in temporary.items.items()}
    items = []
    for indicator in bar.indicators:
        found = left.pop(indicator.id, None) or indicator_item(indicator, render)
        if found:
            items.append(found)
    return {"corner": bar.corner, "clock": bar.clock, "opacity": bar.opacity, "items": [*items, *left.values()]}
