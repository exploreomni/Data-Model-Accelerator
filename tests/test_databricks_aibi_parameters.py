"""Synthetic AI/BI parameter controls and independently supplied model evidence."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import unittest


_FIXTURE = Path(__file__).with_name('test_databricks_aibi_model.py')
_spec = importlib.util.spec_from_file_location('aibi_model_fixture', _FIXTURE)
fixture = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fixture)
cases = fixture.model.handoff._local('databricks_aibi_cases')


def parameter_widget(dataset='orders', keyword='as_of', kind='filter-date-picker'):
    """One named, typed scalar parameter for use in a synthetic table dashboard."""
    query = dict(datasetName=dataset, parameters=[dict(name=keyword, keyword=keyword)])
    spec = dict(widgetType=kind, version=2, encodings=dict(fields=[dict(queryName='main', parameterName=keyword)]))
    return dict(position=dict(x=0, y=4, width=1, height=1),
                widget=dict(name='choose', queries=[dict(name='main', query=query)], spec=spec))


def sample(kind='filter-date-picker', data_type='DATE'):
    case = fixture.DatabricksAIBIModel()
    case.setUp()
    case.target.update(account_id='demo', origin='https://analytics.example')
    case.evidence['parameters'] = ['as_of']
    params = [dict(keyword='as_of', dataType=data_type)]
    case.dataset.update(parameters=params, definition=dict(name='orders', datasetType='table',
                        tableName='demo.sales.orders', parameters=params))
    entry = parameter_widget(kind=kind)
    queries = entry['widget']['queries']
    control = dict(scope='page', bindings=[dict(query_id='main', dataset_id='orders', type='parameters',
                                                values=queries[0]['query']['parameters'])])
    case.asset['pages'][0]['placement_ids'].append('p5')
    case.asset['placements'].append(dict(id='p5', widget_id='choose', page_id='a', kind=kind,
                                         dataset_ids=['orders'], queries=queries, definition=entry, control=control))
    case.repin()
    return case


class ParameterTests(unittest.TestCase):
    def control_asset(self, kind='filter-date-picker', data_type='DATE'):
        asset = sample(kind, data_type).asset
        for item in asset['placements'][:-1]:
            item.update(control=None, definition=dict(widget=dict(spec={})))
        return asset

    def test_control_cases_check_expected_type_cardinality_and_calendar(self):
        asset = self.control_asset()
        row = dict(default=['2026-01-01'], change=['2026-02-01'], required=True, affected=['p1'])
        states = cases.states(asset, {'p5': row}, [])
        self.assertEqual({c['state'] for c in states}, {'default', 'change', 'reset'})
        for values in ([], ['2026-01-03', '2026-02-01'], [True], [1], ['2026-02-29'], ['20260101'],
                       ['2026-01-02T01:00:00Z']):
            for field in ('default', 'change'):
                with self.subTest(field=field, values=values), self.assertRaisesRegex(cases.access.Hold, 'control_required'):
                    cases.states(asset, {'p5': dict(row, **{field: values})}, [])
        row.update(required=False, default=[])
        states = cases.states(asset, {'p5': row}, [])
        self.assertIn('clear', {c['state'] for c in states})

    def test_parameter_values_and_affected_tiles_must_match_the_binding(self):
        for widget in ('filter-single-select', 'filter-text-entry'):
            asset = self.control_asset(widget, 'STRING')
            row = dict(default=[], change=['North'], required=False, affected=['p1'])
            self.assertTrue(cases.states(asset, {'p5': row}, []))
            for values in ([False], [2], ['North', 'West']):
                with self.assertRaisesRegex(cases.access.Hold, 'control_required'):
                    cases.states(asset, {'p5': dict(row, change=values)}, [])
            asset['placements'][0]['dataset_ids'] = ['different']
            with self.assertRaisesRegex(cases.access.Hold, 'control_required'):
                cases.states(asset, {'p5': row}, [])
            asset['placements'][0]['dataset_ids'] = ['orders']
            asset['datasets'][0]['parameters'][0]['dataType'] = 'DATE'
            with self.assertRaisesRegex(cases.access.Hold, 'control_required'):
                cases.states(asset, {'p5': row}, [])

    def test_supported_bindings_require_a_matching_target(self):
        for kind, data_type in (('filter-date-picker', 'DATE'), ('filter-text-entry', 'STRING'),
                                ('filter-single-select', 'STRING')):
            case = sample(kind, data_type)
            self.assertIn('parameter_bindings_unverified', case.assess()['dependencies'][0]['gaps'])
            case.equivalent()
            report = case.assess()
            self.assertFalse(report['blockers'])
            row, = [r for r in report['mappings'] if r['kind'] == 'parameter']
            self.assertEqual(row['status'], 'reuse_candidate')
            self.assertEqual(row['definition']['keyword'], 'as_of')
            self.assertEqual(row['definition']['data_type'], data_type)
            self.assertEqual(row['definition']['placement_id'], 'p5')
            self.assertEqual(row['definition']['query_id'], 'main')
            self.assertNotIn('SELECT', str(row))

    def test_target_binding_and_account_changes_require_fresh_evidence(self):
        for key in ('account_id', 'origin', 'revision', 'revision_sha256'):
            case = sample()
            case.equivalent()
            case.target[key] = 'e' * 64
            self.assertIn('parameter_bindings_unverified', case.assess()['dependencies'][0]['gaps'])
        for field in ('keyword', 'data_type', 'query_id', 'query_sha256', 'placement_sha256',
                      'context_sha256', 'target_revision_sha256', 'scope_sha256'):
            case = sample()
            case.equivalent()
            row, = [r for r in case.target['definitions'] if r['kind'] == 'parameter']
            row['definition'][field] = 'f' * 64
            self.assertIn('parameter_bindings_unverified', case.assess()['dependencies'][0]['gaps'])

    def test_unresolved_and_mixed_references_remain_blocked(self):
        for issue in ('query', 'encoding', 'binding', 'type', 'mixed', 'alias', 'missing',
                      'duplicate', 'sql', 'nested', 'unknown', 'semantic'):
            case = sample()
            placed = case.asset['placements'][-1]
            widget = placed['definition']['widget']
            query = placed['queries'][0]['query']
            if issue == 'query':
                widget['spec']['encodings']['fields'][0]['queryName'] = 'other'
            elif issue == 'encoding':
                widget['spec']['encodings']['fields'][0]['parameterName'] = 'other'
            elif issue == 'binding':
                placed['control']['bindings'][0]['dataset_id'] = 'other'
            elif issue == 'type':
                case.dataset['parameters'][0]['dataType'] = 'STRING'
            elif issue == 'mixed':
                query['fields'] = [dict(name='region', expression='region')]
            elif issue == 'alias':
                query['parameters'][0]['name'] = 'other'
            elif issue == 'missing':
                query.pop('parameters')
            elif issue == 'duplicate':
                duplicate = deepcopy(placed)
                duplicate.update(id='p6', widget_id='again')
                duplicate['definition']['widget']['name'] = 'again'
                case.asset['pages'][0]['placement_ids'].append('p6')
                case.asset['placements'].append(duplicate)
            elif issue == 'sql':
                case.dataset.update(sql='SELECT region FROM demo.sales.orders WHERE day = :as_of', kind='sql')
            elif issue == 'nested':
                case.dataset['definition']['source'] = dict(query='SELECT region FROM demo.sales.orders')
            elif issue == 'unknown':
                query['parameters'][0]['fallback'] = 'other'
            else:
                case.evidence['parameters'] = ['other']
            case.repin()
            case.equivalent()
            report = case.assess()
            self.assertIn('parameter_bindings_unverified', report['dependencies'][0]['gaps'], issue)
            self.assertNotIn('reuse_candidate', str(report), issue)

    def test_matched_parameter_cannot_override_access_or_measure_gaps(self):
        for missing in ('denied', 'totals'):
            case = sample()
            case.equivalent()
            rows = case.target['access'] + case.target['definitions']
            row, = [r for r in rows if missing in r.get('checks', {})]
            del row['checks'][missing]
            report = case.assess()
            self.assertTrue(report['blockers'])
            self.assertIn('comparison_required', str(report['blockers']))
            if missing == 'denied':
                self.assertNotIn('reuse_candidate', str(report))
