"""Lecture d'iRail, partagée par toutes les TV : un trajet n'est lu qu'une fois."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util

from . import trains as rules
from .const import SIGNAL_TRAINS, VERSION

_LOGGER = logging.getLogger(__name__)

API = "https://api.irail.be/v1"
# iRail demande un client nommé. Rien du foyer n'y figure.
HEADERS = {"User-Agent": f"tv_maison/{VERSION} (Home Assistant)", "Accept": "application/json"}
TIMEOUT = 10
MIN_GAP = 0.4
MAX_PAGES = 4
INCIDENTS_SECONDS = 600


class NoRoute(Exception):
    """iRail ne connaît pas ce trajet : réessayer souvent n'y changera rien."""


class Irail:
    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._readings: dict[rules.Route, rules.Reading] = {}
        self._busy: set[rules.Route] = set()
        self._lock = asyncio.Lock()
        self._last_call = 0.0
        self.incidents: list[tuple[str, str]] = []
        self._incidents_at: float | None = None

    def reading(self, route: rules.Route) -> rules.Reading:
        return self._readings.get(route) or rules.Reading()

    @callback
    def poll(self, route: rules.Route) -> None:
        """Relit un trajet si son heure est venue. Sans attendre : le tableau sert ce qu'il sait déjà."""
        if route in self._busy or not rules.due(route, self.reading(route), dt_util.now()):
            return
        self._start(route)

    @callback
    def refresh(self, route: rules.Route) -> None:
        """Relit tout de suite, à la demande."""
        if route not in self._busy and rules.may_force(self.reading(route), dt_util.now()):
            self._start(route)

    @callback
    def _start(self, route: rules.Route) -> None:
        self._busy.add(route)
        self._hass.async_create_background_task(self._read(route), "tv_maison trains")

    async def _read(self, route: rules.Route) -> None:
        now = dt_util.now()
        reading = self.reading(route)
        try:
            found: dict[Any, list[rules.Train]] = {}
            names: tuple[str, ...] = ()
            for rank, slot in enumerate(rules.slots_to_read(route, reading, now)):
                try:
                    found[slot.start], seen = await self._slot(route, slot, now)
                    names = names or seen
                except NoRoute, TimeoutError, aiohttp.ClientError, ValueError:
                    # Le créneau le plus proche fait foi ; le suivant attendra la prochaine lecture.
                    if rank == 0:
                        raise
            self._readings[route] = rules.succeeded(reading, now, found, names)
            await self._read_incidents()
        except NoRoute:
            _LOGGER.warning("Trains : iRail ne connaît pas un trajet demandé ; vérifiez les gares")
            self._readings[route] = rules.failed(reading, now, "Trajet introuvable : vérifiez les gares")
        except (TimeoutError, aiohttp.ClientError, ValueError) as err:
            _LOGGER.debug("Trains : iRail illisible (%s)", type(err).__name__)
            self._readings[route] = rules.failed(reading, now, None)
        except Exception:
            _LOGGER.exception("Trains : lecture impossible")
            self._readings[route] = rules.failed(reading, now, None)
        finally:
            self._busy.discard(route)
            async_dispatcher_send(self._hass, SIGNAL_TRAINS)

    async def _slot(self, route: rules.Route, slot: rules.Slot, now: Any) -> tuple[list[rules.Train], tuple[str, ...]]:
        """Trains d'un créneau. Plusieurs pages si besoin : sur un axe chargé, la première ne rend que des partis."""
        trains: list[rules.Train] = []
        names: tuple[str, ...] = ()
        at = rules.query_from(slot, now)
        for page in range(MAX_PAGES):
            query = {
                "from": route.start,
                "to": route.end,
                "date": at.strftime("%d%m%y"),
                "time": at.strftime("%H%M"),
                "timesel": "departure",
                "alerts": "true",
                "results": str(rules.MAX_TRAINS),
            }
            try:
                got, seen = rules.parse_connections(await self._get("connections", query), slot, now)
            except NoRoute, TimeoutError, aiohttp.ClientError, ValueError:
                if page == 0:
                    raise
                break
            names = names or seen
            before = len(trains)
            trains = rules.merge(trains, got, slot)
            last = max((train.time for train in got), default=at)
            useful = sum(not train.gone(now) for train in trains)
            if len(got) < rules.MAX_TRAINS or len(trains) == before or last <= at or last >= slot.end:
                break
            if useful >= rules.MAX_TRAINS:
                break
            at = last
        return trains, names

    async def _read_incidents(self) -> None:
        if self._incidents_at is not None and time.monotonic() - self._incidents_at < INCIDENTS_SECONDS:
            return
        self._incidents_at = time.monotonic()
        try:
            self.incidents = rules.disturbances(await self._get("disturbances", {}))
        except (NoRoute, TimeoutError, aiohttp.ClientError, ValueError) as err:
            # Un ancien incident ne doit pas rester affiché.
            self.incidents = []
            _LOGGER.debug("Perturbations illisibles (%s)", type(err).__name__)

    async def _get(self, path: str, query: dict[str, str]) -> Any:
        async with self._lock:
            await asyncio.sleep(max(0.0, MIN_GAP - (time.monotonic() - self._last_call)))
            self._last_call = time.monotonic()
        async with (
            asyncio.timeout(TIMEOUT),
            async_get_clientsession(self._hass).get(
                f"{API}/{path}", params={"format": "json", "lang": "fr", **query}, headers=HEADERS
            ) as reply,
        ):
            if reply.status in (400, 404):
                raise NoRoute
            reply.raise_for_status()
            return await reply.json(content_type=None)
