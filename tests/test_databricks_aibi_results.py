"""Synthetic, offline AI/BI result and effective-access evidence."""

from copy import deepcopy
import importlib.util
from pathlib import Path
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'skills/data-model-accelerator/scripts/databricks_aibi_results.py'
spec = importlib.util.spec_from_file_location('databricks_aibi_results', SCRIPT)
results = importlib.util.module_from_spec(spec)
spec.loader.exec_module(results)


def sample(role='allowed'):
    columns = [dict(name='day', type='date', unit='day'), dict(name='id', type='integer', unit='key'),
               dict(name='amount', type='currency', unit='USD', scale=2),
               dict(name='units', type='decimal', unit='kg', scale=3),
               dict(name='rate', type='float', unit='ratio', tolerance='0.001'),
               dict(name='active', type='boolean', unit='flag'), dict(name='region', type='text', unit='label'),
               dict(name='as_of', type='timestamp', unit='UTC')]
    limited = role == 'restricted'
    meta = dict(subject='role-' + role, columns=columns, limit=3, refreshed_at='2026-01-01T00:00:00Z',
                hidden=[], drill=[], download=[], masks=['region'] if limited else [])
    day = '2025-12-31'
    row = [day, 1, '12345678901234567890123.45', '1.009', 0.25, True,
           'Private' if limited else 'North', '2025-12-31T23:59:59.999999Z']
    other = [day, 2, '0.00', None, None, False, 'West', '2025-12-31T00:00:00Z']
    rows = [row] if limited else [row, other, other.copy()]
    subtotal = [day, None, row[2], row[3], None, None, None, None]
    source = dict(meta, complete=True, rows=rows, subtotals=[subtotal], totals=[[None, *subtotal[1:]]])
    expected = [[day, 1]] if limited else [[day, 1], [day, 2], [day, 2]]
    policy = dict(meta, role=role, keys=['day', 'id'], expected_keys=expected)
    if limited:
        policy['mask_values'] = dict(rows=[['Private']], subtotals=[[None]], totals=[[None]])
    if role in ('denied', 'missing_attribute'):
        policy['expected_keys'] = []
        source.update(rows=[], subtotals=[], totals=[])
    return source, deepcopy(source), role, deepcopy(policy)


class DatabricksResultsTests(unittest.TestCase):
    def test_typed_equivalence_preserves_inputs_and_repeated_keys(self):
        for role in ('allowed', 'restricted', 'denied', 'missing_attribute'):
            case = sample(role)
            original = deepcopy(case)
            self.assertEqual(results.compare(*case), [])
            self.assertEqual(case, original)

    def test_order_population_and_duplicate_count_are_obligations(self):
        for change in ('reverse', 'drop', 'different'):
            source, target, role, policy = sample()
            if change == 'reverse':
                target['rows'].reverse()
            elif change == 'drop':
                target['rows'].pop()
            else:
                target['rows'][-1][1] = 3
            self.assertEqual(results.compare(source, target, role, policy), ['population_difference', 'row_difference'])
            self.assertEqual(results.compare(target, deepcopy(target), role, policy), ['population_difference'])

    def test_sections_precision_and_time_boundaries(self):
        for section, reason in (('rows', 'row_difference'), ('subtotals', 'subtotal_difference'),
                                ('totals', 'total_difference')):
            for index, value in ((2, '12345678901234567890123.46'), (3, '1.010'), (5, False),
                                 (7, '2026-01-01T00:00:00Z')):
                source, target, role, policy = sample()
                target[section][0][index] = value
                self.assertIn(reason, results.compare(source, target, role, policy))
        source, target, role, policy = sample()
        target['rows'][1][3] = '0.000'
        self.assertEqual(results.compare(source, target, role, policy), ['row_difference'])
        target = deepcopy(source)
        target['rows'][0][0] = '2026-01-01'
        self.assertIn('population_difference', results.compare(source, target, role, policy))

    def test_only_float_cells_use_approved_absolute_tolerance(self):
        source, target, role, policy = sample()
        for value, expected in ((0.251, []), (0.25100001, ['row_difference']), (None, ['row_difference'])):
            target['rows'][0][4] = value
            self.assertEqual(results.compare(source, target, role, policy), expected)
        target['columns'][4]['tolerance'] = '0.2'
        self.assertEqual(results.compare(source, target, role, policy), ['column_difference'])

    def test_units_subject_limit_and_cut_must_match_approved_scope(self):
        source, target, role, policy = sample()
        target.update(subject='different-role', limit=4, refreshed_at='2026-01-02T00:00:00Z')
        target['columns'][2]['unit'] = 'EUR'
        self.assertEqual(results.compare(target, deepcopy(target), role, policy),
                         ['column_difference', 'limit_difference', 'refresh_difference', 'subject_difference'])

    def test_matching_outputs_do_not_establish_access(self):
        for role in ('allowed', 'restricted'):
            source, target, _, policy = sample(role)
            source['rows'].clear()
            self.assertIn('access_difference', results.compare(source, deepcopy(source), role, policy))
            target['rows'][0][1] = 4
            self.assertIn('population_difference', results.compare(target, deepcopy(target), role, policy))
        for section in ('rows', 'subtotals', 'totals'):
            source, _, role, policy = sample('restricted')
            source[section][0][6] = 'East'
            self.assertEqual(results.compare(source, deepcopy(source), role, policy), ['mask_difference'])

    def test_mask_metadata_and_surface_scope(self):
        source, target, role, policy = sample('restricted')
        target['masks'] = []
        self.assertEqual(results.compare(source, target, role, policy), ['mask_difference'])
        for field in ('hidden', 'drill', 'download'):
            source, target, role, policy = sample('restricted')
            source[field] = ['scope-1']
            self.assertEqual(results.compare(source, deepcopy(source), role, policy), [field + '_difference'])
            policy[field] = ['scope-1']
            self.assertEqual(results.compare(source, deepcopy(source), role, policy), [])

    def test_no_visible_negative_rows_aggregates_or_indirect_exposure(self):
        for role in ('denied', 'missing_attribute'):
            for part in ('rows', 'subtotals', 'totals', 'hidden', 'drill', 'download'):
                source, _, _, policy = sample(role)
                source[part] = ['scope-1'] if part in ('hidden', 'drill', 'download') else sample()[0][part]
                self.assertIn('access_difference', results.compare(source, deepcopy(source), role, policy))

    def test_incomplete_or_untyped_evidence_is_unverified(self):
        for field, value in (('complete', False), ('complete', 1), ('passed', True), ('hidden', None),
                             ('limit', True), ('refreshed_at', '2026-01-01'), ('subject', ''), ('columns', []),
                             ('rows', [[1]]), ('subtotals', [None]), ('download', ['x', 'x'])):
            source, target, role, policy = sample()
            target[field] = value
            with self.assertRaises(ValueError):
                results.compare(source, target, role, policy)
        for index, value in ((0, '2026-02-29'), (1, True), (2, 1.0), (2, '1.105'), (3, '1e3'),
                             (4, float('nan')), (4, float('inf')), (5, 1), (6, 'x' * 65537),
                             (7, '2026-01-01T00:00:00.0000001Z')):
            source, target, role, policy = sample()
            target['rows'][0][index] = value
            with self.assertRaisesRegex(ValueError, '^databricks_aibi.invalid_result_evidence$'):
                results.compare(source, target, role, policy)

    def test_incomplete_policy_or_unapproved_role_stops(self):
        for field in ('keys', 'expected_keys', 'mask_values', 'subject', 'columns', 'hidden', 'drill', 'download'):
            source, target, role, policy = sample('restricted')
            del policy[field]
            with self.assertRaises(ValueError):
                results.compare(source, target, role, policy)
        for field, value in (('keys', []), ('keys', ['id', 'id']), ('role', 'allowed'),
                             ('expected_keys', []), ('mask_values', dict(rows=[], subtotals=[], totals=[]))):
            source, target, role, policy = sample('restricted')
            policy[field] = value
            with self.assertRaises(ValueError):
                results.compare(source, target, role, policy)
        source, target, role, policy = sample('denied')
        policy['expected_keys'] = [['2026-01-01', 1]]
        with self.assertRaises(ValueError):
            results.compare(source, target, role, policy)

    def test_empty_filtered_state_requires_independent_permission(self):
        for role in ('allowed', 'restricted'):
            source, target, _, policy = sample(role)
            source.update(rows=[], subtotals=[], totals=[])
            policy['expected_keys'] = []
            if role == 'restricted':
                policy['mask_values'] = dict(rows=[], subtotals=[], totals=[])
            with self.assertRaises(ValueError):
                results.check_policy(policy, role)
            policy['allow_empty'] = True
            self.assertIsNone(results.check_policy(policy, role))
            self.assertEqual(results.compare(source, deepcopy(source), role, policy), [])
            self.assertIn('population_difference', results.compare(source, target, role, policy))
        for role in ('allowed', 'restricted', 'denied', 'missing_attribute'):
            _, _, _, policy = sample(role)
            with self.assertRaises(ValueError):
                results.check_policy(dict(policy, allow_empty=True), role)
