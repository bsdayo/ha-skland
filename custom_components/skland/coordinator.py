"""DataUpdateCoordinator for the Skland integration."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    RoleStatusData,
    SklandApiError,
    SklandAuthError,
    SklandClient,
    SklandConnectionError,
    SklandRole,
)
from .const import (
    CONF_SCAN_INTERVAL,
    CONF_USER_ID,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SklandCoordinatorData:
    """Data snapshot returned by SklandCoordinator."""

    roles: dict[str, RoleStatusData | None]
    last_updated: datetime


class SklandCoordinator(DataUpdateCoordinator[SklandCoordinatorData]):
    """Coordinate polling of all bound game roles for a single Skland account."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: SklandClient,
        roles: list[SklandRole],
    ) -> None:
        self.client = client
        self.roles = roles
        self.skland_user_id: str = str(entry.data[CONF_USER_ID])
        self.device_name: str = entry.title

        scan_interval = entry.options.get(
            CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_MINUTES
        )
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{self.skland_user_id}",
            update_interval=timedelta(minutes=scan_interval),
        )

    async def _async_update_data(self) -> SklandCoordinatorData:
        """Fetch latest status for all bound Arknights and Endfield roles."""
        results: dict[str, RoleStatusData | None] = {}
        failures = 0
        last_error: Exception | None = None

        for role in self.roles:
            try:
                results[role.role_key] = await self.client.get_role_status(role)
            except SklandAuthError as err:
                raise ConfigEntryAuthFailed(str(err)) from err
            except (SklandConnectionError, SklandApiError) as err:
                failures += 1
                last_error = err
                results[role.role_key] = None
                _LOGGER.warning(
                    "Failed to update Skland role %s (%s): %s",
                    role.role_key,
                    role.nickname,
                    err,
                )

        if self.roles and failures == len(self.roles):
            raise UpdateFailed(
                f"Failed to fetch Skland data for all bound roles: {last_error}"
            ) from last_error

        return SklandCoordinatorData(
            roles=results,
            last_updated=datetime.now(tz=UTC),
        )
