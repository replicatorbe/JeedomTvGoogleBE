"""Page affichée et version de l'application."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import slugify

from . import TvConfigEntry
from . import trains as rules
from .const import SIGNAL_TRAINS
from .entity import TvEntity
from .presence import WOKE_BY_HOME
from .television import Television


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
            *(NextTrain(entry.entry_id, tv, ends, section.title) for ends, section in tv.boards.sections.items()),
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


class NextTrain(TvEntity, SensorEntity):
    """Départ prévu du prochain train d'un trajet ; retard, voie et suppression en attributs."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    # Un train parti doit laisser la place au suivant, même sans nouvelle lecture d'iRail.
    _attr_should_poll = True

    def __init__(self, entry_id: str, television: Television, ends: tuple[str, str], title: str) -> None:
        super().__init__(entry_id, television, "next_train")
        self._ends = ends
        self._attr_unique_id = f"{entry_id}_next_train_{slugify(' '.join(ends))}"
        self._attr_translation_placeholders = {"route": title}

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_TRAINS, self.async_write_ha_state))

    @property
    def available(self) -> bool:
        return self._tv.boards.next_train(self._ends)[0]

    @property
    def native_value(self) -> datetime | None:
        train = self._tv.boards.next_train(self._ends)[1]
        return train.time if train else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        train = self._tv.boards.next_train(self._ends)[1]
        if train is None:
            return {}
        return {
            "vehicle": train.vehicle,
            "direction": train.direction,
            "delay": rules.late_minutes(train),
            "canceled": train.canceled,
            "platform": train.platform,
            "platform_changed": train.platform_changed,
            "summary": rules.summary(train),
        }
