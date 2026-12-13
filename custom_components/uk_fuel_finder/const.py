"""Constants for the UK Fuel Finder integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "uk_fuel_finder"

API_BASE_PRODUCTION: Final = "https://www.fuel-finder.service.gov.uk/api/v1"

ATTRIBUTION: Final = (
    "Contains public sector information licensed under the Open Government "
    "Licence v3.0 (UK Fuel Finder)"
)

CONF_CLIENT_ID: Final = "client_id"
CONF_CLIENT_SECRET: Final = "client_secret"
CONF_LOCATION: Final = "location"
CONF_FUEL_TYPES: Final = "fuel_types"
CONF_STATIONS: Final = "stations"
CONF_SCAN_INTERVAL: Final = "scan_interval"
CONF_RESELECT: Final = "reselect_stations"

DEFAULT_RADIUS_M: Final = 5000
DEFAULT_SCAN_INTERVAL_MIN: Final = 30
MAX_STATIONS_OFFERED: Final = 60

# How often the (large) forecourt list and the full price list are re-pulled.
# In between, only incremental price changes are requested.
STATION_REFRESH_HOURS: Final = 24
FULL_PRICE_REFRESH_HOURS: Final = 6

# Fuel Finder fuel codes -> friendly names. Unknown codes are passed through.
FUEL_TYPES: Final[dict[str, str]] = {
    "E10": "Unleaded (E10)",
    "E5": "Super unleaded (E5)",
    "B7_STANDARD": "Diesel (B7)",
    "B7_PREMIUM": "Premium diesel",
    "B10": "Diesel (B10)",
    "HVO": "HVO",
}
DEFAULT_FUEL_TYPES: Final = ["E10", "E5", "B7_STANDARD"]

WEEKDAYS: Final = [
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
]


def fuel_name(code: str) -> str:
    """Friendly name for a fuel code."""
    return FUEL_TYPES.get(code, code.replace("_", " ").title())
