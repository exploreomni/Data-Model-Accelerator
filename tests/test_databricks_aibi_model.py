"""Synthetic, offline AI/BI assessment cases. No warehouse or Omni access."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/data-model-accelerator/scripts'
spec = importlib.util.spec_from_file_location('databricks_aibi_model', SCRIPTS / 'databricks_aibi_model.py')
model = importlib.util.module_from_spec(spec)
spec.loader.exec_module(model)
digest = model.digest


class DatabricksAIBIModel(unittest.TestCase):
    def setUp(self):
        self.dataset = dict(id='orders', kind='table', sql=None, fields=[dict(name='amount')],
                            source_objects=['demo.sales.orders'], parameters=[])
        self.asset = dict(asset_id='board', asset_type='dashboard', revision='draft-1', provisional=False,
                          dependencies=['dataset:orders'], datasets=[self.dataset], issues=[],
                          pages=[dict(id='a', placement_ids=['p1', 'p2']), dict(id='b', placement_ids=['p3', 'p4'])],
                          placements=[dict(id='p' + n, page_id=page, widget_id='w' + n, kind='counter',
                                           dataset_ids=['orders'], queries=[dict(name='main', query=dict(
                                               datasetName='orders', fields=[dict(name='amount', expression='SUM(amount)')]))])
                                      for n, page in zip('1234', 'aabb')])
        self.inventory = dict(schema='databricks-aibi-inventory.v1', instance='synthetic', version='draft',
                              revision='draft-1',
                              platform='databricks_aibi', coverage='complete', issues=[], assets=[self.asset])
        self.table = dict(name='orders', catalog_name='demo', schema_name='sales', table_type='MANAGED',
                          table_id='t1', columns=[dict(name='amount', type_text='decimal(18,2)', nullable=True),
                                                  dict(name='region', type_text='string', nullable=False)])
        self.evidence = dict(asset_id='board', dataset_id='orders', dataset_sha256=digest(self.dataset),
                             tables=[self.table], grain='order', timezone='UTC', nulls='preserve',
                             fields=[dict(id='amount', kind='measure', expression='SUM(amount)',
                                          data_type='decimal(18,2)', aggregation='sum'),
                                     dict(id='region', kind='dimension', expression='region',
                                          data_type='string', aggregation='none')],
                             parameters=[], joins=[], access=dict(mode='viewer', identity='role-a',
                                                                audience=['team-a'], row_filters=[], masks=[]))
        self.semantic = dict(schema='databricks-aibi-semantic.v1', instance='synthetic',
                             inventory_sha256=digest(self.inventory), datasets=[self.evidence])
        self.target = dict(schema='omni-model-snapshot.v1', model_id='m', revision='r1',
                           revision_sha256='a'*64, definitions=[], access=[])

    def repin(self):
        self.semantic['inventory_sha256'] = digest(self.inventory)
        self.evidence['dataset_sha256'] = digest(self.dataset)

    def wave(self):
        return dict(schema='databricks-aibi-wave.v1', mode='migration', method='accelerator',
                    execution_performed=False, treatment='preserve', source_version='draft',
                    source_revision='draft-1', model_revision=(self.target or {}).get('revision'),
                    scope_sha256=digest(self.inventory),
                    source_platform='databricks_aibi', instance='synthetic', coordinator='dma',
                    destination='dashboard', engagement_id='synthetic', model_id='m',
                    selected=[dict(asset_type='dashboard', asset_id='board', priority=1)],
                    inventory_sha256=digest(self.inventory), semantic_sha256=digest(self.semantic),
                    target_sha256=digest(self.target), receipt_sha256='b'*64,
                    target_write_authority=False, migration_accepted=False)

    def assess(self, wave=None):
        return model.plan(self.inventory, wave or self.wave(), self.semantic, self.target)

    def equivalent(self):
        for row in self.assess()['mappings']:
            kind = row['kind']
            match = dict(source_id=row['source_id'], target_id='omni.' + row['source_id'],
                         definition=deepcopy(row['definition']), kind=kind, scope='shared', evidence_sha256='c'*64)
            if kind in model._CASES:
                match['checks'] = {}
                for case in model._CASES[kind]:
                    count = 0 if case in ('denied', 'missing_attribute') else 3
                    observation = dict(source_sha256=digest(case), target_sha256=digest(case),
                                       source_rows=count, target_rows=count, ran=True, passed=True)
                    if kind == 'access':
                        observation['subject'] = 'role-' + case
                    observation['scope_sha256'] = model.comparison_scope(self.wave(), self.target, match, case, observation)
                    match['checks'][case] = observation
            self.target['access' if kind == 'access' else 'definitions'].append(match)

    def test_missing_evidence_retains_every_consumer(self):
        self.target = self.semantic = None
        report = self.assess()
        self.assertEqual(len(report['placements']), 4)
        self.assertEqual(len(report['dependencies']), 1)
        self.assertEqual(report['dependencies'][0]['placement_ids'], ['p1', 'p2', 'p3', 'p4'])
        self.assertIn('target_revision_unverified', report['blockers'])
        self.assertIn('semantic_evidence_missing', report['dependencies'][0]['gaps'])
        self.assertEqual(report['proposals'], [])
        self.assertEqual(report, json.loads(json.dumps(report)))

    def test_selected_scope_only_and_no_mutation(self):
        other = dict(self.asset, asset_id='outside', issues=['unselected'])
        self.inventory['assets'].append(other)
        self.semantic['datasets'].append(dict(self.evidence, asset_id='outside', tables=[{'tables': []}]))
        self.repin()
        before = deepcopy([self.semantic, self.inventory, self.target])
        with patch.object(model.databricks, 'parse', wraps=model.databricks.parse) as parse:
            report = self.assess()
            self.assertEqual(parse.call_count, 1)
        self.assertEqual(before, [self.semantic, self.inventory, self.target])
        self.assertNotIn('outside', str(report))
        self.assertEqual(len(report['proposals']), 2)
        self.assertEqual(self.assess(), report)

    def test_foreign_and_stale_snapshots_rejected(self):
        for record, key, value in [(self.semantic, 'instance', 'elsewhere'), (self.target, 'model_id', 'other'),
                                   (self.evidence, 'dataset_sha256', 'f'*64), (self.semantic, 'inventory_sha256', 'f'*64)]:
            with self.subTest(key=key):
                original = record[key]
                record[key] = value
                with self.assertRaises(ValueError):
                    self.assess()
                record[key] = original
        for key, value in [('method', 'importer'), ('selected', []), ('target_write_authority', True),
                           ('migration_accepted', True), ('semantic_sha256', 'f'*64), ('target_sha256', 'f'*64)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.assess(dict(self.wave(), **{key: value}))

    def test_no_optional_parser_for_sql_views_or_embedded_envelopes(self):
        self.dataset.update(kind='sql', sql='SELECT COUNT(DISTINCT region) OVER () FROM demo.sales.orders '
                            'WHERE created_at > :start_date GROUP BY region')
        self.table.update(table_type='VIEW', view_definition='SELECT amount FROM demo.sales.facts')
        self.repin()
        with patch.object(model.databricks, 'parse_sql', side_effect=AssertionError('unexpected_parser')):
            report = self.assess()
            dependency = report['dependencies'][0]
            self.assertTrue({'grouping', 'windows', 'distinct', 'parameters'} <= set(dependency['signals']))
            self.assertTrue({'sql_lineage_unverified', 'parameter_bindings_unverified',
                             'view_lineage_unverified'} <= set(dependency['gaps']))
            self.assertNotIn('SELECT', str(report))
            self.assertIn(digest(self.dataset), str(report))
            self.evidence['tables'] = [dict(tables=[self.table])]
            with self.assertRaisesRegex(ValueError, 'table_info_required'):
                self.assess()

    def test_prior_sql_report_must_match_the_captured_dataset(self):
        from source_adapters.base import Report
        sql = 'SELECT amount FROM demo.sales.orders'
        self.dataset.update(kind='sql', sql=sql)
        self.repin()
        prior = Report('databricks', {'activity.sql': sql})
        owner = prior.object('activity.sql', '$sql', 'query', 'activity')
        prior.dependency('activity.sql', '$sql', owner, 'demo.sales.orders', kind='reads_from')
        prior.cover('activity.sql', 'partial')
        self.evidence['sql_report'] = dict(prior.finish(), component_sha256='a'*64)
        with patch.object(model.databricks, 'parse_sql', side_effect=AssertionError('unexpected_parser')):
            item = self.assess()['dependencies'][0]
            self.assertEqual(item['unresolved'][-1]['target'], 'demo.sales.orders')
            self.assertIn('sql_lineage_unverified', item['gaps'])
            self.dataset.update(sql='SELECT region FROM demo.sales.orders')
            self.repin()
            with self.assertRaisesRegex(ValueError, 'invalid_sql_evidence'):
                self.assess()

    def test_supplied_comparisons_are_only_offline_candidates(self):
        self.equivalent()
        report = self.assess()
        self.assertEqual({m['status'] for m in report['mappings']}, {'reuse_candidate'})
        self.assertIn('databricks.visibility_unverified', report['dependencies'][0]['gaps'])
        self.assertFalse(report['blockers'])
        self.assertFalse(report['proposals'])
        self.target['revision'] = 'r2'
        self.assertNotIn('reuse_candidate', str(self.assess()))

    def test_incomplete_or_mismatched_checks_cannot_claim_equivalence(self):
        self.equivalent()
        row = self.target['definitions'][0]
        case = row['checks']['rows']
        case['target_sha256'] = digest('same total different rows')
        case['scope_sha256'] = model.comparison_scope(self.wave(), self.target, row, 'rows', case)
        self.assertIn('measure_comparison_required', str(self.assess()['blockers']))
        self.target['access'][0]['checks']['missing_attribute']['ran'] = False
        self.assertNotIn('reuse_candidate', str(self.assess()))

    def test_changed_catalog_policy_invalidates_field_reuse(self):
        self.table['row_filter'] = dict(function_name='demo.policy.region', input_column_names=['region'])
        self.table['columns'][0]['mask'] = dict(function_name='demo.policy.mask_amount')
        self.equivalent()
        self.table['columns'][0]['mask']['function_name'] = 'demo.policy.alternate'
        result = self.assess()
        self.assertNotIn('reuse_candidate', str(result))
        self.assertIn('definition_mismatch', str(result['blockers']))
        self.assertEqual({d['kind'] for d in result['dependencies'][0]['unresolved']},
                         {'row_filter_function', 'column_mask_function'})

    def test_topics_labels_and_ambiguous_matches(self):
        self.target['definitions'] = [dict(label='amount')]
        self.assertEqual(len(self.assess()['proposals']), 2)
        self.equivalent()
        dimension = self.target['definitions'][-1]
        dimension.update(scope='topic')
        self.assertIn('unjustified_topic_exception', str(self.assess()['blockers']))
        dimension.update(exception='business_context', topic_id='sales', explanation='Sales-specific region naming')
        self.assertEqual(self.assess()['mappings'][-1]['status'], 'reuse_candidate')
        self.target['definitions'].append(dimension)
        self.assertIn('ambiguous_target', str(self.assess()['blockers']))

    def test_join_requires_independent_fanout_and_unmatched_checks(self):
        self.evidence['joins'] = [dict(id='parent', left='t1', right='t1', on='parent_id = id',
                                       relationship='many_to_one')]
        self.equivalent()
        del self.target['definitions'][0]['checks']['fanout']
        result = self.assess()
        self.assertIn('join_comparison_required', str(result['blockers']))
        self.assertEqual(result['mappings'][-1]['status'], 'definition_match_only')

    def test_widget_local_calculation_is_not_a_governed_measure(self):
        query = self.asset['placements'][1]['queries'][0]['query']
        query['fields'][0]['expression'] = 'COUNT(DISTINCT amount)'
        query['fields'].append(dict(name='running', expression='SUM(amount) OVER ()'))
        query['parameters'] = [dict(name='date')]
        self.repin()
        self.equivalent()
        report = self.assess()
        self.assertNotIn('reuse_candidate', str(report))
        self.assertTrue({'widget_field_unmapped', 'widget_expression_review',
                         'parameter_bindings_unverified'} <= set(report['dependencies'][0]['gaps']))
        self.assertIn('windows', report['placements'][1]['queries'][0]['fields'][1]['signals'])

    def test_no_name_based_or_table_type_shortcut(self):
        self.table['table_type'] = 'METRIC_VIEW'
        self.table['catalog_name'] = 'other'
        self.equivalent()
        result = self.assess()
        self.assertNotIn('reuse_candidate', str(result))
        self.assertTrue({'unresolved_source_objects', 'catalog_type_mismatch',
                         'databricks.view_definition_missing'} <= set(result['dependencies'][0]['gaps']))

    def test_unknown_access_and_duplicate_identity(self):
        del self.evidence['access']['audience']
        self.equivalent()
        self.assertNotIn('reuse_candidate', str(self.assess()))
        self.evidence['fields'].append(self.evidence['fields'][0])
        with self.assertRaisesRegex(ValueError, 'duplicate_id'):
            self.assess()

    def test_private_key_shape_rejected_before_assessment(self):
        self.evidence['access']['authorization'] = None
        with self.assertRaisesRegex(ValueError, 'private_material'):
            self.assess()

    def test_unverified_semantics_and_asset_coverage_remain_visible(self):
        self.asset['placements'].pop()
        self.asset['placements'][0]['dataset_ids'].append('missing')
        self.dataset['kind'] = 'local_metric_view'
        del self.evidence['access']['masks']
        del self.evidence['grain']
        self.repin()
        result = self.assess()
        for code in ('page_coverage_mismatch', 'missing_dataset', 'metric_view_definition_review',
                     'source_access_unknown', 'grain_unknown'):
            self.assertIn(code, str(result['blockers']))


if __name__ == '__main__':
    unittest.main()
