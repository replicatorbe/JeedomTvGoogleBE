"""Page affichée et version de l'application."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import TvConfigEntry
from . import trains as rules
from .entity import RouteEntity, TvEntity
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
            *(
                NextTrain(entry.entry_id, tv, "next_train", ends, section.title)
                for ends, section in tv.boards.sections.items()
            ),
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


class NextTrain(RouteEntity, SensorEntity):
    """Départ prévu du prochain train d'un trajet, même supprimé ; le reste en attributs."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def native_value(self) -> datetime | None:
        state = self._route[1]
        return state.trains[0].time if state and state.trains else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        state = self._route[1]
        if state is None or not state.trains:
            return {}
        train, other = state.trains[0], state.fallback
        return {
            "vehicle": train.vehicle,
            "direction": train.direction,
            "delay": rules.late_minutes(train),
            "canceled": train.canceled,
            "platform": train.platform,
            "platform_changed": train.platform_changed,
            "summary": rules.summary(train),
            "real": train.real.strftime("%H:%M"),
            "arrival": train.arrival.strftime("%H:%M") if train.arrival else "",
            "duration": round(train.duration / 60),
            "transfers": train.transfers,
            "occupancy": train.occupancy,
            "fallback": rules.summary(other) if other else "",
            "fallback_time": other.time.isoformat() if other else None,
            "fallback_vehicle": other.vehicle if other else "",
        }
