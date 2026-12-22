"""Ajout et réglage d'une TV depuis l'interface."""

from __future__ import annotations

import re
import secrets
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_NAME, CONF_PORT
from homeassistant.util import slugify

from .const import CONF_TOKEN, DEFAULT_PORT, DOMAIN

_TOKEN = re.compile(r"[A-Za-z0-9_-]{32,128}")
_PORT = vol.All(vol.Coerce(int), vol.Range(min=1024, max=65535))


class TvMaisonConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def _errors(self, data: dict[str, Any], own_id: str | None = None) -> dict[str, str]:
        others = [entry for entry in self._async_current_entries() if entry.entry_id != own_id]
        if not _TOKEN.fullmatch(data[CONF_TOKEN]):
            return {CONF_TOKEN: "invalid_token"}
        if any(entry.data[CONF_TOKEN] == data[CONF_TOKEN] for entry in others):
            return {CONF_TOKEN: "token_used"}
        if not data[CONF_NAME]:
            return {CONF_NAME: "invalid_name"}
        if any(slugify(entry.data[CONF_NAME]) == slugify(data[CONF_NAME]) for entry in others):
            return {CONF_NAME: "name_used"}
        return {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Nom, clé (une nouvelle est proposée, celle d'une TV existante peut être collée) et port."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {key: value.strip() if isinstance(value, str) else value for key, value in user_input.items()}
            errors = self._errors(data)
            if not errors:
                return self.async_create_entry(title=data[CONF_NAME], data=data)
        known = user_input or {}
        schema = vol.Schema(
            {
                vol.Required(CONF_NAME, default=known.get(CONF_NAME, "TV salon")): str,
                vol.Required(CONF_TOKEN, default=known.get(CONF_TOKEN) or secrets.token_hex(16)): str,
                vol.Required(CONF_PORT, default=known.get(CONF_PORT, DEFAULT_PORT)): _PORT,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Relire ou changer la clé et le port. Le nom, lié au fichier des pages, ne change pas."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**entry.data, **user_input, CONF_TOKEN: user_input[CONF_TOKEN].strip()}
            errors = self._errors(data, entry.entry_id)
            if not errors:
                return self.async_update_reload_and_abort(entry, data=data)
        known = {**entry.data, **(user_input or {})}
        schema = vol.Schema(
            {
                vol.Required(CONF_TOKEN, default=known[CONF_TOKEN]): str,
                vol.Required(CONF_PORT, default=known[CONF_PORT]): _PORT,
            }
        )
        return self.async_show_form(step_id="reconfigure", data_schema=schema, errors=errors)
