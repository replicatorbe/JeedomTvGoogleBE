"""Une TV : ses pages, ses valeurs, l'attente longue de `changes` et l'état qu'elle signale."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.util.yaml import load_yaml_dict

from . import layout as rules
from .changes import Clock, Tracker
from .const import DOMAIN, EXEC_WAIT_SECONDS, LONGPOLL_SECONDS, ONLINE_SECONDS
from .entities import Entities

_LOGGER = logging.getLogger(__name__)
_UNPRINTABLE = re.compile(r"[\x00-\x1f\x7f]")


class StateError(ValueError):
    """État signalé par la TV mal formé ; message affichable (HTTP 400)."""


def _flag(value: Any) -> bool | None:
    if value is True or (not isinstance(value, bool) and value in (1, "1")):
        return True
    if value is False or (not isinstance(value, bool) and value in (0, "0")):
        return False
    return None


class Television:
    def __init__(self, hass: HomeAssistant, tv_id: int, name: str, path: Path) -> None:
        self.hass = hass
        self.id = tv_id
        self.name = name
        self.path = path
        self.signal = f"{DOMAIN}_{tv_id}"
        self.online = False
        self.reported: dict[str, Any] = {}
        self.config = rules.Config()
        self._entities = Entities(hass)
        self._clock = Clock()
        self._tracker = Tracker(self._clock)
        self._built: dict[str, dict[str, Any]] = {}
        self._items: dict[str, tuple[rules.Tile, bool]] = {}
        self._by_entity: dict[str, set[str]] = {}
        self._layout: dict[str, Any] = {}
        self._revision_at = self._clock.last
        self._layout_at: float | None = None
        self._poll = 0
        self._wake = asyncio.Event()
        self._unsubscribe: Callable[[], None] | None = None
        self._offline_timer: Callable[[], None] | None = None

    # --- configuration ------------------------------------------------------

    async def async_load(self) -> None:
        """Lit le fichier des pages. En cas d'erreur, les pages déjà servies restent en place."""
        try:
            raw = await self.hass.async_add_executor_job(self._read_file)
            config = rules.parse_config(raw)
        except rules.ConfigError as err:
            raise HomeAssistantError(f"{self.path.name} : {err}") from err
        self._apply(config)

    def _read_file(self) -> dict[str, Any]:
        if not self.path.exists():
            _LOGGER.warning("%s : fichier de pages absent (%s)", self.name, self.path)
            return {}
        return load_yaml_dict(str(self.path))

    @callback
    def _apply(self, config: rules.Config) -> None:
        self.config = config
        self._items = {tile.id: (tile, False) for page in config.pages for tile in page.tiles}
        self._items.update({item.id: (item, True) for item in config.header})
        self._by_entity = {}
        for item_id, (tile, _) in self._items.items():
            for entity in self._entities.watched(tile):
                self._by_entity.setdefault(entity, set()).add(item_id)
        self._built = {item_id: self._build(item_id) for item_id in self._items}
        self._tracker.reset({item_id: item["value"] for item_id, item in self._built.items()})
        self._refresh_layout()
        if self._unsubscribe:
            self._unsubscribe()
            self._unsubscribe = None
        if self._by_entity:
            self._unsubscribe = async_track_state_change_event(self.hass, list(self._by_entity), self._on_state)
        self._notify()

    def _build(self, item_id: str) -> dict[str, Any]:
        tile, is_header = self._items[item_id]
        reading = self._entities.read(tile)
        if is_header:
            return rules.build_header(tile, reading)
        return rules.build_tile(tile, reading, self._entities.confirm(tile))

    def _refresh_layout(self) -> None:
        previous = self._layout.get("revision")
        self._layout = rules.build_layout(self.config, self._built.__getitem__)
        if self._layout["revision"] != previous:
            self._revision_at = self._clock.tick()

    @callback
    def _on_state(self, event: Event[Any]) -> None:
        changed = static = False
        for item_id in self._by_entity.get(event.data["entity_id"], ()):
            before, after = self._built[item_id], self._build(item_id)
            if before == after:
                continue
            self._built[item_id] = after
            changed = self._tracker.update(item_id, after["value"]) or changed
            static = static or {**before, "value": None} != {**after, "value": None}
        if static:
            self._refresh_layout()
        if changed or static:
            self._notify()

    def _notify(self) -> None:
        """Réveille les attentes en cours."""
        self._wake.set()
        self._wake = asyncio.Event()

    # --- contrat ------------------------------------------------------------

    @callback
    def layout(self) -> dict[str, Any]:
        self._layout_at = self._clock.last
        return rules.build_layout(self.config, self._built.__getitem__)

    async def changes(self, since: float | None) -> dict[str, Any]:
        """Attente longue. Une requête plus récente de la même TV met fin à celle-ci."""
        self._poll += 1
        poll = self._poll
        self._notify()
        if since is None:
            # Repartir du dernier layout : un changement survenu depuis n'est pas perdu.
            return self._answer([], self._clock.last if self._layout_at is None else self._layout_at)
        since = min(since, self._clock.last)
        loop = self.hass.loop
        deadline = loop.time() + LONGPOLL_SECONDS
        while poll == self._poll:
            wake = self._wake
            changes = self._tracker.since(since)
            if changes or self._revision_at > since:
                return self._answer(changes, self._clock.last)
            remaining = deadline - loop.time()
            if remaining <= 0:
                break
            try:
                async with asyncio.timeout(remaining):
                    await wake.wait()
            except TimeoutError:
                continue
        return self._answer([], since)

    def _answer(self, changes: list[dict[str, Any]], cursor: float) -> dict[str, Any]:
        return {"since": cursor, "revision": self._layout.get("revision", ""), "changes": changes, "commands": []}

    async def execute(self, tile_id: str, action: str, value: Any) -> dict[str, Any]:
        """Exécute l'action d'une tuile. Lève ActionError (404, 422, 400) ou l'erreur de Home Assistant."""
        tile = self.config.tile(tile_id)
        if tile is None:
            raise rules.ActionError(404, "Tuile inconnue")
        role, wanted = rules.plan(tile, action, value, self._entities.read(tile))
        _LOGGER.debug("%s : tuile %s, %s", self.name, tile.id, role)
        task = self.hass.async_create_task(self._entities.execute(tile, role, wanted), f"{DOMAIN} {tile.id}")
        # L'application abandonne après 15 s : une action longue continue sans retenir la réponse.
        done, _ = await asyncio.wait({task}, timeout=EXEC_WAIT_SECONDS)
        if done:
            task.result()
        else:
            task.add_done_callback(self._late_result)
        return {"ok": True, "value": self._build(tile_id)["value"]}

    def _late_result(self, task: asyncio.Task[None]) -> None:
        if not task.cancelled() and (err := task.exception()):
            _LOGGER.error("%s : une action longue a échoué : %s", self.name, err)

    @callback
    def apply_state(self, body: dict[str, Any]) -> None:
        """État signalé par la TV. Les champs de présence sont acceptés et ignorés pour l'instant."""
        updates: dict[str, Any] = {}
        for key in ("visible", "screenOn"):
            if key in body:
                if (flag := _flag(body[key])) is None:
                    raise StateError(f"Champ « {key} » : booléen attendu")
                updates[key] = flag
        if "page" in body:
            page_id = body["page"]
            if page_id is not None and not isinstance(page_id, str):
                raise StateError("Champ « page » : id de page ou null attendu")
            page = self.config.page(page_id) if page_id else None
            updates["page"] = page.name if page else (_UNPRINTABLE.sub("", page_id or "")[:32])
        if "appVersion" in body:
            version = body["appVersion"].strip() if isinstance(body["appVersion"], str) else ""
            if not version or len(version) > 64 or _UNPRINTABLE.search(version):
                raise StateError("Champ « appVersion » : chaîne non vide attendue")
            updates["appVersion"] = version
        if any(self.reported.get(key, StateError) != value for key, value in updates.items()):
            self.reported.update(updates)
            async_dispatcher_send(self.hass, self.signal)

    # --- présence sur le réseau ---------------------------------------------

    @callback
    def mark_seen(self) -> None:
        """Toute requête authentifiée prouve que la TV est en ligne, pour 60 s."""
        self._seen = time.monotonic()
        if self._offline_timer is None:
            self._offline_timer = async_call_later(self.hass, ONLINE_SECONDS, self._check_online)
        if not self.online:
            self.online = True
            async_dispatcher_send(self.hass, self.signal)

    @callback
    def _check_online(self, _now: Any) -> None:
        self._offline_timer = None
        left = ONLINE_SECONDS - (time.monotonic() - self._seen)
        if left > 0.5:
            self._offline_timer = async_call_later(self.hass, left, self._check_online)
            return
        self.online = False
        async_dispatcher_send(self.hass, self.signal)

    @callback
    def close(self) -> None:
        self._poll += 1
        self._notify()
        for cancel in (self._unsubscribe, self._offline_timer):
            if cancel:
                cancel()
        self._unsubscribe = self._offline_timer = None
