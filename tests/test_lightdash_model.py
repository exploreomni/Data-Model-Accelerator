"""Synthetic exported definitions. No source or target connection is used."""
import importlib.util
import json
from pathlib import Path
import unittest


SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/data-model-accelerator/scripts'
spec = importlib.util.spec_from_file_location('model', SCRIPTS / 'lightdash_model.py')
model = importlib.util.module_from_spec(spec)
spec.loader.exec_module(model)
from source_adapters import registry

digest = model.digest


def field(table, name, kind='number', sql=None):
    return dict(name=name, table=table, type=kind, sql=sql or '${TABLE}.' + name)


def table(name):
    return dict(name=name, sqlTable='analytics.' + name, primaryKey=['id'],
                dimensions={'id': field(name, 'id')}, metrics={})


def snapshot():
    orders = table('orders')
    orders['metrics']['revenue'] = field('orders', 'revenue', 'sum', '${TABLE}.amount')
    scope = dict(instance='lightdash:' + digest(['example', 'p1']), project_id='p1', revision='r1')
    semantic = dict(schema='lightdash-semantic.v1', **scope, timezone='UTC', fiscal_start_month=1,
                    access=dict(content_permissions=[], user_attributes=[]),
                    explores=[dict(name='orders', baseTable='orders', joinedTables=[], tables={'orders': orders})])
    chart = dict(asset_type='chart', asset_id='c1', title='Sales', tables=['orders'], dependencies=['table:orders'],
                 definition={'tableName': 'orders', 'metricQuery': {'dimensions': ['orders_id'],
                                                                  'metrics': ['orders_revenue']}})
    dashboard = dict(asset_type='dashboard', asset_id='c1', title='Sales', dependencies=['chart:c1', 'table:orders'],
                     tables=['orders'], placements=[dict(tile_id=t, chart_id='c1') for t in ('t1', 't2')])
    inventory = dict(schema='lightdash-inventory.v1', platform='lightdash', **scope, source_sha256='1'*64,
                     coverage='complete', issues=[], assets=[dashboard, chart, dict(chart, asset_id='c2')])
    target = dict(schema='omni-model-snapshot.v1', model_id='demo', revision='t1', revision_sha256='b'*64,
                  definitions=[], access=[])
    return inventory, semantic, target


class LightdashModel(unittest.TestCase):
    def setUp(self):
        self.inventory, self.semantic, self.target = snapshot()
        self.explore = self.semantic['explores'][0]
        self.orders = self.explore['tables']['orders']
        self.chart = self.inventory['assets'][1]

    def wave(self):
        return dict(schema='lightdash-wave.v1', source_sha256=self.inventory['source_sha256'],
                    inventory_sha256=digest(self.inventory), semantic_sha256=digest(self.semantic),
                    target_sha256=digest(self.target), coordinator='dma', destination='app',
                    mode='migration', method='accelerator', source_platform='lightdash', engagement_id='pilot',
                    instance=self.inventory['instance'], project_id=self.inventory['project_id'],
                    source_revision=self.inventory['revision'], model_id=self.target.get('model_id'),
                    receipt_sha256='4'*64, target_write_authority=False, migration_accepted=False,
                    selected=[dict(asset_type='dashboard', asset_id='c1', priority=1)])

    def run_plan(self, wave=None):
        return model.plan(self.inventory, wave or self.wave(), self.semantic, self.target)

    def equivalent(self):
        for row in self.run_plan()['mappings']:
            data = dict(source_id=row['source_id'], target_id='omni.' + row['source_id'], kind=row['kind'],
                        scope='shared', definition=row['definition'], evidence_sha256='c'*64)
            if row['kind'] == 'access':
                data['checks'] = {k: dict(source_sha256=digest(k), target_sha256=digest(k))
                                  for k in ('allowed', 'denied', 'missing_attribute')}
                self.target['access'].append(data)
            else:
                if row['kind'] == 'join':
                    data['fanout_sha256'] = 'f'*64
                self.target['definitions'].append(data)

    def join(self):
        self.explore['tables']['customers'] = table('customers')
        self.orders['dimensions']['buyer'] = field('orders', 'buyer')
        self.explore['joinedTables'].append(dict(table='customers', relationship='many-to-one',
                                              sqlOn='${orders.buyer} = ${customers.id}', type='left'))

    def test_real_registry_retains_lightdash_formulas_and_references(self):
        self.join()
        raw = json.dumps(self.semantic)
        output = registry.parse('lightdash', {'scope.json': raw})
        self.assertEqual(output['source_files'][0]['status'], 'parsed')
        self.assertFalse(output['execution_performed'])
        self.assertEqual(output['native_validation'], 'not_run')
        self.assertEqual(output['export_completeness'], 'not_established')
        self.assertIn('${TABLE}.amount', [row['text'] for row in output['expressions']])
        self.assertEqual(output['dependencies'][0]['target'], 'orders/table/customers')
        self.assertIn('orders/metric/orders/revenue', [item['native_id'] for item in output['objects']])

    def test_registry_cannot_silently_drop_unsupported_or_unbound_exports(self):
        for value in ('{}', '{"name":"x","name":"y"}', json.dumps(self.explore)):
            output = registry.parse('lightdash', {'unknown.json': value, 'data.bin': 'opaque'})
            self.assertEqual([v['status'] for v in output['source_files']], ['unsupported', 'partial'])
            self.assertTrue(output['gaps'])

    def test_credential_shaped_metadata_does_not_enter_reports(self):
        self.orders['clientSecret'] = 'do-not-echo'
        output = registry.parse('lightdash', {'scope.json': json.dumps(self.semantic)})
        self.assertTrue(output['gaps'])
        self.assertNotIn('do-not-echo', str(output))
        with self.assertRaisesRegex(ValueError, 'credential_material'):
            self.run_plan()

    def test_branch_proposal_depends_only_on_selected_assets(self):
        self.inventory['assets'][2].update(issues=['out_of_scope'])
        before = digest([self.inventory, self.semantic, self.target])
        output = self.run_plan()
        self.assertEqual(before, digest([self.inventory, self.semantic, self.target]))
        self.assertEqual(output['summary']['proposals'], 3)
        self.assertTrue(output['blockers'])
        self.assertTrue(all(m['assets'] == ['dashboard:c1'] for m in output['mappings']))
        self.assertEqual(output['branch']['action'], 'proposal_only')
        self.assertFalse(output['execution_performed'] or output['target_write_authority'] or output['migration_accepted'])
        self.assertEqual(output, json.loads(json.dumps(output)))

    def test_equivalent_definitions_and_permissions_can_be_reused_without_writes(self):
        self.equivalent()
        self.inventory['assets'][0]['title'] = 'Renamed'
        output = self.run_plan()
        self.assertEqual(output['blockers'], [])
        self.assertEqual(output['summary']['reused'], 4)
        self.assertEqual(output['proposals'], [])
        self.assertFalse(output['target_write_authority'])

    def test_no_title_collision_or_duplicate_target_shortcut(self):
        self.target['definitions'] = [dict(title='Revenue', kind='metric')]
        self.assertEqual(self.run_plan()['summary']['reused'], 0)
        self.equivalent()
        self.target['definitions'].append(self.target['definitions'][-1])
        self.assertIn('ambiguous_target:orders/metric/orders/revenue', self.run_plan()['blockers'])

    def test_reuse_requires_expression_grain_calendar_and_null_equivalence(self):
        self.equivalent()
        for record, key, changed in [(self.orders, 'primaryKey', ['id', 'state']),
                                     (self.orders['metrics']['revenue'], 'sql', 'COALESCE(${TABLE}.amount,0)'),
                                     (self.orders['metrics']['revenue'], 'type', 'average'),
                                     (self.orders['metrics']['revenue'], 'filters', [{'country': 'GB'}]),
                                     (self.semantic, 'timezone', 'America/Chicago'),
                                     (self.semantic, 'fiscal_start_month', 4)]:
            with self.subTest(key=key):
                before = record.copy()
                record[key] = changed
                self.assertTrue(self.run_plan()['blockers'])
                record.clear()
                record.update(before)

    def test_topic_exception_needs_a_real_dependency_and_reason(self):
        self.equivalent()
        metric = self.target['definitions'][-1]
        metric.update(scope='topic')
        self.assertTrue(self.run_plan()['blockers'])
        metric.update(topic_id='t1', exception='business_context', explanation='The definition is scoped to returns.')
        result = self.run_plan()
        self.assertFalse(result['blockers'])
        self.assertIn('business_context', [x.get('exception') for x in result['mappings']])

    def test_join_conditions_and_post_join_access_are_separate(self):
        self.join()
        self.orders['sqlWhere'] = '${orders.id} > 10'
        self.orders['requiredAttributes'] = {'region': ['East']}
        self.equivalent()
        self.assertFalse(self.run_plan()['blockers'])
        policy = self.target['access'][0]['definition']['native']
        self.assertEqual(policy['row_and_field_rules']['orders/table/orders']['sqlWhere'], '${orders.id} > 10')
        self.assertEqual(policy['join_conditions']['orders/join/customers']['relationship'], 'many-to-one')
        join = next(d for d in self.target['definitions'] if d['kind'] == 'join')
        del join['fanout_sha256']
        self.assertIn('fanout_evidence_required:orders/join/customers', self.run_plan()['blockers'])
        self.explore['joinedTables'][0]['relationship'] = 'one-to-many'
        self.assertIn('unverified_or_different_target:orders/join/customers', self.run_plan()['blockers'])

    def test_no_role_proof_or_changed_content_permissions_holds(self):
        self.equivalent()
        checks = self.target['access'][0]['checks']
        for case in checks:
            saved = checks[case].copy()
            checks[case]['target_sha256'] = '0'*64
            self.assertIn('access_evidence_required:orders/access', self.run_plan()['blockers'])
            checks[case] = saved
        self.semantic['access']['content_permissions'] = [{'space': 's1', 'role': 'Viewer'}]
        self.assertIn('unverified_or_different_target:orders/access', self.run_plan()['blockers'])
        del self.semantic['access']
        self.assertIn('source_access_unknown', self.run_plan()['blockers'])

    def test_malformed_source_access_is_not_evidence_even_with_an_identical_target(self):
        for item in (dict(user_attributes=[None]), dict(user_attributes=[True]), dict(user_attributes=[' ']),
                     dict(content_permissions=[True]), dict(content_permissions=[{}]),
                     dict(content_permissions=[dict(space='s1', role=False)])):
            with self.subTest(item=item):
                self.semantic['access'] = dict(dict(content_permissions=[], user_attributes=[]), **item)
                self.target.update(definitions=[], access=[])
                self.equivalent()
                self.assertIn('source_access_unknown', self.run_plan()['blockers'])

    def test_legacy_pairs_reject_extra_failed_unknown_or_copied_checks(self):
        self.equivalent()
        access = self.target['access'][0]
        checks = access['checks']
        restricted = dict(source_sha256=digest('r'), target_sha256=digest('r'))
        access['checks'] = dict(checks, restricted=restricted)
        self.assertFalse(self.run_plan()['blockers'])
        for change in (dict(denied=checks['allowed']), dict(restricted=dict(restricted, target_sha256='d'*64)),
                       dict(restricted_user={'status':'failed'}), dict(unknown=restricted),
                       dict(missing_attribute=dict(checks['missing_attribute'], ran=False)),
                       dict(denied=dict(checks['denied'], status='failed', target_rows=900, expected_rows=0)),
                       dict(allowed=dict(checks['allowed'], source_subject='staff', target_subject='admin'))):
            with self.subTest(change=change):
                access['checks'] = dict(checks, **change)
                self.assertIn('access_evidence_required:orders/access', self.run_plan()['blockers'])

    def observations(self, row):
        def observation(case, n):
            subject = 'private-' + case
            pin = digest([row['source_id'], case, n])
            check = dict(case=case, status='passed', ran=True, passed=True,
                         source_subject=subject, target_subject=subject,
                         source_sha256=pin, target_sha256=pin,
                         expected_rows=n, source_rows=n, target_rows=n)
            check['scope_sha256'] = model.evidence.comparison_scope(self.wave(), self.target, row, check)
            return check
        row['checks'] = {k: observation(k, n) for k, n in
                         [('allowed', 4), ('restricted', 2), ('denied', 0), ('missing_attribute', 0)]}
        if row['kind'] == 'sql_chart':
            row['row_comparison'] = observation('rows', 4)

    def test_bound_checks_validate_execution_outcome_identity_counts_and_revision(self):
        self.equivalent()
        access = self.target['access'][0]
        self.observations(access)
        self.assertFalse(self.run_plan()['blockers'])
        checks = access['checks']
        error = 'access_evidence_required:orders/access'
        for key, value in (('status', 'failed'), ('passed', False), ('ran', False), ('issues', ['partial'])):
            access[key] = value
            self.assertIn(error, self.run_plan()['blockers'])
            del access[key]
        for case in checks:
            for fault in (dict(case='wrong'), dict(scope_sha256='b'*64), dict(target_subject='other'),
                          dict(ran=False), dict(ran=1), dict(status='skipped'), dict(passed=False),
                          dict(target_rows=999), dict(source_rows=True), dict(expected_rows=-1),
                          dict(source_rows=777, target_rows=777, expected_rows=777),
                          dict(source_sha256='3'*64, target_sha256='3'*64),
                          dict(error='ignored'), dict(source_subject='', target_subject='')):
                with self.subTest(case=case, fault=fault):
                    access['checks'] = dict(checks, **{case: dict(checks[case], **fault)})
                    self.assertIn(error, self.run_plan()['blockers'])
        for case, n in (('denied', 1), ('missing_attribute', 1), ('allowed', 0), ('restricted', 0)):
            bad = dict(checks[case], source_rows=n, target_rows=n, expected_rows=n)
            bad['scope_sha256'] = model.evidence.comparison_scope(self.wave(), self.target, access, bad)
            access['checks'] = dict(checks, **{case:bad})
            self.assertIn(error, self.run_plan()['blockers'])
        same = checks['allowed']['source_subject']
        duplicate = dict(checks['restricted'], source_subject=same, target_subject=same)
        duplicate['scope_sha256'] = model.evidence.comparison_scope(self.wave(), self.target, access, duplicate)
        access['checks'] = dict(checks, restricted=duplicate)
        self.assertIn(error, self.run_plan()['blockers'])
        access['checks'] = {k:v for k,v in checks.items() if k != 'restricted'}
        self.assertIn(error, self.run_plan()['blockers'])
        access['checks'] = checks
        access['evidence_sha256'] = '2'*64
        self.assertIn(error, self.run_plan()['blockers'])
        access['evidence_sha256'] = 'c'*64
        self.target['revision'] = 'new'
        self.assertIn(error, self.run_plan()['blockers'])

    def test_sql_rows_and_role_checks_cannot_contradict_or_replay_another_scope(self):
        self.bind_sql_chart()
        self.equivalent()
        access = self.target['access'][0]
        candidate = next(x for x in self.target['definitions'] if x['kind'] == 'sql_chart')
        self.observations(access)
        self.observations(candidate)
        self.assertFalse(self.run_plan()['blockers'])
        error = 'sql_chart_evidence_required:sql_chart/c1'
        original = candidate['row_comparison']
        for fault in (dict(target_rows=23), dict(status='failed'), dict(ran=False), dict(passed=1),
                      dict(source_subject='other'), dict(case='allowed'), dict(unrecognized=True)):
            with self.subTest(fault=fault):
                candidate['row_comparison'] = dict(original, **fault)
                self.assertIn(error, self.run_plan()['blockers'])
        candidate['row_comparison'] = original
        candidate['checks'] = access['checks']
        self.assertIn(error, self.run_plan()['blockers'])

    def test_stale_pins_mixed_revisions_and_invalid_scopes_fail_closed(self):
        for k in ('source_sha256', 'inventory_sha256', 'semantic_sha256', 'target_sha256'):
            with self.subTest(pin=k), self.assertRaisesRegex(ValueError, 'stale_snapshot'):
                self.run_plan(dict(self.wave(), **{k: 'e'*64}))
        wave = self.wave()
        wave['selected'] *= 2
        with self.assertRaisesRegex(ValueError, 'invalid_selection'):
            self.run_plan(wave)
        self.semantic['project_id'] = 'another'
        with self.assertRaisesRegex(ValueError, 'different_project'):
            self.run_plan()
        self.inventory['platform'] = 'sigma'
        with self.assertRaisesRegex(ValueError, 'wrong_contract'):
            self.run_plan()

    def test_partial_coverage_unknown_dependencies_and_ambiguous_explore_block(self):
        self.inventory['coverage'] = 'partial'
        self.chart['definition']['metricQuery']['metrics'] = ['orders_unknown']
        self.inventory['assets'][0]['dependencies'].append('chart:missing')
        result = self.run_plan()
        self.assertIn('partial_inventory', result['blockers'])
        self.assertIn('unresolved_asset:chart:missing', result['blockers'])
        self.assertIn('unresolved_metric:orders:orders_unknown', result['blockers'])
        self.semantic['explores'].append(self.explore)
        self.assertIn('ambiguous_explore:orders', self.run_plan()['blockers'])

    def test_each_saved_chart_needs_its_own_fields_and_valid_filters_and_sorts(self):
        self.inventory['assets'][2]['definition'] = {'metricQuery': {'dimensions': [], 'metrics': []}}
        self.inventory['assets'][0]['dependencies'].append('chart:c2')
        query = self.chart['definition']['metricQuery']
        query['filters'] = {'dimensions': {'and': [{'target': {'tableName': 'orders', 'fieldId': 'orders_bad'}}]}}
        query['sorts'] = [{'fieldId': 'orders_missing', 'descending': True}]
        blockers = self.run_plan()['blockers']
        self.assertIn('unresolved_field:orders:orders_bad', blockers)
        self.assertIn('unresolved_field:orders:orders_missing', blockers)
        self.assertIn('unresolved_query:chart:c2', blockers)

    def test_new_build_refactor_importer_and_unconfirmed_rows_do_not_enter_model_work(self):
        for item in (dict(mode='new'), dict(mode='refactor'), dict(method='importer'),
                     dict(source_platform='sigma'), dict(target_write_authority=True), dict(model_id='other')):
            with self.subTest(item=item), self.assertRaisesRegex(ValueError, 'invalid_context'):
                self.run_plan(dict(self.wave(), **item))
        for field in ('mode', 'method', 'source_platform', 'receipt_sha256', 'engagement_id',
                      'destination', 'target_write_authority', 'migration_accepted'):
            wave = self.wave()
            del wave[field]
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'invalid_context'):
                self.run_plan(wave)
        for item in (dict(priority=True), dict(confirmed=False), dict(decision='Skip')):
            wave = self.wave()
            wave['selected'][0].update(item)
            with self.subTest(item=item), self.assertRaisesRegex(ValueError, 'invalid_selection'):
                self.run_plan(wave)

    def test_unfiltered_and_filtered_metadata_disagreement_cannot_pass(self):
        self.equivalent()
        self.explore['unfilteredTables'] = {'extra': table('extra')}
        self.assertIn('user_filtered_explore:orders', self.run_plan()['blockers'])
        self.orders['requiredAttributes'] = {'region': None}
        self.assertIn('invalid_attribute_rule:orders', self.run_plan()['blockers'])

    def bind_sql_chart(self):
        raw = dict(sql='select revenue from orders', chartConfig={'type': 'table'})
        self.chart.update(source_type='sqlCharts', definition=raw, content_sha256=digest(raw),
                          tables=[], dependencies=[])
        self.semantic['sql_charts'] = {'c1': dict(explore='orders', sql_sha256=digest(raw['sql']),
                                                   content_sha256=digest(raw))}

    def test_sql_chart_requires_shared_query_role_checks_and_matching_rows(self):
        self.bind_sql_chart()
        self.assertIn('governed_query_required:sql_chart/c1', self.run_plan()['blockers'])
        self.equivalent()
        candidate = next(x for x in self.target['definitions'] if x['kind'] == 'sql_chart')
        self.assertNotIn('select revenue', json.dumps(candidate))
        error = 'sql_chart_evidence_required:sql_chart/c1'
        self.assertIn(error, self.run_plan()['blockers'])
        candidate['checks'] = self.target['access'][0]['checks'].copy()
        candidate['row_comparison'] = dict(source_sha256='a'*64, target_sha256='b'*64)
        self.assertIn(error, self.run_plan()['blockers'])
        candidate['row_comparison']['target_sha256'] = 'a'*64
        self.assertFalse(self.run_plan()['blockers'])
        candidate['checks'].pop('missing_attribute')
        self.assertIn(error, self.run_plan()['blockers'])

    def test_sql_chart_requires_exact_definition_and_source_binding(self):
        self.bind_sql_chart()
        record = self.semantic['sql_charts']['c1']
        for change in ({'sql_sha256': 'f'*64}, {'content_sha256': 'f'*64}, {'explore': ''}):
            self.semantic['sql_charts']['c1'] = dict(record, **change)
            self.assertIn('unresolved_sql_chart:chart:c1', self.run_plan()['blockers'])
        self.semantic['sql_charts']['c1'] = record
        self.chart['definition']['sql'] += ' limit 1'
        self.assertIn('unresolved_sql_chart:chart:c1', self.run_plan()['blockers'])

    def test_dbt_manifest_reconciles_by_id_and_physical_relation_only(self):
        uid = self.orders['dbtModelUniqueId'] = 'model.shop.orders'
        data = dict(metadata={'dbt_schema_version': 'https://schemas.getdbt.com/dbt/manifest/v12.json'},
                    nodes={uid: dict(resource_type='model', name='orders', package_name='shop',
                                     relation_name='analytics.orders', unique_id=uid, depends_on=dict(nodes=[]),
                                     raw_code='select * from source_orders')}, sources={}, macros={})
        self.semantic.update(dbt_files={'manifest.json': json.dumps(data)}, dbt_project_revision='r1')
        output = self.run_plan()
        mapped = next(r for r in output['mappings'] if r['kind'] == 'table')
        self.assertEqual((mapped['origin'], mapped['dbt_id']), ('warehouse_dbt', uid))
        self.orders['sqlTable'] = 'other.orders'
        self.assertIn('dbt_table_unresolved:orders/table/orders', self.run_plan()['blockers'])
        captured = registry.parse('lightdash', {'dbt/manifest.json': json.dumps(data)})
        self.assertIn('dbt_model', [item['kind'] for item in captured['objects']])


if __name__ == '__main__':
    unittest.main()
