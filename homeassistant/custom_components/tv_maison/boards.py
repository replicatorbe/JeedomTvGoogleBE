"""Pages `board` d'une TV : trains et météo, recalculés chaque minute."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.util import dt as dt_util

from . import trains as rules
from .changes import Clock
from .const import DATA_TRAINS, SIGNAL_TRAINS
from .irail import Irail
from .layout import Config, ConfigError, Ref, entity_ref, known_keys, limited_list
from .weather import build_weather

_LOGGER = logging.getLogger(__name__)
MAX_SECTIONS = 3
_BLIND = (STATE_UNAVAILABLE, STATE_UNKNOWN)


@dataclass(frozen=True, slots=True)
class Weather:
    entity: str
    city: str = ""
    warning: Ref | None = None
    rain: Ref | None = None


@dataclass(frozen=True, slots=True)
class Board:
    sections: tuple[rules.Section, ...]
    weather: Weather | None


def _weather(raw: Any, where: str) -> Weather | None:
    if raw is None:
        return None
    block = {"entity": raw} if isinstance(raw, str) else raw
    if not isinstance(block, dict):
        raise ConfigError(f"{where} : une entité weather est attendue")
    known_keys(block, {"entity", "city", "warning", "rain"}, where)
    ref = entity_ref(block.get("entity"), where)
    if ref is None or not ref.entity.startswith("weather."):
        raise ConfigError(f"{where} : une entité weather est attendue")
    warning, rain = (entity_ref(block.get(name), f"{where} {name}") for name in ("warning", "rain"))
    return Weather(ref.entity, rules.clean(block.get("city")), warning, rain)


def parse_boards(config: Config) -> dict[str, Board]:
    """Tableaux d'un fichier, par id de page. Lève ConfigError."""
    found = {}
    for page in config.pages:
        if page.board is None:
            continue
        where = f"Page « {page.name} »"
        routes = limited_list(page.board.get("trains"), f"{where} trains", MAX_SECTIONS)
        sections = tuple(rules.parse_section(raw, f"{where}, trajet {rank}") for rank, raw in enumerate(routes, 1))
        if not sections:
            raise ConfigError(f"{where} : « trains » attend 1 à {MAX_SECTIONS} trajets")
        found[page.id] = Board(sections, _weather(page.board.get("weather"), f"{where} weather"))
    return found


class Boards:
    def __init__(self, hass: HomeAssistant, clock: Clock, changed: Callable[[], None]) -> None:
        self._hass = hass
        self._clock = clock
        self._changed = changed
        self._boards: dict[str, Board] = {}
        self._forecasts: dict[str, dict[str, list[dict[str, Any]]]] = {}
        self._built: dict[str, tuple[dict[str, Any], float]] = {}
        self._reading = False
        self._unsubscribe: Callable[[], None] | None = None

    @property
    def _irail(self) -> Irail:
        return self._hass.data[DATA_TRAINS]

    @callback
    def configure(self, boards: dict[str, Board]) -> None:
        self.close()
        self._boards = boards
        self._built = {}
        if boards:
            self._unsubscribe = async_dispatcher_connect(self._hass, SIGNAL_TRAINS, self.refresh)
            self.tick()

    @callback
    def close(self) -> None:
        if self._unsubscribe:
            self._unsubscribe()
            self._unsubscribe = None

    @callback
    def tick(self) -> None:
        for board in self._boards.values():
            for section in board.sections:
                self._irail.poll(section.route)
        if not self._reading and any(board.weather for board in self._boards.values()):
            self._reading = True
            self._hass.async_create_background_task(self._read_forecasts(), "tv_maison météo")
        self.refresh()

    async def _read_forecasts(self) -> None:
        try:
            for entity in {board.weather.entity for board in self._boards.values() if board.weather}:
                self._forecasts[entity] = {kind: await self._forecast(entity, kind) for kind in ("hourly", "daily")}
        finally:
            self._reading = False
        self.refresh()

    async def _forecast(self, entity: str, kind: str) -> list[dict[str, Any]]:
        """Prévisions déjà en mémoire dans Home Assistant. Une intégration peut ne pas offrir cette sorte."""
        try:
            answer = await self._hass.services.async_call(
                "weather",
                "get_forecasts",
                {"entity_id": entity, "type": kind},
                blocking=True,
                return_response=True,
            )
            forecast = answer[entity]["forecast"]
            return [item for item in forecast if isinstance(item, dict)]
        except (HomeAssistantError, KeyError, TypeError) as err:
            _LOGGER.debug("Prévisions « %s » absentes : %s", kind, type(err).__name__)
            return []

    @callback
    def refresh(self) -> None:
        """Recalcule les tableaux ; la TV n'est prévenue que d'un vrai changement."""
        changed = False
        for page_id, board in self._boards.items():
            built = self._build(board)
            if page_id not in self._built or self._built[page_id][0] != built:
                self._built[page_id] = (built, self._clock.tick())
                changed = True
        if changed:
            self._changed()

    @property
    def sections(self) -> dict[tuple[str, str], rules.Section]:
        """Trajets suivis, par gares de départ et d'arrivée."""
        return {
            (section.route.start, section.route.end): section
            for board in self._boards.values()
            for section in board.sections
        }

    def route(self, ends: tuple[str, str]) -> tuple[bool, rules.Overview | None, datetime | None]:
        """Horaires fiables ou non, état d'un trajet et heure de la dernière lecture réussie."""
        section = self.sections.get(ends)
        if section is None:
            return False, None, None
        now = dt_util.now()
        reading = self._irail.reading(section.route)
        state = rules.overview(section, reading, self._irail.incidents, now)
        return rules.fresh(section, reading, now), state, reading.read_at

    @callback
    def refresh_trains(self) -> None:
        for section in self.sections.values():
            self._irail.refresh(section.route)

    def served(self) -> dict[str, dict[str, Any]]:
        return {page_id: built for page_id, (built, _) in self._built.items()}

    def since(self, cursor: float) -> dict[str, dict[str, Any]]:
        return {page_id: built for page_id, (built, at) in self._built.items() if at > cursor}

    def _build(self, board: Board) -> dict[str, Any]:
        now = dt_util.now()
        sections = [
            rules.build_section(rank, section, self._irail.reading(section.route), self._irail.incidents, now)
            for rank, section in enumerate(board.sections, 1)
        ]
        built: dict[str, Any] = {"sections": sections}
        if board.weather:
            built["weather"] = self._weather(board.weather, now)
        return built

    def _weather(self, weather: Weather, now: Any) -> dict[str, Any]:
        state = self._hass.states.get(weather.entity)
        if state is None or state.state in _BLIND:
            return {"note": "Météo indisponible"}
        forecasts = self._forecasts.get(weather.entity, {})
        return build_weather(
            city=weather.city or state.name,
            condition=state.state,
            temperature=state.attributes.get("temperature"),
            hourly=forecasts.get("hourly", []),
            daily=forecasts.get("daily", []),
            rain=self._read(weather.rain),
            warnings=self._read(weather.warning, "warnings"),
            read_at=dt_util.as_local(state.last_reported),
            now=now,
        )

    def _read(self, ref: Ref | None, attribute: str | None = None) -> Any:
        state = self._hass.states.get(ref.entity) if ref else None
        if ref is None or state is None or state.state == STATE_UNAVAILABLE:
            return None
        if name := ref.attribute or attribute:
            return state.attributes.get(name)
        return None if state.state == STATE_UNKNOWN else state.state
