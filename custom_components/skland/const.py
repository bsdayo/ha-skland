"""Constants for the Skland integration."""

from __future__ import annotations

DOMAIN = "skland"

SKLAND_APP_CODE = "4ca99fa6b56cc2ba"

APP_CODE_ARKNIGHTS = "arknights"
APP_CODE_ENDFIELD = "endfield"
SUPPORTED_APP_CODES = (APP_CODE_ARKNIGHTS, APP_CODE_ENDFIELD)

# Hypergryph & Skland endpoints
HYPERGRYPH_GEN_SCAN_URL = "https://as.hypergryph.com/general/v1/gen_scan/login"
HYPERGRYPH_SCAN_STATUS_URL = "https://as.hypergryph.com/general/v1/scan_status"
HYPERGRYPH_TOKEN_BY_SCAN_URL = (
    "https://as.hypergryph.com/user/auth/v1/token_by_scan_code"
)
HYPERGRYPH_GRANT_URL = "https://as.hypergryph.com/user/oauth2/v2/grant"

SKLAND_GENERATE_CRED_URL = (
    "https://zonai.skland.com/api/v1/user/auth/generate_cred_by_code"
)
SKLAND_REFRESH_TOKEN_URL = "https://zonai.skland.com/api/v1/auth/refresh"
SKLAND_USER_TEENAGER_URL = "https://zonai.skland.com/api/v1/user/teenager"
SKLAND_PLAYER_BINDING_URL = "https://zonai.skland.com/api/v1/game/player/binding"
SKLAND_ARKNIGHTS_INFO_URL = "https://zonai.skland.com/api/v1/game/player/info"
SKLAND_ENDFIELD_DETAIL_URL = "https://zonai.skland.com/web/v1/game/endfield/card/detail"

# Skland API business codes
CODE_UNAUTHORIZED = 10000
CODE_LOGIN_REQUIRED = 10002

# Hypergryph QR scan status codes
SCAN_STATUS_WAITING = 100
SCAN_STATUS_SCANNED = 101

# Networking & timing
DEFAULT_USER_AGENT = (
    "Skland/1.32.1 (com.hypergryph.skland; build:103201004; Android 33; ) Okhttp/4.11.0"
)
REQUEST_TIMEOUT_SECONDS = 15
SCAN_QR_TTL_SECONDS = 105
ARKNIGHTS_AP_RECOVERY_SECONDS = 360

# Config entry / options keys
CONF_ACCESS_TOKEN = "access_token"
CONF_CRED = "cred"
CONF_CRED_TOKEN = "cred_token"
CONF_USER_ID = "user_id"
CONF_ROLES = "roles"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_QR_CODE = "qr_code"
CONF_REFRESH_QR = "refresh_qr"

DEFAULT_SCAN_INTERVAL_MINUTES = 10
MIN_SCAN_INTERVAL_MINUTES = 1
MAX_SCAN_INTERVAL_MINUTES = 1440
