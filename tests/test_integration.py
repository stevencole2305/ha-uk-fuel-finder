from datetime import datetime
from zoneinfo import ZoneInfo

from homeassistant import config_entries
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE, CONF_NAME
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.uk_fuel_finder.api import normalise_price
from custom_components.uk_fuel_finder.const import DOMAIN
from custom_components.uk_fuel_finder.hours import opening_status

BASE = "https://www.fuel-finder.service.gov.uk/api/v1"
LAT, LON = 53.4808, -2.2426

DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def station(i, dlat, brand, name, h24=False):
    return {
        "node_id": f"node{i}",
        "trading_name": name,
        "brand_name": brand,
        "public_phone_number": None,
        "temporary_closure": False,
        "permanent_closure": False,
        "is_supermarket_service_station": brand == "TESCO",
        "is_motorway_service_station": False,
        "location": {
            "latitude": LAT + dlat,
            "longitude": LON,
            "address_line_1": f"{i} HIGH STREET",
            "city": "MANCHESTER",
            "postcode": f"M{i} 1AA",
        },
        "opening_times": {
            "usual_days": {
                d: {"open": "06:00:00", "close": "22:00:00", "is_24_hours": h24} for d in DAYS
            }
        },
        "fuel_types": ["E10", "B7_STANDARD"],
        "amenities": ["car_wash"],
    }


STATIONS = [
    station(1, 0.01, "TESCO", "TESCO EXTRA CHEETHAM HILL"),
    station(2, 0.02, "BP", "BP CONNECT ROCHDALE RD", h24=True),
    station(3, 2.0, "SHELL", "FAR AWAY SHELL"),  # out of radius
]
PRICES = [
    {"node_id": "node1", "trading_name": "x", "fuel_prices": [
        {"fuel_type": "E10", "price": "0134.9000", "price_last_updated": "2026-12-12T09:00:00Z"},
        {"fuel_type": "B7_STANDARD", "price": "0141.9000", "price_last_updated": "2026-12-12T09:00:00Z"}]},
    {"node_id": "node2", "trading_name": "y", "fuel_prices": [
        {"fuel_type": "E10", "price": "0139.9000", "price_last_updated": "2026-12-12T09:00:00Z"},
        {"fuel_type": "B7_STANDARD", "price": None}]},
]


def mock_api(aioclient_mock, prices=PRICES):
    aioclient_mock.clear_requests()
    aioclient_mock.post(f"{BASE}/oauth/generate_access_token",
                        json={"data": {"access_token": "tok", "expires_in": 3600, "refresh_token": "r"}})
    aioclient_mock.get(f"{BASE}/pfs?batch-number=1", json=STATIONS)
    aioclient_mock.get(f"{BASE}/pfs/fuel-prices?batch-number=1", json=prices)


def test_price_normalise():
    assert normalise_price("0142.9000") == 142.9
    assert normalise_price("1.429") == 142.9
    assert normalise_price("0") is None
    assert normalise_price(None) is None


def test_hours():
    tz = ZoneInfo("Europe/London")
    times = {"usual_days": {d: {"open": "06:00", "close": "22:00"} for d in DAYS}}
    s = opening_status(times, datetime(2026, 12, 14, 12, 0, tzinfo=tz))
    assert s["is_open"] and s["closes_at"].hour == 22 and s["today"] == "06:00–22:00"
    s = opening_status(times, datetime(2026, 12, 14, 23, 0, tzinfo=tz))
    assert s["is_open"] is False and s["opens_at"].day == 15 and s["opens_at"].hour == 6
    # overnight
    times = {"usual_days": {d: {"open": "18:00", "close": "02:00"} for d in DAYS}}
    assert opening_status(times, datetime(2026, 12, 14, 1, 0, tzinfo=tz))["is_open"]
    # 24h
    times = {"usual_days": {d: {"is_24_hours": True} for d in DAYS}}
    s = opening_status(times, datetime(2026, 12, 14, 3, 0, tzinfo=tz))
    assert s["is_open"] and s["is_24_hours"] and s["closes_at"] is None
    assert opening_status({}, datetime(2026, 12, 14, 3, 0, tzinfo=tz))["is_open"] is None


async def test_full_flow_and_entities(hass, aioclient_mock):
    await hass.config.async_set_time_zone("Europe/London")
    mock_api(aioclient_mock)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"client_id": "id", "client_secret": "secret"})
    assert result["step_id"] == "location", result
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {
        CONF_NAME: "Home",
        "location": {CONF_LATITUDE: LAT, CONF_LONGITUDE: LON, "radius": 5000},
        "fuel_types": ["E10", "B7_STANDARD"],
    })
    assert result["step_id"] == "stations", result
    opts = result["data_schema"].schema["stations"].config["options"]
    assert [o["value"] for o in opts] == ["node1", "node2"]
    assert "1.1 km" in opts[0]["label"]
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"stations": ["node1", "node2"]})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    states = {s.entity_id: s for s in hass.states.async_all()}
    print(sorted(states))
    e10 = [s for s in states.values() if s.attributes.get("fuel_type") == "E10"]
    assert len(e10) == 2
    tesco = next(s for s in e10 if s.attributes["station_id"] == "node1")
    assert tesco.state == "134.9"
    assert tesco.attributes["unit_of_measurement"] == "p/L"
    assert tesco.attributes["brand"] == "TESCO"
    # BP diesel price is null -> entity created (station sells it) but unavailable
    assert states["sensor.bp_connect_rochdale_rd_diesel_b7"].state == "unavailable"
    status = [s for s in states.values() if s.entity_id.startswith("binary_sensor.")]
    assert len(status) == 2
    bp_status = next(s for s in status if s.attributes["station_id"] == "node2")
    assert bp_status.state == "on" and bp_status.attributes["is_24_hours"] is True

    # price change -> trend attributes on next refresh
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    coordinator = entry.runtime_data
    new = [dict(PRICES[0], fuel_prices=[{"fuel_type": "E10", "price": "0131.9000",
                                          "price_last_updated": "2026-12-12T11:00:00Z"}])]
    mock_api(aioclient_mock, new)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    calls = [str(c[1]) for c in aioclient_mock.mock_calls]
    assert any("effective-start-timestamp" in c for c in calls), calls  # incremental fetch
    tesco = hass.states.get(tesco.entity_id)
    assert tesco.state == "131.9"
    assert tesco.attributes["previous_price"] == 134.9
    assert tesco.attributes["price_change"] == "down"


async def test_bad_credentials(hass, aioclient_mock):
    aioclient_mock.post(f"{BASE}/oauth/generate_access_token", status=401, text="nope")
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"client_id": "id", "client_secret": "bad"})
    assert result["errors"] == {"base": "invalid_auth"}


async def test_options_flow(hass, aioclient_mock):
    mock_api(aioclient_mock)
    entry = MockConfigEntry(domain=DOMAIN, title="Home",
        data={"client_id": "id", "client_secret": "s"},
        options={CONF_LATITUDE: LAT, CONF_LONGITUDE: LON, "radius": 5.0,
                 "fuel_types": ["E10"], "stations": ["node1"], "scan_interval": 30})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {
        "location": {CONF_LATITUDE: LAT, CONF_LONGITUDE: LON, "radius": 5000},
        "fuel_types": ["E10", "B7_STANDARD"], "scan_interval": 60, "reselect_stations": True})
    assert result["step_id"] == "stations"
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"stations": ["node1", "node2"]})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["stations"] == ["node1", "node2"]
    assert entry.options["scan_interval"] == 60
