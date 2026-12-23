/* VerbrauchsMonitor dashboard card – v0.1.2 R0295 */
// Build a compact signature from integration-owned sensor states. HA may
// publish a new hass object for unrelated entities; those updates must not
// rebuild these cards or interrupt open native controls.
function vmCardStateSignature(hass, prefix) {
  const states = hass?.states || {};
  const ids = Object.keys(states).filter((id) => id.startsWith("sensor.verbrauchsmonitor_") || Boolean(states[id]?.attributes?.vm_role));
  ids.sort();
  return `${hass?.locale?.language || "de"}|${ids.map((id) => {
    const s = states[id];
    const a = s?.attributes || {};
    return [id, s?.state, a.vm_role, a.meter_status, a.card_meter_id, a.meter_id,
      a.card_meter_name, a.meter_name, a.unit_of_measurement,
      a.suggested_display_precision, a.last_reset_at, a.period_start_at,
      a.last_reset, a.period_start, a.vm_current_reading, a.consumption_baseline_source, a.feed_in_baseline_source, a.consumption_baseline_updated_at, a.feed_in_baseline_updated_at, JSON.stringify(a.vm_physical_readings || []), a.vm_energy_delta, a.vm_billing_energy_kwh, a.vm_billing_energy_reading, a.vm_billing_energy_start, a.vm_billing_energy_end, a.vm_energy_amount, a.vm_base_amount, a.vm_total_costs, a.vm_corrections, a.vm_advances, a.vm_additional_payments, a.vm_credits, a.vm_extra_charges, a.vm_additional_payment_count, a.vm_correction_count, a.vm_gross_tariff_ct_kwh, a.vm_balance_reconciled, a.billing_status, a.vm_billing_period_start, a.vm_billing_period_end, JSON.stringify(a.monthly_advance_groups || []),
      a.forecast_consumption_enabled, a.forecast_feed_in_enabled, a.vm_monthly_average, a.vm_payments_total, a.vm_annual_base_gross, a.vm_baseline_reading, a.vm_display_balance, a.vm_observed_at, a.vm_current_reading_source, a.vm_current_reading_date, a.vm_next_month, a.vm_power_display, a.vm_power_comparison, JSON.stringify(a.vm_period_progress), JSON.stringify(a.vm_missing_billing_fields),
      a.vm_role?.includes("_forecast_") ? JSON.stringify(a) : ""].join("~");
  }).join("|")}`;
}

class VerbrauchsMonitorCard extends HTMLElement {
  setConfig(config) { this.config = config || {}; this._stateSignature = null; }
  set hass(hass) {
    this._hass = hass;
    const signature = vmCardStateSignature(hass, "sensor.");
    if (signature !== this._stateSignature) {
      this._stateSignature = signature;
      this.render();
    }
  }
  getCardSize() { return Math.max(2, Math.ceil((this.querySelectorAll?.(".tile").length || 0) / 2) + 2); }

  render() {
    if (!this._hass) return;
    const lang = (this._hass.locale?.language || "de").toLowerCase().startsWith("de") ? "de" : "en";
    const text = (de, en) => lang === "de" ? de : en;
    const allStates = Object.values(this._hass.states).filter((state) =>
      state.entity_id.startsWith("sensor.") && state.attributes?.vm_role
    );
    const brightness = allStates.find((state) => state.attributes.vm_role === "outdoor_illuminance");
    const meterStates = allStates.filter((state) =>
      state.attributes.vm_role !== "outdoor_illuminance" &&
      String(state.attributes.meter_status || "").trim().toLowerCase() === "aktiv"
    );
    const groups = new Map();
    for (const state of meterStates) {
      const key = String(state.attributes.card_meter_id || state.attributes.meter_id || state.attributes.meter_number || state.entity_id);
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(state);
    }
    const meters = [...groups.entries()].map(([id, states]) => {
      const meta = states.find((state) => state.attributes.card_meter_name || state.attributes.meter_name) || states[0];
      const name = meta.attributes.card_meter_name || meta.attributes.meter_name || text("Stromzähler", "Electricity meter");
      return { id, name: String(name), states };
    }).sort((a, b) => a.name.localeCompare(b.name, lang));

    const hasValue = (state) => Boolean(state) &&
      !["unknown", "unavailable", "none", ""].includes(String(state.state).toLowerCase()) &&
      Number.isFinite(Number(state.state));
    const format = (state) => {
      if (!hasValue(state)) return "";
      const unit = state.attributes.unit_of_measurement || "";
      const number = Number(state.state);
      const isCurrency = unit === "€" || unit === "EUR" || state.attributes.device_class === "monetary";
      const unitPrecision = { W: 0, kW: 2, Wh: 0, kWh: 3, MWh: 3, "ct/kWh": 2, "%": 1, "°C": 1 };
      const configuredPrecision = state.attributes.suggested_display_precision ?? state.attributes.display_precision;
      const isKwh = unit.toLowerCase() === "kwh";
      const precision = isCurrency ? 2 : isKwh ? 3 :
        Number.isInteger(Number(configuredPrecision))
          ? Math.max(0, Math.min(8, Number(configuredPrecision)))
          : (unitPrecision[unit] ?? 2);
      const shown = new Intl.NumberFormat(this._hass.locale?.language || "de-DE", {
        minimumFractionDigits: isCurrency ? 2 : isKwh ? 3 : 0,
        maximumFractionDigits: precision
      }).format(number);
      return `${shown}${unit ? ` ${unit}` : ""}`;
    };
    const escape = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    })[char]);
    const tile = (title, state, icon) => `
      <div class="tile"><ha-icon icon="${icon}"></ha-icon><div class="copy">
        <div class="title">${escape(title)}</div><div class="value">${escape(format(state))}</div>
      </div></div>`;
    const find = (states, role) => states.find((state) => state.attributes.vm_role === role);

    const storageKey = `verbrauchsmonitor-card-meter:${this.config.card_storage_key || `${this.config.title || "default"}:${meters.map((meter) => meter.id).join(",")}`}`;
    if (!this._selectedMeterId) {
      try { this._selectedMeterId = localStorage.getItem(storageKey) || ""; } catch (_) { /* local storage may be disabled */ }
    }
    if (!this._selectedMeterId || !meters.some((meter) => meter.id === this._selectedMeterId)) {
      this._selectedMeterId = meters[0]?.id || "";
    }
    const selected = meters.find((meter) => meter.id === this._selectedMeterId);
    const options = meters.map((meter) =>
      `<option value="${escape(meter.id)}" ${meter.id === this._selectedMeterId ? "selected" : ""}>${escape(meter.name)}</option>`
    ).join("");

    let content = "";
    if (!meters.length) {
      content = `<div class="empty">${text("Noch kein Stromzähler konfiguriert. Bitte zuerst einen Stromzähler im VerbrauchsMonitor anlegen.", "No electricity meter configured yet. Add an electricity meter in VerbrauchsMonitor first.")}</div>`;
    } else if (selected) {
      const states = selected.states;
      const consumption = [
        ["consumption_power", text("Aktueller Verbrauch", "Current consumption"), "mdi:flash"],
        ["consumption_counter", text("Zählerstand Verbrauch", "Consumption meter reading"), "mdi:counter"],
        ["consumption_today", text("Verbrauch heute", "Consumption today"), "mdi:calendar-today"],
        ["consumption_balance", text("Kontostand Verbrauch", "Consumption balance"), "mdi:cash"],
        ["consumption_gross_price", text("Arbeitspreis", "Energy price"), "mdi:currency-eur"],
        ["consumption_forecast_annual_balance", text("Jahresprognose Verbrauch", "Annual consumption forecast"), "mdi:chart-timeline-variant"],
        ["consumption_forecast_monthly_advance", text("Empfohlener Monatsabschlag", "Recommended monthly advance"), "mdi:cash-clock"]
      ];
      const feedIn = [
        ["feed_in_power", text("Aktuelle Einspeisung", "Current feed-in"), "mdi:transmission-tower-export"],
        ["feed_in_counter", text("Zählerstand Einspeisung", "Feed-in meter reading"), "mdi:counter"],
        ["feed_in_today", text("Einspeisung heute", "Feed-in today"), "mdi:calendar-today"],
        ["feed_in_balance", text("Guthaben Einspeisung", "Feed-in balance"), "mdi:cash-plus"],
        ["feed_in_gross_price", text("Einspeisevergütung", "Feed-in tariff"), "mdi:currency-eur"],
        ["feed_in_forecast_annual_balance", text("Jahresprognose Einspeisung", "Annual feed-in forecast"), "mdi:chart-timeline-variant"],
        ["feed_in_forecast_monthly_advance", text("Empfohlener Einspeisebetrag", "Recommended feed-in amount"), "mdi:cash-clock"]
      ];
      const visibleValues = Array.isArray(this.config.visible_values) ? this.config.visible_values : null;
      const isVisible = (role) => !visibleValues || visibleValues.includes(role);
      const renderSection = (title, rows, css) => {
        const configuredOrder = Array.isArray(this.config[`${css === "consumption" ? "consumption" : "feed_in"}_order`])
          ? this.config[`${css === "consumption" ? "consumption" : "feed_in"}_order`] : [];
        const orderedRows = [...rows].sort((a, b) => {
          const ai = configuredOrder.indexOf(a[0]); const bi = configuredOrder.indexOf(b[0]);
          return (ai < 0 ? 999 : ai) - (bi < 0 ? 999 : bi);
        });
        const tiles = orderedRows.map(([role, label, icon]) => {
          const state = find(states, role);
          const shouldRender = isVisible(role) && hasValue(state);
          if (!shouldRender) return "";
          if (role === "feed_in_power") {
            const displayState = { ...state, state: String(state.attributes.vm_power_display ?? "unavailable") };
            return tile(label, displayState, icon);
          }
          return tile(label, state, icon);
        }).filter(Boolean).join("");
        return tiles ? `<section class="data-section ${css}"><h2>${escape(/:$/.test(title) ? title : `${title}:`)}</h2><div class="tiles">${tiles}</div></section>` : "";
      };
      const hasConsumption = states.some((state) => String(state.attributes.vm_role).startsWith("consumption_"));
      const hasFeedIn = states.some((state) => String(state.attributes.vm_role).startsWith("feed_in_"));
      content = `${renderSection(text("Verbrauch", "Consumption"), consumption, "consumption")}
        ${renderSection(text("Einspeisung", "Feed-in"), feedIn, "feed-in")}
        ${!hasConsumption && !hasFeedIn ? `<div class="empty">${text("Für diesen Stromzähler sind noch keine Messwerte verfügbar.", "No readings are available for this electricity meter yet.")}</div>` : ""}
        ${hasValue(brightness) ? `<div class="environment"><span>${text("Außenhelligkeit", "Outdoor illuminance")}</span><strong>${escape(format(brightness))}</strong></div>` : ""}`;
    }

    this.innerHTML = `<ha-card header="${escape(this.config.title ?? "VerbrauchsMonitor")}">
      <div class="content">
        ${meters.length && this.config.show_meter_selector !== false ? `<div class="meter-picker"><label for="meter-select">${text("Stromzähler auswählen", "Select electricity meter")}</label>
          <select id="meter-select" aria-label="${text("Stromzähler auswählen", "Select electricity meter")}" ${meters.length === 1 ? "disabled" : ""}>${options}</select></div>` : ""}
        ${content}
      </div></ha-card>
      <style>
        :host{display:block}ha-card{overflow:hidden}.content{padding:8px 16px 16px;display:grid;gap:10px}ha-card .card-header{padding-bottom:4px}
        .meter-picker{display:grid;grid-template-columns:minmax(0,1fr);gap:7px;padding:12px;border:1px solid var(--divider-color);border-radius:12px;background:var(--secondary-background-color)}
        .meter-picker label{font-size:13px;font-weight:600;color:var(--secondary-text-color)}
        .meter-picker select{width:100%;min-height:44px;padding:8px 36px 8px 12px;border:1px solid var(--outline-color,var(--divider-color));border-radius:8px;background:var(--card-background-color);color:var(--primary-text-color);font:inherit}
        .data-section{display:grid;gap:10px}.data-section h2{margin:0;padding-bottom:8px;border-bottom:1px solid var(--divider-color);font-size:16px;font-weight:650;color:var(--primary-text-color)}
        .tiles{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
        .tile{min-width:0;min-height:68px;box-sizing:border-box;display:flex;align-items:center;gap:12px;padding:12px;border:1px solid var(--divider-color);border-radius:10px;background:var(--card-background-color)}
        .tile ha-icon{color:var(--state-icon-color,var(--primary-color));--mdc-icon-size:24px;flex:0 0 auto}.copy{min-width:0}.title{font-size:13px;font-weight:500;color:var(--secondary-text-color);overflow-wrap:anywhere;white-space:normal;line-height:1.35}
        .value{margin-top:4px;font-size:16px;font-weight:600;color:var(--primary-text-color);overflow-wrap:anywhere}.empty{padding:14px;border:1px dashed var(--divider-color);border-radius:10px;color:var(--secondary-text-color)}
        .environment{display:flex;justify-content:space-between;gap:12px;padding-top:10px;border-top:1px solid var(--divider-color);font-size:13px;color:var(--secondary-text-color)}.environment strong{color:var(--primary-text-color)}
        @media(max-width:520px){.tiles{grid-template-columns:1fr}.content{padding:12px}}
      </style>`;

    const selector = this.querySelector("#meter-select");
    if (selector) selector.addEventListener("change", (event) => {
      this._selectedMeterId = event.target.value;
      try { localStorage.setItem(storageKey, this._selectedMeterId); } catch (_) { /* local storage may be disabled */ }
      window.dispatchEvent(new CustomEvent("verbrauchsmonitor-meter-selected", { detail: { storageKey, meterId: this._selectedMeterId } }));
      this.render();
    });
  }

  escape(value) {
    return String(value ?? "").replace(/[&<>"']/g, (char) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    })[char]);
  }
  static getConfigElement() { return document.createElement("verbrauchsmonitor-card-editor"); }
  static getStubConfig() { return { type: "custom:verbrauchsmonitor-card", title: "VerbrauchsMonitor" }; }
}
class VerbrauchsMonitorCardEditor extends HTMLElement {
  connectedCallback() {
    this._meterSelectionListener = (event) => {
      const expected = `verbrauchsmonitor-card-meter:${this.config?.card_storage_key || `${this.config?.title || "default"}:`}`;
      if (event.detail?.storageKey === expected) {
        this._selectedMeterId = event.detail.meterId;
        this._requestEditorRender();
      }
    };
    this._focusOutListener = () => queueMicrotask(() => {
      if (this._renderPending && !this.matches(":focus-within")) {
        this._renderPending = false;
        this.render();
      }
    });
    this.addEventListener("focusout", this._focusOutListener);
    window.addEventListener("verbrauchsmonitor-meter-selected", this._meterSelectionListener);
  }
  disconnectedCallback() {
    if (this._meterSelectionListener) window.removeEventListener("verbrauchsmonitor-meter-selected", this._meterSelectionListener);
    if (this._focusOutListener) this.removeEventListener("focusout", this._focusOutListener);
  }
  _requestEditorRender() {
    if (this.matches(":focus-within")) { this._renderPending = true; return; }
    this.render();
  }
  setConfig(config) {
    const next = config || {};
    if (this.config && JSON.stringify(this.config) === JSON.stringify(next)) return;
    this.config = { ...next };
    if (this._editorInitialized) this.render();
  }
  set hass(hass) {
    this._hass = hass;
    // HA pushes frequent state updates while the config dialog is open.
    // Render once to initialize; subsequent updates must not replace focused
    // inputs/selects or discard the user's in-progress draft.
    if (!this._editorInitialized) {
      this._editorInitialized = true;
      this.render();
    }
  }

  _save(update) {
    this.config = { ...this.config, ...update };
    this.dispatchEvent(new CustomEvent("config-changed", {
      detail: { config: this.config }, bubbles: true, composed: true
    }));
    this.render();
  }

  render() {
    if (!this.config) return;
    // Give each Lovelace card a persistent identity so duplicate cards do not
    // overwrite one another's remembered meter selection.
    if (!this.config.card_storage_key) {
      const key = globalThis.crypto?.randomUUID?.() || `vm-card-${Date.now()}-${Math.random().toString(36).slice(2)}`;
      this._save({ card_storage_key: key });
      return;
    }
    const lang = (this._hass?.locale?.language || "de").toLowerCase().startsWith("de") ? "de" : "en";
    const t = (de, en) => lang === "de" ? de : en;
    const catalog = [
      { group: "consumption", title: t("Verbrauch", "Consumption"), values: [
        ["consumption_power", t("Aktueller Verbrauch", "Current consumption")],
        ["consumption_counter", t("Zählerstand Verbrauch", "Consumption meter reading")],
        ["consumption_today", t("Verbrauch heute", "Consumption today")],
        ["consumption_balance", t("Kontostand Verbrauch", "Consumption balance")],
        ["consumption_gross_price", t("Arbeitspreis", "Energy price")],
        ["consumption_forecast_annual_balance", t("Jahresprognose Verbrauch", "Annual consumption forecast")],
        ["consumption_forecast_monthly_advance", t("Empfohlener Monatsabschlag", "Recommended monthly advance")]
      ]},
      { group: "feed_in", title: t("Einspeisung", "Feed-in"), values: [
        ["feed_in_power", t("Aktuelle Einspeisung", "Current feed-in")],
        ["feed_in_counter", t("Zählerstand Einspeisung", "Feed-in meter reading")],
        ["feed_in_today", t("Einspeisung heute", "Feed-in today")],
        ["feed_in_balance", t("Guthaben Einspeisung", "Feed-in balance")],
        ["feed_in_gross_price", t("Einspeisevergütung", "Feed-in tariff")],
        ["feed_in_forecast_annual_balance", t("Jahresprognose Einspeisung", "Annual feed-in forecast")],
        ["feed_in_forecast_monthly_advance", t("Empfohlener Einspeisebetrag", "Recommended feed-in amount")]
      ]}
    ];
    const allRoles = catalog.flatMap((group) => group.values.map(([role]) => role));
    const storageKey = `verbrauchsmonitor-card-meter:${this.config.card_storage_key || `${this.config.title || "default"}:`}`;
    if (!this._selectedMeterId) {
      try { this._selectedMeterId = localStorage.getItem(storageKey) || ""; } catch (_) { /* local storage optional */ }
    }
    const selectedMeterStates = Object.values(this._hass?.states || {}).filter((state) =>
      state.entity_id.startsWith("sensor.") && state.attributes?.vm_role &&
      String(state.attributes.meter_status || "").trim().toLowerCase() === "aktiv" &&
      String(state.attributes.card_meter_id || state.attributes.meter_id || "") === String(this._selectedMeterId || "")
    );
    const availableRoles = new Set(selectedMeterStates.map((state) => state.attributes.vm_role));
    if (!this._selectedMeterId) allRoles.forEach(role => availableRoles.add(role));
    const legacyDefaults = [
      "consumption_power", "consumption_counter", "consumption_balance",
      "consumption_forecast_annual_balance", "consumption_forecast_monthly_advance",
      "feed_in_power", "feed_in_counter", "feed_in_balance",
      "feed_in_forecast_annual_balance", "feed_in_forecast_monthly_advance"
    ];
    const selected = Array.isArray(this.config.visible_values) ? [...this.config.visible_values] : legacyDefaults.filter((role) => allRoles.includes(role));
    const groups = catalog.map((group) => {
      const orderKey = `${group.group}_order`;
      const configuredOrder = Array.isArray(this.config[orderKey]) ? this.config[orderKey] : [];
      const meterValues = group.values.filter(([role]) => availableRoles.has(role));
      const orderedSelected = meterValues.filter(([role]) => selected.includes(role)).sort((a, b) => {
        const ai = configuredOrder.indexOf(a[0]); const bi = configuredOrder.indexOf(b[0]);
        return (ai < 0 ? 999 : ai) - (bi < 0 ? 999 : bi);
      });
      const chips = orderedSelected.map(([role, label], index) =>
        `<span class="chip" draggable="true" data-drag-role="${role}" data-order-key="${orderKey}"><span class="drag-handle" aria-hidden="true">↕</span>${label}<button type="button" data-move-up="${role}" data-group="${group.group}" aria-label="${t("Nach oben", "Move up")}" ${index===0?"disabled":""}>↑</button><button type="button" data-move-down="${role}" data-group="${group.group}" aria-label="${t("Nach unten", "Move down")}" ${index===orderedSelected.length-1?"disabled":""}>↓</button><button type="button" data-remove="${role}" aria-label="${t("Entfernen", "Remove")}: ${label}">×</button></span>`
      ).join("");
      const available = meterValues.filter(([role]) => !selected.includes(role));
      const addOptions = available.map(([role, label]) => `<option value="${role}">${label}</option>`).join("");
      return `<section class="group"><h4>${group.title}</h4><div class="chips">${chips || `<span class="muted">${t("Keine Werte ausgewählt", "No values selected")}</span>`}</div>
        <div class="add-row"><select data-add-select="${group.group}" ${available.length ? "" : "disabled"}><option value="">${t("Wert hinzufügen …", "Add value …")}</option>${addOptions}</select>
        <button type="button" data-add="${group.group}" ${available.length ? "" : "disabled"}>${t("Hinzufügen", "Add")}</button></div></section>`;
    }).join("");
    this.innerHTML = `<div class="editor"><label class="title-label">${t("Titel", "Title")}<input id="title" type="text" value="${String(this.config.title ?? "VerbrauchsMonitor").replace(/&/g,"&amp;").replace(/"/g,"&quot;")}"></label>
      <label class="selector-toggle"><input id="show-meter-selector" type="checkbox" ${this.config.show_meter_selector === false ? "" : "checked"}> ${t("Stromzähler-Auswahl in der Karte anzeigen", "Show meter selector on the card")}</label>
      <p class="hint">${t("Wähle die angezeigten Werte aus. Nicht gewünschte Werte kannst du über × entfernen und später wieder hinzufügen.", "Choose which values are shown. Remove unwanted values with × and add them again later.")}</p>${groups}</div>
      <style>.editor{display:grid;gap:14px;padding:12px;color:var(--primary-text-color)}.title-label{display:flex;gap:12px;align-items:center}.editor input,.editor select{min-width:0;padding:9px;background:var(--card-background-color);color:var(--primary-text-color);border:1px solid var(--divider-color);border-radius:7px}.title-label input{flex:1}.selector-toggle{display:flex;align-items:center;gap:8px}.hint,.muted{margin:0;color:var(--secondary-text-color);font-size:13px}.group{display:grid;gap:9px;padding:12px;border:1px solid var(--divider-color);border-radius:10px}.group h4{margin:0;font-size:15px}.chips{display:flex;flex-wrap:wrap;gap:7px}.chip{display:inline-flex;align-items:center;gap:8px;padding:6px 8px;border-radius:18px;background:var(--secondary-background-color);font-size:13px}.chip button{border:0;border-radius:50%;width:22px;height:22px;padding:0;background:var(--divider-color);color:var(--primary-text-color);font-size:14px;line-height:20px;cursor:pointer}.chip button:disabled{opacity:.25;cursor:default}.chip[draggable="true"]{cursor:grab}.chip.dragging{opacity:.4}.chip.drag-over{outline:2px dashed var(--primary-color)}.drag-handle{color:var(--secondary-text-color);cursor:grab}.add-row{display:flex;gap:8px}.add-row select{flex:1}.add-row button{padding:8px 12px;border:1px solid var(--divider-color);border-radius:7px;background:var(--secondary-background-color);color:var(--primary-text-color);cursor:pointer}.add-row button:disabled,.add-row select:disabled{opacity:.5}</style>`;
    this.querySelector("#title").addEventListener("change", (event) => this._save({ title: event.target.value }));
    this.querySelector("#show-meter-selector").addEventListener("change", (event) => this._save({ show_meter_selector: event.target.checked }));
    const saveOrder = (groupName, ordered) => this._save({ [`${groupName}_order`]: ordered });
    const groupRoles = (groupName) => {
      const group = catalog.find((item) => item.group === groupName);
      const order = Array.isArray(this.config[`${groupName}_order`]) ? this.config[`${groupName}_order`] : [];
      return group.values.filter(([role]) => selected.includes(role)).map(([role]) => role).sort((a,b) => {
        const ai=order.indexOf(a), bi=order.indexOf(b); return (ai<0?999:ai)-(bi<0?999:bi);
      });
    };
    this.querySelectorAll("[data-move-up], [data-move-down]").forEach((button) => button.addEventListener("click", () => {
      const roles=groupRoles(button.dataset.group); const index=roles.indexOf(button.dataset.moveUp || button.dataset.moveDown);
      const target=index+(button.dataset.moveUp ? -1 : 1); if(index<0 || target<0 || target>=roles.length) return;
      [roles[index],roles[target]]=[roles[target],roles[index]]; saveOrder(button.dataset.group,roles);
    }));
    this.querySelectorAll("[data-drag-role]").forEach((chip) => {
      chip.addEventListener("dragstart", (event) => { event.dataTransfer.setData("text/plain", chip.dataset.dragRole); event.dataTransfer.effectAllowed="move"; chip.classList.add("dragging"); });
      chip.addEventListener("dragend", () => { chip.classList.remove("dragging"); this.querySelectorAll(".drag-over").forEach((item)=>item.classList.remove("drag-over")); });
      chip.addEventListener("dragover", (event) => { event.preventDefault(); chip.classList.add("drag-over"); });
      chip.addEventListener("dragleave", () => chip.classList.remove("drag-over"));
      chip.addEventListener("drop", (event) => {
        event.preventDefault(); chip.classList.remove("drag-over"); const source=event.dataTransfer.getData("text/plain");
        const target=chip.dataset.dragRole; if(!source || source===target) return;
        const roles=groupRoles(chip.closest(".group")?.querySelector("h4")?.textContent === t("Verbrauch","Consumption") ? "consumption" : "feed_in");
        const from=roles.indexOf(source), to=roles.indexOf(target); if(from<0 || to<0) return;
        roles.splice(from,1); roles.splice(to,0,source); const groupName=chip.dataset.orderKey.startsWith("consumption")?"consumption":"feed_in"; saveOrder(groupName,roles);
      });
    });
    this.querySelectorAll("[data-remove]").forEach((button) => button.addEventListener("click", () => {
      this._save({ visible_values: selected.filter((role) => role !== button.dataset.remove) });
    }));
    this.querySelectorAll("[data-add]").forEach((button) => button.addEventListener("click", () => {
      const select = this.querySelector(`[data-add-select="${button.dataset.add}"]`);
      if (select?.value) this._save({ visible_values: [...selected, select.value] });
    }));
  }
}
customElements.define("verbrauchsmonitor-card", VerbrauchsMonitorCard);
customElements.define("verbrauchsmonitor-card-editor", VerbrauchsMonitorCardEditor);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "verbrauchsmonitor-card",
  name: "VerbrauchsMonitor",
  description: "Übersicht mit Stromzählerauswahl und getrennten Verbrauchs-/Einspeisebereichen."
});

/* Billing card: one independently movable Lovelace card per logical meter.
 * All billing directions belonging to that meter are shown side by side.
 * Each direction keeps a fixed minimum width; the card grows with its column count.
 */
// Legacy stub titles were ignored by earlier billing cards. Explicit empty titles remain empty.
function billingCardTitle(config, fallback) {
  const legacy = !config.title_configured && config.title === "Aktuelle Abrechnung";
  return String(legacy ? fallback : (config.title ?? fallback)).trim();
}
class VerbrauchsMonitorBillingCard extends HTMLElement {
  setConfig(config) { this.config = config || {}; this._stateSignature = null; if(this._hass)this.render(); }
  set hass(hass) {
    this._hass = hass;
    const signature = vmCardStateSignature(hass, "sensor.");
    if (signature !== this._stateSignature) {
      this._stateSignature = signature;
      this.render();
    }
  }
  getCardSize() { return Math.max(2, Math.ceil((this.querySelectorAll?.(".billing-column").length || 1) * 3)); }
  static getConfigElement() { return document.createElement("verbrauchsmonitor-billing-card-editor"); }
  static getStubConfig() { return { type: "custom:verbrauchsmonitor-billing-card" }; }

  render() {
    if (!this._hass) return;
    const locale = this._hass.locale?.language || "de-DE";
    const de = locale.toLowerCase().startsWith("de");
    const t = (a, b) => de ? a : b;
    const states = Object.values(this._hass.states).filter(s => s.entity_id.startsWith("sensor.") && s.attributes?.vm_role && s.attributes.vm_role !== "outdoor_illuminance" && String(s.attributes.meter_status || "").trim().toLowerCase() === "aktiv");
    const groups = new Map();
    for (const state of states) {
      const id = state.attributes.meter_id || state.attributes.meter_number || state.entity_id;
      if (!groups.has(id)) groups.set(id, []);
      groups.get(id).push(state);
    }
    const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
    const valid = s => s && !["unknown", "unavailable", "none", ""].includes(String(s.state).toLowerCase()) && Number.isFinite(Number(s.state));
    const num = (v, digits=2) => v !== null && v !== undefined && Number.isFinite(Number(v)) ? new Intl.NumberFormat(locale,{minimumFractionDigits:digits,maximumFractionDigits:digits}).format(Number(v)) : "–";
    const money = v => `${num(v,2)} €`;
    const moneyWhole = v => `${num(v,0)} €`;
    const moneyCompact = v => Number.isInteger(Number(v)) ? `${num(v,0)} €` : money(v);
    // Tariffs are displayed with two decimal places only. The unrounded
    // backend tariff remains untouched and is still used for all calculations.
    const tariff = v => v != null && Number.isFinite(Number(v)) ? new Intl.NumberFormat(locale,{minimumFractionDigits:2,maximumFractionDigits:2,useGrouping:false}).format(Number(v)) : "–";
    const withColon = label => /:$/.test(String(label).trim()) ? String(label) : `${label}:`;
    const field = (label, value, unit="", emphasis=false, className="") => `<div class="row${emphasis?" emphasis":""}${className?` ${className}`:""}"><span>${esc(withColon(label))}</span><strong>${esc(value)}${unit?` ${esc(unit)}`:""}</strong></div>`;

    const selectedId = this.config.meter_id || (groups.size === 1 ? [...groups.keys()][0] : "");
    const selectedDirection = this.config.direction === "feed_in" ? "feed_in" : "consumption";
    const group = selectedId ? groups.get(selectedId) : null;
    if (!group) {
      const message = groups.size
        ? t("Bitte einen logischen Zähler und einen Abrechnungsbereich auswählen.","Select a logical meter and a billing direction.")
        : t("Noch keine Zählerdaten verfügbar.","No meter data available yet.");
      this.innerHTML = `<ha-card><div class="content">${String(this.config.title ?? t("Aktuelle Abrechnung","Current billing")).trim()?`<h1>${esc(String(this.config.title ?? t("Aktuelle Abrechnung","Current billing")).trim())}</h1>`:""}<p>${esc(message)}</p></div></ha-card>`;
      return;
    }

    const get = role => group.find(s => s.attributes.vm_role === role);
    const consumptionPower = get("consumption_power");
    const feedPower = get("feed_in_power");
    const counter = get("consumption_counter"), feed = get("feed_in_counter");
    const balance = get("consumption_balance"), feedBalance = get("feed_in_balance");
    const meterMeta = counter || feed || balance || feedBalance || group[0];
    const a = meterMeta.attributes || {};
    const meterName = a.meter_name || t("Stromzähler", "Electricity meter");
    const cardTitle = billingCardTitle(this.config, meterName);
    const baselineC = balance?.attributes?.vm_baseline_reading ?? balance?.attributes?.baseline_reading ?? a.previous_consumption_reading ?? null;
    const baselineF = feedBalance?.attributes?.vm_baseline_reading ?? feedBalance?.attributes?.baseline_reading ?? a.previous_feed_in_reading ?? null;
    const baselineMeta = (direction) => {
      const prefix = direction === "feed_in" ? "feed_in" : "consumption";
      const source = a[`${prefix}_baseline_source`] || "unknown";
      if (!["manual", "corrected", "routine", "automatic"].includes(source)) return "";
      const date = a[`${prefix}_baseline_updated_at`] || "";
      // Legacy editors used to mark an unchanged default as manual without
      // an edit date. Unknown provenance is not evidence of manual entry.
      if (source === "manual" && !date) return "";
      const label = source === "automatic" ? t("Automatisch", "Automatic") : source === "routine" ? t("Abrechnungsroutine", "Billing routine") : source === "corrected" ? t("Korrigiert", "Corrected") : t("Manuell eingetragen", "Entered manually");
      const dateText = /^\d{4}-\d{2}-\d{2}$/.test(String(date).slice(0,10)) ? new Intl.DateTimeFormat(locale).format(new Date(`${String(date).slice(0,10)}T00:00:00`)) : "";
      return `<span class="baseline-meta"><span class="baseline-badge ${["routine","automatic"].includes(source) ? "routine" : "manual"}">${esc(label)}</span>${dateText ? `<span class="baseline-date">${esc(dateText)}</span>` : ""}</span>`;
    };
    const selectedPeriod = (selectedDirection === "feed_in" ? feedBalance : balance)?.attributes || {};
    const selectedCounterPeriod = (selectedDirection === "feed_in" ? feed : counter)?.attributes || {};
    const periodStart = String(selectedCounterPeriod.vm_billing_energy_start || selectedPeriod.vm_billing_period_start || "").slice(0,10);
    const periodEndText = String(selectedCounterPeriod.vm_billing_energy_end || selectedPeriod.vm_billing_period_end || "").slice(0,10);
    const periodEndDate = /^\d{4}-\d{2}-\d{2}$/.test(periodEndText) ? new Date(`${periodEndText}T00:00:00`) : null;
    // Current physical readings are authoritative even while accounting is
    // delayed or unavailable. Billing energy is a separate backend quantity.
    const currentC = valid(counter) ? Number(counter.state) : null;
    const currentF = valid(feed) ? Number(feed.state) : null;
    const billingEnergy = source => valid(source) && source.attributes.vm_billing_energy_reading != null &&
      Number(source.attributes.vm_billing_energy_reading) === Number(source.state) ? source.attributes.vm_billing_energy_kwh ?? null : null;
    const deltaC = billingEnergy(counter);
    const deltaF = billingEnergy(feed);
    // The direction-specific gross-price entities are the canonical tariff
    // source. Legacy mirror attributes purchase_price_net_ct_kwh and
    // feed_in_price_net_ct_kwh remain available for old dashboards and exports,
    // but this card deliberately does not recalculate their VAT in JavaScript.
    // This keeps the displayed price identical to the native Home Assistant sensor.
    const grossPriceConsumption = get("consumption_gross_price");
    const grossPriceFeedIn = get("feed_in_gross_price");
    const priceFromGrossEntity = entity => valid(entity) ? Number(entity.state) : null;
    const backendConsumptionPrice = balance?.attributes?.vm_gross_tariff_ct_kwh;
    const backendFeedInPrice = feedBalance?.attributes?.vm_gross_tariff_ct_kwh;
    const priceC = priceFromGrossEntity(grossPriceConsumption) ?? (Number.isFinite(backendConsumptionPrice) ? backendConsumptionPrice : null);
    const priceF = priceFromGrossEntity(grossPriceFeedIn) ?? (Number.isFinite(backendFeedInPrice) ? backendFeedInPrice : null);
    const financeFor = (sourceState, direction, balanceState) => {
      const attrs = balanceState?.attributes || {};
      return {
        extraCharges: attrs.vm_extra_charges, credits: attrs.vm_credits,
        corrections: attrs.vm_corrections, additionalPayments: attrs.vm_additional_payments,
        additionalPaymentCount: Number(attrs.vm_additional_payment_count || 0),
        correctionCount: Number(attrs.vm_correction_count || 0),
        advancePaid: attrs.vm_advances, totalPayments: attrs.vm_payments_total,
        monthlyAdvanceGroups: Array.isArray(attrs.monthly_advance_groups) ? attrs.monthly_advance_groups : [],
      };
    };
    const financeC=financeFor(counter, "consumption", balance), financeF=financeFor(feed, "feed_in", feedBalance);
    const side = (isFeed) => {
      const rawCurrent=isFeed?currentF:currentC, baseline=isFeed?baselineF:baselineC;
      const bal=isFeed?feedBalance:balance;
      const balanceAttributes = bal?.attributes || {};
      // A financial snapshot owns ALL displayed billing numbers, including
      // its exact reading. Never mix a newer raw counter with older money.
      // During initial calculation, show the raw counter and matching energy.
      const snapshotReading = balanceAttributes.vm_current_reading;
      const coherent = rawCurrent != null && snapshotReading != null &&
        Number.isFinite(Number(snapshotReading)) && Number(snapshotReading) <= rawCurrent &&
        balanceAttributes.vm_balance_reconciled === true && balanceAttributes.vm_energy_delta != null &&
        Number.isFinite(Number(balanceAttributes.vm_energy_delta));
      const current = coherent ? Number(snapshotReading) : rawCurrent;
      const delta = coherent ? Number(balanceAttributes.vm_energy_delta) : isFeed ? deltaF : deltaC;
      const progress = balanceAttributes.vm_period_progress;
      const formatDays = value => Number.isInteger(value) ? String(value) : num(value,2);
      const remainingLabel = progress ? `${num(progress.remaining_percent,2)} % · ${formatDays(progress.remaining_days)} ${t("Tage verbleibend","days remaining")}` : "";
      const status = balanceAttributes.billing_status;
      const fields = {contract:t("Vertrag","Contract"), billing_start:t("Abrechnungsbeginn","Billing start"), opening_reading:t("Anfangszählerstand","Opening reading"), tariff_boundary_reading:t("Zählerstand zum Tarifwechsel","Tariff change reading"), energy_price:t("Arbeitspreis","Energy price"), feed_in_price:t("Einspeisevergütung","Feed-in tariff")};
      const missing = (balanceAttributes.vm_missing_billing_fields || []).map(key => fields[key]).filter(Boolean);
      const observedDate = balanceAttributes.vm_observed_at ? new Intl.DateTimeFormat(locale,{day:"2-digit",month:"2-digit",year:"numeric"}).format(new Date(balanceAttributes.vm_observed_at)) : "";
      const statusMessages = {settlement_pending:t("Abschluss ausstehend: Der Anfangszählerstand für den neuen Abrechnungszeitraum ist noch nicht bestätigt.","Settlement pending: The opening reading for the new billing period has not yet been confirmed."), initializing:t("Abrechnungsdaten werden geladen.","Loading billing data."), missing_source:t("Fehlende Angabe: Messwertquelle","Missing field: measurement source"), source_unavailable:t("Zählerstand derzeit nicht verfügbar.","Meter reading currently unavailable."), invalid_reading:t("Zählerstand ungültig.","Invalid meter reading."), period_inactive:t("Abrechnungszeitraum nicht aktiv.","Billing period not active."), assignment_conflict:t("Vertragszuordnung nicht eindeutig.","Contract assignment ambiguous."), unresolved_payment:t("Zahlung vorhanden, Zuordnung prüfen.","Payment recorded; check allocation."), manual_reading_outdated:t("Zählerstand für diesen Zeitraum fehlt.","Reading for this period missing."), missing_scheduled_tariff_baseline:t("Fehlende Angabe: Zählerstand zum Tarifwechsel","Missing field: tariff change reading"), missing_contract:t("Fehlende Angabe: Vertrag","Missing field: contract")};
      const note = messages => {
        const lines = [...new Set((Array.isArray(messages) ? messages : [messages]).filter(Boolean))];
        return lines.length ? `<div class="billing-note" role="status"><strong>${esc(t("Hinweis:","Note:"))}</strong>${lines.map(line=>`<div>- ${esc(line)}</div>`).join("")}</div>` : "";
      };
      const readingAttributes = coherent ? balanceAttributes : (isFeed ? feed : counter)?.attributes || {};
      const currentMeta = current != null && readingAttributes.vm_current_reading_source === "manual" && /^\d{4}-\d{2}-\d{2}$/.test(readingAttributes.vm_current_reading_date || "")
        ? `<span class="baseline-meta"><span class="baseline-badge manual">${esc(t("Manuell eingetragen","Entered manually"))}</span><span class="baseline-date">${esc(new Intl.DateTimeFormat(locale).format(new Date(`${readingAttributes.vm_current_reading_date}T00:00:00`)))}</span></span>` : current != null && readingAttributes.vm_current_reading_source === "automatic" ? `<span class="baseline-meta"><span class="baseline-badge routine">${esc(t("Automatisch","Automatic"))}</span></span>` : "";
      const currentRow = `<div class="row meter-reading-row"><span${currentMeta ? ' class="baseline-label"' : ""}>${esc(withColon(t("Zählerstand","Meter reading")))}${currentMeta ? `<span class="baseline-meta-inline">${currentMeta}</span>` : ""}</span><strong>${current===null?"–":esc(num(current,3))} kWh</strong></div>`;
      const periodRow = `<div class="row period-row"><span class="period-label">${esc(withColon(t(isFeed?"Einspeisung im Abrechnungszeitraum":"Verbrauch im Abrechnungszeitraum",isFeed?"Feed-in during billing period":"Consumption during billing period")))}</span><strong>${esc(delta===null||delta<0?"–":`${num(delta,3)} kWh`)}</strong></div>`;
      const snapshot = status === "manual_snapshot" && balanceAttributes.vm_display_balance != null;
      if (!coherent || (!valid(bal) && !snapshot) || balanceAttributes.vm_balance_reconciled !== true ||
          ["vm_energy_amount", "vm_base_amount", "vm_total_costs", "vm_advances"].some(key => balanceAttributes[key] == null)) {
        const message = missing.length ? missing.map(label => `${t("Fehlende Angabe:","Missing field:")} ${label}`) : statusMessages[status] || t("Abrechnung derzeit nicht verfügbar.","Billing currently unavailable.");
        return `<section class="side">${currentRow}${delta != null ? periodRow : ""}${note(message)}</section>`;
      }
      const canonicalPrice = isFeed ? priceF : priceC;
      const price = balanceAttributes.vm_gross_tariff_ct_kwh ?? canonicalPrice;
      const amount = Number(balanceAttributes.vm_energy_amount);
      const sourceState=isFeed?feed:counter, finance=isFeed?financeF:financeC;
      const displayedAmount = amount;
      const displayedBase = Number(balanceAttributes.vm_base_amount);
      const totalCosts = Number(balanceAttributes.vm_total_costs);
      const balanceValue = snapshot ? balanceAttributes.vm_display_balance : valid(bal) ? Number(bal.state) : null;
      const balanceClass = balanceValue === null || balanceValue === 0 ? "settled" : balanceValue < 0 ? "liability" : "credit";
      const balanceLabel = balanceValue === null ? (isFeed?t("Aktuelles Guthaben","Current credit"):t("Offener Betrag","Outstanding amount")) : balanceValue < 0 ? t("Offener Betrag","Outstanding amount") : balanceValue > 0 ? t("Aktuelles Guthaben","Current credit") : t("Ausgeglichen","Settled");
      const balanceText = balanceValue === null ? "–" : `${balanceValue > 0 ? "+" : balanceValue < 0 ? "−" : ""}${money(balanceValue < 0 ? -balanceValue : balanceValue)}`;
      // Forecast sensors are unique to this logical meter and billing direction.
      // Keep their values informational: they never modify the live account balance.
      const forecastBalance = get(`${isFeed ? "feed_in" : "consumption"}_forecast_annual_balance`);
      const forecastAdvance = get(`${isFeed ? "feed_in" : "consumption"}_forecast_monthly_advance`);
      const forecastAvailable = valid(forecastBalance) || valid(forecastAdvance);
      const reliabilityRaw = forecastBalance?.attributes?.forecast_reliability_percent ?? forecastAdvance?.attributes?.forecast_reliability_percent;
      const forecastReliability = reliabilityRaw === null || reliabilityRaw === undefined || reliabilityRaw === "" ? NaN : Number(reliabilityRaw);
      const seasonValue = forecastBalance?.attributes?.forecast_current_season ?? forecastAdvance?.attributes?.forecast_current_season;
      const seasonNames = {spring:t("Frühling","Spring"),summer:t("Sommer","Summer"),autumn:t("Herbst","Autumn"),winter:t("Winter","Winter")};
      const seasonLabel = seasonNames[String(seasonValue || "").toLowerCase()] || null;
      const hasForecastReliability = Number.isFinite(forecastReliability) && (forecastBalance?.attributes?.forecast_reliability_available === true || forecastAdvance?.attributes?.forecast_reliability_available === true);
      const reliabilityIsInitial = forecastBalance?.attributes?.forecast_reliability_is_initial === true || forecastAdvance?.attributes?.forecast_reliability_is_initial === true;
      const reliabilityPending = forecastBalance?.attributes?.forecast_reliability_pending === true || forecastAdvance?.attributes?.forecast_reliability_pending === true;
      const reliabilityProgress = Number(forecastBalance?.attributes?.forecast_reliability_progress_percent ?? forecastAdvance?.attributes?.forecast_reliability_progress_percent ?? 0);
      const forecastEnabled = isFeed ? a.forecast_feed_in_enabled === true : a.forecast_consumption_enabled !== false;
      const showForecastReliability = forecastEnabled || hasForecastReliability || reliabilityPending;
      const forecastEndLabel = periodEndDate
        ? new Intl.DateTimeFormat(locale, { day: "2-digit", month: "2-digit", year: "numeric" }).format(periodEndDate)
        : "";
      const recommendedMonthlyAdvance = valid(forecastAdvance) ? Number(forecastAdvance.state) : null;
      const recommendationAttributes = forecastAdvance?.attributes || forecastBalance?.attributes || {};
      const recommendationReason = forecastAdvance?.attributes?.forecast_recommendation_unavailable_reason ?? forecastBalance?.attributes?.forecast_recommendation_unavailable_reason;
      const recommendationAvailable = valid(forecastAdvance) && Number.isFinite(Number(forecastAdvance.state)) && recommendationAttributes.forecast_recommendation_available !== false;
      let recommendationUnavailableText = "";
      if (forecastEnabled && !recommendationAvailable) {
        if (recommendationReason === "scheduled") {
          recommendationUnavailableText = t("Die nächste Abschlagsempfehlung wird planmäßig ermittelt.", "The next monthly advance recommendation will be calculated as scheduled.");
        } else if (recommendationReason === "final_payment_period") {
          recommendationUnavailableText = t(
            "Für den verbleibenden Abrechnungszeitraum wird kein möglicher neuer Abschlag mehr berechnet. Der finanzielle Ausgleich erfolgt über die Jahresabrechnung.",
            "No possible new monthly advance is calculated for the remaining billing period. The financial balance will be settled through the annual bill."
          );
        } else if (recommendationReason === "no_remaining_payment_gap") {
          recommendationUnavailableText = t(
            "Für den verbleibenden Abrechnungszeitraum ist kein zusätzlicher monatlicher Abschlag erforderlich. Die erwarteten Zahlungen decken den prognostizierten Bedarf.",
            "No additional monthly advance is required for the remaining billing period. Expected payments cover the forecast amount."
          );
        } else if (recommendationReason === "insufficient_reliability") {
          recommendationUnavailableText = t(
            "Ein voraussichtlicher monatlicher Abschlag kann noch nicht zuverlässig berechnet werden, da die Messhistorie noch nicht ausreicht.",
            "A likely monthly advance cannot yet be calculated reliably because the measurement history is insufficient."
          );
        } else {
          recommendationUnavailableText = t(
            "Ein voraussichtlicher monatlicher Abschlag wird gerade berechnet.",
            "A likely monthly advance cannot currently be calculated reliably."
          );
        }
      }
      const forecastBox = `<section class="forecast-box" aria-label="${esc(t("Prognose", "Forecast"))}">
        ${forecastBalance?.attributes?.forecast_stale === true || forecastAdvance?.attributes?.forecast_stale === true ? `<div class="forecast-season">${esc(t("Letzte gespeicherte Prognose – noch nicht aktualisiert", "Last saved forecast – not yet updated"))}</div>` : ""}
        ${seasonLabel ? `<div class="forecast-season">${esc(t("Jahreszeit:","Season:"))} ${esc(seasonLabel)}</div>` : ""}
        <div class="forecast-heading">${esc(t("Prognose zum Abrechnungsende am", "Forecast at the end of the billing period on"))}${forecastEndLabel ? ` <span>${esc(forecastEndLabel)}</span>` : ""}</div>
        ${showForecastReliability ? `<div class="forecast-reliability">${esc(t("Zuverlässigkeit:", "Reliability:"))} ${hasForecastReliability ? `${forecastReliability.toLocaleString(locale, {minimumFractionDigits:0, maximumFractionDigits:1})} %` : reliabilityPending ? `<span>${esc(t("wird ermittelt", "being determined"))} (${num(reliabilityProgress,0)} %)<span class="reliability-spinner" role="status" aria-label="${esc(t("Ermittlung läuft", "Calculation in progress"))}"></span></span>` : `<span>${esc(t("keine Bewertungsgrundlage", "no assessment basis"))}</span>`}${reliabilityIsInitial ? ` <small>${esc(t("(vorläufiger Startwert)", "(provisional starting value)"))}</small>` : ""}</div>` : ""}
        ${valid(forecastBalance) ? `<div class="forecast-balance"><span>${esc(t("Erwarteter Abrechnungssaldo:", "Expected billing balance:"))}</span><strong class="${Number(forecastBalance.state) < 0 ? "negative" : "positive"}">${esc(`${Number(forecastBalance.state) > 0 ? "+" : Number(forecastBalance.state) < 0 ? "−" : ""}${money(Math.abs(Number(forecastBalance.state)))}`)}</strong></div>` : ""}
        ${recommendationAvailable ? `<div class="forecast-advance"><span>${esc(t("Voraussichtlicher monatlicher Abschlag:", "Likely monthly advance:"))}</span><div class="forecast-advance-line"><strong>${esc(moneyWhole(recommendedMonthlyAdvance))}</strong><span class="forecast-monthly-unit">${esc(t("pro Monat", "per month"))}</span><span class="forecast-start-month">→ ${esc(t("ab", "from"))} ${esc(balanceAttributes.vm_next_month ? new Intl.DateTimeFormat(locale, {month:"long"}).format(new Date(`${balanceAttributes.vm_next_month}T00:00:00`)) : "–")}</span></div>${forecastAdvance.attributes?.advance_recommendation_limit_applied ? `<small class="forecast-limit-note">${esc(t("Die Empfehlung ist wegen der begrenzten Datenbasis vorsichtig angepasst.", "The recommendation is conservatively adjusted due to limited data."))}</small>` : ""}${forecastAdvance.attributes?.forecast_recommendation_is_initial ? `<small class="forecast-limit-note">${esc(t("Vorläufige Berechnung auf Basis des Startmodells.", "Provisional calculation based on the initial model."))}</small>` : ""}</div>` : recommendationUnavailableText ? `<div class="forecast-unavailable">${esc(recommendationUnavailableText)}</div>` : ""}
      </section>`;
      const physicalReadings = Array.isArray(balanceAttributes.vm_physical_readings) ? balanceAttributes.vm_physical_readings : [];
      const meterChangeRows = physicalReadings.map((segment, index) => {
        const heading = `${t("Zählernummer", "Meter number")}: ${segment.meter_number || "–"}`;
        const status = segment.replaced ? t("Ausgetauschter Zähler", "Replaced meter") : t("Aktiver Zähler", "Active meter");
        const openingLabel = index === 0 ? t("Zählerstand Abrechnungsbeginn", "Meter reading at billing start") : t("Anfangszählerstand", "Opening meter reading");
        const closingLabel = segment.replaced ? t("Endzählerstand", "Final meter reading") : t("Zählerstand", "Meter reading");
        return `<div class="meter-reading-row physical-meter-heading"><strong>${esc(heading)}</strong><small>${esc(status)}</small></div>${field(openingLabel, num(segment.opening, 3), "kWh")}${!segment.replaced && index === physicalReadings.length - 1 ? currentRow : field(closingLabel, num(segment.closing, 3), "kWh")}`;
      }).join("");
      return `<section class="side">
        ${snapshot ? note(`${t("Letzter Zählerstand vom","Last meter reading from")} ${observedDate}`) : ""}
        ${meterChangeRows || `<div class="row baseline-row"><span class="baseline-label">${esc(withColon(t("Zählerstand Abrechnungsbeginn","Meter reading at billing start")))}<span class="baseline-meta-inline">${baselineMeta(isFeed ? "feed_in" : "consumption")}</span></span><strong>${esc(num(baseline,3))} kWh</strong></div>
        ${currentRow}`}
        ${periodRow}
        <div class="period-meta-row">
          ${progress ? `<span class="baseline-meta period-progress">${num(progress.elapsed_percent,2)} % · ${esc(`${progress.months} ${t("Monate","months")} und ${formatDays(progress.elapsed_days)} ${t("Tage","days")}`)}</span>` : ""}
          ${(() => {
            const power = isFeed ? feedPower : consumptionPower;
            if (!valid(power)) return "";
            const value = power.attributes.vm_power_display;
            if (value == null) return "";
            const comparisonClass = ["power-equal","power-higher","power-lower"].includes(power.attributes.vm_power_comparison) ? power.attributes.vm_power_comparison : "";
            return `<span class="current-power"><span>${esc(withColon(t(isFeed?"Aktuelle Einspeisung":"Aktueller Verbrauch",isFeed?"Current feed-in":"Current consumption")))}</span><strong class="${comparisonClass}">${esc(num(value, 0))} Watt</strong></span>`;
          })()}
        </div>
        ${field(isFeed?t("Einspeisevergütung","Feed-in tariff"):t("Arbeitspreis","Energy price"),tariff(price),"ct/kWh",false,"tariff-row")}
        <div class="finance-group"><h4>${withColon(isFeed?t("Vergütung","Remuneration"):t("Kosten","Costs"))}</h4>
          ${isFeed ? `<div class="row"><span>${esc(withColon(t("Einspeisevergütung","Feed-in remuneration")))}</span><strong>${amount===null?"–":money(displayedAmount)}</strong></div>` : field(t("Energiekosten","Energy costs"),amount===null?"–":money(displayedAmount))}
          ${(!isFeed || (Number.isFinite(displayedBase) && displayedBase !== 0) || Number(balanceAttributes.vm_annual_base_gross) > 0)?`<div class="row"><span>${esc(withColon(t("Anteiliger Grundpreis","Prorated base price")))} <span class="informational">(${money(balanceAttributes.vm_annual_base_gross)})</span></span><strong>${money(displayedBase)}</strong></div>`:""}
          ${finance.extraCharges?field(isFeed?t("Zusätzliche Vergütung","Additional remuneration"):t("Zusatzkosten","Extra charges"),money(finance.extraCharges)):""}
          ${(() => {
            const monthlyAverage = balanceAttributes.vm_monthly_average ?? null;
            return `<div class="row cost-average"><span>${esc(withColon(t("Ø im Monat","Average per month")))}</span><strong>${monthlyAverage === null ? esc(t("noch nicht berechenbar","not yet calculable")) : `${esc(money(monthlyAverage))}`}</strong></div>${!isFeed ? field(t("Aktueller Abrechnungszeitraum","Current billing period"),money(totalCosts),"",true) : ""}`;
          })()}
          ${isFeed?`<h4>${t("Bereits erhalten:","Received:")}</h4>${finance.monthlyAdvanceGroups.map(group => {
            const monthLabel = (key) => { const [year, month] = String(key).split("-").map(Number); return new Intl.DateTimeFormat(locale, { month: "long" }).format(new Date(year, month - 1, 1)); };
            const label = Number(group.count) === 1 ? `${monthLabel(group.from_month)}` : `${monthLabel(group.from_month)} – ${monthLabel(group.to_month)} (${Number(group.count)} × ${moneyCompact(group.monthly_amount)})`;
            return `<div class="row"><span>${esc(label)}</span><strong>${money(group.total)}</strong></div>`;
          }).join("")}
          ${finance.additionalPayments != null && finance.additionalPayments !== 0 ? field(
            finance.additionalPaymentCount === 1
              ? t("Sonderzahlung","Additional payment")
              : t("Sonderzahlungen","Additional payments"),
            money(finance.additionalPayments)
          ) : ""}
          ${finance.corrections != null && finance.corrections !== 0 ? field(
            finance.correctionCount === 1 ? t("Korrektur","Correction") : t("Korrekturen","Corrections"),
            money(finance.corrections)
          ) : ""}
          <div class="row total-row"><span>${esc(withColon(t("Gesamt erhaltene Zahlungen","Total payments received")))}</span><strong>${money(finance.totalPayments)}</strong></div>
`:`<h4>${t("Bereits bezahlt:","Already paid:")}</h4>
          ${finance.monthlyAdvanceGroups.map(group => {
            const monthLabel = (key) => { const [year, month] = String(key).split("-").map(Number); return new Intl.DateTimeFormat(locale, { month: "long" }).format(new Date(year, month - 1, 1)); };
            const label = Number(group.count) === 1 ? `${monthLabel(group.from_month)}` : `${monthLabel(group.from_month)} – ${monthLabel(group.to_month)} (${Number(group.count)} × ${moneyCompact(group.monthly_amount)})`;
            return `<div class="row"><span>${esc(label)}</span><strong>${money(group.total)}</strong></div>`;
          }).join("")}
          ${finance.additionalPayments != null && finance.additionalPayments !== 0 ? field(
            finance.additionalPaymentCount === 1
              ? t("Summe der Sonderzahlung","Total additional payment")
              : t("Summe der Sonderzahlungen","Total additional payments"),
            money(finance.additionalPayments),
            "",
            true
          ) : ""}
          ${finance.corrections != null && finance.corrections !== 0 ? field(
            finance.correctionCount === 1 ? t("Korrektur","Correction") : t("Korrekturen","Corrections"),
            money(finance.corrections)
          ) : ""}
          <div class="row total-row"><span>${esc(withColon(t("Gesamt geleistete Zahlungen","Total payments received")))}</span><strong>${money(finance.totalPayments)}</strong></div>
` }
          ${finance.credits?field(t("Gutschriften","Credits"),money(finance.credits)):""}
          <div class="grand-balance ${balanceClass}">${field(balanceLabel,balanceText,"",true)}${remainingLabel ? `<span class="balance-remaining">${esc(remainingLabel)}</span>` : ""}</div>
          ${forecastEnabled ? forecastBox : ""}
        </div></section>`;
    };
    const selectedCounter = selectedDirection === "feed_in" ? feed : counter;
    const selectedBalance = selectedDirection === "feed_in" ? feedBalance : balance;
    const directions=[];
    if (selectedCounter || selectedBalance) directions.push({kind:selectedDirection,html:side(selectedDirection === "feed_in")});
    const periodStartForMeter=periodStart;
    let periodText="";
    if (/^\d{4}-\d{2}-\d{2}$/.test(periodStartForMeter) && periodEndDate) {
      const start=new Date(`${periodStartForMeter}T00:00:00`);
      const end=periodEndDate;
      const fmt=new Intl.DateTimeFormat(locale,{day:"2-digit",month:"2-digit",year:"numeric"});
      periodText=`<div class="billing-period-line">${t("Abrechnungszeitraum:","Billing period:")} ${fmt.format(start)} – ${fmt.format(end)}</div>`;
    }
    const directionTitle = selectedDirection === "feed_in" ? t("Einspeisung", "Feed-in") : t("Verbrauch", "Consumption");
    const cardHeading=`<div class="card-heading"><div class="heading-copy">${cardTitle?`<h1>${esc(cardTitle)}</h1>`:""}<div class="period-info">${periodText}<div class="billing-status-line">${t("Aktueller Abrechnungsstand:","Current billing status:")} <span class="billing-direction-name">${esc(directionTitle)}</span></div></div></div></div>`;
    this.innerHTML=`<ha-card class="billing-card"><div class="content">${cardHeading}<div class="billing-direction">${directions.map(d=>d.html).join("")}</div></div></ha-card>
      <style>
        /* One native Lovelace card represents exactly one meter reading / billing direction. */
        :host{display:block;width:100%;min-width:0;max-width:100%;box-sizing:border-box}
        .billing-card{display:block;width:100%;min-width:0;max-width:100%;box-sizing:border-box}
        .content{box-sizing:border-box;width:100%;min-width:0;padding:20px}
        .card-heading{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;margin:0 0 18px;min-width:0}
        .heading-copy{min-width:0}.card-heading h1{font-size:1.5rem;font-weight:400;margin:0}.card-heading h2{font-size:1rem;font-weight:600;margin:5px 0 0}
        .period-info{margin-top:5px;color:var(--secondary-text-color);font-size:.9rem;line-height:1.45}.billing-period-line{overflow-wrap:anywhere}.billing-period-line + .billing-status-line{margin-top:2px}.billing-direction-name{color:var(--primary-color);font-size:1rem}.heading-copy:not(:has(h1)) .period-info{margin-top:0}@media(max-width:520px){.billing-period-line{font-size:.88em}}
        .billing-direction{display:block;width:100%;min-width:0}
        .billing-note{color:var(--secondary-text-color);font-size:.85rem;line-height:1.4;margin:0 0 6px}.billing-note strong{display:block;font-weight:700;text-decoration:none}.billing-note div{margin:0;padding:0}
        .side{box-sizing:border-box;width:100%;min-width:0;padding:0}
        .row{display:flex;justify-content:space-between;gap:12px;padding:8px 0;border-bottom:1px solid var(--divider-color)}
        .period-row{align-items:center;padding:4px 0 0;border-bottom:0}.period-label{display:inline-flex;flex-direction:column;align-items:flex-start;gap:0;line-height:18px}.period-meta-row{display:flex;align-items:center;justify-content:space-between;gap:8px;min-height:12px;padding:0 0 5px;border-bottom:1px solid var(--divider-color)}.period-progress{display:block;margin:0;font-size:10px;line-height:12px;color:var(--secondary-text-color)}
        /* Separate the current meter reading from the billing-period section. */
        .meter-reading-row{border-bottom:1px solid var(--divider-color);padding-bottom:5px;margin-bottom:3px}
        .physical-meter-heading{display:flex;align-items:baseline;justify-content:space-between;gap:8px;flex-wrap:wrap}.physical-meter-heading strong{min-width:0;overflow-wrap:anywhere}.physical-meter-heading small{margin-left:auto;text-align:right;overflow-wrap:anywhere}
        .current-power{display:inline-flex;justify-content:flex-end;align-items:baseline;gap:8px;font-size:10px;line-height:12px;white-space:nowrap}
        .current-power span,.current-power strong{font-size:10px;line-height:12px;color:var(--secondary-text-color);font-weight:400;white-space:nowrap}
        /* Only the Watt text is colored; no icon or additional status label. */
        .current-power strong.power-equal{color:var(--secondary-text-color)}
        .current-power strong.power-higher{color:var(--success-color,#2e7d32)}
        .current-power strong.power-lower{color:var(--error-color,#c62828)}
        .tariff-row{border-bottom:0;padding-bottom:2px}
        .row span{min-width:0;color:var(--secondary-text-color);overflow-wrap:anywhere}.row strong{text-align:right;white-space:nowrap;flex:0 0 auto;font-weight:400}.row.emphasis strong{font-weight:700}.row.emphasis span{font-weight:400}
        .row .informational{color:var(--disabled-text-color,var(--secondary-text-color));font-weight:400;font-style:normal}
        .cost-average{margin-top:4px;padding-top:10px;border-top:0}
        .baseline-row{align-items:center;padding:4px 0;border-bottom:1px solid var(--divider-color)}
        .baseline-row .baseline-label{display:inline-flex;flex-direction:column;align-items:flex-start;gap:0;line-height:18px}
        .baseline-meta-inline{display:block;height:10px;line-height:10px;margin-top:0}
        .baseline-meta{display:inline-flex;align-items:center;gap:6px;margin:0;font-size:9px;line-height:10px;vertical-align:top}
        .baseline-badge{display:inline-block;padding:0 3px;border-radius:7px;font-size:9px;line-height:10px;font-weight:500}
        .baseline-badge.routine{color:#137a3b;background:#d8f2e5}
        .baseline-badge.manual{color:#145a9e;background:#dcecfb}
        .baseline-date{color:var(--secondary-text-color);font-size:9px;line-height:10px}
        .finance-group{margin-top:10px;padding-top:8px;border-top:2px solid var(--divider-color)}.finance-group h4{font-size:.95rem;margin:8px 0 4px;color:var(--primary-text-color)}
        .grand-balance{position:relative;margin-top:10px;padding:10px;border-radius:8px;font-size:1.08rem}.grand-balance .row{border:0}.grand-balance .row strong{font-size:1.15rem}.grand-balance.liability{background:color-mix(in srgb,var(--error-color,#db4437) 12%,var(--card-background-color,#fff));color:var(--error-color,#db4437)}.grand-balance.credit{background:color-mix(in srgb,var(--success-color,#0b8043) 12%,var(--card-background-color,#fff));color:var(--success-color,#0b8043)}.grand-balance.settled{background:var(--secondary-background-color);color:var(--secondary-text-color)}.grand-balance .row span,.grand-balance .row strong{color:inherit}.grand-balance .balance-remaining{position:absolute;left:10px;bottom:3px;display:block;font-size:9px;line-height:10px;color:inherit;white-space:nowrap;pointer-events:none}
        .forecast-box{margin-top:10px;padding:13px 14px;border-radius:8px;background:var(--card-background-color);color:var(--primary-text-color);border:1.5px solid var(--divider-color)}
        .forecast-season{font-size:12px;opacity:.8;margin:0 0 4px}.forecast-heading{font-weight:700;font-size:clamp(.78rem,.96rem,1rem);margin-bottom:2px;color:var(--primary-text-color);white-space:nowrap;letter-spacing:-.01em}.forecast-heading span{font-weight:400;color:var(--primary-text-color);white-space:nowrap}.reliability-spinner{display:inline-block;width:.72em;height:.72em;margin-left:.35em;vertical-align:-.05em;border:2px solid currentColor;border-right-color:transparent;border-radius:50%;animation:vm-spin 3s linear infinite}@keyframes vm-spin{to{transform:rotate(360deg)}}@media(prefers-reduced-motion:reduce){.reliability-spinner{animation:none;border-right-color:currentColor}}
        .total-row strong{font-weight:700}.forecast-reliability{font-size:.76rem;line-height:1.35;color:var(--secondary-text-color);margin:0 0 8px}
        .forecast-balance{display:flex;justify-content:space-between;gap:12px;padding:5px 0 2px;border-bottom:0;color:var(--primary-text-color)}.forecast-balance strong{white-space:nowrap;text-decoration-line:underline;text-decoration-style:double;text-decoration-color:currentColor;text-underline-offset:3px}.forecast-balance strong.positive{color:var(--primary-text-color)}.forecast-balance strong.negative{color:var(--error-color,#d32f2f)}
        .forecast-advance{margin-top:10px;padding:12px 14px;border-radius:8px;color:var(--primary-text-color);border:1px solid var(--divider-color);background:var(--card-background-color);background:color-mix(in srgb,var(--info-color,#2196f3) 14%,var(--card-background-color))}
        .forecast-advance.increase{background:color-mix(in srgb,var(--error-color,#db4437) 14%,var(--card-background-color))}.forecast-advance.decrease{background:color-mix(in srgb,var(--success-color,#43a047) 14%,var(--card-background-color))}.forecast-advance.steady{background:color-mix(in srgb,var(--info-color,#2196f3) 14%,var(--card-background-color))}
        .forecast-advance>span{display:block;font-size:.82rem;font-weight:800;letter-spacing:0;color:var(--primary-text-color)}.forecast-start-month{font-size:.9rem;font-weight:700;color:var(--primary-text-color)}
        .forecast-advance-line{display:flex;align-items:baseline;flex-wrap:wrap;column-gap:4px;row-gap:4px;margin-top:3px;color:var(--primary-text-color)}.forecast-advance-line>strong{display:inline-block;font-size:1.9rem;line-height:1.2;font-weight:800;color:var(--primary-text-color);white-space:nowrap}.forecast-limit-note{display:block;margin-top:6px;font-size:.72rem;color:var(--secondary-text-color)}.forecast-monthly-unit{font-size:.9rem;font-weight:700;color:var(--primary-text-color)}
        .forecast-trend{display:inline-flex;align-items:baseline;gap:2px;font-size:.9rem;font-weight:700;white-space:normal;color:var(--primary-text-color)}.forecast-trend b{font-size:1.2rem;line-height:1;font-weight:900;margin-left:1px}.forecast-unavailable{margin-top:12px;padding-top:12px;border-top:1px solid var(--divider-color);color:var(--secondary-text-color);font-size:.88rem;line-height:1.5}
      </style>`;
  }
}
customElements.define("verbrauchsmonitor-billing-card",VerbrauchsMonitorBillingCard);

class VerbrauchsMonitorBillingCardEditor extends HTMLElement {
  connectedCallback(){this._focusOutListener=()=>queueMicrotask(()=>{if(this._renderPending&&!this.matches(":focus-within")){this._renderPending=false;this.render();}});this.addEventListener("focusout",this._focusOutListener);}
  disconnectedCallback(){if(this._focusOutListener)this.removeEventListener("focusout",this._focusOutListener);}
  _requestEditorRender(){if(this.matches(":focus-within")){this._renderPending=true;return;}this.render();}
  setConfig(config){const next=config||{};if(this.config&&JSON.stringify(this.config)===JSON.stringify(next))return;this.config={...next};if(this._editorInitialized)this._requestEditorRender();}
  set hass(hass){this._hass=hass;if(!this._editorInitialized){this._editorInitialized=true;this.render();}}
  render(){
    if(!this._hass||!this.config)return;
    const de=(this._hass.locale?.language||"de").toLowerCase().startsWith("de");
    const t=(a,b)=>de?a:b;
    const meters=new Map();
    for(const state of Object.values(this._hass.states)){
      if(!state.entity_id.startsWith("sensor.")||!state.attributes?.vm_role||state.attributes.vm_role==="outdoor_illuminance"||String(state.attributes.meter_status||"").trim().toLowerCase()!=="aktiv")continue;
      const id=state.attributes.card_meter_id||state.attributes.meter_id||state.attributes.meter_number||state.entity_id;
      const name=state.attributes.card_meter_name||state.attributes.meter_name||t("Stromzähler","Electricity meter");
      const number=state.attributes.meter_number||"";
      if(!meters.has(id))meters.set(id,{id,name,number,consumption:false,feed_in:false});
      const m=meters.get(id);
      if(["consumption_counter","consumption_balance"].includes(state.attributes.vm_role))m.consumption=true;
      if(["feed_in_counter","feed_in_balance"].includes(state.attributes.vm_role))m.feed_in=true;
    }
    const esc=v=>String(v??"").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
    const options=[...meters.values()].map(m=>`<option value="${esc(m.id)}" ${this.config.meter_id===m.id?"selected":""}>${esc(m.name+(m.number?` (${m.number})`:""))}</option>`).join("");
    const selected=meters.get(this.config.meter_id)||[...meters.values()][0];
    const directionOptions=selected?[
      ...(selected.consumption?[{id:"consumption",label:t("Verbrauch","Consumption")}]:[]),
      ...(selected.feed_in?[{id:"feed_in",label:t("Einspeisung","Feed-in")}]:[])
    ]:[];
    const directionHtml=directionOptions.map(d=>`<option value="${d.id}" ${(this.config.direction||"consumption")===d.id?"selected":""}>${d.label}</option>`).join("");
    this.innerHTML=`<div class="editor"><label>${t("Kartentitel (optional)","Card title (optional)")}<input id="title" value="${esc(billingCardTitle(this.config, selected?.name ?? ""))}"></label><label>${t("Zähler","Meter")}<select id="meter"><option value="">${t("Zähler auswählen …","Select a meter …")}</option>${options}</select></label><label>${t("Zählerstand / Abrechnungsbereich","Meter reading / billing direction")}<select id="direction"><option value="">${t("Bereich auswählen …","Select a direction …")}</option>${directionHtml}</select></label><p>${t("Eine Karte zeigt genau einen Zählerstand: entweder Verbrauch oder Einspeisung. Für jeden weiteren Zählerstand eine eigene Lovelace-Karte hinzufügen.","One card shows exactly one meter reading: either consumption or feed-in. Add a separate Lovelace card for every additional meter reading.")}</p></div><style>.editor{display:grid;gap:12px;padding:12px;color:var(--primary-text-color)}.editor label{display:grid;gap:5px}.editor input,.editor select{box-sizing:border-box;width:100%;padding:9px;background:var(--card-background-color);color:var(--primary-text-color);border:1px solid var(--divider-color);border-radius:6px}.editor p{color:var(--secondary-text-color);margin:0}</style>`;
    this.querySelector("#title").addEventListener("change",e=>this._change({title:e.target.value,title_configured:true}));
    this.querySelector("#meter").addEventListener("change",e=>{
      const id=e.target.value;const meter=meters.get(id);this.config={...this.config,meter_id:id,direction:meter?.consumption?"consumption":"feed_in"};this.render();this.dispatchEvent(new CustomEvent("config-changed",{detail:{config:this.config},bubbles:true,composed:true}));
    });
    this.querySelector("#direction").addEventListener("change",e=>this._change({direction:e.target.value}));
  }
  _change(update){this.config={...this.config,...update};this.dispatchEvent(new CustomEvent("config-changed",{detail:{config:this.config},bubbles:true,composed:true}));}
}
customElements.define("verbrauchsmonitor-billing-card-editor",VerbrauchsMonitorBillingCardEditor);
window.customCards.push({type:"verbrauchsmonitor-billing-card",name:"VerbrauchsMonitor – Aktuelle Abrechnung",description:"Eine eigenständig verschiebbare Karte je Zählerstand und Abrechnungsbereich."});

/* VerbrauchsMonitor – Verbrauchsübersicht (calendar periods). */
class VerbrauchsMonitorPeriodCard extends HTMLElement {
  setConfig(config) { this.config = config || {}; this._stateSignature = null; }
  set hass(hass) {
    this._hass = hass;
    const signature = vmCardStateSignature(hass, "sensor.");
    if (signature !== this._stateSignature) {
      this._stateSignature = signature;
      this.render();
    }
  }
  getCardSize() { return Math.max(2, Math.ceil((this.querySelectorAll?.(".period-tile").length || 0) / 2) + 2); }
  static getConfigElement() { return document.createElement("verbrauchsmonitor-period-card-editor"); }
  static getStubConfig() { return { type: "custom:verbrauchsmonitor-period-card", title: "VerbrauchsMonitor – Verbrauchsübersicht", visible_values: [], show_meter_selector: true, show_reset_time: true }; }

  render() {
    if (!this._hass) return;
    const locale = this._hass.locale?.language || "de-DE";
    const de = locale.toLowerCase().startsWith("de");
    const t = (a, b) => de ? a : b;
    const roles = [
      ["consumption_today", t("Tag", "Day"), "consumption", "mdi:calendar-today"],
      ["consumption_week", t("Woche", "Week"), "consumption", "mdi:calendar-week"],
      ["consumption_month", t("Monat", "Month"), "consumption", "mdi:calendar-month"],
      ["consumption_year", t("Jahr", "Year"), "consumption", "mdi:calendar"],
      ["feed_in_today", t("Tag", "Day"), "feed_in", "mdi:calendar-today"],
      ["feed_in_week", t("Woche", "Week"), "feed_in", "mdi:calendar-week"],
      ["feed_in_month", t("Monat", "Month"), "feed_in", "mdi:calendar-month"],
      ["feed_in_year", t("Jahr", "Year"), "feed_in", "mdi:calendar"]
    ];
    // Only sensors explicitly belonging to active physical meters may feed this card.
    const all = Object.values(this._hass.states).filter(s => s.entity_id.startsWith("sensor.") && s.attributes?.vm_role && String(s.attributes.meter_status || "").trim().toLowerCase() === "aktiv");
    const groups = new Map();
    for (const state of all) {
      const id = String(state.attributes.card_meter_id || state.attributes.meter_id || "");
      if (!id) continue;
      if (!groups.has(id)) groups.set(id, { id, name: state.attributes.card_meter_name || state.attributes.meter_name || t("Stromzähler", "Electricity meter"), states: [] });
      groups.get(id).states.push(state);
    }
    const meters = [...groups.values()].sort((a,b) => String(a.name).localeCompare(String(b.name), locale));
    const storageKey = `verbrauchsmonitor-period-meter:${this.config.card_storage_key || this.config.title || "default"}`;
    if (!this._selectedMeterId) {
      try { this._selectedMeterId = localStorage.getItem(storageKey) || ""; } catch (_) { /* local storage optional */ }
    }
    if (!meters.some(m => m.id === this._selectedMeterId)) this._selectedMeterId = meters.some(m => m.id === this.config.meter_id) ? this.config.meter_id : (meters[0]?.id || "");
    const selected = meters.find(m => m.id === this._selectedMeterId);
    const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
    const valid = s => Boolean(s) && !["unknown","unavailable","none",""].includes(String(s.state ?? "").trim().toLowerCase()) && Number.isFinite(Number(s.state)) && Number(s.state) >= 0;
    const format = s => {
      if (!valid(s)) return "";
      const unit = s.attributes.unit_of_measurement || "kWh";
      const precision = unit.toLowerCase() === "kwh" ? 3 :
        (Number.isInteger(Number(s.attributes.suggested_display_precision))
          ? Math.max(0, Math.min(6, Number(s.attributes.suggested_display_precision))) : 3);
      return `<span>${esc(new Intl.NumberFormat(locale,{minimumFractionDigits:precision,maximumFractionDigits:precision}).format(Number(s.state)))}</span> <small>${esc(unit)}</small>`;
    };
    // Missing visible_values means nothing was selected; never invent placeholder tiles.
    const configured = Array.isArray(this.config.visible_values) ? this.config.visible_values : [];
    let title = esc(String(this.config.title ?? "").trim());
    const renderDirection = (direction, meter = selected, section = null, first = false) => {
      const states = meter?.states || [];
      const order = section ? (section.visible_values || []) : (Array.isArray(this.config[`${direction}_order`]) ? this.config[`${direction}_order`] : []);
      const selectedRoles = roles.filter(r => r[2] === direction && (section ? order : configured).includes(r[0]));
      selectedRoles.sort((a,b) => { const ai=order.indexOf(a[0]), bi=order.indexOf(b[0]); return (ai<0?999:ai)-(bi<0?999:bi); });
      const available = selectedRoles.map(([role,label,,icon]) => ({role,label,icon,state:states.find(s => s.attributes.vm_role === role)})).filter(item => valid(item.state));
      if (!available.length) return "";
      const reset = states.filter(s => ["today", "week", "month", "year"].some(role => s.attributes.vm_role === `${direction}_${role}`))
        .flatMap(s => [s.attributes.last_reset_at, s.attributes.last_reset])
        .filter(value => typeof value === "string" && value.includes("T") && Number.isFinite(Date.parse(value)))
        .sort((a,b) => Date.parse(b) - Date.parse(a))[0] || null;
      let resetText = "";
      if ((section ? section.show_reset_time : this.config.show_reset_time) !== false && reset) {
        const date = new Date(reset);
        if (!Number.isNaN(date.getTime())) resetText = ` <span class="reset">(${t("ab", "since")} ${new Intl.DateTimeFormat(locale,{dateStyle:"short",timeStyle:"short"}).format(date)} ${t("Uhr", "")})</span>`;
      }
      const defaultHeading = direction === "consumption" ? t("Verbrauch:", "Consumption:") : t("Einspeisung:", "Feed-in:");
      let heading = section ? String(section.title ?? "").trim() : defaultHeading;
      // Older configurations used the card title as the first section heading.
      // Preserve custom titles but merge a matching direction heading and date.
      if(first && !heading && title && title.replace(/:$/, "") === esc(defaultHeading.replace(/:$/, ""))) {
        heading = String(this.config.title).trim(); title = "";
      }
      const tiles = available.map(item => `<div class="period-tile" role="button" tabindex="0" data-entity-id="${esc(item.state.entity_id)}"><div class="vm-period-tile-heading"><span>${esc(item.label)}</span><ha-icon icon="${item.icon}"></ha-icon></div><div class="period-value">${format(item.state)}</div></div>`).join("");
      return `<section class="period-section">${heading ? `<h2>${esc(heading)}${resetText}</h2>` : resetText ? `<div class="reset-only">${resetText}</div>` : ""}<div class="period-grid">${tiles}</div></section>`;
    };
    const options = meters.map(m => `<option value="${esc(m.id)}" ${m.id===this._selectedMeterId?"selected":""}>${esc(m.name)}</option>`).join("");
    const selector = Array.isArray(this.config.sections) || this.config.show_meter_selector === false ? "" : (meters.length ? `<label class="period-picker">${t("Stromzähler auswählen", "Select electricity meter")}<select id="period-meter" ${meters.length===1?"disabled":""}>${options}</select></label>` : "");
    const sections = Array.isArray(this.config.sections) ? this.config.sections.map((section, index) => {
      if (!section || !["consumption", "feed_in"].includes(section.direction)) return "";
      const meter = meters.find(m => m.id === section.meter_id);
      if (!meter) return `<section class="period-section"><p>${esc(t("Stromzähler nicht verfügbar", "Electricity meter unavailable"))}: ${esc(section.meter_id)}</p></section>`;
      return renderDirection(section.direction, meter, section, index === 0);
    }).join("") : (selected ? `${renderDirection("consumption")}${renderDirection("feed_in")}` : "");
    this.innerHTML = `<ha-card>${title ? `<h1 class="vm-period-card-title">${title}</h1>` : ""}<div class="period-content" style="${title ? "" : "padding-top:20px"}">${selector}${sections}</div></ha-card><style>
      :host{display:block;min-width:0}ha-card{overflow:hidden}.vm-period-card-title{margin:0;padding:20px 20px 5px;font-size:1.5rem;font-weight:400;line-height:1.25;color:var(--ha-card-header-color,var(--primary-text-color));overflow-wrap:anywhere}.period-content{padding:0 20px 20px;display:grid;gap:12px;min-width:0}.period-picker{display:grid;gap:7px;padding:12px;border:1px solid var(--divider-color);border-radius:12px;background:var(--secondary-background-color);font-size:13px;font-weight:600;color:var(--secondary-text-color)}.period-picker select{box-sizing:border-box;width:100%;min-height:44px;padding:8px 12px;border:1px solid var(--divider-color);border-radius:8px;background:var(--card-background-color);color:var(--primary-text-color);font:inherit}.period-section{display:grid;gap:10px;min-width:0}.period-section h2{margin:0;font-size:1.5rem;font-weight:400;line-height:1.25;color:var(--primary-text-color);overflow-wrap:anywhere}.reset{display:inline;font-size:.58em;font-weight:400;color:var(--secondary-text-color)}.period-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}.period-tile{min-width:0;box-sizing:border-box;display:grid;grid-template-columns:minmax(0,1fr) max-content;align-items:baseline;gap:8px;padding:14px;border:1px solid var(--divider-color);border-radius:12px;background:var(--card-background-color)}.vm-period-tile-heading{display:contents}.period-tile[role=button]{cursor:pointer}.period-tile:focus-visible{outline:2px solid var(--primary-color);outline-offset:2px}.period-tile .period-value{grid-row:2;grid-column:1/-1;display:flex;align-items:baseline;gap:.22em;min-width:0;font-size:clamp(18px,3.2vw,28px)}.vm-period-tile-heading span{grid-row:1;grid-column:1;align-self:center;min-width:0;overflow-wrap:anywhere;color:var(--secondary-text-color);font-size:14px;font-weight:500;line-height:1.25}.vm-period-tile-heading ha-icon{grid-row:1;grid-column:2;place-self:center;color:var(--state-icon-color,var(--primary-color));--mdc-icon-size:24px}.period-tile .period-value span{min-width:0;line-height:1.2;color:var(--primary-text-color);white-space:nowrap;overflow:hidden;text-overflow:clip;font-variant-numeric:tabular-nums}.period-tile .period-value small{flex:none;font-size:.58em;color:var(--secondary-text-color,#626262)}@media(max-width:420px){.period-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.vm-period-card-title{padding-inline:10px}.period-content{padding:0 10px 10px}.period-tile{padding:10px}.period-tile .period-value{font-size:clamp(16px,4.8vw,23px)}}
      </style>`;
    for (const tile of this.querySelectorAll?.(".period-tile[data-entity-id]") || []) {
      const open = event => {
        event.stopPropagation();
        this.dispatchEvent(new CustomEvent("hass-more-info", {
          detail: { entityId: tile.dataset.entityId }, bubbles: true, composed: true
        }));
      };
      tile.addEventListener("click", open);
      tile.addEventListener("keydown", event => {
        if (event.key === "Enter" || event.key === " ") { event.preventDefault(); open(event); }
      });
    }
    this.querySelector("#period-meter")?.addEventListener("change", e => {
      this._selectedMeterId = e.target.value;
      try { localStorage.setItem(storageKey, this._selectedMeterId); } catch (_) { /* storage optional */ }
      this.render();
    });
  }
}
customElements.define("verbrauchsmonitor-period-card", VerbrauchsMonitorPeriodCard);

class VerbrauchsMonitorPeriodCardEditor extends HTMLElement {
  connectedCallback() {
    this._focusOutListener = () => queueMicrotask(() => {
      if (this._renderPending && !this.matches(":focus-within")) {
        this._renderPending = false;
        this.render();
      }
    });
    this.addEventListener("focusout", this._focusOutListener);
  }
  disconnectedCallback() { if (this._focusOutListener) this.removeEventListener("focusout", this._focusOutListener); }
  _requestEditorRender() {
    if (this.matches(":focus-within")) { this._renderPending = true; return; }
    this.render();
  }
  setConfig(config) {
    const next = config || {};
    // HA may echo config-changed back through setConfig; do not destroy active controls.
    if (this.config && JSON.stringify(this.config) === JSON.stringify(next)) return;
    this.config = { ...next };
    if (this._editorInitialized) this._requestEditorRender();
  }
  set hass(hass) {
    this._hass = hass;
    if (!this._editorInitialized) { this._editorInitialized = true; this.render(); }
  }
  _change(update) {
    this.config = { ...this.config, ...update };
    this.dispatchEvent(new CustomEvent("config-changed", { detail: { config: this.config }, bubbles: true, composed: true }));
    this.render();
  }
  render() {
    if (!this.config) return;
    if (!this.config.card_storage_key) {
      this.config = { ...this.config, card_storage_key: globalThis.crypto?.randomUUID?.() || `vm-period-${Date.now()}-${Math.random().toString(36).slice(2)}` };
      this.dispatchEvent(new CustomEvent("config-changed", { detail: { config: this.config }, bubbles: true, composed: true }));
    }
    const de = (this._hass?.locale?.language || "de").toLowerCase().startsWith("de");
    const t = (a,b) => de ? a : b;
    const esc = v => String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
    const meters = new Map();
    for (const state of Object.values(this._hass?.states || {})) {
      if (!state.entity_id.startsWith("sensor.") || !state.attributes?.vm_role || String(state.attributes.meter_status || "").trim().toLowerCase() !== "aktiv") continue;
      const id = String(state.attributes.card_meter_id || state.attributes.meter_id || "");
      if (!id) continue;
      if (!meters.has(id)) meters.set(id, { id, name: state.attributes.card_meter_name || state.attributes.meter_name || t("Stromzähler", "Electricity meter"), roles: new Set() });
      meters.get(id).roles.add(state.attributes.vm_role);
    }
    const meterList = [...meters.values()];
    const selectedMeterId = meters.has(this.config.meter_id) ? this.config.meter_id : (meterList[0]?.id || "");
    const selectedMeter = meters.get(selectedMeterId);
    const catalog = [
      { group:"consumption", title:t("Verbrauch","Consumption"), values:[["consumption_today",t("Tag","Day")],["consumption_week",t("Woche","Week")],["consumption_month",t("Monat","Month")],["consumption_year",t("Jahr","Year")]] },
      { group:"feed_in", title:t("Einspeisung","Feed-in"), values:[["feed_in_today",t("Tag","Day")],["feed_in_week",t("Woche","Week")],["feed_in_month",t("Monat","Month")],["feed_in_year",t("Jahr","Year")]] }
    ];
    // Multi-meter mode is opt-in and leaves legacy settings intact.
    if (Array.isArray(this.config.sections)) {
      const sections = this.config.sections;
      const update = (index, patch) => this._change({sections: sections.map((item, i) => i === index ? {...item, ...patch} : item)});
      const choices = (items, current) => items.map(([value, label]) => `<option value="${esc(value)}" ${value===current?"selected":""}>${esc(label)}</option>`).join("");
      const rows = sections.map((item, i) => {
        const meter = meters.get(item.meter_id);
        const directions = catalog.filter(g => g.values.some(([role]) => meter?.roles.has(role)));
        const values = catalog.find(g => g.group === item.direction)?.values.filter(([role]) => meter?.roles.has(role)) || [];
        const chosen = Array.isArray(item.visible_values) ? item.visible_values : [];
        const meterChoices = meterList.map(m => [m.id,m.name]);
        if (!meter && item.meter_id) meterChoices.unshift([item.meter_id, `${t("Nicht verfügbar", "Unavailable")}: ${item.meter_id}`]);
        return `<fieldset data-section="${i}"><legend>${t("Anzeigebereich", "Section")} ${i+1}</legend>
          <label>${t("Stromzähler", "Meter")}<select data-field="meter_id">${choices(meterChoices,item.meter_id)}</select></label>
          <label>${t("Messrichtung", "Direction")}<select data-field="direction">${choices(directions.map(g=>[g.group,g.title]),item.direction)}</select></label>
          <label>${t("Überschrift", "Heading")}<input data-field="title" placeholder="${esc(meter?.name || "")}" value="${esc(item.title ?? "")}"></label>
          <label><input data-field="show_reset_time" type="checkbox" ${item.show_reset_time===false?"":"checked"}>${t("Startdatum und Uhrzeit anzeigen", "Show start date and time")}</label>
          ${chosen.map((role,j)=>`<div>${esc(values.find(v=>v[0]===role)?.[1] || role)} <button data-value="${j}" data-move="-1" ${j===0?"disabled":""}>↑</button><button data-value="${j}" data-move="1" ${j===chosen.length-1?"disabled":""}>↓</button><button data-value="${j}" data-remove-value>×</button></div>`).join("")}
          <select data-add-value><option value="">${t("Wert hinzufügen …", "Add value …")}</option>${choices(values.filter(([r])=>!chosen.includes(r)),"")}</select>
          <div><button data-shift="-1" ${i===0?"disabled":""}>↑</button><button data-shift="1" ${i===sections.length-1?"disabled":""}>↓</button><button data-remove-section>${t("Entfernen", "Remove")}</button></div></fieldset>`;
      }).join("");
      this.innerHTML = `<div class="vm-sections"><label>${t("Titel", "Title")}<input id="multi-title" value="${esc(this.config.title ?? "")}"></label>${rows}<button id="add-section" ${meterList.length?"":"disabled"}>${t("Weiteren Abschnitt hinzufügen", "Add another section")}</button><button id="legacy-mode">${t("Einzelzählermodus", "Single-meter mode")}</button></div><style>.vm-sections, .vm-sections fieldset{display:grid;gap:10px;min-width:0}.vm-sections fieldset{border:1px solid var(--divider-color);border-radius:8px}.vm-sections label{display:flex;flex-wrap:wrap;gap:8px;align-items:center}.vm-sections input,.vm-sections select,.vm-sections button{max-width:100%;padding:7px;background:var(--card-background-color);color:var(--primary-text-color);border:1px solid var(--divider-color);border-radius:6px}</style>`;
      const seed = meter => { const group = catalog.find(g=>g.values.some(([r])=>meter?.roles.has(r))); return {meter_id:meter?.id || "", direction:group?.group || "consumption", visible_values:[],show_reset_time:true}; };
      this.querySelector("#multi-title").onchange = e=>this._change({title:e.target.value,title_configured:true});
      this.querySelector("#add-section").onclick = ()=>this._change({sections:[...sections,seed(meterList[0])]});
      this.querySelector("#legacy-mode").onclick = ()=>{const {sections: unused,...legacy}=this.config;this.config=legacy;this._change({});};
      this.querySelectorAll("[data-section]").forEach(row=>{
        const i=Number(row.dataset.section), item=sections[i], chosen=item.visible_values || [];
        row.querySelectorAll("[data-field]").forEach(input=>input.onchange=()=>{
          const key=input.dataset.field;
          if(key==="meter_id") update(i,seed(meters.get(input.value)));
          else if(key==="direction") update(i,{direction:input.value,visible_values:[]});
          else update(i,{[key]:input.type==="checkbox"?input.checked:input.value});
        });
        row.querySelector("[data-add-value]").onchange=e=>{if(e.target.value) update(i,{visible_values:[...chosen,e.target.value]});};
        row.querySelector("[data-remove-section]").onclick=()=>this._change({sections:sections.filter((_,j)=>j!==i)});
        row.querySelectorAll("[data-shift]").forEach(b=>b.onclick=()=>{const next=[...sections],j=i+Number(b.dataset.shift);if(j>=0&&j<next.length){[next[i],next[j]]=[next[j],next[i]];this._change({sections:next});}});
        row.querySelectorAll("[data-value]").forEach(b=>b.onclick=()=>{const next=[...chosen],j=Number(b.dataset.value);if(b.hasAttribute("data-remove-value"))next.splice(j,1);else{const k=j+Number(b.dataset.move);if(k>=0&&k<next.length)[next[j],next[k]]=[next[k],next[j]];}update(i,{visible_values:next});});
      });
      return;
    }
    const selected = Array.isArray(this.config.visible_values) ? [...this.config.visible_values] : [];
    const groups = catalog.map(g => {
      const order = Array.isArray(this.config[`${g.group}_order`]) ? this.config[`${g.group}_order`] : [];
      const meterValues = g.values.filter(([r]) => selectedMeter?.roles.has(r));
      const current = meterValues.filter(([r]) => selected.includes(r)).sort((a,b) => { const ai=order.indexOf(a[0]),bi=order.indexOf(b[0]); return (ai<0?999:ai)-(bi<0?999:bi); });
      const chips = current.map(([r,label],i) => `<span class="chip" draggable="true" data-role="${r}" data-group="${g.group}">↕ ${label}<button type="button" data-up="${r}" data-group="${g.group}" ${i===0?"disabled":""}>↑</button><button type="button" data-down="${r}" data-group="${g.group}" ${i===current.length-1?"disabled":""}>↓</button><button type="button" data-remove="${r}">×</button></span>`).join("");
      const available = meterValues.filter(([r]) => !selected.includes(r));
      return `<section class="group"><h4>${g.title}</h4><div class="chips">${chips || `<span>${t("Keine Werte ausgewählt","No values selected")}</span>`}</div><div class="add"><select data-select="${g.group}" ${available.length?"":"disabled"}><option value="">${t("Wert hinzufügen …","Add value …")}</option>${available.map(([r,l])=>`<option value="${r}">${l}</option>`).join("")}</select><button type="button" data-add="${g.group}" ${available.length?"":"disabled"}>${t("Hinzufügen","Add")}</button></div></section>`;
    }).join("");
    const meterOptions = meterList.map(m => `<option value="${esc(m.id)}" ${m.id===selectedMeterId?"selected":""}>${esc(m.name)}</option>`).join("");
    this.innerHTML = `<div class="editor"><label>${t("Stromzähler","Electricity meter")}<select id="period-editor-meter" ${meterList.length?"":"disabled"}>${meterOptions}</select></label><label>${t("Titel","Title")}<input id="period-title" value="${esc(this.config.title ?? "VerbrauchsMonitor – Verbrauchsübersicht")}"></label><label class="check"><input id="show-meter-selector" type="checkbox" ${this.config.show_meter_selector===false?"":"checked"}> ${t("Stromzähler-Auswahl in der Karte anzeigen","Show meter selector on the card")}</label><label class="check"><input id="show-reset" type="checkbox" ${this.config.show_reset_time===false?"":"checked"}> ${t("Startdatum und Uhrzeit (letzte Rücksetzung) anzeigen","Show start date and time (last reset)")}</label>${groups}<button id="multi-mode" type="button">${t("Weiteren Abschnitt hinzufügen", "Add another section")}</button></div><style>.editor{display:grid;gap:12px;padding:12px;color:var(--primary-text-color)}.editor label{display:flex;gap:8px;align-items:center;min-width:0}.editor label:not(.check) input{flex:1;min-width:0}.editor input,.editor select{min-width:0;padding:9px;border:1px solid var(--divider-color);border-radius:7px;background:var(--card-background-color);color:var(--primary-text-color)}.editor label.check{align-items:flex-start}.group{display:grid;gap:8px;padding:12px;border:1px solid var(--divider-color);border-radius:10px}.group h4{margin:0}.chips{display:flex;flex-wrap:wrap;gap:7px}.chip{display:inline-flex;align-items:center;gap:6px;padding:6px 8px;border-radius:18px;background:var(--secondary-background-color)}.chip button,.add button{border:0;border-radius:7px;padding:6px 9px;background:var(--divider-color);color:var(--primary-text-color)}.chip[draggable=true]{cursor:grab}.add{display:flex;gap:8px}.add select{flex:1;min-width:0}.add button:disabled,.add select:disabled{opacity:.5}</style>`;
    this.querySelector("#multi-mode")?.addEventListener("click",()=>this._change({sections:catalog.map(g=>({meter_id:selectedMeterId,direction:g.group,visible_values:g.values.map(([r])=>r).filter(r=>selected.includes(r)),show_reset_time:this.config.show_reset_time!==false})).filter(s=>s.visible_values.length)}));
    this.querySelector("#period-editor-meter")?.addEventListener("change",e=>{
      const id=e.target.value; const roles=meters.get(id)?.roles || new Set();
      this._change({meter_id:id,visible_values:selected.filter(role=>roles.has(role))});
    });
    this.querySelector("#period-title").addEventListener("change",e=>this._change({title:e.target.value}));
    this.querySelector("#show-meter-selector").addEventListener("change",e=>this._change({show_meter_selector:e.target.checked}));
    this.querySelector("#show-reset").addEventListener("change",e=>this._change({show_reset_time:e.target.checked}));
    this.querySelectorAll("[data-remove]").forEach(b=>b.addEventListener("click",()=>this._change({visible_values:selected.filter(r=>r!==b.dataset.remove)})));
    this.querySelectorAll("[data-add]").forEach(b=>b.addEventListener("click",()=>{const v=this.querySelector(`[data-select="${b.dataset.add}"]`)?.value;if(v)this._change({visible_values:[...selected,v]});}));
    const move=(group,role,delta)=>{const key=`${group}_order`;const order=Array.isArray(this.config[key])?[...this.config[key]]:[];const list=catalog.find(x=>x.group===group).values.map(([r])=>r).filter(r=>selected.includes(r)).sort((a,b)=>{const ai=order.indexOf(a),bi=order.indexOf(b);return(ai<0?999:ai)-(bi<0?999:bi);});const i=list.indexOf(role),j=i+delta;if(i<0||j<0||j>=list.length)return;[list[i],list[j]]=[list[j],list[i]];this._change({[key]:list});};
    this.querySelectorAll("[data-up]").forEach(b=>b.addEventListener("click",()=>move(b.dataset.group,b.dataset.up,-1)));
    this.querySelectorAll("[data-down]").forEach(b=>b.addEventListener("click",()=>move(b.dataset.group,b.dataset.down,1)));
    this.querySelectorAll("[data-role]").forEach(chip=>{
      chip.addEventListener("dragstart",e=>{e.dataTransfer.setData("text/plain",JSON.stringify({role:chip.dataset.role,group:chip.dataset.group}));e.dataTransfer.effectAllowed="move";});
      chip.addEventListener("dragover",e=>e.preventDefault());
      chip.addEventListener("drop",e=>{e.preventDefault();let data;try{data=JSON.parse(e.dataTransfer.getData("text/plain"));}catch(_){return;}const group=chip.dataset.group;if(data.group!==group||data.role===chip.dataset.role)return;const key=`${group}_order`;const order=Array.isArray(this.config[key])?[...this.config[key]]:[];const list=catalog.find(x=>x.group===group).values.map(([r])=>r).filter(r=>selected.includes(r)).sort((a,b)=>{const ai=order.indexOf(a),bi=order.indexOf(b);return(ai<0?999:ai)-(bi<0?999:bi);});const from=list.indexOf(data.role),to=list.indexOf(chip.dataset.role);if(from<0||to<0)return;list.splice(from,1);list.splice(to,0,data.role);this._change({[key]:list});});
    });
  }
}
customElements.define("verbrauchsmonitor-period-card-editor", VerbrauchsMonitorPeriodCardEditor);
window.customCards.push({ type:"verbrauchsmonitor-period-card", name:"VerbrauchsMonitor – Verbrauchsübersicht", description:"Zeigt ausgewählte Zeitraumwerte für aktive Stromzähler." });
