"""Binary sensor platform for the Skland integration."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SklandConfigEntry
from .api import ArknightsRoleData, SklandRole
from .const import APP_CODE_ARKNIGHTS
from .coordinator import SklandCoordinator
from .entity import SklandRoleEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SklandConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Skland binary sensors from a config entry."""
    coordinator = entry.runtime_data
    entities: list[BinarySensorEntity] = [
        SklandClueExchangeBinarySensor(coordinator, role)
        for role in coordinator.roles
        if role.app_code == APP_CODE_ARKNIGHTS
    ]
    async_add_entities(entities)


class SklandClueExchangeBinarySensor(
    SklandRoleEntity[ArknightsRoleData], BinarySensorEntity
):
    """Binary sensor indicating whether an Arknights Clue Exchange is active."""

    _attr_translation_key = "clue_exchange_active"
    _attr_device_class = BinarySensorDeviceClass.RUNNING
    _attr_icon = "mdi:handshake-outline"

    def __init__(self, coordinator: SklandCoordinator, role: SklandRole) -> None:
        super().__init__(coordinator, role, ArknightsRoleData)
        self._attr_unique_id = (
            f"{coordinator.skland_user_id}_{role.app_code}_"
            f"{role.server_id}_{role.role_id}_clue_exchange_active"
        )
        self._sync_from_coordinator()

    def _sync_from_coordinator(self) -> None:
        """Sync Clue Exchange active flag and attributes from coordinator data."""
        data = self._role_data
        if data is None:
            self._attr_is_on = None
            self._attr_extra_state_attributes = {}
            return

        self._attr_is_on = data.clue_sharing
        self._attr_extra_state_attributes = {
            "board_count": data.reception_room_clues,
            "share_complete_time": (
                data.clue_share_complete_at.isoformat()
                if data.clue_share_complete_at is not None
                else None
            ),
        }

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        self._sync_from_coordinator()
        super()._handle_coordinator_update()
