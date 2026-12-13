"""Config flow for UK Fuel Finder."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE, CONF_NAME, CONF_RADIUS
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    LocationSelector,
    LocationSelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import FuelFinderApi, FuelFinderAuthError, FuelFinderError, distance_km
from .const import (
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_FUEL_TYPES,
    CONF_LOCATION,
    CONF_RESELECT,
    CONF_SCAN_INTERVAL,
    CONF_STATIONS,
    DEFAULT_FUEL_TYPES,
    DEFAULT_RADIUS_M,
    DEFAULT_SCAN_INTERVAL_MIN,
    DOMAIN,
    FUEL_TYPES,
    MAX_STATIONS_OFFERED,
)

_LOGGER = logging.getLogger(__name__)

CREDS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_CLIENT_ID): TextSelector(),
        vol.Required(CONF_CLIENT_SECRET): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        ),
    }
)

FUEL_SELECTOR = SelectSelector(
    SelectSelectorConfig(
        options=[SelectOptionDict(value=k, label=v) for k, v in FUEL_TYPES.items()],
        multiple=True,
        mode=SelectSelectorMode.LIST,
    )
)


async def _nearby(
    hass: HomeAssistant, api: FuelFinderApi, lat: float, lon: float, radius_km: float
) -> list[dict[str, Any]]:
    stations = await api.async_get_stations()
    near = []
    for s in stations:
        if s["permanent_closure"] or s["latitude"] is None or s["longitude"] is None:
            continue
        d = distance_km(lat, lon, s["latitude"], s["longitude"])
        if d <= radius_km:
            near.append({**s, "distance_km": d})
    near.sort(key=lambda s: s["distance_km"])
    return near[:MAX_STATIONS_OFFERED]


def _station_options(stations: list[dict[str, Any]]) -> list[SelectOptionDict]:
    opts = []
    for s in stations:
        label = s["name"]
        if s["brand"] and s["brand"].lower() not in label.lower():
            label = f"{s['brand']} – {label}"
        where = ", ".join(p for p in (s["street"], s["postcode"]) if p)
        opts.append(
            SelectOptionDict(
                value=s["id"], label=f"{label} ({s['distance_km']:.1f} km) {where}".strip()
            )
        )
    return opts


class FuelFinderConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow."""

    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._nearby: list[dict[str, Any]] = []
        self._api: FuelFinderApi | None = None

    def _make_api(self, data: Mapping[str, Any]) -> FuelFinderApi:
        return FuelFinderApi(
            async_get_clientsession(self.hass), data[CONF_CLIENT_ID], data[CONF_CLIENT_SECRET]
        )

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Step 1: API credentials."""
        errors: dict[str, str] = {}
        if user_input is not None:
            api = self._make_api(user_input)
            try:
                await api.async_validate()
            except FuelFinderAuthError:
                errors["base"] = "invalid_auth"
            except FuelFinderError:
                errors["base"] = "cannot_connect"
            else:
                self._api = api
                self._data.update(user_input)
                return await self.async_step_location()
        # reuse creds from an existing entry if there is one
        suggested = {}
        if entries := self._async_current_entries():
            suggested = {
                CONF_CLIENT_ID: entries[0].data.get(CONF_CLIENT_ID),
                CONF_CLIENT_SECRET: entries[0].data.get(CONF_CLIENT_SECRET),
            }
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                CREDS_SCHEMA, user_input or suggested
            ),
            errors=errors,
        )

    async def async_step_location(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Step 2: where to search."""
        errors: dict[str, str] = {}
        if user_input is not None:
            loc = user_input[CONF_LOCATION]
            lat, lon = float(loc[CONF_LATITUDE]), float(loc[CONF_LONGITUDE])
            radius_km = float(loc.get(CONF_RADIUS, DEFAULT_RADIUS_M)) / 1000
            fuels = user_input.get(CONF_FUEL_TYPES) or DEFAULT_FUEL_TYPES
            try:
                self._nearby = await _nearby(self.hass, self._api, lat, lon, radius_km)  # type: ignore[arg-type]
            except FuelFinderAuthError:
                errors["base"] = "invalid_auth"
            except FuelFinderError:
                errors["base"] = "cannot_connect"
            else:
                if not self._nearby:
                    errors["base"] = "no_stations"
                else:
                    self._data.update(
                        {
                            CONF_NAME: user_input[CONF_NAME],
                            CONF_LATITUDE: lat,
                            CONF_LONGITUDE: lon,
                            CONF_RADIUS: radius_km,
                            CONF_FUEL_TYPES: fuels,
                        }
                    )
                    return await self.async_step_stations()

        schema = vol.Schema(
            {
                vol.Required(CONF_NAME, default="Home"): TextSelector(),
                vol.Required(
                    CONF_LOCATION,
                    default={
                        CONF_LATITUDE: self.hass.config.latitude,
                        CONF_LONGITUDE: self.hass.config.longitude,
                        CONF_RADIUS: DEFAULT_RADIUS_M,
                    },
                ): LocationSelector(LocationSelectorConfig(radius=True)),
                vol.Required(CONF_FUEL_TYPES, default=DEFAULT_FUEL_TYPES): FUEL_SELECTOR,
            }
        )
        return self.async_show_form(
            step_id="location",
            data_schema=self.add_suggested_values_to_schema(schema, user_input or {}),
            errors=errors,
        )

    async def async_step_stations(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Step 3: pick stations."""
        errors: dict[str, str] = {}
        if user_input is not None:
            if not user_input.get(CONF_STATIONS):
                errors["base"] = "no_selection"
            else:
                lat, lon = self._data[CONF_LATITUDE], self._data[CONF_LONGITUDE]
                await self.async_set_unique_id(f"{lat:.4f}_{lon:.4f}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=self._data[CONF_NAME],
                    data={
                        CONF_CLIENT_ID: self._data[CONF_CLIENT_ID],
                        CONF_CLIENT_SECRET: self._data[CONF_CLIENT_SECRET],
                    },
                    options={
                        CONF_LATITUDE: lat,
                        CONF_LONGITUDE: lon,
                        CONF_RADIUS: self._data[CONF_RADIUS],
                        CONF_FUEL_TYPES: self._data[CONF_FUEL_TYPES],
                        CONF_STATIONS: user_input[CONF_STATIONS],
                        CONF_SCAN_INTERVAL: DEFAULT_SCAN_INTERVAL_MIN,
                    },
                )
        options = _station_options(self._nearby)
        return self.async_show_form(
            step_id="stations",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_STATIONS, default=[o["value"] for o in options[:10]]
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=options, multiple=True, mode=SelectSelectorMode.LIST
                        )
                    )
                }
            ),
            description_placeholders={"count": str(len(options))},
            errors=errors,
        )

    # ---------------------------------------------------------------- reauth
    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Credentials stopped working."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for new credentials."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await self._make_api(user_input).async_validate()
            except FuelFinderAuthError:
                errors["base"] = "invalid_auth"
            except FuelFinderError:
                errors["base"] = "cannot_connect"
            else:
                return self.async_update_reload_and_abort(
                    self._get_reauth_entry(), data_updates=user_input
                )
        return self.async_show_form(
            step_id="reauth_confirm", data_schema=CREDS_SCHEMA, errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Options."""
        return FuelFinderOptionsFlow()


class FuelFinderOptionsFlow(OptionsFlow):
    """Change fuels, interval, or re-pick stations."""

    def __init__(self) -> None:
        self._pending: dict[str, Any] = {}
        self._nearby: list[dict[str, Any]] = []

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        opts = dict(self.config_entry.options)
        if user_input is not None:
            loc = user_input[CONF_LOCATION]
            self._pending = {
                **opts,
                CONF_LATITUDE: float(loc[CONF_LATITUDE]),
                CONF_LONGITUDE: float(loc[CONF_LONGITUDE]),
                CONF_RADIUS: float(loc.get(CONF_RADIUS, DEFAULT_RADIUS_M)) / 1000,
                CONF_FUEL_TYPES: user_input.get(CONF_FUEL_TYPES) or DEFAULT_FUEL_TYPES,
                CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
            }
            if not user_input.get(CONF_RESELECT):
                return self.async_create_entry(data=self._pending)
            api = FuelFinderApi(
                async_get_clientsession(self.hass),
                self.config_entry.data[CONF_CLIENT_ID],
                self.config_entry.data[CONF_CLIENT_SECRET],
            )
            try:
                self._nearby = await _nearby(
                    self.hass,
                    api,
                    self._pending[CONF_LATITUDE],
                    self._pending[CONF_LONGITUDE],
                    self._pending[CONF_RADIUS],
                )
            except FuelFinderError:
                errors["base"] = "cannot_connect"
            else:
                if self._nearby:
                    return await self.async_step_stations()
                errors["base"] = "no_stations"

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_LOCATION,
                    default={
                        CONF_LATITUDE: opts.get(CONF_LATITUDE),
                        CONF_LONGITUDE: opts.get(CONF_LONGITUDE),
                        CONF_RADIUS: float(opts.get(CONF_RADIUS, 5)) * 1000,
                    },
                ): LocationSelector(LocationSelectorConfig(radius=True)),
                vol.Required(
                    CONF_FUEL_TYPES, default=opts.get(CONF_FUEL_TYPES, DEFAULT_FUEL_TYPES)
                ): FUEL_SELECTOR,
                vol.Required(
                    CONF_SCAN_INTERVAL,
                    default=opts.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_MIN),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=10, max=720, step=5, unit_of_measurement="min",
                        mode=NumberSelectorMode.BOX,
                    )
                ),
                vol.Required(CONF_RESELECT, default=False): BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)

    async def async_step_stations(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None and user_input.get(CONF_STATIONS):
            return self.async_create_entry(
                data={**self._pending, CONF_STATIONS: user_input[CONF_STATIONS]}
            )
        options = _station_options(self._nearby)
        valid = {o["value"] for o in options}
        current = [s for s in self.config_entry.options.get(CONF_STATIONS, []) if s in valid]
        return self.async_show_form(
            step_id="stations",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_STATIONS, default=current): SelectSelector(
                        SelectSelectorConfig(
                            options=options, multiple=True, mode=SelectSelectorMode.LIST
                        )
                    )
                }
            ),
            description_placeholders={"count": str(len(options))},
            errors={"base": "no_selection"} if user_input is not None else {},
        )
