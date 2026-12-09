"""Lightweight async client for Hypergryph & Skland APIs.

Protocol and request-signing flow referenced from
FrostN0v0/nonebot-plugin-skland (MIT License, commit eb485b5c).
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import math
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import urlencode, urlsplit

import aiohttp

from .const import (
    APP_CODE_ARKNIGHTS,
    APP_CODE_ENDFIELD,
    ARKNIGHTS_AP_RECOVERY_SECONDS,
    CODE_LOGIN_REQUIRED,
    CODE_UNAUTHORIZED,
    DEFAULT_USER_AGENT,
    HYPERGRYPH_GEN_SCAN_URL,
    HYPERGRYPH_GRANT_URL,
    HYPERGRYPH_SCAN_STATUS_URL,
    HYPERGRYPH_TOKEN_BY_SCAN_URL,
    REQUEST_TIMEOUT_SECONDS,
    SCAN_STATUS_SCANNED,
    SCAN_STATUS_WAITING,
    SKLAND_APP_CODE,
    SKLAND_ARKNIGHTS_INFO_URL,
    SKLAND_ENDFIELD_DETAIL_URL,
    SKLAND_GENERATE_CRED_URL,
    SKLAND_PLAYER_BINDING_URL,
    SKLAND_REFRESH_TOKEN_URL,
    SKLAND_USER_TEENAGER_URL,
)

_LOGGER = logging.getLogger(__name__)

DEFAULT_HEADERS: dict[str, str] = {
    "User-Agent": DEFAULT_USER_AGENT,
}

AppCode = Literal["arknights", "endfield"]
ScanState = Literal["pending", "confirmed", "expired"]


class SklandError(Exception):
    """Base exception for Skland client errors."""


class SklandConnectionError(SklandError):
    """Raised on network, timeout, or unexpected HTTP payload errors."""


class SklandAuthError(SklandError):
    """Raised when credentials are invalid and cannot be automatically refreshed."""


class SklandApiError(SklandError):
    """Raised on non-auth business errors returned by Skland APIs."""

    def __init__(self, code: int | None, message: str) -> None:
        self.code = code
        super().__init__(f"Skland API error (code={code}): {message}")


class _SklandSignTokenExpiredError(SklandError):
    """Internal signal that cred_token needs refresh (code 10000)."""


class _SklandCredExpiredError(SklandError):
    """Internal signal that cred needs re-grant via access_token (code 10002)."""


@dataclass(frozen=True, slots=True)
class SklandCredentials:
    """Account credentials managed by SklandClient."""

    access_token: str
    cred: str
    cred_token: str
    user_id: str


@dataclass(frozen=True, slots=True)
class ScanSession:
    """Active Hypergryph QR-code login session."""

    scan_id: str
    scan_url: str
    created_at: float


@dataclass(frozen=True, slots=True)
class ScanStatus:
    """Status returned when checking a QR-code login session."""

    state: ScanState
    scan_code: str | None = None
    message: str = ""


@dataclass(frozen=True, slots=True)
class SklandRole:
    """A bound game role discovered under a Skland account."""

    app_code: AppCode
    role_id: str
    server_id: str
    server_name: str
    nickname: str
    is_default: bool = False

    @property
    def role_key(self) -> str:
        """Return a stable unique key for this role."""
        return f"{self.app_code}:{self.server_id}:{self.role_id}"

    def to_dict(self) -> dict[str, Any]:
        """Serialize role to a JSON-safe dict for ConfigEntry storage."""
        return {
            "app_code": self.app_code,
            "role_id": self.role_id,
            "server_id": self.server_id,
            "server_name": self.server_name,
            "nickname": self.nickname,
            "is_default": self.is_default,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SklandRole:
        """Deserialize role from ConfigEntry storage."""
        app_code = data["app_code"]
        if app_code not in (APP_CODE_ARKNIGHTS, APP_CODE_ENDFIELD):
            raise ValueError(f"Unsupported app_code: {app_code}")
        return cls(
            app_code=app_code,
            role_id=str(data["role_id"]),
            server_id=str(data.get("server_id", "")),
            server_name=str(data.get("server_name", "")),
            nickname=str(data.get("nickname", "")),
            is_default=bool(data.get("is_default", False)),
        )


@dataclass(frozen=True, slots=True)
class ArknightsRoleData:
    """Normalized status snapshot for an Arknights role."""

    sanity: int | None
    max_sanity: int | None
    server_sanity: int | None
    is_estimated: bool
    full_recovery_at: datetime | None
    daily_current: int | None
    daily_total: int | None
    weekly_current: int | None
    weekly_total: int | None
    updated_at: datetime
    player_name: str | None = None
    resume: str | None = None
    avatar_url: str | None = None
    secretary_char_id: str | None = None
    level: int | None = None
    exp_current: int | None = None
    exp_max: int | None = None
    main_theme_progress: str | None = None
    hired_operators: int | None = None
    outfits: int | None = None
    furniture: int | None = None
    medals: int | None = None
    monthly_card_expiration_at: datetime | None = None
    hire_date: datetime | None = None
    last_online_at: datetime | None = None
    last_ap_add_at: datetime | None = None
    annihilation_current: int | None = None
    annihilation_total: int | None = None
    data_supplement_instrument_current: int | None = None
    data_supplement_instrument_total: int | None = None
    data_supplement_stick_current: int | None = None
    data_supplement_stick_total: int | None = None
    sss_reset_at: datetime | None = None
    drones: int | None = None
    drones_max: int | None = None
    drones_server: int | None = None
    drones_full_at: datetime | None = None
    factory_stock: int | None = None
    factory_stock_max: int | None = None
    dormitory_rested_operators: int | None = None
    dormitory_total_operators: int | None = None
    distracted_operators_count: int | None = None
    distracted_operators: tuple[str, ...] = ()
    trading_post_orders: int | None = None
    trading_post_orders_limit: int | None = None
    recruitment_slots_ready: int | None = None
    recruitment_slots_total: int | None = None
    recruitment_completed: int | None = None
    recruitment_idle: int | None = None
    recruitment_in_progress: int | None = None
    recruitment_next_complete_at: datetime | None = None
    recruitment_all_complete_at: datetime | None = None
    recruitment_tag_refreshes: int | None = None
    recruitment_next_refresh_at: datetime | None = None
    training_room_completion_at: datetime | None = None
    training_room_state: str = "unbuilt"
    training_room_trainee: str | None = None
    training_room_target_skill: int | None = None
    reception_room_clues: int | None = None
    clue_sharing: bool | None = None
    clue_share_complete_at: datetime | None = None
    clue_own: int | None = None
    clue_received: int | None = None
    clue_need_receive: int | None = None
    clue_daily_reward: bool | None = None


@dataclass(frozen=True, slots=True)
class EndfieldRegionData:
    """Normalized regional progression and stock bills for Endfield."""

    region_id: str
    name: str
    level: int | None
    stock_bills: int | None
    stock_bills_max: int | None
    aurylene: int
    storage_crates: int
    piece_count: int
    blackbox_count: int


@dataclass(frozen=True, slots=True)
class EndfieldOutpostData:
    """Normalized outpost progression and stock bills for Endfield."""

    outpost_id: str
    region_id: str
    region_name: str
    name: str
    level: int | None
    exp: int | None
    exp_to_level_up: int | None
    officer_char_ids: str | None
    stock_bills: int | None
    stock_bills_max: int | None


@dataclass(frozen=True, slots=True)
class EndfieldRoleData:
    """Normalized status snapshot for an Arknights: Endfield role."""

    sanity: int | None
    max_sanity: int | None
    server_sanity: int | None
    full_recovery_at: datetime | None
    daily_activity_current: int | None
    daily_activity_total: int | None
    weekly_routine_current: int | None
    weekly_routine_total: int | None
    updated_at: datetime
    player_name: str | None = None
    avatar_url: str | None = None
    authority_level: int | None = None
    exploration_level: int | None = None
    exp: int | None = None
    main_mission_id: str | None = None
    main_mission_description: str | None = None
    control_nexus_level: int | None = None
    spaceship_rooms: tuple[dict[str, Any], ...] = ()
    aurylene: int | None = None
    storage_crates: int | None = None
    piece_count: int | None = None
    blackbox_count: int | None = None
    char_count: int | None = None
    weapon_count: int | None = None
    doc_count: int | None = None
    achieve_count: int | None = None
    protocol_pass_level: int | None = None
    protocol_pass_max_level: int | None = None
    regional_stock_bills: int | None = None
    regional_stock_bills_max: int | None = None
    regions: tuple[EndfieldRegionData, ...] = ()
    outpost_stock_bills: int | None = None
    outpost_stock_bills_max: int | None = None
    outposts: tuple[EndfieldOutpostData, ...] = ()
    awakening_date: datetime | None = None
    last_login_time: datetime | None = None
    save_time: datetime | None = None
    server_time: datetime | None = None


type RoleStatusData = ArknightsRoleData | EndfieldRoleData


def build_sign_headers(
    cred: str,
    cred_token: str,
    url: str,
    *,
    method: Literal["get", "post"] = "get",
    body: str = "",
    timestamp: int | None = None,
) -> dict[str, str]:
    """Build signed Skland request headers for an exact request URL."""
    ts = str((int(time.time()) - 1) if timestamp is None else timestamp)
    header_ca = {
        "platform": "",
        "timestamp": ts,
        "dId": "",
        "vName": "",
    }
    header_ca_str = json.dumps(header_ca, separators=(",", ":"))
    parsed = urlsplit(url)
    query_or_body = body if method == "post" else parsed.query
    secret = f"{parsed.path}{query_or_body}{ts}{header_ca_str}"
    hex_hmac = hmac.new(
        cred_token.encode("utf-8"),
        secret.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    signature = hashlib.md5(hex_hmac.encode("utf-8")).hexdigest()
    return {
        **DEFAULT_HEADERS,
        "cred": cred,
        "sign": signature,
        **header_ca,
    }


def _as_dict(value: Any) -> dict[str, Any]:
    """Return value if it is a dict, otherwise an empty dict."""
    return value if isinstance(value, dict) else {}


def _parse_optional_int(value: Any) -> int | None:
    """Parse an optional integer value without turning empty strings into 0."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        try:
            return int(stripped)
        except ValueError:
            return None
    return None


def _parse_optional_float(value: Any) -> float | None:
    """Parse an optional finite float value."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else None
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        try:
            parsed = float(stripped)
        except ValueError:
            return None
        return parsed if math.isfinite(parsed) else None
    return None


def _parse_optional_str(value: Any) -> str | None:
    """Return a stripped non-empty string or None."""
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped or None


def _parse_optional_timestamp(value: Any) -> datetime | None:
    """Parse a positive Unix timestamp (seconds) into a UTC datetime."""
    ts = _parse_optional_int(value)
    if ts is None or ts <= 0:
        return None
    try:
        return datetime.fromtimestamp(ts, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None


def _is_expired_message(message: str) -> bool:
    """Detect whether a Hypergryph scan status message indicates expiry."""
    lowered = message.lower()
    return any(token in lowered for token in ("过期", "失效", "expired", "invalid"))


class SklandClient:
    """Async Skland API client with serialized layered credential refresh."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        credentials: SklandCredentials | None = None,
        on_credentials_updated: Callable[[SklandCredentials], None] | None = None,
    ) -> None:
        self._session = session
        self._credentials = credentials
        self._on_credentials_updated = on_credentials_updated
        self._refresh_lock = asyncio.Lock()
        self._timeout = aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_SECONDS)

    @property
    def credentials(self) -> SklandCredentials | None:
        """Return the current credentials."""
        return self._credentials

    def _update_credentials(self, new_creds: SklandCredentials) -> None:
        """Store updated credentials and notify listener if registered."""
        self._credentials = new_creds
        if self._on_credentials_updated is not None:
            self._on_credentials_updated(new_creds)

    async def _request_json(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> tuple[int, dict[str, Any]]:
        """Send an HTTP request and parse its JSON dictionary payload."""
        try:
            async with self._session.request(
                method,
                url,
                headers=headers,
                json=json_body,
                timeout=self._timeout,
            ) as response:
                text = await response.text()
                status_code = response.status
        except (aiohttp.ClientError, TimeoutError) as err:
            raise SklandConnectionError(f"Request failed: {err}") from err

        try:
            payload = json.loads(text)
        except json.JSONDecodeError as err:
            raise SklandConnectionError(
                f"Non-JSON response (HTTP {status_code})"
            ) from err

        if not isinstance(payload, dict):
            raise SklandConnectionError(
                f"Unexpected JSON payload type (HTTP {status_code})"
            )

        return status_code, payload

    # ------------------------------------------------------------------
    # QR-code login & credential exchange
    # ------------------------------------------------------------------

    async def create_scan_login(self) -> ScanSession:
        """Create a new Hypergryph QR-code login session."""
        http_status, payload = await self._request_json(
            "POST",
            HYPERGRYPH_GEN_SCAN_URL,
            headers=DEFAULT_HEADERS,
            json_body={"appCode": SKLAND_APP_CODE},
        )
        if http_status >= 400 or payload.get("status") != 0:
            raise SklandConnectionError(
                f"Failed to create QR login: {payload.get('msg', f'HTTP {http_status}')}"
            )
        data = payload.get("data")
        scan_id = data.get("scanId") if isinstance(data, dict) else None
        if not scan_id:
            raise SklandConnectionError("Missing scanId in QR login response")

        scan_id_str = str(scan_id)
        return ScanSession(
            scan_id=scan_id_str,
            scan_url=f"hypergryph://scan_login?scanId={scan_id_str}",
            created_at=time.monotonic(),
        )

    async def get_scan_status(self, scan_id: str) -> ScanStatus:
        """Check current status of a Hypergryph QR-code login session."""
        url = f"{HYPERGRYPH_SCAN_STATUS_URL}?{urlencode({'scanId': scan_id})}"
        http_status, payload = await self._request_json(
            "GET",
            url,
            headers=DEFAULT_HEADERS,
        )
        if http_status >= 500:
            raise SklandConnectionError(
                f"Scan status server error (HTTP {http_status})"
            )

        status = payload.get("status")
        msg = str(payload.get("msg") or "")
        if status == 0:
            data = payload.get("data")
            scan_code = data.get("scanCode") if isinstance(data, dict) else None
            if not scan_code:
                raise SklandConnectionError("Missing scanCode in scan status response")
            return ScanStatus(state="confirmed", scan_code=str(scan_code))

        if status in (
            SCAN_STATUS_WAITING,
            SCAN_STATUS_SCANNED,
        ) and not _is_expired_message(msg):
            return ScanStatus(state="pending", message=msg)

        return ScanStatus(state="expired", message=msg)

    async def login_by_scan_code(self, scan_code: str) -> SklandCredentials:
        """Exchange a confirmed scanCode for full Skland credentials."""
        http_status, payload = await self._request_json(
            "POST",
            HYPERGRYPH_TOKEN_BY_SCAN_URL,
            headers=DEFAULT_HEADERS,
            json_body={"scanCode": scan_code},
        )
        if http_status >= 400 or payload.get("status") != 0:
            raise SklandAuthError(
                f"Failed to exchange scanCode: {payload.get('msg', f'HTTP {http_status}')}"
            )
        data = payload.get("data")
        access_token = data.get("token") if isinstance(data, dict) else None
        if not access_token:
            raise SklandAuthError("Missing access token in scanCode response")

        return await self.authenticate_with_access_token(str(access_token))

    async def _get_grant_code(self, access_token: str) -> str:
        """Exchange a Hypergryph access token for a Skland OAuth2 grant code."""
        http_status, payload = await self._request_json(
            "POST",
            HYPERGRYPH_GRANT_URL,
            headers=DEFAULT_HEADERS,
            json_body={
                "appCode": SKLAND_APP_CODE,
                "token": access_token,
                "type": 0,
            },
        )
        if http_status >= 400 or payload.get("status") != 0:
            raise SklandAuthError(
                f"Failed to obtain grant code: {payload.get('msg', f'HTTP {http_status}')}"
            )
        data = payload.get("data")
        code = data.get("code") if isinstance(data, dict) else None
        if not code:
            raise SklandAuthError("Missing grant code in OAuth2 response")
        return str(code)

    async def _generate_cred_by_code(
        self, grant_code: str
    ) -> tuple[str, str, str | None]:
        """Exchange an OAuth2 grant code for Skland cred, sign token, and userId."""
        http_status, payload = await self._request_json(
            "POST",
            SKLAND_GENERATE_CRED_URL,
            headers=DEFAULT_HEADERS,
            json_body={"code": grant_code, "kind": 1},
        )
        biz_code = payload.get("code")
        biz_status = payload.get("status")
        if (
            http_status >= 400
            or (biz_code is not None and biz_code != 0)
            or (biz_status is not None and biz_status != 0)
        ):
            msg = payload.get("message") or payload.get("msg") or f"HTTP {http_status}"
            raise SklandAuthError(f"Failed to generate Skland cred: {msg}")

        data = payload.get("data")
        if not isinstance(data, dict) or not data.get("cred") or not data.get("token"):
            raise SklandAuthError("Incomplete cred payload from Skland")

        user_id = str(data["userId"]) if data.get("userId") else None
        return str(data["cred"]), str(data["token"]), user_id

    async def _call_refresh_token(self, cred: str) -> str:
        """Refresh the signing cred_token using an existing cred."""
        http_status, payload = await self._request_json(
            "GET",
            SKLAND_REFRESH_TOKEN_URL,
            headers={**DEFAULT_HEADERS, "cred": cred},
        )
        biz_code = payload.get("code")
        biz_status = payload.get("status")
        if (
            http_status in (401, 403)
            or biz_code in (CODE_UNAUTHORIZED, CODE_LOGIN_REQUIRED)
            or (biz_code is not None and biz_code != 0)
            or (biz_status is not None and biz_status != 0)
        ):
            raise _SklandCredExpiredError("cred refresh rejected")
        if http_status >= 400:
            raise SklandConnectionError(f"Token refresh HTTP error: {http_status}")

        data = payload.get("data")
        token = data.get("token") if isinstance(data, dict) else None
        if not token:
            raise _SklandCredExpiredError("Missing token in refresh response")
        return str(token)

    async def authenticate_with_access_token(
        self, access_token: str
    ) -> SklandCredentials:
        """Obtain fresh Skland credentials from a Hypergryph access token."""
        grant_code = await self._get_grant_code(access_token)
        cred, cred_token, user_id = await self._generate_cred_by_code(grant_code)
        temp_creds = SklandCredentials(
            access_token=access_token,
            cred=cred,
            cred_token=cred_token,
            user_id=user_id or "",
        )
        self._credentials = temp_creds

        if not user_id:
            resolved_user_id = await self._fetch_user_id()
            temp_creds = replace(temp_creds, user_id=resolved_user_id)

        self._update_credentials(temp_creds)
        return temp_creds

    # ------------------------------------------------------------------
    # Signed requests & layered credential refresh
    # ------------------------------------------------------------------

    async def _execute_signed_get(
        self, url: str, creds: SklandCredentials
    ) -> dict[str, Any]:
        """Perform a single signed GET request and classify Skland response codes."""
        headers = build_sign_headers(creds.cred, creds.cred_token, url, method="get")
        http_status, payload = await self._request_json("GET", url, headers=headers)

        biz_code = payload.get("code")
        if biz_code == CODE_UNAUTHORIZED:
            raise _SklandSignTokenExpiredError("Skland sign token expired")
        if biz_code == CODE_LOGIN_REQUIRED:
            raise _SklandCredExpiredError("Skland cred expired")
        if biz_code is not None and biz_code != 0:
            msg = str(payload.get("message") or payload.get("msg") or "Unknown error")
            raise SklandApiError(biz_code, msg)

        if http_status == 401:
            raise _SklandSignTokenExpiredError("HTTP 401 unauthorized")
        if http_status >= 400:
            raise SklandConnectionError(f"Skland request failed (HTTP {http_status})")

        data = payload.get("data")
        if not isinstance(data, dict):
            raise SklandConnectionError(
                "Unexpected Skland response: missing data object"
            )
        return data

    async def _refresh_sign_token(self, failed_creds: SklandCredentials) -> None:
        """Serialize cred_token refresh, falling back to full re-grant if needed."""
        async with self._refresh_lock:
            if self._credentials is not None and self._credentials != failed_creds:
                return
            try:
                new_token = await self._call_refresh_token(failed_creds.cred)
            except _SklandCredExpiredError:
                _LOGGER.debug(
                    "Skland cred_token refresh rejected; falling back to access_token re-grant"
                )
                await self._refresh_full_credentials_locked(failed_creds)
                return

            updated = replace(failed_creds, cred_token=new_token)
            self._update_credentials(updated)
            _LOGGER.debug("Refreshed Skland signing token successfully")

    async def _refresh_full_credentials(self, failed_creds: SklandCredentials) -> None:
        """Serialize full cred re-grant using the saved access_token."""
        async with self._refresh_lock:
            if self._credentials is not None and self._credentials != failed_creds:
                return
            await self._refresh_full_credentials_locked(failed_creds)

    async def _refresh_full_credentials_locked(
        self, failed_creds: SklandCredentials
    ) -> None:
        """Perform full cred re-grant while holding _refresh_lock."""
        if not failed_creds.access_token:
            raise SklandAuthError("Cannot refresh expired cred without access token")
        grant_code = await self._get_grant_code(failed_creds.access_token)
        cred, cred_token, user_id = await self._generate_cred_by_code(grant_code)
        updated = SklandCredentials(
            access_token=failed_creds.access_token,
            cred=cred,
            cred_token=cred_token,
            user_id=user_id or failed_creds.user_id,
        )
        self._update_credentials(updated)
        _LOGGER.debug("Refreshed Skland cred using saved access token")

    async def _request_signed_get(self, url: str) -> dict[str, Any]:
        """Send a signed GET request with automatic layered credential refresh."""
        if self._credentials is None:
            raise SklandAuthError("Skland client has no credentials")

        snapshot = self._credentials
        try:
            return await self._execute_signed_get(url, snapshot)
        except _SklandSignTokenExpiredError:
            await self._refresh_sign_token(snapshot)
            after_token_refresh = self._credentials
            assert after_token_refresh is not None
            try:
                return await self._execute_signed_get(url, after_token_refresh)
            except (_SklandSignTokenExpiredError, _SklandCredExpiredError):
                await self._refresh_full_credentials(after_token_refresh)
        except _SklandCredExpiredError:
            await self._refresh_full_credentials(snapshot)

        assert self._credentials is not None
        try:
            return await self._execute_signed_get(url, self._credentials)
        except (_SklandSignTokenExpiredError, _SklandCredExpiredError) as err:
            raise SklandAuthError("Skland authentication failed after refresh") from err

    # ------------------------------------------------------------------
    # Account identity, bindings, and game queries
    # ------------------------------------------------------------------

    async def _fetch_user_id(self) -> str:
        """Fetch Skland userId via the teenager info endpoint."""
        data = await self._request_signed_get(SKLAND_USER_TEENAGER_URL)
        teenager = data.get("teenager")
        user_id = teenager.get("userId") if isinstance(teenager, dict) else None
        if not user_id:
            raise SklandAuthError("Unable to resolve Skland userId")
        return str(user_id)

    async def get_bindings(self) -> list[SklandRole]:
        """Fetch all available Arknights and Endfield roles bound to this account."""
        data = await self._request_signed_get(SKLAND_PLAYER_BINDING_URL)
        apps = data.get("list")
        if not isinstance(apps, list):
            return []

        roles: list[SklandRole] = []
        for app in apps:
            if not isinstance(app, dict):
                continue
            app_code = app.get("appCode")
            binding_list = app.get("bindingList")
            if not isinstance(binding_list, list):
                continue
            default_uid = app.get("defaultUid")

            if app_code == APP_CODE_ARKNIGHTS:
                for char in binding_list:
                    if not isinstance(char, dict) or char.get("isDelete"):
                        continue
                    uid = str(char.get("uid") or "").strip()
                    if not uid:
                        continue
                    roles.append(
                        SklandRole(
                            app_code=APP_CODE_ARKNIGHTS,
                            role_id=uid,
                            server_id=str(char.get("channelMasterId") or ""),
                            server_name=str(char.get("channelName") or ""),
                            nickname=str(char.get("nickName") or uid),
                            is_default=bool(char.get("isDefault"))
                            or (default_uid == uid),
                        )
                    )
            elif app_code == APP_CODE_ENDFIELD:
                for char in binding_list:
                    if not isinstance(char, dict) or char.get("isDelete"):
                        continue
                    char_roles = char.get("roles")
                    if not isinstance(char_roles, list):
                        continue
                    has_role_default = any(
                        isinstance(item, dict) and item.get("isDefault")
                        for item in char_roles
                    )
                    use_parent_default = (
                        not has_role_default
                        and default_uid == char.get("uid")
                        and len(char_roles) == 1
                    )
                    for role in char_roles:
                        if not isinstance(role, dict) or role.get("isBanned"):
                            continue
                        role_id = str(role.get("roleId") or "").strip()
                        server_id = str(role.get("serverId") or "").strip()
                        if not role_id or not server_id:
                            continue
                        roles.append(
                            SklandRole(
                                app_code=APP_CODE_ENDFIELD,
                                role_id=role_id,
                                server_id=server_id,
                                server_name=str(role.get("serverName") or ""),
                                nickname=str(role.get("nickname") or role_id),
                                is_default=bool(role.get("isDefault"))
                                or use_parent_default,
                            )
                        )

        return roles

    async def get_role_status(self, role: SklandRole) -> RoleStatusData:
        """Fetch sanity and routine status for a bound game role."""
        if role.app_code == APP_CODE_ARKNIGHTS:
            return await self.get_arknights_status(role.role_id)
        if role.app_code == APP_CODE_ENDFIELD:
            return await self.get_endfield_status(role.role_id, role.server_id)
        raise SklandError(f"Unsupported app_code: {role.app_code}")

    async def get_arknights_status(self, uid: str) -> ArknightsRoleData:
        """Fetch Arknights sanity, routine, base, recruit, and weekly progress."""
        url = f"{SKLAND_ARKNIGHTS_INFO_URL}?{urlencode({'uid': uid})}"
        data = await self._request_signed_get(url)
        now = datetime.now(tz=UTC)
        now_ts = now.timestamp()

        status = _as_dict(data.get("status"))
        ap = _as_dict(status.get("ap"))

        server_sanity = _parse_optional_int(ap.get("current"))
        max_sanity = _parse_optional_int(ap.get("max"))
        last_ap_add_at = _parse_optional_timestamp(ap.get("lastApAddTime"))
        complete_ts = _parse_optional_int(ap.get("completeRecoveryTime"))

        sanity: int | None = server_sanity
        is_estimated = False
        if (
            server_sanity is not None
            and max_sanity is not None
            and server_sanity < max_sanity
            and complete_ts is not None
            and complete_ts > 0
        ):
            if now_ts >= complete_ts:
                sanity = max_sanity
            else:
                estimated = max_sanity - math.ceil(
                    (complete_ts - now_ts) / ARKNIGHTS_AP_RECOVERY_SECONDS
                )
                sanity = min(max(estimated, server_sanity), max_sanity)
            is_estimated = sanity != server_sanity

        full_recovery_at: datetime | None = None
        if (
            complete_ts is not None
            and complete_ts > 0
            and (
                server_sanity is None
                or max_sanity is None
                or server_sanity < max_sanity
            )
        ):
            full_recovery_at = _parse_optional_timestamp(complete_ts)

        routine = _as_dict(data.get("routine"))
        daily = _as_dict(routine.get("daily"))
        weekly = _as_dict(routine.get("weekly"))

        campaign = _as_dict(data.get("campaign"))
        campaign_reward = _as_dict(campaign.get("reward"))

        tower = _as_dict(data.get("tower"))
        tower_reward = _as_dict(tower.get("reward"))
        tower_higher = _as_dict(tower_reward.get("higherItem"))
        tower_lower = _as_dict(tower_reward.get("lowerItem"))

        char_info_map = _as_dict(data.get("charInfoMap"))
        char_name_map: dict[str, str] = {}
        for char_id, info in char_info_map.items():
            info_dict = _as_dict(info)
            char_name = info_dict.get("name")
            if isinstance(char_name, str) and char_name:
                char_name_map[str(char_id)] = char_name

        building = _as_dict(data.get("building"))

        # Drones (labor)
        labor = _as_dict(building.get("labor"))
        labor_value = _parse_optional_int(labor.get("value"))
        labor_max = _parse_optional_int(labor.get("maxValue"))
        labor_remain = _parse_optional_int(labor.get("remainSecs"))
        labor_updated = _parse_optional_int(labor.get("lastUpdateTime"))
        drones: int | None = labor_value
        drones_full_at: datetime | None = None
        if labor_value is not None and labor_max is not None:
            if labor_value >= labor_max:
                drones = labor_value
            elif labor_remain is not None and labor_remain <= 0:
                drones = labor_max
            elif (
                labor_remain is not None
                and labor_remain > 0
                and labor_updated is not None
                and labor_updated > 0
            ):
                elapsed = max(0.0, now_ts - labor_updated)
                secs_per_drone = labor_remain / (labor_max - labor_value)
                estimated_drones = int(labor_value + elapsed / secs_per_drone)
                drones = min(max(estimated_drones, labor_value), labor_max)
                drones_full_at = _parse_optional_timestamp(labor_updated + labor_remain)

        # Tired operators
        tired_raw = building.get("tiredChars")
        tired_operators_count: int | None = None
        tired_names: list[str] = []
        if isinstance(tired_raw, list):
            tired_operators_count = len(tired_raw)
            for item in tired_raw:
                item_dict = _as_dict(item)
                char_id = str(item_dict.get("charId") or "")
                if char_id:
                    tired_names.append(char_name_map.get(char_id, char_id))

        # Trading posts
        tradings_raw = building.get("tradings")
        trading_stock: int | None = None
        trading_stock_limit: int | None = None
        if isinstance(tradings_raw, list) and tradings_raw:
            stock_sum = 0
            limit_sum = 0
            for item in tradings_raw:
                item_dict = _as_dict(item)
                stock_list = item_dict.get("stock")
                if isinstance(stock_list, list):
                    stock_sum += len(stock_list)
                slot_limit = _parse_optional_int(item_dict.get("stockLimit"))
                if slot_limit is not None:
                    limit_sum += slot_limit
            trading_stock = stock_sum
            trading_stock_limit = limit_sum

        # Factories (manufactures)
        manufactures_raw = building.get("manufactures")
        formula_map = _as_dict(data.get("manufactureFormulaInfoMap"))
        factory_stock: int | None = None
        factory_stock_max: int | None = None
        if isinstance(manufactures_raw, list) and manufactures_raw:
            f_stock_sum = 0
            f_max_sum = 0
            has_factory_calc = False
            for manu in manufactures_raw:
                manu_dict = _as_dict(manu)
                formula_id = str(manu_dict.get("formulaId") or "")
                formula = _as_dict(formula_map.get(formula_id))
                weight = _parse_optional_int(formula.get("weight"))
                cost_point = _parse_optional_int(formula.get("costPoint"))
                capacity = _parse_optional_int(manu_dict.get("capacity"))
                complete = _parse_optional_int(manu_dict.get("complete"))
                remain = _parse_optional_int(manu_dict.get("remain"))
                complete_work_ts = _parse_optional_int(
                    manu_dict.get("completeWorkTime")
                )
                speed = _parse_optional_float(manu_dict.get("speed"))
                if (
                    weight is None
                    or weight <= 0
                    or capacity is None
                    or complete is None
                ):
                    continue
                has_factory_calc = True
                slot_max = capacity // weight
                f_max_sum += slot_max
                target_total = (
                    min(complete + remain, slot_max) if remain is not None else slot_max
                )
                if complete_work_ts is not None and complete_work_ts > 0:
                    if now_ts >= complete_work_ts:
                        f_stock_sum += target_total
                    elif (
                        cost_point is not None
                        and cost_point > 0
                        and speed is not None
                        and speed > 0
                    ):
                        cost_time = cost_point / speed
                        rem_items = math.ceil((complete_work_ts - now_ts) / cost_time)
                        estimated_done = target_total - rem_items
                        f_stock_sum += min(max(estimated_done, complete), slot_max)
                    else:
                        f_stock_sum += min(complete, slot_max)
                else:
                    f_stock_sum += min(complete, slot_max)
            if has_factory_calc:
                factory_stock = f_stock_sum
                factory_stock_max = f_max_sum

        # Dormitories (rested operators)
        dormitories_raw = building.get("dormitories")
        dormitory_rested: int | None = None
        dormitory_total: int | None = None
        if isinstance(dormitories_raw, list) and dormitories_raw:
            rested_cnt = 0
            total_cnt = 0
            for dorm in dormitories_raw:
                dorm_dict = _as_dict(dorm)
                dorm_level = _parse_optional_int(dorm_dict.get("level")) or 1
                comfort = _parse_optional_int(dorm_dict.get("comfort")) or 0
                chars = dorm_dict.get("chars")
                if not isinstance(chars, list):
                    continue
                ap_gain_rate = 1.5 + dorm_level * 0.1 + 0.0004 * comfort * 100
                for char in chars:
                    char_dict = _as_dict(char)
                    total_cnt += 1
                    ap_val = _parse_optional_int(char_dict.get("ap"))
                    last_add = _parse_optional_int(char_dict.get("lastApAddTime"))
                    if ap_val is None or last_add is None:
                        continue
                    time_diff = max(0.0, now_ts - last_add)
                    ap_now = min(ap_val + time_diff * ap_gain_rate, 8640000)
                    if ap_now >= 8640000:
                        rested_cnt += 1
            dormitory_rested = rested_cnt
            dormitory_total = total_cnt

        # Open recruitment slots
        recruits_raw = data.get("recruit")
        recruit_ready: int | None = None
        recruit_total: int | None = None
        recruit_completed: int | None = None
        recruit_idle: int | None = None
        recruit_in_progress: int | None = None
        recruit_next_complete_at: datetime | None = None
        recruit_all_complete_at: datetime | None = None
        if isinstance(recruits_raw, list) and recruits_raw:
            idle_cnt = 0
            completed_cnt = 0
            in_progress_cnt = 0
            future_finish_ts: list[int] = []
            for slot in recruits_raw:
                slot_dict = _as_dict(slot)
                slot_state = _parse_optional_int(slot_dict.get("state"))
                finish_ts = _parse_optional_int(slot_dict.get("finishTs"))
                if slot_state == 1:
                    idle_cnt += 1
                elif slot_state == 3 or (
                    slot_state == 2
                    and finish_ts is not None
                    and finish_ts > 0
                    and finish_ts <= now_ts
                ):
                    completed_cnt += 1
                elif slot_state == 2:
                    in_progress_cnt += 1
                    if finish_ts is not None and finish_ts > now_ts:
                        future_finish_ts.append(finish_ts)
            recruit_total = len(recruits_raw)
            recruit_idle = idle_cnt
            recruit_completed = completed_cnt
            recruit_in_progress = in_progress_cnt
            recruit_ready = idle_cnt + completed_cnt
            if future_finish_ts:
                recruit_next_complete_at = _parse_optional_timestamp(
                    min(future_finish_ts)
                )
                recruit_all_complete_at = _parse_optional_timestamp(
                    max(future_finish_ts)
                )

        # HR office tag refresh count
        hire = _as_dict(building.get("hire"))
        recruit_refresh_count = _parse_optional_int(hire.get("refreshCount"))
        recruit_next_refresh_at = (
            _parse_optional_timestamp(hire.get("completeWorkTime"))
            if recruit_refresh_count is not None and recruit_refresh_count < 3
            else None
        )

        # Training room
        training = _as_dict(building.get("training"))
        training_state = "unbuilt"
        training_complete_at: datetime | None = None
        training_trainee: str | None = None
        training_target_skill: int | None = None
        if training:
            trainee = _as_dict(training.get("trainee"))
            trainee_char_id = str(trainee.get("charId") or "")
            raw_skill = _parse_optional_int(trainee.get("targetSkill"))
            if trainee_char_id and raw_skill is not None and raw_skill >= 0:
                training_trainee = char_name_map.get(trainee_char_id, trainee_char_id)
                training_target_skill = raw_skill + 1
                remain_secs = _parse_optional_int(training.get("remainSecs"))
                training_updated = _parse_optional_int(training.get("lastUpdateTime"))
                if (
                    remain_secs is not None
                    and remain_secs > 0
                    and training_updated is not None
                    and training_updated > 0
                ):
                    training_state = "training"
                    training_complete_at = _parse_optional_timestamp(
                        training_updated + remain_secs
                    )
                else:
                    training_state = "completed"
            else:
                training_state = "idle"

        # Reception room (clues)
        meeting = _as_dict(building.get("meeting"))
        clue = _as_dict(meeting.get("clue"))
        clue_board_count: int | None = None
        clue_sharing: bool | None = None
        clue_share_complete_at: datetime | None = None
        clue_own: int | None = None
        clue_received: int | None = None
        clue_need_receive: int | None = None
        clue_daily_reward: bool | None = None
        if clue:
            board = clue.get("board")
            if isinstance(board, list):
                clue_board_count = len(board)
            if isinstance(clue.get("sharing"), bool):
                clue_sharing = clue["sharing"]
            if clue_sharing:
                clue_share_complete_at = _parse_optional_timestamp(
                    clue.get("shareCompleteTime")
                )
            clue_own = _parse_optional_int(clue.get("own"))
            clue_received = _parse_optional_int(clue.get("received"))
            clue_need_receive = _parse_optional_int(clue.get("needReceive"))
            if isinstance(clue.get("dailyReward"), bool):
                clue_daily_reward = clue["dailyReward"]

        avatar = _as_dict(status.get("avatar"))
        secretary = _as_dict(status.get("secretary"))
        exp = _as_dict(status.get("exp"))
        medal = _as_dict(data.get("medal"))
        furniture_obj = _as_dict(building.get("furniture"))
        furniture_count = _parse_optional_int(
            status.get("furnitureCnt")
        ) or _parse_optional_int(furniture_obj.get("total"))

        return ArknightsRoleData(
            sanity=sanity,
            max_sanity=max_sanity,
            server_sanity=server_sanity,
            is_estimated=is_estimated,
            full_recovery_at=full_recovery_at,
            daily_current=_parse_optional_int(daily.get("current")),
            daily_total=_parse_optional_int(daily.get("total")),
            weekly_current=_parse_optional_int(weekly.get("current")),
            weekly_total=_parse_optional_int(weekly.get("total")),
            updated_at=now,
            player_name=_parse_optional_str(status.get("name")),
            resume=_parse_optional_str(status.get("resume")),
            avatar_url=_parse_optional_str(avatar.get("url")),
            secretary_char_id=_parse_optional_str(secretary.get("charId")),
            level=_parse_optional_int(status.get("level")),
            exp_current=_parse_optional_int(exp.get("current")),
            exp_max=_parse_optional_int(exp.get("max")),
            main_theme_progress=_parse_optional_str(status.get("mainStageProgress")),
            hired_operators=_parse_optional_int(status.get("charCnt")),
            outfits=_parse_optional_int(status.get("skinCnt")),
            furniture=furniture_count,
            medals=_parse_optional_int(medal.get("total")),
            monthly_card_expiration_at=_parse_optional_timestamp(
                status.get("subscriptionEnd")
            ),
            hire_date=_parse_optional_timestamp(status.get("registerTs")),
            last_online_at=_parse_optional_timestamp(status.get("lastOnlineTs")),
            last_ap_add_at=last_ap_add_at,
            annihilation_current=_parse_optional_int(campaign_reward.get("current")),
            annihilation_total=_parse_optional_int(campaign_reward.get("total")),
            data_supplement_instrument_current=_parse_optional_int(
                tower_higher.get("current")
            ),
            data_supplement_instrument_total=_parse_optional_int(
                tower_higher.get("total")
            ),
            data_supplement_stick_current=_parse_optional_int(
                tower_lower.get("current")
            ),
            data_supplement_stick_total=_parse_optional_int(tower_lower.get("total")),
            sss_reset_at=_parse_optional_timestamp(tower_reward.get("termTs")),
            drones=drones,
            drones_max=labor_max,
            drones_server=labor_value,
            drones_full_at=drones_full_at,
            factory_stock=factory_stock,
            factory_stock_max=factory_stock_max,
            dormitory_rested_operators=dormitory_rested,
            dormitory_total_operators=dormitory_total,
            distracted_operators_count=tired_operators_count,
            distracted_operators=tuple(tired_names),
            trading_post_orders=trading_stock,
            trading_post_orders_limit=trading_stock_limit,
            recruitment_slots_ready=recruit_ready,
            recruitment_slots_total=recruit_total,
            recruitment_completed=recruit_completed,
            recruitment_idle=recruit_idle,
            recruitment_in_progress=recruit_in_progress,
            recruitment_next_complete_at=recruit_next_complete_at,
            recruitment_all_complete_at=recruit_all_complete_at,
            recruitment_tag_refreshes=recruit_refresh_count,
            recruitment_next_refresh_at=recruit_next_refresh_at,
            training_room_completion_at=training_complete_at,
            training_room_state=training_state,
            training_room_trainee=training_trainee,
            training_room_target_skill=training_target_skill,
            reception_room_clues=clue_board_count,
            clue_sharing=clue_sharing,
            clue_share_complete_at=clue_share_complete_at,
            clue_own=clue_own,
            clue_received=clue_received,
            clue_need_receive=clue_need_receive,
            clue_daily_reward=clue_daily_reward,
        )

    async def get_endfield_status(
        self, role_id: str, server_id: str
    ) -> EndfieldRoleData:
        """Fetch Arknights: Endfield sanity, missions, BP, and domain status."""
        if self._credentials is None:
            raise SklandAuthError("Skland client has no credentials")

        user_id = self._credentials.user_id
        if not user_id:
            user_id = await self._fetch_user_id()
            self._update_credentials(replace(self._credentials, user_id=user_id))

        query = urlencode(
            {
                "roleId": role_id,
                "serverId": server_id,
                "userId": user_id,
            }
        )
        url = f"{SKLAND_ENDFIELD_DETAIL_URL}?{query}"
        data = await self._request_signed_get(url)
        now = datetime.now(tz=UTC)

        detail = _as_dict(data.get("detail"))
        dungeon = _as_dict(detail.get("dungeon"))
        base = _as_dict(detail.get("base"))
        daily = _as_dict(detail.get("dailyMission"))
        weekly = _as_dict(detail.get("weeklyMission"))
        bp = _as_dict(detail.get("bpSystem"))
        achieve = _as_dict(detail.get("achieve"))

        # Keep empty/missing Endfield strings as None instead of 0.
        server_sanity = _parse_optional_int(dungeon.get("curStamina"))
        max_sanity = _parse_optional_int(dungeon.get("maxStamina"))
        max_ts = _parse_optional_int(dungeon.get("maxTs"))

        full_recovery_at: datetime | None = None
        if (
            max_ts is not None
            and max_ts > 0
            and (
                server_sanity is None
                or max_sanity is None
                or server_sanity < max_sanity
            )
        ):
            full_recovery_at = _parse_optional_timestamp(max_ts)

        # Spaceship (Dijiang) rooms & Control Nexus
        spaceship = _as_dict(detail.get("spaceShip"))
        raw_rooms = spaceship.get("rooms")
        control_nexus_level: int | None = None
        spaceship_rooms: list[dict[str, Any]] = []
        if isinstance(raw_rooms, list):
            for room in raw_rooms:
                room_dict = _as_dict(room)
                if not room_dict:
                    continue
                room_type = _parse_optional_int(room_dict.get("type"))
                room_level = _parse_optional_int(room_dict.get("level"))
                if room_type == 0 and room_level is not None:
                    control_nexus_level = room_level
                room_chars = room_dict.get("chars")
                reports = _as_dict(room_dict.get("reports"))
                latest_report_ts: int | None = None
                latest_report_output: dict[str, Any] | None = None
                for report_val in reports.values():
                    rep_dict = _as_dict(report_val)
                    rep_ts = _parse_optional_int(rep_dict.get("createdTimeTs"))
                    if rep_ts is not None and (
                        latest_report_ts is None or rep_ts > latest_report_ts
                    ):
                        latest_report_ts = rep_ts
                        output = rep_dict.get("output")
                        latest_report_output = (
                            dict(output) if isinstance(output, dict) else None
                        )
                latest_report_dt = _parse_optional_timestamp(latest_report_ts)
                room_summary: dict[str, Any] = {
                    "id": str(room_dict.get("id") or ""),
                    "type": room_type,
                    "level": room_level,
                    "operator_count": len(room_chars)
                    if isinstance(room_chars, list)
                    else 0,
                }
                if latest_report_dt is not None:
                    room_summary["latest_report_time"] = latest_report_dt.isoformat()
                if latest_report_output is not None:
                    room_summary["latest_report_output"] = latest_report_output
                spaceship_rooms.append(room_summary)

        # Regions (domains), collectibles, stock bills, and outposts (settlements)
        domains_raw = detail.get("domain")
        dispatch_count_sum = 0
        dispatch_max_sum = 0
        has_dispatch_count = False
        has_dispatch_max = False
        settlement_money_sum = 0
        settlement_money_max_sum = 0
        has_settlement_money = False
        has_settlement_max = False
        aurylene_sum = 0
        crates_sum = 0
        piece_sum = 0
        blackbox_sum = 0
        has_collections = False
        regions: list[EndfieldRegionData] = []
        outposts: list[EndfieldOutpostData] = []

        if isinstance(domains_raw, list):
            for dom in domains_raw:
                dom_dict = _as_dict(dom)
                if not dom_dict:
                    continue
                region_id = str(dom_dict.get("domainId") or "").strip()
                region_name = (
                    _parse_optional_str(dom_dict.get("name")) or region_id or "Unknown"
                )
                dom_level = _parse_optional_int(dom_dict.get("level"))
                money_mgr = _as_dict(dom_dict.get("moneyMgr"))
                mgr_count = _parse_optional_int(money_mgr.get("count"))
                mgr_total = _parse_optional_int(money_mgr.get("total"))
                if mgr_count is not None:
                    dispatch_count_sum += mgr_count
                    has_dispatch_count = True
                if mgr_total is not None:
                    dispatch_max_sum += mgr_total
                    has_dispatch_max = True

                reg_aurylene = 0
                reg_crates = 0
                reg_pieces = 0
                reg_blackbox = 0
                raw_collections = dom_dict.get("collections")
                if isinstance(raw_collections, list) and raw_collections:
                    has_collections = True
                    for col in raw_collections:
                        col_dict = _as_dict(col)
                        reg_aurylene += (
                            _parse_optional_int(col_dict.get("puzzleCount")) or 0
                        )
                        reg_crates += (
                            _parse_optional_int(col_dict.get("trchestCount")) or 0
                        )
                        reg_pieces += (
                            _parse_optional_int(col_dict.get("pieceCount")) or 0
                        )
                        reg_blackbox += (
                            _parse_optional_int(col_dict.get("blackboxCount")) or 0
                        )
                    aurylene_sum += reg_aurylene
                    crates_sum += reg_crates
                    piece_sum += reg_pieces
                    blackbox_sum += reg_blackbox

                if region_id:
                    regions.append(
                        EndfieldRegionData(
                            region_id=region_id,
                            name=region_name,
                            level=dom_level,
                            stock_bills=mgr_count,
                            stock_bills_max=mgr_total,
                            aurylene=reg_aurylene,
                            storage_crates=reg_crates,
                            piece_count=reg_pieces,
                            blackbox_count=reg_blackbox,
                        )
                    )

                raw_settlements = dom_dict.get("settlements")
                if isinstance(raw_settlements, list):
                    for settlement in raw_settlements:
                        s_dict = _as_dict(settlement)
                        if not s_dict:
                            continue
                        outpost_id = str(s_dict.get("id") or "").strip()
                        outpost_name = (
                            _parse_optional_str(s_dict.get("name"))
                            or outpost_id
                            or "Unknown"
                        )
                        remain = _parse_optional_int(s_dict.get("remainMoney"))
                        money_max = _parse_optional_int(s_dict.get("moneyMax"))
                        if remain is not None:
                            settlement_money_sum += remain
                            has_settlement_money = True
                        if money_max is not None:
                            settlement_money_max_sum += money_max
                            has_settlement_max = True
                        if outpost_id:
                            outposts.append(
                                EndfieldOutpostData(
                                    outpost_id=outpost_id,
                                    region_id=region_id,
                                    region_name=region_name,
                                    name=outpost_name,
                                    level=_parse_optional_int(s_dict.get("level")),
                                    exp=_parse_optional_int(s_dict.get("exp")),
                                    exp_to_level_up=_parse_optional_int(
                                        s_dict.get("expToLevelUp")
                                    ),
                                    officer_char_ids=_parse_optional_str(
                                        s_dict.get("officerCharIds")
                                    ),
                                    stock_bills=remain,
                                    stock_bills_max=money_max,
                                )
                            )

        main_mission = _as_dict(base.get("mainMission"))

        return EndfieldRoleData(
            sanity=server_sanity,
            max_sanity=max_sanity,
            server_sanity=server_sanity,
            full_recovery_at=full_recovery_at,
            daily_activity_current=_parse_optional_int(daily.get("dailyActivation")),
            daily_activity_total=_parse_optional_int(daily.get("maxDailyActivation")),
            weekly_routine_current=_parse_optional_int(weekly.get("score")),
            weekly_routine_total=_parse_optional_int(weekly.get("total")),
            updated_at=now,
            player_name=_parse_optional_str(base.get("name")),
            avatar_url=_parse_optional_str(base.get("avatarUrl")),
            authority_level=_parse_optional_int(base.get("level")),
            exploration_level=_parse_optional_int(base.get("worldLevel")),
            exp=_parse_optional_int(base.get("exp")),
            main_mission_id=_parse_optional_str(main_mission.get("id")),
            main_mission_description=_parse_optional_str(
                main_mission.get("description")
            ),
            control_nexus_level=control_nexus_level,
            spaceship_rooms=tuple(spaceship_rooms),
            aurylene=aurylene_sum if has_collections else None,
            storage_crates=crates_sum if has_collections else None,
            piece_count=piece_sum if has_collections else None,
            blackbox_count=blackbox_sum if has_collections else None,
            char_count=_parse_optional_int(base.get("charNum")),
            weapon_count=_parse_optional_int(base.get("weaponNum")),
            doc_count=_parse_optional_int(base.get("docNum")),
            achieve_count=_parse_optional_int(achieve.get("count")),
            protocol_pass_level=_parse_optional_int(bp.get("curLevel")),
            protocol_pass_max_level=_parse_optional_int(bp.get("maxLevel")),
            regional_stock_bills=dispatch_count_sum if has_dispatch_count else None,
            regional_stock_bills_max=dispatch_max_sum if has_dispatch_max else None,
            regions=tuple(regions),
            outpost_stock_bills=(
                settlement_money_sum if has_settlement_money else None
            ),
            outpost_stock_bills_max=(
                settlement_money_max_sum if has_settlement_max else None
            ),
            outposts=tuple(outposts),
            awakening_date=_parse_optional_timestamp(base.get("createTime")),
            last_login_time=_parse_optional_timestamp(base.get("lastLoginTime")),
            save_time=_parse_optional_timestamp(base.get("saveTime")),
            server_time=_parse_optional_timestamp(detail.get("currentTs")),
        )
