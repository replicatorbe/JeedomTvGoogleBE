"""En ligne, écran allumé, application visible."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import TvConfigEntry
from .entity import RouteEntity, TvEntity


async def async_setup_entry(
    _hass: HomeAssistant, entry: TvConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    tv = entry.runtime_data
    async_add_entities(
        [
            TvOnline(entry.entry_id, tv, "online"),
            TvReported(entry.entry_id, tv, "screen_on"),
            TvReported(entry.entry_id, tv, "visible"),
            TvPresence(entry.entry_id, tv, "in_use"),
            TvPresence(entry.entry_id, tv, "human_took_over"),
            TvPresence(entry.entry_id, tv, "playing"),
            *(
                RouteDisturbed(entry.entry_id, tv, "route_disturbed", ends, section.title)
                for ends, section in tv.boards.sections.items()
            ),
        ]
    )


class TvOnline(TvEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def is_on(self) -> bool:
        return self._tv.online


class TvReported(TvEntity, BinarySensorEntity):
    """Dernier état signalé ; indisponible quand la TV ne répond plus, car il peut être périmé."""

    _fields = {"screen_on": "screenOn", "visible": "visible"}

    @property
    def available(self) -> bool:
        return self._tv.online

    @property
    def is_on(self) -> bool | None:
        return self._tv.reported.get(self._fields[self._key])


class TvPresence(TvEntity, BinarySensorEntity):
    """Mesuré par la TV ; inconnu si la permission correspondante lui manque."""

    _fields = {"in_use": "inUse", "human_took_over": "humanTookOver", "playing": "playing"}

    @property
    def available(self) -> bool:
        return self._tv.online

    @property
    def is_on(self) -> bool | None:
        return self._tv.home.presence.get(self._fields[self._key])


class RouteDisturbed(RouteEntity, BinarySensorEntity):
    """Un train du créneau, pas encore parti, est supprimé ou trop en retard, ou le prochain change de voie."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _unrecorded_attributes = frozenset({"last_update"})

    @property
    def is_on(self) -> bool | None:
        state = self._route[1]
        return state.disturbed if state else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        _, state, read_at = self._route
        if state is None:
            return {}
        return {
            "trains": len(state.trains),
            "delayed": state.late,
            "canceled": state.canceled,
            "delay_max": state.worst,
            "message": " — ".join(state.alerts),
            "last_update": read_at.isoformat() if read_at else None,
        }
