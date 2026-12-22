"""TV Maison : sert les pages de la maison à l'application Android TV."""

from __future__ import annotations

import zlib
from pathlib import Path

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME, CONF_PORT, Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import slugify

from .const import CONF_TOKEN, DOMAIN, PAGES_DIR
from .server import TvServer
from .television import Television

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR]

type TvConfigEntry = ConfigEntry[Television]


async def async_setup(hass: HomeAssistant, _config: ConfigType) -> bool:
    hass.data[DOMAIN] = {}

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


async def async_setup_entry(hass: HomeAssistant, entry: TvConfigEntry) -> bool:
    name = entry.data[CONF_NAME]
    path = Path(hass.config.path(PAGES_DIR, f"{slugify(name)}.yaml"))
    television = Television(hass, zlib.crc32(entry.entry_id.encode()) & 0x7FFFFFFF, name, path)
    try:
        await television.async_load()
    except HomeAssistantError as err:
        raise ConfigEntryError(str(err)) from err

    servers: dict[int, TvServer] = hass.data[DOMAIN]
    port = entry.data[CONF_PORT]
    server = servers.get(port)
    if server is None:
        server = servers[port] = TvServer(port)
        try:
            await server.start()
        except OSError as err:
            del servers[port]
            television.close()
            raise ConfigEntryNotReady(f"Port {port} indisponible : {err.strerror}") from err
    server.televisions[entry.data[CONF_TOKEN]] = television
    entry.runtime_data = television
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: TvConfigEntry) -> bool:
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    # Par la TV et non par ses réglages : après une reconfiguration, l'entrée contient déjà la nouvelle clé et le
    # nouveau port, et l'ancienne clé doit cesser d'être acceptée.
    servers: dict[int, TvServer] = hass.data[DOMAIN]
    for server in list(servers.values()):
        server.remove(entry.runtime_data)
        if not server.televisions:
            del servers[server.port]
            await server.stop()
    entry.runtime_data.close()
    return True
