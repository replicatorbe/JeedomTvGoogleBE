"""Page affichée et version de l'application."""

from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import TvConfigEntry
from .entity import TvEntity
from .presence import WOKE_BY_HOME


async def async_setup_entry(
    _hass: HomeAssistant, entry: TvConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    tv = entry.runtime_data
    async_add_entities(
        [
            TvPage(entry.entry_id, tv, "page"),
            TvVersion(entry.entry_id, tv, "app_version"),
            TvWokeBy(entry.entry_id, tv, "woke_by"),
            TvForeground(entry.entry_id, tv, "foreground"),
            TvInfos(entry.entry_id, tv, "active_infos"),
        ]
    )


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


class TvWokeBy(TvEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["home", "human"]

    @property
    def available(self) -> bool:
        return self._tv.online

    @property
    def native_value(self) -> str | None:
        return {WOKE_BY_HOME: "home", "human": "human"}.get(self._tv.home.presence.get("wokeBy") or "")


class TvForeground(TvEntity, SensorEntity):
    """Application au premier plan (nom de paquet Android)."""

    @property
    def available(self) -> bool:
        return self._tv.online

    @property
    def native_value(self) -> str | None:
        return self._tv.home.presence.get("foreground")


class TvInfos(TvEntity, SensorEntity):
    @property
    def native_value(self) -> int:
        return len(self._tv.home.infos.items)
