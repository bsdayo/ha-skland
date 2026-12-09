"""Sensor platform for the Skland integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import SklandConfigEntry
from .api import RoleStatusData, SklandRole
from .const import APP_CODE_ARKNIGHTS, APP_CODE_ENDFIELD, DOMAIN
from .coordinator import SklandCoordinator

_FALLBACK_GAME_NAMES: dict[str, str] = {
    APP_CODE_ARKNIGHTS: "Arknights",
    APP_CODE_ENDFIELD: "Arknights: Endfield",
}


def _sanity_attributes(role: SklandRole, data: RoleStatusData) -> dict[str, Any]:
    """Build extra state attributes for the sanity sensor."""
    attrs: dict[str, Any] = {
        "game": role.app_code,
        "nickname": role.nickname,
        "server_id": role.server_id,
        "server_name": role.server_name,
        "max_sanity": data.max_sanity,
        "server_sanity": data.server_sanity,
        "is_estimated": data.is_estimated,
        "full_recovery_time": (
            data.full_recovery_at.isoformat() if data.full_recovery_at else None
        ),
        "last_updated": data.updated_at.isoformat(),
    }
    if role.app_code == APP_CODE_ARKNIGHTS:
        attrs["uid"] = role.role_id
        if data.last_ap_add_at is not None:
            attrs["last_ap_add_time"] = data.last_ap_add_at.isoformat()
    else:
        attrs["role_id"] = role.role_id
        if data.save_time is not None:
            attrs["save_time"] = data.save_time.isoformat()
        if data.server_time is not None:
            attrs["server_time"] = data.server_time.isoformat()
    return attrs


def _progress_attributes(current: int | None, total: int | None) -> dict[str, Any]:
    """Build extra state attributes for daily/weekly progress sensors."""
    return {
        "max": total,
        "completed": (
            current >= total
            if current is not None and total is not None and total > 0
            else None
        ),
    }


@dataclass(frozen=True, kw_only=True)
class SklandRoleSensorDescription(SensorEntityDescription):
    """Describe a Skland per-role sensor."""

    value_fn: Callable[[RoleStatusData], int | datetime | None]
    attrs_fn: Callable[[SklandRole, RoleStatusData], dict[str, Any]] | None = None


ROLE_SENSOR_DESCRIPTIONS: tuple[SklandRoleSensorDescription, ...] = (
    SklandRoleSensorDescription(
        key="sanity",
        translation_key="sanity",
        icon="mdi:lightning-bolt",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.sanity,
        attrs_fn=_sanity_attributes,
    ),
    SklandRoleSensorDescription(
        key="max_sanity",
        translation_key="max_sanity",
        icon="mdi:gauge-full",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.max_sanity,
    ),
    SklandRoleSensorDescription(
        key="full_recovery_time",
        translation_key="full_recovery_time",
        icon="mdi:clock-check-outline",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda data: data.full_recovery_at,
    ),
    SklandRoleSensorDescription(
        key="daily_progress",
        translation_key="daily_progress",
        icon="mdi:calendar-today",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.daily_current,
        attrs_fn=lambda _role, data: _progress_attributes(
            data.daily_current, data.daily_total
        ),
    ),
    SklandRoleSensorDescription(
        key="weekly_progress",
        translation_key="weekly_progress",
        icon="mdi:calendar-week",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.weekly_current,
        attrs_fn=lambda _role, data: _progress_attributes(
            data.weekly_current, data.weekly_total
        ),
    ),
    SklandRoleSensorDescription(
        key="last_sync",
        translation_key="last_sync",
        icon="mdi:sync",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.updated_at,
    ),
)


def _role_device_info(coordinator: SklandCoordinator, role: SklandRole) -> DeviceInfo:
    """Return service DeviceInfo for a single bound game role."""
    fallback_game = _FALLBACK_GAME_NAMES.get(role.app_code, role.app_code)
    return DeviceInfo(
        identifiers={
            (
                DOMAIN,
                f"{coordinator.skland_user_id}_{role.app_code}_{role.server_id}_{role.role_id}",
            )
        },
        translation_key=role.app_code,
        translation_placeholders={"role_id": role.role_id},
        name=f"{fallback_game} ({role.role_id})",
        manufacturer="Hypergryph",
        model=role.server_name or None,
        serial_number=role.role_id,
        entry_type=DeviceEntryType.SERVICE,
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SklandConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Skland sensors from a config entry."""
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = [
        SklandRoleSensor(coordinator, role, description)
        for role in coordinator.roles
        for description in ROLE_SENSOR_DESCRIPTIONS
    ]
    async_add_entities(entities)


class SklandRoleSensor(CoordinatorEntity[SklandCoordinator], SensorEntity):
    """Sensor exposing sanity, progress, or sync time for a bound game role."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: SklandCoordinator,
        role: SklandRole,
        description: SklandRoleSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._description = description
        self._role = role
        self._attr_unique_id = (
            f"{coordinator.skland_user_id}_{role.app_code}_"
            f"{role.server_id}_{role.role_id}_{description.key}"
        )
        self._attr_device_info = _role_device_info(coordinator, role)
        self._sync_from_coordinator()

    @property
    def _role_data(self) -> RoleStatusData | None:
        """Return latest status snapshot for this role."""
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.get(self._role.role_key)

    @property
    def available(self) -> bool:
        """Return True if coordinator and this role's data are available."""
        return super().available and self._role_data is not None

    def _sync_from_coordinator(self) -> None:
        """Sync native_value and extra_state_attributes from coordinator data."""
        data = self._role_data
        if data is None:
            self._attr_native_value = None
            if self._description.attrs_fn is not None:
                self._attr_extra_state_attributes = {}
            return

        self._attr_native_value = self._description.value_fn(data)
        if self._description.attrs_fn is not None:
            self._attr_extra_state_attributes = self._description.attrs_fn(
                self._role, data
            )

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        self._sync_from_coordinator()
        super()._handle_coordinator_update()
