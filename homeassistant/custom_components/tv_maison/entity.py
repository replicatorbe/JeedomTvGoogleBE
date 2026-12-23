"""Base commune des entités d'une TV."""

from __future__ import annotations

from datetime import datetime

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity
from homeassistant.util import slugify

from .const import DOMAIN, SIGNAL_TRAINS
from .television import Television
from .trains import Overview


class TvEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry_id: str, television: Television, key: str) -> None:
        self._tv = television
        self._key = key
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry_id}_{key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry_id)}, name=television.name)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, self._tv.signal, self.async_write_ha_state))


class RouteEntity(TvEntity):
    """Entité d'un trajet en train."""

    # Un train parti doit laisser la place au suivant, même sans nouvelle lecture d'iRail.
    _attr_should_poll = True

    def __init__(self, entry_id: str, television: Television, key: str, ends: tuple[str, str], title: str) -> None:
        super().__init__(entry_id, television, key)
        self._ends = ends
        self._attr_unique_id = f"{entry_id}_{key}_{slugify(' '.join(ends))}"
        self._attr_translation_placeholders = {"route": title}

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_TRAINS, self.async_write_ha_state))

    @property
    def _route(self) -> tuple[bool, Overview | None, datetime | None]:
        return self._tv.boards.route(self._ends)

    @property
    def available(self) -> bool:
        return self._route[0]
