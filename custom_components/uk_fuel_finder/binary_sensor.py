"""Open/closed status per forecourt."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from . import FuelFinderConfigEntry
from .coordinator import FuelFinderCoordinator
from .entity import FuelFinderEntity
from .hours import opening_status


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FuelFinderConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        StationStatusSensor(coordinator, node_id) for node_id in (coordinator.data or {})
    )


class StationStatusSensor(FuelFinderEntity, BinarySensorEntity):
    """On = open now."""

    _attr_device_class = BinarySensorDeviceClass.OPENING
    _attr_name = "Status"

    def __init__(self, coordinator: FuelFinderCoordinator, node_id: str) -> None:
        super().__init__(coordinator, node_id)
        self._attr_unique_id = f"{node_id}_status"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        # re-evaluate opening hours every minute without hitting the API
        self.async_on_remove(
            async_track_time_change(self.hass, self._tick, second=0)
        )

    @callback
    def _tick(self, _now: datetime) -> None:
        self.async_write_ha_state()

    def _status(self) -> dict[str, Any]:
        return opening_status(self.station.get("opening_times"), dt_util.now())

    @property
    def is_on(self) -> bool | None:
        st = self.station
        if st.get("temporary_closure") or st.get("permanent_closure"):
            return False
        return self._status()["is_open"]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        st = self.station
        s = self._status()
        return {
            **self.station_attributes(),
            "is_24_hours": s["is_24_hours"],
            "opening_hours_today": s["today"],
            "opens_at": s["opens_at"].isoformat() if s["opens_at"] else None,
            "closes_at": s["closes_at"].isoformat() if s["closes_at"] else None,
            "temporary_closure": st.get("temporary_closure"),
            "motorway": st.get("motorway"),
            "supermarket": st.get("supermarket"),
            "phone": st.get("phone"),
            "amenities": st.get("amenities"),
        }
