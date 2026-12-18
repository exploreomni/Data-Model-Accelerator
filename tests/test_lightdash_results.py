"""Synthetic observations for the standalone Lightdash result comparison."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'skills/data-model-accelerator/scripts/lightdash_results.py'
spec = importlib.util.spec_from_file_location('lightdash_results', SCRIPT)
results = importlib.util.module_from_spec(spec)
spec.loader.exec_module(results)


def observation(**changes):
    base = dict(columns=['day', 'cents', 'verified'], complete=True,
                rows=[['2026-08-13', 10, False], ['2026-08-14', 21, True]],
                subtotals=[['2026-08-13', 10, None], ['2026-08-14', 21, None]],
                totals=[[None, 31, None]])
    base.update(changes)
    return base


class ResultTests(unittest.TestCase):
    def test_complete_and_filtered_empty_matches(self):
        for role in ('allowed', 'restricted'):
            for source in (observation(), observation(rows=[], subtotals=[], totals=[])):
                self.assertIsNone(results.compare(source, deepcopy(source), role))

    def test_exact_scalar_types_and_values(self):
        for a, b in ((False, 0), (1, True), (1, 1.0), (None, ''), ('2026-08-14', '2026-08-13'),
                     (2**60, 2**60 + 1), (1.0, 1.0000000001)):
            left = observation(rows=[['day', a, None]])
            right = observation(rows=[['day', b, None]])
            self.assertEqual(results.compare(left, right, 'allowed'), 'row_difference')

    def test_columns_order_grain_and_aggregate_differences(self):
        source = observation()
        for part, replacement, reason in (
            ('columns', ['day', 'verified', 'cents'], 'column_difference'),
            ('columns', ['day', 'amount', 'verified'], 'column_difference'),
            ('rows', source['rows'][::-1], 'row_difference'),
            ('rows', source['rows'] * 2, 'row_difference'),
            ('subtotals', source['subtotals'][::-1], 'subtotal_difference'),
            ('subtotals', [], 'subtotal_difference'),
            ('totals', [[None, 31.0, None]], 'total_difference'),
            ('totals', [], 'total_difference'),
        ):
            self.assertEqual(results.compare(source, observation(**{part: replacement}), 'restricted'), reason)

    def test_denied_roles_reject_even_matching_aggregate_leaks(self):
        empty = observation(rows=[], subtotals=[], totals=[])
        for role in ('denied', 'missing_attribute'):
            self.assertIsNone(results.compare(empty, deepcopy(empty), role))
            for part in ('rows', 'subtotals', 'totals'):
                leak = dict(empty, **{part: [[None, 0, None]]})
                for left, right in ((empty, leak), (leak, empty), (leak, deepcopy(leak))):
                    self.assertEqual(results.compare(left, right, role), 'access_difference')

    def test_incomplete_or_malformed_results_are_never_evidence(self):
        valid = observation()
        for malformed in (None, [], {}, {k:v for k, v in valid.items() if k != 'subtotals'},
                          observation(extra=True), observation(complete=1), observation(complete=False),
                          observation(totals=valid['totals'] * 2), observation(rows={}),
                          observation(columns=[]), observation(columns=['day', 'day', 'verified']),
                          observation(columns=['day', [], 'verified']), observation(columns=['day', ' ', 'verified']),
                          observation(columns=['day', ' cents', 'verified'])):
            for left, right in ((valid, malformed), (malformed, valid)):
                self.assertEqual(results.compare(left, right, 'allowed'), 'invalid_result')
        for role in ('admin', None, []):
            self.assertEqual(results.compare(valid, valid, role), 'invalid_result')

    def test_every_section_requires_positional_rows_of_finite_json_scalars(self):
        for part in ('rows', 'subtotals', 'totals'):
            for row in (None, ('day', 10, True), [], [1, 2], [1, 2, 3, 4],
                        [None, [], None], [None, {}, None], [None, b'bytes', None],
                        [None, float('inf'), None], [None, -float('inf'), None], [None, float('nan'), None]):
                bad = observation(**{part: [row]})
                self.assertEqual(results.compare(bad, deepcopy(bad), 'allowed'), 'invalid_result')


if __name__ == '__main__':
    unittest.main()
