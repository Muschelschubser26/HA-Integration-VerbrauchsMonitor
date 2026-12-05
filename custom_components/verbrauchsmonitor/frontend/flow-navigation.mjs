/* Scoped footer adapter for Home Assistant's dialog-data-entry-flow.
 * Normal submit continues through the native form. Back uses a separate
 * server-side navigation command; no validation/save action is executed.
 * If the expected HA elements are missing, leave the original UI untouched.
 */
const states = new WeakMap();
// BEGIN GENERATED BUTTON LABELS
export const labels = {
  "de": {
    "apply": "Übernehmen",
    "status": "Status anzeigen",
    "optimize": "Optimieren",
    "export": "Exportieren",
    "import": "Importieren",
    "exchange": "Zählertausch durchführen",
    "back": "Zurück",
    "cancel": "Abbrechen",
    "close": "Schließen",
    "next": "Weiter",
    "finish": "Fertigstellen",
    "ok": "OK",
    "save": "Speichern",
    "preview": "Vorschau erstellen",
    "reset": "Zurücksetzen",
    "delete": "Löschen",
    "open_settlement": "Abrechnung öffnen",
    "create_settlement": "Abrechnung erstellen und öffnen",
    "save_settlement": "Abrechnung speichern",
    "error": "Zurückgehen fehlgeschlagen.",
    "create_meter": "Zähler anlegen",
    "save_correction": "Korrektur speichern",
    "delete_booking": "Buchung löschen",
    "save_changes": "Änderungen speichern"
  },
  "en": {
    "apply": "Apply",
    "status": "Show status",
    "optimize": "Optimize",
    "export": "Export",
    "import": "Import",
    "exchange": "Perform meter exchange",
    "back": "Back",
    "cancel": "Cancel",
    "close": "Close",
    "next": "Next",
    "finish": "Finish",
    "ok": "OK",
    "save": "Save",
    "preview": "Create preview",
    "reset": "Reset",
    "delete": "Delete",
    "open_settlement": "Open settlement",
    "create_settlement": "Create and open settlement",
    "save_settlement": "Save settlement",
    "error": "Could not go back.",
    "create_meter": "Create meter",
    "save_correction": "Save correction",
    "delete_booking": "Delete booking",
    "save_changes": "Save changes"
  }
};
const primaryKeys = Object.freeze({
  "user": "next",
  "setup_partner": "next",
  "setup_contract_consumption": "next",
  "setup_contract_feed_in": "next",
  "setup_meter_mode": "next",
  "setup_meter": "next",
  "setup_summary": "finish",
  "contracts": "next",
  "meters": "next",
  "meter_edit": "finish",
  "contract_wizard_identity": "next",
  "contract_wizard_prices": "finish",
  "booking_edit": "save_changes",
  "meter_select": "next",
  "database_status": "status",
  "database_optimize": "optimize",
  "database_export": "export",
  "database_import": "import",
  "database_result": "back",
  "data_management_confirm": "reset",
  "contract_select": "next",
  "contract_delete_confirm": "delete",
  "database_reset_confirm": "finish",
  "forecast": "save",
  "forecast_single": "save",
  "reset_data": "next",
  "meter_feed_in_directions": "save",
  "settlement_create": "next",
  "settlement_view": "open_settlement",
  "meter_exchange": "next",
  "meter_exchange_preview": "next",
  "meter_exchange_confirm": "exchange",
  "setup_wizard": "next",
  "period_reset_history": "back",
  "setup_wizard_contracts": "next",
  "settlement_view_result": "back",
  "settlement_delete_confirm": "delete",
  "setup_exchange_predecessor": "create_meter",
  "booking_delete_confirm": "delete_booking",
  "settlement_create_period": "next",
  "meter_delete_confirm": "delete",
  "settlement_create_confirm": "next",
  "settlement_create_interim": "next",
  "settlement_readings": "create_settlement",
  "settlement_readings_next": "next",
  "meter_exchange_unavailable": "back",
  "setup_wizard_directions": "next",
  "meter_delete_success": "ok",
  "contract_delete_success": "ok",
  "data_reset_success": "ok",
  "automatic_settlement": "back",
  "vm_notice": "back",
  "about": "back",
  "additional_values": "save",
  "advance_meter": "next",
  "advance_direction": "next",
  "advance_months": "finish",
  "billing_bookings": "next",
  "forecast_reset_select": "next",
  "advance_change": "next",
  "advance_change_direction": "next",
  "advance_change_value": "finish",
  "recorder_entities_plain": "back",
  "recorder_entities_include": "back",
  "period_reset_select": "next",
  "meter_exchange_config": "preview",
  "settlement_delete": "next",
  "booking_select": "next",
  "database_backup_create": "finish",
  "database_backup_delete": "next",
  "database_backup_empty": "ok",
  "database_backup_delete_confirm": "delete",
  "database_backup_success": "ok",
  "database_backup_delete_success": "ok",
  "setup_exchange_success": "next",
  "contract_save_success": "finish",
  "meter_exchange_success": "ok",
  "reading_correction_select": "next",
  "reading_correction_edit": "next",
  "reading_correction_confirm": "save_correction",
  "reading_correction_success": "next",
  "reading_correction_empty": "back",
  "booking_select_edit": "next",
  "booking_select_delete": "next"
});
// END GENERATED BUTTON LABELS
const returnOnly = new Set(["vm_notice", "meter_exchange_unavailable", "settlement_view_result", "about",
  "period_reset_history", "automatic_settlement", "recorder_entities_plain", "recorder_entities_include", "database_result", "reading_correction_empty"]);

export function primaryButtonKey(step) {
  const id = step.step_id || "";
  if (step.type === "create_entry") return "finish";
  return primaryKeys[id] || "ok";
}
export function navigationPolicy(step, german = true) {
  const t = labels[german ? "de" : "en"];
  const back = step?.description_placeholders?.vm_navigation === "back";
  const blocked = step.step_id === "meter_exchange" && !!step.errors?.base && (!step.data_schema || step.data_schema.length === 0);
  if (["meter_delete_success", "contract_delete_success", "data_reset_success", "database_backup_success", "database_backup_delete_success", "database_backup_empty"].includes(step.step_id)) return { back: false, cancel: false, close: false, primary: t.ok };
  if (["setup_exchange_success", "contract_save_success", "meter_exchange_success", "reading_correction_success"].includes(step.step_id)) return { back: false, cancel: false, close: false, primary: t[primaryButtonKey(step)] };
  if (step.type === "menu") return { back, cancel: false, close: !back, primary: null };
  if (step.type === "abort") return { back: false, cancel: false, close: true, primary: null };
  if (step.type === "create_entry") return { back: false, cancel: false, close: false, primary: t.finish };
  if (blocked || returnOnly.has(step.step_id)) return { back, cancel: false, close: !back, primary: null };
  const primary = t[primaryButtonKey(step)];
  // Preserve action-specific native labels, e.g. explicit reset or exchange.
  return { back, cancel: true, close: false, primary };
}

// Render all owned controls using semantic references. The legacy factory signature
// stays available for other components; menu code uses the keyed factory below.
export function actionButton(doc, text, kind) {
  const button = doc.createElement("button");
  button.type = "button";
  button.textContent = text;
  button.dataset.vmAction = kind;
  button.dataset.vmButton = kind;
  const background = kind === "cancel" ? "#757575" : kind === "delete" || kind === "reset" ? "#db4437"
    : kind === "close" ? "#43a047"
    : kind === "save_settlement" ? "#1565c0" : "var(--primary-color,#039bc1)";
  button.style.cssText = ` ${kind === "cancel" ? "margin-inline-end:auto;" : ""}font:inherit;font-weight:500;min-height:40px;padding:8px 18px;border:0;border-radius:24px;cursor:pointer;background:${background};color:var(--text-primary-color,white);`;
  return button;
}
export function actionFromKey(doc, key, german = true, kind = key) {
  const text = labels[german ? "de" : "en"][key];
  if (typeof text !== "string") throw new Error(`Unknown button key: ${key}`);
  const button = actionButton(doc, text, kind);
  button.dataset.vmButton = key;
  return button;
}

function restoreNative(state) {
  state.reader?.cleanup(); state.reader = undefined;
  state.historyCleanup?.(); state.historyCleanup=undefined;
  state.custom?.remove();
  state.notice?.remove();
  state.status?.remove(); state.status = undefined;
  state.statusCleanup?.(); state.statusCleanup=undefined;
  for (const style of state.overflowStyles || []) style.remove();
  state.overflowStyles=[];
  if (state.native) state.native.style.display = state.nativeDisplay;
  for (const [node, display] of state.menuItems || []) node.style.display = display;
  state.custom = state.notice = state.native = undefined;
  state.menuObserver?.disconnect();
  state.menuRoot = undefined;
  state.menuItems = [];
  state.step = undefined; state.selectedReaderId=undefined;
}

const readerFields = ["consumption_entity", "consumption_power_entity", "feed_in_entity", "feed_in_power_entity"];
export function readerSelection(readers, editing, data) {
  const matching = readers.filter(reader => readerFields.some(key => data?.[key] && reader.fields[key] === data[key]));
  if (editing) return matching.length === 1 ? matching[0].id : "";
  return "";
}
export function readerDraft(data, reader, available) {
  const next = {...data};
  if (available.has("name") && !String(next.name || "").trim()) next.name = reader.name || "";
  for (const key of [...readerFields, "meter_number"]) {
    if (available.has(key)) next[key] = reader.fields[key] || "";
  }
  const directions = ["consumption", "feed_in"].filter(direction => available.has(direction + "_entity"));
  if (directions.length === 1 && reader.fields.shared_power_entity) {
    const role = directions[0] + "_power_entity";
    if (available.has(role) && !next[role] && next[directions[0] + "_entity"]) next[role] = reader.fields.shared_power_entity;
  }
  return next;
}
// Keep the native form as the source of truth; the supplemental picker
// changes only its draft. No service call or save is performed here.
export function orderedMeterCandidates(candidates, role, deviceId) {
  return candidates.filter(item => item.ranks?.[role] != null).slice().sort((a,b) => {
    const group = item => deviceId && item.device === deviceId && item.ranks[role] <= 20 ? 0 : 1;
    return group(a)-group(b) || a.ranks[role]-b.ranks[role] ||
      (a.name || a.id).localeCompare(b.name || b.id, undefined, {sensitivity:"base"}) || a.id.localeCompare(b.id);
  });
}
function attachMeterPicker(el, item, candidates, key, form, haForm, dialog, t, combined) {
  const native = el.shadowRoot?.querySelector("#selector, ha-selector-entity");
  if (!native) return;
  const doc = dialog.ownerDocument;
  const wrapper = doc.createElement("div");
  wrapper.style.cssText = "display:grid;gap:6px;min-width:0;margin:3px 0;";
  const label = doc.createElement("label");
  const roleLabels = {
    consumption_entity:t("Verbrauchszähler: ","Consumption meter: "),
    feed_in_entity:t("Einspeisezähler: ","Feed-in meter: "),
    consumption_power_entity:combined?t("Aktuelle Verbrauchsleistung: ","Current consumption power: "):t("Aktuelle Verbrauchsleistung (optional): ","Current consumption power (optional): "),
    feed_in_power_entity:combined?t("Aktuelle Einspeiseleistung: ","Current feed-in power: "):t("Aktuelle Einspeiseleistung (optional): ","Current feed-in power (optional): "),
  };
  label.textContent = roleLabels[key];
  const picker = doc.createElement("select");
  const input = doc.createElement("input");
  const style = "box-sizing:border-box;width:100%;min-width:0;padding:10px;background:var(--card-background-color);color:var(--primary-text-color);border:1px solid var(--divider-color);border-radius:4px;font:inherit;";
  picker.style.cssText=style;input.style.cssText=style;
  picker.dataset.vmMeterPicker=key;
  input.type="text";input.autocapitalize="off";input.spellcheck=false;
  input.placeholder="sensor.…";input.setAttribute("aria-label",t("Vollständige Entitäts-ID", "Full entity ID"));
  const manual = doc.createElement("div");manual.style.cssText="display:flex;gap:6px;align-items:center;";
  const apply = actionFromKey(doc,"apply",t("de","en")==="de","primary");
  apply.style.flex="none";
  const error = doc.createElement("div");error.setAttribute("role","alert");error.style.cssText="font-size:12px;color:var(--error-color);";error.hidden=true;
  manual.append(input,apply);label.append(picker);wrapper.append(label,manual,error);
  const oldDisplay=native.style.display;
  native.style.display="none";
  native.after(wrapper);
  const commit = raw => {
    const value=String(raw || "").trim();
    const found=candidates.find(candidate=>candidate.id===value);
    // Registered but unavailable / filtered IDs are verified by the backend.
    if (value && !/^sensor\.[a-z0-9_]+$/.test(value)) {
      error.textContent=t("Entität nicht gefunden. Bitte die vollständige Entitäts-ID prüfen.","Entity not found. Check the full entity ID.");error.hidden=false;return false;
    }
    if(found?.occupied){error.textContent=t("Bereits einem aktiven Zähler zugeordnet.","Already assigned to an active meter.");error.hidden=false;return false;}
    error.hidden=true;
    // Record our own commit before rendering; a delayed redraw must not clear
    // a subsequent validation error or overwrite the user's manual input.
    item.picker.lastValue=value;
    const next={...(haForm.data || form._stepData || {}),[key]:value};
    form._stepData=next;haForm.data=next;el.value=value;
    haForm.dispatchEvent(new CustomEvent("value-changed",{detail:{value:next},bubbles:true,composed:true}));
    input.value=value;
    if(value && !Array.from(picker.options).some(option=>option.value===value)) picker.add(new Option(value,value),1);
    picker.value=value;
    return true;
  };
  picker.addEventListener("change",()=>{if(!commit(picker.value))picker.value=(haForm.data||{})[key]||"";});
  apply.addEventListener("click",()=>commit(input.value));
  input.addEventListener("keydown",event=>{if(event.key==="Enter"){event.preventDefault();event.stopPropagation();commit(input.value);}});
  item.picker={native,wrapper,picker,input,error,oldDisplay,signature:null,lastValue:null,
    cleanup:()=>{wrapper.remove();native.style.display=oldDisplay;}};
}
function updateMeterPicker(item, candidates, key, device, entity, t) {
  const control=item.picker;if(!control)return;
  const signature=JSON.stringify([device,entity]);
  if(control.signature===signature)return;
  control.signature=signature;
  const ordered=orderedMeterCandidates(candidates,key,device);
  const options=[new Option(t("Entität auswählen …","Select entity …"),"")];
  if(entity&&!ordered.some(candidate=>candidate.id===entity))options.push(new Option(entity,entity));
  for(const candidate of ordered){
    const text=candidate.name===candidate.id?candidate.id:`${candidate.name} (${candidate.id})`;
    const option=new Option(text+(candidate.occupied?t(" – bereits zugeordnet"," – already assigned"):""),candidate.id);
    option.disabled=!!candidate.occupied&&candidate.id!==entity;options.push(option);
  }
  control.picker.replaceChildren(...options);control.picker.value=entity||"";
  if(control.lastValue!==entity){control.input.value=entity||"";control.lastValue=entity;control.error.hidden=true;}
}
function deepElements(root, predicate) {
  const matches = [];
  if (!root?.querySelectorAll) return matches;
  for (const el of root.querySelectorAll("*")) {
    if (predicate(el)) matches.push(el);
    if (el.shadowRoot) matches.push(...deepElements(el.shadowRoot, predicate));
  }
  return matches;
}
function decorateReader(dialog, state, form, step, german) {
  if (!dialog.isConnected || state.step !== step) return;
  const raw = step.description_placeholders?.vm_readers;
  const fieldNames = new Set((step.data_schema || []).map(field => field.name));
  const combined = step.description_placeholders?.vm_combined_meter === "1" ||
    (step.step_id === "setup_meter" && fieldNames.has("consumption_entity") && fieldNames.has("feed_in_entity"));
  if (raw === undefined || !form?.shadowRoot) return;
  const haForm = form.shadowRoot.querySelector("ha-form");
  if (!haForm) return;
  const doc = dialog.ownerDocument;
  const t = (de,en) => german ? de : en;
  let readers, candidates=null;
  try { readers = JSON.parse(raw); } catch { return; }
  try { if(step.description_placeholders.vm_picker_candidates!==undefined)candidates=JSON.parse(step.description_placeholders.vm_picker_candidates); } catch { candidates=null; }
  if (!Array.isArray(readers)) return;
  if (!haForm.shadowRoot) { if (haForm.updateComplete) void haForm.updateComplete.then(()=>decorateReader(dialog,state,form,step,german)); return; }
  if (!state.reader || state.reader.form !== haForm) {
    state.reader?.cleanup();
    const group = doc.createElement("div");
    group.style.cssText = "display:grid;gap:6px;margin:16px 0 16px;";
    const label = doc.createElement("label");
    label.textContent = t("Lesekopf / Stromzählergerät:", "Reader / electricity meter device:");
    const select = doc.createElement("select");
    select.style.cssText = "width:100%;padding:12px;background:var(--card-background-color);color:var(--primary-text-color);border:1px solid var(--divider-color);border-radius:4px;font:inherit;";
    select.append(new Option(t("Lesekopf auswählen...", "Select reader..."), ""));
    for (const [filter, title] of [[reader=>!!reader.profile_id,t("Erkannte Leseköpfe", "Recognized readers")],[reader=>!reader.profile_id && reader.priority!=null,t("Vermutete Leseköpfe", "Suspected readers")],[reader=>!reader.profile_id && reader.priority==null,t("Weitere mögliche Geräte", "Other possible devices")]]) {
      const candidates = readers.filter(filter);
      if (!candidates.length) continue;
      const options = doc.createElement("optgroup"); options.label = title;
      for (const reader of candidates) options.append(new Option(reader.name, reader.id));
      select.append(options);
    }
    select.disabled = !readers.length;
    label.append(select); group.append(label);
    if (!readers.length) {
      const hint = doc.createElement("div");
      hint.textContent = t("Kein geeignetes Gerät erkannt. Manuelle Zuordnung möglich.", "No suitable device detected. Manual assignment available.");
      hint.style.cssText = "font-size:12px;color:var(--secondary-text-color);";
      group.append(hint);
    }
    haForm.before(group);
    const available = new Set((step.data_schema || []).map(field => field.name));
    const editing = step.description_placeholders.vm_reader_edit === "1";
    const initialData = haForm.data || form._stepData || {};
    select.value = state.selectedReaderId ?? readerSelection(readers, editing, initialData);
    const readerNotice = doc.createElement("div");
    readerNotice.style.cssText = "font-size:12px;color:var(--warning-color,#e68a00);";
    group.append(readerNotice);
    const updateNotice = reader => {
      const occupied = Object.values(reader?.occupied || {});
      const messages = [];
      if (occupied.length) messages.push(t("Bereits einem aktiven Zähler zugeordnet: ", "Already assigned to an active meter: ") + occupied.join(", "));
      if (reader?.raw_meter_number && !reader.fields.meter_number) messages.push(t("Zählernummer nicht eindeutig konvertierbar. Bitte manuell eingeben.", "Meter number could not be decoded. Enter it manually."));
      readerNotice.textContent = messages.join(" · ");
      readerNotice.hidden = !messages.length;
    };
    updateNotice(readers.find(item => item.id === select.value));
    let previousReader = readers.find(item => item.id === select.value);
    const apply = () => {
      state.selectedReaderId=select.value;
      const reader = readers.find(item => item.id === select.value);
      updateNotice(reader);
      if (!reader) { previousReader = undefined; return; }
      const existing = haForm.data || form._stepData || {};
      const draft = previousReader && existing.name === previousReader.name ? {...existing, name:""} : existing;
      const next = readerDraft(draft, reader, available);
      previousReader = reader;
      // Native HA forms keep their own draft; update it and the form as one action.
      form._stepData = next;
      haForm.data = next;
      for (const field of deepElements(haForm.shadowRoot, el => ["ha-selector", "ha-form-selector"].includes(el.localName) && readerFields.includes(el.schema?.name || el.name))) {
        field.value = next[field.schema?.name || field.name];
      }
      haForm.dispatchEvent(new CustomEvent("value-changed", {detail:{value:next}, bubbles:true, composed:true}));
      requestAnimationFrame(() => decorateReader(dialog,state,form,step,german));
    };
    select.addEventListener("change", apply);
    let scheduled=false;
    const eventUpdate = () => {
      if (!dialog.isConnected) {state.reader?.cleanup();state.reader=undefined;return;}
      if (scheduled) return;
      scheduled=true;
      requestAnimationFrame(()=>{scheduled=false;decorateReader(dialog,state,form,step,german);});
    };
    haForm.addEventListener("value-changed", eventUpdate);
    const observer = new MutationObserver(eventUpdate);
    observer.observe(haForm.shadowRoot, {childList:true,subtree:true});
    const nodes = new Map();
    state.reader = {form:haForm, select, nodes, cleanup:()=>{
      observer.disconnect(); haForm.removeEventListener("value-changed",eventUpdate); group.remove();
      for (const [el, item] of nodes) {item.waitForNative?.disconnect();item.picker?.cleanup();item.icon.remove();item.hint.remove();el.style.paddingInlineStart=item.padding;el.style.position=item.position;}
    }};

  }
  const data = haForm.data || form._stepData || {};
  // HA versions use ha-selector (current) or ha-form-selector (legacy).
  // The host schema/name identifies the field; its nested input is not a second field.
  const fields = deepElements(haForm.shadowRoot, el => ["ha-selector", "ha-form-selector"].includes(el.localName) && readerFields.includes(el.schema?.name || el.name));
  for (const [el,item] of state.reader.nodes) if (!el.isConnected) {item.waitForNative?.disconnect();item.picker?.cleanup();item.icon.remove();item.hint.remove();state.reader.nodes.delete(el);}
  for (const el of fields) {
    const key = el.schema?.name || el.name;
    let item = state.reader.nodes.get(el);
    if (!item) {
      const icon = doc.createElement("ha-icon");
      icon.style.cssText = "position:absolute;inset-inline-start:0;top:24px;transform:translateY(-50%);width:24px;height:24px;";
      const hint = doc.createElement("div");
      hint.style.cssText = "font-size:12px;margin:3px 0 0;";
      // Do not insert siblings into ha-form's root: its validity check indexes
      // the native child elements. Extend the selector's own render root instead.
      const target = el.shadowRoot || el;
      const padding = el.style.paddingInlineStart;
      const position = el.style.position;
      el.style.position = "relative";
      el.style.paddingInlineStart = "32px";
      target.append(icon, hint);
      item = {icon,hint,padding,position}; state.reader.nodes.set(el,item);
    }
    if(Array.isArray(candidates)) {
      if(item.picker && (!item.picker.native.isConnected || !item.picker.wrapper.isConnected)){item.picker.cleanup();item.picker=null;}
      if(!item.picker) {
        attachMeterPicker(el,item,candidates,key,form,haForm,dialog,t,combined);
        if(!item.picker && el.shadowRoot && !item.waitForNative) {
          item.waitForNative=new MutationObserver(()=>{
            if(!el.shadowRoot?.querySelector("#selector, ha-selector-entity"))return;
            item.waitForNative.disconnect();item.waitForNative=null;
            if(state.reader?.nodes.get(el)===item)decorateReader(dialog,state,form,step,german);
          });
          item.waitForNative.observe(el.shadowRoot,{childList:true,subtree:true});
        }
      }
      updateMeterPicker(item,candidates,key,state.reader.select?.value,data[key],t);
    }
    const inner = item.picker?.wrapper || el.shadowRoot?.querySelector("#selector");
    const fieldHeight = inner?.getBoundingClientRect().height || Math.max(40, el.getBoundingClientRect().height - item.hint.getBoundingClientRect().height);
    item.icon.style.top = `${fieldHeight/2}px`;
    const entity = data[key];
    const sensor = entity && (dialog.hass?.states?.[entity] || form.hass?.states?.[entity] || haForm.hass?.states?.[entity]);
    const valid = !!entity;
    const quiet = combined && !valid && !step.errors?.[key];
    item.icon.style.display = quiet ? "none" : "";
    item.hint.style.display = quiet ? "none" : "";
    const value = sensor?.state;
    const usable = value != null && String(value).trim() !== "" && Number.isFinite(Number(value)) && (key.endsWith("power_entity") || Number(value) >= 0);
    item.icon.icon = valid && usable ? "mdi:check-circle" : "mdi:alert";
    const color = valid && usable ? "var(--success-color,#43a047)" : "var(--warning-color,#e68a00)";
    item.icon.style.color = color; item.hint.style.color = color;
    const selectedReader=readers.find(reader=>reader.id===state.reader.select?.value);
    const occupied=selectedReader?.occupied?.[key] || (key.endsWith("power_entity") && selectedReader?.occupied?.shared_power_entity);
    let text = valid ? t("Messwert nicht verfügbar", "Reading unavailable") : occupied ? t("Bereits einem aktiven Zähler zugeordnet.","Already assigned to an active meter.") : t("Keine eindeutige automatische Zuordnung möglich.", "No unambiguous automatic match.");
    if (valid && usable) {
      const number = Number(value);
      const unit = sensor.attributes?.unit_of_measurement || readers.find(reader => reader.units?.[entity])?.units[entity] || (key.endsWith("power_entity") ? "W" : "kWh");
      const rendered = Number.isFinite(number) ? new Intl.NumberFormat(german?"de-DE":"en", {minimumFractionDigits: (unit === "kWh" ? 3 : 0), maximumFractionDigits: 6}).format(number) : value;
      text = `${t("Aktueller Messwert:", "Current reading:")} ${rendered} ${unit}`.trim();
    }
    if (item.hint.textContent !== text) item.hint.textContent = text;
    item.icon.setAttribute("aria-label",text);
  }
}

// Status category is semantic, not derived from user-visible language.
export function statusKind(step) {
  const id = step.step_id || "";
  if (id === "meter_exchange_unavailable" || id === "vm_notice") return "blocked";
  if (id.endsWith("_success")) return "success";
  if (id === "database_reset_confirm" || id === "data_management_confirm") return "warning";
  if (id.includes("delete_confirm")) return "destructive";
  if (id.endsWith("reset_confirm") || id === "data_management_confirm") return "warning";
  if (step.errors?.base) return "error";
  if (["about","database_result","period_reset_history","settlement_view","settlement_view_result","automatic_settlement","setup_exchange_predecessor","recorder_entities_plain","recorder_entities_include"].includes(id)) return "info";
  return null;
}
const statusIcons = {
  blocked:["mdi:alert-circle","var(--error-color,#db4437)"],
  error:["mdi:close-circle","var(--error-color,#db4437)"],
  warning:["mdi:alert","var(--warning-color,#e68a00)"],
  info:["mdi:information","var(--info-color,#2196f3)"],
  success:["mdi:check-circle","var(--success-color,#43a047)"],
  destructive:["mdi:delete","var(--error-color,#db4437)"],
};
function decorateStatus(dialog,state,root,step) {
  const kind=statusKind(step);
  if (!kind || state.status?.isConnected) return;
  const host=root.querySelector("step-flow-form,step-flow-menu");
  const content=host?.shadowRoot || host;
  const description=content?.querySelector(".description,ha-markdown,[slot=description],#description");
  if (!description) return;
  const parent=description.parentElement || content.host;
  if (!parent) return;
  // Render our own small SVG rather than relying on a lazy HA icon definition.
  const doc=dialog.ownerDocument, ns="http://www.w3.org/2000/svg";
  const icon=doc.createElementNS(ns,"svg");
  icon.setAttribute("viewBox","0 0 24 24");
  icon.setAttribute("data-vm-status",kind);
  icon.setAttribute("fill","none");icon.setAttribute("stroke","currentColor");
  icon.setAttribute("stroke-width","2");icon.setAttribute("stroke-linecap","round");
  icon.setAttribute("stroke-linejoin","round");
  const paths={blocked:["M12 8v5","M12 16h.01"],error:["m9 9 6 6","m15 9-6 6"],warning:["M12 9v4","M12 16h.01"],info:["M12 11v6","M12 7h.01"],success:["m7 12 3 3 7-7"],destructive:["M5 6h14M9 6V3h6v3M7 6l1 15h8l1-15M10 10v7m4-7v7"]};
  if (kind === "warning") {const path=doc.createElementNS(ns,"path");path.setAttribute("d","M12 3 2 21h20Z");icon.append(path);}
  else if (kind !== "destructive") {const circle=doc.createElementNS(ns,"circle");circle.setAttribute("cx","12");circle.setAttribute("cy","12");circle.setAttribute("r","10");icon.append(circle);}
  for(const d of paths[kind]) {const path=doc.createElementNS(ns,"path");path.setAttribute("d",d);icon.append(path);}
  // Use document flow rather than a stale pixel offset. Multi-line descriptions
  // align at the first line; single-line ones align with their text.
  icon.style.cssText=`flex:0 0 24px;color:${statusIcons[kind][1]};width:24px;height:24px;pointer-events:none;align-self:start;`;
  icon.setAttribute("aria-hidden","true");
  const wrapper=doc.createElement("div");
  wrapper.dataset.vmStatusRow="1";
  wrapper.style.cssText="display:flex;align-items:flex-start;gap:8px;min-width:0;";
  const oldMargin=description.style.margin, oldFlex=description.style.flex, oldMin=description.style.minWidth;
  description.before(wrapper);wrapper.append(icon,description);
  description.style.margin="0";description.style.flex="1 1 auto";description.style.minWidth="0";
  state.status=icon;
  state.statusCleanup=()=>{description.style.margin=oldMargin;description.style.flex=oldFlex;description.style.minWidth=oldMin;if(wrapper.isConnected)wrapper.before(description);wrapper.remove();};

}
const overflowCSS = `
  select, ha-select, ha-combo-box, mwc-select, ha-list-item, mwc-list-item, ha-md-list-item {min-width:0;max-width:100%;}
  select, .mdc-select__selected-text, .selected-text, [part="selected-text"], .mdc-list-item__primary-text, [slot="headline"] {overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0;}
  :host(ha-select), :host(ha-combo-box), :host(mwc-select) {min-width:0;max-width:100%;}
  .mdc-select__selected-text {padding-inline-end:4px;box-sizing:border-box;}
`;
function decorateOverflow(dialog,state) {
  const seen=new Set(), queue=[dialog.shadowRoot];
  state.overflowStyles ||= [];
  while(queue.length && seen.size<120) {
    const root=queue.shift();if(!root || seen.has(root))continue;seen.add(root);
    if(!root.querySelector('style[data-vm-overflow]')) {
      const style=dialog.ownerDocument.createElement('style');style.dataset.vmOverflow='1';style.textContent=overflowCSS;root.append(style);state.overflowStyles.push(style);
    }
    for(const node of root.querySelectorAll('step-flow-form,step-flow-menu,ha-form,ha-selector,ha-selector-select,ha-select,ha-combo-box,mwc-select,ha-list-item,mwc-list-item,ha-md-list-item,md-filled-select,md-outlined-select'))if(node.shadowRoot)queue.push(node.shadowRoot);
  }
}
function decorateHistory(dialog,state,form,step,german) {
  if (step.step_id !== "period_reset_history" || state.historyCleanup) return;
  const field=form?.shadowRoot?.querySelector("ha-form");
  if (!field) return;
  let rows;try {rows=JSON.parse(step.description_placeholders?.vm_history_rows || "[]");} catch {return;}
  if (!Array.isArray(rows) || !rows.length) return;
  const doc=dialog.ownerDocument, locale=german?"de-DE":"en-GB";
  const wrapper=doc.createElement("div");wrapper.style.cssText="overflow-x:auto;max-width:100%;margin:12px 0;";
  const table=doc.createElement("table");table.style.cssText="border-collapse:collapse;width:max-content;min-width:100%;white-space:nowrap;";
  const head=table.createTHead().insertRow();
  for(const name of german?["Datum / Uhrzeit","Zähler","Messrichtung","Zählerstand","Status"]:["Date / time","Meter","Direction","Meter reading","Status"]) {const th=doc.createElement("th");th.textContent=name;th.style.cssText="text-align:start;padding:8px;border-bottom:1px solid var(--divider-color)";head.append(th);}
  const body=table.createTBody();
  for(const row of rows) {
    const date=new Date(row.created_at), reading=Number(row.reading);
    const values=[row.created_at && Number.isFinite(date.getTime())?date.toLocaleString(locale):"–",row.meter||"–",row.direction==="consumption"?(german?"Verbrauch":"Consumption"):row.direction==="feed_in"?(german?"Einspeisung":"Feed-in"):"–",row.reading!=null&&Number.isFinite(reading)?new Intl.NumberFormat(locale,{maximumFractionDigits:6}).format(reading)+" kWh":"–",row.status==="completed"?(german?"Abgeschlossen":"Completed"):row.status==="failed"?(german?"Fehlgeschlagen":"Failed"):(row.status||"–")];
    const tr=body.insertRow();for(const value of values){const td=tr.insertCell();td.textContent=value;td.style.cssText="padding:8px;border-bottom:1px solid var(--divider-color);overflow:visible;text-overflow:unset;";}
  }
  wrapper.append(table);field.before(wrapper);const display=field.style.display;field.style.display="none";
  const host=dialog.shadowRoot.querySelector("ha-dialog"), oldWidth=host?.style.getPropertyValue("--mdc-dialog-max-width");
  host?.style.setProperty("--mdc-dialog-max-width","min(96vw, 1100px)");
  state.historyCleanup=()=>{wrapper.remove();field.style.display=display;if(oldWidth)host?.style.setProperty("--mdc-dialog-max-width",oldWidth);else host?.style.removeProperty("--mdc-dialog-max-width");};
}
function decorate(dialog, state) {
  const root = dialog.shadowRoot;
  const step = dialog._step || root?.querySelector("step-flow-form,step-flow-menu")?.step;
  const params = dialog._params;
  const owned = step?.description_placeholders?.vm_navigation || params?.domain === "verbrauchsmonitor" || step?.handler === "verbrauchsmonitor" || (step?.flow_id && state.ownedFlowId === step.flow_id);
  if (!owned || !step || !root || !["form", "menu", "abort", "create_entry"].includes(step.type)) {
    restoreNative(state);
    return;
  }
  state.ownedFlowId = step.flow_id;
  const host = root.querySelector("ha-dialog");
  if (!host) return;
  const native = host.querySelector('ha-dialog-footer:not([data-vm-footer])');
  const form = root.querySelector("step-flow-form");
  const nativePrimary = native?.querySelector('[slot="primaryAction"],ha-button');
  const german = String(dialog.hass?.locale?.language || dialog.hass?.language || "de").startsWith("en") === false;
  const t = labels[german ? "de" : "en"];
  const createdId = step.step_id === "settlement" && step.description_placeholders?.vm_created_settlement_id;
  if (createdId && state.openPreview && state.openedSettlementId !== createdId) {
    state.openedSettlementId = createdId;
    const url = new URL(`/api/verbrauchsmonitor/settlement/${encodeURIComponent(createdId)}/${german?"de":"en"}?mode=preview`, location.origin);
    const trigger = actionFromKey(dialog.ownerDocument, "open_settlement", german, "primary");
    void state.openPreview(url, t.open_settlement, trigger);
  }
  const policy = navigationPolicy(step, german);
  const flowConfig = params?.flowConfig || form?.flowConfig;
  const wantsPrimary = step.type === "create_entry" || (step.type === "form" && !policy.close && !returnOnly.has(step.step_id) && !(step.step_id === "meter_exchange" && !!step.errors?.base && (!step.data_schema || step.data_schema.length === 0)));
  // Require the native submit and back transport before hiding any control.
  if ((wantsPrimary && !nativePrimary && typeof form?.submit !== "function") ||
      (policy.back && typeof flowConfig?.handleFlowStep !== "function")) {
    if (state.step !== step) { restoreNative(state); state.step=step; }
    decorateReader(dialog,state,form,step,german); decorateOverflow(dialog,state); decorateStatus(dialog,state,root,step); return;
  }
  if (state.step === step && state.custom?.isConnected && state.native === native) { hideMenuBack(root, state); decorateReader(dialog,state,form,step,german); decorateStatus(dialog,state,root,step); decorateHistory(dialog,state,form,step,german); decorateOverflow(dialog,state); return; }
  // HA may replace the step object after validation; retain the explicit reader
  // choice on that same form, not across unrelated wizard steps.
  const sameReaderStep = state.step?.step_id === step.step_id && state.step?.flow_id === step.flow_id;
  const previousReader = sameReaderStep ? state.selectedReaderId : undefined;
  restoreNative(state);
  state.selectedReaderId = previousReader;
  state.step = step;
  const doc = dialog.ownerDocument;
  const footer = doc.createElement("div");
  footer.slot = "footer";
  footer.dataset.vmFooter = "1";
  footer.style.cssText = "display:flex;flex-wrap:wrap;justify-content:flex-end;align-items:center;gap:8px;padding:12px 20px;box-sizing:border-box;width:100%;";
  const error = doc.createElement("span");
  error.setAttribute("role", "alert");
  error.style.cssText = "color:var(--error-color,#c62828);flex:1 0 100%;text-align:right;";
  error.hidden = true;
  footer.append(error);
  const busy = () => state.inFlight || dialog._loading || dialog._formStepLoading || form?._loading || nativePrimary?.loading;
  const add = (token, kind, handler) => {
    const button = actionFromKey(doc, token, german, kind);
    button.addEventListener("click", () => { if (!busy()) handler(button); });
    footer.append(button);
    return button;
  };
  const close = () => dialog.closeDialog?.();
  if (policy.cancel) add("cancel", "cancel", async () => {
    if (!policy.back || typeof flowConfig?.handleFlowStep !== "function") {close();return;}
    state.inFlight=true;
    try {
      const result=await flowConfig.handleFlowStep(dialog.hass,step.flow_id,{vm_navigation:"cancel"});
      if (dialog.isConnected && dialog._step===step) dialog.dispatchEvent(new CustomEvent("flow-update",{detail:{step:result},bubbles:true,composed:true}));
    } catch {error.textContent=t.error;error.hidden=false;}
    finally {state.inFlight=false;}
  });
  if (policy.close) add("close", "close", () => {
    // Native finish may perform HA's device/area completion; don't bypass it.
    if (step.type === "create_entry" && nativePrimary) nativePrimary.click();
    else close();
  });
  if (policy.back) add("back", "back", async () => {
    state.inFlight = true;
    for (const button of footer.querySelectorAll("button")) button.disabled = true;
    error.hidden = true;
    try {
      const draft = form?.shadowRoot?.querySelector("ha-form")?.data || form?._stepData || {};
      const payload = step.type === "menu" ? { next_step_id: "vm_back" } : { vm_navigation: "back", draft };
      const result = await flowConfig.handleFlowStep(dialog.hass, step.flow_id, payload);
      if (dialog.isConnected && dialog._step === step) {
        dialog.dispatchEvent(new CustomEvent("flow-update", { detail: { step: result }, bubbles: true, composed: true }));
      }
    } catch (err) {
      error.textContent = t.error;
      error.hidden = false;
      console.warn("VerbrauchsMonitor: navigation request failed", err);
    } finally {
      state.inFlight = false;
      for (const button of footer.querySelectorAll("button")) button.disabled = false;
    }
  });
  if (wantsPrimary) {
    const token = primaryButtonKey(step);
    const text = t[token];
    const kind = ["database_reset_confirm", "data_management_confirm"].includes(step.step_id) ? "reset" : ["delete", "delete_booking"].includes(token) ? "delete" : "primary";
    add(token, kind, button => {
      if (step.step_id === "settlement_view" && state.openPreview) {
        const draft = form?.shadowRoot?.querySelector("ha-form")?.data || form?._stepData || {};
        let ids=[];try {ids=JSON.parse(step.description_placeholders?.vm_settlement_ids || "[]");} catch {}
        if (ids.includes(String(draft.settlement_id))) {
          const url=new URL(`/api/verbrauchsmonitor/settlement/${encodeURIComponent(draft.settlement_id)}/${german?"de":"en"}?mode=preview`,location.origin);
          void state.openPreview(url,text,button);return;
        }
      }
      // Native fallback for legacy snapshots, missing selection and unsupported HA DOM.
      if (nativePrimary) nativePrimary.click(); else void form.submit();
    });
  }
  if (step.step_id === "vm_notice") {
    const reason = step.description_placeholders?.reason;
    const scope = params?.flowConfig?.flowType === "options_flow" ? "options" : "config";
    const description = reason && dialog.hass?.localize?.(`component.verbrauchsmonitor.${scope}.abort.${reason}`);
    if (description && description !== reason) {
      const notice = doc.createElement("div");
      notice.setAttribute("role", "alert");
      notice.textContent = description;
      notice.style.cssText = "padding:8px 20px;color:var(--error-color,#c62828);";
      host.append(notice);
      state.notice = notice;
    }
  }
  state.native = native;
  state.nativeDisplay = native?.style.display || "";
  if (native) native.style.display = "none";
  state.custom = footer;
  host.append(footer);
  // Legacy native menu routes remain available if the adapter cannot attach.
  // With the footer active, show each navigation control just once.
  hideMenuBack(root, state);
  decorateReader(dialog,state,form,step,german);
  decorateStatus(dialog,state,root,step);
  decorateHistory(dialog,state,form,step,german);
  decorateOverflow(dialog,state);
}

function hideMenuBack(root, state) {
  const menuRoot = root.querySelector("step-flow-menu")?.shadowRoot;
  if (menuRoot && state.menuRoot !== menuRoot) {
    state.menuObserver?.disconnect();
    state.menuRoot = menuRoot;
    state.menuObserver = new MutationObserver(() => hideMenuBack(root, state));
    state.menuObserver.observe(menuRoot, {childList:true, subtree:true});
  }
  const items = Array.from(menuRoot?.querySelectorAll("ha-list-item, mwc-list-item, ha-md-list-item, ha-button, button") || []);
  const options = state.step?.menu_options || [];
  for (const [index, item] of items.entries()) {
    const route = String(item.step || item.value || item.getAttribute("value") || "");
    const text = item.textContent.trim();
    const isBack = route.endsWith("_back") || /^(Zurück|Back)$/i.test(text) || (items.length === options.length && String(options[index]).endsWith("_back"));
    if (isBack && !state.menuItems.some(([node]) => node === item)) {
      state.menuItems.push([item, item.style.display]);
      item.style.display = "none";
    }
  }
}

export function watchFlowDialog(dialog, openPreview) {
  if (dialog.localName !== "dialog-data-entry-flow" || states.has(dialog) || !dialog.shadowRoot) return;
  const state = { menuItems: [], scheduled: false, inFlight: false, openPreview };
  const lifecycle = new AbortController();
  states.set(dialog, state);
  const schedule = () => {
    if (state.scheduled) return;
    state.scheduled = true;
    requestAnimationFrame(() => { state.scheduled = false; if (dialog.isConnected && !lifecycle.signal.aborted) { observeStep(); decorate(dialog, state); } });
  };
  const observer = new MutationObserver(schedule);
  observer.observe(dialog.shadowRoot, { childList: true, subtree: true });
  // Lit renders the step and ha-form in independent shadow roots. Observing
  // the dialog alone misses late-rendered reader fields and replacement forms.
  const nested = new MutationObserver(schedule);
  let roots = [];
  const observeStep = () => {
    const form = dialog.shadowRoot?.querySelector("step-flow-form,step-flow-menu");
    const formRoot = form?.shadowRoot;
    const fieldsRoot = formRoot?.querySelector("ha-form")?.shadowRoot;
    const next = [formRoot, fieldsRoot].filter(Boolean);
    if(next.length===roots.length && next.every((root,i)=>root===roots[i])) return;
    nested.disconnect(); roots=next;
    for(const root of roots) nested.observe(root,{childList:true,subtree:true});
    if(form?.updateComplete) void form.updateComplete.then(schedule);
  };
  const stepObserver = new MutationObserver(()=>{observeStep();schedule();});
  stepObserver.observe(dialog.shadowRoot,{childList:true,subtree:true});
  observeStep();
  dialog.addEventListener("flow-update",()=>requestAnimationFrame(observeStep),{signal:lifecycle.signal});
  dialog.addEventListener("keydown", event => {
    if (event.key !== "Escape" || event.repeat || !state.custom?.isConnected) return;
    if (event.composedPath().some(node => node?.matches?.('[aria-expanded="true"],ha-select[open],mwc-select[open],[role="listbox"],ha-combo-box[opened]'))) return;
    const action = state.custom.querySelector('[data-vm-action="cancel"],[data-vm-action="close"],[data-vm-action="back"]');
    if (!action) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    if (!state.inFlight && !action.disabled) action.click();
  }, {capture:true, signal:lifecycle.signal});
  dialog.addEventListener("flow-update", schedule, {signal:lifecycle.signal});
  dialog.addEventListener("dialog-closed", () => { observer.disconnect(); nested.disconnect(); stepObserver.disconnect(); lifecycle.abort(); state.ownedFlowId = undefined; restoreNative(state); states.delete(dialog); }, {once:true});
  schedule();
}

/** Attach only to an owned configuration flow opened by an administrator. */
export function installFlowDiscovery(openPreview, win = window) {
  const doc = win.document;
  let timer;
  const onShow = event => {
    if (event.detail?.dialogTag !== "dialog-data-entry-flow") return;
    const ha = doc.querySelector("home-assistant");
    if (!ha?.hass?.user?.is_admin) return;
    const params = event.detail.dialogParams || {};
    if (params.domain && params.domain !== "verbrauchsmonitor") return;
    const initialRoots = [params.dialogParentElement?.getRootNode(), ...event.composedPath().map(node=>node?.shadowRoot), ha.shadowRoot, doc].filter(Boolean);
    const deadline = win.performance.now() + 10000;
    win.clearTimeout(timer);
    function attach() {
      const visited = new Set(), queue = [...initialRoots];
      let found = false;
      while (queue.length && visited.size < 300) {
        const root = queue.shift();
        if (!root?.querySelectorAll || visited.has(root)) continue;
        visited.add(root);
        for (const dialog of root.querySelectorAll("dialog-data-entry-flow")) {
          const step = dialog._step || dialog.shadowRoot?.querySelector("step-flow-form,step-flow-menu")?.step;
          const owned = step?.description_placeholders?.vm_navigation || dialog._params?.domain === "verbrauchsmonitor" || step?.handler === "verbrauchsmonitor";
          if (dialog.shadowRoot && owned && dialog.isConnected) {
            watchFlowDialog(dialog, openPreview);
            found = true;
          }
        }
        for (const node of root.querySelectorAll("*")) if (node.shadowRoot) queue.push(node.shadowRoot);
      }
      if (!found && win.performance.now() < deadline) timer = win.setTimeout(attach, 80);
    }
    timer = win.setTimeout(attach, 0);
  };
  win.addEventListener("show-dialog", onShow, {capture:true});
  return () => { win.clearTimeout(timer); win.removeEventListener("show-dialog", onShow, {capture:true}); };
}
