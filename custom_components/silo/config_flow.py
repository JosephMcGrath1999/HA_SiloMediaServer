from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import SiloApiClient, SiloAuthError, SiloConnectionError
from .const import (
    CONF_API_KEY,
    CONF_URL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    OPTION_ENABLE_ADVANCED_PLAYBACK,
    OPTION_ENABLE_CALENDAR,
    OPTION_ENABLE_EXTENDED_DIAGNOSTICS,
    OPTION_ENABLE_RELEASE_NOTIFICATIONS,
    OPTION_SCAN_INTERVAL,
)


def normalize_url(value: str) -> str:
    value = value.strip().rstrip("/")
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise vol.Invalid("Enter a complete HTTP or HTTPS URL")
    return value


class SiloConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                url = normalize_url(user_input[CONF_URL])
                api_key = user_input[CONF_API_KEY].strip()
                if not api_key:
                    raise vol.Invalid("API key is required")

                await self.async_set_unique_id(url.lower())
                self._abort_if_unique_id_configured()

                client = SiloApiClient(async_get_clientsession(self.hass), url, api_key)
                account = await client.validate_connection()
                title = account.get("display_name") or account.get("username") or "Silo"
                return self.async_create_entry(
                    title=f"Silo ({title})",
                    data={CONF_URL: url, CONF_API_KEY: api_key},
                )
            except SiloAuthError:
                errors["base"] = "invalid_auth"
            except SiloConnectionError:
                errors["base"] = "cannot_connect"
            except vol.Invalid:
                errors["base"] = "invalid_url"

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_URL): str,
                    vol.Required(CONF_API_KEY): str,
                }
            ),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None):
        errors: dict[str, str] = {}
        entry = self.hass.config_entries.async_get_entry(self.context["entry_id"])

        if user_input is not None and entry:
            try:
                url = normalize_url(user_input[CONF_URL])
                api_key = user_input[CONF_API_KEY].strip()
                client = SiloApiClient(async_get_clientsession(self.hass), url, api_key)
                await client.validate_connection()
                return self.async_update_reload_and_abort(
                    entry,
                    data={CONF_URL: url, CONF_API_KEY: api_key},
                )
            except SiloAuthError:
                errors["base"] = "invalid_auth"
            except SiloConnectionError:
                errors["base"] = "cannot_connect"
            except vol.Invalid:
                errors["base"] = "invalid_url"

        data = entry.data if entry else {}
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_URL, default=data.get(CONF_URL, "")): str,
                    vol.Required(CONF_API_KEY, default=data.get(CONF_API_KEY, "")): str,
                }
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: config_entries.ConfigEntry):
        return SiloOptionsFlow(config_entry)


class SiloOptionsFlow(config_entries.OptionsFlow):
    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self.config_entry = config_entry

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        options = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        OPTION_SCAN_INTERVAL,
                        default=options.get(OPTION_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                    ): vol.All(vol.Coerce(int), vol.Range(min=10, max=300)),
                    vol.Optional(
                        OPTION_ENABLE_CALENDAR,
                        default=options.get(OPTION_ENABLE_CALENDAR, True),
                    ): bool,
                    vol.Optional(
                        OPTION_ENABLE_RELEASE_NOTIFICATIONS,
                        default=options.get(OPTION_ENABLE_RELEASE_NOTIFICATIONS, False),
                    ): bool,
                    vol.Optional(
                        OPTION_ENABLE_EXTENDED_DIAGNOSTICS,
                        default=options.get(OPTION_ENABLE_EXTENDED_DIAGNOSTICS, False),
                    ): bool,
                    vol.Optional(
                        OPTION_ENABLE_ADVANCED_PLAYBACK,
                        default=options.get(OPTION_ENABLE_ADVANCED_PLAYBACK, False),
                    ): bool,
                }
            ),
        )
