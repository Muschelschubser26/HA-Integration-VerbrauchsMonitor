"""Per-flow navigation history. Back never invokes an action or persists data.

The Home Assistant flow manager still performs normal schema validation and
owns the flow lifecycle. Only the reserved back command uses a separate path.
No global Home Assistant classes are patched.
"""
from copy import deepcopy
from functools import wraps
import voluptuous as vol

COMMAND = "vm_navigation"
COMMITTED_SUCCESS = {"meter_delete_success", "contract_delete_success", "data_reset_success", "setup_exchange_success", "contract_save_success", "meter_exchange_success", "reading_correction_success"}
# Only integration-owned temporary state, never HA objects or config entries.
PREFIXES = ("_setup_", "_contract_", "_meter_", "_exchange_", "_settlement_",
            "_pending_settlement", "_billing_", "_change_advance_", "_advance_",
            "_booking_", "_reader_", "_database_", "_reset_", "_period_reset_", "_selected_")
BLOCKED = {"no_contracts", "no_meters", "no_settlements", "no_bookings",
           "settlement_no_meters", "contract_in_use", "exchange_candidates_missing",
           "exchange_preview_stale", "exchange_date_conflict", "exchange_invalid_datetime",
           "meter_not_found", "settlement_not_found", "missing_billing_start",
           "no_future_billing_month", "no_current_billing_month"}


class NavigationSchema(vol.Schema):
    """Keep the original visible schema; accept a separate explicit back command."""
    def __init__(self, schema, *, menu=False):
        super().__init__(schema.schema)
        self.normal_schema = schema
        self.menu = menu

    def __call__(self, data):
        if isinstance(data, dict) and COMMAND in data:
            if data[COMMAND] not in {"back", "cancel"} or set(data) - {COMMAND, "draft"}:
                raise vol.Invalid("Invalid navigation command")
            draft = data.get("draft", {})
            if not isinstance(draft, dict):
                raise vol.Invalid("Invalid navigation draft")
            # Menu dispatch in HA uses next_step_id rather than the current step.
            return {"next_step_id": "vm_back"} if self.menu else {COMMAND: data[COMMAND], "draft": draft}
        return self.normal_schema(data)


def _state(flow):
    return {key: deepcopy(value) for key, value in vars(flow).items() if key.startswith(PREFIXES)}


def _restore(flow, state):
    for key in list(vars(flow)):
        if key.startswith(PREFIXES):
            delattr(flow, key)
    for key, value in state.items():
        setattr(flow, key, deepcopy(value))


def _key(step, state):
    """Distinguish repeated meter forms that share the same translated step ID."""
    step_id = step.get("step_id")
    if step_id == "setup_meter":
        return step_id, state.get("_setup_data", {}).get("meter_index")
    if step_id in ("settlement_readings", "settlement_readings_next"):
        return step_id, state.get("_settlement_meter_index")
    return step_id, None


def _draft(frame, values):
    if not isinstance(values, dict):
        return {}
    schema = frame["step"].get("data_schema")
    if schema is None:
        return {}
    fields = {str(getattr(key, "schema", key)) for key in schema.schema}
    # Never carry a destructive confirmation forward automatically.
    return deepcopy({key: value for key, value in values.items()
                     if key in fields and key != "back" and not key.startswith("confirm")
                     and not (key == "action" and frame["step"].get("step_id", "").endswith("confirm"))})


def _render(flow, frame):
    result = dict(frame["step"])
    kind = result.get("type")
    if kind not in ("form", "menu"):
        return result
    placeholders = dict(result.get("description_placeholders") or {})
    placeholders["vm_navigation"] = "back" if len(flow._vm_frames) > 1 and result.get("step_id") not in COMMITTED_SUCCESS | {"database_backup_success", "database_backup_delete_success"} else "root"
    result["description_placeholders"] = placeholders
    schema = result.get("data_schema")
    if kind == "menu":
        options = [option for option in result.get("menu_options", []) if not option.endswith("_back")]
        result["menu_options"] = options
        routes = options + (["vm_back"] if len(flow._vm_frames) > 1 else [])
        # HA builds a menu schema before storing the step; replace the original
        # schema as well so the generic back route is actually dispatchable.
        result["data_schema"] = vol.Schema({vol.Required("next_step_id"): vol.In(routes)})
        return result
    if kind == "form":
        schema = schema or vol.Schema({})
        if frame.get("draft"):
            suggested = flow.add_suggested_values_to_schema(schema, frame["draft"])
            # Native HA may return a plain vol.Schema. Keep the meter schema's
            # explicit-clear semantics when adding suggestions on back/retry.
            schema = schema.with_visible_schema(suggested) if hasattr(schema, "with_visible_schema") else suggested
    if len(flow._vm_frames) > 1 and schema is not None:
        result["data_schema"] = NavigationSchema(schema, menu=kind == "menu")
    elif schema is not None:
        result["data_schema"] = schema
    return result


def _back(flow, values=None):
    frames = flow._vm_frames
    if len(frames) < 2:
        return _render(flow, frames[-1])
    current = frames.pop()
    if values is not None:
        current["draft"] = _draft(current, values)
    flow._vm_redo.insert(0, current)
    previous = frames[-1]
    _restore(flow, previous["state"])
    return _render(flow, previous)


def _cancel(flow):
    """Discard the entire uncommitted subflow, return to its nearest parent menu."""
    frames = flow._vm_frames
    parent = next((index for index in range(len(frames)-2, -1, -1)
                   if frames[index]["step"].get("type") == "menu"), 0)
    del frames[parent+1:]
    flow._vm_redo.clear()
    frames[-1]["draft"] = {}
    _restore(flow, frames[-1]["state"])
    return _render(flow, frames[-1])


async def _menu_back(self, user_input=None):
    frames = self._vm_frames
    if len(frames) >= 2 and frames[-1]["key"][0] == "database_backup" and frames[-2]["key"][0] == "database":
        return await self.async_step_database()
    return _back(self)


def _wrap(method):
    @wraps(method)
    async def dispatch(self, user_input=None):
        # Direct method calls in setup helpers remain ordinary calls. Only
        # top-level submissions made by the HA flow manager track navigation.
        if not getattr(self, "flow_id", None) or getattr(self, "_vm_dispatching", False):
            return await method(self, user_input)
        if not hasattr(self, "_vm_frames"):
            self._vm_frames, self._vm_redo = [], []
        frames = self._vm_frames
        if frames and isinstance(user_input, dict) and user_input.get(COMMAND) == "cancel":
            return _cancel(self)
        if frames and isinstance(user_input, dict) and user_input.get(COMMAND) == "back":
            return _back(self, user_input.get("draft", {}))
        if frames and isinstance(user_input, dict):
            current = frames[-1]
            draft = _draft(current, user_input)
            if draft != current.get("draft", {}):
                self._vm_redo.clear()
            current["draft"] = draft
        if frames and self._vm_redo and self._vm_redo[0].get("via") != method.__name__:
            self._vm_redo.clear()
        self._vm_dispatching = True
        try:
            result = await method(self, user_input)
        finally:
            self._vm_dispatching = False
        if not isinstance(result, dict):
            return result
        if frames and result.get("type") == "abort" and result.get("reason") in BLOCKED:
            reason = result["reason"]
            result = self.async_show_form(step_id="vm_notice", data_schema=vol.Schema({}),
                                          description_placeholders={"reason": reason})
        if result.get("type") not in ("form", "menu"):
            self._vm_frames, self._vm_redo = [], []
            return result
        state = _state(self)
        key = _key(result, state)
        frame = {"step": result, "state": state, "key": key, "draft": {}, "via": method.__name__}
        # Explicit returns to a menu discard completed subflows. After a
        # finalized settlement, its preview must return to the settlement menu.
        if frames and key[0] == "settlement_view_result" and frames[-1]["key"][0] == "settlement_readings":
            while frames and frames[-1]["key"][0] != "settlement":
                frames.pop()
            self._vm_redo.clear()
        if key[0] in {"database_backup_success", "database_backup_delete_success"}:
            while frames and frames[-1]["key"][0] != "database_backup":
                frames.pop()
            self._vm_redo.clear()
        if key[0] in COMMITTED_SUCCESS:
            # Retain only the top-level parent for the meter-management return.
            # Never keep a committed write form in the navigation stack.
            self._vm_committed_parent = next((f for f in frames if f["key"][0] == "init"), None) if key[0] in {"setup_exchange_success", "reading_correction_success"} else None
            frames.clear()
            self._vm_redo.clear()
        elif frames and frames[-1]["key"][0] in COMMITTED_SUCCESS:
            previous = frames[-1]["key"][0]
            parent = getattr(self, "_vm_committed_parent", None)
            frames.clear()
            if ((previous == "setup_exchange_success" and key[0] == "meters") or (previous == "reading_correction_success" and key[0] in {"meter_exchange_menu", "meters"})) and parent is not None:
                frames.append(parent)
            self._vm_committed_parent = None
            self._vm_redo.clear()
        ancestor = next((i for i in range(len(frames)-1, -1, -1) if frames[i]["key"] == key), None)
        if ancestor is not None:
            if ancestor == len(frames)-1:
                frame["draft"] = frames[ancestor].get("draft", {})
            else:
                self._vm_redo.clear()
            frames[ancestor:] = [frame]
        else:
            if self._vm_redo and self._vm_redo[0]["key"] == key:
                frame["draft"] = self._vm_redo.pop(0).get("draft", {})
            else:
                self._vm_redo.clear()
            frames.append(frame)
        return _render(self, frame)
    return dispatch


async def _notice(self, user_input=None):
    return _back(self)


def install_navigation(cls):
    """Wrap only this integration's own public steps; leave HA untouched."""
    for name in dir(cls):
        if name.startswith("async_step_"):
            method = getattr(cls, name)
            if callable(method) and method.__module__.endswith("config_flow"):
                setattr(cls, name, _wrap(method))
    cls.async_step_vm_back = _menu_back
    cls.async_step_vm_notice = _notice
    return cls
