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
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SklandConfigEntry
from .api import (
    ArknightsRoleData,
    EndfieldOutpostData,
    EndfieldRegionData,
    EndfieldRoleData,
    RoleStatusData,
    SklandRole,
)
from .const import APP_CODE_ARKNIGHTS, APP_CODE_ENDFIELD
from .coordinator import SklandCoordinator
from .entity import SklandRoleEntity


def _iso(dt: datetime | None) -> str | None:
    """Serialize an optional datetime to ISO 8601 string."""
    return dt.isoformat() if dt is not None else None


def _progress_attributes(current: int | None, total: int | None) -> dict[str, Any]:
    """Build extra state attributes for current/total progress sensors."""
    return {
        "max": total,
        "completed": (
            current >= total
            if current is not None and total is not None and total > 0
            else None
        ),
    }


def _arknights_sanity_attrs(
    role: SklandRole, data: ArknightsRoleData
) -> dict[str, Any]:
    """Build extra state attributes for the Arknights sanity sensor."""
    attrs: dict[str, Any] = {
        "game": role.app_code,
        "uid": role.role_id,
        "nickname": data.player_name or role.nickname,
        "level": data.level,
        "server_id": role.server_id,
        "server_name": role.server_name,
        "max_sanity": data.max_sanity,
        "server_sanity": data.server_sanity,
        "is_estimated": data.is_estimated,
        "full_recovery_time": _iso(data.full_recovery_at),
        "last_updated": data.updated_at.isoformat(),
    }
    if data.last_ap_add_at is not None:
        attrs["last_ap_add_time"] = data.last_ap_add_at.isoformat()
    return attrs


def _endfield_sanity_attrs(role: SklandRole, data: EndfieldRoleData) -> dict[str, Any]:
    """Build extra state attributes for the Endfield sanity sensor."""
    attrs: dict[str, Any] = {
        "game": role.app_code,
        "role_id": role.role_id,
        "nickname": data.player_name or role.nickname,
        "authority_level": data.authority_level,
        "exploration_level": data.exploration_level,
        "server_id": role.server_id,
        "server_name": role.server_name,
        "max_sanity": data.max_sanity,
        "server_sanity": data.server_sanity,
        "full_recovery_time": _iso(data.full_recovery_at),
        "last_updated": data.updated_at.isoformat(),
    }
    if data.save_time is not None:
        attrs["save_time"] = data.save_time.isoformat()
    if data.server_time is not None:
        attrs["server_time"] = data.server_time.isoformat()
    return attrs


def _region_dict(region: EndfieldRegionData) -> dict[str, Any]:
    """Convert EndfieldRegionData to an attribute dict."""
    return {
        "region_id": region.region_id,
        "name": region.name,
        "level": region.level,
        "stock_bills": region.stock_bills,
        "stock_bills_max": region.stock_bills_max,
    }


def _outpost_dict(outpost: EndfieldOutpostData) -> dict[str, Any]:
    """Convert EndfieldOutpostData to an attribute dict."""
    return {
        "outpost_id": outpost.outpost_id,
        "region": outpost.region_name,
        "name": outpost.name,
        "level": outpost.level,
        "exp": outpost.exp,
        "exp_to_level_up": outpost.exp_to_level_up,
        "officer_char_ids": outpost.officer_char_ids,
        "stock_bills": outpost.stock_bills,
        "stock_bills_max": outpost.stock_bills_max,
    }


@dataclass(frozen=True, kw_only=True)
class SklandSensorDescription[T: RoleStatusData](SensorEntityDescription):
    """Describe a Skland per-role sensor for a specific game data type."""

    value_fn: Callable[[T], str | int | datetime | None]
    attrs_fn: Callable[[SklandRole, T], dict[str, Any]] | None = None


ARKNIGHTS_SENSOR_DESCRIPTIONS: tuple[
    SklandSensorDescription[ArknightsRoleData], ...
] = (
    # Core & Sanity
    SklandSensorDescription(
        key="player_name",
        translation_key="player_name",
        icon="mdi:account-outline",
        value_fn=lambda data: data.player_name,
        attrs_fn=lambda _role, data: {
            "resume": data.resume,
            "avatar_url": data.avatar_url,
            "secretary_char_id": data.secretary_char_id,
        },
    ),
    SklandSensorDescription(
        key="sanity",
        translation_key="sanity",
        icon="mdi:lightning-bolt",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.sanity,
        attrs_fn=_arknights_sanity_attrs,
    ),
    SklandSensorDescription(
        key="max_sanity",
        translation_key="max_sanity",
        icon="mdi:gauge-full",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.max_sanity,
    ),
    SklandSensorDescription(
        key="sanity_full_recovery_time",
        translation_key="sanity_full_recovery_time",
        icon="mdi:clock-check-outline",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda data: data.full_recovery_at,
    ),
    # Missions & Periodic Rewards
    SklandSensorDescription(
        key="daily_missions",
        translation_key="daily_missions",
        icon="mdi:calendar-today",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.daily_current,
        attrs_fn=lambda _role, data: _progress_attributes(
            data.daily_current, data.daily_total
        ),
    ),
    SklandSensorDescription(
        key="weekly_missions",
        translation_key="weekly_missions",
        icon="mdi:calendar-week",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.weekly_current,
        attrs_fn=lambda _role, data: _progress_attributes(
            data.weekly_current, data.weekly_total
        ),
    ),
    SklandSensorDescription(
        key="annihilation_reward",
        translation_key="annihilation_reward",
        icon="mdi:diamond-stone",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.annihilation_current,
        attrs_fn=lambda _role, data: _progress_attributes(
            data.annihilation_current, data.annihilation_total
        ),
    ),
    SklandSensorDescription(
        key="data_supplement_instrument",
        translation_key="data_supplement_instrument",
        icon="mdi:tower-fire",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.data_supplement_instrument_current,
        attrs_fn=lambda _role, data: _progress_attributes(
            data.data_supplement_instrument_current,
            data.data_supplement_instrument_total,
        ),
    ),
    SklandSensorDescription(
        key="data_supplement_stick",
        translation_key="data_supplement_stick",
        icon="mdi:tower-fire",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.data_supplement_stick_current,
        attrs_fn=lambda _role, data: _progress_attributes(
            data.data_supplement_stick_current,
            data.data_supplement_stick_total,
        ),
    ),
    SklandSensorDescription(
        key="stationary_security_service_reset_time",
        translation_key="stationary_security_service_reset_time",
        icon="mdi:calendar-refresh-outline",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda data: data.sss_reset_at,
    ),
    # RIIC Base & Recruitment
    SklandSensorDescription(
        key="drones",
        translation_key="drones",
        icon="mdi:quadcopter",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.drones,
        attrs_fn=lambda _role, data: {
            "max": data.drones_max,
            "server_value": data.drones_server,
            "full_recovery_time": _iso(data.drones_full_at),
        },
    ),
    SklandSensorDescription(
        key="drones_full_recovery_time",
        translation_key="drones_full_recovery_time",
        icon="mdi:clock-outline",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda data: data.drones_full_at,
    ),
    SklandSensorDescription(
        key="factory_stock",
        translation_key="factory_stock",
        icon="mdi:factory",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.factory_stock,
        attrs_fn=lambda _role, data: _progress_attributes(
            data.factory_stock, data.factory_stock_max
        ),
    ),
    SklandSensorDescription(
        key="trading_post_orders",
        translation_key="trading_post_orders",
        icon="mdi:package-variant-closed",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.trading_post_orders,
        attrs_fn=lambda _role, data: _progress_attributes(
            data.trading_post_orders, data.trading_post_orders_limit
        ),
    ),
    SklandSensorDescription(
        key="dormitory_rested_operators",
        translation_key="dormitory_rested_operators",
        icon="mdi:bed-outline",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.dormitory_rested_operators,
        attrs_fn=lambda _role, data: {
            "total": data.dormitory_total_operators,
            "all_rested": (
                data.dormitory_rested_operators >= data.dormitory_total_operators
                if data.dormitory_rested_operators is not None
                and data.dormitory_total_operators is not None
                and data.dormitory_total_operators > 0
                else None
            ),
        },
    ),
    SklandSensorDescription(
        key="distracted_operators",
        translation_key="distracted_operators",
        icon="mdi:account-alert-outline",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.distracted_operators_count,
        attrs_fn=lambda _role, data: {"operators": list(data.distracted_operators)},
    ),
    SklandSensorDescription(
        key="recruitment_slots_ready",
        translation_key="recruitment_slots_ready",
        icon="mdi:account-search-outline",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.recruitment_slots_ready,
        attrs_fn=lambda _role, data: {
            "total": data.recruitment_slots_total,
            "completed": data.recruitment_completed,
            "idle": data.recruitment_idle,
            "in_progress": data.recruitment_in_progress,
            "next_complete_time": _iso(data.recruitment_next_complete_at),
            "all_complete_time": _iso(data.recruitment_all_complete_at),
        },
    ),
    SklandSensorDescription(
        key="recruitment_completion_time",
        translation_key="recruitment_completion_time",
        icon="mdi:account-clock-outline",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda data: data.recruitment_next_complete_at,
        attrs_fn=lambda _role, data: {
            "all_complete_time": _iso(data.recruitment_all_complete_at),
            "in_progress": data.recruitment_in_progress,
        },
    ),
    SklandSensorDescription(
        key="recruitment_tag_refreshes",
        translation_key="recruitment_tag_refreshes",
        icon="mdi:refresh",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.recruitment_tag_refreshes,
        attrs_fn=lambda _role, data: {
            "max": 3,
            "next_refresh_time": _iso(data.recruitment_next_refresh_at),
        },
    ),
    SklandSensorDescription(
        key="recruitment_refresh_recovery_time",
        translation_key="recruitment_refresh_recovery_time",
        icon="mdi:timer-refresh-outline",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda data: data.recruitment_next_refresh_at,
    ),
    SklandSensorDescription(
        key="training_room_completion_time",
        translation_key="training_room_completion_time",
        icon="mdi:school-outline",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda data: data.training_room_completion_at,
        attrs_fn=lambda _role, data: {
            "state": data.training_room_state,
            "trainee": data.training_room_trainee,
            "target_skill": data.training_room_target_skill,
        },
    ),
    SklandSensorDescription(
        key="reception_room_clues",
        translation_key="reception_room_clues",
        icon="mdi:puzzle-outline",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.reception_room_clues,
        attrs_fn=lambda _role, data: {
            "max": 7,
            "sharing": data.clue_sharing,
            "share_complete_time": _iso(data.clue_share_complete_at),
            "own": data.clue_own,
            "received": data.clue_received,
            "need_receive": data.clue_need_receive,
            "daily_reward": data.clue_daily_reward,
        },
    ),
    SklandSensorDescription(
        key="clue_exchange_completion_time",
        translation_key="clue_exchange_completion_time",
        icon="mdi:handshake-outline",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda data: data.clue_share_complete_at,
        attrs_fn=lambda _role, data: {"sharing": data.clue_sharing},
    ),
    # Doctor Profile & Collection
    SklandSensorDescription(
        key="doctor_level",
        translation_key="doctor_level",
        icon="mdi:shield-star-outline",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.level,
        attrs_fn=lambda _role, data: {
            "exp": data.exp_current,
            "exp_max": data.exp_max,
        },
    ),
    SklandSensorDescription(
        key="main_theme_progress",
        translation_key="main_theme_progress",
        icon="mdi:map-marker-path",
        value_fn=lambda data: data.main_theme_progress,
    ),
    SklandSensorDescription(
        key="hired_operators",
        translation_key="hired_operators",
        icon="mdi:account-group-outline",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.hired_operators,
    ),
    SklandSensorDescription(
        key="outfits",
        translation_key="outfits",
        icon="mdi:tshirt-crew-outline",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.outfits,
    ),
    SklandSensorDescription(
        key="furniture",
        translation_key="furniture",
        icon="mdi:sofa-outline",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.furniture,
    ),
    SklandSensorDescription(
        key="medals",
        translation_key="medals",
        icon="mdi:medal-outline",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.medals,
    ),
    # Subscription & Diagnostics
    SklandSensorDescription(
        key="monthly_card_expiration_time",
        translation_key="monthly_card_expiration_time",
        icon="mdi:card-account-details-star-outline",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda data: data.monthly_card_expiration_at,
    ),
    SklandSensorDescription(
        key="hire_date",
        translation_key="hire_date",
        icon="mdi:calendar-star",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.hire_date,
    ),
    SklandSensorDescription(
        key="last_online_time",
        translation_key="last_online_time",
        icon="mdi:login",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.last_online_at,
    ),
    SklandSensorDescription(
        key="last_sync",
        translation_key="last_sync",
        icon="mdi:sync",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.updated_at,
    ),
)

ENDFIELD_SENSOR_DESCRIPTIONS: tuple[SklandSensorDescription[EndfieldRoleData], ...] = (
    # Core & Sanity
    SklandSensorDescription(
        key="player_name",
        translation_key="player_name",
        icon="mdi:account-outline",
        value_fn=lambda data: data.player_name,
        attrs_fn=lambda _role, data: {"avatar_url": data.avatar_url},
    ),
    SklandSensorDescription(
        key="sanity",
        translation_key="sanity",
        icon="mdi:lightning-bolt",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.sanity,
        attrs_fn=_endfield_sanity_attrs,
    ),
    SklandSensorDescription(
        key="max_sanity",
        translation_key="max_sanity",
        icon="mdi:gauge-full",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.max_sanity,
    ),
    SklandSensorDescription(
        key="sanity_full_recovery_time",
        translation_key="sanity_full_recovery_time",
        icon="mdi:clock-check-outline",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda data: data.full_recovery_at,
    ),
    # Missions & Protocol Pass
    SklandSensorDescription(
        key="daily_activity",
        translation_key="daily_activity",
        icon="mdi:calendar-today",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.daily_activity_current,
        attrs_fn=lambda _role, data: _progress_attributes(
            data.daily_activity_current, data.daily_activity_total
        ),
    ),
    SklandSensorDescription(
        key="weekly_routine",
        translation_key="weekly_routine",
        icon="mdi:calendar-week",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.weekly_routine_current,
        attrs_fn=lambda _role, data: _progress_attributes(
            data.weekly_routine_current, data.weekly_routine_total
        ),
    ),
    SklandSensorDescription(
        key="protocol_pass_level",
        translation_key="protocol_pass_level",
        icon="mdi:medal-outline",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.protocol_pass_level,
        attrs_fn=lambda _role, data: _progress_attributes(
            data.protocol_pass_level, data.protocol_pass_max_level
        ),
    ),
    # Account Progression & Exploration
    SklandSensorDescription(
        key="authority_level",
        translation_key="authority_level",
        icon="mdi:shield-star-outline",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.authority_level,
        attrs_fn=lambda _role, data: {"exp": data.exp},
    ),
    SklandSensorDescription(
        key="exploration_level",
        translation_key="exploration_level",
        icon="mdi:compass-outline",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.exploration_level,
    ),
    SklandSensorDescription(
        key="main_mission",
        translation_key="main_mission",
        icon="mdi:map-marker-path",
        value_fn=lambda data: data.main_mission_description,
        attrs_fn=lambda _role, data: {"mission_id": data.main_mission_id},
    ),
    SklandSensorDescription(
        key="control_nexus_level",
        translation_key="control_nexus_level",
        icon="mdi:space-station",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.control_nexus_level,
        attrs_fn=lambda _role, data: {
            "room_count": len(data.spaceship_rooms),
            "rooms": list(data.spaceship_rooms),
        },
    ),
    SklandSensorDescription(
        key="aurylene",
        translation_key="aurylene",
        icon="mdi:shimmer",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.aurylene,
        attrs_fn=lambda _role, data: {
            "by_region": {region.name: region.aurylene for region in data.regions}
        },
    ),
    SklandSensorDescription(
        key="storage_crates",
        translation_key="storage_crates",
        icon="mdi:treasure-chest-outline",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.storage_crates,
        attrs_fn=lambda _role, data: {
            "piece_count": data.piece_count,
            "blackbox_count": data.blackbox_count,
            "by_region": {
                region.name: region.storage_crates for region in data.regions
            },
        },
    ),
    SklandSensorDescription(
        key="operators",
        translation_key="operators",
        icon="mdi:account-group-outline",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.char_count,
    ),
    SklandSensorDescription(
        key="weapons",
        translation_key="weapons",
        icon="mdi:sword-cross",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.weapon_count,
    ),
    SklandSensorDescription(
        key="archives",
        translation_key="archives",
        icon="mdi:book-open-variant-outline",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.doc_count,
    ),
    SklandSensorDescription(
        key="path_to_glory_medals",
        translation_key="path_to_glory_medals",
        icon="mdi:trophy-outline",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.achieve_count,
    ),
    # Regional & Outpost Totals
    SklandSensorDescription(
        key="regional_stock_bills",
        translation_key="regional_stock_bills",
        icon="mdi:ticket-percent-outline",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.regional_stock_bills,
        attrs_fn=lambda _role, data: {
            **_progress_attributes(
                data.regional_stock_bills, data.regional_stock_bills_max
            ),
            "regions": [_region_dict(region) for region in data.regions],
        },
    ),
    SklandSensorDescription(
        key="outpost_stock_bills",
        translation_key="outpost_stock_bills",
        icon="mdi:store-outline",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.outpost_stock_bills,
        attrs_fn=lambda _role, data: {
            **_progress_attributes(
                data.outpost_stock_bills, data.outpost_stock_bills_max
            ),
            "outpost_count": len(data.outposts),
            "outposts": [_outpost_dict(outpost) for outpost in data.outposts],
        },
    ),
    # Diagnostics
    SklandSensorDescription(
        key="awakening_date",
        translation_key="awakening_date",
        icon="mdi:calendar-star",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.awakening_date,
    ),
    SklandSensorDescription(
        key="last_login_time",
        translation_key="last_login_time",
        icon="mdi:login",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.last_login_time,
    ),
    SklandSensorDescription(
        key="game_save_time",
        translation_key="game_save_time",
        icon="mdi:content-save-outline",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.save_time,
    ),
    SklandSensorDescription(
        key="last_sync",
        translation_key="last_sync",
        icon="mdi:sync",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.updated_at,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SklandConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Skland sensors from a config entry."""
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = []
    known_dynamic_ids: set[str] = set()

    for role in coordinator.roles:
        if role.app_code == APP_CODE_ARKNIGHTS:
            entities.extend(
                SklandRoleSensor(coordinator, role, description, ArknightsRoleData)
                for description in ARKNIGHTS_SENSOR_DESCRIPTIONS
            )
        elif role.app_code == APP_CODE_ENDFIELD:
            entities.extend(
                SklandRoleSensor(coordinator, role, description, EndfieldRoleData)
                for description in ENDFIELD_SENSOR_DESCRIPTIONS
            )

    def _collect_new_endfield_dynamic_entities() -> list[SensorEntity]:
        """Discover per-region and per-outpost sensors from coordinator data."""
        new_entities: list[SensorEntity] = []
        if coordinator.data is None:
            return new_entities
        for role in coordinator.roles:
            if role.app_code != APP_CODE_ENDFIELD:
                continue
            raw = coordinator.data.get(role.role_key)
            if not isinstance(raw, EndfieldRoleData):
                continue
            for region in raw.regions:
                reg_key = f"{role.role_key}:region:{region.region_id}"
                if reg_key not in known_dynamic_ids:
                    known_dynamic_ids.add(reg_key)
                    new_entities.append(
                        EndfieldRegionSensor(
                            coordinator, role, region.region_id, region.name
                        )
                    )
            for outpost in raw.outposts:
                outpost_key = f"{role.role_key}:outpost:{outpost.outpost_id}"
                if outpost_key not in known_dynamic_ids:
                    known_dynamic_ids.add(outpost_key)
                    new_entities.append(
                        EndfieldOutpostSensor(
                            coordinator, role, outpost.outpost_id, outpost.name
                        )
                    )
        return new_entities

    entities.extend(_collect_new_endfield_dynamic_entities())
    async_add_entities(entities)

    @callback
    def _async_check_new_dynamic_entities() -> None:
        if discovered := _collect_new_endfield_dynamic_entities():
            async_add_entities(discovered)

    entry.async_on_unload(
        coordinator.async_add_listener(_async_check_new_dynamic_entities)
    )


class SklandRoleSensor[T: RoleStatusData](SklandRoleEntity[T], SensorEntity):
    """Sensor exposing status metrics for a single bound game role."""

    def __init__(
        self,
        coordinator: SklandCoordinator,
        role: SklandRole,
        description: SklandSensorDescription[T],
        data_type: type[T],
    ) -> None:
        super().__init__(coordinator, role, data_type)
        self.entity_description = description
        self._description = description
        self._attr_unique_id = (
            f"{coordinator.skland_user_id}_{role.app_code}_"
            f"{role.server_id}_{role.role_id}_{description.key}"
        )
        self._sync_from_coordinator()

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


class EndfieldRegionSensor(SklandRoleEntity[EndfieldRoleData], SensorEntity):
    """Dynamic sensor tracking stock bills and progress for one Endfield region."""

    _attr_translation_key = "region_stock_bills"
    _attr_icon = "mdi:map-outline"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        coordinator: SklandCoordinator,
        role: SklandRole,
        region_id: str,
        region_name: str,
    ) -> None:
        super().__init__(coordinator, role, EndfieldRoleData)
        self._region_id = region_id
        self._attr_unique_id = (
            f"{coordinator.skland_user_id}_{role.app_code}_"
            f"{role.server_id}_{role.role_id}_region_{region_id}_stock_bills"
        )
        self._attr_translation_placeholders = {"region": region_name}
        self._sync_from_coordinator()

    def _find_region(self) -> EndfieldRegionData | None:
        data = self._role_data
        if data is None:
            return None
        for region in data.regions:
            if region.region_id == self._region_id:
                return region
        return None

    @property
    def available(self) -> bool:
        """Return True if coordinator and this region's data are available."""
        return super().available and self._find_region() is not None

    def _sync_from_coordinator(self) -> None:
        region = self._find_region()
        if region is None:
            self._attr_native_value = None
            self._attr_extra_state_attributes = {}
            return

        self._attr_native_value = region.stock_bills
        self._attr_extra_state_attributes = {
            "region_id": region.region_id,
            "name": region.name,
            "level": region.level,
            **_progress_attributes(region.stock_bills, region.stock_bills_max),
            "aurylene": region.aurylene,
            "storage_crates": region.storage_crates,
            "piece_count": region.piece_count,
            "blackbox_count": region.blackbox_count,
        }

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        self._sync_from_coordinator()
        super()._handle_coordinator_update()


class EndfieldOutpostSensor(SklandRoleEntity[EndfieldRoleData], SensorEntity):
    """Dynamic sensor tracking stock bills and level for one Endfield outpost."""

    _attr_translation_key = "outpost_stock_bills_item"
    _attr_icon = "mdi:home-city-outline"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        coordinator: SklandCoordinator,
        role: SklandRole,
        outpost_id: str,
        outpost_name: str,
    ) -> None:
        super().__init__(coordinator, role, EndfieldRoleData)
        self._outpost_id = outpost_id
        self._attr_unique_id = (
            f"{coordinator.skland_user_id}_{role.app_code}_"
            f"{role.server_id}_{role.role_id}_outpost_{outpost_id}_stock_bills"
        )
        self._attr_translation_placeholders = {"outpost": outpost_name}
        self._sync_from_coordinator()

    def _find_outpost(self) -> EndfieldOutpostData | None:
        data = self._role_data
        if data is None:
            return None
        for outpost in data.outposts:
            if outpost.outpost_id == self._outpost_id:
                return outpost
        return None

    @property
    def available(self) -> bool:
        """Return True if coordinator and this outpost's data are available."""
        return super().available and self._find_outpost() is not None

    def _sync_from_coordinator(self) -> None:
        outpost = self._find_outpost()
        if outpost is None:
            self._attr_native_value = None
            self._attr_extra_state_attributes = {}
            return

        self._attr_native_value = outpost.stock_bills
        self._attr_extra_state_attributes = {
            "outpost_id": outpost.outpost_id,
            "region_id": outpost.region_id,
            "region": outpost.region_name,
            "name": outpost.name,
            "level": outpost.level,
            "exp": outpost.exp,
            "exp_to_level_up": outpost.exp_to_level_up,
            "officer_char_ids": outpost.officer_char_ids,
            **_progress_attributes(outpost.stock_bills, outpost.stock_bills_max),
        }

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        self._sync_from_coordinator()
        super()._handle_coordinator_update()
