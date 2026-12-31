"""Read-only Interactive Brokers connector via the Client Portal Web API.

The sibling ``local`` connector speaks the TWS socket protocol and needs TWS or
IB Gateway (~1.5-2GB RAM) running beside it. This one talks REST to IBKR's
Client Portal Gateway (~400MB Java service), which the operator runs on a
separate host and authenticates through a real browser login to IBKR's own
page. No IBKR credentials ever enter this process.

Reach: the gateway listens on ``:5000`` on its own host, firewalled to loopback
plus the agent VPS, and the agent box forwards it over SSH to
``https://127.0.0.1:5001``. Hence the default base URL below.

Read-only by construction: no order, order-preview, or order-reply endpoint is
referenced anywhere in this module, and no helper here can place one.
``tests/test_ibkr_cportal.py`` asserts that with an AST scan.
"""

from __future__ import annotations

import json
import os
import warnings
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urljoin, urlsplit

import requests

from src.config.paths import get_runtime_root

CONFIG_FILENAME = "ibkr-cportal.json"
BASE_URL_ENV = "IBKR_CPORTAL_BASE_URL"

#: Agent-side end of the SSH tunnel to the Client Portal Gateway.
DEFAULT_BASE_URL = "https://127.0.0.1:5001/v1/api"

#: The gateway returns positions in fixed-size pages; a short page is the last.
POSITIONS_PAGE_SIZE = 30

#: Hard stop on pagination so a gateway that keeps answering full pages cannot
#: park a worker. 30 pages is 900 positions.
MAX_POSITION_PAGES = 30

PROFILE_ENVIRONMENTS = {"live-readonly": "live", "paper": "paper"}

#: Hosts whose TLS certificate we accept unverified — see ``_verify_for``.
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})

#: Client Portal summary keys → the tag spelling ``local``'s account summary
#: uses, so downstream consumers (plutus_ext/portfolio.py) read one shape.
_SUMMARY_TAGS = {
    "totalcashvalue": "TotalCashValue",
    "netliquidation": "NetLiquidation",
    "availablefunds": "AvailableFunds",
    "buyingpower": "BuyingPower",
    "grosspositionvalue": "GrossPositionValue",
    "excessliquidity": "ExcessLiquidity",
}

_RELOGIN_HINT = (
    "IBKR Client Portal Gateway session is not authenticated. Live sessions "
    "expire daily; the fix is a re-login: open the gateway's login page in a "
    "browser, sign in to IBKR again, then retry this read."
)


class IBKRCPortalError(RuntimeError):
    """Raised when the gateway is unreachable or answers unusably."""


@dataclass(frozen=True)
class IBKRCPortalConfig:
    """Client Portal Gateway connection settings.

    Args:
        base_url: Agent-side gateway base URL, tunnel end included.
        profile: ``live-readonly`` (the operator's real account) or ``paper``.
        timeout: Per-request network timeout in seconds. Deliberately short —
            a hung brokerage call must not park an API worker.
        readonly: Always true; this connector exposes no write path at all.
    """

    base_url: str = DEFAULT_BASE_URL
    profile: str = "live-readonly"
    timeout: float = 10.0
    readonly: bool = True

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any] | None = None) -> "IBKRCPortalConfig":
        """Build a config from a JSON-like mapping."""
        payload = dict(data or {})
        profile = str(payload.get("profile") or "live-readonly").strip().lower()
        if profile not in PROFILE_ENVIRONMENTS:
            raise ValueError("profile must be 'live-readonly' or 'paper'")
        base_url = str(payload.get("base_url") or default_base_url()).strip().rstrip("/")
        if not base_url.startswith(("http://", "https://")):
            raise ValueError("base_url must start with http:// or https://")
        return cls(
            base_url=base_url,
            profile=profile,
            timeout=float(payload.get("timeout") or 10.0),
            readonly=True,
        )

    def with_overrides(
        self,
        *,
        base_url: str | None = None,
        profile: str | None = None,
        timeout: float | None = None,
    ) -> "IBKRCPortalConfig":
        """Return a copy with CLI/tool overrides applied."""
        payload = asdict(self)
        if base_url is not None:
            payload["base_url"] = base_url
        if profile is not None:
            payload["profile"] = profile
        if timeout is not None:
            payload["timeout"] = timeout
        return IBKRCPortalConfig.from_mapping(payload)

    @property
    def environment(self) -> str:
        """Return ``live`` or ``paper`` for the configured profile."""
        return PROFILE_ENVIRONMENTS.get(self.profile, "live")


def default_base_url() -> str:
    """Return the configured gateway base URL, env override first."""
    return (os.environ.get(BASE_URL_ENV) or "").strip() or DEFAULT_BASE_URL


def config_path() -> Path:
    """Return the user-level Client Portal config path."""
    return get_runtime_root() / CONFIG_FILENAME


def load_config() -> IBKRCPortalConfig:
    """Load settings from ``~/.vibe-trading/ibkr-cportal.json``."""
    path = config_path()
    if not path.exists():
        return IBKRCPortalConfig()
    try:
        return IBKRCPortalConfig.from_mapping(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid IBKR Client Portal config at {path}: {exc}") from exc


def save_config(config: IBKRCPortalConfig) -> Path:
    """Persist settings with owner-only permissions."""
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(config), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return path


def build_config(
    profile_config: Mapping[str, Any] | None = None,
    overrides: Mapping[str, Any] | None = None,
) -> IBKRCPortalConfig:
    """Resolve config: saved file ← profile defaults ← call overrides."""
    base = asdict(load_config())
    for key, value in dict(profile_config or {}).items():
        if value is not None:
            base[key] = value
    cfg = IBKRCPortalConfig.from_mapping(base)
    clean = {
        key: value
        for key, value in dict(overrides or {}).items()
        if key in ("base_url", "profile", "timeout") and value not in (None, "")
    }
    return cfg.with_overrides(**clean) if clean else cfg


# ---------------------------------------------------------------------------
# Status / reads
# ---------------------------------------------------------------------------


def check_cportal_status(config: IBKRCPortalConfig | None = None) -> dict[str, Any]:
    """Check gateway reachability and session state without mutating anything.

    Mirrors ``local.check_local_status``'s report shape. Never raises, and never
    names an account: only how many the session can see.
    """
    cfg = config or load_config()
    report: dict[str, Any] = {
        "status": "ok",
        "config": asdict(cfg),
        "sdk": {"package": "requests", "installed": True},
        "base_url": cfg.base_url,
        "reachable": False,
        "authenticated": False,
        "accounts": 0,
    }

    try:
        tickle(cfg)
        auth = auth_status(cfg)
    except IBKRCPortalError as exc:
        report["status"] = "error"
        report["error"] = str(exc)
        return report

    report["reachable"] = True
    report["authenticated"] = bool(auth.get("authenticated"))
    report["connected"] = bool(auth.get("connected"))
    report["competing"] = bool(auth.get("competing"))
    if not report["authenticated"]:
        report["status"] = "error"
        report["error"] = _RELOGIN_HINT
        return report

    try:
        report["accounts"] = len(_account_ids(cfg))
    except IBKRCPortalError as exc:
        report["status"] = "error"
        report["error"] = str(exc)
        return report

    if not report["accounts"]:
        report["status"] = "error"
        report["error"] = "Client Portal Gateway session reports no portfolio accounts."
    return report


def get_account_snapshot(config: IBKRCPortalConfig | None = None) -> dict[str, Any]:
    """Fetch the account summary for the session's first portfolio account."""
    cfg = config or load_config()
    account_id, error = _resolve_account(cfg)
    if error is not None:
        return {**error, "summary": []}

    try:
        _status, payload = _request(cfg, "GET", f"/portfolio/{account_id}/summary")
    except IBKRCPortalError as exc:
        return {"status": "error", "profile": cfg.profile, "error": str(exc), "summary": []}

    return {
        "status": "ok",
        "profile": cfg.profile,
        "accounts": 1,
        "summary": _summary_rows(payload),
    }


#: The service layer calls ``get_account_snapshot``; ``get_account`` is the
#: name the connector spec asks for. Same function.
get_account = get_account_snapshot


def get_positions(config: IBKRCPortalConfig | None = None) -> dict[str, Any]:
    """Fetch current positions, paginating until a short page arrives."""
    cfg = config or load_config()
    account_id, error = _resolve_account(cfg)
    if error is not None:
        return {**error, "positions": []}

    rows: list[dict[str, Any]] = []
    try:
        for page in range(MAX_POSITION_PAGES):
            _status, payload = _request(cfg, "GET", f"/portfolio/{account_id}/positions/{page}")
            items = payload if isinstance(payload, list) else []
            rows.extend(_position_to_dict(item) for item in items if isinstance(item, Mapping))
            if len(items) < POSITIONS_PAGE_SIZE:
                break
    except IBKRCPortalError as exc:
        return {"status": "error", "profile": cfg.profile, "error": str(exc), "positions": []}

    return {"status": "ok", "profile": cfg.profile, "positions": rows}


def tickle(config: IBKRCPortalConfig | None = None) -> dict[str, Any]:
    """Ping the gateway to keep the browser-established session alive."""
    cfg = config or load_config()
    status, payload = _request(cfg, "POST", "/tickle")
    return {
        "status": "ok" if status < 400 else "error",
        "http_status": status,
        "alive": bool(isinstance(payload, Mapping) and payload.get("session")),
    }


def auth_status(config: IBKRCPortalConfig | None = None) -> dict[str, Any]:
    """Return ``{authenticated, connected, competing}`` for the session.

    A 401 here is the ordinary pre-login / expired-session answer, not a fault:
    it reports ``authenticated: False`` like any other unauthenticated state.
    """
    cfg = config or load_config()
    status, payload = _request(cfg, "GET", "/iserver/auth/status")
    if status in (401, 403) or not isinstance(payload, Mapping):
        return {"authenticated": False, "connected": status < 500, "competing": False}
    return {
        "authenticated": bool(payload.get("authenticated")),
        "connected": bool(payload.get("connected")),
        "competing": bool(payload.get("competing")),
    }


# ---------------------------------------------------------------------------
# Market data: not exposed by this connector
# ---------------------------------------------------------------------------


def get_open_orders(config: IBKRCPortalConfig | None = None, *, include_executions: bool = False) -> dict[str, Any]:
    """Refuse cleanly: this connector has no execution surface of any kind."""
    cfg = config or load_config()
    result = {
        "status": "error",
        "profile": cfg.profile,
        "error": "The IBKR Client Portal connector is read-only for portfolio data; no execution data is exposed.",
        "open_orders": [],
    }
    if include_executions:
        result["executions"] = []
    return result


def get_quote(symbol: str, *, config: IBKRCPortalConfig | None = None, **_: Any) -> dict[str, Any]:
    """Return a clear unsupported payload; quotes are out of scope here."""
    cfg = config or load_config()
    return _unsupported_market_data(cfg, "quotes.read", symbol)


def get_historical_bars(
    symbol: str,
    *,
    config: IBKRCPortalConfig | None = None,
    **_: Any,
) -> dict[str, Any]:
    """Return a clear unsupported payload; OHLCV is out of scope here."""
    cfg = config or load_config()
    result = _unsupported_market_data(cfg, "history.read", symbol)
    result["bars"] = []
    return result


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------


def _verify_for(base_url: str) -> bool:
    """Return the ``requests`` ``verify`` value for a base URL.

    The Client Portal Gateway serves a self-signed certificate that no CA can
    vouch for, so verification has to be relaxed to reach it — but only for the
    loopback end of the SSH tunnel, where the tunnel itself already supplies
    both authentication and encryption. Any other host keeps full verification;
    the relaxation must never follow a reconfigured base URL onto the internet.
    """
    return (urlsplit(base_url).hostname or "").lower() not in _LOOPBACK_HOSTS


def _request(config: IBKRCPortalConfig, method: str, path: str) -> tuple[int, Any]:
    """Run one gateway request, returning ``(http_status, parsed_json)``."""
    url = urljoin(f"{config.base_url.rstrip('/')}/", path.lstrip("/"))
    verify = _verify_for(config.base_url)
    try:
        with warnings.catch_warnings():
            if not verify:
                # Suppress only this call's "unverified HTTPS" notice; the
                # filter is scoped to the loopback request, never global.
                warnings.filterwarnings("ignore", message=".*[Uu]nverified HTTPS.*")
                warnings.filterwarnings("ignore", category=Warning, module="urllib3")
            response = requests.request(
                method.upper(),
                url,
                headers={"Accept": "application/json"},
                timeout=config.timeout,
                verify=verify,
            )
    except requests.RequestException as exc:
        raise IBKRCPortalError(
            f"IBKR Client Portal Gateway is unreachable at {config.base_url}: {exc}. "
            "Check ibkr-cpgw.service on the gateway host and ibkr-tunnel.service here."
        ) from exc

    if not response.content:
        return response.status_code, None
    try:
        return response.status_code, response.json()
    except ValueError:
        return response.status_code, None


def _account_ids(config: IBKRCPortalConfig) -> list[str]:
    """Return the session's portfolio account ids.

    ``/portfolio/accounts`` must be the first portfolio call of a session; the
    gateway answers 401 to summary/positions until it has run. Every read path
    here goes through this function, so that ordering is not optional.
    """
    status, payload = _request(config, "GET", "/portfolio/accounts")
    if status in (401, 403):
        raise IBKRCPortalError(_RELOGIN_HINT)
    if status >= 400:
        raise IBKRCPortalError(f"IBKR Client Portal Gateway returned HTTP {status} for the account list.")
    items = payload if isinstance(payload, list) else []
    ids = []
    for item in items:
        if isinstance(item, Mapping):
            value = item.get("accountId") or item.get("id")
            if value:
                ids.append(str(value))
    return ids


def _resolve_account(config: IBKRCPortalConfig) -> tuple[str, dict[str, Any] | None]:
    """Return ``(account_id, None)`` or ``("", error_envelope)``.

    An expired session is the normal daily state, so it returns the codebase's
    error envelope instead of raising: the caller records nothing and the turn
    survives.

    ponytail: the first account is used when the session sees several. Add a
    selector if the operator ever runs more than one account here — it cannot
    be persisted in the config file, since account numbers are never written.
    """
    try:
        if not auth_status(config).get("authenticated"):
            return "", {"status": "error", "profile": config.profile, "error": _RELOGIN_HINT}
        ids = _account_ids(config)
    except IBKRCPortalError as exc:
        return "", {"status": "error", "profile": config.profile, "error": str(exc)}
    if not ids:
        return "", {
            "status": "error",
            "profile": config.profile,
            "error": "Client Portal Gateway session reports no portfolio accounts.",
        }
    return ids[0], None


def _summary_rows(payload: Any) -> list[dict[str, Any]]:
    """Normalize the summary map into ``local``'s tag/value row list."""
    if not isinstance(payload, Mapping):
        return []
    rows = []
    for key, entry in payload.items():
        value = entry.get("amount", entry.get("value")) if isinstance(entry, Mapping) else entry
        currency = entry.get("currency") if isinstance(entry, Mapping) else None
        rows.append(
            {
                "tag": _SUMMARY_TAGS.get(str(key).lower(), str(key)),
                "value": value,
                "currency": currency,
            }
        )
    return rows


def _position_to_dict(item: Mapping[str, Any]) -> dict[str, Any]:
    """Map one gateway position onto the shared position shape.

    ``position`` carries the signed quantity, matching what
    ``plutus_ext/portfolio.py`` reads. The account number the gateway echoes on
    every row (``acctId``) is deliberately dropped.
    """
    return {
        "symbol": item.get("ticker") or item.get("contractDesc"),
        "local_symbol": item.get("contractDesc"),
        "sec_type": item.get("assetClass"),
        "currency": item.get("currency"),
        "con_id": item.get("conid"),
        "position": item.get("position"),
        "avg_cost": item.get("avgCost"),
        "market_price": item.get("mktPrice"),
        "market_value": item.get("mktValue"),
        "unrealized_pnl": item.get("unrealizedPnl"),
        "realized_pnl": item.get("realizedPnl"),
    }


def _unsupported_market_data(config: IBKRCPortalConfig, capability: str, symbol: str) -> dict[str, Any]:
    return {
        "status": "error",
        "profile": config.profile,
        "symbol": str(symbol or "").strip().upper(),
        "error": f"The IBKR Client Portal connector does not expose {capability}; use a market-data connector.",
    }


#: Uniform connector interface the service layer dispatches on.
check_status = check_cportal_status
