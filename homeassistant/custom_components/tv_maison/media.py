"""Images et vidéos jointes à un message. Un média indisponible n'empêche jamais le message de partir."""

from __future__ import annotations

import asyncio
import logging
import re
import socket
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit

from homeassistant.components import camera, image
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util.network import is_local
from homeassistant.util.yaml import Secrets, load_yaml_dict

from .const import PAGES_DIR, VIDEOS_FILE
from .layout import fold
from .orders import IMAGE_MAX_BYTES, OrderError, Picture, picture

_LOGGER = logging.getLogger(__name__)
_ENTITY = re.compile(r"(camera|image)\.[a-z0-9_]+")
MEDIA_TIMEOUT = 5
VIDEO_SCHEMES = ("rtsp", "rtsps", "http", "https")


def mask(ref: str) -> str:
    """Ce qu'on peut écrire au journal : une adresse est réduite à son hôte, sans identifiants ni paramètres."""
    if "://" not in ref:
        return ref[:100]
    try:
        parts = urlsplit(ref)
        return f"{parts.scheme}://{parts.hostname}/…"
    except ValueError:
        return "(adresse illisible)"


async def async_picture(hass: HomeAssistant, ref: str | None) -> Picture | None:
    """Image d'une caméra, d'une entité image, d'un fichier autorisé ou d'une adresse du réseau local."""
    if not ref:
        return None
    try:
        async with asyncio.timeout(MEDIA_TIMEOUT):
            return picture(await _content(hass, ref.strip()))
    except TimeoutError:
        reason = "pas de réponse à temps"
    except (OrderError, HomeAssistantError) as err:
        reason = str(err)
    except (OSError, ValueError) as err:  # aiohttp.ClientError inclus pour les connexions ; jamais l'adresse complète
        reason = type(err).__name__
    except Exception as err:  # noqa: BLE001 - une caméra tierce peut lever n'importe quoi ; le message doit partir
        reason = type(err).__name__
    _LOGGER.warning("Image %s non jointe : %s", mask(ref), reason)
    return None


async def _content(hass: HomeAssistant, ref: str) -> bytes:
    if match := _ENTITY.fullmatch(ref):
        source = camera if match[1] == "camera" else image
        return (await source.async_get_image(hass, ref, timeout=MEDIA_TIMEOUT)).content
    if ref.startswith(("http://", "https://")):
        return await _download(hass, ref)
    return await hass.async_add_executor_job(_read_file, hass, ref)


def _read_file(hass: HomeAssistant, ref: str) -> bytes:
    path = Path(hass.config.path("www", ref.removeprefix("/local/"))) if ref.startswith("/local/") else Path(ref)
    if not path.is_absolute() or not hass.config.is_allowed_path(str(path)):
        raise OrderError("dossier non autorisé (allowlist_external_dirs)")
    if not path.is_file():
        raise OrderError("fichier absent")
    with path.open("rb") as file:
        return file.read(IMAGE_MAX_BYTES + 1)


async def _download(hass: HomeAssistant, url: str) -> bytes:
    host = urlsplit(url).hostname or ""
    found = await hass.loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    if not found or not all(is_local(ip_address(entry[4][0].split("%")[0])) for entry in found):
        raise OrderError("adresse hors du réseau local")
    session = async_get_clientsession(hass, verify_ssl=False)
    # Pas de redirection : elle pourrait mener hors du réseau local.
    async with session.get(url, allow_redirects=False) as reply:
        if reply.status != 200:
            raise OrderError(f"réponse HTTP {reply.status}")
        content = bytearray()
        async for chunk in reply.content.iter_chunked(65536):
            content += chunk
            if len(content) > IMAGE_MAX_BYTES:
                break
        return bytes(content)


def _video_url(value: object) -> str | None:
    if not isinstance(value, str) or len(value) > 2048 or re.search(r"[\s\x00-\x1f\x7f]", value):
        return None
    try:
        parts = urlsplit(value)
    except ValueError:
        return None
    return value if parts.scheme.lower() in VIDEO_SCHEMES and parts.hostname else None


def _named_videos(hass: HomeAssistant) -> dict[str, object]:
    """Sources nommées, `nom: adresse`. Les adresses peuvent être des `!secret`."""
    path = Path(hass.config.path(PAGES_DIR, VIDEOS_FILE))
    if not path.exists():
        return {}
    videos = load_yaml_dict(str(path), Secrets(Path(hass.config.config_dir)))
    return {fold(str(name)): url for name, url in videos.items()}


async def async_video(hass: HomeAssistant, ref: str | None) -> str | None:
    """Adresse d'un flux : celui d'une caméra, d'une source nommée, ou l'adresse donnée."""
    if not ref:
        return None
    ref = ref.strip()
    try:
        if ref.startswith("camera."):
            async with asyncio.timeout(MEDIA_TIMEOUT):
                url = _video_url(await camera.async_get_stream_source(hass, ref))
        elif "://" in ref:
            url = _video_url(ref)
        else:
            url = _video_url((await hass.async_add_executor_job(_named_videos, hass)).get(fold(ref)))
        reason = "source inconnue ou adresse invalide"
    except Exception as err:  # noqa: BLE001 - même règle que pour une image
        url, reason = None, type(err).__name__
    if url is None:
        _LOGGER.warning("Vidéo %s non jointe : %s", mask(ref), reason)
    return url
