"""Synthetic coverage records only. These tests cannot qualify any native desktop."""
from copy import deepcopy
from hashlib import sha256
import importlib.util
from pathlib import Path
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'skills/data-model-accelerator/scripts/lightdash_coverage.py'
spec = importlib.util.spec_from_file_location('lightdash_coverage', SCRIPT)
coverage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(coverage)

SCOPE = 'a' * 64
NOW = 1000
CASES = 24
DESKTOPS = [dict(platform=p, desktop_host=h) for p in ('darwin', 'win32')
            for h in ('claude_code', 'codex', 'cursor')]


def record(index=0, mode='native', attempt=1):
    def pin(kind):
        return sha256(f'{index}-{mode}-{attempt}-{kind}'.encode()).hexdigest()

    return dict(DESKTOPS[index], mode=mode, scope_sha256=SCOPE, cases=CASES, completed_at=NOW,
                expires_at=NOW + 1, run_sha256=pin('run'), evidence_sha256=pin('evidence'),
                receipt_sha256=pin('receipt'))


class DesktopCoverage(unittest.TestCase):
    def invalid(self, records, scope=SCOPE, cases=CASES, now=NOW):
        with self.assertRaises(ValueError) as caught:
            coverage.evaluate(records, scope, cases, now)
        self.assertEqual(caught.exception.args, ())

    def test_empty_or_rehearsal_only_never_credits_a_desktop(self):
        for rows in ([], [record(i, 'rehearsal') for i in range(6)]):
            self.assertEqual(coverage.evaluate(rows, SCOPE, CASES, NOW),
                             dict(completed=[], remaining=DESKTOPS))

    def test_partial_returns_ordered_desktop_names_only(self):
        rows = [record(5), record(2, 'rehearsal'), record(1), record(1, 'rehearsal'), record(4)]
        before = deepcopy(rows)
        result = coverage.evaluate(rows, SCOPE, CASES, NOW)
        self.assertEqual(result, dict(completed=[DESKTOPS[i] for i in (1, 4, 5)],
                                      remaining=[DESKTOPS[i] for i in (0, 2, 3)]))
        self.assertEqual(rows, before)

    def test_complete_is_independent_of_input_order(self):
        rows = [record(i) for i in reversed(range(6))]
        self.assertEqual(coverage.evaluate(rows, SCOPE, CASES, NOW),
                         dict(completed=DESKTOPS, remaining=[]))

    def test_ambiguous_native_comparisons_hold_even_with_distinct_evidence(self):
        self.invalid([record(), record(attempt=2)])

    def test_pins_must_be_unique_across_runs_roles_and_rehearsals(self):
        for key in ('run_sha256', 'evidence_sha256', 'receipt_sha256'):
            for mode in ('rehearsal', 'native'):
                self.invalid([record(), dict(record(3, mode), **{key: record()[key]})])
        self.invalid([dict(record(), run_sha256=record()['receipt_sha256'])])
        self.invalid([record(), dict(record(1), evidence_sha256=record()['run_sha256'])])
        self.invalid([dict(record(), receipt_sha256=SCOPE)])

    def test_reject_unverified_scope_counts_and_bad_digests(self):
        for key in ('run_sha256', 'evidence_sha256', 'receipt_sha256', 'scope_sha256'):
            for bad in ('0' * 63, 'F' * 64, 'a' * 64 + '\n', None, []):
                self.invalid([dict(record(), **{key: bad})])
        self.invalid([record(), dict(record(3), scope_sha256='b' * 64)])
        self.invalid([record(), dict(record(3), cases=CASES - 1)])
        self.invalid([dict(record(), cases=True)], cases=1)
        self.invalid([dict(record(), cases=float(CASES))])

    def test_reject_stale_future_and_non_integer_times(self):
        for bad in (dict(completed_at=NOW + 1), dict(completed_at=-1), dict(completed_at=True),
                    dict(expires_at=NOW), dict(expires_at=0), dict(expires_at=float(NOW + 1))):
            self.invalid([dict(record(), **bad)])

    def test_invalid_rehearsals_do_not_hide_in_a_complete_batch(self):
        rows = [record(i) for i in range(6)]
        for bad in (dict(expires_at=NOW), dict(scope_sha256='b' * 64), dict(cases=1)):
            self.invalid(rows + [dict(record(mode='rehearsal'), **bad)])

    def test_schema_modes_and_desktop_names_are_closed(self):
        for key in record():
            row = record()
            del row[key]
            self.invalid([row])
        for bad in (dict(note='private'), dict(mode='simulated'), dict(mode=True),
                    dict(platform='linux'), dict(desktop_host='other'), dict(platform={})):
            self.invalid([dict(record(), **bad)])

    def test_invalid_request_is_rejected_before_counting(self):
        for rows in (None, {}, (), [None], ['private']):
            self.invalid(rows)
        self.invalid([], scope='invalid')
        for cases in (0, -1, True, 1.0):
            self.invalid([], cases=cases)
        for now in (-1, True, '1000', 1.0):
            self.invalid([], now=now)


if __name__ == '__main__':
    unittest.main()
