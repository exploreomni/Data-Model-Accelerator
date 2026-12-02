"""Exercise the producer with JSON model files and no SQL or external runtimes."""
from contextlib import ExitStack
import copy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_omni_contract import context
from test_delivery_portal import fixture
import omni_contract
import omni_handoff
import omni_inventory
import omni_query_views
import omni_topic_population
import omni_topic_trees


def review_fixture():
    controls = {
        'window': {'type':'string', 'label':'Reporting window', 'description':'Choose the period',
                   'filter_single_select_only':True, 'default_filter':{'is':'week'},
                   'suggestion_list':[{'value':'week', 'label':'Week'}]},
        'chosen_date': {'type':'timestamp'}, 'include_future': {'type':'boolean'},
        'expanded_window': {},
    }
    view = {'catalog':'ANALYTICS', 'schema':'GOLD', 'table_name':'EVENTS',
            'dimensions':{'id':{'primary_key':True}}, 'measures':{'count':{'aggregate_type':'count'}},
            'filters':controls}
    topic = {'base_view':'events', 'joins':{}, 'fields':['events.*'], 'ai_fields':['events.id'],
             'default_filters':{'events.window':{'is':'week'}}}
    return {'events.view':json.dumps(view), 'activity.topic':json.dumps(topic)}


class FilterHandoffTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        # JSON is a subset of YAML. No fixture expression needs SQL parsing.
        # Any unexpected request for a SQL parser method must still fail.
        json_yaml = SimpleNamespace(YAMLError=ValueError, safe_dump=json.dumps)
        for module in (omni_contract, omni_handoff, omni_inventory, omni_query_views,
                       omni_topic_population, omni_topic_trees):
            stack.enter_context(patch.object(module, '_load', json.loads))
            if hasattr(module,'yaml'):
                stack.enter_context(patch.object(module, 'yaml', json_yaml))
            if hasattr(module,'sqlglot'):
                stack.enter_context(patch.object(module, 'sqlglot', object()))
        directory = stack.enter_context(tempfile.TemporaryDirectory())
        self.state,_ = fixture(Path(directory))
        self.context = context()
        self.state['inputs']['catalogue']['sha256'] = self.context['catalogue_sha256']
        self.files = review_fixture()

    def build(self):
        return omni_handoff.build_handoff(self.state,self.files,self.context)['summary']

    def test_filter_rows_reconcile_with_checker_csv_metrics_and_pins(self):
        result = omni_handoff.build_handoff(self.state,self.files,self.context)
        report = result['summary']
        self.assertEqual(report['static_status'],'passed',report['unknowns'])
        self.assertEqual(report['views']['events']['filters'],4)
        controls = {r['id']:r for r in report['dictionary']
                    if r['topic']=='activity' and r['kind']=='filter_only_field'}
        self.assertEqual({k:v['datatype'] for k,v in controls.items()},
                         {'events.window':'string','events.chosen_date':'timestamp',
                          'events.include_future':'boolean','events.expanded_window':'unknown'})
        for key,row in controls.items():
            self.assertTrue(row['selected_for_query'])
            self.assertFalse(row['selected_for_ai'])
            self.assertEqual((row['physical_columns'],row['dependencies']),([],[]))
            self.assertTrue(all(m['id']!=key for m in report['metrics']))
        self.assertEqual(controls['events.window']['label'],'Reporting window')
        self.assertEqual(controls['events.window']['description'],'Choose the period')
        self.assertIn(b'activity,events.window,filter_only_field',result['artifacts']['omni/SEMANTIC_DICTIONARY.csv']['content'])
        self.assertEqual(omni_handoff.verify_handoff(report,self.state,self.files,self.context),report)

    def test_old_zero_counts_verify_but_removing_real_controls_fails(self):
        original = self.files
        view = json.loads(original['events.view'])
        view.pop('filters')
        topic = json.loads(original['activity.topic'])
        topic.pop('default_filters')
        self.files = {'events.view':json.dumps(view),'activity.topic':json.dumps(topic)}
        old = self.build()
        del old['views']['events']['filters']
        old.pop('handoff_sha256')
        old['handoff_sha256'] = omni_contract.canonical_hash(old)
        self.assertEqual(omni_handoff.verify_handoff(old,self.state,self.files,self.context),old)
        self.files = original
        forged = self.build()
        del forged['views']['events']['filters']
        forged['dictionary'] = [r for r in forged['dictionary'] if r['kind']!='filter_only_field']
        forged.pop('handoff_sha256')
        forged['handoff_sha256'] = omni_contract.canonical_hash(forged)
        with self.assertRaisesRegex(ValueError,'handoff.stale_or_changed'):
            omni_handoff.verify_handoff(forged,self.state,self.files,self.context)

    def test_control_added_inside_one_topic_stays_in_its_own_dictionary(self):
        topic = json.loads(self.files['activity.topic'])
        self.files['other.topic'] = json.dumps(topic)
        topic['views'] = {'events':{'filters':{'compare_by':{'type':'number'}}}}
        self.files['activity.topic'] = json.dumps(topic)
        report = self.build()
        self.assertEqual(report['static_status'],'passed',report['unknowns'])
        scopes = [row['topic'] for row in report['dictionary'] if row['id']=='events.compare_by']
        self.assertEqual(scopes,['activity'])
        self.assertEqual(report['views']['activity/events']['filters'],5)
        self.assertEqual(report['views']['events']['filters'],4)

    def test_inventory_separates_suggestion_field_from_literal_reference_text(self):
        view = json.loads(self.files['events.view'])
        field = view['filters']['window']
        field['suggest_from_field'] = 'events.id'
        field['suggestion_list'][0]['label'] = '${events.missing}'
        field['bind_to'] = ['id']
        self.files['events.view'] = json.dumps(view)
        inv = omni_inventory.inspect_model(self.files)
        row = next(f for f in inv['fields'] if f['name']=='window')
        self.assertEqual(row['kind'],'filter_only_field')
        self.assertFalse(row['unsupported_keys'])
        edges = [e for e in inv['dependencies'] if e['from']==row['id']]
        self.assertEqual({e['kind'] for e in edges},{'bind_to','suggest_from_field'})
        self.assertTrue(all(e['status']=='resolved' for e in edges))

    def test_structured_patch_refuses_to_replace_unknown_descendants(self):
        path = 'events.view'
        view = json.loads(self.files[path])
        for prop,old,new in [('suggestion_list',[{'value':'v','future_setting':True}],[{'value':'v'}]),
                             ('default_filter',{'future_condition':{'flag':True}},{'is':'open'})]:
            with self.subTest(prop=prop):
                original = copy.deepcopy(view)
                original['filters']['window'][prop] = old
                raw = json.dumps(original)
                edit = {'path':path,'pointer':'/filters/window/'+prop,'value':new,
                        'expected_sha256':omni_inventory._sha(raw.encode())}
                with self.assertRaisesRegex(ValueError,'patch.parent_replacement_refused'):
                    omni_inventory.propose_patch({path:raw},{path:raw},[edit])
                edit['expected_sha256'] = None
                with self.assertRaisesRegex(ValueError,'patch.parent_replacement_refused'):
                    omni_inventory.propose_patch({},{path:raw},[edit])


@unittest.skipUnless(omni_contract.yaml is not None and omni_contract.sqlglot is not None,
                     'Requires the pinned YAML and SQL parsers')
class FilterHandoffParserTests(unittest.TestCase):
    def test_native_yaml_and_real_expression_survive_producer_readback(self):
        files = review_fixture()
        view = json.loads(files['events.view'])
        view['dimensions']['id']['sql'] = '"ID"'
        files = {path:omni_contract.yaml.safe_dump(view if path=='events.view' else json.loads(raw))
                 for path,raw in files.items()}
        with tempfile.TemporaryDirectory() as tmp:
            state,_ = fixture(Path(tmp))
            ctx = context()
            state['inputs']['catalogue']['sha256'] = ctx['catalogue_sha256']
            report = omni_handoff.build_handoff(state,files,ctx)['summary']
            self.assertEqual(report['static_status'],'passed',report['unknowns'])
            self.assertEqual(omni_handoff.verify_handoff(report,state,files,ctx),report)
            controls = [row for row in report['dictionary'] if row['topic']=='activity'
                        and row['kind']=='filter_only_field' and row['selected_for_query']]
            self.assertEqual(len(controls),4)
