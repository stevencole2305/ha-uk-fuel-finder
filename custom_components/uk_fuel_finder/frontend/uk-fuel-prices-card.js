/*
 * UK Fuel Prices card - for the uk_fuel_finder integration.
 * Layout inspired by lovelace-tankerkoenig-card.
 */
const CARD_VERSION = "1.0.0";
const DOMAIN = "uk_fuel_finder";

const FUEL_LABELS = {
  E10: "Unleaded",
  E5: "Super",
  B7_STANDARD: "Diesel",
  B7_PREMIUM: "Prem. diesel",
  B10: "B10",
  HVO: "HVO",
};

const BRAND_COLOURS = {
  tesco: ["#00539f", "#fff"],
  "sainsbury": ["#f06c00", "#fff"],
  asda: ["#78be20", "#fff"],
  morrisons: ["#00563f", "#ffd400"],
  bp: ["#009900", "#ffe600"],
  shell: ["#fbce07", "#dd1d21"],
  esso: ["#e2001a", "#fff"],
  texaco: ["#e3001b", "#fff"],
  jet: ["#ffd100", "#003a70"],
  gulf: ["#ff6600", "#002f6c"],
  applegreen: ["#00a651", "#fff"],
  costco: ["#e31837", "#fff"],
  murco: ["#d71920", "#fff"],
  valero: ["#00539b", "#ffc72c"],
  moto: ["#e4002b", "#fff"],
  certas: ["#003b5c", "#fff"],
  essar: ["#00529b", "#fff"],
  harvest: ["#5b8c2a", "#fff"],
  "co-op": ["#00b1e7", "#fff"],
};

const DEFAULTS = {
  title: "Fuel prices",
  fuel_types: ["E10", "E5", "B7_STANDARD"],
  sort_by: "none",
  show_only_cheapest: false,
  show_only_cheapest_count: 3,
  hide_unavailable_stations: false,
  show_address: true,
  show_distance: true,
  clickable_addresses: false,
  map_provider: "google",
  show_last_updated: false,
  show_price_changes: true,
  highlight_cheapest: true,
  show_24_7_badge: true,
  show_opening_status: true,
  price_format: "pence",
  font_scale: 100,
  price_bg_color: "var(--secondary-background-color, var(--divider-color))",
  price_font_color: "var(--primary-text-color)",
};

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const titleCase = (s) =>
  String(s || "")
    .toLowerCase()
    .replace(/(^|[\s\-(/'])([a-z])/g, (m, p, c) => p + c.toUpperCase())
    .replace(/\b(Bp|Uk|Mfg|Ltd|Pfs)\b/g, (m) => m.toUpperCase());

function brandStyle(brand) {
  const b = (brand || "").toLowerCase();
  for (const key of Object.keys(BRAND_COLOURS)) if (b.includes(key)) return BRAND_COLOURS[key];
  let h = 0;
  for (const ch of b) h = (h * 31 + ch.charCodeAt(0)) % 360;
  return [`hsl(${h} 45% 40%)`, "#fff"];
}

function initials(brand) {
  const words = String(brand || "?").replace(/[^A-Za-z0-9 ]/g, " ").trim().split(/\s+/);
  if (words[0] && words[0].length <= 4 && words.length === 1) return words[0].toUpperCase();
  return words.slice(0, 2).map((w) => w[0]).join("").toUpperCase();
}

function relTime(iso) {
  if (!iso) return "";
  const t = new Date(String(iso).replace(" ", "T"));
  if (isNaN(t)) return "";
  const mins = Math.round((Date.now() - t.getTime()) / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  const hrs = Math.round(mins / 60);
  if (hrs < 48) return `${hrs} h ago`;
  return `${Math.round(hrs / 24)} days ago`;
}

function hhmm(iso) {
  const d = new Date(iso);
  return isNaN(d) ? "" : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

class UkFuelPricesCard extends HTMLElement {
  static getConfigElement() {
    return document.createElement("uk-fuel-prices-card-editor");
  }

  static getStubConfig() {
    return { title: "Fuel prices", fuel_types: ["E10", "B7_STANDARD"], sort_by: "E10" };
  }

  setConfig(config) {
    if (!config) throw new Error("Invalid configuration");
    if (config.show_only_cheapest && (!config.sort_by || config.sort_by === "none"))
      throw new Error("show_only_cheapest needs sort_by set to a fuel type");
    this._config = { ...DEFAULTS, ...config };
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    this._sig = null;
    if (this._hass) this._render();
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._config) return;
    const sig = this._signature();
    if (sig !== this._sig) {
      this._sig = sig;
      this._render();
    }
  }

  getCardSize() {
    return 1 + (this._lastCount || 3);
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, rows: "auto" };
  }

  // ------------------------------------------------------------ data
  _ourEntities() {
    const reg = this._hass.entities || {};
    return Object.values(reg).filter((e) => e.platform === DOMAIN && e.device_id);
  }

  _signature() {
    const ents = this._ourEntities();
    return ents
      .map((e) => {
        const s = this._hass.states[e.entity_id];
        return s ? `${e.entity_id}:${s.state}:${s.last_updated}` : e.entity_id;
      })
      .join("|") + `|${Math.floor(Date.now() / 60000)}`;
  }

  _stations() {
    const hass = this._hass;
    const byDevice = {};
    for (const e of this._ourEntities()) {
      const st = hass.states[e.entity_id];
      if (!st) continue;
      const d = (byDevice[e.device_id] ||= { device_id: e.device_id, prices: {}, status: null });
      if (e.entity_id.startsWith("binary_sensor.")) d.status = st;
      else if (st.attributes.fuel_type) d.prices[st.attributes.fuel_type] = st;
    }

    let list;
    const cfgStations = this._config.stations;
    if (Array.isArray(cfgStations) && cfgStations.length) {
      list = cfgStations
        .map((s) => (typeof s === "string" ? { device: s } : s))
        .filter((s) => byDevice[s.device])
        .map((s) => ({ ...byDevice[s.device], custom_name: s.name, custom_logo: s.logo }));
    } else {
      list = Object.values(byDevice).sort(
        (a, b) => (this._attr(a, "distance_km") ?? 999) - (this._attr(b, "distance_km") ?? 999)
      );
    }

    for (const s of list) {
      const dev = hass.devices?.[s.device_id];
      s.name = s.custom_name || titleCase(this._attr(s, "station_name") || dev?.name || "Station");
      s.brand = this._attr(s, "brand") || dev?.manufacturer || "";
      s.isOpen = s.status ? s.status.state !== "off" : true;
    }

    const c = this._config;
    if (c.hide_unavailable_stations) list = list.filter((s) => s.isOpen);

    const sortFuel = c.sort_by && c.sort_by !== "none" ? c.sort_by : null;
    if (sortFuel) {
      const p = (s) => {
        const v = parseFloat(s.prices[sortFuel]?.state);
        return isNaN(v) ? Infinity : v;
      };
      list.sort((a, b) => p(a) - p(b));
      if (c.show_only_cheapest)
        list = list.filter((s) => isFinite(p(s))).slice(0, Math.max(1, c.show_only_cheapest_count || 1));
    }
    return list;
  }

  _attr(s, key) {
    const src = s.status || Object.values(s.prices)[0];
    return src?.attributes?.[key];
  }

  _fmtPrice(v) {
    if (this._config.price_format === "pounds") return { main: `\u00a3${(v / 100).toFixed(3)}`, unit: "" };
    return { main: v.toFixed(1), unit: "p" };
  }

  _mapUrl(s) {
    const lat = this._attr(s, "latitude"),
      lon = this._attr(s, "longitude");
    const q = encodeURIComponent([s.name, this._attr(s, "street"), this._attr(s, "postcode")].filter(Boolean).join(", "));
    switch (this._config.map_provider) {
      case "apple":
        return lat != null ? `https://maps.apple.com/?ll=${lat},${lon}&q=${q}` : `https://maps.apple.com/?q=${q}`;
      case "waze":
        return lat != null ? `https://waze.com/ul?ll=${lat},${lon}&navigate=yes` : `https://waze.com/ul?q=${q}`;
      case "osm":
        return lat != null ? `https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=17/${lat}/${lon}` : "#";
      default:
        return lat != null
          ? `https://www.google.com/maps/search/?api=1&query=${lat},${lon}`
          : `https://www.google.com/maps/search/?api=1&query=${q}`;
    }
  }

  // ------------------------------------------------------------ render
  _render() {
    const c = this._config;
    const fuels = (c.fuel_types && c.fuel_types.length ? c.fuel_types : DEFAULTS.fuel_types).map(String);
    let stations = [];
    let error = null;
    try {
      stations = this._stations();
    } catch (e) {
      error = e.message;
    }
    this._lastCount = stations.length;

    // cheapest per fuel among displayed stations
    const cheapest = {};
    for (const f of fuels) {
      const vals = stations.map((s) => parseFloat(s.prices[f]?.state)).filter((v) => !isNaN(v));
      if (vals.length > 1) cheapest[f] = Math.min(...vals);
    }

    const rows = stations.map((s) => this._row(s, fuels, cheapest)).join("");
    const empty = error
      ? `<div class="empty">${esc(error)}</div>`
      : `<div class="empty">No stations found. Set up the UK Fuel Finder integration first.</div>`;

    this.shadowRoot.innerHTML = `
      <style>${STYLE}</style>
      <ha-card style="--ff-scale:${(Number(c.font_scale) || 100) / 100};--ff-price-bg:${esc(c.price_bg_color)};--ff-price-fg:${esc(c.price_font_color)}">
        ${c.title ? `<h1 class="card-header">${esc(c.title)}</h1>` : ""}
        <div class="stations ${c.title ? "" : "no-title"}">${rows || empty}</div>
      </ha-card>`;

    this.shadowRoot.querySelectorAll("[data-entity]").forEach((el) =>
      el.addEventListener("click", (ev) => {
        ev.stopPropagation();
        const event = new Event("hass-more-info", { bubbles: true, composed: true });
        event.detail = { entityId: el.dataset.entity };
        this.dispatchEvent(event);
      })
    );
  }

  _row(s, fuels, cheapest) {
    const c = this._config;
    const [bg, fg] = brandStyle(s.brand);
    const logo = s.custom_logo
      ? `<img class="logo img" src="${esc(s.custom_logo)}" alt="">`
      : `<div class="logo" style="background:${bg};color:${fg}">${esc(initials(s.brand))}</div>`;

    const street = this._attr(s, "street"),
      city = this._attr(s, "city"),
      postcode = this._attr(s, "postcode");
    const addrText = [titleCase(street), titleCase(city), postcode].filter(Boolean).join(", ");
    const addr =
      c.show_address && addrText
        ? c.clickable_addresses
          ? `<a class="addr" href="${esc(this._mapUrl(s))}" target="_blank" rel="noopener">${esc(addrText)}</a>`
          : `<div class="addr">${esc(addrText)}</div>`
        : "";

    const badges = [];
    const st = s.status?.attributes || {};
    if (c.show_distance && st.distance_km != null) badges.push(`<span class="badge">${Number(st.distance_km).toFixed(1)} km</span>`);
    if (c.show_24_7_badge && st.is_24_hours) badges.push(`<span class="badge ok">24/7</span>`);
    if (c.show_opening_status && s.status) {
      if (s.status.state === "off") {
        const opens = st.opens_at ? ` \u00b7 opens ${esc(hhmm(st.opens_at))}` : "";
        badges.push(`<span class="badge bad">${st.temporary_closure ? "Temporarily closed" : "Closed"}${opens}</span>`);
      } else if (st.closes_at) {
        const mins = (new Date(st.closes_at) - Date.now()) / 60000;
        if (mins <= 60) badges.push(`<span class="badge warn">Closes ${esc(hhmm(st.closes_at))}</span>`);
      }
    }

    let newest = null;
    const prices = fuels
      .map((f) => {
        const ent = s.prices[f];
        const label = FUEL_LABELS[f] || f;
        const v = parseFloat(ent?.state);
        if (!ent || isNaN(v)) return `<div class="price na"><span class="fuel">${esc(label)}</span><span class="val">\u2013</span></div>`;
        const upd = ent.attributes.last_updated;
        if (upd && (!newest || upd > newest)) newest = upd;
        const { main, unit } = this._fmtPrice(v);
        const ch = ent.attributes.price_change;
        const arrow =
          c.show_price_changes && ch
            ? `<span class="trend ${ch}" title="was ${esc(ent.attributes.previous_price)}p">${ch === "up" ? "\u25b2" : "\u25bc"}</span>`
            : "";
        const best = c.highlight_cheapest && cheapest[f] === v ? " best" : "";
        return `<div class="price${best}" data-entity="${esc(ent.entity_id)}" title="${esc(ent.attributes.fuel_name || label)}${upd ? " \u00b7 updated " + esc(relTime(upd)) : ""}">
          <span class="fuel">${esc(label)}</span>
          <span class="val">${esc(main)}<small>${unit}</small>${arrow}</span>
        </div>`;
      })
      .join("");

    const updated = c.show_last_updated && newest ? `<div class="updated">Updated ${esc(relTime(newest))}</div>` : "";
    const statusId = s.status?.entity_id;

    return `
      <div class="station ${s.isOpen ? "" : "closed"}">
        ${logo}
        <div class="info" ${statusId ? `data-entity="${esc(statusId)}"` : ""}>
          <div class="name">${esc(s.name)}</div>
          ${addr}
          ${badges.length ? `<div class="badges">${badges.join("")}</div>` : ""}
          ${updated}
        </div>
        <div class="prices">${prices}</div>
      </div>`;
  }
}

const STYLE = `
  :host { display:block; }
  ha-card { overflow:hidden; font-size: calc(14px * var(--ff-scale,1)); }
  .card-header { margin:0; padding: 16px 16px 4px; font-size: 1.5em; font-weight: 400; line-height: 1.3; }
  .stations { padding: 4px 8px 8px; }
  .stations.no-title { padding-top: 8px; }
  .empty { padding: 16px; color: var(--secondary-text-color); }
  .station { display:flex; align-items:center; gap: 12px; padding: 10px 8px; border-radius: 12px; }
  .station + .station { border-top: 1px solid var(--divider-color); border-radius: 0; }
  .station.closed { opacity: .55; }
  .logo { flex: 0 0 auto; width: 2.9em; height: 2.9em; border-radius: 50%; display:flex; align-items:center; justify-content:center;
          font-weight: 700; font-size: .85em; letter-spacing: .02em; box-shadow: 0 1px 3px rgba(0,0,0,.25); overflow:hidden; }
  .logo.img { object-fit: contain; background: #fff; padding: 3px; box-sizing: border-box; }
  .info { flex: 1 1 auto; min-width: 0; cursor: pointer; }
  .name { font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .addr { display:block; color: var(--secondary-text-color); font-size: .85em; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; text-decoration: none; }
  a.addr:hover { text-decoration: underline; }
  .badges { display:flex; flex-wrap: wrap; gap: 4px; margin-top: 4px; }
  .badge { font-size: .72em; padding: 1px 7px; border-radius: 10px; background: var(--secondary-background-color, rgba(127,127,127,.15));
           color: var(--secondary-text-color); white-space: nowrap; }
  .badge.ok { background: rgba(67,160,71,.18); color: var(--success-color, #43a047); }
  .badge.warn { background: rgba(255,152,0,.18); color: var(--warning-color, #ff9800); }
  .badge.bad { background: rgba(219,68,55,.18); color: var(--error-color, #db4437); }
  .updated { font-size: .72em; color: var(--secondary-text-color); margin-top: 3px; }
  .prices { flex: 0 0 auto; display:flex; gap: 6px; }
  .price { display:flex; flex-direction: column; align-items: center; justify-content:center; min-width: 4.6em; padding: 5px 6px;
           border-radius: 10px; background: var(--ff-price-bg); color: var(--ff-price-fg); cursor: pointer; box-sizing: border-box;
           border: 2px solid transparent; }
  .price.best { border-color: var(--success-color, #43a047); }
  .price.na { opacity: .5; cursor: default; }
  .fuel { font-size: .68em; text-transform: uppercase; letter-spacing: .04em; color: var(--secondary-text-color); white-space: nowrap; }
  .val { font-size: 1.15em; font-weight: 600; font-variant-numeric: tabular-nums; white-space: nowrap; }
  .val small { font-size: .65em; font-weight: 500; margin-left: 1px; }
  .trend { font-size: .6em; margin-left: 3px; vertical-align: middle; }
  .trend.up { color: var(--error-color, #db4437); }
  .trend.down { color: var(--success-color, #43a047); }
  @media (max-width: 480px) {
    .station { flex-wrap: wrap; }
    .prices { width: 100%; justify-content: flex-end; }
  }
`;

// ------------------------------------------------------------ editor
const FUEL_OPTIONS = Object.entries(FUEL_LABELS).map(([value, label]) => ({ value, label: `${label} (${value})` }));

class UkFuelPricesCardEditor extends HTMLElement {
  setConfig(config) {
    this._config = { ...config };
    this._render();
  }
  set hass(hass) {
    this._hass = hass;
    if (this._form) this._form.hass = hass;
  }
  _schema() {
    return [
      { name: "title", selector: { text: {} } },
      { name: "stations", selector: { device: { integration: DOMAIN, multiple: true } } },
      { name: "fuel_types", selector: { select: { multiple: true, options: FUEL_OPTIONS, reorder: true } } },
      {
        type: "grid",
        name: "",
        schema: [
          { name: "sort_by", selector: { select: { mode: "dropdown", options: [{ value: "none", label: "None" }, ...FUEL_OPTIONS] } } },
          { name: "price_format", selector: { select: { mode: "dropdown", options: [{ value: "pence", label: "142.9p" }, { value: "pounds", label: "\u00a31.429" }] } } },
          { name: "show_only_cheapest", selector: { boolean: {} } },
          { name: "show_only_cheapest_count", selector: { number: { min: 1, max: 20, mode: "box" } } },
        ],
      },
      {
        type: "expandable",
        name: "",
        title: "Display",
        schema: [
          {
            type: "grid",
            name: "",
            schema: [
              { name: "show_address", selector: { boolean: {} } },
              { name: "clickable_addresses", selector: { boolean: {} } },
              { name: "show_distance", selector: { boolean: {} } },
              { name: "show_last_updated", selector: { boolean: {} } },
              { name: "show_price_changes", selector: { boolean: {} } },
              { name: "highlight_cheapest", selector: { boolean: {} } },
              { name: "show_24_7_badge", selector: { boolean: {} } },
              { name: "show_opening_status", selector: { boolean: {} } },
              { name: "hide_unavailable_stations", selector: { boolean: {} } },
              { name: "map_provider", selector: { select: { mode: "dropdown", options: ["google", "apple", "waze", "osm"] } } },
              { name: "font_scale", selector: { number: { min: 60, max: 160, step: 5, unit_of_measurement: "%" } } },
            ],
          },
        ],
      },
    ];
  }
  _render() {
    if (!this._form) {
      this._form = document.createElement("ha-form");
      this._form.computeLabel = (s) =>
        ({
          title: "Title",
          stations: "Stations (leave empty for all, nearest first)",
          fuel_types: "Fuel types",
          sort_by: "Sort by",
          price_format: "Price format",
          show_only_cheapest: "Only show cheapest",
          show_only_cheapest_count: "How many",
          show_address: "Show address",
          clickable_addresses: "Address opens map",
          show_distance: "Show distance",
          show_last_updated: "Show last updated",
          show_price_changes: "Show price change arrows",
          highlight_cheapest: "Highlight cheapest",
          show_24_7_badge: "24/7 badge",
          show_opening_status: "Opening status",
          hide_unavailable_stations: "Hide closed stations",
          map_provider: "Map provider",
          font_scale: "Font size",
        })[s.name] ?? s.name;
      this._form.addEventListener("value-changed", (ev) => {
        const value = { ...ev.detail.value };
        // keep per-station custom names/logos set in YAML
        const prev = (this._config.stations || []).filter((s) => typeof s === "object");
        if (Array.isArray(value.stations))
          value.stations = value.stations.map((id) => prev.find((p) => p.device === id) || id);
        if (!value.stations?.length) delete value.stations;
        // don't write unchanged defaults into the YAML
        for (const [k, v] of Object.entries(DEFAULTS))
          if (k !== "title" && JSON.stringify(value[k]) === JSON.stringify(v) && !(k in this._config)) delete value[k];
        this._config = value;
        this.dispatchEvent(new CustomEvent("config-changed", { detail: { config: value }, bubbles: true, composed: true }));
      });
      this.appendChild(this._form);
    }
    const data = { ...DEFAULTS, ...this._config };
    if (Array.isArray(data.stations)) data.stations = data.stations.map((s) => (typeof s === "string" ? s : s.device));
    this._form.hass = this._hass;
    this._form.data = data;
    this._form.schema = this._schema();
  }
}

if (!customElements.get("uk-fuel-prices-card")) {
  customElements.define("uk-fuel-prices-card", UkFuelPricesCard);
  customElements.define("uk-fuel-prices-card-editor", UkFuelPricesCardEditor);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "uk-fuel-prices-card",
    name: "UK Fuel Prices",
    description: "Forecourt prices from the UK Fuel Finder integration",
    preview: true,
    documentationURL: "https://github.com/stevencole2305/ha-uk-fuel-finder",
  });
  console.info(`%c UK-FUEL-PRICES-CARD %c ${CARD_VERSION} `, "background:#00539f;color:#fff", "background:#ddd;color:#000");
}
