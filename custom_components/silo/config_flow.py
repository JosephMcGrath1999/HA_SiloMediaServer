from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import SiloApiClient, SiloApiError, SiloAuthError, SiloConnectionError
from .const import (
    CONF_API_KEY,
    CONF_PROFILE_ID,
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

    def __init__(self) -> None:
        self._pending_config: dict[str, str] = {}
        self._profile_options: dict[str, str] = {}
        self._profile_default: str | None = None
        self._reauth_entry: config_entries.ConfigEntry | None = None
        self._reconfigure_entry: config_entries.ConfigEntry | None = None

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

                self._pending_config = {CONF_URL: url, CONF_API_KEY: api_key}
                self._reauth_entry = None
                return await self._async_discover_profiles()
            except SiloAuthError:
                errors["base"] = "invalid_auth"
            except SiloConnectionError:
                errors["base"] = "cannot_connect"
            except SiloApiError:
                errors["base"] = "api_error"
            except vol.Invalid:
                errors["base"] = "invalid_url"

        return self._show_user_form(errors)

    async def _async_discover_profiles(self):
        client = SiloApiClient(
            async_get_clientsession(self.hass),
            self._pending_config[CONF_URL],
            self._pending_config[CONF_API_KEY],
        )
        response = await client.get_profiles()
        profiles = response.get("items")
        if not isinstance(profiles, list):
            raise SiloApiError("Silo profiles response has no items list")

        self._profile_options = {}
        self._profile_default = None
        for profile in profiles:
            if not isinstance(profile, dict):
                continue
            profile_id = profile.get("id")
            if not isinstance(profile_id, str) or not profile_id:
                continue
            self._profile_options[profile_id] = str(profile.get("name") or profile_id)
            if profile.get("is_primary"):
                self._profile_default = profile_id
        if not self._profile_options:
            if self._reauth_entry is not None:
                return self._show_reauth_form({"base": "no_profiles"})
            if self._reconfigure_entry is not None:
                return self._show_reconfigure_form({"base": "no_profiles"})
            return self._show_user_form({"base": "no_profiles"})
        if len(self._profile_options) == 1:
            profile_id = next(iter(self._profile_options))
            return await self._async_finish_setup(profile_id)
        return await self.async_step_profile()

    async def async_step_profile(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            try:
                return await self._async_finish_setup(user_input[CONF_PROFILE_ID])
            except SiloAuthError:
                return self._show_setup_error("invalid_auth")
            except SiloConnectionError:
                return self._show_setup_error("cannot_connect")
            except SiloApiError:
                return self._show_setup_error("api_error")

        return self.async_show_form(
            step_id="profile",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_PROFILE_ID,
                        default=self._profile_default,
                    ): vol.In(self._profile_options),
                }
            ),
        )

    def _show_user_form(self, errors: dict[str, str]):
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_URL,
                        default=self._pending_config.get(CONF_URL, ""),
                    ): str,
                    vol.Required(
                        CONF_API_KEY,
                        default=self._pending_config.get(CONF_API_KEY, ""),
                    ): str,
                }
            ),
            errors=errors,
        )

    def _show_setup_error(self, error: str):
        if self._reauth_entry is not None:
            return self._show_reauth_form({"base": error})
        if self._reconfigure_entry is not None:
            return self._show_reconfigure_form({"base": error})
        return self._show_user_form({"base": error})

    async def async_step_reauth(self, entry_data: dict[str, Any]):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None):
        errors: dict[str, str] = {}
        entry = self.hass.config_entries.async_get_entry(self.context["entry_id"])

        if user_input is not None and entry:
            try:
                url = normalize_url(user_input[CONF_URL])
                api_key = user_input[CONF_API_KEY].strip()
                self._pending_config = {CONF_URL: url, CONF_API_KEY: api_key}
                self._reauth_entry = entry
                return await self._async_discover_profiles()
            except SiloAuthError:
                errors["base"] = "invalid_auth"
            except SiloConnectionError:
                errors["base"] = "cannot_connect"
            except SiloApiError:
                errors["base"] = "api_error"
            except vol.Invalid:
                errors["base"] = "invalid_url"

        return self._show_reauth_form(errors, entry)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None):
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                url = normalize_url(user_input[CONF_URL])
                api_key = user_input[CONF_API_KEY].strip()
                self._pending_config = {CONF_URL: url, CONF_API_KEY: api_key}
                self._reconfigure_entry = entry
                self._reauth_entry = None
                return await self._async_discover_profiles()
            except SiloAuthError:
                errors["base"] = "invalid_auth"
            except SiloConnectionError:
                errors["base"] = "cannot_connect"
            except SiloApiError:
                errors["base"] = "api_error"
            except vol.Invalid:
                errors["base"] = "invalid_url"
        else:
            self._pending_config = {
                CONF_URL: entry.data[CONF_URL],
                CONF_API_KEY: entry.data[CONF_API_KEY],
            }
            self._reconfigure_entry = entry

        return self._show_reconfigure_form(errors, entry)

    def _show_reconfigure_form(
        self,
        errors: dict[str, str],
        entry: config_entries.ConfigEntry | None = None,
    ):
        entry = entry or self._reconfigure_entry
        data = self._pending_config or (entry.data if entry else {})
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_URL, default=data.get(CONF_URL, "")): str,
                    vol.Required(CONF_API_KEY, default=data.get(CONF_API_KEY, "")): str,
                }
            ),
            errors=errors,
        )

    def _show_reauth_form(
        self,
        errors: dict[str, str],
        entry: config_entries.ConfigEntry | None = None,
    ):
        entry = entry or self._reauth_entry
        data = self._pending_config or (entry.data if entry else {})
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

    async def _async_finish_setup(self, profile_id: str):
        client = SiloApiClient(
            async_get_clientsession(self.hass),
            self._pending_config[CONF_URL],
            self._pending_config[CONF_API_KEY],
            profile_id,
        )
        account = await client.validate_connection()
        if self._reauth_entry is not None:
            return self.async_update_reload_and_abort(
                self._reauth_entry,
                data={**self._pending_config, CONF_PROFILE_ID: profile_id},
            )
        if self._reconfigure_entry is not None:
            return self.async_update_reload_and_abort(
                self._reconfigure_entry,
                data={**self._pending_config, CONF_PROFILE_ID: profile_id},
            )
        title = account.get("display_name") or account.get("username") or "Silo"
        return self.async_create_entry(
            title=f"Silo ({title})",
            data={**self._pending_config, CONF_PROFILE_ID: profile_id},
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
