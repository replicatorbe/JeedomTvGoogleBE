"""Port HTTP de l'application : clé, codes d'erreur et forme des réponses du contrat."""

from __future__ import annotations

import hmac
import json
import logging
from typing import Any

import voluptuous as vol
from aiohttp import web
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.exceptions import HomeAssistantError

from .changes import parse_since
from .const import API_PATH, KEY_HEADER, MAX_BODY, VERSION
from .layout import SCHEMA, ActionError
from .television import StateError, Television

_LOGGER = logging.getLogger(__name__)
_ACTIONS = ("ping", "layout", "exec", "changes", "state", "answer", "image")


def _reply(status: int, payload: dict[str, Any]) -> web.Response:
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return web.Response(
        status=status, text=body, content_type="application/json", headers={"Cache-Control": "no-store"}
    )


def _error(status: int, message: str) -> web.Response:
    return _reply(status, {"error": message})


class BadRequest(ValueError):
    """Requête mal formée (HTTP 400) ; message affichable."""


async def _body(request: web.Request, action: str, empty_allowed: bool = False) -> dict[str, Any]:
    if request.method != "POST":
        raise BadRequest(f"{action} attend une requête POST")
    try:
        raw = (await request.read()).strip()
    except web.HTTPRequestEntityTooLarge as err:
        raise BadRequest("Requête trop volumineuse") from err
    if not raw and empty_allowed:
        return {}
    try:
        body = json.loads(raw)
    except ValueError as err:
        raise BadRequest("JSON invalide") from err
    if not isinstance(body, dict):
        raise BadRequest("JSON invalide")
    return body


class TvServer:
    """Un port d'écoute, partagé par toutes les TV qui l'utilisent."""

    def __init__(self, port: int) -> None:
        self.port = port
        self.televisions: dict[str, Television] = {}
        self._runner: web.AppRunner | None = None

    def application(self) -> web.Application:
        app = web.Application(client_max_size=MAX_BODY)
        app.router.add_route("*", API_PATH, self.handle)
        return app

    async def start(self) -> None:
        self._runner = web.AppRunner(self.application(), access_log=None, shutdown_timeout=2)
        await self._runner.setup()
        try:
            await web.TCPSite(self._runner, port=self.port).start()
        except OSError:
            await self.stop()
            raise

    async def stop(self) -> None:
        if self._runner:
            await self._runner.cleanup()
            self._runner = None

    def remove(self, television: Television) -> None:
        self.televisions = {key: other for key, other in self.televisions.items() if other is not television}

    def _television(self, key: str) -> Television | None:
        found = None
        if key and len(key) <= 128:
            for token, television in self.televisions.items():
                if hmac.compare_digest(token.encode(), key.encode(errors="replace")):
                    found = television
        return found

    async def handle(self, request: web.Request) -> web.Response:
        television = self._television((request.headers.get(KEY_HEADER) or request.query.get("key", "")).strip())
        if television is None:
            _LOGGER.debug("Requête refusée depuis %s : clé absente ou inconnue", request.remote)
            return _error(401, "Clé invalide")
        television.mark_seen()
        action = request.query.get("action", "")
        if action not in _ACTIONS:
            return _error(400, "Action inconnue" if action else "Action absente")
        try:
            return await getattr(self, f"_{action}")(request, television)
        except (BadRequest, StateError) as err:
            return _error(400, str(err))
        except ActionError as err:
            return _error(err.code, err.message)
        except Exception:
            _LOGGER.exception("%s : erreur interne pendant « %s »", television.name, action)
            return _error(500, "Erreur interne du serveur")

    async def _ping(self, _request: web.Request, television: Television) -> web.Response:
        # « jeedom » et « plugin » sont les noms du contrat : versions du serveur et de l'intégration.
        tv = {"id": television.id, "name": television.name}
        return _reply(200, {"ok": True, "schema": SCHEMA, "tv": tv, "jeedom": HA_VERSION, "plugin": VERSION})

    async def _layout(self, _request: web.Request, television: Television) -> web.Response:
        return _reply(200, television.layout())

    async def _exec(self, request: web.Request, television: Television) -> web.Response:
        body = await _body(request, "exec")
        for name in ("tile", "action"):
            if not isinstance(body.get(name), str) or not body[name]:
                raise BadRequest(f"Paramètre « {name} » manquant")
        try:
            return _reply(200, await television.execute(body["tile"], body["action"], body.get("value")))
        except (HomeAssistantError, vol.Invalid) as err:
            _LOGGER.error("%s : échec de la tuile %s : %s", television.name, body["tile"], err)
            return _error(500, f"Erreur Home Assistant : {err}")

    async def _changes(self, request: web.Request, television: Television) -> web.Response:
        try:
            since = parse_since(request.query.get("since"))
        except ValueError as err:
            raise BadRequest("Paramètre « since » invalide") from err

        def connected() -> bool:
            return request.transport is not None and not request.transport.is_closing()

        return _reply(200, await television.changes(since, connected))

    async def _state(self, request: web.Request, television: Television) -> web.Response:
        television.apply_state(await _body(request, "state", empty_allowed=True))
        return _reply(200, {"ok": True})

    async def _answer(self, request: web.Request, television: Television) -> web.Response:
        body = await _body(request, "answer")
        question, answer = television.questions.answer(television.id, body.get("ask"), body.get("answer"))
        _LOGGER.info("%s : réponse « %s » à la question %s", television.name, answer, question.token[:8])
        return _reply(200, {"ok": True})

    async def _image(self, request: web.Request, television: Television) -> web.Response:
        picture = television.pictures.get(request.query.get("id", ""))
        if picture is None:
            return _error(404, "Image inconnue ou expirée")
        headers = {"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff"}
        return web.Response(body=picture.content, content_type=picture.mime, headers=headers)
