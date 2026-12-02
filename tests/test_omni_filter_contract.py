"""Filter-only declaration and query semantics using JSON model fixtures, without SQL execution."""
from contextlib import ExitStack
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_omni_contract import context
from test_omni_filter_handoff import review_fixture
import omni_contract as contract
import omni_query_views as queries


class FilterContractTests(unittest.TestCase):
    def setUp(self):
        self.docs = {k: json.loads(v) for k, v in review_fixture().items()}
        self.ctx = context()
        self.view = self.docs['events.view']
        self.topic = self.docs['activity.topic']
        self.control = self.view['filters']['window']
        # These tests exercise model and query semantics. The sentinel makes an
        # unexpected dependency on actual SQL parsing fail the test.
        stack = ExitStack()
        self.addCleanup(stack.close)
        for module in (contract, queries):
            stack.enter_context(patch.object(module, '_load', json.loads))
            stack.enter_context(patch.object(module, 'yaml', SimpleNamespace(YAMLError=ValueError, safe_dump=json.dumps)))
            stack.enter_context(patch.object(module, 'sqlglot', object()))

    def files(self):
        return {path: json.dumps(definition) for path, definition in self.docs.items()}

    def checked(self):
        return contract.check_model(self.files(), self.ctx)

    def codes(self, report):
        return {item['code'] for item in report['findings']}

    def modeled(self):
        self.docs['selected.query.view'] = {'query': {'base_view': 'events', 'topic': 'activity',
            'fields': {'events.id': 'key'}, 'filters': {'events.window': {'is': 'week'}}},
            'dimensions': {'key': {}}}
        return self.docs['selected.query.view']['query']

    def test_defaults_and_selector_order_include_control_namespace(self):
        for selection in (None, ['all_views.*'], ['events.*'], ['events.id', 'events.window']):
            if selection is None: self.topic.pop('fields', None)
            else: self.topic['fields'] = selection
            with self.subTest(selection=selection):
                result = self.checked()
                self.assertEqual('passed', result['status'], result['findings'])
                self.assertIn('events.window', result['topic_scopes']['activity']['selections']['fields'])
                self.assertNotIn('events.window', result['topic_scopes']['activity']['selections']['ai_fields'])
        self.topic['fields'] = ['-events.window','all_views.*']
        self.assertNotIn('events.window', self.checked()['topic_scopes']['activity']['selections']['fields'])

    def test_supported_shapes_zero_false_and_untyped_control_preserved(self):
        self.ctx['access_grants'] = ['read', 'team', 'region']
        self.control.update(aliases=['period'], bind_to=['id', 'events.count'], suggest_from_field='events.id',
            suggest_from_topic='activity', suggestion_list=[{'value':0}, {'value':False,'label':'Off'}],
            required_access_grants=['read|team&region'], ignored_props={'description':True,'label':'shallow'})
        for kind in contract.FILTER_TYPES:
            self.control['type'] = kind
            result = self.checked()
            self.assertEqual('passed',result['status'],result['findings'])
        self.control.pop('type')
        self.assertEqual('passed', self.checked()['status'])
        self.ctx['access_grants'].remove('region')
        self.assertIn('access.grant_unresolved', self.codes(self.checked()))

    def test_invalid_declarations_report_precise_code_and_location(self):
        for prop, value, code in (
                ('type','integer','filter_only.type'), ('suggestion_list',[{'value':''}],'filter_only.suggestion_list'),
                ('suggestion_list',[{'label':'Missing'}],'filter_only.suggestion_list'),
                ('suggestion_list',[{'value':0,'label':False}],'filter_only.suggestion_list'),
                ('filter_single_select_only',0,'filter_only.single_select'),
                ('suggest_from_field','events.missing','reference.unresolved'),
                ('suggest_from_topic','missing','filter_only.suggestion_topic_unresolved'),
                ('bind_to',['events.missing'],'reference.unresolved'), ('ignored_props',[],'filter_only.ignored_props')):
            with self.subTest(prop=prop,value=value), patch.dict(self.control,{prop:value}):
                self.assertTrue(any(i['code']==code and i['location'].startswith('/filters/window/'+prop)
                                    for i in self.checked()['findings']))
        self.control['future_option'] = True
        self.assertIn('parameter.unsupported', self.codes(self.checked()))
        self.assertEqual('unsupported', self.checked()['status'])
        self.view['filters']['invalid.name'] = {}
        bad_name = queries.analyze_query_views(self.files(),self.ctx)
        self.assertIn('field.name',self.codes(bad_name))
        self.assertNotIn('invalid.name',json.dumps(bad_name['findings']))

    def test_collisions_reject_dimensions_measures_and_inherited_controls(self):
        for section in ('dimensions','measures'):
            with self.subTest(section=section), patch.dict(self.view[section],{'window':{}}):
                self.assertIn('field.duplicate_identity',self.codes(self.checked()))
                self.assertIn('field.duplicate_identity',self.codes(queries.analyze_query_views(self.files(),self.ctx)))
        inherited = {'filters': self.view.pop('filters')}
        self.ctx['inherited_views']['events'] = {'definition':inherited, 'sha256':contract.canonical_hash(inherited)}
        self.assertIn('events.window', self.checked()['topic_scopes']['activity']['selections']['fields'])
        self.docs['mirror.view'] = {'extends':['events'], 'filters':{'window':{'label':'Local label'}}}
        self.topic['base_view'] = 'mirror'
        self.topic.update(fields=['mirror.*'], ai_fields=['mirror.window'], default_filters={})
        self.topic['views'] = {'mirror':{'filters':{'local':{'type':'number'}}}}
        result = self.checked()
        self.assertEqual('passed',result['status'],result['findings'])
        scope = result['topic_scopes']['activity']['selections']['fields']
        self.assertIn('mirror.window',scope)
        self.assertIn('mirror.local',scope)

    def test_scoped_control_retains_model_wide_suggestion_topic(self):
        # This independent query needs only the shared view namespace.
        self.modeled().pop('topic')
        self.control.update(suggest_from_field='events.id', suggest_from_topic='elsewhere')
        self.docs['elsewhere.topic'] = {'base_view':'events', 'joins':{}, 'fields':['events.id']}
        self.topic['views'] = {'events':{'filters':{'window':{'label':'Local label'}}}}
        checked = self.checked()
        self.assertEqual('passed', checked['status'], checked['findings'])
        del self.docs['elsewhere.topic']
        self.assertIn('filter_only.suggestion_topic_unresolved', self.codes(self.checked()))

    def test_control_can_filter_without_becoming_a_column_or_result(self):
        query = self.modeled()
        self.topic['always_where_filters']={'events.include_future':{'is':False}}
        result = queries.analyze_query_views(self.files(),self.ctx)
        self.assertEqual('passed', result['status'], result['findings'])
        descriptor = result['descriptors']['selected']
        self.assertIn('events.window',descriptor['population_fields'])
        self.assertEqual({'ID'}, {c['column'] for c in descriptor['population_columns']})
        self.assertNotIn('events.window', result['field_lineage'])
        self.view['dimensions']['tenant_id']={}
        self.control['bind_to']=['tenant_id']
        bound=queries.analyze_query_views(self.files(),self.ctx)
        self.assertEqual('passed',bound['status'],bound['findings'])
        population=bound['descriptors']['selected']
        self.assertEqual({'ID','TENANT_ID'}, {c['column'] for c in population['population_columns']})
        self.assertIn('events.tenant_id',population['population_fields'])
        self.assertNotIn('events.window',bound['field_lineage'])
        query['fields']={'events.window':'bad'}
        self.assertIn('query.filter_only_output', self.codes(queries.analyze_query_views(self.files(),self.ctx)))
        query['fields']={'events.id':'key'}
        query['sorts']=[{'field':'events.window','desc':False}]
        self.assertIn('query.filter_only_sort',self.codes(queries.analyze_query_views(self.files(),self.ctx)))

    def test_security_and_sql_contexts_remain_distinct(self):
        self.modeled()
        self.topic['access_filters']=[{'field':'events.window','user_attribute':'tenant_id'}]
        self.assertIn('access.dimension_required',self.codes(self.checked()))
        self.assertIn('access.dimension_required',self.codes(queries.analyze_query_views(self.files(),self.ctx)))
        self.topic.pop('access_filters')
        definition={'sql':'${events.window}'}
        self.view['dimensions']['bad']=definition
        self.assertIn('reference.filter_only_in_sql',self.codes(self.checked()))
        self.assertIn('reference.filter_only_in_sql',self.codes(queries.analyze_query_views(self.files(),self.ctx)))
        definition['sql']='{{ filters.window.value }}'
        checked=self.checked()
        self.assertIn('sql.template_unqualified',self.codes(checked))
        self.assertNotIn('reference.filter_only_in_sql',self.codes(checked))
        self.assertIn('query.template_unqualified',self.codes(queries.analyze_query_views(self.files(),self.ctx)))
