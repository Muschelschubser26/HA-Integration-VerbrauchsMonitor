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
    "save_changes": "Änderungen speichern",
    "purge_contract": "Endgültig löschen",
    "cancel_statement": "Stornieren",
    "reopen_statement": "Wieder öffnen",
    "skip_meter": "Zähler überspringen",
    "archive": "Archivieren"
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
    "save_changes": "Save changes",
    "purge_contract": "Delete permanently",
    "cancel_statement": "Cancel statement",
    "reopen_statement": "Reopen",
    "skip_meter": "Skip meter",
    "archive": "Archive"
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
  "contract_delete_confirm": "archive",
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
  "settlement_readings": "finish",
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
  "booking_select_delete": "next",
  "meter_assignment_boundary": "finish",
  "meter_assignment_success": "ok",
  "contract_delete_mode": "next",
  "contract_purge_confirm": "purge_contract",
  "meter_reading_select": "next",
  "meter_reading_value": "finish",
  "meter_reading_list": "ok",
  "meter_reading_saved": "ok",
  "meter_reading_target": "next",
  "meter_reading_correct": "finish",
  "meter_reading_delete": "delete",
  "automatic_reading_select": "next",
  "automatic_reading_target": "next",
  "automatic_reading_correct": "finish",
  "automatic_reading_delete": "delete",
  "automatic_reading_list": "ok",
  "automatic_reading_saved": "ok",
  "automatic_reading_date": "next",
  "meter_assignment_select": "next",
  "meter_assignment_target": "next",
  "meter_assignment_correction": "finish",
  "settlement_cancel": "cancel_statement",
  "settlement_reopen": "reopen_statement",
  "settlement_split": "next",
  "settlement_split_readings": "next",
  "settlement_split_confirm": "finish",
  "settlement_batch": "next",
  "settlement_batch_readings": "next",
  "settlement_batch_confirm": "finish",
  "setup_meter_manual": "next",
  "topology_exchange": "next",
  "topology_exchange_readings": "next",
  "topology_exchange_confirm": "exchange",
  "source_switch": "next",
  "source_switch_mode": "next",
  "source_switch_boundary": "next",
  "source_switch_confirm": "save",
  "source_switch_success": "ok",
  "contract_archive_success": "ok",
  "booking_allocation_select": "next",
  "booking_allocation_share": "next",
  "booking_allocation_confirm": "finish",
  "logical_topology": "next",
  "logical_topology_readings": "next",
  "logical_topology_confirm": "finish",
  "logical_topology_success": "ok",
  "historical_repair": "next",
  "historical_repair_boundary": "next",
  "historical_repair_register": "next",
  "historical_repair_coordinated": "next",
  "historical_repair_evidence": "next",
  "historical_repair_confirm": "finish",
  "booking_batch_select": "next",
  "booking_batch_evidence": "next",
  "booking_batch_confirm": "finish",
  "settlement_epoch": "next",
  "settlement_epoch_event": "next",
  "settlement_epoch_confirm": "finish",
  "meter_epoch_select": "next",
  "meter_epoch_mode": "next",
  "meter_epoch_window": "next",
  "meter_epoch_event": "next",
  "meter_epoch_observation": "next",
  "meter_epoch_confirm": "finish",
  "meter_epoch_saved": "ok",
  "logical_topology_successors": "next",
  "historical_statement_select": "next",
  "historical_statement_edit": "finish",
  "historical_statement_delete": "delete",
  "historical_statement_modify": "finish",
  "contract_tariff_period": "next",
  "contract_tariff_segments": "next",
  "contract_tariff_fields": "next",
  "contract_tariff_values": "next",
  "contract_tariff_confirm": "finish"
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
  if (["meter_delete_success", "contract_delete_success", "contract_archive_success", "data_reset_success", "database_backup_success", "database_backup_delete_success", "database_backup_empty", "meter_assignment_success", "source_switch_success"].includes(step.step_id)) return { back: false, cancel: false, close: false, primary: t.ok };
  if (["logical_topology_success", "setup_exchange_success", "contract_save_success", "meter_exchange_success", "reading_correction_success", "meter_reading_saved", "automatic_reading_saved"].includes(step.step_id)) return { back: false, cancel: false, close: false, primary: t[primaryButtonKey(step)] };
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
  state.purgeCleanup?.(); state.purgeCleanup=undefined; state.purgeRefresh=undefined;
  state.settlementSelectionCleanup?.(); state.settlementSelectionCleanup=undefined; state.settlementSelectionRefresh=undefined;
  state.formGuardCleanup?.(); state.formGuardCleanup=undefined; state.formGuardRefresh=undefined;
  state.dateCleanup?.(); state.dateCleanup=undefined;
  state.reader?.cleanup(); state.reader = undefined;
  state.historyCleanup?.(); state.historyCleanup=undefined;
  state.periodPreview?.cleanup();state.periodPreview=undefined;
  state.formSpacing?.cleanup();state.formSpacing=undefined;
  state.databaseFeedbackCleanup?.(); state.databaseFeedbackCleanup=undefined;
  state.meterActions?.cleanup(); state.meterActions=undefined;
  state.custom?.remove();
  state.notice?.remove();
  state.status?.remove(); state.status = undefined;
  state.statusCleanup?.(); state.statusCleanup=undefined;
  for (const style of state.overflowStyles || []) style.remove();
  state.overflowStyles=[];
  if (state.native) state.native.style.display = state.nativeDisplay;
  state.custom = state.notice = state.native = undefined;
  state.step = undefined; state.selectedReaderId=undefined;
}

const readerFields = ["consumption_entity", "consumption_power_entity", "feed_in_entity", "feed_in_power_entity"];
export function readerSelection(readers, editing, data) {
  const matching = readers.filter(reader => readerFields.some(key => data?.[key] && reader.fields[key] === data[key]));
  if (editing) return matching.length === 1 ? matching[0].id : "";
  return "";
}
// Initial choice determines checkbox polarity, not the saved source.
export function isManualAcquisition(data, fields, direction) {
  const auto = direction + "_auto", manual = direction + "_manual";
  if (fields.has(auto)) return !data[auto];
  return fields.has(manual) && !!data[manual];
}
export function readerDraft(data, reader, available) {
  const next = {...data};
  if (available.has("name") && !String(next.name || "").trim()) next.name = reader.name || "";
  for (const key of [...readerFields, "meter_number"]) {
    const direction = key.startsWith("consumption_") ? "consumption" : key.startsWith("feed_in_") ? "feed_in" : null;
    if (available.has(key) && (!direction || !isManualAcquisition(next, available, direction))) next[key] = reader.fields[key] || "";
  }
  const directions = ["consumption", "feed_in"].filter(direction => available.has(direction + "_entity"));
  if (directions.length === 1 && reader.fields.shared_power_entity) {
    const role = directions[0] + "_power_entity";
    if (!isManualAcquisition(next, available, directions[0]) && available.has(role) && !next[role] && next[directions[0] + "_entity"]) next[role] = reader.fields.shared_power_entity;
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
// Calendar preview describes the date-defined interval only. The backend
// calculates its inclusive month count and remains the schedule authority.
function periodPreviewFields(step) {
  const names = new Set((step.data_schema || []).map(field => field.name));
  if (names.has("billing_period_months") && names.has("contract_end")) return {duration:"billing_period_months", end:"contract_end", start:"billing_period_start", fallback:"contract_start"};
  if (names.has("period_end") && (names.has("period_start") || step.description_placeholders?.vm_billing_preview_start)) return {end:"period_end",start:"period_start",fixedStart:step.description_placeholders?.vm_billing_preview_start};
  return null;
}
function nativePeriodField(root,key) {
  if (!key) return null;
  return deepElements(root, el => (el.schema?.name || el.name)===key && /^(ha-form-|ha-selector$|ha-selector-)/.test(el.localName)).at(0);
}
const isoDate = value => typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value);
function periodPreviewDates(step, fields, form, haForm) {
  const defaults=Object.fromEntries((step.data_schema||[]).filter(f=>f.default!==undefined).map(f=>[f.name,f.default]));
  const draft=haForm.data && Object.keys(haForm.data).length ? haForm.data : (form._stepData && Object.keys(form._stepData).length ? form._stepData : defaults);
  const start=draft[fields.start] || (fields.fallback && draft[fields.fallback]) || fields.fixedStart;
  const end=draft[fields.end];
  return isoDate(start) && isoDate(end) ? {start,end} : null;
}
// Keep HA's native date/time pickers and show the actual time only on request
// (historical observations require users to activate it). Backend validates independently.
function decorateReadingTime(form,step) {
  if(step?.step_id!=="meter_reading_value")return;
  const haForm=form?.shadowRoot?.querySelector("ha-form");
  if(!haForm?.shadowRoot)return;
  const defaults=Object.fromEntries((step.data_schema||[]).map(f=>[f.name,f.default]));
  const draft={...defaults,...haForm.data};
  const field=nativePeriodField(haForm.shadowRoot,"reading_time");
  if(!field)return;
  const show=!!draft.specify_time;
  const display=show?"":"none";
  if(field.style.display!==display)field.style.display=display;
}
function decorateBillingPeriod(dialog,state,form,step,german) {
  const fields=periodPreviewFields(step);
  const haForm=form?.shadowRoot?.querySelector("ha-form");
  if (!fields || !haForm?.shadowRoot) return;
  if (state.periodPreview?.form!==haForm) {
    state.periodPreview?.cleanup();
    const doc=dialog.ownerDocument;
    const view=doc.createElement("div");view.dataset.vmBillingPeriodPreview="1";
    view.style.cssText="box-sizing:border-box;min-width:0;width:100%;min-height:56px;display:flex;flex-direction:column;justify-content:center;gap:3px;padding:8px 16px;background:var(--secondary-background-color);border-radius:4px 4px 0 0;border-bottom:1px solid var(--divider-color);";
    const label=doc.createElement("span");label.style.cssText="font-size:12px;color:var(--secondary-text-color);overflow-wrap:anywhere;";
    label.textContent=german?"Abrechnungszeitraum - verbleibende Monate":"Billing period - remaining months";
    const value=doc.createElement("output");value.setAttribute("role","status");value.setAttribute("aria-live","polite");value.setAttribute("aria-label",label.textContent);value.textContent="–";
    view.append(label,value);
    let target, display, pair, serial=0, disposed=false, scheduled=false;
    const remove=()=>{view.remove();if(target&&display!==undefined)target.style.display=display;target=undefined;display=undefined;};
    const refresh=()=>{
      if(disposed)return;
      const dates=periodPreviewDates(step,fields,form,haForm);
      const anchor=nativePeriodField(haForm.shadowRoot,fields.duration||fields.end);
      if(!dates||!anchor){if(pair!==undefined){pair=undefined;serial++;}remove();return;}
      if(target!==anchor || !view.isConnected){
        remove();target=anchor;
        if(fields.duration){display=anchor.style.display;anchor.before(view);anchor.style.display="none";}
        else anchor.after(view);
      }
      const nextPair=`${dates.start}/${dates.end}`;
      if(pair===nextPair)return;
      pair=nextPair;const request=++serial;
      if(value.textContent!=="–")value.textContent="–";
      // Call only for changed user-entered dates. Late replies cannot overwrite
      // a newer preview, and no integration data is written by this request.
      void Promise.resolve().then(()=>dialog.hass?.callApi?.("POST","verbrauchsmonitor/billing-period/remaining",dates)).then(result=>{
        if(!disposed&&request===serial&&Number.isInteger(result?.months)&&result.months>0)value.textContent=String(result.months);
      }).catch(()=>{});
    };
    const changed=()=>{if(scheduled||disposed)return;scheduled=true;requestAnimationFrame(()=>{scheduled=false;refresh();});};
    for(const event of ["value-changed","input","change"])haForm.addEventListener(event,changed);
    state.periodPreview={form:haForm,refresh,cleanup:()=>{disposed=true;serial++;for(const event of ["value-changed","input","change"])haForm.removeEventListener(event,changed);remove();}};
  }
  state.periodPreview.refresh();
}

// The approved dialog spacing is applied to actual rendered field rows,
// not to selector internals. Preserve normal native input and touch heights.
export const FORM_SPACING = Object.freeze({ within:16, between:30 });
const formGroups = Object.freeze({
  reset_data:[["contracts","meters","forecasts","periods"]],
  historical_statement_edit:[["contract_id","period_start","period_end"],["invoice_date","invoice_number","meter_number"],["opening","closing","energy"],["rate","base","vat","net","gross"],["advances","other","balance"],["notes"]],
  historical_statement_modify:[["contract_id","period_start","period_end"],["invoice_date","invoice_number","meter_number"],["opening","closing","energy"],["rate","base","vat","net","gross"],["advances","other","balance"],["notes"]],
  forecast:[["enabled_forecasts"],["outdoor_temperature_entity","outdoor_illuminance_entity","outdoor_wind_direction_entity","daily_precipitation_entity","outdoor_humidity_entity"]],
  forecast_single:[["enabled_forecasts"],["outdoor_temperature_entity","outdoor_illuminance_entity","outdoor_wind_direction_entity","daily_precipitation_entity","outdoor_humidity_entity"]],
});

function fieldGroup(step,field,node) {
  const name=field.name;
  const explicit=formGroups[step.step_id]?.findIndex(group=>group.includes(name));
  if(explicit>=0)return "group:"+explicit;
  // Do not change the already approved price-input/VAT-checkbox pairing.
  if((step.data_schema||[]).some(f=>f.name?.endsWith("_includes_vat")))return "price";
  const checkbox=field.type==="boolean" || !!field.selector?.boolean ||
    node.localName==="ha-form-boolean" || node.localName==="ha-selector-boolean";
  if(checkbox && /^(notify_|notification_)/.test(name))return "notifications";
  if(checkbox && /^(consumption_|feed_in_)/.test(name))return name.startsWith("consumption_")?"consumption":"feed_in";
  return checkbox?"checkbox":"input";
}

const fieldVisible=el=>!!el && !el.hidden && el.style?.display!=="none" &&
  (typeof getComputedStyle!=="function" || getComputedStyle(el).display!=="none");

function decorateFormSpacing(state,form,step) {
  decorateReadingTime(form,step);
  const haForm=form?.shadowRoot?.querySelector("ha-form");
  if(!haForm?.shadowRoot){state.formSpacing?.cleanup();state.formSpacing=undefined;return;}
  const schema=Array.isArray(step.data_schema) && step.data_schema.length?step.data_schema:
    (formGroups[step.step_id]||[]).flat().map(name=>({name}));
  const fields=schema.filter(f=>f.name).map(field=>({field,node:nativePeriodField(haForm.shadowRoot,field.name)})).filter(item=>item.node);
  const compact=[ "contract_wizard_identity", "contract_wizard_prices" ].includes(step.step_id);
  const within=compact?5:FORM_SPACING.within, between=compact?9:FORM_SPACING.between;
  const related=compact || !!formGroups[step.step_id] || fields.some(({field,node})=>fieldGroup(step,field,node)!=="input");
  if(!related || (!compact && schema.some(f=>f.name?.endsWith("_includes_vat")))){
    state.formSpacing?.cleanup();state.formSpacing=undefined;return;
  }
  // A date-preview row is itself the visible replacement/extension of the
  // native date row. It participates in gap calculation without adding a field.
  const preview=haForm.shadowRoot.querySelector?.("[data-vm-billing-period-preview]");
  if(fields.length<2){state.formSpacing?.cleanup();state.formSpacing=undefined;return;}
  const previous=state.formSpacing;
  const nodes=fields.map(f=>f.node);
  const parents=nodes.map(node=>node.parentElement);
  const visibility=nodes.map(node=>{
    const ancestors=[];
    for(let p=node.parentElement;p;p=p.parentElement)ancestors.push(!!p.hidden);
    return [fieldVisible(node),...ancestors];
  });
  const signature=JSON.stringify([step.step_id, visibility, schema.map(f=>f.name)]);
  if(previous?.form===haForm && previous.signature===signature &&
      previous.preview===preview && previous.nodes.length===nodes.length &&
      previous.nodes.every((node,i)=>node===nodes[i]&&node.isConnected&&previous.parents[i]===parents[i]))return;
  previous?.cleanup();state.formSpacing=undefined;
  const changes=[];
  const set=(el,key,value)=>{
    if(!el?.style)return;
    changes.push([el,key,el.style.getPropertyValue(key),el.style.getPropertyPriority(key)]);
    el.style.setProperty(key,value,"important");
  };
  // Find the actual shared layout, including native wrappers and direct
  // shadow-root children. Auxiliary description/error rows must not disable
  // the compact layout as they did in the previous reset-only decorator.
  let parent=nodes[0].parentElement;
  while(parent && !nodes.every(node=>parent.contains(node)))parent=parent.parentElement;
  const container=parent || haForm.shadowRoot;
  const layout=parent || haForm;
  const rows=new Map();
  for(const item of fields){
    let row=item.node;
    while(row.parentElement && row.parentElement!==container)row=row.parentElement;
    if(!rows.has(row))rows.set(row,[]);
    rows.get(row).push(item);
  }
  // Separate nested native sections or grids can share a wrapper. Never
  // flatten those sections, or move the native widgets. Style the outer rows.
  if(rows.size<2)return;
  const ordered=[...rows.entries()].sort((a,b)=>{
    const children=[...container.children];
    return children.indexOf(a[0])-children.indexOf(b[0]);
  });
  const children=[...container.children];
  if(ordered.some(([row])=>!children.includes(row)))return;
  const computed=typeof getComputedStyle==="function"?getComputedStyle(layout):null;
  // Only style the actual native row layout; host display does not control
  // its shadow-root grid. Never turn HA's host or an unknown wrapper into
  // flex merely because a select menu opens.
  if(parent) set(layout,"row-gap",within+"px");
  if(computed && ["grid","inline-grid","flex","inline-flex"].includes(computed.display)){
    if(!parent)set(layout,"row-gap",within+"px");
    set(layout,"align-content","start");
    if(computed.display.includes("grid"))set(layout,"grid-auto-rows","max-content");
  }
  let previousGroup=null;
  for(const [row,members] of ordered){
    const visibleMembers=members.filter(({node})=>fieldVisible(node));
    // Hidden fields leave no empty wrapper. A visible date preview is part
    // of that wrapper, so never hide it when replacing the duration input.
    const previewInRow=preview && (row===preview || row.contains?.(preview));
    if(!visibleMembers.length && row!==members[0].node && !previewInRow &&
        row.contains(members[0].node))set(row,"display","none");
    const visible=fieldVisible(row) && (visibleMembers.length>0 || previewInRow);
    const group=fieldGroup(step,members[0].field,members[0].node);
    for(const {node} of members)if(node!==row)set(node,"margin-block","0px");
    set(row,"margin-block","0px");
    set(row,"min-width","0");
    if(computed?.display?.includes("flex") && computed.flexDirection==="column")
      set(row,"flex","0 0 auto");
    if(visible && previousGroup!==null && group!==previousGroup)
      set(row,"margin-block-start",(between-within)+"px");
    if(visible)previousGroup=group;
  }
  if(preview && !ordered.some(([row])=>row.contains?.(preview)))set(preview,"margin-block","0px");
  state.formSpacing={form:haForm,nodes,parents,signature,preview,cleanup:()=>{
    for(const [el,key,value,priority] of changes.reverse()){
      if(value)el.style.setProperty(key,value,priority);else el.style.removeProperty(key);
    }
  }};
}

/** Grouped action picker scoped to the meter form. Native HA remains the
 * submission/validation authority. Fall back to the ungrouped native selector
 * if the expected single-field form is not available. */
export function decorateMeterActions(dialog, state, form, step, german) {
  if (step?.step_id !== "meters" || !form?.shadowRoot || state.step !== step) return;
  const haForm=form.shadowRoot.querySelector("ha-form");
  if (!haForm || !haForm.shadowRoot || !Array.isArray(step.data_schema) ||
      step.data_schema.length!==1 || step.data_schema[0].name!=="action") return;
  const raw=step.description_placeholders?.vm_meter_action_groups;
  let groups;
  try {groups=JSON.parse(raw);} catch {return;}
  if (!Array.isArray(groups) || groups.length!==4 || groups.some(g=>!Array.isArray(g.options)||!g.options.length)) return;
  const options=groups.flatMap(g=>g.options);
  if (options.some(o=>typeof o.value!=="string"||typeof o.label!=="string") || new Set(options.map(o=>o.value)).size!==options.length) return;
  const schema=step.data_schema[0]?.selector?.select?.options;
  if (!Array.isArray(schema) || schema.length!==options.length || schema.some((o,i)=>(typeof o==="string"?o:o.value)!==options[i].value)) return;
  if (state.meterActions?.form===haForm && state.meterActions.wrapper.isConnected) {state.meterActions.refresh();return;}
  state.meterActions?.cleanup();
  const doc=dialog.ownerDocument;
  const wrapper=doc.createElement("div");wrapper.dataset.vmMeterActionGroups="1";
  wrapper.style.cssText="position:relative;margin:16px 0;color:var(--primary-text-color);font:inherit;";
  const trigger=doc.createElement("button");trigger.type="button";
  trigger.style.cssText="display:flex;flex-direction:column;gap:4px;width:100%;text-align:left;position:relative;padding:12px 40px 12px 16px;border:0;border-bottom:1px solid var(--primary-text-color);border-radius:4px 4px 0 0;background:var(--secondary-background-color);color:var(--primary-text-color);font:inherit;cursor:pointer;";
  const label=doc.createElement("span");label.style.cssText="font-size:12px;color:var(--secondary-text-color);";label.textContent=german?"Aktion: *":"Action: *";
  const current=doc.createElement("span");const arrow=doc.createElement("span");arrow.textContent="▾";arrow.style.cssText="position:absolute;right:16px;top:50%;transform:translateY(-50%);";arrow.setAttribute("aria-hidden","true");
  trigger.append(label,current,arrow);trigger.setAttribute("aria-expanded","false");
  const panel=doc.createElement("div");panel.hidden=true;panel.style.cssText="max-height:min(55vh,480px);overflow-y:auto;scrollbar-gutter:stable;scrollbar-width:thin;padding:4px;border:1px solid var(--divider-color);border-radius:8px;box-shadow:0 3px 8px #0002;background:var(--card-background-color);";
  const items=[];
  const selected=()=>haForm.data?.action || form._stepData?.action || step.data_schema[0].default || options[0].value;
  const refresh=()=>{
    const value=selected();current.textContent=options.find(o=>o.value===value)?.label||options[0].label;
    for (const [button,id] of items) {const active=id===value;button.setAttribute("aria-pressed",String(active));button.style.background=active?"var(--secondary-background-color)":"transparent";button.style.color=active?"var(--primary-color)":"var(--primary-text-color)";}
  };
  const more=doc.createElement("div");more.textContent=german?"Weitere Einträge ⌄":"More entries ⌄";more.style.cssText="text-align:center;font-size:12px;color:var(--secondary-text-color);padding:4px;pointer-events:none;";more.hidden=true;
  const scrollHint=()=>{more.hidden=panel.hidden || panel.scrollHeight-panel.clientHeight-panel.scrollTop<=2;};
  panel.addEventListener("scroll",scrollHint,{passive:true});
  const resizeObserver=typeof ResizeObserver==="function"?new ResizeObserver(scrollHint):null;resizeObserver?.observe(panel);
  const open=value=>{panel.hidden=!value;trigger.setAttribute("aria-expanded",String(value));if(value)items.find(([b,id])=>id===selected())?.[0].focus();scrollHint();};
  const select=value=>{
    const next={...(haForm.data||form._stepData||{}),action:value};
    form._stepData=next;haForm.data=next;
    haForm.dispatchEvent(new CustomEvent("value-changed",{detail:{value:next},bubbles:true,composed:true}));
    refresh();open(false);trigger.focus();
  };
  groups.forEach((group,i)=>{
    if(i){const line=doc.createElement("hr");line.style.cssText="border:0;border-top:1px solid var(--divider-color);margin:4px 8px;";panel.append(line);}
    if(group.label){const heading=doc.createElement("div");heading.textContent=group.label;heading.style.cssText="padding:8px 12px 4px;font-size:12px;color:var(--secondary-text-color);";panel.append(heading);}
    for(const option of group.options){const b=doc.createElement("button");b.type="button";b.textContent=option.label;b.style.cssText="display:block;width:100%;border:0;border-radius:4px;padding:12px;text-align:left;white-space:normal;font:inherit;cursor:pointer;";b.addEventListener("click",()=>select(option.value));items.push([b,option.value]);panel.append(b);}
  });
  trigger.addEventListener("click",()=>open(panel.hidden));
  wrapper.addEventListener("keydown",e=>{
    if(e.key==="Escape"&&!panel.hidden){e.preventDefault();e.stopPropagation();open(false);trigger.focus();}
    if(!panel.hidden&&["ArrowDown","ArrowUp","Home","End"].includes(e.key)){
      const idx=items.findIndex(([b])=>b===e.composedPath()[0]);
      const next=e.key==="Home"?0:e.key==="End"?items.length-1:(Math.max(0,idx)+(e.key==="ArrowDown"?1:-1)+items.length)%items.length;
      e.preventDefault();items[next][0].focus();
    }
  });
  const onChange=()=>refresh();haForm.addEventListener("value-changed",onChange);
  wrapper.append(trigger,panel,more);haForm.before(wrapper);const display=haForm.style.display;haForm.style.display="none";
  state.meterActions={form:haForm,wrapper,refresh,cleanup:()=>{resizeObserver?.disconnect();panel.removeEventListener("scroll",scrollHint);haForm.removeEventListener("value-changed",onChange);haForm.style.display=display;wrapper.remove();}};
  refresh();
}

function decorateReader(dialog, state, form, step, german) {
  if (!dialog.isConnected || state.step !== step) return;
  const raw = step.description_placeholders?.vm_readers;
  const fieldNames = new Set((step.data_schema || []).map(field => field.name));
  const combined = step.description_placeholders?.vm_combined_meter === "1" ||
    (["setup_meter", "setup_meter_manual"].includes(step.step_id) && fieldNames.has("consumption_entity") && fieldNames.has("feed_in_entity"));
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
    state.reader = {form:haForm, select, group, nodes, cleanup:()=>{
      observer.disconnect(); haForm.removeEventListener("value-changed",eventUpdate); group.remove();
      for (const [el, item] of nodes) {item.waitForNative?.disconnect();item.picker?.cleanup();item.icon.remove();item.hint.remove();el.style.paddingInlineStart=item.padding;el.style.position=item.position;el.style.display=item.display || "";}
    }};

  }
  const data = haForm.data || form._stepData || {};
  const hasAutomatic = ["consumption", "feed_in"].some(d => fieldNames.has(d + "_entity") && !isManualAcquisition(data, fieldNames, d));
  state.reader.group.style.display = hasAutomatic ? "grid" : "none";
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
    const direction = key.startsWith("consumption_") ? "consumption" : "feed_in";
    if (item.display === undefined) item.display = el.style.display;
    const manual = isManualAcquisition(data, fieldNames, direction);
    el.style.display = manual ? "none" : item.display;
    if (manual) continue;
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
  if (id === "contract_delete_confirm") return "info";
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
  const feedbackKind = step.step_id === "database" ? step.description_placeholders?.vm_feedback_kind : null;
  if (["success", "error"].includes(feedbackKind) && !state.databaseFeedbackCleanup) {
    const host=root.querySelector("step-flow-menu");
    const target=deepElements(host?.shadowRoot, el=>el.localName==="strong" && el.textContent.trim()===String(step.description_placeholders?.feedback||"").replaceAll("**", "")).at(-1);
    if (target) {
      const paragraph=target.parentElement;
      const old=paragraph.style.cssText;
      paragraph.style.cssText+=`;padding:10px 12px;border:1px solid ${statusIcons[feedbackKind][1]};border-radius:6px;color:${statusIcons[feedbackKind][1]};`;
      paragraph.setAttribute("role","status");
      const icon=dialog.ownerDocument.createElement("span");icon.textContent=feedbackKind==="success"?"✓ ":"! ";icon.setAttribute("aria-hidden","true");paragraph.prepend(icon);
      state.databaseFeedbackCleanup=()=>{icon.remove();paragraph.style.cssText=old;paragraph.removeAttribute("role");};
    }
  }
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
  [role="listbox"], .mdc-menu-surface, .dropdown-content {scrollbar-width:thin;scrollbar-gutter:stable;}
`;
const nativeFormSpacingCSS = `
  :host(ha-form) :is(.form,.fields,.form-content) {row-gap:${FORM_SPACING.within}px;}
  :host(ha-form) :is(ha-form-boolean,ha-form-string,ha-form-integer,ha-form-float,ha-form-select,ha-selector) {margin-block:0;}
  :host(ha-form) :is(.form,.fields,.form-content) > .field {margin-block:0;}
`;
function decorateOverflow(dialog,state) {
  const seen=new Set(), queue=[dialog.shadowRoot];
  state.overflowStyles ||= [];
  while(queue.length && seen.size<120) {
    const root=queue.shift();if(!root || seen.has(root))continue;seen.add(root);
    if(!root.querySelector('style[data-vm-overflow]')) {
      const style=dialog.ownerDocument.createElement('style');style.dataset.vmOverflow='1';style.textContent=overflowCSS+(root.host?.localName==="ha-form"?nativeFormSpacingCSS:"");root.append(style);state.overflowStyles.push(style);
    }
    for(const node of root.querySelectorAll('step-flow-form,step-flow-menu,ha-form,ha-selector,ha-selector-select,ha-select,ha-combo-box,mwc-select,ha-list-item,mwc-list-item,ha-md-list-item,md-filled-select,md-outlined-select'))if(node.shadowRoot)queue.push(node.shadowRoot);
  }
}
// Keep the width override local to this one read-only flow step. Current HA
// uses dialog size tokens; older releases use the MDC min/max width tokens.
function resizeHistoryDialog(host) {
  const width = "min(96vw, var(--safe-width, 100vw), 1100px)";
  const properties = ["--ha-dialog-width-md", "--ha-dialog-width-lg", "--mdc-dialog-min-width", "--mdc-dialog-max-width"];
  const previous = properties.map(key => [key, host.style.getPropertyValue(key), host.style.getPropertyPriority(key)]);
  for (const key of properties) host.style.setProperty(key, width);
  return () => {
    for (const [key, value, priority] of previous) {
      if (value) host.style.setProperty(key, value, priority);
      else host.style.removeProperty(key);
    }
  };
}
const historyTableCSS = `
  [data-vm-reset-history] {container-type:inline-size;box-sizing:border-box;width:100%;min-width:0;max-width:100%;margin:12px 0;}
  [data-vm-reset-history] table {border-collapse:collapse;table-layout:auto;width:100%;max-width:100%;}
  [data-vm-reset-history] th, [data-vm-reset-history] td {text-align:start;vertical-align:top;padding:8px;border-bottom:1px solid var(--divider-color);white-space:normal;overflow-wrap:anywhere;}
  [data-vm-reset-history] th, [data-vm-reset-history] td:nth-child(3), [data-vm-reset-history] td:nth-child(4), [data-vm-reset-history] td:nth-child(5) {white-space:nowrap;}
  [data-vm-reset-history] td:nth-child(1) .vm-history-value {white-space:pre-line;}
  [data-vm-reset-history] .vm-history-label {display:none;}
  /* On genuinely narrow displays preserve every value with vertical label/value
     rows instead of shrinking the type or hiding any part of the table. */
  @container (max-width:480px) {
    [data-vm-reset-history] table, [data-vm-reset-history] tbody {display:block;}
    [data-vm-reset-history] thead {position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap;}
    [data-vm-reset-history] tbody tr {display:block;padding:6px 0;border-bottom:1px solid var(--divider-color);}
    [data-vm-reset-history] td {display:grid;grid-template-columns:minmax(0, 40%) minmax(0, 1fr);gap:8px;padding:4px 0;border:0;}
    [data-vm-reset-history] .vm-history-label {display:block;font-weight:600;}
    [data-vm-reset-history] .vm-history-value {min-width:0;}
  }
`;
function decorateHistory(dialog,state,form,step,german) {
  if (step.step_id !== "period_reset_history") return;
  const field=form?.shadowRoot?.querySelector("ha-form");
  const host=dialog.shadowRoot.querySelector("ha-dialog");
  if (state.historyCleanup) {
    if (state.historyWrapper?.isConnected && state.historyField===field && state.historyHost===host) return;
    state.historyCleanup();state.historyCleanup=undefined;
  }
  if (!field || !host) return;
  let rows;try {rows=JSON.parse(step.description_placeholders?.vm_history_rows || "[]");} catch {return;}
  if (!Array.isArray(rows) || !rows.length) return;
  const doc=dialog.ownerDocument, locale=german?"de-DE":"en-GB";
  const headers=german?["Datum / Uhrzeit","Zähler","Messrichtung","Zählerstand","Status"]:["Date / time","Meter","Direction","Meter reading","Status"];
  const wrapper=doc.createElement("div");wrapper.dataset.vmResetHistory="1";
  const style=doc.createElement("style");style.textContent=historyTableCSS;wrapper.append(style);
  const table=doc.createElement("table");table.setAttribute("role","table");
  const thead=table.createTHead();thead.setAttribute("role","rowgroup");
  const head=thead.insertRow();head.setAttribute("role","row");
  for(const name of headers) {const th=doc.createElement("th");th.textContent=name;th.scope="col";th.setAttribute("role","columnheader");head.append(th);}
  const body=table.createTBody();body.setAttribute("role","rowgroup");
  for(const row of rows) {
    const date=new Date(row.created_at), reading=Number(row.reading);
    const values=[row.created_at && Number.isFinite(date.getTime())?date.toLocaleDateString(locale)+"\n"+date.toLocaleTimeString(locale):"–",row.meter||"–",row.direction==="consumption"?(german?"Verbrauch":"Consumption"):row.direction==="feed_in"?(german?"Einspeisung":"Feed-in"):"–",row.reading!=null&&Number.isFinite(reading)?new Intl.NumberFormat(locale,{maximumFractionDigits:6}).format(reading)+" kWh":"–",row.status==="completed"?(german?"Abgeschlossen":"Completed"):row.status==="failed"?(german?"Fehlgeschlagen":"Failed"):(row.status||"–")];
    const tr=body.insertRow();tr.setAttribute("role","row");
    for(const [index,value] of values.entries()){
      const td=tr.insertCell();td.setAttribute("role","cell");
      const label=doc.createElement("span");label.className="vm-history-label";label.textContent=headers[index];label.setAttribute("aria-hidden","true");
      const text=doc.createElement("span");text.className="vm-history-value";text.textContent=value;
      td.append(label,text);
    }
  }
  wrapper.append(table);field.before(wrapper);const display=field.style.display;field.style.display="none";
  const restoreWidth=resizeHistoryDialog(host);
  state.historyWrapper=wrapper;state.historyField=field;state.historyHost=host;
  state.historyCleanup=()=>{wrapper.remove();field.style.display=display;restoreWidth();state.historyWrapper=state.historyField=state.historyHost=undefined;};
}

export function bindPurgeConfirmation(button, form, german) {
  const expected = german ? "Löschen" : "Delete";
  let animation, previous, disposed=false;
  const draft = () => form?.shadowRoot?.querySelector("ha-form")?.data || form?._stepData || {};
  const refresh = () => {
    if(disposed) return;
    const valid = String(draft().confirm_text??"").trim().toLowerCase() === expected.toLowerCase();
    button.disabled = !valid;
    if (valid === previous) return;
    previous=valid;
    animation?.cancel(); animation=undefined;
    button.style.background=valid ? "#db4437" : "#757575";
    button.style.color="white";
    button.style.cursor=valid ? "pointer" : "not-allowed";
    if(valid && !globalThis.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches && button.animate) {
      animation=button.animate([{backgroundColor:"#db4437",boxShadow:"0 0 0 0 rgba(219,68,55,0.12)"},{backgroundColor:"#be3029",boxShadow:"0 0 0 4px rgba(219,68,55,0.24)"},{backgroundColor:"#db4437",boxShadow:"0 0 0 0 rgba(219,68,55,0.12)"}],{duration:1400,iterations:Infinity});
    }
  };
  const changed=()=>{queueMicrotask(refresh);requestAnimationFrame(refresh);};
  form?.addEventListener("value-changed",changed);
  form?.addEventListener("input",changed);
  const nativeForm=form?.shadowRoot?.querySelector("ha-form");
  nativeForm?.addEventListener("value-changed",changed);nativeForm?.addEventListener("input",changed);
  refresh();
  return {refresh,valid:()=>!disposed&&String(draft().confirm_text??"").trim().toLowerCase()===expected.toLowerCase(),cleanup:()=>{disposed=true;animation?.cancel();form?.removeEventListener("value-changed",changed);form?.removeEventListener("input",changed);nativeForm?.removeEventListener("value-changed",changed);nativeForm?.removeEventListener("input",changed);}};
}

// The placeholder is an explicit non-archive choice, including on HA versions
// that automatically select the first native dropdown item.
export function bindSettlementSelection(button, form) {
  const valid = () => {
    const draft = form?.shadowRoot?.querySelector("ha-form")?.data || form?._stepData || {};
    return typeof draft.settlement_id === "string" && !!draft.settlement_id && draft.settlement_id !== "__vm_no_settlement__";
  };
  let disposed = false;
  const refresh = () => { if (!disposed) button.disabled = !valid(); };
  const changed = () => { queueMicrotask(refresh); requestAnimationFrame(refresh); };
  form?.addEventListener("value-changed", changed);
  form?.addEventListener("input", changed);
  refresh();
  return {valid, refresh, cleanup: () => { disposed = true; form?.removeEventListener("value-changed", changed); form?.removeEventListener("input", changed); }};
}

// A single guard for schema-defined confirmations and explicit selection fields.
// Read the current native form on every event and refresh after HA rerenders it.
export function bindFormGuard(button, form, step) {
  const fields = Array.isArray(step.data_schema) ? step.data_schema : [];
  const confirmations = fields.filter(f => /^confirm(?:_|$)/.test(f.name) && f.name !== "confirm_text" && (f.type === "boolean" || f.selector?.boolean !== undefined || f.default === false));
  const selections = fields.filter(f => f.selector?.select && (f.required || String(f.default).startsWith("__vm_no_") || f.name === "settlement_ids") && (f.default == null || (Array.isArray(f.default) && f.default.length === 0) || String(f.default).startsWith("__vm_no_") || f.name === "settlement_ids"));
  const draft = () => ({...(form?._stepData || {}), ...(form?.shadowRoot?.querySelector("ha-form")?.data || {})});
  const selected = value => typeof value === "string" && !!value && !value.startsWith("__vm_no_");
  const valid = () => {
    const data = draft();
    return confirmations.every(f => data[f.name] === true) && selections.every(f => {
      const opts = f.selector.select.options || [];
      const allowed = value => selected(value) && opts.some(o => (typeof o === "string" ? o : o.value) === value);
      const value = data[f.name];
      return Array.isArray(value) ? value.length > 0 && value.every(allowed) : allowed(value);
    }) && (step.description_placeholders?.vm_require_settlement !== "yes" || selected(data.settlement_id));
  };
  let disposed = false;
  const normal = button.style.background;
  let nativeForm;
  const refresh = () => {
    if (disposed) return;
    const current=form?.shadowRoot?.querySelector("ha-form");
    if(current!==nativeForm){
      nativeForm?.removeEventListener("value-changed",changed);
      nativeForm?.removeEventListener("input",changed);
      nativeForm=current;
      nativeForm?.addEventListener("value-changed",changed);
      nativeForm?.addEventListener("input",changed);
    }
    const enabled = valid();
    button.disabled = !enabled;
    const background = enabled ? normal : "var(--disabled-text-color,#757575)";
    if (button.style.background !== background) button.style.background = background;
    button.style.cursor = enabled ? "pointer" : "not-allowed";
  };
  const changed=()=>{queueMicrotask(refresh);requestAnimationFrame(refresh);};
  form?.addEventListener("value-changed",changed);
  form?.addEventListener("input",changed);
  refresh();
  return {valid,refresh,cleanup:()=>{disposed=true;form?.removeEventListener("value-changed",changed);form?.removeEventListener("input",changed);nativeForm?.removeEventListener("value-changed",changed);nativeForm?.removeEventListener("input",changed);}};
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
  const createdId = ["settlement_current", "settlement"].includes(step.step_id) && step.description_placeholders?.vm_created_settlement_id;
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
    decorateMeterActions(dialog,state,form,step,german); decorateReader(dialog,state,form,step,german); decorateBillingPeriod(dialog,state,form,step,german); decorateFormSpacing(state,form,step); decorateOverflow(dialog,state); decorateStatus(dialog,state,root,step); return;
  }
  if (state.step === step && state.custom?.isConnected && state.native === native && state.form === form) { state.purgeRefresh?.(); state.settlementSelectionRefresh?.(); state.formGuardRefresh?.(); decorateReadingTime(form,step); decorateMeterActions(dialog,state,form,step,german); decorateReader(dialog,state,form,step,german); decorateStatus(dialog,state,root,step); decorateHistory(dialog,state,form,step,german); decorateBillingPeriod(dialog,state,form,step,german); decorateFormSpacing(state,form,step); decorateOverflow(dialog,state); return; }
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
      state.purgeRefresh?.(); state.settlementSelectionRefresh?.(); state.formGuardRefresh?.();
    }
  });
  if (step.description_placeholders?.vm_skip_meter === "yes" && ["settlement_readings", "settlement_readings_next"].includes(step.step_id) && typeof flowConfig?.handleFlowStep === "function") add("skip_meter", "primary", async () => {
    state.inFlight = true;
    for (const button of footer.querySelectorAll("button")) button.disabled = true;
    error.hidden = true;
    try {
      const draft = form?.shadowRoot?.querySelector("ha-form")?.data || form?._stepData || {};
      const result = await flowConfig.handleFlowStep(dialog.hass, step.flow_id, {vm_navigation:"skip_meter", draft:{...draft,vm_position:step.description_placeholders.position}});
      if (dialog.isConnected && dialog._step === step) dialog.dispatchEvent(new CustomEvent("flow-update", {detail:{step:result},bubbles:true,composed:true}));
    } catch {error.textContent=t.error;error.hidden=false;}
    finally {state.inFlight=false;for (const button of footer.querySelectorAll("button")) button.disabled=false;state.formGuardRefresh?.();}
  });
  if (wantsPrimary) {
    const token = primaryButtonKey(step);
    const text = t[token];
    const kind = ["database_reset_confirm", "data_management_confirm"].includes(step.step_id) ? "reset" : ["delete", "delete_booking", "purge_contract"].includes(token) ? "delete" : "primary";
    let purgeGuard, selectionGuard, formGuard;
    const primaryButton=add(token, kind, button => {
      if (step.step_id === "contract_purge_confirm" && !purgeGuard?.valid()) return;
      if (selectionGuard && !selectionGuard.valid()) return;
      if (formGuard && !formGuard.valid()) return;
      if (step.step_id === "settlement_view" && state.openPreview) {
        const draft = form?.shadowRoot?.querySelector("ha-form")?.data || form?._stepData || {};
        let ids=[];try {ids=JSON.parse(step.description_placeholders?.vm_settlement_ids || "[]");} catch {}
        if (ids.includes(String(draft.settlement_id))) {
          const url=new URL(`/api/verbrauchsmonitor/settlement/${encodeURIComponent(draft.settlement_id)}/${german?"de":"en"}?mode=preview`,location.origin);
          void state.openPreview(url,text,button,ids);return;
        }
      }
      // Native fallback for legacy snapshots, missing selection and unsupported HA DOM.
      if (nativePrimary) nativePrimary.click(); else void form.submit();
    });
    if (step.step_id !== "contract_purge_confirm") {
      formGuard=bindFormGuard(primaryButton,form,step);
      state.formGuardCleanup=formGuard.cleanup; state.formGuardRefresh=formGuard.refresh;
    }
    if(step.step_id === "contract_purge_confirm") {
      purgeGuard=bindPurgeConfirmation(primaryButton,form,german);
      state.purgeCleanup=purgeGuard.cleanup; state.purgeRefresh=purgeGuard.refresh;
    }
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
  state.form = form;
  state.nativeDisplay = native?.style.display || "";
  if (native) native.style.display = "none";
  state.custom = footer;
  host.append(footer);
  decorateMeterActions(dialog,state,form,step,german);
  decorateReader(dialog,state,form,step,german);
  decorateStatus(dialog,state,root,step);
  decorateHistory(dialog,state,form,step,german);
  decorateBillingPeriod(dialog,state,form,step,german);
  decorateFormSpacing(state,form,step);
  decorateOverflow(dialog,state);
}


// Calendar enhancement is scoped to a native dialog opened by this flow.
// If HA changes its private date-dialog implementation, do not modify it.
export function localToday(zone, now = new Date()) {
  const parts = new Intl.DateTimeFormat("en-CA", {timeZone: zone || "UTC",year:"numeric",month:"2-digit",day:"2-digit"}).formatToParts(now);
  const get = type => parts.find(p => p.type === type)?.value;
  return `${get("year")}-${get("month")}-${get("day")}`;
}
export function enhanceDateDialog(picker, params, hass, german) {
  if (!picker?.shadowRoot || picker._params?.onChange !== params?.onChange || !("_value" in picker)) return null;
  const footer = picker.shadowRoot.querySelector("ha-dialog-footer");
  if (!footer) return null;
  let today;
  try {today=localToday(hass?.config?.time_zone);} catch {return null;}
  const allowed = (!params.min || today >= params.min) && (!params.max || today <= params.max);
  const text = german ? "Heute" : "Today";
  const existing = Array.from(footer.querySelectorAll("ha-button,button")).find(b => b.textContent.trim() === text);
  const button = existing || picker.ownerDocument.createElement("ha-button");
  if (!existing) {
    button.slot = "secondaryAction";
    button.textContent = text;
    button.setAttribute("appearance","plain");
    footer.prepend(button);
  }
  const wasDisabled=button.disabled;
  button.disabled=!allowed;
  const choose = event => {
    event.preventDefault();event.stopImmediatePropagation();
    if (allowed && picker._params?.onChange === params.onChange) {picker._value=today;picker.requestUpdate?.();}
  };
  button.addEventListener("click",choose,true);
  return () => {button.removeEventListener("click",choose,true);if (!existing) button.remove();else button.disabled=wasDisabled;};
}
function watchDateDialog(flow, state, event, signal) {
  if (event.detail?.dialogTag !== "ha-dialog-date-picker" || !state.ownedFlowId || !state.custom?.isConnected) return;
  const params=event.detail.dialogParams;
  if (typeof params?.onChange !== "function") return;
  const win=flow.ownerDocument.defaultView;
  const german=!String(flow.hass?.locale?.language || flow.hass?.language || "de").startsWith("en");
  const roots=[flow.getRootNode(),flow.ownerDocument,...event.composedPath().map(x=>x?.shadowRoot)].filter(Boolean);
  const until=win.performance.now()+3000;
  state.dateCleanup?.();state.dateCleanup=undefined;
  const find=()=>{
    if(signal.aborted || !flow.isConnected) return;
    const queue=[...roots],visited=new Set();
    while(queue.length && visited.size<300) {
      const root=queue.shift();if(!root?.querySelectorAll||visited.has(root))continue;visited.add(root);
      for(const picker of root.querySelectorAll("ha-dialog-date-picker")) {
        const cleanup=enhanceDateDialog(picker,params,flow.hass,german);
        if(cleanup){state.dateCleanup=cleanup;picker.addEventListener("dialog-closed",()=>{cleanup();if(state.dateCleanup===cleanup)state.dateCleanup=undefined;},{once:true});return;}
      }
      for(const node of root.querySelectorAll("*")) if(node.shadowRoot)queue.push(node.shadowRoot);
    }
    if(win.performance.now()<until)win.setTimeout(find,80);
  };
  win.setTimeout(find,0);
}

/** Dedicated static help catalogue, independent of dynamic HA dialog translations.
 * Update both languages together when a workflow or its visible actions change.
 */
const HELP_CATALOG = {
  "de": {
    "config.user": {"title":"VerbrauchsMonitor einrichten","body":"Welche Messrichtungen möchtest du einrichten? Wähle Verbrauch und Einspeisung, nur Verbrauch oder nur Einspeisung.","menu":{},"fields":{"directions":["Messrichtungen:",""]}},
    "config.setup_partner": {"title":"Vertragspartner","body":"Gib den Vertragspartner an. Die Vertragsdaten für Verbrauch und Einspeisung werden anschließend getrennt erfasst.","menu":{},"fields":{"partner_name":["Vertragspartner:",""]}},
    "config.setup_contract_consumption": {"title":"Verbrauchsvertrag","body":"Verbrauchsvertrag erfassen. Ein zuvor ausgewählter bestehender Vertrag wird mit seinen gespeicherten Werten angezeigt und unverändert wiederverwendet.","menu":{},"fields":{"contract_name":["Vertragsname:",""],"provider":["Anbieter:",""],"contract_number":["Vertragsnummer:",""],"contract_start":["Vertragsbeginn:",""],"contract_end":["Vertragsende:",""],"billing_period_start":["Beginn Abrechnungszeitraum:",""],"billing_period_months":["Abrechnungszeitraum - Laufzeit (Monate):","Ohne festes Ende bearbeitbar. Liegen Beginn und Ende vor, erscheinen automatisch die verbleibenden Monate schreibgeschützt. Die reguläre Laufzeit bleibt gespeichert."],"vat_rate":["Mehrwertsteuer (%):",""],"base_price_net":["Grundpreis netto pro Jahr:",""],"purchase_price_net":["Arbeitspreis netto pro kWh:",""],"monthly_advance":["Monatlicher Abschlag:",""],"service_location":["Verbrauchs-/Einspeisestelle:",""]}},
    "config.setup_contract_feed_in": {"title":"Einspeisevertrag","body":"Einspeisevertrag erfassen. Ein zuvor ausgewählter bestehender Vertrag wird mit seinen gespeicherten Werten angezeigt und unverändert wiederverwendet.","menu":{},"fields":{"contract_name":["Vertragsname:",""],"provider":["Anbieter:",""],"contract_number":["Vertragsnummer:",""],"contract_start":["Vertragsbeginn:",""],"contract_end":["Vertragsende:",""],"billing_period_start":["Beginn Abrechnungszeitraum:",""],"billing_period_months":["Abrechnungszeitraum - Laufzeit (Monate):","Ohne festes Ende bearbeitbar. Liegen Beginn und Ende vor, erscheinen automatisch die verbleibenden Monate schreibgeschützt. Die reguläre Laufzeit bleibt gespeichert."],"vat_rate":["Mehrwertsteuer (%):",""],"base_price_net":["Grundpreis netto pro Jahr:",""],"feed_in_price_net":["Einspeisevergütung netto pro kWh:",""],"feed_in_monthly_advance":["Monatliche Einspeisezahlung:",""],"service_location":["Verbrauchs-/Einspeisestelle:",""]}},
    "config.setup_meter_mode": {"title":"Physische Zähler","body":"Ein bidirektionaler Zähler kann Verbrauch und Einspeisung erfassen. Alternativ können zwei getrennte physische Zähler eingerichtet werden.","menu":{},"fields":{"meter_mode":["Zähleranordnung:",""]}},
    "config.setup_meter": {"title":"Stromzähler konfigurieren – Automatische Zählerablesung","body":"Lege die Zählernummer, Erfassungsart und Anfangszählerstände fest. Bei automatischer Erfassung wähle die passenden Messwert-Entitäten.","menu":{},"fields":{"name":["Zählername:",""],"meter_number":["Zählernummer:",""],"consumption_entity":["Entität Zählerstand Verbrauch:",""],"previous_consumption_reading":["Zählerstand Abrechnungsbeginn Verbrauch (kWh):",""],"consumption_power_entity":["Entität aktuelle Verbrauchsleistung:",""],"feed_in_entity":["Entität Zählerstand Einspeisung:",""],"previous_feed_in_reading":["Zählerstand Abrechnungsbeginn Einspeisung (kWh):",""],"feed_in_power_entity":["Entität aktuelle Einspeiseleistung:",""],"feed_in_directions":["Himmelsrichtungen der Einspeisung:",""],"exchange_end_consumption":["Endzählerstand Verbrauch (kWh):",""],"exchange_end_consumption_manual":["Endzählerstand Verbrauch manuell festgelegt:",""],"exchange_end_feed_in":["Endzählerstand Einspeisung (kWh):",""],"exchange_end_feed_in_manual":["Endzählerstand Einspeisung manuell festgelegt:",""],"consumption_manual":["Verbrauch manuell erfassen:",""],"feed_in_manual":["Einspeisung manuell erfassen:",""],"consumption_auto":["Verbrauch automatisch erfassen:",""],"feed_in_auto":["Einspeisung automatisch erfassen:",""]}},
    "config.setup_summary": {"title":"Einrichtung prüfen","body":"Bitte prüfe die Zusammenfassung. Bis zum Klick auf Fertigstellen wurden keine Daten gespeichert.","menu":{},"fields":{}},
    "config.vm_notice": {"title":"Vorgang nicht verfügbar","body":"Die Voraussetzungen sind nicht erfüllt. Gehe zurück.","menu":{},"fields":{}},
    "config.setup_meter_manual": {"title":"Stromzähler konfigurieren – Manuelle Zählerablesung","body":"Lege die Zählernummer, Erfassungsart und Anfangszählerstände fest. Bei automatischer Erfassung wähle die passenden Messwert-Entitäten.","menu":{},"fields":{"name":["Zählername:",""],"meter_number":["Zählernummer:",""],"consumption_entity":["Entität Zählerstand Verbrauch:",""],"previous_consumption_reading":["Zählerstand Abrechnungsbeginn Verbrauch (kWh):",""],"consumption_power_entity":["Entität aktuelle Verbrauchsleistung:",""],"feed_in_entity":["Entität Zählerstand Einspeisung:",""],"previous_feed_in_reading":["Zählerstand Abrechnungsbeginn Einspeisung (kWh):",""],"feed_in_power_entity":["Entität aktuelle Einspeiseleistung:",""],"feed_in_directions":["Himmelsrichtungen der Einspeisung:",""],"exchange_end_consumption":["Endzählerstand Verbrauch (kWh):",""],"exchange_end_consumption_manual":["Endzählerstand Verbrauch manuell festgelegt:",""],"exchange_end_feed_in":["Endzählerstand Einspeisung (kWh):",""],"exchange_end_feed_in_manual":["Endzählerstand Einspeisung manuell festgelegt:",""],"consumption_manual":["Verbrauch manuell erfassen:",""],"feed_in_manual":["Einspeisung manuell erfassen:",""],"consumption_auto":["Verbrauch automatisch erfassen:",""],"feed_in_auto":["Einspeisung automatisch erfassen:",""]}},
    "options.init": {"title":"VerbrauchsMonitor - Konfiguration","body":"","menu":{"contracts":"Vertragsdaten","meter_type":"Zähler & Zählerstände","billing":"Monatsabschlag und Buchungen","settlement":"Abrechnungen","forecast":"Prognose & Zuverlässigkeit","data_management":"Datenverwaltung","about":"Über"},"fields":{}},
    "options.contracts": {"title":"Vertragsdaten","body":"Beim Anlegen und Bearbeiten führt dich ein Assistent durch die Vertragsdaten.","menu":{},"fields":{"action":["Aktion:",""],"selected":["Vertrag auswählen:",""]},"actions":{"new":"Lege einen neuen Vertrag mit seinen Preisen und Laufzeiten an.","edit":"Ändere die Vertragsdaten oder hinterlege neue Preise.","correct":"Korrigiere Preise für bereits geltende Zeitabschnitte.","duplicate":"Erstelle einen neuen Vertrag aus einer Vorlage.","delete":"Wähle einen Vertrag zum Löschen aus. Prüfe die Folgen vor der Bestätigung."}},
    "options.meter_type": {"title":"Zähler & Zählerstände","body":"","menu":{"meters":"Strom"},"fields":{}},
    "options.meters": {"title":"Zähler & Zählerstände","body":"Die Stromzählerauswahl oder Eingabe erscheint anschließend im nächsten Schritt.","menu":{},"fields":{"action":["Aktion:",""],"selected":["Stromzähler auswählen:",""]},"actions":{"new":"Lege einen Zähler mit den zugehörigen Verträgen an.","edit":"Bearbeite die Einstellungen eines vorhandenen Zählers.","delete":"Entferne oder archiviere einen Zähler. Prüfe die Zusammenfassung.","assignment_correct":"Korrigiere eine ursprünglich falsche Vertragszuordnung anhand eines Nachweises.","assignment_switch":"Ordne dem Zähler ab dem belegten Stichtag den neuen Vertrag zu.","exchange":"Ersetze einen physischen Zähler und erhalte die bisherige Historie.","topology_exchange":"Ersetze physische Zähler, ohne die logischen Abrechnungsbereiche zu ändern.","source_switch":"Wechsle die Erfassungsart oder Messquelle desselben Registers.","journal_epoch_evidence":"Dokumentiere einen belegten Reset oder Überlauf.","automatic_list":"Zeige die verfügbaren automatisch erfassten Zählerstände eines Zeitraums an.","automatic_correct":"Korrigiere einen belegten automatisch erfassten Zählerstand.","automatic_delete":"Entferne einen fehlerhaften Messwert aus der verwendeten Historie.","reading_add":"Trage einen tatsächlich abgelesenen Zählerstand mit Datum und Uhrzeit ein.","reading_list":"Zeige die manuell eingetragenen Zählerstände an.","reading_correct":"Korrigiere einen manuell erfassten Zählerstand anhand eines Nachweises.","reading_delete":"Entferne eine fehlerhafte manuelle Ablesung aus der verwendeten Historie.","historical_repair":"Korrigiere eine historische Zuordnung anhand belegter Angaben.","logical_topology":"Teile einen logischen Bereich auf oder führe zwei zusammen. Die bisherige Historie bleibt erhalten.","exchange_correct":"Korrigiere belegte Zählerstände eines früheren Zählertauschs."}},
    "options.billing": {"title":"Monatsabschlag und Buchungen","body":"Monatsabschläge und Buchungen verwalten.","menu":{"advance_change":"Monatsabschlag ändern","advance_meter":"Monatsabschlag bearbeiten","billing_bookings":"Buchungen verwalten"},"fields":{"action":["Aktion:",""],"selected":["Buchung auswählen:",""]}},
    "options.database": {"title":"Datenbankinformationen","body":"Prüfe, optimiere oder sichere die lokale Datenbank.","menu":{"database_optimize":"Datenbank optimieren","database_reset":"Datenbank zurücksetzen","database_backup":"Datenbank-Backup"},"fields":{}},
    "options.about": {"title":"Über VerbrauchsMonitor","body":"Hier findest Du Version, Revision und Angaben zur Integration.","menu":{},"fields":{}},
    "options.meter_edit": {"title":"Zähler konfigurieren","body":"Aktiven Zähler bearbeiten. Angaben zur Vorbereitung oder Durchführung eines Zählertauschs werden ausschließlich im separaten Zählertauschablauf verwaltet.","menu":{},"fields":{"name":["Zählername:",""],"meter_number":["Zählernummer:",""],"contract_id":["Zugehöriger Vertrag:",""],"consumption_entity":["Entität für Zählerstand Verbrauch:",""],"consumption_power_entity":["Entität für aktuelle Verbrauchsleistung:",""],"previous_consumption_reading":["Zählerstand Abrechnungsbeginn Verbrauch (kWh, Dezimalkomma möglich):",""],"feed_in_entity":["Entität für Zählerstand Einspeisung (optional):",""],"feed_in_power_entity":["Entität für aktuelle Einspeiseleistung (optional):",""],"previous_feed_in_reading":["Zählerstand Abrechnungsbeginn Einspeisung (kWh, Dezimalkomma möglich):",""],"outdoor_illuminance_entity":["Entität Außenhelligkeit (optional):",""],"feed_in_monthly_advance":["Monatlicher Einspeiseabschlag (Auszahlungsbetrag €):",""],"feed_in_directions":["Himmelsrichtungen der Einspeisung (Mehrfachauswahl, optional):",""],"consumption_contract_id":["Verbrauchsvertrag:",""],"feed_in_contract_id":["Einspeisungsvertrag:",""],"active_consumption_start_reading":["Anfangszählerstand beim Zählertausch Verbrauch (kWh):",""],"active_feed_in_start_reading":["Anfangszählerstand beim Zählertausch Einspeisung (kWh):",""]}},
    "options.contract_wizard_identity": {"title": "Vertrag – Schritt 1 von 2", "body": "Anbieter, Vertragsname und Vertragsnummer eingeben. Beginn und Laufzeit des Abrechnungszeitraums festlegen.", "menu": {}, "fields": {"provider": ["Anbieter:", ""], "name": ["Vertragsname:", ""], "contract_number": ["Vertragsnummer:", ""], "contract_start": ["Vertragsbeginn:", ""], "billing_period_start": ["Abrechnungszeitraum-Beginn:", ""], "billing_period_months": ["Abrechnungszeitraum - Laufzeit (Monate):", "Ohne festes Ende bearbeitbar. Liegen Beginn und Ende vor, erscheinen automatisch die verbleibenden Monate schreibgeschützt. Die reguläre Laufzeit bleibt gespeichert."], "contract_end": ["Vertragsende:", ""], "service_location": ["Verbrauchs-/Einspeisestelle:", ""]}},
    "options.contract_wizard_prices": {"title":"Vertrag – Schritt 2 von 2","body":"Primären Abrechnungsbereich und zugehörige Preise festlegen. Mit Fertigstellen wird der Vertrag gespeichert.","menu":{},"fields":{"vat_rate":["Mehrwertsteuer (%):",""],"base_price_input":["Grundpreis jährlich (€):",""],"base_price_includes_vat":["Grundpreise inklusive Mehrwertsteuer:",""],"purchase_price_input":["Arbeitspreis (ct/kWh):",""],"purchase_price_includes_vat":["Arbeitspreise inklusive Mehrwertsteuer:",""],"monthly_advance_input":["Monatlicher Abschlag (€):",""],"monthly_advance_includes_vat":["Abschlag inklusive Mehrwertsteuer:",""],"primary_billing_type":["Primärer Abrechnungsbereich:",""],"feed_in_price_input":["Einspeisevergütung (ct/kWh):",""],"feed_in_price_includes_vat":["Einspeisevergütung inklusive Mehrwertsteuer:",""],"next_base_price_input":["Grundpreis im neuen Abrechnungszeitraum (€/Jahr):","Ohne neue Preisangabe gilt der aktuelle Preis. 0 ist als neuer Preis nur mit einem gültigen Vertragsende zulässig."],"next_purchase_price_input":["Arbeitspreis im neuen Abrechnungszeitraum (ct/kWh):","Ohne neue Preisangabe gilt der aktuelle Preis. 0 ist als neuer Preis nur mit einem gültigen Vertragsende zulässig."],"next_feed_in_price_input":["Einspeisevergütung im neuen Abrechnungszeitraum (ct/kWh):","Ohne neue Preisangabe gilt der aktuelle Preis. 0 ist als neuer Preis nur mit einem gültigen Vertragsende zulässig."]}},
    "options.booking_edit": {"title":"Zahlung erfassen oder bearbeiten","body":"Wähle Zähler, Abrechnungsbereich, Vertrag und Zahlungsdatum. Bei datierten Vertragswechseln muss die Zuordnung zum Zahlungsdatum passen.","menu":{},"fields":{"meter_id":["Logischer Zähler:",""],"direction":["Abrechnungsbereich:",""],"contract_id":["Zugehöriger Vertrag:",""],"date":["Zahlungsdatum:",""],"amount":["Betrag in Euro:",""],"comment":["Kommentar (optional):",""],"booking_type":["Zahlungsart:",""]}},
    "options.meter_select": {"title":"Zähler auswählen","body":"Wähle einen aktiven Stromzähler oder einen vorbereiteten Austauschzähler aus.","menu":{},"fields":{"selected":["Zähler auswählen:",""]}},
    "options.additional_values": {"title":"Weitere Werte","body":"Zentrale optionale Messwerte konfigurieren. Außenhelligkeit ist unabhängig von einzelnen Zählern.","menu":{},"fields":{"outdoor_illuminance_entity":["Entität Außenhelligkeit (optional):",""]}},
    "options.database_status": {"title":"Datenbankstatus","body":"Datenbankstatus anzeigen. Das Ergebnis wird nach Ausführung hier angezeigt.","menu":{},"fields":{}},
    "options.database_optimize": {"title":"Datenbank optimieren","body":"Die Datenbank wird geprüft und kompakt neu geschrieben.","menu":{},"fields":{}},
    "options.database_export": {"title":"Datenbank exportieren","body":"Exportiert die Datenbank außerhalb des öffentlichen www-Verzeichnisses. Der Download ist nur für Administratoren über eine authentifizierte HTTP-Route möglich.","menu":{},"fields":{}},
    "options.database_import": {"title":"Datenbank importieren","body":"Importiert eine JSON-Datei aus dem privaten Verzeichnis config/verbrauchsmonitor/export. Vorhandene Daten werden vorher gesichert.","menu":{},"fields":{"filename":["Dateiname:",""]}},
    "options.database_result": {"title":"Datenbank – Ergebnis","body":"Hier siehst Du das Ergebnis des Datenbankvorgangs.","menu":{},"fields":{}},
    "options.data_management": {"title":"Datenverwaltung","body":"Verwalte gespeicherte Werte, Sicherungen und Datenbank.","menu":{"reset_data":"Einzelne Datenbereiche zurücksetzen","recorder_entities":"Verwendet Recorder – Entitäten","database":"Datenbankverwaltung","period_reset_history":"Rücksetzungshistorie"},"fields":{}},
    "options.data_management_confirm": {"title":"Zurücksetzen bestätigen","body":"Warnung: Die ausgewählten Änderungen lassen sich nicht einfach rückgängig machen. Prüfe vor der Bestätigung die betroffenen Bereiche.","menu":{},"fields":{"confirm":["Ich bestätige das Zurücksetzen der ausgewählten Bereiche",""]}},
    "options.contract_tariff_period": {"title": "Abrechnungszeitraum auswählen", "body": "Wähle einen Abrechnungszeitraum.", "menu": {}, "fields": {"period": ["Abrechnungszeitraum:", "Bitte eine Auswahl treffen."]}},
    "options.contract_tariff_segments": {"title": "Zeitabschnitte auswählen", "body": "Wähle einen oder mehrere Zeitabschnitte. Innerhalb eines Abschnitts sind sämtliche Tarifdaten identisch.", "menu": {}, "fields": {"segments": ["Zeitabschnitte:", "Bitte eine Auswahl treffen."]}},
    "options.contract_tariff_fields": {"title": "Tarifdaten auswählen", "body": "Wähle die zu korrigierenden Tarifdaten.", "menu": {}, "fields": {"price_fields": ["Tarifdaten:", "Bitte eine Auswahl treffen."]}},
    "options.contract_tariff_values": {"title": "Tarifdaten korrigieren", "body": "Gib die korrigierten Beträge an und lege fest, ob die Mehrwertsteuer enthalten ist. Bereits gezahlte Beträge bleiben unverändert.", "menu": {}, "fields": {"correction_start": ["Beginn:", ""], "correction_end": ["Ende:", ""], "vat_rate": ["Mehrwertsteuer (%):", ""], "adopt_vat_rate": ["Korrigierten Wert auch für den Vertrag übernehmen:", ""], "purchase_price_net": ["Arbeitspreis (ct/kWh):", ""], "adopt_purchase_price_net": ["Korrigierten Wert auch für den Vertrag übernehmen:", ""], "base_price_net": ["Grundpreis (€/Jahr):", ""], "adopt_base_price_net": ["Korrigierten Wert auch für den Vertrag übernehmen:", ""], "feed_in_price_net": ["Einspeisevergütung (ct/kWh):", ""], "adopt_feed_in_price_net": ["Korrigierten Wert auch für den Vertrag übernehmen:", ""], "feed_in_base_price_net": ["Grundpreis Einspeisung (€/Jahr):", ""], "adopt_feed_in_base_price_net": ["Korrigierten Wert auch für den Vertrag übernehmen:", ""], "purchase_price_net_gross": ["Betrag inklusive Mehrwertsteuer:", ""], "base_price_net_gross": ["Betrag inklusive Mehrwertsteuer:", ""], "feed_in_price_net_gross": ["Betrag inklusive Mehrwertsteuer:", ""], "feed_in_base_price_net_gross": ["Betrag inklusive Mehrwertsteuer:", ""]}},
    "options.contract_tariff_confirm": {"title": "Tarifkorrektur übernehmen", "body": "Prüfe die Tarifkorrektur. Originalabrechnungen bleiben erhalten.", "menu": {}, "fields": {"confirm": ["Preiskorrektur übernehmen", ""]}},
    "options.contract_select": {"title": "Vertrag auswählen", "body": "Wähle den Vertrag für die gewünschte Aktion.", "menu": {}, "fields": {"selected": ["Vertrag:", "Bitte eine Auswahl treffen."]}},
    "options.contract_delete_confirm": {"title":"Vertrag archivieren bestätigen","body":"Soll der ausgewählte Vertrag wirklich archiviert werden? Die bisherigen Vertragsdaten und die Historie bleiben erhalten.","menu":{},"fields":{"confirm":["Archivierung bestätigen",""]}},
    "options.database_reset_confirm": {"title":"Datenbank zurücksetzen bestätigen","body":"Warnung: Vor dem Zurücksetzen wird eine Datenbanksicherung erstellt. Gespeicherte Messwerte, Buchungen und Abrechnungen werden entfernt.","menu":{},"fields":{"confirm":["Ich bestätige das Zurücksetzen der Datenbank",""]}},
    "options.forecast": {"title":"Prognose & Zuverlässigkeit konfigurieren","body":"Prognosen je Zählerstand unabhängig aktivieren. Verbrauch und Einspeisung werden getrennt modelliert.","menu":{},"fields":{"enabled_forecasts":["Prognosen für folgende Zählerstände aktivieren:",""],"outdoor_temperature_entity":["Außentemperatur:",""],"outdoor_illuminance_entity":["Helligkeit (draußen):",""],"outdoor_wind_direction_entity":["Windrichtung:",""],"daily_precipitation_entity":["Niederschlagsmenge (heute):",""],"outdoor_humidity_entity":["Luftfeuchtigkeit:",""]}},
    "options.forecast_single": {"title":"Prognose & Zuverlässigkeit konfigurieren","body":"Prognosen je Zählerstand unabhängig aktivieren. Verbrauch und Einspeisung werden getrennt modelliert.","menu":{},"fields":{"enabled_forecasts":["Prognose für folgenden Zählerstand aktivieren:",""],"outdoor_temperature_entity":["Außentemperatur:",""],"outdoor_illuminance_entity":["Helligkeit (draußen):",""],"outdoor_wind_direction_entity":["Windrichtung:",""],"daily_precipitation_entity":["Niederschlagsmenge (heute):",""],"outdoor_humidity_entity":["Luftfeuchtigkeit:",""]}},
    "options.advance_meter": {"title":"Stromzähler auswählen","body":"Wähle den Stromzähler aus, dessen Monatsabschläge du bearbeiten möchtest.","menu":{},"fields":{"meter_id":["Stromzähler:",""]}},
    "options.advance_direction": {"title":"Abrechnungsbereich auswählen","body":"Wähle Verbrauch oder Einspeisung.","menu":{},"fields":{"direction":["Abrechnungsbereich:",""]}},
    "options.advance_months": {"title":"Monatsabschlag bearbeiten","body":"Angezeigt werden der Abrechnungsbeginn bis einschließlich des aktuellen Monats. Zukünftige Monate werden nicht angezeigt.","menu":{},"fields":{}},
    "options.billing_bookings": {"title":"Buchungen verwalten","body":"Wähle zuerst aus, welche Aktion du durchführen möchtest. Die weiteren Angaben erscheinen anschließend passend zur Auswahl.","menu":{},"fields":{"action":["Aktion:",""]},"actions":{"new":"Erfasse eine tatsächlich geleistete oder erhaltene Zahlung oder Korrektur.","edit":"Korrigiere eine vorhandene Buchung.","delete":"Entferne eine fehlerhafte Buchung aus der laufenden Berechnung.","allocate":"Teile eine belegte gemeinsame Zahlung auf die zugehörigen Bereiche auf.","reassign":"Korrigiere die Zuordnung einer Zahlung anhand eines Nachweises.","reassign_batch":"Korrigiere mehrere belegte Zuordnungen gemeinsam."}},
    "options.forecast_reset_select": {"title":"Prognosen zurücksetzen","body":"Wähle die Zählerstände und Richtungen aus, deren Prognose zurückgesetzt werden soll. Alle konfigurierten Zählerstände werden angezeigt.","menu":{},"fields":{"selected_forecasts":["Auszuwählende Prognosen:",""]}},
    "options.reset_data": {"title":"Einzelne Datenbereiche zurücksetzen","body":"Wähle die Bereiche aus, die du zurücksetzen möchtest. Vor der Ausführung folgt eine separate Bestätigung.","menu":{},"fields":{"contracts":["Vertrag zurücksetzen:",""],"meters":["Zähler zurücksetzen:",""],"forecasts":["Prognose zurücksetzen:",""],"periods":["Periodenwerte zurücksetzen:",""]}},
    "options.meter_feed_in_directions": {"title":"Himmelsrichtungen der Einspeisung","body":"Wähle beliebig viele Himmelsrichtungen für diesen Einspeisungszähler oder lasse die Auswahl leer. Neue Einspeisungszähler verwenden standardmäßig Süden.","menu":{},"fields":{"feed_in_directions":["Himmelsrichtungen (optional, Mehrfachauswahl):",""]}},
    "options.advance_change": {"title":"Stromzähler auswählen","body":"Wähle den Stromzähler aus, dessen Monatsabschlag du ändern möchtest.","menu":{},"fields":{"meter_id":["Stromzähler:",""]}},
    "options.advance_change_direction": {"title":"Abrechnungsbereich auswählen","body":"Wähle, für welche Messrichtung Du den Abschlag änderst.","menu":{},"fields":{"direction":["Abrechnungsbereich:",""]}},
    "options.advance_change_value": {"title":"Monatsabschlag ändern","body":"Wähle den Monat, ab dem der neue Abschlag gelten soll, und gib den Betrag ein.","menu":{},"fields":{"effective_month":["Neuer Abschlag ab:",""],"amount":["Neuer Abschlag (€):",""]}},
    "options.recorder_entities": {"title":"Verwendet Recorder – Entitäten","body":"Wähle das gewünschte YAML-Format.","menu":{"recorder_entities_plain":"Entitäten für recorder.yaml","recorder_entities_include":"Entitäten für Dateiname.yaml (include)"},"fields":{}},
    "options.recorder_entities_plain": {"title":"Entitäten für recorder.yaml","body":"Entitäten ohne führende Einrückung. Inhalt markieren und kopieren.","menu":{},"fields":{"entities":["Recorder-Entitäten:",""]}},
    "options.recorder_entities_include": {"title":"Entitäten für Dateiname.yaml","body":"Entitäten mit zwei Leerzeichen Einrückung für include. Inhalt markieren und kopieren.","menu":{},"fields":{"entities":["Recorder-Entitäten:",""]}},
    "options.settlement": {"title":"Abrechnungen","body":"Wähle den Bereich für Abrechnungen.","menu":{"settlement_current":"Abrechnungen erstellen und verwalten","historical_statements":"Historische Abrechnungen","settlement_annual":"Jahresabrechnungen"},"fields":{}},
    "options.settlement_current": {"title":"Abrechnungen erstellen und verwalten","body":"Erstelle, zeige und lösche Abrechnungen.","menu":{"settlement_create":"Abrechnung erstellen","settlement_view":"Abrechnung anzeigen","settlement_delete":"Abrechnungen löschen"},"fields":{}},
    "options.settlement_annual": {"title":"Jahresabrechnungen","body":"Verwalte und korrigiere abgeschlossene Jahresabrechnungen.","menu":{"settlement_cancel":"Jahresabrechnung stornieren","settlement_reopen":"Stornierte Jahresabrechnung wieder öffnen","settlement_split":"Jahresabrechnung in zwei Zeiträume aufteilen","settlement_batch":"Zählerstände mehrerer Jahresabrechnungen korrigieren","settlement_epoch":"Jahresabrechnungen nach Zählerrücksetzungen oder Überläufen korrigieren"},"fields":{}},
    "options.settlement_create": {"title":"Abrechnung erstellen","body":"Erstelle Zwischen- und Jahresabrechnungen. Jahresabschlüsse erfolgen automatisch; 30, 7 und 1 Tag vorher werden die Daten geprüft. Fehlende Angaben werden dauerhaft gemeldet.","menu":{},"fields":{"contract_id":["Vertrag:",""]}},
    "options.settlement_view": {"title":"Abrechnung anzeigen","body":"Wähle eine gespeicherte Abrechnung. Die gespeicherten Quelldaten werden unverändert angezeigt.","menu":{},"fields":{"settlement_id":["Abrechnung:",""]}},
    "options.period_reset_select": {"title":"Periodenwerte zurücksetzen","body":"Wähle die gewünschten Zähler und Energierichtungen aus. Für jede Auswahl werden Tag, Woche, Monat und Jahr gemeinsam auf denselben aktuellen Quellzählerstand gesetzt.","menu":{},"fields":{"selected_periods":["Zurückzusetzende Zähler und Bereiche:",""]}},
    "options.meter_exchange": {"title":"Zählertausch","body":"Ordne einen vorbereiteten neuen Zähler einem aktiven Zähler zu.","menu":{},"fields":{"new_meter_id":["Vorbereiteter neuer Zähler:",""],"old_meter_id":["Zu ersetzender aktiver Zähler:",""],"exchange_datetime":["Datum und Uhrzeit des physischen Tauschs (JJJJ-MM-TT HH:MM):",""]}},
    "options.meter_exchange_preview": {"title":"Zählertausch prüfen","body":"Prüfe alle Angaben. Mit Weiter gelangst du zur abschließenden Bestätigung.","menu":{},"fields":{"confirm_preview":["Angaben geprüft – weiter zur endgültigen Bestätigung",""]}},
    "options.meter_exchange_confirm": {"title":"Zählertausch endgültig durchführen","body":"Der Tausch wird erst nach dieser ausdrücklichen Bestätigung gespeichert. Bei zwischenzeitlich geänderten Daten wird der Vorgang abgebrochen.","menu":{},"fields":{"confirm_exchange":["Ich bestätige den Zählertausch endgültig",""]}},
    "options.setup_wizard": {"title":"Neuen Stromzähler anlegen","body":"Was möchtest du einrichten?","menu":{},"fields":{"setup_action":["Auswahl:",""]}},
    "options.setup_partner": {"title":"Vertragspartner","body":"Gib den Vertragspartner an. Die Vertragsdaten werden anschließend für die ausgewählte Messrichtung erfasst.","menu":{},"fields":{"partner_name":["Vertragspartner:",""],"existing_partner_id":["Vorhandenen Vertragspartner verwenden:",""]}},
    "options.setup_contract_consumption": {"title":"Verbrauchsvertrag","body":"Verbrauchsvertrag erfassen. Ein zuvor ausgewählter bestehender Vertrag wird mit seinen gespeicherten Werten angezeigt und unverändert wiederverwendet.","menu":{},"fields":{"contract_name":["Vertragsname:",""],"provider":["Anbieter:",""],"contract_number":["Vertragsnummer:",""],"contract_start":["Vertragsbeginn:",""],"contract_end":["Vertragsende:",""],"billing_period_start":["Beginn Abrechnungszeitraum:",""],"billing_period_months":["Abrechnungszeitraum - Laufzeit (Monate):","Ohne festes Ende bearbeitbar. Liegen Beginn und Ende vor, erscheinen automatisch die verbleibenden Monate schreibgeschützt. Die reguläre Laufzeit bleibt gespeichert."],"vat_rate":["Mehrwertsteuer (%):",""],"base_price_net":["Grundpreis pro Jahr:",""],"purchase_price_net":["Arbeitspreis pro kWh:",""],"monthly_advance":["Monatlicher Abschlag:",""],"base_price_includes_vat":["Grundpreis inklusive Mehrwertsteuer:",""],"purchase_price_includes_vat":["Arbeitspreis inklusive Mehrwertsteuer:",""],"monthly_advance_includes_vat":["Abschlag inklusive Mehrwertsteuer:",""],"service_location":["Verbrauchs-/Einspeisestelle:",""]}},
    "options.setup_contract_feed_in": {"title":"Einspeisevertrag","body":"Einspeisevertrag erfassen. Ein zuvor ausgewählter bestehender Vertrag wird mit seinen gespeicherten Werten angezeigt und unverändert wiederverwendet.","menu":{},"fields":{"contract_name":["Vertragsname:",""],"provider":["Anbieter:",""],"contract_number":["Vertragsnummer:",""],"contract_start":["Vertragsbeginn:",""],"contract_end":["Vertragsende:",""],"billing_period_start":["Beginn Abrechnungszeitraum:",""],"billing_period_months":["Abrechnungszeitraum - Laufzeit (Monate):","Ohne festes Ende bearbeitbar. Liegen Beginn und Ende vor, erscheinen automatisch die verbleibenden Monate schreibgeschützt. Die reguläre Laufzeit bleibt gespeichert."],"vat_rate":["Mehrwertsteuer (%):",""],"base_price_net":["Grundpreis pro Jahr:",""],"feed_in_price_net":["Einspeisevergütung pro kWh:",""],"feed_in_monthly_advance":["Monatliche Einspeisezahlung:",""],"base_price_includes_vat":["Grundpreis inklusive Mehrwertsteuer:",""],"feed_in_price_includes_vat":["Einspeisevergütung inklusive Mehrwertsteuer:",""],"monthly_advance_includes_vat":["Einspeisezahlung inklusive Mehrwertsteuer:",""],"service_location":["Verbrauchs-/Einspeisestelle:",""]}},
    "options.setup_meter_mode": {"title":"Physische Zähler","body":"Ein bidirektionaler Zähler kann Verbrauch und Einspeisung erfassen. Alternativ können zwei getrennte physische Zähler eingerichtet werden.","menu":{},"fields":{"meter_mode":["Zähleranordnung:",""]}},
    "options.setup_meter": {"title":"Stromzähler konfigurieren – Automatische Zählerablesung","body":"Lege die Zählernummer, Erfassungsart und Anfangszählerstände fest. Bei automatischer Erfassung wähle die passenden Messwert-Entitäten.","menu":{},"fields":{"name":["Zählername:",""],"meter_number":["Zählernummer:",""],"consumption_entity":["Entität Zählerstand Verbrauch:",""],"previous_consumption_reading":["Zählerstand Abrechnungsbeginn Verbrauch (kWh):",""],"consumption_power_entity":["Entität aktuelle Verbrauchsleistung:",""],"feed_in_entity":["Entität Zählerstand Einspeisung:",""],"previous_feed_in_reading":["Zählerstand Abrechnungsbeginn Einspeisung (kWh):",""],"feed_in_power_entity":["Entität aktuelle Einspeiseleistung:",""],"feed_in_directions":["Himmelsrichtungen der Einspeisung:",""],"exchange_end_consumption":["Endzählerstand Verbrauch (kWh):",""],"exchange_end_consumption_manual":["Endzählerstand Verbrauch manuell festgelegt:",""],"exchange_end_feed_in":["Endzählerstand Einspeisung (kWh):",""],"exchange_end_feed_in_manual":["Endzählerstand Einspeisung manuell festgelegt:",""],"consumption_manual":["Verbrauch manuell erfassen:",""],"feed_in_manual":["Einspeisung manuell erfassen:",""],"consumption_auto":["Verbrauch automatisch erfassen:",""],"feed_in_auto":["Einspeisung automatisch erfassen:",""]}},
    "options.setup_summary": {"title":"Einrichtung prüfen","body":"Bitte prüfe die Zusammenfassung. Bis zum Klick auf Fertigstellen wurden keine Daten gespeichert.","menu":{},"fields":{}},
    "options.period_reset_history": {"title":"Rücksetzungshistorie","body":"Dokumentiert die letzten Rücksetzungen je Zähler und Messrichtung mit Zeitpunkt, gemeinsamem Referenzzählerstand und Status. Die Werte sind schreibgeschützt.","menu":{},"fields":{"history":["Rücksetzungshistorie:",""]}},
    "options.setup_wizard_contracts": {"title":"Vertragsauswahl","body":"Wähle nur die dazugehörigen vorhandenen Verträge aus. Wenn ein benötigter Vertrag fehlt, lege ihn zuerst unter „Vertragsdaten“ an und starte den Assistenten erneut.","menu":{},"fields":{"existing_consumption_contract_id":["Verbrauchsvertrag:",""],"existing_feed_in_contract_id":["Einspeisungsvertrag:",""]}},
    "options.meter_exchange_config": {"title":"Neuen Zähler in Betrieb nehmen","body":"Gib die Anfangszählerstände des neuen und die Endzählerstände des alten Zählers an. Der alte Zähler bleibt bis zur Bestätigung aktiv.","menu":{},"fields":{"new_previous_consumption_reading":["Anfangszählerstand Verbrauch (kWh):",""],"old_consumption_end_reading":["Endzählerstand alter Verbrauchszähler (kWh):",""],"new_previous_feed_in_reading":["Anfangszählerstand Einspeisung (kWh):",""],"old_feed_in_end_reading":["Endzählerstand alter Einspeisezähler (kWh):",""]}},
    "options.settlement_view_result": {"title":"Gespeicherte Abrechnung","body":"Prüfe die ausgewählte Abrechnung.","menu":{},"fields":{}},
    "options.settlement_delete": {"title":"Abrechnungen löschen","body":"Wähle eine oder mehrere gespeicherte Abrechnungen. Berechnete abgeschlossene Jahresabrechnungen können nur storniert werden.","menu":{},"fields":{"settlement_ids":["Zu löschende Abrechnungen:",""]}},
    "options.settlement_delete_confirm": {"title":"Löschung bestätigen","body":"Folgende Abrechnungen werden gelöscht:","menu":{},"fields":{"confirm":["Löschen bestätigen",""]}},
    "options.setup_exchange_predecessor": {"title":"Zählertausch vorbereiten","body":"Wähle den aktiven Vorgängerzähler.","menu":{},"fields":{"replacement_for_meter_id":["Zu ersetzender aktiver Zähler:",""]}},
    "options.booking_select": {"title":"Buchung auswählen","body":"Wähle die Buchung aus, die bearbeitet oder gelöscht werden soll.","menu":{},"fields":{"selected":["Buchung auswählen:",""]}},
    "options.booking_delete_confirm": {"title":"Buchung löschen","body":"Soll folgende Buchung aus der laufenden Berechnung entfernt werden? Die ursprüngliche Buchung bleibt im Änderungsprotokoll erhalten.","menu":{},"fields":{"confirm":["Ich bestätige das Löschen",""]}},
    "options.settlement_create_period": {"title":"Abrechnungsart","body":"Wähle eine Zwischenabrechnung für den laufenden oder eine Jahresabrechnung für den vergangenen Zeitraum.","menu":{},"fields":{"settlement_type":["Abrechnungsart:",""]}},
    "options.meter_delete_confirm": {"title":"Zähler löschen bestätigen","body":"Bei Zählern mit Vertragshistorie gib den ersten Tag ohne Zuordnung und die Endzählerstände an. Der Zähler wird archiviert, nicht gelöscht.","menu":{},"fields":{"confirm":["Ich bestätige das Löschen des Zählers",""],"assignment_retirement_date":["Erster Tag ohne Zuordnung:",""],"assignment_consumption_reading":["Endzählerstand Verbrauch:",""],"assignment_feed_in_reading":["Endzählerstand Einspeisung:",""]}},
    "options.settlement_create_confirm": {"title":"Jahresabrechnung","body":"Prüfe die Angaben und speichere die Abrechnung mit Fertigstellen.","menu":{},"fields":{}},
    "options.settlement_create_interim": {"title":"Zwischenabrechnung","body":"Wähle einen Stichtag bis einschließlich heute.","menu":{},"fields":{"period_end":["Stichtag:",""]}},
    "options.settlement_readings": {"title":"Zählerstände bestätigen","body":"Prüfe die Zählerstände für den angegebenen Zeitraum. Ergänze fehlende belegte Werte.","menu":{},"fields":{"consumption_opening":["Verbrauch – Anfangszählerstand (kWh):",""],"consumption_current":["Verbrauch – Aktueller Zählerstand (kWh):",""],"consumption_closing":["Verbrauch – Endzählerstand (kWh):",""],"consumption_changes":["Verbrauch – Zählerstände bei Tarifwechsel (kWh):",""],"feed_in_opening":["Einspeisung – Anfangszählerstand (kWh):",""],"feed_in_current":["Einspeisung – Aktueller Zählerstand (kWh):",""],"feed_in_closing":["Einspeisung – Endzählerstand (kWh):",""],"feed_in_changes":["Einspeisung – Zählerstände bei Tarifwechsel (kWh):",""]}},
    "options.settlement_readings_next": {"title":"Zählerstände bestätigen","body":"Prüfe die Zählerstände des nächsten Zählers.","menu":{},"fields":{"consumption_opening":["Verbrauch – Anfangszählerstand (kWh):",""],"consumption_current":["Verbrauch – Aktueller Zählerstand (kWh):",""],"consumption_closing":["Verbrauch – Endzählerstand (kWh):",""],"consumption_changes":["Verbrauch – Zählerstände bei Tarifwechsel (kWh):",""],"feed_in_opening":["Einspeisung – Anfangszählerstand (kWh):",""],"feed_in_current":["Einspeisung – Aktueller Zählerstand (kWh):",""],"feed_in_closing":["Einspeisung – Endzählerstand (kWh):",""],"feed_in_changes":["Einspeisung – Zählerstände bei Tarifwechsel (kWh):",""]}},
    "options.meter_exchange_unavailable": {"title":"Zählertausch","body":"Für den Zählertausch benötigst du einen aktiven Zähler und mindestens einen vorbereiteten, kompatiblen Austauschzähler.","menu":{},"fields":{}},
    "options.vm_notice": {"title":"Vorgang nicht verfügbar","body":"Die Voraussetzungen sind nicht erfüllt. Gehe zurück.","menu":{},"fields":{}},
    "options.setup_wizard_directions": {"title":"Messrichtungen","body":"Wähle die Messrichtungen für den neuen logischen Zähler.","menu":{},"fields":{"directions":["Messrichtungen:",""]}},
    "options.meter_delete_success": {"title":"Zähler erfolgreich gelöscht","body":"Der Zähler wurde aus der aktiven Konfiguration entfernt. Eine vorhandene gespeicherte Vertragshistorie bleibt erhalten.","menu":{},"fields":{}},
    "options.contract_delete_success": {"title":"Vertrag erfolgreich gelöscht","body":"Vertrag erfolgreich gelöscht","menu":{},"fields":{}},
    "options.data_reset_success": {"title":"Zurücksetzen erfolgreich","body":"Die ausgewählten Datenbereiche wurden erfolgreich zurückgesetzt.","menu":{},"fields":{}},
    "options.automatic_settlement": {"title":"Automatische Abrechnung","body":"Der VerbrauchsMonitor erstellt und archiviert Abrechnungen automatisch am Ende des jeweiligen Abrechnungszeitraums. Vorbereitung der Abrechnung","menu":{},"fields":{}},
    "options.database_backup": {"title":"Datenbank-Backup","body":"Erstelle eine lokale Datenbanksicherung oder entferne eine nicht mehr benötigte Sicherung.","menu":{"database_backup_create":"Datenbank-Backup erstellen","database_backup_delete":"Datenbank-Backup löschen"},"fields":{}},
    "options.database_backup_create": {"title":"Datenbank-Backup erstellen","body":"Die Datenbank wird optimiert und als nummeriertes Backup gesichert.","menu":{},"fields":{}},
    "options.database_backup_delete": {"title":"Datenbank-Backup löschen","body":"Wähle das Backup aus, das du löschen möchtest.","menu":{},"fields":{"backup":["Datenbank-Backup:",""]}},
    "options.database_backup_empty": {"title":"Datenbank-Backup löschen","body":"Es sind keine manuellen Backups vorhanden.","menu":{},"fields":{}},
    "options.database_backup_delete_confirm": {"title":"Backup löschen bestätigen","body":"Möchtest du folgendes Datenbank-Backup wirklich löschen?","menu":{},"fields":{"confirm":["Ich bestätige das Löschen des Backups",""]}},
    "options.database_backup_success": {"title":"Backup erstellt","body":"Die Datenbank wurde erfolgreich optimiert und gesichert. Integritätsprüfung: OK","menu":{},"fields":{}},
    "options.database_backup_delete_success": {"title":"Backup gelöscht","body":"Das Backup wurde gelöscht:","menu":{},"fields":{}},
    "options.setup_exchange_success": {"title":"Zähler erfolgreich angelegt","body":"Der Ersatz-Zähler ist vorbereitet. Der tatsächliche Wechsel erfolgt separat.","menu":{},"fields":{}},
    "options.contract_save_success": {"title":"Vertrag gespeichert","body":"Der Vertrag wurde erfolgreich gespeichert.","menu":{},"fields":{}},
    "options.meter_exchange_success": {"title":"Zählertausch abgeschlossen","body":"Der Zählertausch wurde gespeichert und die Datenbankzuordnung überprüft.","menu":{},"fields":{}},
    "options.reading_correction_select": {"title":"Zählerstände korrigieren – Schritt 1 von 3","body":"Wähle einen abgeschlossenen Zählertausch.","menu":{},"fields":{"exchange":["Abgeschlossener Zählertausch:",""]}},
    "options.reading_correction_empty": {"title":"Keine korrigierbaren Zählerwechsel","body":"Es ist kein abgeschlossener Zählertausch mit eindeutig zugeordneten Messabschnitten vorhanden.","menu":{},"fields":{}},
    "options.reading_correction_edit": {"title":"Zählerstände korrigieren – Schritt 2 von 3","body":"Abrechnungsbeginn ist ein logischer Referenzstand, nicht zwingend der physische Einbaustand. Nur tatsächliche Korrekturen eintragen.","menu":{},"fields":{"old_consumption_end":["Endzählerstand alter Zähler – Verbrauch (kWh):",""],"new_consumption_start":["Anfangszählerstand neuer Zähler – Verbrauch (kWh):",""],"consumption_billing_start":["Zählerstand aktueller Abrechnungsbeginn – Verbrauch (kWh):",""],"consumption_historical_start":["Historischer Referenzstand – Verbrauch (kWh):",""],"old_feed_in_end":["Endzählerstand alter Zähler – Einspeisung (kWh):",""],"new_feed_in_start":["Anfangszählerstand neuer Zähler – Einspeisung (kWh):",""],"feed_in_billing_start":["Zählerstand aktueller Abrechnungsbeginn – Einspeisung (kWh):",""],"feed_in_historical_start":["Historischer Referenzstand – Einspeisung (kWh):",""],"reason":["Begründung der Korrektur:",""]}},
    "options.reading_correction_confirm": {"title":"Zählerstandskorrektur prüfen – Schritt 3 von 3","body":"Die Korrektur wird dauerhaft historisiert. Neue Abrechnungen verwenden die korrigierten Werte.","menu":{},"fields":{"confirm_correction":["Angaben geprüft – Korrektur bestätigen",""]}},
    "options.reading_correction_success": {"title":"Zählerstände korrigiert","body":"Die Korrektur wurde dauerhaft gespeichert und die Datenbankzuordnung überprüft.","menu":{},"fields":{}},
    "options.booking_select_delete": {"title":"Buchung löschen","body":"Wähle die Buchung aus, die gelöscht werden soll.","menu":{},"fields":{"selected":["Zu löschende Buchung:",""]}},
    "options.booking_select_edit": {"title":"Buchung bearbeiten","body":"Wähle die Buchung aus, die bearbeitet werden soll.","menu":{},"fields":{"selected":["Zu bearbeitende Buchung:",""]}},
    "options.meter_assignment_boundary": {"title":"Vertragswechsel dokumentieren","body":"Gib den belegten Stichtag und Zählerstand an. Der bisherige Vertrag endet am Vortag.","menu":{},"fields":{"assignment_consumption_date":["Stichtag Verbrauch:",""],"assignment_consumption_reading":["Zählerstand Verbrauch am Stichtag (kWh):",""],"assignment_feed_in_date":["Stichtag Einspeisung:",""],"assignment_feed_in_reading":["Zählerstand Einspeisung am Stichtag (kWh):",""]}},
    "options.meter_assignment_success": {"title":"Vertragszuordnung gespeichert","body":"Die Vertragszuordnung und ihre Änderungshistorie wurden gespeichert. Bisherige Messwerte und Zahlungen bleiben erhalten.","menu":{},"fields":{}},
    "options.contract_delete_mode": {"title":"Vertrag löschen","body":"Wähle aus, wie der Vertrag gelöscht werden soll.","menu":{},"fields":{"delete_mode":["Aktion:",""]}},
    "options.contract_purge_confirm": {"title":"Vertrag endgültig löschen","body":"Sämtliche ausschließlich diesem Vertrag zugeordneten Daten werden dauerhaft gelöscht. Dieser Vorgang kann nicht rückgängig gemacht werden.","menu":{},"fields":{"confirm_text":["Bestätigung:",""]}},
    "options.meter_reading_select": {"title":"Zähler für manuelle Zählerstände auswählen","body":"Wähle den Zähler und die Messrichtung.","menu":{},"fields":{"selected":["Zähler, Vertrag und Abrechnungsbereich:",""]}},
    "options.meter_reading_value": {"title":"Zählerstand manuell eintragen","body":"Bei aktueller Ablesung ist keine Uhrzeit erforderlich. Frühere Ablesungen benötigen die tatsächliche Uhrzeit.","menu":{},"fields":{"reading_date":["Datum:",""],"specify_time":["Tatsächliche Uhrzeit angeben:",""],"reading_time":["Uhrzeit:",""],"reading":["Zählerstand (kWh):",""]}},
    "options.meter_reading_list": {"title":"Manuell eingetragene Zählerstände anzeigen","body":"Hier siehst Du die manuell erfassten Zählerstände.","menu":{},"fields":{"page_action":["Seitennavigation:",""]}},
    "options.meter_reading_saved": {"title":"Manueller Zählerstand gespeichert","body":"Die Änderung des manuell eingetragenen Zählerstands wurde in der Historie gespeichert.","menu":{},"fields":{}},
    "options.automatic_reading_select": {"title":"Zähler für automatische Zählerstände auswählen","body":"Angezeigt werden nachweislich zugeordnete Messwerte aus Journal, SQLite und HA-Recorder. HA-Quell- und Recorder-Daten bleiben unverändert.","menu":{},"fields":{"selected":["Zähler, Vertrag und Abrechnungsbereich:",""]}},
    "options.automatic_reading_target": {"title":"Automatisch erfassten Zählerstand auswählen","body":"Wähle den automatisch erfassten Zählerstand für die gewünschte Aktion.","menu":{},"fields":{"target_id":["Automatisch erfasster Zählerstand:",""]}},
    "options.automatic_reading_correct": {"title":"Automatisch erfassten Zählerstand korrigieren","body":"Trage den belegten korrigierten Zählerstand ein.","menu":{},"fields":{"reading":["Neuer Zählerstand (kWh):",""]}},
    "options.automatic_reading_delete": {"title":"Automatisch erfassten Zählerstand löschen","body":"Diesen Zählerstand löschen?","menu":{},"fields":{"confirm":["Löschen bestätigen",""]}},
    "options.automatic_reading_list": {"title":"Automatisch erfasste Zählerstände anzeigen","body":"Hier siehst Du die verfügbaren Messwerte des gewählten Zeitraums.","menu":{},"fields":{"page_action":["Seitennavigation:",""]}},
    "options.automatic_reading_saved": {"title":"Automatischer Zählerstand gespeichert","body":"Die Änderung wurde im lokalen Journal gespeichert. Der ursprüngliche Messwert und archivierte Abrechnungen bleiben erhalten.","menu":{},"fields":{}},
    "options.meter_reading_target": {"title":"Manuell eingetragenen Zählerstand auswählen","body":"Wähle den manuell erfassten Zählerstand für die gewünschte Aktion.","menu":{},"fields":{"target_id":["Manuell eingetragener Zählerstand:",""]}},
    "options.meter_reading_correct": {"title":"Manuell eingetragenen Zählerstand korrigieren","body":"Trage den belegten korrigierten Zählerstand ein.","menu":{},"fields":{"reading":["Neuer Zählerstand (kWh):",""]}},
    "options.meter_reading_delete": {"title":"Manuell eingetragenen Zählerstand löschen","body":"Diesen Zählerstand löschen?","menu":{},"fields":{"confirm":["Löschen bestätigen",""]}},
    "options.automatic_reading_date": {"title":"Zeitraum für automatische Zählerstände auswählen","body":"Wähle den Zeitraum aus, für den Du die verfügbaren automatischen Zählerstände anzeigen möchtest.","menu":{},"fields":{"from_date":["Von:",""],"to_date":["Bis:",""]}},
    "options.meter_assignment_select": {"title":"Zähler und Abrechnungsbereich auswählen","body":"Wähle die bestehende Zuordnung, die Du ändern möchtest.","menu":{},"fields":{"selected":["Zähler · Abrechnungsbereich · aktueller Vertrag:",""]}},
    "options.meter_assignment_target": {"title":"Zielvertrag auswählen","body":"Es werden nur passende, vom bisherigen Vertrag abweichende Verträge angeboten.","menu":{},"fields":{"target_contract":["Neuer Vertrag:",""]}},
    "options.meter_assignment_correction": {"title":"Falsche Vertragszuordnung korrigieren","body":"Korrigiere eine ursprünglich falsche Zuordnung rückwirkend. Zählerstände und archivierte Abrechnungen bleiben unverändert.","menu":{},"fields":{"confirm":["Rückwirkende Korrektur bestätigen",""]}},
    "options.settlement_cancel": {"title":"Jahresabrechnung stornieren","body":"Die ursprüngliche Abrechnung bleibt mit ihrer Nummer und allen Beträgen erhalten und wird als storniert gekennzeichnet. Buchungen, laufende Abrechnungs- und Kalenderperioden werden nicht verändert.","menu":{},"fields":{"settlement_id":["Abrechnung:",""],"reason":["Grund der Stornierung:",""],"confirm":["Stornierung bestätigen",""]}},
    "options.settlement_reopen": {"title":"Stornierte Jahresabrechnung wieder öffnen","body":"Öffne eine stornierte Abrechnung für eine manuelle Ersatzabrechnung. Erstelle sie anschließend über Abrechnung erstellen für denselben Zeitraum.","menu":{},"fields":{"settlement_id":["Abrechnung:",""],"confirm":["Wiederöffnung bestätigen",""]}},
    "options.settlement_split": {"title":"Jahresabrechnung in zwei Zeiträume aufteilen","body":"Wähle eine wieder geöffnete Abrechnung und den ersten Tag des zweiten Teilzeitraums. Vollständige physische Zählerwechsel sind zulässig; datierte Vertragszuordnungswechsel werden noch nicht unterstützt.","menu":{},"fields":{"settlement_id":["Abrechnung:",""],"split_day":["Teilungsstichtag:",""]}},
    "options.settlement_split_readings": {"title":"Zählerstände am Teilungsstichtag","body":"Ein vorhandener Tarifgrenzwert darf nicht geändert werden.","menu":{},"fields":{"readings":["Zählerstände (kWh):",""]}},
    "options.settlement_split_confirm": {"title":"Aufteilung bestätigen","body":"Die ursprüngliche Abrechnung bleibt storniert erhalten. Beide Teilabrechnungen werden gemeinsam gespeichert.","menu":{},"fields":{"confirm":["Aufteilung bestätigen",""]}},
    "options.setup_meter_manual": {"title":"Stromzähler konfigurieren – Manuelle Zählerablesung","body":"Lege die Zählernummer, Erfassungsart und Anfangszählerstände fest. Bei automatischer Erfassung wähle die passenden Messwert-Entitäten.","menu":{},"fields":{"name":["Zählername:",""],"meter_number":["Zählernummer:",""],"consumption_entity":["Entität Zählerstand Verbrauch:",""],"previous_consumption_reading":["Zählerstand Abrechnungsbeginn Verbrauch (kWh):",""],"consumption_power_entity":["Entität aktuelle Verbrauchsleistung:",""],"feed_in_entity":["Entität Zählerstand Einspeisung:",""],"previous_feed_in_reading":["Zählerstand Abrechnungsbeginn Einspeisung (kWh):",""],"feed_in_power_entity":["Entität aktuelle Einspeiseleistung:",""],"feed_in_directions":["Himmelsrichtungen der Einspeisung:",""],"exchange_end_consumption":["Endzählerstand Verbrauch (kWh):",""],"exchange_end_consumption_manual":["Endzählerstand Verbrauch manuell festgelegt:",""],"exchange_end_feed_in":["Endzählerstand Einspeisung (kWh):",""],"exchange_end_feed_in_manual":["Endzählerstand Einspeisung manuell festgelegt:",""],"consumption_manual":["Verbrauch manuell erfassen:",""],"feed_in_manual":["Einspeisung manuell erfassen:",""],"consumption_auto":["Verbrauch automatisch erfassen:",""],"feed_in_auto":["Einspeisung automatisch erfassen:",""]}},
    "options.topology_exchange": {"title":"Physische Zähler wechseln","body":"Wähle die bisherigen physischen Zähler und die Anzahl neuer Zähler. Die logischen Abrechnungsbereiche bleiben erhalten.","menu":{},"fields":{"selected_groups":["Bisherige physische Zähler:",""],"replacement_count":["Anzahl neuer physischer Zähler:",""],"exchange_date":["Datum:",""],"exchange_time":["Uhrzeit:",""]}},
    "options.topology_exchange_readings": {"title":"Neue Zähler konfigurieren","body":"Gib die tatsächlich abgelesenen Wechselwerte ein. Wähle je Richtung die Erfassungsart.","menu":{},"fields":{"combined_number":["Neue Zählernummer:",""],"consumption_number":["Neue Zählernummer – Verbrauch:",""],"feed_in_number":["Neue Zählernummer – Einspeisung:",""],"consumption_closing":["Verbrauch – Alter Endzählerstand (kWh):",""],"consumption_opening":["Verbrauch – Neuer Anfangszählerstand (kWh):",""],"consumption_manual":["Verbrauch – Manuelle Erfassung:",""],"consumption_entity":["Verbrauch – Automatische Messquelle:",""],"feed_in_closing":["Einspeisung – Alter Endzählerstand (kWh):",""],"feed_in_opening":["Einspeisung – Neuer Anfangszählerstand (kWh):",""],"feed_in_manual":["Einspeisung – Manuelle Erfassung:",""],"feed_in_entity":["Einspeisung – Automatische Messquelle:",""],"consumption_power_entity":["Verbrauch – Optionale Leistungsentität:",""],"feed_in_power_entity":["Einspeisung – Optionale Leistungsentität:",""],"consumption_target_contract":["Verbrauch – Neuer Vertrag (optional):",""],"feed_in_target_contract":["Einspeisung – Neuer Vertrag (optional):",""],"consumption_2_number":["Neue Zählernummer – Verbrauch 2:",""],"consumption_2_closing":["Verbrauch 2 – Alter Endzählerstand (kWh):",""],"consumption_2_opening":["Verbrauch 2 – Neuer Anfangszählerstand (kWh):",""],"consumption_2_manual":["Verbrauch 2 – Manuelle Erfassung:",""],"consumption_2_entity":["Verbrauch 2 – Automatische Messquelle:",""],"consumption_2_power_entity":["Verbrauch 2 – Optionale Leistungsentität:",""],"consumption_2_target_contract":["Verbrauch 2 – Neuer Vertrag (optional):",""],"feed_in_2_number":["Neue Zählernummer – Einspeisung 2:",""],"feed_in_2_closing":["Einspeisung 2 – Alter Endzählerstand (kWh):",""],"feed_in_2_opening":["Einspeisung 2 – Neuer Anfangszählerstand (kWh):",""],"feed_in_2_manual":["Einspeisung 2 – Manuelle Erfassung:",""],"feed_in_2_entity":["Einspeisung 2 – Automatische Messquelle:",""],"feed_in_2_power_entity":["Einspeisung 2 – Optionale Leistungsentität:",""],"feed_in_2_target_contract":["Einspeisung 2 – Neuer Vertrag (optional):",""]}},
    "options.topology_exchange_confirm": {"title":"Zählertausch bestätigen","body":"Die logischen Zähler und Buchungen bleiben erhalten. Prüfe die ausgewählten Zähler- und Vertragswechsel.","menu":{},"fields":{"confirm":["Zählertausch bestätigen",""]}},
    "options.source_switch": {"title":"Erfassungsart oder Messquelle wechseln","body":"Wähle den Zählerstand. Der physische Zähler und die Vertragszuordnung bleiben unverändert.","menu":{},"fields":{"selected":["Zählerstand:",""]}},
    "options.source_switch_mode": {"title":"Neue Erfassungsart auswählen","body":"Wähle die neue Erfassungsart.","menu":{},"fields":{"mode":["Erfassungsart:",""]}},
    "options.source_switch_boundary": {"title":"Wechselmesswert erfassen","body":"Die neue Quelle muss denselben physischen Zählerstand liefern. Bei manueller Erfassung gib den tatsächlichen Messwert und Messzeitpunkt ein.","menu":{},"fields":{"reading":["Zählerstand (kWh):",""],"measured_at":["Messzeitpunkt:",""],"source_entity":["Neue Messquelle:",""]}},
    "options.source_switch_confirm": {"title":"Erfassungswechsel bestätigen","body":"Bestätige, dass weiterhin derselbe physische Zählerstand erfasst wird.","menu":{},"fields":{"confirm":["Erfassungswechsel bestätigen",""]}},
    "options.source_switch_success": {"title":"Erfassungswechsel gespeichert","body":"Die Messquelle wurde gewechselt. Bestehende Buchungen und Abrechnungen bleiben erhalten.","menu":{},"fields":{}},
    "options.contract_archive_success": {"title":"Vertrag archiviert","body":"Der Vertrag wurde archiviert. Die Historie bleibt erhalten.","menu":{},"fields":{}},
    "options.booking_allocation_select": {"title":"Zahlung aufteilen oder Zuordnung korrigieren","body":"Wähle die ursprüngliche Buchung. Originalbetrag und Zahlungsdatum bleiben in der Historie erhalten.","menu":{},"fields":{"selected":["Ursprüngliche Buchung:",""]}},
    "options.booking_allocation_share": {"title":"Zahlungsanteil erfassen","body":"Gib den belegten Zahlungsanteil ein. Bei einer Zuordnungskorrektur gib den gesamten Betrag ein.","menu":{},"fields":{"target":["Abrechnungsbereich und Vertrag:",""],"amount":["Anteil in Euro:",""]}},
    "options.booking_allocation_confirm": {"title":"Zahlungszuordnung bestätigen","body":"Die ursprüngliche Buchung bleibt in der Historie und wird nicht erneut berechnet. Archivierte Abrechnungen bleiben unverändert.","menu":{},"fields":{"evidence":["Nachweis (z. B.",""],"confirm":["Ich bestätige die belegte Zuordnung.",""]}},
    "options.logical_topology": {"title":"Logische Abrechnungsbereiche ändern","body":"Wähle einen Bereich zum Aufteilen oder zwei zum Zusammenführen. Die bisherige Historie bleibt erhalten.","menu":{},"fields":{"selected_meters":["Bisherige Abrechnungsbereiche:",""],"effective_date":["Stichtag (00:00 Uhr):",""]}},
    "options.logical_topology_readings": {"title":"Abrechnungsbereiche – Schritt 1 von 2","body":"Ergänze die belegten Endstände und den Grund der Änderung.","menu":{},"fields":{"evidence":["Beleg der Änderung und Zählerstände:",""],"shared_finance":["Zeitabhängige Mitgliedschaft gemeinsamer Abschläge bestätigen:",""],"old_1_consumption":["Bisheriger Bereich 1 – Verbrauch Endstand (kWh):",""],"old_1_feed_in":["Bisheriger Bereich 1 – Einspeisung Endstand (kWh):",""],"old_2_consumption":["Bisheriger Bereich 2 – Verbrauch Endstand (kWh):",""],"old_2_feed_in":["Bisheriger Bereich 2 – Einspeisung Endstand (kWh):",""]}},
    "options.logical_topology_confirm": {"title":"Änderung bestätigen","body":"Die bisherigen Bereiche werden beendet. Die neuen Bereiche beginnen am Stichtag; bisherige Zahlungen und Abrechnungen bleiben unverändert.","menu":{},"fields":{"confirm":["Änderung bestätigen",""]}},
    "options.logical_topology_success": {"title":"Änderung abgeschlossen","body":"Die neuen Abrechnungsbereiche und historischen Grenzen wurden gespeichert und geprüft.","menu":{},"fields":{}},
    "options.settlement_batch": {"title":"Zählerstände mehrerer Jahresabrechnungen korrigieren","body":"Wähle lückenlos aufeinanderfolgende vollständige Jahresabrechnungen, auch unterschiedlicher Verträge. Eindeutige Messregister und übereinstimmende bisherige Grenzablesungen sind erforderlich.","menu":{},"fields":{"settlement_ids":["Abrechnungen:",""],"reason":["Grund und Nachweis:",""]}},
    "options.settlement_batch_readings": {"title":"Belegte Stichtagszählerstände","body":"Gib die belegten Zählerstände in der angezeigten Reihenfolge ein, getrennt durch Semikolon. Unveränderte Grenzwerte behalten ihren bisherigen Wert.","menu":{},"fields":{"readings":["Zählerstände (kWh):",""]}},
    "options.settlement_batch_confirm": {"title":"Korrektur bestätigen","body":"Alle Ersatzabrechnungen werden gemeinsam gespeichert. Originalabrechnungen, Tarife, Buchungen und laufende Referenzen bleiben erhalten.","menu":{},"fields":{"confirm":["Belegte Korrektur bestätigen",""]}},
    "options.historical_repair": {"title":"Historische Zuordnung korrigieren","body":"Wähle eine widersprüchliche Zuordnung, eine historische Registergruppe, eine doppelte Register-ID oder eine archivierte Abrechnungsgrenze.","menu":{},"fields":{"selected":["Zuordnung:",""]}},
    "options.historical_repair_boundary": {"title":"Historische Vertragsgrenze","body":"Gib das belegte Datum sowie End- und Anfangsstand ein. Ohne physischen Wechsel müssen beide Zählerstände gleich sein.","menu":{},"fields":{"boundary_date":["Stichtag:",""],"closing":["Endstand (kWh):",""],"opening":["Anfangsstand (kWh):",""],"contract_id":["Bisheriger Vertrag:",""]}},
    "options.historical_repair_register": {"title":"Historische Registergruppe","body":"Wähle ausschließlich die nachweislich zu demselben physischen Gerät gehörenden Register. Wähle entweder aktive oder ausgebaute Register, nicht beides.","menu":{},"fields":{"segment_ids":["Register:",""]}},
    "options.historical_repair_evidence": {"title":"Nachweis erfassen","body":"Gib die Belegreferenz und den Grund der Korrektur ein. Ohne eindeutige historische Nachweise darf die Zuordnung nicht geändert werden.","menu":{},"fields":{"reason":["Grund und Nachweis:",""]}},
    "options.historical_repair_confirm": {"title":"Korrektur bestätigen","body":"Prüfe die Angaben. Originalabrechnungen, tatsächliche Zahlungen und erfasste Messwerte bleiben erhalten.","menu":{},"fields":{"confirm":["Belegte Korrektur bestätigen",""]}},
    "options.historical_repair_coordinated": {"title":"Archivierte Abrechnungsgrenze korrigieren","body":"Gib das belegte Grenzdatum und den Grenzstand ein. Bei einer äußeren Grenze gib zusätzlich den belegten aktuellen Stand ein.","menu":{},"fields":{"new_date":["Korrigiertes Datum:",""],"reading":["Grenzstand (kWh):",""],"current_reading":["Belegter aktueller Stand (kWh):",""],"adjust_period_plan":["Vertragsperiodenplan gleichzeitig korrigieren:",""],"contract_start":["Vertragsbeginn:",""],"billing_period_start":["Abrechnungsbeginn:",""],"contract_end":["Vertragsende:",""],"billing_period_months":["Abrechnungszeitraum - Laufzeit (Monate):","Ohne festes Ende bearbeitbar. Liegen Beginn und Ende vor, erscheinen automatisch die verbleibenden Monate schreibgeschützt. Die reguläre Laufzeit bleibt gespeichert."]}},
    "options.booking_batch_select": {"title":"Zahlungen zur gemeinsamen Korrektur auswählen","body":"Wähle mindestens zwei ursprüngliche Zahlungen. Vor der abschließenden Bestätigung wird keine Buchung geändert.","menu":{},"fields":{"selected":["Ursprüngliche Zahlungen:",""]}},
    "options.booking_batch_evidence": {"title":"Zahlungszuordnung belegen","body":"Dokumentiere den Nachweis der Zahlungszuordnung.","menu":{},"fields":{"evidence":["Nachweis:",""]}},
    "options.booking_batch_confirm": {"title":"Alle Zahlungskorrekturen bestätigen","body":"Alle Zuordnungen werden gemeinsam oder keine gespeichert. Ursprüngliche Zahlungen und bestehende Archivabrechnungen bleiben erhalten.","menu":{},"fields":{"confirm":["Ich bestätige alle belegten Zuordnungen.",""]}},
    "options.settlement_epoch": {"title":"Historische Registerkorrektur","body":"Wähle die vollständige Jahresabrechnung und dokumentiere den Grund. Die ursprüngliche Abrechnung und die laufenden Zähler bleiben unverändert.","menu":{},"fields":{"settlement_id":["Abrechnung:",""],"reason":["Grund der Korrektur:",""],"revision_mode":["Art der Korrektur:",""],"add_archive":["Anschließend weitere Abrechnung vormerken:",""]}},
    "options.settlement_epoch_event": {"title":"Registerereignis dokumentieren","body":"Gib Zeitpunkte im ISO-Format mit UTC-Abweichung an (z. B.","menu":{},"fields":{"segment_id":["Physisches Messregister:",""],"kind":["Ereignisart:",""],"start_at":["Zeitpunkt vor dem Ereignis:",""],"end_at":["Zeitpunkt danach (bei Bedarf):",""],"before":["Zählerstand vorher (kWh):",""],"after":["Zählerstand nachher (kWh):",""],"modulus":["Registerumfang (nur Überlauf, kWh):",""],"wraps":["Anzahl Überläufe (nur Überlauf):",""],"evidence":["Nachweis des Ereignisses:",""],"add_another":["Weiteres Ereignis hinzufügen:",""]}},
    "options.settlement_epoch_confirm": {"title":"Registerkorrektur bestätigen","body":"Prüfe die korrigierten Energiemengen, Salden und Nachweise. Alle Ersatzabrechnungen werden erst nach gemeinsamer Bestätigung gespeichert.","menu":{},"fields":{"confirm":["Belegte Korrektur bestätigen",""]}},
    "options.meter_epoch_select": {"title":"Messjournal auswählen","body":"Wähle die eindeutige physische Installation.","menu":{},"fields":{"selected":["Physischer Zähler und Messrichtung:",""]}},
    "options.meter_epoch_mode": {"title":"Historische Nachweise","body":"Wähle die gewünschte Korrektur des dokumentierten Registerverlaufs.","menu":{},"fields":{"target":["Nachweis:",""],"mode":["Aktion:",""],"reason":["Begründung:",""]}},
    "options.meter_epoch_window": {"title":"Belegter Messzeitraum","body":"Gib tatsächliche Zeitpunkte und Originalzählerstände ein. Keine Schätzwerte verwenden.","menu":{},"fields":{"start_at":["Beginn (ISO 8601 mit Zeitzone):",""],"end_at":["Ende (ISO 8601 mit Zeitzone):",""],"opening":["Anfangsstand (kWh):",""],"closing":["Endstand (kWh):",""]}},
    "options.meter_epoch_event": {"title":"Registerereignis","body":"Erfasse einen belegten Reset oder Überlauf. Bei einem Reset sind Beginn und Ende identisch.","menu":{},"fields":{"kind":["Ereignisart:",""],"start_at":["Beginn (ISO 8601 mit Zeitzone):",""],"end_at":["Ende (ISO 8601 mit Zeitzone):",""],"before":["Stand vorher (kWh):",""],"after":["Stand nachher (kWh):",""],"modulus":["Registerumfang (kWh, nur Überlauf):",""],"wraps":["Anzahl Überläufe (nur Überlauf):",""],"evidence":["Ereignisnachweis:",""],"add_another":["Weiteren Eintrag hinzufügen:",""],"add_observation":["Weitere Originalmesswerte erfassen:",""]}},
    "options.meter_epoch_observation": {"title":"Originalmesswert","body":"Erfasse zusätzliche belegte Messwerte.","menu":{},"fields":{"observed_at":["Messzeitpunkt (ISO 8601 mit Zeitzone):",""],"value":["Originalmesswert (kWh):",""],"source":["Herkunft des Messwerts:",""],"add_another":["Weiteren Eintrag hinzufügen:",""]}},
    "options.meter_epoch_confirm": {"title":"Historischen Nachweis bestätigen","body":"Bestätige den ausgewählten Umfang. Originalnachweise und ursprüngliche Abrechnungen bleiben erhalten.","menu":{},"fields":{"apply_archives":["Betroffene Abrechnungen gemeinsam korrigieren:",""],"confirm":["Nachweis verbindlich speichern",""]}},
    "options.meter_epoch_saved": {"title":"Nachweis gespeichert","body":"Die ursprünglichen Messdaten und Abrechnungen bleiben erhalten.","menu":{},"fields":{}},
    "options.historical_statements": {"title":"Historische Abrechnungen","body":"Wähle die gewünschte Aktion für historische Originalabrechnungen.","menu":{"historical_statement_new":"Historische Abrechnung erfassen","historical_statement_manage_edit":"Historische Abrechnung bearbeiten","historical_statement_manage_delete":"Historische Abrechnungen löschen"},"fields":{}},
    "options.historical_statement_new": {"title":"Historische Abrechnung erfassen","body":"Erfasse eine weitere Originalabrechnung mit den bekannten Angaben.","menu":{},"fields":{}},
    "options.historical_statement_manage_edit": {"title":"Historische Abrechnung bearbeiten","body":"Wähle die vorhandene Originalabrechnung zur Bearbeitung.","menu":{},"fields":{}},
    "options.historical_statement_manage_delete": {"title":"Historische Abrechnungen löschen","body":"Wähle eine Originalabrechnung und bestätige das Löschen separat.","menu":{},"fields":{}},
    "options.historical_statement_select": {"title":"Historische Abrechnung auswählen","body":"Wähle eine gespeicherte historische Abrechnung.","menu":{},"fields":{"settlement_id":["Abrechnung:",""]}},
    "options.historical_statement_edit": {"title":"Historische Abrechnung erfassen","body":"Vertrag und Abrechnungszeitraum sind erforderlich. Ergänze nur bekannte Angaben der Originalabrechnung.","menu":{},"fields":{"contract_id":["Vertrag:",""],"period_start":["Beginn:",""],"period_end":["Ende:",""],"invoice_date":["Abrechnungsdatum:",""],"invoice_number":["Original-Abrechnungsnummer:",""],"meter_number":["Zählernummer:",""],"opening":["Anfangszählerstand (kWh):",""],"closing":["Endzählerstand (kWh):",""],"energy":["Verbrauch / Einspeisung (kWh):",""],"rate":["Arbeitspreis / Einspeisevergütung (ct/kWh):",""],"base":["Grundpreis im Zeitraum (€):",""],"vat":["Mehrwertsteuer (%):",""],"net":["Nettobetrag (€):",""],"gross":["Bruttobetrag (€):",""],"advances":["Geleistete / erhaltene Abschläge (€):",""],"other":["Weitere Zahlungen / Korrekturen (€):",""],"balance":["Guthaben (+) / Nachzahlung (−) (€):",""],"notes":["Bemerkungen:",""]}},
    "options.historical_statement_modify": {"title":"Historische Abrechnung bearbeiten","body":"Vertrag und Abrechnungszeitraum sind erforderlich. Ergänze nur bekannte Angaben der Originalabrechnung.","menu":{},"fields":{"contract_id":["Vertrag:",""],"period_start":["Beginn:",""],"period_end":["Ende:",""],"invoice_date":["Abrechnungsdatum:",""],"invoice_number":["Original-Abrechnungsnummer:",""],"meter_number":["Zählernummer:",""],"opening":["Anfangszählerstand (kWh):",""],"closing":["Endzählerstand (kWh):",""],"energy":["Verbrauch / Einspeisung (kWh):",""],"rate":["Arbeitspreis / Einspeisevergütung (ct/kWh):",""],"base":["Grundpreis im Zeitraum (€):",""],"vat":["Mehrwertsteuer (%):",""],"net":["Nettobetrag (€):",""],"gross":["Bruttobetrag (€):",""],"advances":["Geleistete / erhaltene Abschläge (€):",""],"other":["Weitere Zahlungen / Korrekturen (€):",""],"balance":["Guthaben (+) / Nachzahlung (−) (€):",""],"notes":["Bemerkungen:",""]}},
    "options.historical_statement_delete": {"title":"Historische Abrechnung löschen","body":"Prüfe die ausgewählte historische Abrechnung vor dem Löschen.","menu":{},"fields":{"confirm":["Abrechnung endgültig löschen",""]}},
    "options.logical_topology_successors": {"title":"Abrechnungsbereiche – Schritt 2 von 2","body":"Konfiguriere die neuen Abrechnungsbereiche.","menu":{},"fields":{"new_1_name":["Neuer Bereich 1 – Name:",""],"new_1_number":["Neuer Bereich 1 – Zählernummer:",""],"new_1_consumption_contract":["Neuer Bereich 1 – Verbrauch – Vertrag:",""],"new_1_consumption_opening":["Neuer Bereich 1 – Verbrauch – Anfangsstand (kWh):",""],"new_1_consumption_manual":["Neuer Bereich 1 – Verbrauch – Manuelle Erfassung:",""],"new_1_consumption_entity":["Neuer Bereich 1 – Verbrauch – Messentität:",""],"new_1_feed_in_contract":["Neuer Bereich 1 – Einspeisung – Vertrag:",""],"new_1_feed_in_opening":["Neuer Bereich 1 – Einspeisung – Anfangsstand (kWh):",""],"new_1_feed_in_manual":["Neuer Bereich 1 – Einspeisung – Manuelle Erfassung:",""],"new_1_feed_in_entity":["Neuer Bereich 1 – Einspeisung – Messentität:",""],"new_2_name":["Neuer Bereich 2 – Name:",""],"new_2_number":["Neuer Bereich 2 – Zählernummer:",""],"new_2_consumption_contract":["Neuer Bereich 2 – Verbrauch – Vertrag:",""],"new_2_consumption_opening":["Neuer Bereich 2 – Verbrauch – Anfangsstand (kWh):",""],"new_2_consumption_manual":["Neuer Bereich 2 – Verbrauch – Manuelle Erfassung:",""],"new_2_consumption_entity":["Neuer Bereich 2 – Verbrauch – Messentität:",""],"new_2_feed_in_contract":["Neuer Bereich 2 – Einspeisung – Vertrag:",""],"new_2_feed_in_opening":["Neuer Bereich 2 – Einspeisung – Anfangsstand (kWh):",""],"new_2_feed_in_manual":["Neuer Bereich 2 – Einspeisung – Manuelle Erfassung:",""],"new_2_feed_in_entity":["Neuer Bereich 2 – Einspeisung – Messentität:",""]}}
  },
  "en": {
    "config.user": {"title":"Set up VerbrauchsMonitor","body":"Which measurement directions do you want to configure? Choose consumption and feed-in, consumption only, or feed-in only.","menu":{},"fields":{"directions":["Measurement directions:",""]}},
    "config.setup_partner": {"title":"Contract partner","body":"Enter the contract partner. Consumption and feed-in contracts are configured separately in the following steps.","menu":{},"fields":{"partner_name":["Contract partner:",""]}},
    "config.setup_contract_consumption": {"title":"Consumption contract","body":"Enter the consumption contract. A previously selected existing contract is displayed with its saved values and reused unchanged.","menu":{},"fields":{"contract_name":["Contract name:",""],"provider":["Provider:",""],"contract_number":["Contract number:",""],"contract_start":["Contract start:",""],"contract_end":["Contract end:",""],"billing_period_start":["Billing period start:",""],"billing_period_months":["Billing period - duration (months):","Editable without a fixed end date. When both dates are known, the remaining months are displayed read-only. The regular duration is preserved."],"vat_rate":["VAT (%):",""],"base_price_net":["Annual base price net:",""],"purchase_price_net":["Consumption price net per kWh:",""],"monthly_advance":["Monthly advance:",""],"service_location":["Service location:",""]}},
    "config.setup_contract_feed_in": {"title":"Feed-in contract","body":"Enter the feed-in contract. A previously selected existing contract is displayed with its saved values and reused unchanged.","menu":{},"fields":{"contract_name":["Contract name:",""],"provider":["Provider:",""],"contract_number":["Contract number:",""],"contract_start":["Contract start:",""],"contract_end":["Contract end:",""],"billing_period_start":["Billing period start:",""],"billing_period_months":["Billing period - duration (months):","Editable without a fixed end date. When both dates are known, the remaining months are displayed read-only. The regular duration is preserved."],"vat_rate":["VAT (%):",""],"base_price_net":["Annual base price net:",""],"feed_in_price_net":["Feed-in compensation net per kWh:",""],"feed_in_monthly_advance":["Monthly feed-in payment:",""],"service_location":["Service location:",""]}},
    "config.setup_meter_mode": {"title":"Physical meters","body":"One bidirectional meter can measure consumption and feed-in. Alternatively, configure two separate physical meters.","menu":{},"fields":{"meter_mode":["Meter arrangement:",""]}},
    "config.setup_meter": {"title":"Configure electricity meter – Automatic reading","body":"Set the meter number, acquisition method and opening readings. Select the corresponding measurement entities for automatic acquisition.","menu":{},"fields":{"name":["Meter name:",""],"meter_number":["Meter number:",""],"consumption_entity":["Consumption meter reading entity:",""],"previous_consumption_reading":["Consumption reading at billing start (kWh):",""],"consumption_power_entity":["Current consumption power entity:",""],"feed_in_entity":["Feed-in meter reading entity:",""],"previous_feed_in_reading":["Feed-in reading at billing start (kWh):",""],"feed_in_power_entity":["Current feed-in power entity:",""],"feed_in_directions":["Feed-in compass directions:",""],"exchange_end_consumption":["Final consumption reading (kWh):",""],"exchange_end_consumption_manual":["Consumption final reading entered manually:",""],"exchange_end_feed_in":["Final feed-in reading (kWh):",""],"exchange_end_feed_in_manual":["Feed-in final reading entered manually:",""],"consumption_manual":["Record consumption manually:",""],"feed_in_manual":["Record feed-in manually:",""],"consumption_auto":["Record consumption automatically:",""],"feed_in_auto":["Record feed-in automatically:",""]}},
    "config.setup_summary": {"title":"Review setup","body":"Review the summary. No data has been saved until you select Finish.","menu":{},"fields":{}},
    "config.vm_notice": {"title":"Action unavailable","body":"The prerequisites are not met. Go back.","menu":{},"fields":{}},
    "config.setup_meter_manual": {"title":"Configure electricity meter – Manual reading","body":"Set the meter number, acquisition method and opening readings. Select the corresponding measurement entities for automatic acquisition.","menu":{},"fields":{"name":["Meter name:",""],"meter_number":["Meter number:",""],"consumption_entity":["Consumption meter reading entity:",""],"previous_consumption_reading":["Consumption reading at billing start (kWh):",""],"consumption_power_entity":["Current consumption power entity:",""],"feed_in_entity":["Feed-in meter reading entity:",""],"previous_feed_in_reading":["Feed-in reading at billing start (kWh):",""],"feed_in_power_entity":["Current feed-in power entity:",""],"feed_in_directions":["Feed-in compass directions:",""],"exchange_end_consumption":["Final consumption reading (kWh):",""],"exchange_end_consumption_manual":["Consumption final reading entered manually:",""],"exchange_end_feed_in":["Final feed-in reading (kWh):",""],"exchange_end_feed_in_manual":["Feed-in final reading entered manually:",""],"consumption_manual":["Record consumption manually:",""],"feed_in_manual":["Record feed-in manually:",""],"consumption_auto":["Record consumption automatically:",""],"feed_in_auto":["Record feed-in automatically:",""]}},
    "options.init": {"title":"VerbrauchsMonitor - Configuration","body":"","menu":{"contracts":"Contracts","meter_type":"Meters & meter readings","billing":"Monthly advances & bookings","settlement":"Settlements","forecast":"Forecast & Reliability","data_management":"Data management","about":"About"},"fields":{}},
    "options.contracts": {"title":"Contracts","body":"A wizard guides you through the contract details when creating or editing.","menu":{},"fields":{"action":["Action:",""],"selected":["Select contract:",""]},"actions":{"new":"Create a contract with its rates and dates.","edit":"Edit contract data or record new rates.","correct":"Correct rates for existing time spans.","duplicate":"Create a new contract from a template.","delete":"Choose a contract to delete. Review the consequences before confirming."}},
    "options.meter_type": {"title":"Meters & meter readings","body":"","menu":{"meters":"Electricity"},"fields":{}},
    "options.meters": {"title":"Meters & meter readings","body":"Electricity meter selection or data entry is shown in the next step.","menu":{},"fields":{"action":["Action:",""],"selected":["Select electricity meter:",""]},"actions":{"new":"Create a meter with its associated contracts.","edit":"Edit an existing meter.","delete":"Remove or archive a meter. Review the summary.","assignment_correct":"Correct an originally incorrect contract assignment using evidence.","assignment_switch":"Assign the new contract from the verified cutoff date.","exchange":"Replace a physical meter and retain its history.","topology_exchange":"Replace physical meters without changing logical billing areas.","source_switch":"Change the acquisition mode or source of the same register.","journal_epoch_evidence":"Document a verified register reset or rollover.","automatic_list":"View available automatic readings for a selected interval.","automatic_correct":"Correct a verified automatic reading.","automatic_delete":"Remove an incorrect reading from the effective history.","reading_add":"Enter an observed reading with its date and time.","reading_list":"View manually entered readings.","reading_correct":"Correct a manual reading using evidence.","reading_delete":"Remove an incorrect manual reading from the effective history.","historical_repair":"Correct a historical assignment using verified information.","logical_topology":"Split a logical area or merge two. Existing history is retained.","exchange_correct":"Correct verified readings of a previous meter replacement."}},
    "options.billing": {"title":"Monthly advances & bookings","body":"Manage monthly advances and bookings.","menu":{"advance_change":"Change monthly advance","advance_meter":"Edit monthly advances","billing_bookings":"Manage bookings"},"fields":{"action":["Action:",""],"selected":["Select booking:",""]}},
    "options.database": {"title":"Database information","body":"Check, optimize or back up the local database.","menu":{"database_optimize":"Optimize database","database_reset":"Reset database","database_backup":"Database backup"},"fields":{}},
    "options.about": {"title":"About VerbrauchsMonitor","body":"Find the version, revision and integration information here.","menu":{},"fields":{}},
    "options.meter_edit": {"title":"Configure meter","body":"Edit an active meter. Preparation and commissioning details are managed only in the separate meter exchange workflow.","menu":{},"fields":{"name":["Meter name:",""],"meter_number":["Meter number:",""],"contract_id":["Assigned contract:",""],"consumption_entity":["Consumption meter reading entity:",""],"consumption_power_entity":["Current consumption power entity:",""],"previous_consumption_reading":["Consumption meter reading at billing start (kWh, decimal comma supported):",""],"feed_in_entity":["Feed-in meter reading entity (optional):",""],"feed_in_power_entity":["Current feed-in power entity (optional):",""],"previous_feed_in_reading":["Feed-in meter reading at billing start (kWh, decimal comma supported):",""],"outdoor_illuminance_entity":["Outdoor illuminance entity (optional):",""],"feed_in_monthly_advance":["Monthly feed-in advance (actual payout €):",""],"feed_in_directions":["Feed-in compass directions (multiple selection, optional):",""],"consumption_contract_id":["Consumption contract:",""],"feed_in_contract_id":["Feed-in contract:",""],"active_consumption_start_reading":["Consumption opening reading at meter exchange (kWh):",""],"active_feed_in_start_reading":["Feed-in opening reading at meter exchange (kWh):",""]}},
    "options.contract_wizard_identity": {"title": "Contract – Step 1 of 2", "body": "Enter the provider, contract name and contract number. Set the billing period start and duration.", "menu": {}, "fields": {"provider": ["Provider:", ""], "name": ["Contract name:", ""], "contract_number": ["Contract number:", ""], "contract_start": ["Contract start:", ""], "billing_period_start": ["Billing period start:", ""], "billing_period_months": ["Billing period - duration (months):", "Editable without a fixed end date. When both dates are known, the remaining months are displayed read-only. The regular duration is preserved."], "contract_end": ["Contract end:", ""], "service_location": ["Service location:", ""]}},
    "options.contract_wizard_prices": {"title":"Contract – Step 2 of 2","body":"Set the billing areas and their prices. Finish saves the contract.","menu":{},"fields":{"vat_rate":["VAT (%):",""],"base_price_input":["Annual base price (€):",""],"base_price_includes_vat":["Base prices include VAT:",""],"purchase_price_input":["Energy price (ct/kWh):",""],"purchase_price_includes_vat":["Energy prices include VAT:",""],"monthly_advance_input":["Monthly advance (€):",""],"monthly_advance_includes_vat":["Advance includes VAT:",""],"primary_billing_type":["Primary billing area:",""],"feed_in_price_input":["Feed-in tariff (ct/kWh):",""],"feed_in_price_includes_vat":["Feed-in tariff includes VAT:",""],"next_base_price_input":["Base price in the new billing period (€/year):","Without a new price, the current price carries forward. A new zero price requires a contract end date."],"next_purchase_price_input":["Energy price in the new billing period (ct/kWh):","Without a new price, the current price carries forward. A new zero price requires a contract end date."],"next_feed_in_price_input":["Feed-in tariff in the next billing period (ct/kWh):","Without a new price, the current price carries forward. A new zero price requires a contract end date."]}},
    "options.booking_edit": {"title":"Create or edit payment","body":"Select the meter, billing direction, contract and payment date. For dated contract changes, the assignment must match the payment date.","menu":{},"fields":{"meter_id":["Logical meter:",""],"direction":["Billing direction:",""],"contract_id":["Associated contract:",""],"date":["Payment date:",""],"amount":["Amount in EUR:",""],"comment":["Comment (optional):",""],"booking_type":["Payment type:",""]}},
    "options.meter_select": {"title":"Select meter","body":"Select an active meter or a prepared replacement.","menu":{},"fields":{"selected":["Select meter:",""]}},
    "options.additional_values": {"title":"Additional values","body":"Configure optional hub-wide measurements. Outdoor illuminance is independent of individual meters.","menu":{},"fields":{"outdoor_illuminance_entity":["Outdoor illuminance entity (optional):",""]}},
    "options.database_status": {"title":"Database status","body":"Show database status. The result is displayed here after execution.","menu":{},"fields":{}},
    "options.database_optimize": {"title":"Optimize database","body":"The database will be checked and rewritten compactly.","menu":{},"fields":{}},
    "options.database_export": {"title":"Export database","body":"Exports the database outside the public www directory. Download is available only to administrators through an authenticated HTTP route.","menu":{},"fields":{}},
    "options.database_import": {"title":"Import database","body":"Imports a JSON file from the private config/verbrauchsmonitor/export directory. Existing data is backed up first.","menu":{},"fields":{"filename":["Filename:",""]}},
    "options.database_result": {"title":"Database result","body":"Review the result of the database operation.","menu":{},"fields":{}},
    "options.data_management": {"title":"Data management","body":"Manage stored values, backups and the database.","menu":{"reset_data":"Reset individual data areas","recorder_entities":"Recorder entities used","database":"Database administration","period_reset_history":"Reset history"},"fields":{}},
    "options.data_management_confirm": {"title":"Confirm reset","body":"Warning: the selected changes cannot simply be undone. Check the affected areas before confirming.","menu":{},"fields":{"confirm":["I confirm resetting the selected scopes",""]}},
    "options.contract_tariff_period": {"title": "Select billing period", "body": "Choose a billing period.", "menu": {}, "fields": {"period": ["Billing period:", "Please make a selection."]}},
    "options.contract_tariff_segments": {"title": "Select time spans", "body": "Choose one or more time spans. All tariff data are identical within each span.", "menu": {}, "fields": {"segments": ["Time spans:", "Please make a selection."]}},
    "options.contract_tariff_fields": {"title": "Select tariff data", "body": "Select the tariff data to correct.", "menu": {}, "fields": {"price_fields": ["Tariff data:", "Please make a selection."]}},
    "options.contract_tariff_values": {"title": "Correct tariff data", "body": "Enter corrected amounts and specify whether VAT is included. Paid amounts remain unchanged.", "menu": {}, "fields": {"correction_start": ["Start:", ""], "correction_end": ["End:", ""], "vat_rate": ["VAT (%):", ""], "adopt_vat_rate": ["Also apply the corrected value to the contract:", ""], "purchase_price_net": ["energy price (ct/kWh):", ""], "adopt_purchase_price_net": ["Also apply the corrected value to the contract:", ""], "base_price_net": ["annual base price (€/year):", ""], "adopt_base_price_net": ["Also apply the corrected value to the contract:", ""], "feed_in_price_net": ["feed-in tariff (ct/kWh):", ""], "adopt_feed_in_price_net": ["Also apply the corrected value to the contract:", ""], "feed_in_base_price_net": ["feed-in base price (€/year):", ""], "adopt_feed_in_base_price_net": ["Also apply the corrected value to the contract:", ""], "purchase_price_net_gross": ["Amount includes VAT:", ""], "base_price_net_gross": ["Amount includes VAT:", ""], "feed_in_price_net_gross": ["Amount includes VAT:", ""], "feed_in_base_price_net_gross": ["Amount includes VAT:", ""]}},
    "options.contract_tariff_confirm": {"title": "Apply tariff correction", "body": "Review the tariff correction. Original statements remain preserved.", "menu": {}, "fields": {"confirm": ["Apply price correction", ""]}},
    "options.contract_select": {"title": "Select contract", "body": "Select the contract for the chosen action.", "menu": {}, "fields": {"selected": ["Contract:", "Please make a selection."]}},
    "options.contract_delete_confirm": {"title":"Confirm contract archiving","body":"Archive the selected contract? Existing contract data and history are retained.","menu":{},"fields":{"confirm":["Confirm archiving",""]}},
    "options.database_reset_confirm": {"title":"Confirm database reset","body":"Warning: a database backup is required before resetting. Stored readings, bookings and settlements will be cleared.","menu":{},"fields":{"confirm":["I confirm resetting the database",""]}},
    "options.forecast": {"title":"Configure Forecast & Reliability","body":"Enable forecasts independently for each meter reading. Consumption and feed-in are modelled separately.","menu":{},"fields":{"enabled_forecasts":["Enable forecasts for the following meter readings:",""],"outdoor_temperature_entity":["Outdoor temperature:",""],"outdoor_illuminance_entity":["Outdoor brightness:",""],"outdoor_wind_direction_entity":["Wind direction:",""],"daily_precipitation_entity":["Precipitation (today):",""],"outdoor_humidity_entity":["Humidity:",""]}},
    "options.forecast_single": {"title":"Configure Forecast & Reliability","body":"Enable forecasts independently for each meter reading. Consumption and feed-in are modelled separately.","menu":{},"fields":{"enabled_forecasts":["Enable forecast for the following meter reading:",""],"outdoor_temperature_entity":["Outdoor temperature:",""],"outdoor_illuminance_entity":["Outdoor brightness:",""],"outdoor_wind_direction_entity":["Wind direction:",""],"daily_precipitation_entity":["Precipitation (today):",""],"outdoor_humidity_entity":["Humidity:",""]}},
    "options.advance_meter": {"title":"Select electricity meter","body":"Select the electricity meter whose monthly advances you want to edit.","menu":{},"fields":{"meter_id":["Electricity meter:",""]}},
    "options.advance_direction": {"title":"Select billing direction","body":"Select consumption or feed-in.","menu":{},"fields":{"direction":["Billing direction:",""]}},
    "options.advance_months": {"title":"Edit monthly advances","body":"Months are shown from the billing period start through the current month. Future months are not shown.","menu":{},"fields":{}},
    "options.billing_bookings": {"title":"Manage bookings","body":"First choose which action you want to perform. The following fields will depend on your selection.","menu":{},"fields":{"action":["Action:",""]},"actions":{"new":"Record an actual payment made or received, or an adjustment.","edit":"Correct an existing booking.","delete":"Remove an incorrect booking from current calculations.","allocate":"Allocate a verified shared payment to its areas.","reassign":"Correct a payment allocation using evidence.","reassign_batch":"Correct several verified allocations together."}},
    "options.forecast_reset_select": {"title":"Reset forecasts","body":"Select the meter readings and directions whose forecasts should be reset. All configured meter readings are listed.","menu":{},"fields":{"selected_forecasts":["Forecasts to reset:",""]}},
    "options.reset_data": {"title":"Reset individual data areas","body":"Choose the areas you want to reset. You will be asked to confirm before resetting.","menu":{},"fields":{"contracts":["Reset contracts:",""],"meters":["Reset meters:",""],"forecasts":["Reset forecasts:",""],"periods":["Reset period values:",""]}},
    "options.meter_feed_in_directions": {"title":"Feed-in compass directions","body":"Choose any combination of compass directions for this feed-in meter, or leave the selection empty. New feed-in meters default to south.","menu":{},"fields":{"feed_in_directions":["Compass directions (optional, multiple selection):",""]}},
    "options.advance_change": {"title":"Select electricity meter","body":"Select the electricity meter whose monthly advance you want to change.","menu":{},"fields":{"meter_id":["Electricity meter:",""]}},
    "options.advance_change_direction": {"title":"Select billing area","body":"Choose the direction whose instalment you want to change.","menu":{},"fields":{"direction":["Billing area:",""]}},
    "options.advance_change_value": {"title":"Change monthly advance","body":"Choose the month from which the new instalment applies and enter the amount.","menu":{},"fields":{"effective_month":["New advance from:",""],"amount":["New monthly advance (€):",""]}},
    "options.recorder_entities": {"title":"Recorder entities used","body":"Choose the required YAML format.","menu":{"recorder_entities_plain":"Entities for recorder.yaml","recorder_entities_include":"Entities for filename.yaml (include)"},"fields":{}},
    "options.recorder_entities_plain": {"title":"Entities for recorder.yaml","body":"Entities without leading indentation. Select and copy the content.","menu":{},"fields":{"entities":["Recorder entities:",""]}},
    "options.recorder_entities_include": {"title":"Entities for filename.yaml","body":"Entities indented by two spaces for include. Select and copy the content.","menu":{},"fields":{"entities":["Recorder entities:",""]}},
    "options.settlement": {"title":"Settlements","body":"Choose the statement category.","menu":{"settlement_current":"Create and manage statements","historical_statements":"Historical statements","settlement_annual":"Annual settlements"},"fields":{}},
    "options.settlement_current": {"title":"Create and manage statements","body":"Create, view or delete statements.","menu":{"settlement_create":"Create bill","settlement_view":"View statement","settlement_delete":"Delete settlements"},"fields":{}},
    "options.settlement_annual": {"title":"Annual settlements","body":"Manage and correct finalized annual settlements.","menu":{"settlement_cancel":"Cancel annual settlement","settlement_reopen":"Reopen cancelled annual statement","settlement_split":"Split annual statement into two periods","settlement_batch":"Correct readings across annual statements","settlement_epoch":"Correct annual settlements after register resets or rollovers"},"fields":{}},
    "options.settlement_create": {"title":"Create settlement","body":"Create interim and annual statements. Annual closing is automatic; data are checked 30, 7 and 1 day before the end. Missing information triggers a persistent notice.","menu":{},"fields":{"contract_id":["Contract:",""]}},
    "options.settlement_view": {"title":"View statement","body":"Select a stored settlement. Its stored source data is displayed unchanged.","menu":{},"fields":{"settlement_id":["Settlement:",""]}},
    "options.period_reset_select": {"title":"Reset period values","body":"Select the required meters and energy directions. For each selection, day, week, month and year are reset together to the same current source-meter reading.","menu":{},"fields":{"selected_periods":["Meters and directions to reset:",""]}},
    "options.meter_exchange": {"title":"Meter exchange","body":"Assign a prepared replacement meter to an active meter.","menu":{},"fields":{"new_meter_id":["Prepared replacement meter:",""],"old_meter_id":["Active meter to replace:",""],"exchange_datetime":["Date and time of physical exchange (YYYY-MM-DD HH:MM):",""]}},
    "options.meter_exchange_preview": {"title":"Review meter exchange","body":"Check all details. Select Next to proceed to the final confirmation.","menu":{},"fields":{"confirm_preview":["Details reviewed – continue to final confirmation",""]}},
    "options.meter_exchange_confirm": {"title":"Finalize meter exchange","body":"The exchange is saved only after this explicit confirmation. If relevant data changed in the meantime, the operation is aborted.","menu":{},"fields":{"confirm_exchange":["I explicitly confirm the meter exchange",""]}},
    "options.setup_wizard": {"title":"Create electricity meter","body":"What would you like to configure?","menu":{},"fields":{"setup_action":["Action:",""]}},
    "options.setup_partner": {"title":"Contract partner","body":"Enter the contract partner. Contract details are then entered for the selected measurement direction.","menu":{},"fields":{"partner_name":["Contract partner:",""],"existing_partner_id":["Use existing contract partner:",""]}},
    "options.setup_contract_consumption": {"title":"Consumption contract","body":"Enter the consumption contract. A previously selected existing contract is displayed with its saved values and reused unchanged.","menu":{},"fields":{"contract_name":["Contract name:",""],"provider":["Provider:",""],"contract_number":["Contract number:",""],"contract_start":["Contract start:",""],"contract_end":["Contract end:",""],"billing_period_start":["Billing period start:",""],"billing_period_months":["Billing period - duration (months):","Editable without a fixed end date. When both dates are known, the remaining months are displayed read-only. The regular duration is preserved."],"vat_rate":["VAT (%):",""],"base_price_net":["Annual base price:",""],"purchase_price_net":["Energy price per kWh:",""],"monthly_advance":["Monthly advance:",""],"base_price_includes_vat":["Base price includes VAT:",""],"purchase_price_includes_vat":["Energy price includes VAT:",""],"monthly_advance_includes_vat":["Advance includes VAT:",""],"service_location":["Service location:",""]}},
    "options.setup_contract_feed_in": {"title":"Feed-in contract","body":"Enter the feed-in contract. A previously selected existing contract is displayed with its saved values and reused unchanged.","menu":{},"fields":{"contract_name":["Contract name:",""],"provider":["Provider:",""],"contract_number":["Contract number:",""],"contract_start":["Contract start:",""],"contract_end":["Contract end:",""],"billing_period_start":["Billing period start:",""],"billing_period_months":["Billing period - duration (months):","Editable without a fixed end date. When both dates are known, the remaining months are displayed read-only. The regular duration is preserved."],"vat_rate":["VAT (%):",""],"base_price_net":["Annual base price:",""],"feed_in_price_net":["Feed-in remuneration per kWh:",""],"feed_in_monthly_advance":["Monthly feed-in payment:",""],"base_price_includes_vat":["Base price includes VAT:",""],"feed_in_price_includes_vat":["Feed-in remuneration includes VAT:",""],"monthly_advance_includes_vat":["Feed-in payment includes VAT:",""],"service_location":["Service location:",""]}},
    "options.setup_meter_mode": {"title":"Physical meters","body":"One bidirectional meter can measure consumption and feed-in. Alternatively, configure two separate physical meters.","menu":{},"fields":{"meter_mode":["Meter arrangement:",""]}},
    "options.setup_meter": {"title":"Configure electricity meter – Automatic reading","body":"Set the meter number, acquisition method and opening readings. Select the corresponding measurement entities for automatic acquisition.","menu":{},"fields":{"name":["Meter name:",""],"meter_number":["Meter number:",""],"consumption_entity":["Consumption meter reading entity:",""],"previous_consumption_reading":["Consumption reading at billing start (kWh):",""],"consumption_power_entity":["Current consumption power entity:",""],"feed_in_entity":["Feed-in meter reading entity:",""],"previous_feed_in_reading":["Feed-in reading at billing start (kWh):",""],"feed_in_power_entity":["Current feed-in power entity:",""],"feed_in_directions":["Feed-in compass directions:",""],"exchange_end_consumption":["Final consumption reading (kWh):",""],"exchange_end_consumption_manual":["Consumption final reading entered manually:",""],"exchange_end_feed_in":["Final feed-in reading (kWh):",""],"exchange_end_feed_in_manual":["Feed-in final reading entered manually:",""],"consumption_manual":["Record consumption manually:",""],"feed_in_manual":["Record feed-in manually:",""],"consumption_auto":["Record consumption automatically:",""],"feed_in_auto":["Record feed-in automatically:",""]}},
    "options.setup_summary": {"title":"Review setup","body":"Review the summary. No data has been saved until you select Finish.","menu":{},"fields":{}},
    "options.period_reset_history": {"title":"Reset history","body":"Shows recent resets per meter and measurement direction, including timestamp, shared baseline reading and status. This information is read-only.","menu":{},"fields":{"history":["Reset history:",""]}},
    "options.setup_wizard_contracts": {"title":"Select contracts","body":"Select only the existing contracts relevant to this choice. If a required contract is missing, create it under “Contract data” first and restart the wizard.","menu":{},"fields":{"existing_consumption_contract_id":["Consumption contract:",""],"existing_feed_in_contract_id":["Feed-in contract:",""]}},
    "options.meter_exchange_config": {"title":"Commission replacement meter","body":"Enter the opening readings of the new meter and the closing readings of the old meter. The old meter remains active until you confirm.","menu":{},"fields":{"new_previous_consumption_reading":["Initial consumption reading (kWh):",""],"old_consumption_end_reading":["Closing reading of old consumption meter (kWh):",""],"new_previous_feed_in_reading":["Initial feed-in reading (kWh):",""],"old_feed_in_end_reading":["Closing reading of old feed-in meter (kWh):",""]}},
    "options.settlement_view_result": {"title":"Stored settlement","body":"Review the selected statement.","menu":{},"fields":{}},
    "options.settlement_delete": {"title":"Delete settlements","body":"Select one or more stored statements. Calculated finalized annual statements can only be cancelled.","menu":{},"fields":{"settlement_ids":["Settlements to delete:",""]}},
    "options.settlement_delete_confirm": {"title":"Confirm deletion","body":"The following settlements will be deleted:","menu":{},"fields":{"confirm":["Confirm deletion",""]}},
    "options.setup_exchange_predecessor": {"title":"Prepare meter exchange","body":"Select the active predecessor meter.","menu":{},"fields":{"replacement_for_meter_id":["Active meter to be replaced:",""]}},
    "options.booking_select": {"title":"Select booking","body":"Select the booking to edit or delete.","menu":{},"fields":{"selected":["Select booking:",""]}},
    "options.booking_delete_confirm": {"title":"Delete booking","body":"Remove the following booking from current calculations? The original booking remains in the audit history.","menu":{},"fields":{"confirm":["I confirm the deletion",""]}},
    "options.settlement_create_period": {"title":"Settlement type","body":"Choose an interim statement for the current period or an annual statement for the previous period.","menu":{},"fields":{"settlement_type":["Settlement type:",""]}},
    "options.meter_delete_confirm": {"title":"Confirm meter deletion","body":"For meters with assignment history, enter the final date (first unassigned day) and readings. The meter is archived, not erased.","menu":{},"fields":{"confirm":["I confirm deleting this meter",""],"assignment_retirement_date":["First unassigned day:",""],"assignment_consumption_reading":["Final consumption reading:",""],"assignment_feed_in_reading":["Final feed-in reading:",""]}},
    "options.settlement_create_confirm": {"title":"Annual settlement","body":"Review the details and select Finish to save the statement.","menu":{},"fields":{}},
    "options.settlement_create_interim": {"title":"Interim settlement","body":"Choose a cutoff date no later than today.","menu":{},"fields":{"period_end":["Cutoff date:",""]}},
    "options.settlement_readings": {"title":"Confirm meter readings","body":"Check readings for the stated period. Add missing verified values.","menu":{},"fields":{"consumption_opening":["Consumption – Opening reading (kWh):",""],"consumption_current":["Consumption – Current reading (kWh):",""],"consumption_closing":["Consumption – Closing reading (kWh):",""],"consumption_changes":["Consumption – Tariff-change readings (kWh):",""],"feed_in_opening":["Feed-in – Opening reading (kWh):",""],"feed_in_current":["Feed-in – Current reading (kWh):",""],"feed_in_closing":["Feed-in – Closing reading (kWh):",""],"feed_in_changes":["Feed-in – Tariff-change readings (kWh):",""]}},
    "options.settlement_readings_next": {"title":"Confirm meter readings","body":"Check the readings of the next meter.","menu":{},"fields":{"consumption_opening":["Consumption – Opening reading (kWh):",""],"consumption_current":["Consumption – Current reading (kWh):",""],"consumption_closing":["Consumption – Closing reading (kWh):",""],"consumption_changes":["Consumption – Tariff-change readings (kWh):",""],"feed_in_opening":["Feed-in – Opening reading (kWh):",""],"feed_in_current":["Feed-in – Current reading (kWh):",""],"feed_in_closing":["Feed-in – Closing reading (kWh):",""],"feed_in_changes":["Feed-in – Tariff-change readings (kWh):",""]}},
    "options.meter_exchange_unavailable": {"title":"Meter exchange","body":"For a meter replacement, you need an active meter and at least one prepared, compatible replacement meter.","menu":{},"fields":{}},
    "options.vm_notice": {"title":"Action unavailable","body":"The prerequisites are not met. Go back.","menu":{},"fields":{}},
    "options.setup_wizard_directions": {"title":"Measurement directions","body":"Choose the directions for the new logical meter.","menu":{},"fields":{"directions":["Measurement directions:",""]}},
    "options.meter_delete_success": {"title":"Meter successfully deleted","body":"The meter has been removed from the active configuration. Recorded assignment history, if present, has been retained.","menu":{},"fields":{}},
    "options.contract_delete_success": {"title":"Contract successfully deleted","body":"Contract successfully deleted","menu":{},"fields":{}},
    "options.data_reset_success": {"title":"Reset successful","body":"Selected data areas successfully reset.","menu":{},"fields":{}},
    "options.automatic_settlement": {"title":"Automatic settlement","body":"VerbrauchsMonitor automatically creates and archives settlements at the end of each billing period. Settlement preparation","menu":{},"fields":{}},
    "options.database_backup": {"title":"Database backup","body":"Create a local database backup or remove a backup no longer needed.","menu":{"database_backup_create":"Create database backup","database_backup_delete":"Delete database backup"},"fields":{}},
    "options.database_backup_create": {"title":"Create database backup","body":"The database is optimized and saved as a numbered backup.","menu":{},"fields":{}},
    "options.database_backup_delete": {"title":"Delete database backup","body":"Choose the backup you want to delete.","menu":{},"fields":{"backup":["Database backup:",""]}},
    "options.database_backup_empty": {"title":"Delete database backup","body":"There are no manual backups.","menu":{},"fields":{}},
    "options.database_backup_delete_confirm": {"title":"Confirm backup deletion","body":"Do you really want to delete this database backup?","menu":{},"fields":{"confirm":["I confirm deleting the backup",""]}},
    "options.database_backup_success": {"title":"Backup created","body":"The database was optimized and backed up successfully. Integrity check: OK","menu":{},"fields":{}},
    "options.database_backup_delete_success": {"title":"Backup deleted","body":"The backup was deleted:","menu":{},"fields":{}},
    "options.setup_exchange_success": {"title":"Meter created successfully","body":"The replacement meter is prepared. Perform the actual exchange separately.","menu":{},"fields":{}},
    "options.contract_save_success": {"title":"Contract saved","body":"The contract was saved successfully.","menu":{},"fields":{}},
    "options.meter_exchange_success": {"title":"Meter exchange completed","body":"The exchange was saved and the database projection verified.","menu":{},"fields":{}},
    "options.reading_correction_select": {"title":"Correct meter readings – step 1 of 3","body":"Select a completed meter exchange.","menu":{},"fields":{"exchange":["Completed meter exchange:",""]}},
    "options.reading_correction_empty": {"title":"No correctable meter exchanges","body":"There is no completed exchange with unambiguously assigned physical meter segments.","menu":{},"fields":{}},
    "options.reading_correction_edit": {"title":"Correct meter readings – step 2 of 3","body":"The billing opening is a logical reference, not necessarily the physical installation reading. Enter actual corrections only.","menu":{},"fields":{"old_consumption_end":["Old meter final reading – Consumption (kWh):",""],"new_consumption_start":["New meter opening reading – Consumption (kWh):",""],"consumption_billing_start":["Current billing opening reading – Consumption (kWh):",""],"consumption_historical_start":["Historical reference reading – Consumption (kWh):",""],"old_feed_in_end":["Old meter final reading – Feed-in (kWh):",""],"new_feed_in_start":["New meter opening reading – Feed-in (kWh):",""],"feed_in_billing_start":["Current billing opening reading – Feed-in (kWh):",""],"feed_in_historical_start":["Historical reference reading – Feed-in (kWh):",""],"reason":["Reason for correction:",""]}},
    "options.reading_correction_confirm": {"title":"Review meter reading correction – step 3 of 3","body":"The correction is permanently audited. New settlements use the corrected readings.","menu":{},"fields":{"confirm_correction":["Readings reviewed – confirm correction",""]}},
    "options.reading_correction_success": {"title":"Meter readings corrected","body":"The correction was saved durably and the database assignment was verified.","menu":{},"fields":{}},
    "options.booking_select_delete": {"title":"Delete booking","body":"Select the booking to delete.","menu":{},"fields":{"selected":["Booking to delete:",""]}},
    "options.booking_select_edit": {"title":"Edit booking","body":"Select the booking to edit.","menu":{},"fields":{"selected":["Booking to edit:",""]}},
    "options.meter_assignment_boundary": {"title":"Document contract change","body":"Enter the verified cutoff date and reading. The previous contract ends the day before.","menu":{},"fields":{"assignment_consumption_date":["Consumption effective date:",""],"assignment_consumption_reading":["Consumption reading at effective date (kWh):",""],"assignment_feed_in_date":["Feed-in effective date:",""],"assignment_feed_in_reading":["Feed-in reading at effective date (kWh):",""]}},
    "options.meter_assignment_success": {"title":"Contract assignment saved","body":"The contract assignment and audit history have been saved. Existing measurements and payments are retained.","menu":{},"fields":{}},
    "options.contract_delete_mode": {"title":"Delete contract","body":"Choose how to remove the contract.","menu":{},"fields":{"delete_mode":["Action:",""]}},
    "options.contract_purge_confirm": {"title":"Delete contract permanently","body":"All exclusively associated contract data will be permanently deleted. This cannot be undone.","menu":{},"fields":{"confirm_text":["Confirmation:",""]}},
    "options.meter_reading_select": {"title":"Select meter for manual readings","body":"Choose the meter and direction.","menu":{},"fields":{"selected":["Meter, contract and billing area:",""]}},
    "options.meter_reading_value": {"title":"Enter meter reading manually","body":"For a reading taken now, no time is needed. Historic entries require the actual time.","menu":{},"fields":{"reading_date":["Date:",""],"specify_time":["Specify actual time:",""],"reading_time":["Time:",""],"reading":["Meter reading (kWh):",""]}},
    "options.meter_reading_list": {"title":"View manually entered meter readings","body":"Review manually entered readings.","menu":{},"fields":{"page_action":["Page navigation:",""]}},
    "options.meter_reading_saved": {"title":"Manual meter reading saved","body":"The change to the manually entered reading was saved in the journal.","menu":{},"fields":{}},
    "options.automatic_reading_select": {"title":"Select meter for automatic readings","body":"Verified observations from the journal, SQLite and HA Recorder are shown. HA source and Recorder data remain unchanged.","menu":{},"fields":{"selected":["Meter, contract and billing area:",""]}},
    "options.automatic_reading_target": {"title":"Select automatically recorded meter reading","body":"Choose the automatic reading for the selected action.","menu":{},"fields":{"target_id":["Automatically recorded meter reading:",""]}},
    "options.automatic_reading_correct": {"title":"Correct automatically recorded meter reading","body":"Enter the verified corrected reading.","menu":{},"fields":{"reading":["New meter reading (kWh):",""]}},
    "options.automatic_reading_delete": {"title":"Delete automatically recorded meter reading","body":"Delete this meter reading?","menu":{},"fields":{"confirm":["Confirm deletion",""]}},
    "options.automatic_reading_list": {"title":"View automatically recorded meter readings","body":"Review available readings in the selected interval.","menu":{},"fields":{"page_action":["Page navigation:",""]}},
    "options.automatic_reading_saved": {"title":"Automatic meter reading saved","body":"The change was stored in the local journal. The original observation and archived settlements are retained.","menu":{},"fields":{}},
    "options.meter_reading_target": {"title":"Select manually entered meter reading","body":"Choose the manual reading for the selected action.","menu":{},"fields":{"target_id":["Manually entered meter reading:",""]}},
    "options.meter_reading_correct": {"title":"Correct manually entered meter reading","body":"Enter the verified corrected reading.","menu":{},"fields":{"reading":["New meter reading (kWh):",""]}},
    "options.meter_reading_delete": {"title":"Delete manually entered meter reading","body":"Delete this meter reading?","menu":{},"fields":{"confirm":["Confirm deletion",""]}},
    "options.automatic_reading_date": {"title":"Select automatic reading interval","body":"Select the interval for which to display available automatic meter readings.","menu":{},"fields":{"from_date":["From:",""],"to_date":["To:",""]}},
    "options.meter_assignment_select": {"title":"Select meter and billing direction","body":"Choose the existing assignment to change.","menu":{},"fields":{"selected":["Meter · billing direction · current contract:",""]}},
    "options.meter_assignment_target": {"title":"Select target contract","body":"Only compatible contracts other than the current one are offered.","menu":{},"fields":{"target_contract":["New contract:",""]}},
    "options.meter_assignment_correction": {"title":"Correct incorrect contract assignment","body":"Correct an incorrect initial assignment retrospectively. Meter readings and archived statements stay unchanged.","menu":{},"fields":{"confirm":["Confirm retrospective correction",""]}},
    "options.settlement_cancel": {"title":"Cancel annual settlement","body":"The original statement, its number and all amounts are retained and marked cancelled. Bookings, current billing and calendar periods remain unchanged.","menu":{},"fields":{"settlement_id":["Settlement:",""],"reason":["Reason for cancellation:",""],"confirm":["Confirm cancellation",""]}},
    "options.settlement_reopen": {"title":"Reopen cancelled annual statement","body":"Reopen a cancelled statement for manual replacement. Then use Create settlement for the same period.","menu":{},"fields":{"settlement_id":["Settlement:",""],"confirm":["Confirm reopening",""]}},
    "options.settlement_split": {"title":"Split annual statement into two periods","body":"Choose a reopened statement and the first day of the second period. Complete physical meter exchanges are supported; dated contract assignment changes are not yet supported.","menu":{},"fields":{"settlement_id":["Settlement:",""],"split_day":["Split date:",""]}},
    "options.settlement_split_readings": {"title":"Readings at split date","body":"An existing tariff boundary reading must not be changed.","menu":{},"fields":{"readings":["Readings (kWh):",""]}},
    "options.settlement_split_confirm": {"title":"Confirm split","body":"The original cancelled statement is retained. Both parts are saved together.","menu":{},"fields":{"confirm":["Confirm split",""]}},
    "options.setup_meter_manual": {"title":"Configure electricity meter – Manual reading","body":"Set the meter number, acquisition method and opening readings. Select the corresponding measurement entities for automatic acquisition.","menu":{},"fields":{"name":["Meter name:",""],"meter_number":["Meter number:",""],"consumption_entity":["Consumption meter reading entity:",""],"previous_consumption_reading":["Consumption reading at billing start (kWh):",""],"consumption_power_entity":["Current consumption power entity:",""],"feed_in_entity":["Feed-in meter reading entity:",""],"previous_feed_in_reading":["Feed-in reading at billing start (kWh):",""],"feed_in_power_entity":["Current feed-in power entity:",""],"feed_in_directions":["Feed-in compass directions:",""],"exchange_end_consumption":["Final consumption reading (kWh):",""],"exchange_end_consumption_manual":["Consumption final reading entered manually:",""],"exchange_end_feed_in":["Final feed-in reading (kWh):",""],"exchange_end_feed_in_manual":["Feed-in final reading entered manually:",""],"consumption_manual":["Record consumption manually:",""],"feed_in_manual":["Record feed-in manually:",""],"consumption_auto":["Record consumption automatically:",""],"feed_in_auto":["Record feed-in automatically:",""]}},
    "options.topology_exchange": {"title":"Replace physical meters","body":"Select the previous physical meters and the number of replacements. Logical billing areas remain unchanged.","menu":{},"fields":{"selected_groups":["Former physical meters:",""],"replacement_count":["Number of replacement meters:",""],"exchange_date":["Date:",""],"exchange_time":["Time:",""]}},
    "options.topology_exchange_readings": {"title":"Configure replacement meters","body":"Enter the actual readings and select the acquisition mode for each direction. At midnight you may also select a new contract.","menu":{},"fields":{"combined_number":["New meter number:",""],"consumption_number":["New meter number – consumption:",""],"feed_in_number":["New meter number – feed-in:",""],"consumption_closing":["Consumption – Old closing reading (kWh):",""],"consumption_opening":["Consumption – New opening reading (kWh):",""],"consumption_manual":["Consumption – Manual acquisition:",""],"consumption_entity":["Consumption – Automatic measurement source:",""],"feed_in_closing":["Feed-in – Old closing reading (kWh):",""],"feed_in_opening":["Feed-in – New opening reading (kWh):",""],"feed_in_manual":["Feed-in – Manual acquisition:",""],"feed_in_entity":["Feed-in – Automatic measurement source:",""],"consumption_power_entity":["Consumption – Optional power source:",""],"feed_in_power_entity":["Feed-in – Optional power source:",""],"consumption_target_contract":["Consumption – New contract (optional):",""],"feed_in_target_contract":["Feed-in – New contract (optional):",""],"consumption_2_number":["New meter number – consumption (2):",""],"consumption_2_closing":["Consumption 2 – Old closing reading (kWh):",""],"consumption_2_opening":["Consumption 2 – New opening reading (kWh):",""],"consumption_2_manual":["Consumption 2 – Manual acquisition:",""],"consumption_2_entity":["Consumption 2 – Automatic measurement source:",""],"consumption_2_power_entity":["Consumption 2 – Optional power source:",""],"consumption_2_target_contract":["Consumption 2 – New contract (optional):",""],"feed_in_2_number":["New meter number – feed-in (2):",""],"feed_in_2_closing":["Feed-in 2 – Old closing reading (kWh):",""],"feed_in_2_opening":["Feed-in 2 – New opening reading (kWh):",""],"feed_in_2_manual":["Feed-in 2 – Manual acquisition:",""],"feed_in_2_entity":["Feed-in 2 – Automatic measurement source:",""],"feed_in_2_power_entity":["Feed-in 2 – Optional power source:",""],"feed_in_2_target_contract":["Feed-in 2 – New contract (optional):",""]}},
    "options.topology_exchange_confirm": {"title":"Confirm physical exchange","body":"Logical meters and bookings are retained. Review the selected meter and contract changes.","menu":{},"fields":{"confirm":["Confirm physical exchange",""]}},
    "options.source_switch": {"title":"Switch acquisition mode or source","body":"Select the register. The physical meter and contract assignment remain unchanged.","menu":{},"fields":{"selected":["Meter register:",""]}},
    "options.source_switch_mode": {"title":"Select new acquisition mode","body":"Select the new acquisition mode.","menu":{},"fields":{"mode":["Acquisition mode:",""]}},
    "options.source_switch_boundary": {"title":"Record transition reading","body":"The new source must measure the same physical register. For manual acquisition enter the actual reading and observation time.","menu":{},"fields":{"reading":["Meter reading (kWh):",""],"measured_at":["Observation timestamp:",""],"source_entity":["New measurement source:",""]}},
    "options.source_switch_confirm": {"title":"Confirm acquisition switch","body":"Confirm that the same physical register is still measured.","menu":{},"fields":{"confirm":["Confirm acquisition switch",""]}},
    "options.source_switch_success": {"title":"Acquisition switch saved","body":"The measurement source has changed. Existing bookings and settlements are retained.","menu":{},"fields":{}},
    "options.contract_archive_success": {"title":"Contract archived","body":"The contract has been archived. Its history is retained.","menu":{},"fields":{}},
    "options.booking_allocation_select": {"title":"Allocate or correct payment attribution","body":"Select the original payment. The original amount and payment date are retained in the audit history.","menu":{},"fields":{"selected":["Original booking:",""]}},
    "options.booking_allocation_share": {"title":"Enter payment share","body":"Enter the verified payment share. For an allocation correction, enter the full amount.","menu":{},"fields":{"target":["Billing area and contract:",""],"amount":["Share in euros:",""]}},
    "options.booking_allocation_confirm": {"title":"Confirm payment attribution","body":"The original is retained in the audit history and is not counted again. Existing archived statements are unchanged.","menu":{},"fields":{"evidence":["Evidence (e.g. invoice reference):",""],"confirm":["I confirm the documented attribution.",""]}},
    "options.logical_topology": {"title":"Change logical billing areas","body":"Select one area to split or two to merge. Existing history is retained.","menu":{},"fields":{"selected_meters":["Previous billing areas:",""],"effective_date":["Effective date (midnight):",""]}},
    "options.logical_topology_readings": {"title":"Billing areas – step 1 of 2","body":"Enter verified closing readings and the reason for the change.","menu":{},"fields":{"evidence":["Evidence of change and meter readings:",""],"shared_finance":["Confirm time-dependent shared advance membership:",""],"old_1_consumption":["Previous area 1 – Consumption closing (kWh):",""],"old_1_feed_in":["Previous area 1 – Feed-in closing (kWh):",""],"old_2_consumption":["Previous area 2 – Consumption closing (kWh):",""],"old_2_feed_in":["Previous area 2 – Feed-in closing (kWh):",""]}},
    "options.logical_topology_confirm": {"title":"Confirm change","body":"The previous areas close. New areas start on the effective date; past payments and statements stay unchanged.","menu":{},"fields":{"confirm":["Confirm change",""]}},
    "options.logical_topology_success": {"title":"Change completed","body":"New billing areas and historical boundaries were saved and verified.","menu":{},"fields":{}},
    "options.settlement_batch": {"title":"Correct readings across annual statements","body":"Select consecutive complete annual statements, including different contracts. Unambiguous register identity and matching original boundary readings are required.","menu":{},"fields":{"settlement_ids":["Statements:",""],"reason":["Reason and evidence:",""]}},
    "options.settlement_batch_readings": {"title":"Confirmed boundary readings","body":"Enter the proven readings in the exact order shown, separated by semicolons. Retain the old reading for unchanged boundaries.","menu":{},"fields":{"readings":["Readings (kWh):",""]}},
    "options.settlement_batch_confirm": {"title":"Confirm correction","body":"All replacements are stored together. Original reports, tariffs, bookings and live references are retained.","menu":{},"fields":{"confirm":["Confirm proven correction",""]}},
    "options.historical_repair": {"title":"Repair historical assignment","body":"Select a conflicting assignment, retired physical register group, duplicate register ID or archived boundary.","menu":{},"fields":{"selected":["Assignment:",""]}},
    "options.historical_repair_boundary": {"title":"Historical contract boundary","body":"Enter the documented date and closing and opening readings. Without physical replacement, the readings must match.","menu":{},"fields":{"boundary_date":["Effective date:",""],"closing":["Closing reading (kWh):",""],"opening":["Opening reading (kWh):",""],"contract_id":["Previous contract:",""]}},
    "options.historical_repair_register": {"title":"Historical register group","body":"Select only registers proven to belong to the same physical device. Select either current or retired registers, not both.","menu":{},"fields":{"segment_ids":["Registers:",""]}},
    "options.historical_repair_evidence": {"title":"Record evidence","body":"Enter the evidence reference and reason for the repair. Do not change the assignment without clear historical evidence.","menu":{},"fields":{"reason":["Reason and evidence:",""]}},
    "options.historical_repair_confirm": {"title":"Confirm repair","body":"Review the details. Original statements, actual payments and recorded measurements are retained.","menu":{},"fields":{"confirm":["Confirm documented repair",""]}},
    "options.historical_repair_coordinated": {"title":"Correct archived settlement boundary","body":"Enter the verified boundary date and reading. For an outer boundary, also enter the verified current reading.","menu":{},"fields":{"new_date":["Corrected date:",""],"reading":["Boundary reading (kWh):",""],"current_reading":["Verified current reading (kWh):",""],"adjust_period_plan":["Correct contract period plan at the same time:",""],"contract_start":["Contract start:",""],"billing_period_start":["Billing start:",""],"contract_end":["Contract end:",""],"billing_period_months":["Billing period - duration (months):","Editable without a fixed end date. When both dates are known, the remaining months are displayed read-only. The regular duration is preserved."]}},
    "options.booking_batch_select": {"title":"Select payments for joint correction","body":"Select at least two original payments. No payment is changed before final confirmation.","menu":{},"fields":{"selected":["Original payments:",""]}},
    "options.booking_batch_evidence": {"title":"Document payment attribution","body":"Document the evidence for the payment attribution.","menu":{},"fields":{"evidence":["Evidence:",""]}},
    "options.booking_batch_confirm": {"title":"Confirm all payment corrections","body":"All assignments are saved together or none. Original payments and existing archived statements are preserved.","menu":{},"fields":{"confirm":["I confirm all documented assignments.",""]}},
    "options.settlement_epoch": {"title":"Historical register correction","body":"Select the complete annual settlement and document the reason. The original statement and live counters remain unchanged.","menu":{},"fields":{"settlement_id":["Settlement:",""],"reason":["Reason for correction:",""],"revision_mode":["Correction type:",""],"add_archive":["Stage another settlement after this one:",""]}},
    "options.settlement_epoch_event": {"title":"Document register event","body":"Enter ISO timestamps including UTC offset (e.g. 2025-03-01T12:00:00+01:00).","menu":{},"fields":{"segment_id":["Physical register:",""],"kind":["Event type:",""],"start_at":["Timestamp before event:",""],"end_at":["Timestamp after event (if applicable):",""],"before":["Reading before (kWh):",""],"after":["Reading after (kWh):",""],"modulus":["Register modulus (rollover only, kWh):",""],"wraps":["Number of wraps (rollover only):",""],"evidence":["Event evidence:",""],"add_another":["Add another event:",""]}},
    "options.settlement_epoch_confirm": {"title":"Confirm register correction","body":"Review corrected energy, balances and evidence. All replacements are saved together only after confirmation.","menu":{},"fields":{"confirm":["Confirm evidenced correction",""]}},
    "options.meter_epoch_select": {"title":"Select measurement journal","body":"Select the unambiguous physical installation.","menu":{},"fields":{"selected":["Physical meter and measurement direction:",""]}},
    "options.meter_epoch_mode": {"title":"Historical evidence","body":"Select the correction to the documented register history.","menu":{},"fields":{"target":["Evidence:",""],"mode":["Action:",""],"reason":["Reason:",""]}},
    "options.meter_epoch_window": {"title":"Verified measurement interval","body":"Enter actual timestamps and original readings. Do not use estimates.","menu":{},"fields":{"start_at":["Start (ISO 8601 with time zone):",""],"end_at":["End (ISO 8601 with time zone):",""],"opening":["Opening reading (kWh):",""],"closing":["Closing reading (kWh):",""]}},
    "options.meter_epoch_event": {"title":"Register event","body":"Record a documented reset or rollover. Reset start and end are identical.","menu":{},"fields":{"kind":["Event type:",""],"start_at":["Start (ISO 8601 with time zone):",""],"end_at":["End (ISO 8601 with time zone):",""],"before":["Reading before (kWh):",""],"after":["Reading after (kWh):",""],"modulus":["Register modulus (kWh, rollover only):",""],"wraps":["Rollover count (rollover only):",""],"evidence":["Event evidence:",""],"add_another":["Add another entry:",""],"add_observation":["Record additional original readings:",""]}},
    "options.meter_epoch_observation": {"title":"Original reading","body":"Record additional documented readings.","menu":{},"fields":{"observed_at":["Observation time (ISO 8601 with time zone):",""],"value":["Original reading (kWh):",""],"source":["Reading source:",""],"add_another":["Add another entry:",""]}},
    "options.meter_epoch_confirm": {"title":"Confirm historical evidence","body":"Confirm the selected scope. Original evidence and original settlements are retained.","menu":{},"fields":{"apply_archives":["Correct the affected settlements together:",""],"confirm":["Confirm saving evidence",""]}},
    "options.meter_epoch_saved": {"title":"Evidence saved","body":"Original readings and settlements are retained.","menu":{},"fields":{}},
    "options.historical_statements": {"title":"Historical statements","body":"Choose the desired action for historical original statements.","menu":{"historical_statement_new":"Record historical statement","historical_statement_manage_edit":"Edit historical statement","historical_statement_manage_delete":"Delete historical statements"},"fields":{}},
    "options.historical_statement_new": {"title":"Record historical statement","body":"Record another original statement using known information.","menu":{},"fields":{}},
    "options.historical_statement_manage_edit": {"title":"Edit historical statement","body":"Choose an existing original statement to edit.","menu":{},"fields":{}},
    "options.historical_statement_manage_delete": {"title":"Delete historical statements","body":"Choose an original statement and confirm deletion separately.","menu":{},"fields":{}},
    "options.historical_statement_select": {"title":"Select historical statement","body":"Choose a saved historical statement.","menu":{},"fields":{"settlement_id":["Statement:",""]}},
    "options.historical_statement_edit": {"title":"Record historical statement","body":"Contract and billing period are required. Enter only known information from the original statement.","menu":{},"fields":{"contract_id":["Contract:",""],"period_start":["Start:",""],"period_end":["End:",""],"invoice_date":["Statement date:",""],"invoice_number":["Original statement number:",""],"meter_number":["Meter number:",""],"opening":["Opening reading (kWh):",""],"closing":["Closing reading (kWh):",""],"energy":["Energy consumed / exported (kWh):",""],"rate":["Energy rate / feed-in tariff (ct/kWh):",""],"base":["Base charge for period (€):",""],"vat":["VAT (%):",""],"net":["Net amount (€):",""],"gross":["Gross amount (€):",""],"advances":["Paid / received instalments (€):",""],"other":["Other payments / adjustments (€):",""],"balance":["Credit (+) / amount due (−) (€):",""],"notes":["Notes:",""]}},
    "options.historical_statement_modify": {"title":"Edit historical statement","body":"Contract and billing period are required. Enter only known information from the original statement.","menu":{},"fields":{"contract_id":["Contract:",""],"period_start":["Start:",""],"period_end":["End:",""],"invoice_date":["Statement date:",""],"invoice_number":["Original statement number:",""],"meter_number":["Meter number:",""],"opening":["Opening reading (kWh):",""],"closing":["Closing reading (kWh):",""],"energy":["Energy consumed / exported (kWh):",""],"rate":["Energy rate / feed-in tariff (ct/kWh):",""],"base":["Base charge for period (€):",""],"vat":["VAT (%):",""],"net":["Net amount (€):",""],"gross":["Gross amount (€):",""],"advances":["Paid / received instalments (€):",""],"other":["Other payments / adjustments (€):",""],"balance":["Credit (+) / amount due (−) (€):",""],"notes":["Notes:",""]}},
    "options.historical_statement_delete": {"title":"Delete historical statement","body":"Review the selected historical statement before deleting it.","menu":{},"fields":{"confirm":["Delete statement permanently",""]}},
    "options.logical_topology_successors": {"title":"Billing areas – step 2 of 2","body":"Configure the new billing areas.","menu":{},"fields":{"new_1_name":["New area 1 – name:",""],"new_1_number":["New area 1 – meter number:",""],"new_1_consumption_contract":["New area 1 – Consumption – contract:",""],"new_1_consumption_opening":["New area 1 – Consumption – opening (kWh):",""],"new_1_consumption_manual":["New area 1 – Consumption – manual readings:",""],"new_1_consumption_entity":["New area 1 – Consumption – measurement entity:",""],"new_1_feed_in_contract":["New area 1 – Feed-in – contract:",""],"new_1_feed_in_opening":["New area 1 – Feed-in – opening (kWh):",""],"new_1_feed_in_manual":["New area 1 – Feed-in – manual readings:",""],"new_1_feed_in_entity":["New area 1 – Feed-in – measurement entity:",""],"new_2_name":["New area 2 – name:",""],"new_2_number":["New area 2 – meter number:",""],"new_2_consumption_contract":["New area 2 – Consumption – contract:",""],"new_2_consumption_opening":["New area 2 – Consumption – opening (kWh):",""],"new_2_consumption_manual":["New area 2 – Consumption – manual readings:",""],"new_2_consumption_entity":["New area 2 – Consumption – measurement entity:",""],"new_2_feed_in_contract":["New area 2 – Feed-in – contract:",""],"new_2_feed_in_opening":["New area 2 – Feed-in – opening (kWh):",""],"new_2_feed_in_manual":["New area 2 – Feed-in – manual readings:",""],"new_2_feed_in_entity":["New area 2 – Feed-in – measurement entity:",""]}}
  }
};

export function contextHelpTopics(step, _localize, german) {
  const catalogue=HELP_CATALOG[german?"de":"en"];
  const lookup=(key)=>catalogue[`options.${key}`]||catalogue[`config.${key}`]||{};
  const current=(step.handler==="verbrauchsmonitor" && !step.description_placeholders?.vm_navigation ? catalogue[`config.${step.step_id}`] : null)||lookup(step.step_id);
  const topics=[];
  if(step.type==="menu") {
    for(const action of step.menu_options||[]) {
      const target=lookup(action),title=current.menu?.[action]||target.title;
      if(title) topics.push({title,body:target.body||""});
    }
  } else {
    const actionField=(step.data_schema||[]).find(field=>field.name==="action");
    const choices=actionField?.selector?.select?.options;
    if(current.actions && Array.isArray(choices)) {
      for(const choice of choices) {
        if(typeof choice==="object" && typeof choice.label==="string" && current.actions[choice.value]) {
          topics.push({title:choice.label,body:current.actions[choice.value]});
        }
      }
      if(topics.length) return topics;
    }
    if(current.title&&current.body) topics.push({title:current.title,body:current.body});
    for(const field of step.data_schema||[]) {
      if(!field.name||field.name.startsWith("vm_")||field.name==="back") continue;
      const [name,details]=current.fields?.[field.name]||[];
      if(name&&details) topics.push({title:name,body:details});
    }
  }
  return topics;
}
function showContextHelp(dialog,step,german) {
  const doc=dialog.ownerDocument;
  const popup=doc.createElement("dialog");
  popup.style.cssText="box-sizing:border-box;width:min(90vw,540px);max-width:90vw;max-height:85vh;border:0;border-radius:12px;padding:20px;background:var(--card-background-color,white);color:var(--primary-text-color,black)";
  const title=doc.createElement("h2");title.textContent=german?"Informationen":"Information";title.style.cssText="font-size:20px;margin:0";
  const header=doc.createElement("div");header.style.cssText="display:flex;align-items:center;justify-content:space-between;gap:12px";header.append(title);
  const items=contextHelpTopics(step,key=>dialog.hass?.localize?.(key),german);
  const count=Math.max(1,Math.ceil(items.length/3));let page=0;
  const nav=doc.createElement("div");nav.style.cssText="display:flex;align-items:center;gap:6px;border:1px solid var(--divider-color,#aaa);border-radius:8px;padding:3px";
  const previous=doc.createElement("button"),next=doc.createElement("button"),position=doc.createElement("span");
  for(const [b,t,l] of [[previous,"‹",german?"Vorherige Seite":"Previous page"],[next,"›",german?"Nächste Seite":"Next page"]]){b.type="button";b.textContent=t;b.setAttribute("aria-label",l);b.style.cssText="font-size:22px;border:0;background:transparent;color:inherit;padding:0 10px";}
  nav.append(previous,position,next);if(count>1)header.append(nav);
  const content=doc.createElement("section");content.style.cssText="padding:10px 0;max-height:55vh;overflow:auto";
  const footer=doc.createElement("div");footer.style.cssText="display:flex;justify-content:flex-end";
  const close=actionFromKey(doc,"close",german,"primary");footer.append(close);close.addEventListener("click",()=>popup.close());
  function render(){content.replaceChildren();for(const [i,item] of items.slice(page*3,page*3+3).entries()){const block=doc.createElement("section");block.style.cssText="padding:12px 0;"+(i?"border-top:1px solid var(--divider-color,#ddd)":"");const heading=doc.createElement("strong");heading.textContent=item.title;block.append(heading);if(item.body){const p=doc.createElement("p");p.style.margin="6px 0 0";p.textContent=item.body;block.append(p);}content.append(block);}if(!items.length){content.textContent=german?"Für diese Seite sind keine zusätzlichen Informationen erforderlich.":"No additional information is needed on this page.";}position.textContent=`${page+1} / ${count}`;previous.disabled=page===0;next.disabled=page===count-1;for(const b of [previous,next])b.style.opacity=b.disabled?"0.4":"1";content.scrollTop=0;}
  previous.addEventListener("click",()=>{if(page>0){page--;render();}});next.addEventListener("click",()=>{if(page<count-1){page++;render();}});
  popup.append(header,content,footer);doc.body.append(popup);render();popup.addEventListener("close",()=>popup.remove(),{once:true});popup.showModal();
}
function contextHelpClick(dialog,state,event) {
  const step=dialog._step||dialog.shadowRoot?.querySelector("step-flow-form,step-flow-menu")?.step;
  if(!step||!(step.description_placeholders?.vm_navigation||dialog._params?.domain==="verbrauchsmonitor"||step.handler==="verbrauchsmonitor"||(step.flow_id&&state.ownedFlowId===step.flow_id)))return;
  const path=event.composedPath();
  if(!path.some(node=>node?.getAttribute&&(String(node.getAttribute("href")||"").includes("Muschelschubser26/HA-Integration-VerbrauchsMonitor")||["mdi:help-circle","mdi:help-circle-outline"].includes(node.getAttribute("icon")||node.icon)||/^(help|hilfe|documentation|dokumentation)$/i.test(node.getAttribute("aria-label")||node.getAttribute("title")||""))))return;
  event.preventDefault();event.stopImmediatePropagation();
  if(step.step_id==="init"&&step.type==="menu"){window.open("https://github.com/Muschelschubser26/HA-Integration-VerbrauchsMonitor","_blank","noopener,noreferrer");return;}
  const german=!String(dialog.hass?.locale?.language||dialog.hass?.language||"de").startsWith("en");
  showContextHelp(dialog,step,german);
}

export function watchFlowDialog(dialog, openPreview) {
  if (dialog.localName !== "dialog-data-entry-flow" || states.has(dialog) || !dialog.shadowRoot) return;
  const state = { scheduled: false, inFlight: false, openPreview };
  const lifecycle = new AbortController();
  states.set(dialog, state);
  dialog.addEventListener("click",event=>contextHelpClick(dialog,state,event),{capture:true,signal:lifecycle.signal});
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
    for(const root of roots) nested.observe(root,{childList:true,subtree:true,attributes:true,attributeFilter:["hidden","aria-hidden"]});
    if(form?.updateComplete) void form.updateComplete.then(schedule);
  };
  const stepObserver = new MutationObserver(()=>{observeStep();schedule();});
  stepObserver.observe(dialog.shadowRoot,{childList:true,subtree:true});
  observeStep();
  dialog.addEventListener("flow-update",()=>requestAnimationFrame(observeStep),{signal:lifecycle.signal});
  dialog.addEventListener("keydown", event => {
    if (event.key !== "Escape" || event.repeat || !state.custom?.isConnected) return;
    if (event.composedPath().some(node => node?.dataset?.vmMeterActionGroups && node.querySelector('[aria-expanded="true"]'))) return;
    if (event.composedPath().some(node => node?.matches?.('[aria-expanded="true"],ha-select[open],mwc-select[open],[role="listbox"],ha-combo-box[opened]'))) return;
    const action = state.custom.querySelector('[data-vm-action="cancel"],[data-vm-action="close"],[data-vm-action="back"]');
    if (!action) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    if (!state.inFlight && !action.disabled) action.click();
  }, {capture:true, signal:lifecycle.signal});
  dialog.addEventListener("show-dialog", event=>watchDateDialog(dialog,state,event,lifecycle.signal), {signal:lifecycle.signal,capture:true});
  dialog.addEventListener("flow-update", schedule, {signal:lifecycle.signal});
  dialog.addEventListener("value-changed", schedule, {signal:lifecycle.signal});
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
