"""The Skland integration."""

from __future__ import annotations

import logging
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import (
    SklandApiError,
    SklandAuthError,
    SklandClient,
    SklandConnectionError,
    SklandCredentials,
    SklandRole,
)
from .const import (
    CONF_ACCESS_TOKEN,
    CONF_CRED,
    CONF_CRED_TOKEN,
    CONF_ROLES,
    CONF_SCAN_INTERVAL,
    CONF_USER_ID,
    DEFAULT_SCAN_INTERVAL_MINUTES,
)
from .coordinator import SklandCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR]

type SklandConfigEntry = ConfigEntry[SklandCoordinator]


def _load_cached_roles(entry: SklandConfigEntry) -> list[SklandRole]:
    """Deserialize cached roles stored in config entry data."""
    roles: list[SklandRole] = []
    for raw in entry.data.get(CONF_ROLES, []):
        if not isinstance(raw, dict):
            continue
        try:
            roles.append(SklandRole.from_dict(raw))
        except (KeyError, ValueError):
            continue
    return roles


async def async_setup_entry(hass: HomeAssistant, entry: SklandConfigEntry) -> bool:
    """Set up Skland from a config entry."""
    credentials = SklandCredentials(
        access_token=str(entry.data.get(CONF_ACCESS_TOKEN, "")),
        cred=str(entry.data.get(CONF_CRED, "")),
        cred_token=str(entry.data.get(CONF_CRED_TOKEN, "")),
        user_id=str(entry.data.get(CONF_USER_ID, "")),
    )

    def _on_credentials_updated(updated: SklandCredentials) -> None:
        """Persist refreshed credentials into the config entry without reloading."""
        new_data = {
            **entry.data,
            CONF_ACCESS_TOKEN: updated.access_token,
            CONF_CRED: updated.cred,
            CONF_CRED_TOKEN: updated.cred_token,
            CONF_USER_ID: updated.user_id,
        }
        if new_data != entry.data:
            hass.config_entries.async_update_entry(entry, data=new_data)

    client = SklandClient(
        async_get_clientsession(hass),
        credentials=credentials,
        on_credentials_updated=_on_credentials_updated,
    )

    cached_roles = _load_cached_roles(entry)
    try:
        live_roles = await client.get_bindings()
    except SklandAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except (SklandConnectionError, SklandApiError) as err:
        if not cached_roles:
            raise ConfigEntryNotReady(
                f"Failed to fetch Skland bound roles: {err}"
            ) from err
        _LOGGER.warning(
            "Unable to refresh Skland role bindings on startup; using cached roles: %s",
            err,
        )
        roles = cached_roles
    else:
        roles = live_roles or cached_roles
        if not roles:
            raise ConfigEntryNotReady(
                "No Arknights or Endfield characters found for this Skland account"
            )
        serialized_roles = [role.to_dict() for role in roles]
        if serialized_roles != entry.data.get(CONF_ROLES):
            hass.config_entries.async_update_entry(
                entry,
                data={**entry.data, CONF_ROLES: serialized_roles},
            )

    coordinator = SklandCoordinator(hass, entry, client, roles)
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_options_updated(hass: HomeAssistant, entry: SklandConfigEntry) -> None:
    """Apply polling interval changes in-place without reloading on token refreshes."""
    coordinator = entry.runtime_data
    new_interval = timedelta(
        minutes=entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_MINUTES)
    )
    if coordinator.update_interval != new_interval:
        coordinator.update_interval = new_interval
        await coordinator.async_request_refresh()


async def async_unload_entry(hass: HomeAssistant, entry: SklandConfigEntry) -> bool:
    """Unload a Skland config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
