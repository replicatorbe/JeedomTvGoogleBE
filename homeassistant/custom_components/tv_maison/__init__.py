"""TV Maison : sert les pages de la maison à l'application Android TV."""

from __future__ import annotations

import asyncio
import zlib
from pathlib import Path

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME, CONF_PORT, Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import slugify

from .actions import async_register_actions
from .const import CONF_TOKEN, DATA_LOCK, DATA_QUESTIONS, DATA_TRAINS, DOMAIN, PAGES_DIR
from .irail import Irail
from .questions import Questions
from .server import TvServer
from .television import Television

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.SENSOR]

STORAGE_VERSION = 1

type TvConfigEntry = ConfigEntry[Television]


async def async_setup(hass: HomeAssistant, _config: ConfigType) -> bool:
    hass.data[DOMAIN] = {}
    hass.data[DATA_QUESTIONS] = Questions()
    hass.data[DATA_LOCK] = asyncio.Lock()
    hass.data[DATA_TRAINS] = Irail(hass)
    async_register_actions(hass)

    async def reload_pages(_call: ServiceCall) -> None:
        errors = []
        for entry in hass.config_entries.async_loaded_entries(DOMAIN):
            try:
                await entry.runtime_data.async_load()
            except HomeAssistantError as err:
                errors.append(str(err))
        if errors:
            raise HomeAssistantError(" ; ".join(errors))

    hass.services.async_register(DOMAIN, "reload", reload_pages, schema=vol.Schema({}))
    return True


def _store(hass: HomeAssistant, entry: TvConfigEntry) -> Store[dict]:
    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")


async def async_remove_entry(hass: HomeAssistant, entry: TvConfigEntry) -> None:
    await _store(hass, entry).async_remove()


async def async_setup_entry(hass: HomeAssistant, entry: TvConfigEntry) -> bool:
    name = entry.data[CONF_NAME]
    path = Path(hass.config.path(PAGES_DIR, f"{slugify(name)}.yaml"))
    tv_id = zlib.crc32(entry.entry_id.encode()) & 0x7FFFFFFF
    television = Television(hass, tv_id, name, path, hass.data[DATA_QUESTIONS], _store(hass, entry))
    try:
        await television.async_start()
    except HomeAssistantError as err:
        raise ConfigEntryError(str(err)) from err

    # Une TV à la fois : les autres ne doivent pas rejoindre un port qui va se révéler occupé, ou en cours de fermeture.
    async with hass.data[DATA_LOCK]:
        servers: dict[int, TvServer] = hass.data[DOMAIN]
        port = entry.data[CONF_PORT]
        server = servers.get(port)
        if server is None:
            server = TvServer(port)
            try:
                await server.start()
            except OSError as err:
                television.close()
                raise ConfigEntryNotReady(f"Port {port} indisponible : {err.strerror}") from err
            servers[port] = server
        server.televisions[entry.data[CONF_TOKEN]] = television
    entry.runtime_data = television
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: TvConfigEntry) -> bool:
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    # Par la TV et non par ses réglages : après une reconfiguration, l'entrée contient déjà la nouvelle clé et le
    # nouveau port, et l'ancienne clé doit cesser d'être acceptée.
    async with hass.data[DATA_LOCK]:
        servers: dict[int, TvServer] = hass.data[DOMAIN]
        for server in list(servers.values()):
            server.remove(entry.runtime_data)
            if not server.televisions:
                del servers[server.port]
                await server.stop()
    entry.runtime_data.close()
    await entry.runtime_data.async_flush()
    return True
