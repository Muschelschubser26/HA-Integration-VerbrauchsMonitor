"""Versioned capture checkpoint validation; independent of release revisions."""
from datetime import datetime

PREFIX = 'verbrauchsmonitor_capture_'
VERSION = 1


def _time(value):
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError('Capture checkpoint timestamp has no timezone')
    return stamp


def validate(state):
    """Reject unknown checkpoint formats rather than guessing a recovery cursor."""
    if not isinstance(state, dict) or state.get('schema_version') != VERSION:
        raise ValueError('Unsupported capture checkpoint format')
    for key in ('last_check', 'missing_since'):
        if state.get(key) is not None:
            _time(state[key])
    for key in ('recovery', 'recorder_retry'):
        items = state.get(key, [])
        if not isinstance(items, list):
            raise ValueError('Invalid capture recovery collection')
        for item in items:
            if not isinstance(item, dict) or not _time(item['start']) <= _time(item['cursor']) < _time(item['end']):
                raise ValueError('Invalid capture recovery interval')
            if item.get('previous') is not None and not isinstance(item['previous'], dict):
                raise ValueError('Invalid capture predecessor')
    return state


def merge(current, imported):
    """Retain the active checkpoint plus unresolved intervals from an import."""
    from copy import deepcopy
    current = deepcopy(validate(current))
    if imported is not None:
        validate(imported)
        for field in ('recovery', 'recorder_retry'):
            pending = current.setdefault(field, [])
            for item in imported.get(field, []):
                if not any(row['start'] == item['start'] and row['end'] == item['end'] for row in pending):
                    pending.append(deepcopy(item))
    return current
