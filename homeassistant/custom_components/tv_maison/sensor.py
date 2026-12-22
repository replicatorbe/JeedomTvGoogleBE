"""Page affichée et version de l'application."""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import TvConfigEntry
from .entity import TvEntity


async def async_setup_entry(
    _hass: HomeAssistant, entry: TvConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    tv = entry.runtime_data
    async_add_entities([TvPage(entry.entry_id, tv, "page"), TvVersion(entry.entry_id, tv, "app_version")])


class TvPage(TvEntity, SensorEntity):
    @property
    def available(self) -> bool:
        return self._tv.online

    @property
    def native_value(self) -> str | None:
        return self._tv.reported.get("page") or None


class TvVersion(TvEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self) -> str | None:
        return self._tv.reported.get("appVersion")
