"""Config flow for the Skland integration."""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import probatio as vol
else:
    try:
        import probatio as vol
    except ImportError:
        import voluptuous as vol

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    QrCodeSelector,
    QrCodeSelectorConfig,
    QrErrorCorrectionLevel,
)

from .api import (
    ScanSession,
    SklandApiError,
    SklandAuthError,
    SklandClient,
    SklandConnectionError,
    SklandRole,
)
from .const import (
    CONF_ACCESS_TOKEN,
    CONF_CRED,
    CONF_CRED_TOKEN,
    CONF_QR_CODE,
    CONF_REFRESH_QR,
    CONF_ROLES,
    CONF_SCAN_INTERVAL,
    CONF_USER_ID,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DOMAIN,
    MAX_SCAN_INTERVAL_MINUTES,
    MIN_SCAN_INTERVAL_MINUTES,
    SCAN_QR_TTL_SECONDS,
)

_LOGGER = logging.getLogger(__name__)


def _build_entry_title(user_id: str, roles: list[SklandRole]) -> str:
    """Pick a concise human-readable entry title from bound roles."""
    for role in roles:
        if role.is_default and role.nickname:
            return f"Skland ({role.nickname})"
    for role in roles:
        if role.nickname:
            return f"Skland ({role.nickname})"
    return f"Skland ({user_id})"


class SklandConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a QR-code config and reauth flow for Skland."""

    VERSION = 1

    def __init__(self) -> None:
        self._scan_session: ScanSession | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> SklandOptionsFlow:
        """Return the options flow handler."""
        return SklandOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle initial QR-code login step."""
        return await self._async_handle_qr_step("user", user_input)

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Initiate re-authentication via QR-code login."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle re-authentication QR-code login step."""
        return await self._async_handle_qr_step("reauth_confirm", user_input)

    async def _async_refresh_qr(
        self, client: SklandClient, errors: dict[str, str]
    ) -> None:
        """Generate a new QR login session, populating errors on failure."""
        try:
            self._scan_session = await client.create_scan_login()
        except SklandConnectionError:
            self._scan_session = None
            errors["base"] = "cannot_connect"
        except Exception:
            _LOGGER.exception("Unexpected error while creating Skland QR login")
            self._scan_session = None
            errors["base"] = "unknown"

    def _show_qr_form(self, step_id: str, errors: dict[str, str]) -> ConfigFlowResult:
        """Render the QR-code login form."""
        if self._scan_session is not None:
            schema = vol.Schema(
                {
                    vol.Optional(CONF_QR_CODE): QrCodeSelector(
                        QrCodeSelectorConfig(
                            data=self._scan_session.scan_url,
                            scale=6,
                            error_correction_level=QrErrorCorrectionLevel.MEDIUM,
                        )
                    ),
                    vol.Optional(CONF_REFRESH_QR, default=False): bool,
                }
            )
        else:
            schema = vol.Schema({})

        return self.async_show_form(
            step_id=step_id,
            data_schema=schema,
            errors=errors,
        )

    async def _async_handle_qr_step(
        self,
        step_id: str,
        user_input: dict[str, Any] | None,
    ) -> ConfigFlowResult:
        """Shared QR login flow for both initial setup and reauth."""
        client = SklandClient(async_get_clientsession(self.hass))
        errors: dict[str, str] = {}

        if (
            user_input is None
            or self._scan_session is None
            or user_input.get(CONF_REFRESH_QR)
        ):
            await self._async_refresh_qr(client, errors)
            return self._show_qr_form(step_id, errors)

        if time.monotonic() - self._scan_session.created_at > SCAN_QR_TTL_SECONDS:
            errors["base"] = "qr_expired"
            await self._async_refresh_qr(client, errors)
            return self._show_qr_form(step_id, errors)

        try:
            scan_status = await client.get_scan_status(self._scan_session.scan_id)
            if scan_status.state == "pending":
                errors["base"] = "qr_not_confirmed"
                return self._show_qr_form(step_id, errors)

            if scan_status.state == "expired" or not scan_status.scan_code:
                errors["base"] = "qr_expired"
                await self._async_refresh_qr(client, errors)
                return self._show_qr_form(step_id, errors)

            creds = await client.login_by_scan_code(scan_status.scan_code)
            roles = await client.get_bindings()
        except SklandConnectionError:
            errors["base"] = "cannot_connect"
            return self._show_qr_form(step_id, errors)
        except SklandAuthError:
            errors["base"] = "invalid_auth"
            await self._async_refresh_qr(client, errors)
            return self._show_qr_form(step_id, errors)
        except SklandApiError:
            _LOGGER.exception("Skland API error during QR login")
            errors["base"] = "cannot_connect"
            await self._async_refresh_qr(client, errors)
            return self._show_qr_form(step_id, errors)
        except Exception:
            _LOGGER.exception("Unexpected error during Skland QR login")
            errors["base"] = "unknown"
            await self._async_refresh_qr(client, errors)
            return self._show_qr_form(step_id, errors)

        if not roles:
            errors["base"] = "no_characters"
            await self._async_refresh_qr(client, errors)
            return self._show_qr_form(step_id, errors)

        entry_data = {
            CONF_ACCESS_TOKEN: creds.access_token,
            CONF_CRED: creds.cred,
            CONF_CRED_TOKEN: creds.cred_token,
            CONF_USER_ID: creds.user_id,
            CONF_ROLES: [role.to_dict() for role in roles],
        }

        await self.async_set_unique_id(creds.user_id)
        if self.source == SOURCE_REAUTH:
            self._abort_if_unique_id_mismatch(reason="reauth_account_mismatch")
            return self.async_update_reload_and_abort(
                self._get_reauth_entry(),
                data=entry_data,
            )

        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=_build_entry_title(creds.user_id, roles),
            data=entry_data,
        )


class SklandOptionsFlow(OptionsFlow):
    """Handle Skland integration options."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Configure polling interval."""
        if user_input is not None:
            return self.async_create_entry(
                title="",
                data={
                    CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                },
            )

        current_interval = self.config_entry.options.get(
            CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_MINUTES
        )
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SCAN_INTERVAL, default=current_interval
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL_MINUTES,
                        max=MAX_SCAN_INTERVAL_MINUTES,
                        step=1,
                        mode=NumberSelectorMode.BOX,
                    )
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
