"""Administrative lifecycle of immutable annual settlement calculations.

A cancellation is not a ledger entry or a reset. The original source/result
snapshots and archive number are retained. Reopening permits a manually
confirmed replacement of the *same* period with unchanged external meter
boundaries. It does not roll back a subsequent period's baseline or tariff.
"""
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation


def annual_final(row):
    """Whether the record represents a finalized annual statement."""
    return row.get('settlement_type') == 'annual' and row.get('status') == 'finalized'


def lifecycle_state(row):
    """Return the administrative state separately from frozen report status."""
    event = row.get('lifecycle') or {}
    if event.get('replacement_id') or event.get('replacement_ids'):
        return 'superseded'
    if event.get('reopened_at'):
        return 'reopened'
    if event.get('cancelled_at'):
        return 'cancelled'
    return 'active'


def period_key(row):
    """Use inclusive, validated dates for a contract's coverage."""
    start = date.fromisoformat(row['period_start'])
    end = date.fromisoformat(row['period_end'])
    if end < start or not row.get('contract_id'):
        raise ValueError('invalid_period')
    return str(row['contract_id']), start, end


def overlaps(row, contract_id, start, end):
    if not annual_final(row) or str(row.get('contract_id')) != str(contract_id):
        return False
    _, left, right = period_key(row)
    return left <= end and start <= right


def status_label(row, german):
    """Localize the administrative state for both the UI and PDF."""
    return {
        'cancelled': ('Storniert', 'Cancelled'),
        'reopened': ('Storniert – wieder geöffnet', 'Cancelled – reopened'),
        'superseded': ('Storniert – ersetzt', 'Cancelled – superseded'),
    }.get(lifecycle_state(row), ('', ''))[not german]


def protected_archive(row):
    """Calculated finalized annual reports must not be deleted as previews."""
    return bool(row.get('lifecycle') or row.get('replaces_settlement_id')
                or (annual_final(row) and row.get('result_snapshot')))


def boundary_signature(row):
    """Require exact unchanged external readings and physical topology.

    Tariff/financial corrections may change internal intervals and totals, not
    the baseline or physical/assignment boundaries that other periods use.
    Unknown/partial evidence must not authorize a replacement.
    """
    def reading(raw):
        try:
            number = Decimal(str(raw))
        except (InvalidOperation, ValueError, TypeError) as err:
            raise ValueError('settlement_boundary_changed') from err
        if not number.is_finite() or number < 0:
            raise ValueError('settlement_boundary_changed')
        return number

    result = {}
    for line in (row.get('result_snapshot') or {}).get('lines', []):
        key = str(line['meter_id']), line['direction']
        parts = line.get('intervals') or []
        if key in result or key[1] not in ('consumption', 'feed_in') or not parts:
            raise ValueError('settlement_boundary_changed')
        physical = tuple((p.get('meter_number'), p['start'], p['end'],
                          reading(p['opening']), reading(p['closing']))
                         for p in line.get('physical_readings', []))
        result[key] = (parts[0]['start'], parts[-1]['end'],
                       reading(parts[0]['opening']), reading(parts[-1]['closing']), physical)
    if not result:
        raise ValueError('archive_result_missing')
    return result


def validate_replacement(original, replacement):
    """Protect linked periods from a correction that needs a rebase instead."""
    if (period_key(original) != period_key(replacement)
            or boundary_signature(original) != boundary_signature(replacement)
            or original.get('annual_scope_snapshot') != replacement.get('annual_scope_snapshot')
            or (original.get('physical_selection_snapshot') or {}).get('selected') != (replacement.get('physical_selection_snapshot') or {}).get('selected')
            or original.get('assignment_windows_snapshot') != replacement.get('assignment_windows_snapshot')
            or original.get('physical_meter_periods_snapshot') != replacement.get('physical_meter_periods_snapshot')):
        raise ValueError('settlement_boundary_changed')
    # Meter identity/source must remain unambiguous. Ignore only values unrelated
    # to physical identity (e.g. the live period's updated billing baseline).
    def topology(record):
        return {str(m['id']): tuple(m.get(key) for key in (
            'meter_number', 'installed_at', 'consumption_entity', 'feed_in_entity',
            'consumption_contract_id', 'feed_in_contract_id', 'contract_id'))
                for m in record.get('meters_snapshot', [])}
    if topology(original) != topology(replacement):
        raise ValueError('settlement_boundary_changed')


def transition(row, action, reason=None):
    """Return a new administrative event; do not mutate a calculated report."""
    if not annual_final(row) or not row.get('result_snapshot'):
        raise ValueError('settlement_lifecycle_invalid')
    period_key(row)
    state = lifecycle_state(row)
    now = datetime.now(timezone.utc).isoformat()
    if action == 'cancel' and state == 'active':
        reason = reason.strip() if isinstance(reason, str) else ''
        if not reason:
            raise ValueError('settlement_reason_required')
        return {'cancelled_at': now, 'reason': reason}
    if action == 'reopen' and state == 'cancelled':
        boundary_signature(row)  # cannot reopen without complete evidence
        return {**row['lifecycle'], 'reopened_at': now}
    raise ValueError('settlement_lifecycle_invalid')


def validate_history(records):
    """Reject malformed lifecycle metadata and broken replacement links."""
    by_id = {str(r.get('id')): r for r in records}
    ids = [str(r['id']) for r in records if r.get('id')]
    if len(set(ids)) != len(ids):
        raise ValueError('settlement_lifecycle_invalid')
    from .settlement_batch_correction import PROOF, validate_batches
    if any(PROOF in row for row in records):
        try:
            validate_batches(records)
        except (KeyError, TypeError, ArithmeticError, ValueError) as err:
            raise ValueError('settlement_lifecycle_invalid') from err
    from .coordinated_history import PROOF as coordinated_proof, validate_archives
    if any(coordinated_proof in row for row in records):
        try:
            validate_archives(records)
        except (KeyError, TypeError, ArithmeticError, ValueError) as err:
            raise ValueError('settlement_lifecycle_invalid') from err
    from .register_epochs import PROOF as epoch_proof, BATCH as epoch_batch, validate_archives as validate_epochs
    if any(epoch_proof in row or epoch_batch in row for row in records):
        try:
            validate_epochs(records)
        except (KeyError, TypeError, ArithmeticError, ValueError) as err:
            raise ValueError('settlement_lifecycle_invalid') from err
    for row in records:
        if (PROOF in row or coordinated_proof in row or (epoch_proof in row and "register_epoch_origin_snapshot" not in row)) and not row.get('replaces_settlement_id'):
            raise ValueError('settlement_lifecycle_invalid')
        if "tariff_correction_snapshot" in row:
            from .tariff_correction import _replacement
            try:
                parent = by_id[str(row["replaces_settlement_id"])]
                proof = row["tariff_correction_snapshot"]
                if proof.get("version") != 1:
                    raise ValueError("Unsupported tariff proof")
                expected = _replacement(parent, proof["edits"])
                if expected is None or any(row.get(key) != value for key, value in expected.items()):
                    raise ValueError("Modified tariff correction")
            except (KeyError, TypeError, ArithmeticError, ValueError) as err:
                raise ValueError("settlement_lifecycle_invalid") from err
        if 'split_archive_ids' in row:
            # Rollover coverage proofs are ephemeral, never archive records.
            raise ValueError('settlement_lifecycle_invalid')
        if 'split_boundary_snapshot' in row or 'split_advance_amounts_snapshot' in row:
            parent = by_id.get(str(row.get('replaces_settlement_id')))
            if not parent or row.get('id') not in (parent.get('lifecycle') or {}).get('replacement_ids', []):
                raise ValueError('settlement_lifecycle_invalid')
        if 'lifecycle' in row:
            event = row['lifecycle']
            if not isinstance(event, dict) or set(event) - {'cancelled_at', 'reason', 'reopened_at', 'replacement_id', 'replacement_ids'}:
                raise ValueError('settlement_lifecycle_invalid')
            if not annual_final(row) or not row.get('result_snapshot') or not row.get('id'):
                raise ValueError('settlement_lifecycle_invalid')
            reason = event.get('reason')
            if not isinstance(reason, str) or not reason.strip():
                raise ValueError('settlement_lifecycle_invalid')
            try:
                cancelled = datetime.fromisoformat(event['cancelled_at'])
                reopened = datetime.fromisoformat(event['reopened_at']) if 'reopened_at' in event else None
                if cancelled.utcoffset() is None or (reopened is not None and (reopened.utcoffset() is None or reopened < cancelled)):
                    raise ValueError('settlement_lifecycle_invalid')
            except (KeyError, TypeError, ValueError) as err:
                raise ValueError('settlement_lifecycle_invalid') from err
            if 'replacement_id' in event and 'replacement_ids' in event:
                raise ValueError('settlement_lifecycle_invalid')
            if 'replacement_ids' in event:
                ids = event['replacement_ids']
                if (not reopened or not isinstance(ids, list) or len(ids) != 2
                        or any(not isinstance(i, str) or not i for i in ids) or len(set(ids)) != 2
                        or any(i not in by_id or by_id[i] is row or by_id[i].get('replaces_settlement_id') != row.get('id')
                               or not annual_final(by_id[i]) for i in ids)):
                    raise ValueError('settlement_lifecycle_invalid')
                from .settlement_split import validate_split
                validate_split(row, [by_id[i] for i in ids])
            if 'replacement_id' in event:
                target = by_id.get(str(event['replacement_id']))
                if (not reopened or not target or target is row or not annual_final(target)
                        or target.get('replaces_settlement_id') != row.get('id')):
                    raise ValueError('settlement_lifecycle_invalid')
                if PROOF not in target and coordinated_proof not in target and epoch_proof not in target:
                    validate_replacement(row, target)
        if 'replaces_settlement_id' in row:
            parent = by_id.get(str(row['replaces_settlement_id']))
            event = (parent or {}).get('lifecycle') or {}
            if (not parent or row.get('replaces_settlement_number') != parent.get('settlement_number')
                    or (event.get('replacement_id') != row.get('id') and row.get('id') not in event.get('replacement_ids', []))):
                raise ValueError('settlement_lifecycle_invalid')
            # A correction chain may not circle back to an earlier archive.
            seen = {str(row.get('id'))}
            while parent:
                ident = str(parent.get('id'))
                if ident in seen:
                    raise ValueError('settlement_lifecycle_invalid')
                seen.add(ident)
                parent = by_id.get(str(parent.get('replaces_settlement_id')))
