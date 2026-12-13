"""Shared entity base."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import ATTRIBUTION, DOMAIN
from .coordinator import FuelFinderCoordinator


def station_title(station: dict[str, Any]) -> str:
    name = station.get("name") or station.get("id", "Station")
    brand = station.get("brand") or ""
    if brand and brand.lower() not in name.lower():
        return f"{brand} {name}"
    return name


class FuelFinderEntity(CoordinatorEntity[FuelFinderCoordinator]):
    """One forecourt = one device."""

    _attr_has_entity_name = True
    _attr_attribution = ATTRIBUTION

    def __init__(self, coordinator: FuelFinderCoordinator, node_id: str) -> None:
        super().__init__(coordinator)
        self._node_id = node_id
        st = self.station
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, node_id)},
            name=station_title(st),
            manufacturer=st.get("brand") or None,
            model="Forecourt",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def station(self) -> dict[str, Any]:
        return (self.coordinator.data or {}).get(self._node_id, {}).get("station", {})

    @property
    def prices(self) -> dict[str, dict[str, Any]]:
        return (self.coordinator.data or {}).get(self._node_id, {}).get("prices", {})

    def station_attributes(self) -> dict[str, Any]:
        st = self.station
        return {
            "station_id": self._node_id,
            "station_name": st.get("name"),
            "brand": st.get("brand"),
            "street": st.get("street"),
            "city": st.get("city"),
            "postcode": st.get("postcode"),
            "latitude": st.get("latitude"),
            "longitude": st.get("longitude"),
            "distance_km": st.get("distance_km"),
        }
