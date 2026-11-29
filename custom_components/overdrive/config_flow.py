"""Config flow for BYD OverDrive."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    OverdriveApiClient,
    OverdriveAuthError,
    OverdriveConnectionError,
    OverdriveRateLimitError,
)
from .const import (
    CONF_ACCESS_CODE,
    CONF_NOTIFICATION_POLL_INTERVAL,
    CONF_OFFLINE_GRACE_PERIOD,
    CONF_SCAN_INTERVAL,
    CONF_STREAM_IDLE_TIMEOUT,
    CONF_USE_SSL,
    CONF_VERIFY_SSL,
    DEFAULT_NOTIFICATION_POLL_INTERVAL,
    DEFAULT_OFFLINE_GRACE_PERIOD,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_STREAM_IDLE_TIMEOUT,
    DOMAIN,
    MAX_NOTIFICATION_POLL_INTERVAL,
    MAX_OFFLINE_GRACE_PERIOD,
    MAX_SCAN_INTERVAL,
    MAX_STREAM_IDLE_TIMEOUT,
    MIN_NOTIFICATION_POLL_INTERVAL,
    MIN_OFFLINE_GRACE_PERIOD,
    MIN_SCAN_INTERVAL,
    MIN_STREAM_IDLE_TIMEOUT,
)

_LOGGER = logging.getLogger(__name__)


async def _async_validate_connection(
    hass: HomeAssistant,
    host: str,
    port: int,
    access_code: str,
    use_ssl: bool,
    verify_ssl: bool = True,
) -> tuple[str, dict[str, Any]]:
    """Validate OverDrive connectivity and credentials, returning `(device_id, status)`."""
    session = async_get_clientsession(hass, verify_ssl=verify_ssl)
    client = OverdriveApiClient(
        session=session,
        host=host,
        port=port,
        access_code=access_code,
        use_ssl=use_ssl,
        verify_ssl=verify_ssl,
    )
    await client.async_authenticate(force=True)
    status = await client.async_get_status()
    device_id = str(client.device_id or status.get("deviceId") or host)
    return device_id, status


class OverdriveConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for BYD OverDrive."""

    VERSION = 1

    async def async_step_user(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Handle the initial user setup step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            host = str(user_input[CONF_HOST]).strip()
            port = int(user_input[CONF_PORT])
            access_code = str(user_input[CONF_ACCESS_CODE]).strip()
            use_ssl = bool(user_input.get(CONF_USE_SSL, False))

            try:
                device_id, _ = await _async_validate_connection(
                    hass=self.hass,
                    host=host,
                    port=port,
                    access_code=access_code,
                    use_ssl=use_ssl,
                    verify_ssl=True,
                )
            except OverdriveRateLimitError:
                errors["base"] = "rate_limited"
            except OverdriveAuthError:
                errors["base"] = "invalid_auth"
            except OverdriveConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected exception validating OverDrive config")
                errors["base"] = "unknown"
            else:
                await self.async_set_unique_id(device_id)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"BYD OverDrive ({host})",
                    data={
                        CONF_HOST: host,
                        CONF_PORT: port,
                        CONF_ACCESS_CODE: access_code,
                        CONF_USE_SSL: use_ssl,
                        CONF_VERIFY_SSL: True,
                    },
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_HOST): str,
                vol.Required(CONF_PORT, default=DEFAULT_PORT): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=65535)
                ),
                vol.Required(CONF_ACCESS_CODE): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
                vol.Optional(CONF_USE_SSL, default=False): bool,
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=schema,
            errors=errors,
        )

    async def async_step_reauth(
        self,
        entry_data: Mapping[str, Any],
    ) -> ConfigFlowResult:
        """Handle reauthentication when the OverDrive access token changes."""
        del entry_data
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Confirm new access code during reauthentication."""
        reauth_entry = self._get_reauth_entry()
        errors: dict[str, str] = {}

        if user_input is not None:
            access_code = str(user_input[CONF_ACCESS_CODE]).strip()
            host = str(reauth_entry.data[CONF_HOST])
            port = int(reauth_entry.data.get(CONF_PORT, DEFAULT_PORT))
            use_ssl = bool(reauth_entry.data.get(CONF_USE_SSL, False))
            verify_ssl = bool(reauth_entry.data.get(CONF_VERIFY_SSL, True))

            try:
                await _async_validate_connection(
                    hass=self.hass,
                    host=host,
                    port=port,
                    access_code=access_code,
                    use_ssl=use_ssl,
                    verify_ssl=verify_ssl,
                )
            except OverdriveRateLimitError:
                errors["base"] = "rate_limited"
            except OverdriveAuthError:
                errors["base"] = "invalid_auth"
            except OverdriveConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected exception during OverDrive reauth")
                errors["base"] = "unknown"
            else:
                return self.async_update_reload_and_abort(
                    reauth_entry,
                    data_updates={CONF_ACCESS_CODE: access_code},
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_ACCESS_CODE): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
            }
        )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "host": str(reauth_entry.data[CONF_HOST]),
            },
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OverdriveOptionsFlow:
        """Return the options flow handler for this config entry."""
        del config_entry
        return OverdriveOptionsFlow()


class OverdriveOptionsFlow(OptionsFlow):
    """Handle options for BYD OverDrive."""

    async def async_step_init(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Manage polling interval and stream idle timeout options."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        current_scan = int(
            self.config_entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        )
        current_idle = int(
            self.config_entry.options.get(
                CONF_STREAM_IDLE_TIMEOUT, DEFAULT_STREAM_IDLE_TIMEOUT
            )
        )
        current_notif_poll = int(
            self.config_entry.options.get(
                CONF_NOTIFICATION_POLL_INTERVAL, DEFAULT_NOTIFICATION_POLL_INTERVAL
            )
        )
        current_grace = int(
            self.config_entry.options.get(
                CONF_OFFLINE_GRACE_PERIOD, DEFAULT_OFFLINE_GRACE_PERIOD
            )
        )

        schema = vol.Schema(
            {
                vol.Required(CONF_SCAN_INTERVAL, default=current_scan): vol.All(
                    vol.Coerce(int),
                    vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL),
                ),
                vol.Required(CONF_STREAM_IDLE_TIMEOUT, default=current_idle): vol.All(
                    vol.Coerce(int),
                    vol.Range(min=MIN_STREAM_IDLE_TIMEOUT, max=MAX_STREAM_IDLE_TIMEOUT),
                ),
                vol.Required(
                    CONF_NOTIFICATION_POLL_INTERVAL, default=current_notif_poll
                ): vol.All(
                    vol.Coerce(int),
                    vol.Range(
                        min=MIN_NOTIFICATION_POLL_INTERVAL,
                        max=MAX_NOTIFICATION_POLL_INTERVAL,
                    ),
                ),
                vol.Required(CONF_OFFLINE_GRACE_PERIOD, default=current_grace): vol.All(
                    vol.Coerce(int),
                    vol.Range(
                        min=MIN_OFFLINE_GRACE_PERIOD,
                        max=MAX_OFFLINE_GRACE_PERIOD,
                    ),
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
