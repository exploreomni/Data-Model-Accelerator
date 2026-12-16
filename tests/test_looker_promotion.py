"""Offline field planning and compatibility with the existing wave validator."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/data-model-accelerator/scripts'))
from looker_promotion import plan_fields
import omni_migration_wave as wave


def main():
    files = {'orders.view': '{"dimensions":{"amount":{"sql":"AMOUNT"}}}'}
    return {'instance_url': 'https://example.omni.test', 'model_id': 'model', 'branch_id': None,
            'revision': 7, 'authored': {}, 'resolved': files, 'schema': files.copy()}


def facts(**updates):
    return {'data_type': 'number', 'grain': 'order', 'join_scope': 'shared',
            'join_sha256': 'a' * 64, 'access_sha256': 'b' * 64, 'dependencies_sha256': 'c' * 64, **updates}


def request(rid='r1', **updates):
    return {'id': rid, 'asset': 'dashboard:' + rid, 'view': 'orders', 'kind': 'measures', 'name': 'total',
            'definition': {'sql': '${orders.amount}', 'aggregate_type': 'sum', 'label': 'Volume'},
            'context': {**facts(), 'view_path': 'orders.view', 'topic_path': None, 'existing': {},
                        'joins_verified': True, 'cardinality_verified': True, 'access_verified': True},
            **updates}


def edge(left='orders', right='refunds'):
    return {'join_from_view': left, 'join_to_view': right, 'join_type': 'left',
            'relationship_type': 'one_to_one', 'on_sql': '${orders.id} = ${refunds.id}'}


def joined():
    snapshot = main()
    snapshot['resolved']['orders.view'] = '{"dimensions":{"id":{},"amount":{"sql":"AMOUNT"}}}'
    snapshot['resolved']['refunds.view'] = '{"dimensions":{"id":{},"amount":{"sql":"AMOUNT"}}}'
    topic = {'base_view': 'orders', 'joins': {'refunds': {}}, 'relationships': [edge()]}
    snapshot['resolved']['Sales/sales.topic'] = json.dumps(topic)
    snapshot['authored']['Sales/sales.topic'] = json.dumps(topic)
    row = request()
    row['context'].update(topic_path='Sales/sales.topic', join_scope='topic')
    row['definition']['sql'] = '${orders.amount} - ${refunds.amount}'
    return snapshot, row


def wave_plan(base, proposal):
    target = {key: base[key] for key in ('instance_url', 'model_id')}
    case = {'case_id': 'tile', 'wave_id': 'pilot', 'dashboard_id': 'dashboard',
            'query_sha256': '1'*64, 'state_sha256': '2'*64, 'expected_sha256': '3'*64}
    return {'schema_version': 1, 'kind': 'omni_migration_wave', 'action': 'build', 'wave_id': 'pilot',
            'target': {**target, 'branch_id': 'pilot-dev'}, 'baseline': base,
            'changes': proposal['changes'], 'resolved_changes': proposal['resolved_changes'],
            'new_files': proposal['new_files'],
            'portfolio': {'wave_ids': ['pilot'], 'dashboard_ids': ['dashboard'], 'cases': [case]}}


class Promotions(unittest.TestCase):
    def assertHeld(self, base, *rows, code=None):
        result = plan_fields(base, list(rows))
        self.assertEqual(set(result['blocked']), {row['id'] for row in rows})
        if code:
            self.assertEqual(set(result['blocked'].values()), {code})
        self.assertFalse(result['changes'] or result['resolved_changes'] or result['mappings'])

    def test_sparse_overlay_deduplicates_display_variants_and_prepares_wave(self):
        base, left, right = main(), request(), request('r2')
        right['definition'].update(label='Order amount', format='currency')
        rows = [right, left]
        original = deepcopy((base, rows))
        result = plan_fields(base, rows)
        self.assertEqual((base, rows), original)
        self.assertEqual(result, plan_fields(base, list(reversed(rows))))
        self.assertEqual(result['blocked'], {})
        self.assertEqual(result['baseline_sha256'], wave.digest(base))
        self.assertFalse(result['authorization_granted'])
        self.assertEqual(result['new_files'], [])
        self.assertEqual(json.loads(result['changes']['orders.view']), {'measures': {'total': {
            'sql': '${orders.amount}', 'aggregate_type': 'sum', 'hidden': True, 'label': 'Total'}}})
        self.assertEqual(result['mappings']['r1']['tile_display'], {'label': 'Volume'})
        self.assertEqual(result['mappings']['r2']['tile_display'], {'label': 'Order amount', 'format': 'currency'})
        built = wave.prepare(wave_plan(base, result))
        self.assertEqual(built['ordered_files'], ['orders.view'])
        self.assertFalse(built['authorization_granted'])

    def test_visible_reuse_and_no_guess_for_incomplete_or_ambiguous_metadata(self):
        base, row = main(), request()
        live = {'sql': '${orders.amount}', 'aggregate_type': 'sum', 'label': 'Analyst', 'hidden': False}
        view = {'dimensions': {'amount': {}}, 'measures': {'sales': live}}
        base['resolved']['orders.view'] = json.dumps(view)
        self.assertHeld(base, row, code='semantic_evidence_missing')
        row['context']['existing'] = {'sales': facts()}
        result = plan_fields(base, [row])
        self.assertFalse(result['changes'] or result['blocked'])
        self.assertEqual(result['mappings']['r1']['action'], 'reuse')
        self.assertEqual(result['mappings']['r1']['name'], 'sales')
        self.assertFalse(json.loads(base['resolved']['orders.view'])['measures']['sales']['hidden'])
        view['measures']['second'] = live
        base['resolved']['orders.view'] = json.dumps(view)
        row['context']['existing']['second'] = facts()
        self.assertHeld(base, row, code='reuse_ambiguous')

    def test_identical_sql_different_type_grain_access_dependency_filter_aggregation_do_not_deduplicate(self):
        for key, value in [('data_type', 'currency'), ('grain', 'customer'), ('join_sha256', '0' * 64),
                           ('access_sha256', '0' * 64), ('dependencies_sha256', '0' * 64),
                           ('aggregate_type', 'max'), ('filters', {'orders.amount': {'not': None}})]:
            with self.subTest(key=key):
                left, right = request(), request('r2', name='alternative')
                right['context' if key in facts() else 'definition'][key] = value
                result = plan_fields(main(), [left, right])
                self.assertEqual(result['blocked'], {})
                fields = json.loads(result['changes']['orders.view'])['measures']
                self.assertEqual(set(fields), {'total', 'alternative'})
                self.assertTrue(all(f['hidden'] for f in fields.values()))

    def test_existing_logic_override_is_stable_per_asset_and_preserves_every_existing_byte(self):
        base, first, second = main(), request(), request('r2')
        raw = '  { "measures" : { "total": { "sql" : "ORIGINAL", "label":"Analyst" } }, "label": "Keep" }\r\n'
        base['authored']['orders.view'] = raw
        base['resolved']['orders.view'] = json.dumps({**json.loads(raw), 'dimensions': {'amount': {}}})
        result = plan_fields(base, [first, second])
        self.assertFalse(result['blocked'])
        a, b = (row['name'] for row in result['mappings'].values())
        self.assertNotEqual(a, b)
        self.assertTrue(all(row['action'] == 'isolate_override' for row in result['mappings'].values()))
        text = result['changes']['orders.view']
        self.assertTrue(text.startswith(raw[:raw.index(' }, "label"') + 1]))
        self.assertTrue(text.endswith('}, "label": "Keep" }\r\n'))
        self.assertEqual(json.loads(text)['measures']['total'], json.loads(raw)['measures']['total'])
        wave.prepare(wave_plan(base, result))
        base['authored'].update(result['changes'])
        base['resolved'].update(result['resolved_changes'])
        first['context']['existing'] = {a: facts(), b: facts()}
        again = plan_fields(base, [first])
        self.assertFalse(again['changes'] or again['blocked'])
        alias = result['mappings']['r1']['name']
        self.assertEqual(again['mappings']['r1']['name'], alias)
        collision = json.loads(base['resolved']['orders.view'])
        collision['measures'][alias]['sql'] = 'ANALYST_CHANGE'
        base['resolved']['orders.view'] = json.dumps(collision)
        self.assertHeld(base, first, code='override_collision')

    def test_topic_adds_under_same_name_and_preserves_shared_view(self):
        base, row = joined()
        result = plan_fields(base, [row])
        self.assertEqual(result['blocked'], {})
        self.assertEqual(list(result['changes']), ['Sales/sales.topic'])
        updated = json.loads(result['changes']['Sales/sales.topic'])
        self.assertTrue(updated['views']['orders']['measures']['total']['hidden'])
        self.assertEqual(updated['views']['orders']['measures']['total']['sql'], row['definition']['sql'])
        self.assertEqual(result['mappings']['r1']['name'], 'total')
        wave.prepare(wave_plan(base, result))
        row['context']['join_scope'] = 'shared'
        self.assertHeld(base, row, code='shared_join_unresolved')
        topic = json.loads(base['resolved']['Sales/sales.topic'])
        topic.pop('relationships')
        base['authored']['Sales/sales.topic'] = base['resolved']['Sales/sales.topic'] = json.dumps(topic)
        base['resolved']['relationships'] = json.dumps([edge()])
        self.assertEqual(list(plan_fields(base, [row])['changes']), ['orders.view'])

    def test_bad_join_and_permission_evidence_never_trigger_placement_fallback(self):
        for condition in ('duplicate', 'missing', 'bad_cardinality', 'cycle', 'missing_target', 'missing_field'):
            with self.subTest(condition=condition):
                base, row = joined()
                path = 'Sales/sales.topic'
                topic = json.loads(base['resolved'][path])
                if condition == 'duplicate':
                    topic['relationships'].append(edge())
                if condition == 'missing':
                    del topic['relationships']
                if condition == 'bad_cardinality':
                    del topic['relationships'][0]['relationship_type']
                if condition == 'cycle':
                    topic['joins']['refunds'] = {'orders': {}}
                if condition == 'missing_target':
                    del base['resolved']['refunds.view']
                if condition == 'missing_field':
                    row['definition']['sql'] = '${refunds.missing}'
                base['resolved'][path] = json.dumps(topic)
                self.assertHeld(base, row)
        for key in ('access_verified', 'joins_verified', 'cardinality_verified', 'access_sha256'):
            row = request()
            row['context'][key] = 1
            self.assertHeld(main(), row)

    def test_filter_controls_are_distinct_from_complex_or_broken_parameters(self):
        row = request(kind='filters', name='period', definition={
            'type': 'string', 'suggestion_list': [{'value': 'day', 'label': 'Daily'}],
            'filter_single_select_only': True, 'default_filter': {'is': 'day'}})
        row['context']['data_type'] = 'string'
        proposed = plan_fields(main(), [row])
        self.assertEqual(proposed['blocked'], {})
        self.assertTrue(json.loads(proposed['changes']['orders.view'])['filters']['period']['hidden'])
        for invalid in ({'bind_to': ['other']}, {'type': 'text'}, {'suggestion_list': [{'value': ''}]}):
            self.assertHeld(main(), {**row, 'definition': {**row['definition'], **invalid}})

    def test_qualified_paths_require_pinned_omni_identity_and_approved_scope(self):
        base = main()
        path = 'WAREHOUSE.PUBLIC/orders.view'
        base['resolved'][path] = base['resolved'].pop('orders.view')
        base['schema'] = base['resolved'].copy()
        row = request(view='warehouse_public__orders')
        row['definition']['sql'] = '${warehouse_public__orders.amount}'
        row['context']['view_path'] = path
        self.assertHeld(base, row)
        row['context']['view_names'] = {path: row['view']}
        self.assertEqual(set(plan_fields(base, [row])['changes']), {path})
        base['branch_id'] = 'fake-dev'
        with self.assertRaisesRegex(ValueError, 'snapshot_scope'):
            plan_fields(base, [row])

    def test_parser_is_required_and_independently_checks_exact_intended_result(self):
        base, row = main(), request()
        raw = '# owner note\r\nmeasures:\r\n  prior: {"sql":"keep"}\r\n'
        base['authored']['orders.view'] = raw
        base['resolved']['orders.view'] = '{"dimensions":{"amount":{}},"measures":{"prior":{"sql":"keep"}}}'
        self.assertHeld(base, row, code='model_parse_required')

        def fixture_parser(source):
            lines = source.splitlines()
            self.assertEqual(lines[:2], ['# owner note', 'measures:'])
            return {'measures': {key.strip(' "'): json.loads(value)
                                 for key, value in (line.split(':', 1) for line in lines[2:])}}

        result = plan_fields(base, [row], yaml_parser=fixture_parser)
        self.assertEqual(result['blocked'], {})
        self.assertIn('\r\n  prior: {"sql":"keep"}\r\n', result['changes']['orders.view'])
        wave.prepare(wave_plan(base, result), fixture_parser)

        def changed(source):
            return fixture_parser(source) if source == raw else {**fixture_parser(source), 'unreviewed': True}

        rejected = plan_fields(base, [row], yaml_parser=changed)
        self.assertEqual(rejected['blocked'], {'r1': 'authored_insert_unverified'})
        self.assertFalse(rejected['changes'])

    def test_review_holds_do_not_stop_unrelated_assets_or_change_grants(self):
        base, row = main(), request()
        bad = request('r2', kind='dimensions', definition={'sql': 'AMOUNT', 'primary_key': True})
        result = plan_fields(base, [bad, row])
        self.assertEqual(set(result['mappings']), {'r1'})
        self.assertEqual(set(result['blocked']), {'r2'})
        base['resolved']['orders.view'] = ('{"dimensions":{"amount":{}},"measures":'
                                            '{"total":{"sql":"OLD","required_access_grants":["ops"]}}}')
        self.assertHeld(base, row, code='grant_change_review')
        with self.assertRaisesRegex(ValueError, 'unique_request_ids'):
            plan_fields(base, [row, row])

    def test_changed_dependencies_and_contradictory_evidence_stay_unresolved(self):
        base = main()
        change = request('change', name='amount', kind='dimensions', definition={'sql': 'ADJUSTED_AMOUNT'})
        dependent = request('dependent', asset=change['asset'])
        output = plan_fields(base, [change, dependent])
        self.assertEqual(output['blocked'], {'dependent': 'dependency_rebind_required'})
        self.assertEqual(output['mappings']['change']['action'], 'isolate_override')
        second = request('second', asset=change['asset'], name='amount', kind='dimensions',
                         definition={'sql': 'OTHER_AMOUNT'})
        self.assertHeld(base, change, second, code='conflicting_override')

    def test_same_name_access_variants_remain_distinct_and_multiple_shared_paths_block(self):
        second = request('other')
        second['context']['access_sha256'] = 'd' * 64
        output = plan_fields(main(), [request(), second])
        self.assertEqual(output['blocked'], {})
        self.assertEqual(len(json.loads(output['changes']['orders.view'])['measures']), 2)
        base, row = joined()
        row['context'].update(topic_path=None, join_scope='shared')
        base['resolved']['events.view'] = '{}'
        base['resolved']['relationships'] = json.dumps(
            [edge(), edge(right='events'), edge(left='events')])
        self.assertHeld(base, row, code='join_ambiguous')


if __name__ == '__main__':
    unittest.main()
