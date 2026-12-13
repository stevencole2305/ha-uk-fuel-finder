"""Async client for the UK Government Fuel Finder API.

Docs: https://www.developer.fuel-finder.service.gov.uk
Auth is OAuth2 client-credentials; data endpoints are paged in batches of 500.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
import logging
import math
import time
from typing import Any

import aiohttp

from .const import API_BASE_PRODUCTION

_LOGGER = logging.getLogger(__name__)

BATCH_SIZE = 500
MAX_BATCHES = 60  # safety net (~30k records)
BATCH_DELAY_S = 0.6  # stay well inside 120 req/min
REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=45)


class FuelFinderError(Exception):
    """Generic API failure."""


class FuelFinderAuthError(FuelFinderError):
    """Credentials rejected."""


class FuelFinderApi:
    """Minimal Fuel Finder client."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        client_id: str,
        client_secret: str,
        base_url: str = API_BASE_PRODUCTION,
    ) -> None:
        self._session = session
        self._client_id = client_id
        self._client_secret = client_secret
        self._base = base_url.rstrip("/")
        self._access_token: str | None = None
        self._refresh_token: str | None = None
        self._expiry: float = 0
        self._token_lock = asyncio.Lock()

    # ------------------------------------------------------------------ auth
    @staticmethod
    def _unwrap(payload: Any) -> Any:
        if isinstance(payload, dict) and "data" in payload:
            return payload["data"]
        return payload

    async def _token_request(self, path: str, body: dict[str, str]) -> None:
        try:
            async with self._session.post(
                f"{self._base}{path}",
                json=body,
                headers={"Accept": "application/json"},
                timeout=REQUEST_TIMEOUT,
            ) as resp:
                if resp.status in (400, 401, 403):
                    text = await resp.text()
                    raise FuelFinderAuthError(
                        f"Token request rejected ({resp.status}): {text[:200]}"
                    )
                resp.raise_for_status()
                data = self._unwrap(await resp.json(content_type=None))
        except aiohttp.ClientError as err:
            raise FuelFinderError(f"Token request failed: {err}") from err

        try:
            self._access_token = data["access_token"]
        except (KeyError, TypeError) as err:
            raise FuelFinderAuthError("Token response had no access_token") from err
        self._refresh_token = data.get("refresh_token") or self._refresh_token
        self._expiry = time.monotonic() + int(data.get("expires_in") or 3600)

    async def _get_token(self, force: bool = False) -> str:
        async with self._token_lock:
            if (
                not force
                and self._access_token
                and time.monotonic() < self._expiry - 60
            ):
                return self._access_token
            if self._refresh_token and not force:
                try:
                    await self._token_request(
                        "/oauth/regenerate_access_token",
                        {
                            "client_id": self._client_id,
                            "refresh_token": self._refresh_token,
                        },
                    )
                    return self._access_token  # type: ignore[return-value]
                except FuelFinderError:
                    self._refresh_token = None
            await self._token_request(
                "/oauth/generate_access_token",
                {"client_id": self._client_id, "client_secret": self._client_secret},
            )
            return self._access_token  # type: ignore[return-value]

    async def async_validate(self) -> None:
        """Raise FuelFinderAuthError if the credentials are bad."""
        await self._get_token(force=True)

    # ------------------------------------------------------------------ data
    async def _get(self, path: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        """GET one batch. Returns [] when the batch does not exist (404)."""
        auth_retry = False
        for attempt in range(5):
            token = await self._get_token()
            try:
                async with self._session.get(
                    f"{self._base}{path}",
                    params=params,
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Accept": "application/json",
                    },
                    timeout=REQUEST_TIMEOUT,
                ) as resp:
                    if resp.status == 404:
                        return []
                    if resp.status in (401, 403) and not auth_retry:
                        auth_retry = True
                        await self._get_token(force=True)
                        continue
                    if resp.status in (401, 403):
                        raise FuelFinderAuthError(f"Unauthorised ({resp.status})")
                    if resp.status == 429 or resp.status >= 500:
                        retry_after = resp.headers.get("Retry-After")
                        wait = (
                            min(int(retry_after), 90)
                            if retry_after and retry_after.isdigit()
                            else 2 ** (attempt + 1)
                        )
                        _LOGGER.debug("HTTP %s from %s, retry in %ss", resp.status, path, wait)
                        await asyncio.sleep(wait)
                        continue
                    resp.raise_for_status()
                    data = self._unwrap(await resp.json(content_type=None))
            except (aiohttp.ClientError, asyncio.TimeoutError) as err:
                if attempt >= 3:
                    raise FuelFinderError(f"Request to {path} failed: {err}") from err
                await asyncio.sleep(2 ** (attempt + 1))
                continue
            if data is None:
                return []
            if not isinstance(data, list):
                raise FuelFinderError(f"Unexpected response shape from {path}")
            return data
        raise FuelFinderError(f"Gave up on {path} after retries")

    async def _get_all(self, path: str, extra: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for batch in range(1, MAX_BATCHES + 1):
            params = {"batch-number": batch, **(extra or {})}
            rows = await self._get(path, params)
            out.extend(rows)
            if len(rows) < BATCH_SIZE:
                break
            await asyncio.sleep(BATCH_DELAY_S)
        return out

    async def async_get_stations(self) -> list[dict[str, Any]]:
        """All forecourts (parsed)."""
        raw = await self._get_all("/pfs")
        return [s for s in (parse_station(r) for r in raw) if s]

    async def async_get_prices(
        self, since: datetime | None = None
    ) -> dict[str, dict[str, dict[str, Any]]]:
        """Prices keyed node_id -> fuel_code -> {price, updated}.

        `since` (UTC) asks only for prices changed after that moment.
        """
        extra = None
        if since is not None:
            extra = {"effective-start-timestamp": since.strftime("%Y-%m-%d %H:%M:%S")}
        raw = await self._get_all("/pfs/fuel-prices", extra)
        return parse_prices(raw)


# ---------------------------------------------------------------- parsing
def _to_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_station(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Normalise a /pfs record."""
    node_id = raw.get("node_id")
    if not node_id:
        return None
    loc = raw.get("location") or {}
    lat = _to_float(loc.get("latitude"))
    lon = _to_float(loc.get("longitude"))
    name = (raw.get("trading_name") or "").strip()
    brand = (raw.get("brand_name") or "").strip()
    return {
        "id": str(node_id),
        "name": name or brand or str(node_id),
        "brand": brand or name,
        "street": ", ".join(
            p.strip()
            for p in (loc.get("address_line_1"), loc.get("address_line_2"))
            if p and p.strip()
        ),
        "city": (loc.get("city") or "").strip(),
        "county": (loc.get("county") or "").strip(),
        "postcode": (loc.get("postcode") or "").strip(),
        "latitude": lat,
        "longitude": lon,
        "phone": raw.get("public_phone_number"),
        "temporary_closure": bool(raw.get("temporary_closure")),
        "permanent_closure": bool(raw.get("permanent_closure")),
        "motorway": bool(raw.get("is_motorway_service_station")),
        "supermarket": bool(raw.get("is_supermarket_service_station")),
        "amenities": raw.get("amenities") or [],
        "opening_times": raw.get("opening_times") or {},
        "fuel_types": raw.get("fuel_types") or [],
    }


def normalise_price(value: Any) -> float | None:
    """API gives pence as a string like '0142.9000'. Return pence per litre."""
    price = _to_float(value)
    if price is None or price <= 0:
        return None
    if price < 10:  # looks like pounds
        price *= 100
    return round(price, 1)


def parse_prices(raw: list[dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    """Normalise /pfs/fuel-prices records."""
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for rec in raw:
        node_id = rec.get("node_id")
        if not node_id:
            continue
        fuels = out.setdefault(str(node_id), {})
        for fp in rec.get("fuel_prices") or []:
            code = fp.get("fuel_type")
            price = normalise_price(fp.get("price"))
            if not code or price is None:
                continue
            fuels[str(code)] = {
                "price": price,
                "updated": fp.get("price_change_effective_timestamp")
                or fp.get("price_last_updated"),
            }
    return out


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))
