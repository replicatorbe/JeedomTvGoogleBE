"""Règles des pages et des tuiles, d'après le contrat docs/api.md (schéma 1).

Aucune dépendance à Home Assistant : ce qui vient des entités arrive dans une `Reading`.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

SCHEMA = 1
ACTIONS: dict[str, tuple[str, ...]] = {
    "switch": ("on", "off", "toggle"),
    "shutter": ("up", "down", "stop", "set"),
    "slider": ("set",),
    "info": (),
    "scene": ("run",),
    "button": ("press",),
    "select": ("set",),
}
ICONS = frozenset(
    [
        "light",
        "plug",
        "shutter",
        "thermostat",
        "temperature",
        "scene",
        "fan",
        "lock",
        "alarm",
        "camera",
        "sun",
        "rain",
        "trash",
        "power",
        "generic",
    ]
)
KEY_COLORS = ("red", "green", "yellow", "blue")
DEFAULT_BOUNDS = {"shutter": (0, 100, 10), "slider": (0, 100, 1)}

MAX_PAGES = 50
MAX_TILES = 200
MAX_NAME = 64
MAX_HEADER = 6
MAX_LABEL = 24
MAX_UNIT = 8
MAX_CHOICES = 50

_ID = re.compile(r"[A-Za-z0-9_-]{1,32}")
_ENTITY = re.compile(r"[a-z0-9_]+\.[a-z0-9_]+")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")

# Commandes sensibles : la confirmation est imposée, quoi que dise la configuration.
SENSITIVE_DOMAINS = frozenset({"lock", "alarm_control_panel"})
SENSITIVE_CLASSES = frozenset({"garage", "gate"})
SENSITIVE_WORDS = ("portail", "garage", "verrou", "alarme", "panique")
# Une lampe « Garage » n'ouvre rien : le mot seul ne suffit pas pour ces entités.
HARMLESS_DOMAINS = frozenset({"light", "climate", "fan", "media_player", "number", "input_number"})


class ConfigError(ValueError):
    """Configuration des pages invalide ; le message est affichable."""


class ActionError(Exception):
    """Action refusée : code HTTP du contrat et message affichable."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class Ref:
    """Source d'une valeur : une entité, ou un de ses attributs."""

    entity: str
    attribute: str | None = None


@dataclass(frozen=True, slots=True)
class Tile:
    id: str
    type: str
    name: str
    icon: str = "generic"
    confirm: bool = False
    unit: str = ""
    min: float | None = None
    max: float | None = None
    step: float | None = None
    entity: str | None = None
    state: Ref | None = None
    actions: dict[str, dict[str, Any]] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)
    choices: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class Page:
    id: str
    name: str
    tiles: tuple[Tile, ...]
    hidden: bool = False
    # Page `board` : réglages bruts des trains et de la météo, lus par boards.py. None : page de tuiles.
    board: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class Config:
    pages: tuple[Page, ...] = ()
    header: tuple[Tile, ...] = ()
    keys: dict[str, str] = field(default_factory=dict)
    broadcast: bool = True

    def tile(self, tile_id: str) -> Tile | None:
        return next((tile for page in self.pages for tile in page.tiles if tile.id == tile_id), None)

    def page(self, page_id: str) -> Page | None:
        return next((page for page in self.pages if page.id == page_id), None)

    def find_page(self, wanted: str) -> Page | None:
        """Page désignée par son id, sinon par son nom, sans tenir compte des majuscules ni des accents."""
        name = fold(wanted.strip())
        return self.page(wanted.strip()) or next((page for page in self.pages if fold(page.name) == name), None)


@dataclass(frozen=True, slots=True)
class Reading:
    """Ce que les entités disent d'une tuile à un instant donné."""

    value: str | None = None
    unit: str = ""
    min: float | None = None
    max: float | None = None
    step: float | None = None
    choices: tuple[tuple[str, str], ...] = ()
    roles: frozenset[str] = frozenset()


# --- outils -----------------------------------------------------------------


def number(value: Any) -> int | float | None:
    """Nombre canonique : entier s'il l'est, sinon arrondi à 6 décimales ; None si ce n'en est pas un."""
    if value is None or isinstance(value, bool):
        return None
    try:
        result = round(float(value.strip().replace(",", ".") if isinstance(value, str) else value), 6)
    except TypeError, ValueError, OverflowError:
        return None
    if not math.isfinite(result):
        return None
    return int(result) if result == math.floor(result) and abs(result) < 1e15 else result


def text(value: Any) -> str | None:
    """Valeur en chaîne (contrat : chaîne ou null)."""
    if value is None or isinstance(value, dict | list | tuple | set):
        return None
    if isinstance(value, bool):
        return "1" if value else "0"
    return str(value)


def yaml_text(value: Any) -> str:
    """`on`, `off`, `yes`… deviennent des booléens en YAML : on retrouve le mot voulu."""
    if isinstance(value, bool):
        return "on" if value else "off"
    return str(value)


def fold(value: str) -> str:
    """Minuscules sans accents."""
    decomposed = unicodedata.normalize("NFD", value.lower())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def is_on(value: str | None) -> bool:
    parsed = number(value)
    return parsed is not None and parsed > 0


# --- configuration ----------------------------------------------------------


def mapping(raw: Any, where: str) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ConfigError(f"{where} : un bloc « clé: valeur » est attendu")
    return raw


def limited_list(raw: Any, where: str, limit: int) -> list[Any]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ConfigError(f"{where} : une liste est attendue")
    if len(raw) > limit:
        raise ConfigError(f"{where} : {limit} éléments au plus")
    return raw


def known_keys(raw: dict[Any, Any], allowed: set[str], where: str) -> None:
    unknown = sorted(str(key) for key in raw if key not in allowed)
    if unknown:
        raise ConfigError(f"{where} : clé inconnue « {unknown[0]} »")


def _name(raw: Any, default: str, limit: int = MAX_NAME) -> str:
    if isinstance(raw, dict | list):
        raise ConfigError(f"{default} : le nom doit être un texte")
    return (_CONTROL.sub(" ", yaml_text(raw)).strip() if raw is not None else "")[:limit] or default


def _id(raw: Any, default: str, used: set[str], where: str) -> str:
    result = default if raw is None else str(raw)
    if not _ID.fullmatch(result):
        raise ConfigError(f"{where} : id « {result[:40]} » invalide (lettres, chiffres, - et _, 32 au plus)")
    if result in used:
        raise ConfigError(f"{where} : id « {result} » déjà utilisé")
    used.add(result)
    return result


def _entity(raw: Any, where: str) -> str:
    if not isinstance(raw, str) or not _ENTITY.fullmatch(raw):
        raise ConfigError(f"{where} : entité « {raw} » invalide")
    return raw


def entity_ref(raw: Any, where: str) -> Ref | None:
    if raw is None:
        return None
    if isinstance(raw, str):
        return Ref(_entity(raw, where))
    block = mapping(raw, where)
    known_keys(block, {"entity", "attribute"}, where)
    attribute = block.get("attribute")
    return Ref(_entity(block.get("entity"), where), None if attribute is None else str(attribute))


def _icon(raw: Any, where: str) -> str:
    if raw is None:
        return "generic"
    if raw not in ICONS:
        raise ConfigError(f"{where} : icône « {raw} » inconnue")
    return raw


def _bound(raw: Any, where: str) -> int | float | None:
    if raw is None:
        return None
    result = number(raw)
    if result is None:
        raise ConfigError(f"{where} : un nombre est attendu")
    return result


def _actions(raw: Any, tile_type: str, where: str) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for key, value in mapping(raw or {}, where).items():
        role = yaml_text(key)
        if role not in ACTIONS[tile_type]:
            raise ConfigError(f"{where} : action « {role} » impossible sur une tuile {tile_type}")
        call = mapping(value, f"{where} « {role} »")
        known_keys(call, {"action", "target", "data"}, f"{where} « {role} »")
        if not isinstance(call.get("action"), str) or not _ENTITY.fullmatch(call["action"]):
            raise ConfigError(f"{where} « {role} » : « action » doit être de la forme domaine.action")
        result[role] = {
            "action": call["action"],
            "target": dict(mapping(call.get("target") or {}, where)),
            "data": dict(mapping(call.get("data") or {}, where)),
        }
    return result


def _choices(raw: Any, where: str) -> tuple[tuple[str, str], ...]:
    if raw is None:
        return ()
    if isinstance(raw, dict):
        if len(raw) > MAX_CHOICES:
            raise ConfigError(f"{where} : {MAX_CHOICES} éléments au plus")
        pairs = [(yaml_text(key), yaml_text(label)) for key, label in raw.items()]
    else:
        pairs = [(yaml_text(item), yaml_text(item)) for item in limited_list(raw, where, MAX_CHOICES)]
    return tuple(dict(pairs).items())


_TILE_KEYS = {
    "id", "type", "name", "icon", "confirm", "unit", "min", "max", "step", "entity", "state", "actions",
    "labels", "choices",
}  # fmt: skip


def _tile(raw: Any, default_id: str, used: set[str], where: str) -> Tile:
    block = mapping(raw, where)
    known_keys(block, _TILE_KEYS, where)
    tile_type = block.get("type", "info")
    if tile_type not in ACTIONS:
        raise ConfigError(f"{where} : type « {tile_type} » inconnu")
    confirm = block.get("confirm", False)
    if not isinstance(confirm, bool):
        raise ConfigError(f"{where} : « confirm » vaut true ou false")
    low, high = _bound(block.get("min"), f"{where} min"), _bound(block.get("max"), f"{where} max")
    if low is not None and high is not None and low >= high:
        raise ConfigError(f"{where} : min doit être inférieur à max")
    step = _bound(block.get("step"), f"{where} step")
    if step is not None and step <= 0:
        raise ConfigError(f"{where} : step doit être positif")
    tile = Tile(
        id=_id(block.get("id"), default_id, used, where),
        type=tile_type,
        name=_name(block.get("name"), "Tuile"),
        icon=_icon(block.get("icon"), where),
        confirm=confirm,
        unit=str(block.get("unit") or "").strip()[:MAX_UNIT],
        min=low,
        max=high,
        step=step,
        entity=None if block.get("entity") is None else _entity(block["entity"], where),
        state=entity_ref(block.get("state"), f"{where} state"),
        actions=_actions(block.get("actions"), tile_type, f"{where} actions"),
        labels={yaml_text(k): yaml_text(v) for k, v in mapping(block.get("labels") or {}, where).items()},
        choices=_choices(block.get("choices"), f"{where} choices"),
    )
    if tile.entity is None and tile.state is None and not tile.actions:
        raise ConfigError(f"{where} : « entity », « state » ou « actions » est nécessaire")
    return tile


def parse_config(raw: Any) -> Config:
    """Configuration lue dans le fichier d'une TV. Lève ConfigError, en français."""
    root = mapping(raw or {}, "Fichier")
    known_keys(root, {"pages", "header", "keys", "status", "broadcast", "presence"}, "Fichier")
    broadcast = root.get("broadcast", True)
    if not isinstance(broadcast, bool):
        raise ConfigError("Fichier : « broadcast » vaut true ou false")
    page_ids: set[str] = set()
    item_ids: set[str] = set()
    pages: list[Page] = []
    for rank, raw_page in enumerate(limited_list(root.get("pages"), "pages", MAX_PAGES), 1):
        where = f"Page {rank}"
        block = mapping(raw_page, where)
        kind = block.get("type", "tiles")
        if kind not in ("tiles", "board"):
            raise ConfigError(f"{where} : type « {kind} » inconnu (tiles ou board)")
        own = {"trains", "weather"} if kind == "board" else {"tiles"}
        known_keys(block, {"id", "name", "type", "hidden", *own}, where)
        page_id = _id(block.get("id"), f"p{rank}", page_ids, where)
        hidden = block.get("hidden", False)
        if not isinstance(hidden, bool):
            raise ConfigError(f"{where} : « hidden » vaut true ou false")
        tiles = tuple(
            _tile(raw_tile, f"p{rank}t{index}", item_ids, f"{where}, tuile {index}")
            for index, raw_tile in enumerate(limited_list(block.get("tiles"), f"{where} tiles", MAX_TILES), 1)
        )
        board = {key: block.get(key) for key in sorted(own)} if kind == "board" else None
        pages.append(Page(page_id, _name(block.get("name"), f"Page {rank}"), tiles, hidden, board))

    header: list[Tile] = []
    for rank, raw_item in enumerate(limited_list(root.get("header"), "header", MAX_HEADER), 1):
        where = f"Bandeau, élément {rank}"
        block = mapping(raw_item, where)
        known_keys(block, {"id", "label", "icon", "entity", "attribute", "unit", "labels"}, where)
        ref = entity_ref({"entity": block.get("entity"), "attribute": block.get("attribute")}, where)
        header.append(
            Tile(
                id=_id(block.get("id"), f"h{rank}", item_ids, where),
                type="info",
                name=_name(block.get("label"), "Info", MAX_LABEL),
                icon=_icon(block.get("icon"), where),
                unit=str(block.get("unit") or "").strip()[:MAX_UNIT],
                state=ref,
                labels={yaml_text(k): yaml_text(v) for k, v in mapping(block.get("labels") or {}, where).items()},
            )
        )

    keys = mapping(root.get("keys") or {}, "keys")
    known_keys(keys, set(KEY_COLORS), "keys")
    for color, page_id in keys.items():
        if page_id not in page_ids:
            raise ConfigError(f"keys : la page « {page_id} » ({color}) n'existe pas")
    colors = {color: keys[color] for color in KEY_COLORS if color in keys}
    return Config(tuple(pages), tuple(header), colors, broadcast)


# --- pages servies ----------------------------------------------------------


def sensitive(tile: Tile, device_class: str | None = None) -> bool:
    """La tuile commande un verrou, une alarme, un portail ou un garage."""
    if not ACTIONS[tile.type]:
        return False
    entities = [tile.entity or ""]
    for call in tile.actions.values():
        entities.append(call["action"])
        for source in (call["target"], call["data"]):
            targets = source.get("entity_id", [])
            entities.extend([targets] if isinstance(targets, str) else map(str, targets))
    domains = {entity.split(".", 1)[0] for entity in entities if entity}
    if domains & SENSITIVE_DOMAINS or device_class in SENSITIVE_CLASSES:
        return True
    if domains and domains <= HARMLESS_DOMAINS:
        return False
    # « Portail » avec l'icône caméra et une action écrite à la main : on regarde, on n'ouvre rien.
    if tile.icon == "camera" and tile.entity is None:
        return False
    name = fold(tile.name)
    return any(word in name for word in SENSITIVE_WORDS)


def bounds(tile: Tile, reading: Reading) -> tuple[float, float, float] | None:
    """Bornes servies : toujours pour un curseur, pour un volet seulement s'il a une position."""
    if tile.type not in DEFAULT_BOUNDS or (tile.type == "shutter" and "set" not in reading.roles):
        return None

    def pick(name: str, default: float) -> float:
        for candidate in (getattr(tile, name), number(getattr(reading, name))):
            if candidate is not None:
                return candidate
        return default

    low, high, step = (pick(name, d) for name, d in zip(("min", "max", "step"), DEFAULT_BOUNDS[tile.type], strict=True))
    return (min(low, high), max(low, high), step)


def build_tile(tile: Tile, reading: Reading, confirm: bool) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": tile.id,
        "type": tile.type,
        "name": tile.name,
        "icon": tile.icon,
        "confirm": confirm,
        "value": None if tile.type == "scene" else reading.value,
        "unit": tile.unit or reading.unit,
    }
    limits = bounds(tile, reading)
    if limits is not None:
        out["min"], out["max"], out["step"] = limits
    if tile.type == "select":
        out["choices"] = [{"value": value, "label": label} for value, label in reading.choices]
    return out


def build_header(item: Tile, reading: Reading) -> dict[str, Any]:
    return {
        "id": item.id,
        "label": item.name,
        "icon": item.icon,
        "value": reading.value,
        "unit": item.unit or reading.unit,
    }


def build_layout(
    config: Config, built: Callable[[str], dict[str, Any]], boards: dict[str, dict[str, Any]] | None = None
) -> dict[str, Any]:
    """Réponse de `layout`. `built` rend une tuile ou un élément du bandeau déjà construit ; `boards`, les tableaux."""
    pages = []
    for page in config.pages:
        entry: dict[str, Any] = {"id": page.id, "name": page.name}
        if page.hidden:
            entry["hidden"] = True
        entry["tiles"] = [built(tile.id) for tile in page.tiles]
        if page.board is not None:
            entry["type"] = "board"
            entry["board"] = (boards or {}).get(page.id) or {"sections": []}
        pages.append(entry)
    layout: dict[str, Any] = {"schema": SCHEMA, "revision": ""}
    if config.keys:
        layout["keys"] = dict(config.keys)
    if config.header:
        layout["header"] = [built(item.id) for item in config.header]
    layout["pages"] = pages
    layout["revision"] = _revision(layout, {page.id: page.board for page in config.pages if page.board is not None})
    return layout


def _revision(layout: dict[str, Any], boards: dict[str, Any]) -> str:
    """Empreinte de tout ce qui est servi, sauf les valeurs. Un tableau y entre par ses réglages, pas son contenu."""

    def bare(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{key: value for key, value in item.items() if key != "value"} for item in items]

    static = {
        "keys": layout.get("keys"),
        "header": bare(layout.get("header", [])),
        "pages": [{**page, "tiles": bare(page["tiles"]), "board": boards.get(page["id"])} for page in layout["pages"]],
    }
    return hashlib.sha1(json.dumps(static, sort_keys=True, default=str).encode(), usedforsecurity=False).hexdigest()[:8]


# --- actions ----------------------------------------------------------------


def plan(tile: Tile, action: Any, value: Any, reading: Reading) -> tuple[str, Any]:
    """Rôle à exécuter et valeur retenue. Lève ActionError avec le code du contrat."""
    if not isinstance(action, str) or not action:
        raise ActionError(400, "Paramètre « action » manquant")
    if action not in ACTIONS[tile.type]:
        raise ActionError(
            422,
            "Une tuile d'information ne s'actionne pas"
            if tile.type == "info"
            else f"Action « {action[:20]} » non permise sur une tuile {tile.type}",
        )

    if tile.type == "select":
        chosen = text(value) if not isinstance(value, bool) else None
        if chosen is None or not chosen.strip():
            raise ActionError(400, "Paramètre « value » manquant")
        if chosen.strip() not in (choice for choice, _ in reading.choices):
            raise ActionError(422, f"Choix « {chosen.strip()[:20]} » absent de la liste")
        value = chosen.strip()
    elif action == "set":
        if "set" not in reading.roles:
            raise ActionError(
                422,
                "Ce volet n'a pas de position réglable"
                if tile.type == "shutter"
                else "Aucune commande de réglage associée à cette tuile",
            )
        wanted = number(value)
        if wanted is None:
            raise ActionError(400, "Paramètre « value » manquant ou non numérique")
        limits = bounds(tile, reading)
        if limits is not None:
            wanted = number(max(limits[0], min(limits[1], wanted)))
        value = wanted
    else:
        value = None
        if action == "toggle" and "toggle" not in reading.roles:
            if reading.value is None:
                raise ActionError(422, "Basculement impossible : état inconnu")
            action = "off" if is_on(reading.value) else "on"

    if action not in reading.roles:
        raise ActionError(422, f"Aucune commande « {action} » associée à cette tuile")
    return action, value


def fill(template: Any, value: Any) -> Any:
    """Remplace `$value` par la valeur choisie dans les données d'une action."""
    if isinstance(template, dict):
        return {key: fill(item, value) for key, item in template.items()}
    if isinstance(template, list):
        return [fill(item, value) for item in template]
    if template == "$value":
        return value
    if isinstance(template, str) and value is not None:
        return template.replace("$value", str(value))
    return template
