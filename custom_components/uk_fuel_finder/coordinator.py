"""Data coordinator for UK Fuel Finder."""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import FuelFinderApi, FuelFinderAuthError, FuelFinderError, distance_km
from .const import (
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_SCAN_INTERVAL,
    CONF_STATIONS,
    DEFAULT_SCAN_INTERVAL_MIN,
    DOMAIN,
    FULL_PRICE_REFRESH_HOURS,
    STATION_REFRESH_HOURS,
)

_LOGGER = logging.getLogger(__name__)


class FuelFinderCoordinator(DataUpdateCoordinator[dict[str, dict[str, Any]]]):
    """Keeps station info + prices for the stations chosen in one entry.

    data = {node_id: {"station": {...}, "prices": {fuel: {"price", "updated",
            "previous", "change"}}}}
    """

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        opts = {**entry.data, **entry.options}
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=timedelta(
                minutes=int(opts.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_MIN))
            ),
        )
        self.api = FuelFinderApi(
            async_get_clientsession(hass),
            entry.data[CONF_CLIENT_ID],
            entry.data[CONF_CLIENT_SECRET],
        )
        self.station_ids: list[str] = list(opts.get(CONF_STATIONS, []))
        self.home = (float(opts[CONF_LATITUDE]), float(opts[CONF_LONGITUDE]))
        self._stations: dict[str, dict[str, Any]] = {}
        self._prices: dict[str, dict[str, dict[str, Any]]] = {}
        self._stations_at: datetime | None = None
        self._full_prices_at: datetime | None = None
        self._last_fetch: datetime | None = None

    async def _async_update_data(self) -> dict[str, dict[str, Any]]:
        now = dt_util.utcnow()
        wanted = set(self.station_ids)
        try:
            if (
                self._stations_at is None
                or now - self._stations_at > timedelta(hours=STATION_REFRESH_HOURS)
            ):
                stations = await self.api.async_get_stations()
                found = {s["id"]: s for s in stations if s["id"] in wanted}
                if found or not self._stations:
                    for s in found.values():
                        if s["latitude"] is not None and s["longitude"] is not None:
                            s["distance_km"] = round(
                                distance_km(*self.home, s["latitude"], s["longitude"]), 2
                            )
                    self._stations = found
                    self._stations_at = now

            full = (
                self._full_prices_at is None
                or now - self._full_prices_at > timedelta(hours=FULL_PRICE_REFRESH_HOURS)
            )
            since = None if full else (self._last_fetch or now) - timedelta(minutes=35)
            prices = await self.api.async_get_prices(since)
        except FuelFinderAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except FuelFinderError as err:
            raise UpdateFailed(str(err)) from err

        if full:
            self._full_prices_at = now
        self._last_fetch = now

        for node_id, fuels in prices.items():
            if node_id not in wanted:
                continue
            current = self._prices.setdefault(node_id, {})
            for code, info in fuels.items():
                old = current.get(code)
                if old and old["price"] != info["price"]:
                    info["previous"] = old["price"]
                    info["change"] = "up" if info["price"] > old["price"] else "down"
                elif old:
                    info["previous"] = old.get("previous")
                    info["change"] = old.get("change")
                current[code] = info

        return {
            node_id: {
                "station": self._stations.get(node_id, {"id": node_id}),
                "prices": self._prices.get(node_id, {}),
            }
            for node_id in self.station_ids
        }
