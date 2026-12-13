# UK Fuel Finder for Home Assistant

Tankerkönig-style fuel prices for the UK. Uses the government's statutory **Fuel Finder** open data API (prices published within 30 minutes of a change, all UK forecourts), and ships a Lovelace card in the style of `lovelace-tankerkoenig-card`.

![card](preview.png)

## 1. Get API credentials

1. Open the GOV.UK guide: https://www.gov.uk/guidance/access-the-latest-fuel-prices-and-forecourt-data-via-api-or-email and press **Start now** (it goes to https://www.developer.fuel-finder.service.gov.uk/access-latest-fuelprices).
2. Sign in or create a **GOV.UK One Login**, then register as an **Information Recipient** and create an application. That gives you a **Client ID** and **Client secret**.
3. Stuck? Contact the Fuel Finder team: https://www.gov.uk/guidance/fuel-finder/help-and-support

Limits are 120 requests/min and 10,000/day. This integration uses roughly 60–100 a day per configured area.

## 2. Install

**HACS:** HACS → ⋮ → Custom repositories → add `https://github.com/stevencole2305/ha-uk-fuel-finder` as *Integration* → install **UK Fuel Finder** → restart.

**Manual:** copy `custom_components/uk_fuel_finder` into `/config/custom_components/` → restart.

## 3. Set up

Settings → Devices & services → Add integration → **UK Fuel Finder**

1. Paste client ID + secret.
2. Pick the centre and radius on the map (defaults to your home zone, 5 km) and the fuels you care about.
3. Tick the forecourts you want (nearest first, up to 60 offered).

Add more areas (e.g. "Work") by adding the integration again. **Configure** lets you change radius, fuels, update interval (default 30 min) or re-pick stations.

### Entities (one device per forecourt)

| Entity | State | Useful attributes |
|---|---|---|
| `sensor.<station>_unleaded_e10` (etc.) | price in **p/L** | `previous_price`, `price_change` (up/down), `last_updated`, `brand`, `street`, `postcode`, `distance_km`, `latitude`/`longitude` |
| `binary_sensor.<station>_status` | on = open now | `is_24_hours`, `opening_hours_today`, `opens_at`, `closes_at`, `amenities`, `phone` |

Fuel codes: `E10`, `E5`, `B7_STANDARD`, `B7_PREMIUM`, `B10`, `HVO`.

## 4. The card

The card is served by the integration and loaded automatically – no resource to add. (If you prefer, copy `custom_components/uk_fuel_finder/frontend/uk-fuel-prices-card.js` to `/config/www/` and add it as a JS module resource instead.) Hard-refresh the browser after installing.

Add card → **UK Fuel Prices** (it has a visual editor), or YAML:

```yaml
type: custom:uk-fuel-prices-card
title: Fuel near home
fuel_types: [E10, E5, B7_STANDARD]
sort_by: E10
show_last_updated: true
clickable_addresses: true
```

Leave `stations` out to show every station from the integration, nearest first.

| Option | Default | |
|---|---|---|
| `title` | `Fuel prices` | |
| `stations` | all | list of device IDs, or `{device, name, logo}` objects |
| `fuel_types` | `[E10, E5, B7_STANDARD]` | column order |
| `sort_by` | `none` | a fuel code |
| `show_only_cheapest` / `show_only_cheapest_count` | `false` / `3` | needs `sort_by` |
| `hide_unavailable_stations` | `false` | hide closed |
| `price_format` | `pence` | or `pounds` (`£1.429`) |
| `highlight_cheapest` | `true` | green outline on cheapest per fuel |
| `show_price_changes` | `true` | ▲▼ since last change |
| `show_address`, `show_distance`, `show_24_7_badge`, `show_opening_status` | `true` | |
| `clickable_addresses` / `map_provider` | `false` / `google` | `apple`, `waze`, `osm` |
| `show_last_updated` | `false` | |
| `font_scale` | `100` | % |
| `price_bg_color`, `price_font_color` | theme | CSS colours |

Click a price for its history; click the station name for opening info.

## Automation idea

```yaml
trigger:
  - platform: numeric_state
    entity_id: sensor.asda_eastlands_unleaded_e10
    below: 130
action:
  - service: notify.mobile_app_phone
    data:
      message: "Asda unleaded is {{ states('sensor.asda_eastlands_unleaded_e10') }}p"
```

---
Contains public sector information licensed under the Open Government Licence v3.0. Always check the price at the pump.
