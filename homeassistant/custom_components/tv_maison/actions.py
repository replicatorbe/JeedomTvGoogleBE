"""Actions Home Assistant : afficher, prévenir, demander, et tenir la barre d'état."""

from __future__ import annotations

import asyncio
import time
from datetime import timedelta
from typing import Any

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util

from . import status as bars
from .const import DATA_QUESTIONS, DOMAIN
from .infos import DEFAULT_VALIDITY, PRIORITIES, make_info
from .layout import fold
from .media import async_picture, async_video
from .orders import CORNERS, NOTIFY_MAX, NOTIFY_MIN, OrderError, clean_id, color, mdi_icon, notify_order
from .questions import Question, clean_answers
from .television import Television

ASK_TIMEOUT = 300
SHOW_DURATION = 30


def _identifier(value: Any) -> str:
    if not (text := clean_id(value)):
        raise vol.Invalid("1 à 64 caractères attendus")
    return text


def _color(value: Any) -> str:
    if not (text := color(value)):
        raise vol.Invalid("couleur #RRGGBB attendue, entre guillemets")
    return text


def _icon(value: Any) -> str:
    if not (text := mdi_icon(value)):
        raise vol.Invalid("icône mdi:nom attendue")
    return text


def _seconds(low: int, high: int) -> vol.All:
    return vol.All(vol.Coerce(float), vol.Range(min=low, max=high), vol.Coerce(int))


_TVS = vol.All(cv.ensure_list, [cv.string], vol.Length(min=1))
_MEDIA = {vol.Optional("image"): cv.string, vol.Optional("video"): cv.string}

SHOW = vol.Schema(
    {
        vol.Required("tv"): _TVS,
        vol.Required("page"): cv.string,
        vol.Optional("duration", default=SHOW_DURATION): _seconds(0, 86400),
    }
)
EXIT = vol.Schema({vol.Required("tv"): _TVS})
NOTIFY = vol.Schema(
    {
        vol.Optional("tv"): _TVS,
        vol.Optional("title"): cv.string,
        vol.Optional("message"): cv.string,
        **_MEDIA,
        vol.Optional("icon"): _icon,
        vol.Optional("icon_color"): _color,
        vol.Optional("corner"): vol.In(CORNERS),
        vol.Optional("duration"): _seconds(NOTIFY_MIN, NOTIFY_MAX),
        vol.Optional("tag"): _identifier,
    }
)
DISMISS = vol.Schema({vol.Optional("tv"): _TVS, vol.Required("tag"): _identifier})
ASK = vol.Schema(
    {
        vol.Optional("tv"): _TVS,
        vol.Optional("title", default=""): cv.string,
        vol.Required("message"): cv.string,
        vol.Required("answers"): cv.ensure_list,
        vol.Optional("timeout", default=ASK_TIMEOUT): _seconds(5, 3600),
        **_MEDIA,
    }
)
SET_INDICATOR = vol.Schema(
    {
        vol.Optional("tv"): _TVS,
        vol.Required("id"): _identifier,
        vol.Optional("icon"): _icon,
        vol.Optional("text"): cv.string,
        **{vol.Optional(name): _color for name in bars.COLORS},
        vol.Optional("shape", default="circle"): vol.In(bars.SHAPES),
        vol.Optional("duration"): vol.All(cv.time_period, cv.positive_timedelta),
    }
)
INFO = vol.Schema(
    {
        vol.Required("tv"): _TVS,
        vol.Optional("title", default=""): cv.string,
        vol.Optional("message", default=""): cv.string,
        vol.Optional("key"): cv.string,
        vol.Optional("priority", default="info"): vol.In(PRIORITIES),
        vol.Optional("page"): cv.string,
        vol.Exclusive("duration", "end"): vol.All(cv.time_period, cv.positive_timedelta),
        vol.Exclusive("until", "end"): cv.time,
    }
)
REMOVE_INFO = vol.Schema({vol.Optional("tv"): _TVS, vol.Required("key"): cv.string})
SLEEP = vol.Schema({vol.Required("tv"): _TVS, vol.Optional("force", default=False): cv.boolean})
REMOVE_INDICATOR = vol.Schema({vol.Optional("tv"): _TVS, vol.Required("id"): _identifier})


@callback
def _televisions(hass: HomeAssistant, wanted: list[str] | None, reachable_only: bool = True) -> list[Television]:
    """TV nommées (nom ou appareil) ; à défaut, toutes celles qui acceptent les diffusions et peuvent les montrer."""
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if wanted is None:
        every = [entry.runtime_data for entry in entries if entry.runtime_data.config.broadcast]
        return [tv for tv in every if tv.reachable or not reachable_only]
    by_name = {fold(entry.runtime_data.name): entry.runtime_data for entry in entries}
    by_entry = {entry.entry_id: entry.runtime_data for entry in entries}
    found: dict[int, Television] = {}
    for name in wanted:
        television = by_name.get(fold(name.strip()))
        if television is None and (device := dr.async_get(hass).async_get(name)):
            television = next((by_entry[key] for domain, key in device.identifiers if key in by_entry), None)
        if television is None:
            raise ServiceValidationError(f"TV « {name} » inconnue ou arrêtée")
        found[television.id] = television
    return list(found.values())


async def _media(hass: HomeAssistant, data: dict[str, Any]) -> tuple[Any, str | None]:
    return await asyncio.gather(async_picture(hass, data.get("image")), async_video(hass, data.get("video")))


@callback
def async_register_actions(hass: HomeAssistant) -> None:
    async def show_page(call: ServiceCall) -> None:
        targets = []
        for tv in _televisions(hass, call.data["tv"]):
            page = tv.config.find_page(call.data["page"])
            if page is None:
                raise ServiceValidationError(f"Page « {call.data['page']} » inconnue sur {tv.name}")
            targets.append((tv, page))
        for tv, page in targets:
            tv.push({"type": "show", "page": page.id, "duration": call.data["duration"]})

    async def leave(call: ServiceCall) -> None:
        for tv in _televisions(hass, call.data["tv"]):
            tv.push({"type": "exit"})

    async def notify(call: ServiceCall) -> None:
        if not any(call.data.get(name) for name in ("title", "message", "image", "video")):
            raise ServiceValidationError("Notification vide : un titre, un message, une image ou une vidéo est attendu")
        targets = _televisions(hass, call.data.get("tv"))
        if not targets:
            return
        picture, video = await _media(hass, call.data)
        if not (picture or video or call.data.get("title") or call.data.get("message")):
            return  # média seul et indisponible : rien à montrer, la raison est au journal
        for tv in targets:
            tv.push(notify_order(call.data, tv.pictures.add(picture) if picture else None, video))

    async def dismiss(call: ServiceCall) -> None:
        for tv in _televisions(hass, call.data.get("tv")):
            tv.push({"type": "dismiss", "target": call.data["tag"]})

    async def ask(call: ServiceCall) -> ServiceResponse:
        try:
            answers = clean_answers(call.data["answers"])
        except OrderError as err:
            raise ServiceValidationError(str(err)) from err
        targets = _televisions(hass, call.data.get("tv"))
        if not targets:
            return {"result": "no_tv", "answer": None, "tv": None}
        picture, video = await _media(hass, call.data)
        return await _ask(hass, targets, call.data, answers, picture, video)

    async def set_indicator(call: ServiceCall) -> None:
        data = call.data
        expires = time.time() + data["duration"].total_seconds() if "duration" in data else None
        item = bars.item(data["id"], data, data["shape"])
        for tv in _televisions(hass, data.get("tv"), reachable_only=False):
            tv.set_indicator(data["id"], item, expires)

    async def remove_indicator(call: ServiceCall) -> None:
        for tv in _televisions(hass, call.data.get("tv"), reachable_only=False):
            tv.remove_indicator(call.data["id"])

    async def info(call: ServiceCall) -> None:
        data = call.data
        now = time.time()
        if "until" in data:
            end = dt_util.now().replace(hour=data["until"].hour, minute=data["until"].minute, second=0, microsecond=0)
            # 07:00 demandé à 23:00 : demain matin.
            until = (end if end.timestamp() > now else end + timedelta(days=1)).timestamp()
        else:
            until = now + (data["duration"].total_seconds() if "duration" in data else DEFAULT_VALIDITY)
        prepared = []
        for tv in _televisions(hass, data["tv"]):
            page = tv.config.find_page(data["page"]) if data.get("page") else None
            if data.get("page") and page is None:
                raise ServiceValidationError(f"Page « {data['page']} » inconnue sur {tv.name}")
            page_id = page.id if page else None
            try:
                item = make_info(data["title"], data["message"], data.get("key"), data["priority"], page_id, until, now)
            except OrderError as err:
                raise ServiceValidationError(str(err)) from err
            prepared.append((tv, item))
        for tv, item in prepared:
            tv.home.add(item)

    async def remove_info(call: ServiceCall) -> None:
        for tv in _televisions(hass, call.data.get("tv"), reachable_only=False):
            tv.home.remove(call.data["key"])

    async def wake(call: ServiceCall) -> None:
        for tv in _televisions(hass, call.data["tv"]):
            await tv.home.async_wake()

    async def sleep(call: ServiceCall) -> None:
        for tv in _televisions(hass, call.data["tv"]):
            await tv.home.async_sleep(call.data["force"])

    register = hass.services.async_register
    register(DOMAIN, "show_page", show_page, SHOW)
    register(DOMAIN, "exit", leave, EXIT)
    register(DOMAIN, "notify", notify, NOTIFY)
    register(DOMAIN, "dismiss", dismiss, DISMISS)
    register(DOMAIN, "ask", ask, ASK, SupportsResponse.ONLY)
    register(DOMAIN, "set_indicator", set_indicator, SET_INDICATOR)
    register(DOMAIN, "info", info, INFO)
    register(DOMAIN, "remove_info", remove_info, REMOVE_INFO)
    register(DOMAIN, "wake", wake, EXIT)
    register(DOMAIN, "sleep", sleep, SLEEP)
    register(DOMAIN, "remove_indicator", remove_indicator, REMOVE_INDICATOR)


async def _ask(
    hass: HomeAssistant,
    targets: list[Television],
    data: dict[str, Any],
    answers: list[str],
    picture: Any,
    video: str | None,
) -> ServiceResponse:
    """Pose la question et attend son issue. Seule l'issue « answered » porte un choix."""
    timeout = data["timeout"]
    outcome: asyncio.Future[dict[str, Any]] = hass.loop.create_future()

    def close_others(extra: dict[str, Any], by: str | None = None) -> None:
        for tv in targets:
            if tv.id in question.targets and tv.name != by:
                tv.push({"type": "ask_close", "ask": question.token, **extra})

    def ended(result: dict[str, Any]) -> None:
        if result["result"] == "answered":
            close_others({"answer": result["answer"], "by": result["tv"]}, result["tv"])
        if not outcome.done():
            outcome.set_result(result)

    deadline = time.time() + timeout
    question = Question(answers, {tv.id: tv.name for tv in targets}, deadline, ended)
    hass.data[DATA_QUESTIONS].open(question)
    order = {
        "type": "ask",
        "ask": question.token,
        "title": data["title"].strip(),
        "message": data["message"].strip(),
        "answers": answers,
        "timeout": timeout,
    }
    if video:
        order["video"] = video
    for tv in targets:
        extra = {"image": tv.pictures.add(picture, timeout)} if picture else {}
        tv.push({**order, **extra}, until=deadline)
    try:
        async with asyncio.timeout(timeout):
            return await asyncio.shield(outcome)
    except TimeoutError:
        question.end("timeout")
        return outcome.result()
    except asyncio.CancelledError:
        # Automatisation arrêtée ou relancée : plus personne n'attend la réponse.
        if not question.ended:
            close_others({})
            question.end("cancelled")
        raise
