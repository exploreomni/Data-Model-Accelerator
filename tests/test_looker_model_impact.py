"""Isolated synthetic checks for the Looker migration model diff."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/data-model-accelerator/scripts'))
from looker_model_impact import classify, reasons


def files(model):
    return {k: json.dumps(v) for k, v in model.items()}


def compare(old, new):
    return classify(files(old), files(new), sorted(new.keys() - old.keys()))


def binding(topic, *fields, views=(), complete=True):
    return {'topics': [topic], 'fields': list(fields), 'views': list(views), 'complete': complete}


def relation(a, b):
    return {'join_from_view': a, 'join_to_view': b,
            'on_sql': '${%s.id} = ${%s.id}' % (a, b)}


class TestModelImpact(unittest.TestCase):
    def setUp(self):
        self.old = {
            'base.view': {'dimensions': {'id': {}, 'd': {}, 'other': {}},
                          'measures': {'m': {'sql': '${d}'}}},
            'activity.topic': {'base_view': 'base', 'joins': {}},
            'other.view': {'dimensions': {'id': {}}},
            'unrelated.topic': {'base_view': 'other'}}
        self.unrelated = binding('unrelated', 'other.id')

    def test_all_additions_plus_display_edits_select_nothing(self):
        after = deepcopy(self.old)
        after['base.view']['dimensions']['new'] = {'sql': '${base.d}'}
        after['base.view']['dimensions']['id']['label'] = 'Private display text'
        after['activity.topic']['views'] = {'base': {'measures': {'fresh': {'sql': '${d}'}}}}
        after['activity.topic']['joins'] = {'extra': {'extra_two': {}}}
        after['extra.view'] = {'dimensions': {'id': {}}}
        after['extra_two.view'] = {'dimensions': {'id': {}}}
        after['relationships'] = [relation('base', 'extra'), relation('extra', 'extra_two')]
        impact = compare(self.old, after)
        self.assertTrue(impact['additions_only'])
        self.assertIn('base.fresh', impact['new_names'])
        self.assertIn('extra_two.id', impact['new_names'])
        self.assertEqual(impact['edited_topics'], ['activity'])
        self.assertNotIn('Private', json.dumps(impact))
        for case in [binding('activity', 'base.m'), self.unrelated]:
            self.assertEqual(reasons(impact, case), [])
        self.assertEqual(impact, compare(self.old, dict(reversed(list(after.items())))))

    def test_four_edited_helpers_and_unchanged_siblings(self):
        after = deepcopy(self.old)
        for i in range(10):
            path = f'helper{i}.view'
            self.old[path] = {'sql': 'SELECT 101 AS sensitive_sql'}
            after[path] = {'sql': 'SELECT 202 AS sensitive_sql'} if i < 4 else self.old[path]
        impact = compare(self.old, after)
        self.assertEqual(impact['views'], ['helper0', 'helper1', 'helper2', 'helper3'])
        self.assertNotIn('sensitive_sql', json.dumps(impact))
        selected = [i for i in range(10) if reasons(impact, binding('activity', f'helper{i}.value'))]
        self.assertEqual(selected, [0, 1, 2, 3])

    def test_field_to_local_measure_query_alias_and_consumer(self):
        self.old.update({
            'rollup.query.view': {'query': {'base_view': 'base', 'topic': 'activity',
                                            'fields': {'base.m': 'revenue'}}},
            'aliased.view': {'extends': ['rollup']},
            'output.view': {'measures': {'total': {'sql': '${aliased.revenue}'}}}})
        after = deepcopy(self.old)
        after['base.view']['dimensions']['d']['sql'] = 'other'
        impact = compare(self.old, after)
        self.assertTrue(reasons(impact, binding('activity', 'base.d[month]')))
        self.assertTrue(reasons(impact, binding('activity', 'output.total')))
        self.assertFalse(reasons(impact, binding('activity', 'base.other')))
        self.assertFalse(reasons(impact, self.unrelated))

    def test_predicate_old_new_and_alias_consumers(self):
        self.old['activity.topic']['views'] = {'prior': {'extends': ['base']}}
        self.old['activity.topic']['access_filters'] = [{'field': 'base.d'}]
        self.old['downstream.topic'] = {'extends': ['activity']}
        self.old['old.view'] = {'measures': {'m': {'filters': {'base.d': {'is': 1}}}}}
        self.old['new.view'] = {'dimensions': {'n': {}}}
        after = deepcopy(self.old)
        del after['base.view']['dimensions']['d']
        after['new.view']['measures'] = {'m': {'sql': '${base.m}'}}
        impact = compare(self.old, after)
        for ref in ('base.m', 'prior.d', 'old.m', 'new.m'):
            self.assertIn(ref, impact['fields'])
        self.assertTrue(reasons(impact, binding('downstream', 'base.other')))
        self.assertFalse(reasons(impact, self.unrelated))

    def test_scope_changes_include_existing_topic_even_when_adding_keys(self):
        self.old['activity.topic']['fields'] = ['all_views.*']
        for key, value in [('base_view', 'alternate'), ('access_filters', [{'field': 'base.d'}]),
                           ('default_filters', {'base.d': {'is': True}}),
                           ('always_where_filters', {'base.d': {'not': None}}),
                           ('fields', ['base.id']), ('unknown_parameter', {})]:
            with self.subTest(key=key):
                after = deepcopy(self.old)
                after['activity.topic'][key] = value
                impact = compare(self.old, after)
                self.assertTrue(reasons(impact, binding('activity', 'base.id')))
                self.assertFalse(reasons(impact, self.unrelated))

    def test_new_filter_predicates_and_primary_key(self):
        for group, definition in [('filters', {'default_filter': {'is': 'secret'}}),
                                  ('dimensions', {'primary_key': True}),
                                  ('dimensions', {'unknown_logic': 1})]:
            with self.subTest(group=group, definition=definition):
                after = deepcopy(self.old)
                after['base.view'].setdefault(group, {})['new'] = definition
                impact = compare(self.old, after)
                self.assertTrue(reasons(impact, binding('activity', 'base.other')))
                self.assertNotIn('secret', json.dumps(impact))

    def test_only_expanding_positive_selector_lists_is_additive(self):
        self.old['activity.topic']['fields'] = ['base.id']
        for fields, safe in [(['base.id', 'base.other'], True), (['base.id', '-base.other'], False),
                             (['base.other'], False), ([], False)]:
            with self.subTest(fields=fields):
                after = deepcopy(self.old)
                after['activity.topic']['fields'] = fields
                impact = compare(self.old, after)
                self.assertEqual(impact['additions_only'], safe)
                self.assertEqual(bool(reasons(impact, binding('activity', 'base.id'))), not safe)
        del self.old['activity.topic']['fields']
        self.assertFalse(compare(self.old, after)['additions_only'])

    def test_implicit_joins_becoming_explicit_can_restrict_existing_queries(self):
        del self.old['activity.topic']['joins']
        no_previous_routes = deepcopy(self.old)
        no_previous_routes['activity.topic']['joins'] = {'a': {}}
        no_previous_routes['relationships'] = [relation('base', 'a')]
        self.assertTrue(compare(self.old, no_previous_routes)['additions_only'])
        self.old['relationships'] = [relation('base', 'a'), relation('a', 'b')]
        after = deepcopy(self.old)
        after['activity.topic']['joins'] = {'a': {}}
        self.assertTrue(reasons(compare(self.old, after), binding('activity', 'b.id')))

    def test_changed_join_field_reaches_helper_queries_with_or_without_topic(self):
        self.old['relationships'] = [relation('base', 'bridge'), relation('bridge', 'leaf')]
        self.old['bridge.view'] = {'dimensions': {'id': {}}}
        self.old['activity.topic']['joins'] = {'bridge': {'leaf': {}}}
        query = {'base_view': 'base', 'fields': {'leaf.value': 'amount'}}
        self.old['implicit.query.view'] = {'query': query}
        self.old['explicit.query.view'] = {'query': {**query, 'topic': 'activity'}}
        after = deepcopy(self.old)
        after['bridge.view']['dimensions']['id']['sql'] = 'alt'
        impact = compare(self.old, after)
        self.assertIn(['base', 'bridge'], impact['relationships'])
        for name in ('implicit', 'explicit'):
            self.assertIn(name, impact['views'])
            self.assertTrue(reasons(impact, binding('report', name + '.amount')))
        self.assertFalse(reasons(impact, self.unrelated))

    def test_alternate_route_using_a_topic_relationship(self):
        self.old['activity.topic']['relationships'] = [relation('bridge', 'leaf')]
        self.old['relationships'] = [relation('base', 'bridge')]
        after = deepcopy(self.old)
        after['relationships'].append(relation('base', 'leaf'))
        impact = compare(self.old, after)
        self.assertTrue(reasons(impact, binding('activity', 'leaf.name')))
        self.assertFalse(reasons(impact, self.unrelated))

    def test_relationships_reorder_and_nested_routes(self):
        self.old['activity.topic']['joins'] = {'a': {'b': {}}}
        self.old['relationships'] = [relation('base', 'a'), relation('a', 'b')]
        after = deepcopy(self.old)
        after['relationships'].reverse()
        self.assertEqual(compare(self.old, after)['changes'], [])
        after['relationships'][1]['on_sql'] = '${base.other} = ${a.id}'
        impact = compare(self.old, after)
        self.assertTrue(reasons(impact, binding('activity', 'b.metric')))
        self.assertFalse(reasons(impact, binding('activity', 'base.m')))
        self.assertFalse(reasons(impact, self.unrelated))
        after['relationships'].append(relation('base', 'b'))
        impact = compare(self.old, after)
        self.assertTrue(reasons(impact, binding('activity', 'b.metric')))
        self.assertIn('alternate_join_path', [c['reason'] for c in impact['changes']])

    def test_topic_override_and_ambiguous_join_require_comparison(self):
        after = deepcopy(self.old)
        after['activity.topic']['views'] = {'base': {'dimensions': {'d': {'sql': 'replaced'}}}}
        self.assertTrue(reasons(compare(self.old, after), binding('activity', 'base.d')))
        after = deepcopy(self.old)
        after['activity.topic']['joins'] = {'a': {'b': {}}, 'b': {}}
        self.assertTrue(reasons(compare(self.old, after), binding('activity', 'b.d')))

    def test_nested_changes_are_type_sensitive_and_value_free(self):
        self.old['base.view']['measures']['m']['filters'] = {'base.d': {'is': True}}
        after = deepcopy(self.old)
        after['base.view']['measures']['m']['filters']['base.d']['is'] = 1
        impact = compare(self.old, after)
        self.assertTrue(reasons(impact, binding('activity', 'base.m')))
        self.assertFalse(reasons(impact, binding('activity', 'base.other')))
        self.assertTrue(reasons(impact, binding('unrelated', 'other.id', complete=False)))

    def test_unknown_models_collision_and_new_files_guard(self):
        for name in ('model', 'unclassified.yaml', 'base.query.view'):
            after = {**self.old, name: {'new_behavior': True}}
            impact = compare(self.old, after)
            self.assertTrue(impact['global_impact'])
            self.assertTrue(reasons(impact, self.unrelated))
        with self.assertRaisesRegex(ValueError, 'impact_snapshot'):
            classify({}, files(self.old), [])
        with self.assertRaisesRegex(ValueError, 'duplicate_key'):
            classify({}, {'a.view': '{"sql":"a","sql":"b"}'}, ['a.view'])

    def test_yaml_callback_and_foldered_fields(self):
        impact = classify({'inventory/events.view': 'old'}, {'inventory/events.view': 'new'}, [],
                          yaml_parser=lambda raw: {'dimensions': {'d': {'sql': raw}}})
        self.assertTrue(reasons(impact, binding('t', 'inventory__events.d')))
        self.assertFalse(reasons(impact, binding('t', 'inventory__events.other')))

    def test_alias_and_shadow_names_follow_inheritance(self):
        self.old['alias.view'] = {'extends': ['base']}
        after = deepcopy(self.old)
        after['base.view']['dimensions']['added'] = {'hidden': True}
        impact = compare(self.old, after)
        self.assertIn('alias.added', impact['new_names'])
        self.assertTrue(impact['additions_only'])
        after['alias.view']['measures'] = {'d': {'sql': 'replacement'}}
        impact = compare(self.old, after)
        self.assertTrue(reasons(impact, binding('report', 'alias.d')))
        self.assertFalse(reasons(impact, self.unrelated))

    def test_unrecognized_or_conflicting_shapes_are_never_additive(self):
        for definition in [{'dimensions': []}, {'dimensions': {'id': {}}, 'filters': {'id': {}}}]:
            impact = compare(self.old, {**self.old, 'base.view': definition})
            self.assertTrue(impact['global_impact'])
            self.assertFalse(impact['additions_only'])

    def test_existing_view_logic_and_topic_control_dependencies(self):
        self.old['activity.topic']['default_filters'] = {'base.d': {'is': 'a'}}
        for updates in ({'table_name': 'changed'}, {'extends': ['parent']},
                        {'dimensions': {'id': {}, 'd': {'sql': 'new'}, 'other': {}}}):
            after = deepcopy(self.old)
            after['base.view'].update(updates)
            impact = compare(self.old, after)
            self.assertTrue(reasons(impact, binding('activity', 'base.other')))
            self.assertFalse(reasons(impact, self.unrelated))


if __name__ == '__main__':
    unittest.main()
