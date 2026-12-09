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
class RoleStatusData:
    """Normalized sanity and routine progress snapshot for a game role."""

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
    last_ap_add_at: datetime | None = None
    save_time: datetime | None = None
    server_time: datetime | None = None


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

    async def get_arknights_status(self, uid: str) -> RoleStatusData:
        """Fetch Arknights sanity and daily/weekly progress."""
        url = f"{SKLAND_ARKNIGHTS_INFO_URL}?{urlencode({'uid': uid})}"
        data = await self._request_signed_get(url)
        now = datetime.now(tz=UTC)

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
            now_ts = now.timestamp()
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

        return RoleStatusData(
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
            last_ap_add_at=last_ap_add_at,
        )

    async def get_endfield_status(self, role_id: str, server_id: str) -> RoleStatusData:
        """Fetch Arknights: Endfield sanity and daily/weekly progress."""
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

        return RoleStatusData(
            sanity=server_sanity,
            max_sanity=max_sanity,
            server_sanity=server_sanity,
            is_estimated=False,
            full_recovery_at=full_recovery_at,
            daily_current=_parse_optional_int(daily.get("dailyActivation")),
            daily_total=_parse_optional_int(daily.get("maxDailyActivation")),
            weekly_current=_parse_optional_int(weekly.get("score")),
            weekly_total=_parse_optional_int(weekly.get("total")),
            updated_at=now,
            save_time=_parse_optional_timestamp(base.get("saveTime")),
            server_time=_parse_optional_timestamp(detail.get("currentTs")),
        )
