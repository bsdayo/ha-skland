"""Shared base entity and device metadata for Skland."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import RoleStatusData, SklandRole
from .const import APP_CODE_ARKNIGHTS, APP_CODE_ENDFIELD, DOMAIN
from .coordinator import SklandCoordinator

_FALLBACK_GAME_NAMES: dict[str, str] = {
    APP_CODE_ARKNIGHTS: "Arknights",
    APP_CODE_ENDFIELD: "Arknights: Endfield",
}


def build_role_device_info(
    coordinator: SklandCoordinator, role: SklandRole
) -> DeviceInfo:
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


class SklandRoleEntity[T: RoleStatusData](CoordinatorEntity[SklandCoordinator]):
    """Base CoordinatorEntity scoped to a single bound Skland game role."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: SklandCoordinator,
        role: SklandRole,
        data_type: type[T],
    ) -> None:
        super().__init__(coordinator)
        self._role = role
        self._data_type = data_type
        self._attr_device_info = build_role_device_info(coordinator, role)

    @property
    def _role_data(self) -> T | None:
        """Return latest typed status snapshot for this role."""
        if self.coordinator.data is None:
            return None
        raw = self.coordinator.data.get(self._role.role_key)
        if not isinstance(raw, self._data_type):
            return None
        return raw

    @property
    def available(self) -> bool:
        """Return True if coordinator and this role's data are available."""
        return super().available and self._role_data is not None
