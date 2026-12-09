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


def _build_role_descriptions(
    app_code: str,
) -> tuple[SklandRoleSensorDescription, ...]:
    """Create localized sensor descriptions for Arknights or Endfield."""
    prefix = "arknights" if app_code == APP_CODE_ARKNIGHTS else "endfield"
    sanity_icon = (
        "mdi:lightning-bolt"
        if app_code == APP_CODE_ARKNIGHTS
        else "mdi:lightning-bolt-circle"
    )
    return (
        SklandRoleSensorDescription(
            key="sanity",
            translation_key=f"{prefix}_sanity",
            icon=sanity_icon,
            state_class=SensorStateClass.MEASUREMENT,
            value_fn=lambda data: data.sanity,
            attrs_fn=_sanity_attributes,
        ),
        SklandRoleSensorDescription(
            key="max_sanity",
            translation_key=f"{prefix}_max_sanity",
            icon="mdi:gauge-full",
            state_class=SensorStateClass.MEASUREMENT,
            value_fn=lambda data: data.max_sanity,
        ),
        SklandRoleSensorDescription(
            key="full_recovery_time",
            translation_key=f"{prefix}_full_recovery_time",
            icon="mdi:clock-check-outline",
            device_class=SensorDeviceClass.TIMESTAMP,
            value_fn=lambda data: data.full_recovery_at,
        ),
        SklandRoleSensorDescription(
            key="daily_progress",
            translation_key=f"{prefix}_daily_progress",
            icon="mdi:calendar-today",
            state_class=SensorStateClass.MEASUREMENT,
            value_fn=lambda data: data.daily_current,
            attrs_fn=lambda _role, data: _progress_attributes(
                data.daily_current, data.daily_total
            ),
        ),
        SklandRoleSensorDescription(
            key="weekly_progress",
            translation_key=f"{prefix}_weekly_progress",
            icon="mdi:calendar-week",
            state_class=SensorStateClass.MEASUREMENT,
            value_fn=lambda data: data.weekly_current,
            attrs_fn=lambda _role, data: _progress_attributes(
                data.weekly_current, data.weekly_total
            ),
        ),
    )


ROLE_DESCRIPTIONS: dict[str, tuple[SklandRoleSensorDescription, ...]] = {
    APP_CODE_ARKNIGHTS: _build_role_descriptions(APP_CODE_ARKNIGHTS),
    APP_CODE_ENDFIELD: _build_role_descriptions(APP_CODE_ENDFIELD),
}


def _account_device_info(coordinator: SklandCoordinator) -> DeviceInfo:
    """Return shared service DeviceInfo for a Skland account."""
    return DeviceInfo(
        identifiers={(DOMAIN, coordinator.skland_user_id)},
        name=coordinator.device_name,
        manufacturer="Hypergryph",
        model="Skland",
        entry_type=DeviceEntryType.SERVICE,
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SklandConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Skland sensors from a config entry."""
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = [SklandLastSyncSensor(coordinator)]

    for role in coordinator.roles:
        descriptions = ROLE_DESCRIPTIONS.get(role.app_code, ())
        for description in descriptions:
            entities.append(SklandRoleSensor(coordinator, role, description))

    async_add_entities(entities)


class SklandRoleSensor(CoordinatorEntity[SklandCoordinator], SensorEntity):
    """Sensor exposing sanity or mission progress for a bound game role."""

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
        self._attr_translation_placeholders = {"nickname": role.nickname}
        self._attr_device_info = _account_device_info(coordinator)
        self._sync_from_coordinator()

    @property
    def _role_data(self) -> RoleStatusData | None:
        """Return latest status snapshot for this role."""
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.roles.get(self._role.role_key)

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


class SklandLastSyncSensor(CoordinatorEntity[SklandCoordinator], SensorEntity):
    """Diagnostic sensor recording the last successful Skland sync timestamp."""

    _attr_has_entity_name = True
    _attr_translation_key = "last_sync"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:sync"

    def __init__(self, coordinator: SklandCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.skland_user_id}_last_sync"
        self._attr_device_info = _account_device_info(coordinator)
        self._sync_from_coordinator()

    def _sync_from_coordinator(self) -> None:
        """Sync last successful coordinator update timestamp."""
        self._attr_native_value = (
            self.coordinator.data.last_updated
            if self.coordinator.data is not None
            else None
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        self._sync_from_coordinator()
        super()._handle_coordinator_update()
