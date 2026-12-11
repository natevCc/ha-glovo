"""Config and options flow for the Glovo integration."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers import selector

from . import glovo
from .const import (
    CONF_DEVICE_URN,
    CONF_REFRESH_TOKEN,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)
from .coordinator import GlovoConfigEntry

_REFRESH_TOKEN_SELECTOR = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
)


def _scan_interval_selector() -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=MIN_SCAN_INTERVAL,
            max=MAX_SCAN_INTERVAL,
            step=1,
            mode=selector.NumberSelectorMode.BOX,
            unit_of_measurement="s",
        )
    )


async def _validate_refresh_token(
    hass, refresh_token: str, device_urn: str | None = None
) -> tuple[str | None, str | None]:
    """Validate a refresh token. Returns (token_json, error_code)."""
    try:
        token_json = await hass.async_add_executor_job(
            glovo.build_token_json, refresh_token, device_urn
        )
    except ValueError:
        return None, "invalid_auth"
    except glovo.GlovoApiError as err:
        if err.status in (400, 401, 403):
            return None, "invalid_auth"
        return None, "cannot_connect"
    except Exception:  # noqa: BLE001 - surface any failure as a flow error
        # Do not log exceptions from authentication: they may contain secrets.
        return None, "cannot_connect"
    return token_json, None


class GlovoConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the Glovo config flow."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: GlovoConfigEntry) -> GlovoOptionsFlow:
        """Return the options flow handler."""
        return GlovoOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")

        errors: dict[str, str] = {}
        if user_input is not None:
            token_json, error = await _validate_refresh_token(
                self.hass,
                user_input[CONF_REFRESH_TOKEN],
                user_input.get(CONF_DEVICE_URN),
            )
            if error:
                errors["base"] = error
            else:
                await self.async_set_unique_id(DOMAIN)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title="Glovo",
                    data={CONF_TOKEN: token_json},
                    options={
                        CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                    },
                )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_REFRESH_TOKEN): _REFRESH_TOKEN_SELECTOR,
                    vol.Optional(CONF_DEVICE_URN): _REFRESH_TOKEN_SELECTOR,
                    vol.Required(
                        CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL
                    ): _scan_interval_selector(),
                }
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle re-authentication when the token gets rejected."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask the user for a new refresh token."""
        entry = self._get_reauth_entry()
        device_urn = glovo.parse_token_json(entry.data[CONF_TOKEN]).get(
            CONF_DEVICE_URN, ""
        )
        errors: dict[str, str] = {}
        if user_input is not None:
            device_urn = user_input.get(CONF_DEVICE_URN, device_urn)
            token_json, error = await _validate_refresh_token(
                self.hass, user_input[CONF_REFRESH_TOKEN], device_urn
            )
            if error:
                errors["base"] = error
            else:
                return self.async_update_reload_and_abort(
                    entry,
                    data={**entry.data, CONF_TOKEN: token_json},
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_REFRESH_TOKEN): _REFRESH_TOKEN_SELECTOR,
                    vol.Optional(
                        CONF_DEVICE_URN, default=device_urn
                    ): _REFRESH_TOKEN_SELECTOR,
                }
            ),
            errors=errors,
        )


class GlovoOptionsFlow(OptionsFlow):
    """Handle Glovo options: scan interval and browser session changes."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the options."""
        errors: dict[str, str] = {}
        current_interval = self.config_entry.options.get(
            CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL
        )
        state = glovo.parse_token_json(self.config_entry.data[CONF_TOKEN])
        device_urn = state.get(CONF_DEVICE_URN, "")

        if user_input is not None:
            refresh_token = (user_input.get(CONF_REFRESH_TOKEN) or "").strip()
            device_urn = user_input.get(CONF_DEVICE_URN, device_urn).strip()
            if refresh_token or device_urn != state.get(CONF_DEVICE_URN, ""):
                token_json, error = await _validate_refresh_token(
                    self.hass,
                    refresh_token or state.get(CONF_REFRESH_TOKEN, ""),
                    device_urn,
                )
                if error:
                    errors["base"] = error
                else:
                    self.hass.config_entries.async_update_entry(
                        self.config_entry,
                        data={**self.config_entry.data, CONF_TOKEN: token_json},
                    )
            if not errors:
                return self.async_create_entry(
                    data={CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL])}
                )

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SCAN_INTERVAL, default=current_interval
                    ): _scan_interval_selector(),
                    vol.Optional(CONF_REFRESH_TOKEN): _REFRESH_TOKEN_SELECTOR,
                    vol.Optional(
                        CONF_DEVICE_URN, default=device_urn
                    ): _REFRESH_TOKEN_SELECTOR,
                }
            ),
            errors=errors,
        )
