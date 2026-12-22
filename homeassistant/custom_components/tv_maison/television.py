"""Une TV : ses pages, ses valeurs, ses ordres, sa barre d'état, l'attente de `changes` et l'état qu'elle signale."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    TrackTemplate,
    TrackTemplateResult,
    TrackTemplateResultInfo,
    async_call_later,
    async_track_state_change_event,
    async_track_template_result,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.helpers.template import Template
from homeassistant.util.yaml import load_yaml_dict

from . import layout as rules
from . import status as bars
from .boards import Boards, parse_boards
from .changes import Clock, Tracker
from .const import DOMAIN, EXEC_WAIT_SECONDS, LONGPOLL_SECONDS, ONLINE_SECONDS
from .entities import Entities
from .home import Home
from .orders import OrderQueue, Pictures
from .presence import parse_presence_config
from .questions import Questions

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
    def __init__(
        self, hass: HomeAssistant, tv_id: int, name: str, path: Path, questions: Questions, store: Store[dict[str, Any]]
    ) -> None:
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
        self.pictures = Pictures()
        self.questions = questions
        self._orders = OrderQueue()
        self._bar: bars.Bar | None = None
        self._store = store
        self._temporary = bars.Temporary()
        self._rendered: dict[str, Any] = {}
        self._templates: TrackTemplateResultInfo | None = None
        self._expiry_timer: Callable[[], None] | None = None
        self._status: dict[str, Any] | None = None
        self._status_at = 0.0
        self.home = Home(hass, self)
        self._boards = Boards(hass, self._clock, self._notify)
        self._tick: Callable[[], None] | None = None
        self._poll = 0
        self._wake = asyncio.Event()
        self._unsubscribe: Callable[[], None] | None = None
        self._offline_timer: Callable[[], None] | None = None

    # --- configuration ------------------------------------------------------

    async def async_start(self) -> None:
        stored = await self._store.async_load() or {}
        self._temporary = bars.Temporary(stored.get("indicators"))
        self.home.restore(stored)
        await self.async_load()
        self._tick = async_track_time_interval(self.hass, self._on_minute, timedelta(minutes=1))

    @callback
    def _on_minute(self, _now: Any) -> None:
        self.home.tick()
        self._boards.tick()

    async def async_load(self) -> None:
        """Lit le fichier des pages. En cas d'erreur, les pages déjà servies restent en place."""
        try:
            raw = await self.hass.async_add_executor_job(self._read_file)
            config = rules.parse_config(raw)
            boards = parse_boards(config)
            bar = bars.parse_status(raw.get("status"))
            templates = self._parse_templates(bar)
            presence = parse_presence_config(raw.get("presence"))
            wake_if = self._template(presence.wake_if, "presence") if presence.wake_if is not None else None
        except rules.ConfigError as err:
            raise HomeAssistantError(f"{self.path.name} : {err}") from err
        except TypeError as err:
            # Une liste ou un bloc là où un mot est attendu, par exemple « type: [switch] ».
            raise HomeAssistantError(f"{self.path.name} : valeur mal placée ({err})") from err
        self._boards.configure(boards)
        self._apply(config)
        self._apply_bar(bar, templates)
        self.home.configure(presence, wake_if)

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

    # --- barre d'état -------------------------------------------------------

    def _parse_templates(self, bar: bars.Bar | None) -> list[Template]:
        found = {
            raw for item in (bar.indicators if bar else ()) for raw in item.fields.values() if bars.is_template(raw)
        }
        return [self._template(raw, "status") for raw in sorted(found)]

    def _template(self, raw: str, where: str) -> Template:
        template = Template(raw, self.hass)
        try:
            template.ensure_valid()
        except HomeAssistantError as err:
            raise rules.ConfigError(f"{where} : modèle « {raw} » invalide : {err}") from err
        return template

    @callback
    def _apply_bar(self, bar: bars.Bar | None, templates: list[Template]) -> None:
        if self._templates:
            self._templates.async_remove()
            self._templates = None
        self._bar = bar
        self._rendered = {}
        if templates:
            self._templates = async_track_template_result(
                self.hass, [TrackTemplate(template, None) for template in templates], self._on_templates
            )
            self._templates.async_refresh()
        self._refresh_status()

    @callback
    def _on_templates(self, _event: Event[Any] | None, updates: list[TrackTemplateResult]) -> None:
        for update in updates:
            failed = isinstance(update.result, HomeAssistantError)
            if failed:
                _LOGGER.warning("%s : indicateur en erreur : %s", self.name, update.result)
            self._rendered[update.template.template] = None if failed else update.result
        self._refresh_status()

    @callback
    def _refresh_status(self, _now: Any = None) -> None:
        """Recalcule la barre ; la TV n'est prévenue que si ce qu'elle montre change."""
        if self._expiry_timer:
            self._expiry_timer()
            self._expiry_timer = None
        if self._temporary.purge(time.time()):
            self.save()
        if (expiry := self._temporary.next_expiry()) is not None:
            delay = max(0.1, expiry - time.time())
            self._expiry_timer = async_call_later(self.hass, delay, self._refresh_status)
        status = bars.build(self._bar, self._temporary, self._rendered.get)
        if status != self._status:
            self._status = status
            self._status_at = self._clock.tick()
            self._notify()

    @callback
    def save(self) -> None:
        self._store.async_delay_save(self._dump, 1)
        async_dispatcher_send(self.hass, self.signal)

    def _dump(self) -> dict[str, Any]:
        return {"indicators": self._temporary.items, **self.home.dump()}

    @callback
    def set_indicator(self, key: str, item: dict[str, Any], expires: float | None) -> None:
        self._temporary.put(key, item, expires)
        self.save()
        self._refresh_status()

    @callback
    def remove_indicator(self, key: str) -> None:
        if self._temporary.remove(key):
            self.save()
            self._refresh_status()

    # --- ordres -------------------------------------------------------------

    @property
    def reachable(self) -> bool:
        """En ligne et écran allumé : une notification y sera vue maintenant."""
        return self.online and self.reported.get("screenOn") is True

    def lost(self, order_id: int) -> bool:
        return self._orders.lost(order_id)

    @callback
    def push(self, order: dict[str, Any], until: float | None = None) -> int:
        """Met un ordre en file et rend son numéro.

        Le journal n'en montre que le type : il peut porter une adresse avec identifiants.
        """
        numbered = self._orders.push(order, until)
        _LOGGER.debug("%s : ordre %s « %s »", self.name, numbered["id"], numbered["type"])
        self._notify()
        return numbered["id"]

    def _notify(self) -> None:
        """Réveille les attentes en cours."""
        self._wake.set()
        self._wake = asyncio.Event()

    # --- contrat ------------------------------------------------------------

    @callback
    def layout(self) -> dict[str, Any]:
        self._boards.refresh()
        self._layout_at = self._clock.last
        layout = rules.build_layout(self.config, self._built.__getitem__, self._boards.served())
        if self._status is not None:
            layout["status"] = self._status
        return layout

    async def changes(self, since: float | None, connected: Callable[[], bool] = lambda: True) -> dict[str, Any]:
        """Attente longue. Une requête plus récente de la même TV met fin à celle-ci.

        `connected` évite de remettre un ordre, livré une seule fois, à une connexion déjà coupée.
        """
        self._poll += 1
        poll = self._poll
        self._notify()
        if since is None:
            # Repartir du dernier layout : un changement survenu depuis n'est pas perdu.
            cursor = self._clock.last if self._layout_at is None else self._layout_at
            return self._answer([], cursor, commands=self._orders.take())
        since = min(since, self._clock.last)
        loop = self.hass.loop
        deadline = loop.time() + LONGPOLL_SECONDS
        while poll == self._poll and connected():
            wake = self._wake
            changes = self._tracker.since(since)
            status_changed = self._status_at > since
            boards = self._boards.since(since)
            if changes or status_changed or boards or self._revision_at > since or self._orders:
                return self._answer(changes, self._clock.last, status_changed, self._orders.take(), boards)
            remaining = deadline - loop.time()
            if remaining <= 0:
                break
            try:
                async with asyncio.timeout(remaining):
                    await wake.wait()
            except TimeoutError:
                continue
        return self._answer([], since)

    def _answer(
        self,
        changes: list[dict[str, Any]],
        cursor: float,
        status_changed: bool = False,
        commands: list[dict[str, Any]] | None = None,
        boards: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        answer = {
            "since": cursor,
            "revision": self._layout.get("revision", ""),
            "changes": changes,
            "commands": commands or [],
        }
        if status_changed:
            answer["status"] = self._status  # null : la barre est retirée
        if boards:
            answer["boards"] = boards
        return answer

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
        # Pages rechargées pendant l'action : la tuile a pu disparaître.
        return {"ok": True, "value": self._build(tile_id)["value"] if tile_id in self._items else None}

    def _late_result(self, task: asyncio.Task[None]) -> None:
        if not task.cancelled() and (err := task.exception()):
            _LOGGER.error("%s : une action longue a échoué : %s", self.name, err)

    @callback
    def apply_state(self, body: dict[str, Any]) -> None:
        """État signalé par la TV. Seuls les champs de base peuvent le faire refuser."""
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
            updates["pageId"] = page_id
            updates["page"] = page.name if page else (_UNPRINTABLE.sub("", page_id or "")[:32])
        if "appVersion" in body:
            version = body["appVersion"].strip() if isinstance(body["appVersion"], str) else ""
            if not version or len(version) > 64 or _UNPRINTABLE.search(version):
                raise StateError("Champ « appVersion » : chaîne non vide attendue")
            updates["appVersion"] = version
        changed = any(self.reported.get(key, StateError) != value for key, value in updates.items())
        self.reported.update(updates)
        try:
            changed = self.home.apply_state(body, updates.get("screenOn")) or changed
        except Exception:
            # Le centre d'info ne doit jamais faire échouer l'état : la TV recevrait une erreur à chaque envoi.
            _LOGGER.exception("%s : centre d'info", self.name)
        if changed:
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
        # À son retour, la TV renvoie un état complet. D'ici là, l'ancien ne prouve plus rien : une personne a pu la
        # rallumer, et « allumée par la maison » autoriserait à l'éteindre.
        for name in ("screenOn", "visible", "page", "pageId"):
            self.reported.pop(name, None)
        self.home.presence.clear()
        async_dispatcher_send(self.hass, self.signal)

    async def async_flush(self) -> None:
        """Écrit tout de suite ce qui attendait : un rechargement relit le fichier aussitôt."""
        await self._store.async_save(self._dump())

    @callback
    def close(self) -> None:
        self._poll += 1
        self._notify()
        self.questions.drop(self.id)
        self._boards.close()
        for cancel in (self._unsubscribe, self._offline_timer, self._expiry_timer, self._tick):
            if cancel:
                cancel()
        self._unsubscribe = self._offline_timer = self._expiry_timer = self._tick = None
        if self._templates:
            self._templates.async_remove()
            self._templates = None
