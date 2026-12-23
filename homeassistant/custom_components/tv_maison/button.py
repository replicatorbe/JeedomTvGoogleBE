"""Allumer l'écran, mettre en veille si personne ne s'en sert."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import TvConfigEntry
from .entity import TvEntity


async def async_setup_entry(
    _hass: HomeAssistant, entry: TvConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    tv = entry.runtime_data
    buttons: list[ButtonEntity] = [TvWake(entry.entry_id, tv, "wake"), TvSleep(entry.entry_id, tv, "sleep_if_free")]
    if tv.boards.sections:
        buttons.append(RefreshTrains(entry.entry_id, tv, "refresh_trains"))
    async_add_entities(buttons)


class TvWake(TvEntity, ButtonEntity):
    async def async_press(self) -> None:
        await self._tv.home.async_wake()


class TvSleep(TvEntity, ButtonEntity):
    async def async_press(self) -> None:
        await self._tv.home.async_sleep(False)


class RefreshTrains(TvEntity, ButtonEntity):
    async def async_press(self) -> None:
        self._tv.boards.refresh_trains()
