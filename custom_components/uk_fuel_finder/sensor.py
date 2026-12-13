"""Price sensors."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import RestoreSensor, SensorStateClass
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import FuelFinderConfigEntry
from .const import CONF_FUEL_TYPES, DEFAULT_FUEL_TYPES, fuel_name
from .coordinator import FuelFinderCoordinator
from .entity import FuelFinderEntity

UNIT = "p/L"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FuelFinderConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    wanted = entry.options.get(CONF_FUEL_TYPES, DEFAULT_FUEL_TYPES)
    entities: list[FuelPriceSensor] = []
    for node_id, item in (coordinator.data or {}).items():
        sold = set(item.get("prices", {})) | set(item.get("station", {}).get("fuel_types") or [])
        for code in wanted:
            if code in sold:
                entities.append(FuelPriceSensor(coordinator, node_id, code))
    async_add_entities(entities)


class FuelPriceSensor(FuelFinderEntity, RestoreSensor):
    """Price of one fuel at one forecourt, in pence per litre."""

    _attr_native_unit_of_measurement = UNIT
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1
    _attr_icon = "mdi:gas-station"

    def __init__(self, coordinator: FuelFinderCoordinator, node_id: str, code: str) -> None:
        super().__init__(coordinator, node_id)
        self._code = code
        self._attr_unique_id = f"{node_id}_{code}"
        self._attr_name = fuel_name(code)
        self._restored: dict[str, Any] = {}

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None:
            try:
                self._restored = {
                    "price": float(last.state),
                    "previous": last.attributes.get("previous_price"),
                    "change": last.attributes.get("price_change"),
                }
            except ValueError:
                self._restored = {}

    @property
    def _info(self) -> dict[str, Any] | None:
        return self.prices.get(self._code)

    @property
    def available(self) -> bool:
        return super().available and self._info is not None

    @property
    def native_value(self) -> float | None:
        info = self._info
        return info["price"] if info else None

    def _trend(self) -> tuple[float | None, str | None]:
        info = self._info or {}
        if info.get("previous") is not None:
            return info["previous"], info.get("change")
        r = self._restored
        if r.get("price") is not None and info.get("price") is not None:
            if r["price"] != info["price"]:
                return r["price"], "up" if info["price"] > r["price"] else "down"
            return r.get("previous"), r.get("change")
        return None, None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        info = self._info or {}
        previous, change = self._trend()
        return {
            "fuel_type": self._code,
            "fuel_name": fuel_name(self._code),
            "last_updated": info.get("updated"),
            "previous_price": previous,
            "price_change": change,
            **self.station_attributes(),
        }

    @callback
    def _handle_coordinator_update(self) -> None:
        super()._handle_coordinator_update()
