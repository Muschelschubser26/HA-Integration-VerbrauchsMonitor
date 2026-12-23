"""Fail closed before public releases when required accounting regressions are missing.

The full validation workflow still runs every regression. This extra gate prevents
an empty or skipped accounting subset from being interpreted as a success.
Supported financial behavior is verified by executable tests, not manual flags.
Unproven financial operations retain their runtime safeguards.
"""
import argparse
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
# Minimum sizes are intentional coverage floors, not the current suite total.
REQUIRED = {
    'test_physical_settlement_scope': 18,
    'test_dated_physical_partition': 20,
    'test_scoped_annual_accounting': 77,
    'test_meter_selection': 40,
    'test_r0276_contract_billing': 28,
    'test_assignment_payment_safety': 100,
    'test_r0261_original_layout_and_payments': 3,
    'test_r0249_exchange_settlement': 12,
    'test_r0272_settlement_lifecycle': 10,
    'test_r0277_accounting_clock_parity': 39,
    'test_accounting_source_invariance': 84,
    'test_r0280_annual_recovery': 24,
    'test_r0280_topology_runtime': 12,
    'test_r0280_physical_forecast': 17,
    'test_r0280_release_safety': 22,
    'test_r0280_combined_boundary': 16,
    'test_r0280_history_audit': 3,
    'test_r0280_unresolved_booking': 2,
    'test_r0280_followup_contract': 12,
    'test_coordinated_history_working': 54,
    'test_register_collision_working': 32,
    'test_historical_repair_working': 32,
    'test_settlement_batch_correction_working': 21,
    'test_journal_rebinding_working': 15,
    'test_booking_allocation_working': 47,
    'test_natural_billing_limits_working': 10,
    'test_r0282_directional_fee_and_history': 5,
    'test_register_epochs_working': 55,
    'test_epoch_revisions_and_scopes_working': 25,
    'test_journal_epoch_evidence_working': 18,
    'test_operational_epochs_working': 13,
    'test_coupled_epoch_working': 6,
    'test_initial_epoch_archives_working': 10,
    'test_long_term_upgrade': 57,
    'test_r0294_release_evidence': 7,
    'test_r0295_release_workflow': 7,
}


def verify_regressions(report):
    """Require successful, collected and executed cases in every critical module."""
    root = ET.parse(report).getroot()
    counts = dict.fromkeys(REQUIRED, 0)
    identities = set()
    for case in root.iter('testcase'):
        module = case.get('classname', '').split('.')[-1]
        if module not in counts:
            continue
        key = (module, case.get('name'))
        if not key[1] or key in identities:
            raise ValueError(f'Accounting test identity missing or repeated: {module}')
        identities.add(key)
        if any(case.find(tag) is not None for tag in ('failure', 'error', 'skipped')):
            raise ValueError(f'Accounting regression not passed: {module}/{key[1]}')
        counts[module] += 1
    missing = {module: (counts[module], minimum) for module, minimum in REQUIRED.items() if counts[module] < minimum}
    if missing:
        raise ValueError(f'Accounting regression coverage incomplete: {missing}')
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--junit', type=Path, required=True)
    args = parser.parse_args()
    print('Mandatory accounting regressions:', verify_regressions(args.junit))


if __name__ == '__main__':
    main()
