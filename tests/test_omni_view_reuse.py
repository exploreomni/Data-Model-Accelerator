"""Existing destination generation with synthetic records, never native acceptance."""
from contextlib import ExitStack
import copy
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SCRIPTS=Path(__file__).resolve().parents[1]/'skills/data-model-accelerator/scripts'
sys.path.insert(0,str(SCRIPTS))
import generate_omni_model as gen
import omni_contract as contract
import omni_destination as destination
import omni_inventory as inventory
import omni_view_reuse as reuse
from test_omni_contract import context
from test_generate_omni_model import approve

PATH='GOLD/entries.view'
NAME='gold__entries'
TARGET={'model_id':'base','branch_id':'review','connection_id':'conn','environment':'development'}
BASE={'catalog':'ANALYTICS','schema':'GOLD','table_name':'EVENTS','dimensions':{'id':{'primary_key':True}}}
OTHER={'catalog':'ANALYTICS','schema':'GOLD','table_name':'UNRELATED','dimensions':{'id':{}}}
MODEL={'entities':{'first':{'id':1},'second':{'id':2}}}
PLACEMENT={'version':'synthetic'}


def packet(extra=None,authored=None):
    def layer(files,mode):
        return {'target':dict(TARGET),'mode':mode,'fully_resolved':mode=='combined',
                'source':'scoped_authored_export' if mode=='extension' else 'model_combined',
                'revision':'same-revision','coverage':'complete','response':{'files':files,
                'viewNames':{PATH:NAME} if PATH in files else {},'checksums':{p:'server-tag' for p in files}}}
    files={PATH:json.dumps(BASE),**(extra or {})}
    return destination.capture(dict(TARGET),layer(authored or {},'extension'),layer(files,'combined'))


def spec_for(ctx,raw,views=None,topics=None,decisions=None,topic_filter_mappings=None):
    spec={'schema_version':1,'kind':'omni_generation_spec','contract_version':contract.CONTRACT_VERSION,
          'target':dict(TARGET),'review':{},'pins':{'context_sha256':contract.canonical_hash(ctx),
          'model_sha256':contract.canonical_hash(MODEL),'placement_sha256':contract.canonical_hash(PLACEMENT),
          'catalogue_sha256':ctx['catalogue_sha256'],'destination_sha256':raw['sha256']},
          'model':{},'views':views or {},'topics':topics or {},'relationships':[]}
    if decisions is not None:
        spec['view_decisions']=decisions
    if topic_filter_mappings is not None:
        spec['topic_filter_mappings']=topic_filter_mappings
    approve(spec)
    return spec


def measure(name,role):
    return {'kind':'physical','definition':{'measures':{name:{'aggregate_type':'count'}}},
            'field_mappings':{name:{'kind':'aggregate','source_refs':['model#/entities/'+role]}}}


def filter_mapping(source='first',kind='filter_only_field'):
    return {'kind':kind,'source_refs':['model#/entities/'+source]}


def control_field(name,definition,mapping=None):
    return {'kind':'physical','definition':{'filters':{name:definition}},
            'field_mappings':{name:filter_mapping() if mapping is None else mapping}}


class ReuseTests(unittest.TestCase):
    def setUp(self):
        # Exercise the production generator, ledger, dependency and field checks with
        # a JSON-subset codec. This fixture provides neither a YAML parser nor SQL validation.
        codec=SimpleNamespace(safe_load=json.loads,safe_dump=lambda obj,**kwargs:json.dumps(obj,sort_keys=True),
                              YAMLError=ValueError)
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        for module in (gen,contract,reuse,inventory):
            self.stack.enter_context(patch.object(module,'yaml',codec))
        for module in (contract,reuse,inventory):
            self.stack.enter_context(patch.object(module,'_load',json.loads))
        self.ctx=context()
        self.packet=packet({'other.view':json.dumps(OTHER)})
        self.topic={'brief':{'base_view':'events','joins':{},'fields':['events.id']}}

    def generate(self, **kwargs):
        spec=spec_for(self.ctx,self.packet,**kwargs)
        return gen.generate_model(spec,self.ctx,MODEL,PLACEMENT,self.packet)

    def test_topic_only_reuses_existing_view_and_scopes_validation(self):
        r=self.generate(topics=self.topic)
        self.assertEqual('passed',r['check']['status'],r['check'])
        self.assertEqual({'brief.topic'},set(r['files']))
        self.assertEqual(NAME,json.loads(r['files']['brief.topic'])['base_view'])
        self.assertEqual([NAME+'.id'],json.loads(r['files']['brief.topic'])['fields'])
        self.assertEqual(['other.view'],r['manifest']['validation_scope']['excluded_files'])
        self.assertEqual(contract.canonical_hash(r['effective_files']),r['check']['candidate_sha256'])
        self.assertIn('other.view',r['effective_files'])
        self.assertFalse(r['manifest']['native_verified'])
        self.assertEqual(None,r['manifest']['file_checksums']['brief.topic'])
        self.packet=packet({'brief.topic':r['files']['brief.topic']})
        again=self.generate(topics=self.topic)
        self.assertEqual({},again['files'])
        self.assertEqual('no_op',again['manifest']['disposition'])

    def test_two_models_share_one_view_and_combine_lineage(self):
        self.ctx['bindings']['visits']=copy.deepcopy(self.ctx['bindings']['events'])
        self.ctx['bindings']['visits']['evidence_sha256']='e'*64
        item=measure('number','first')
        extra=measure('number','second')
        r=self.generate(views={'events':item,'visits':extra})
        self.assertEqual('passed',r['check']['status'],r['check'])
        self.assertEqual({PATH},set(r['files']))
        self.assertEqual({'measures':{'number':{'aggregate_type':'count'}}},json.loads(r['files'][PATH]))
        self.assertEqual(['model#/entities/first','model#/entities/second'],r['manifest']['field_mappings'][0]['source_refs'])
        self.assertEqual({'events','visits'},set(r['manifest']['view_decisions'][0]['sources']))
        self.assertNotIn('dimensions',json.loads(r['files'][PATH]))

    def test_complementary_fields_and_topic_local_role_do_not_create_global_view(self):
        self.ctx['bindings']['visits']=copy.deepcopy(self.ctx['bindings']['events'])
        # Both measures already exist. Complementary source definitions reuse the same native file.
        base={**BASE,'measures':{'first':{'aggregate_type':'count'},'second':{'aggregate_type':'count'}}}
        self.packet=packet({PATH:json.dumps(base)})
        r=self.generate(views={'events':measure('first','first'),'visits':measure('second','second')},
                topics={'brief':{'base_view':'visits','joins':{},'fields':['visits.second']}},
                decisions={'visits':{'action':'reuse','reference':'review 3','topic_aliases':{'brief':'visit_role'}}})
        self.assertEqual('passed',r['check']['status'],r['check'])
        self.assertEqual({'brief.topic'},set(r['files']))
        topic=json.loads(r['files']['brief.topic'])
        self.assertEqual({'visit_role':{'extends':[NAME]}},topic['views'])
        self.assertEqual('visit_role',topic['base_view'])
        self.assertEqual(['visit_role.second'],topic['fields'])

    def test_incompatible_grain_and_access_are_held(self):
        self.ctx['bindings']['visits']=copy.deepcopy(self.ctx['bindings']['events'])
        for changes in ({'required_access_grants':['internal']},{'measures':{'n':{'aggregate_type':'sum'}}}):
            left,right=measure('n','first'),measure('n','second')
            right['definition'].update(changes)
            with self.subTest(changes=changes),self.assertRaisesRegex(ValueError,'incompatible_shared'):
                self.generate(views={'events':left,'visits':right})
        for source,column in [('first','ID'),('second','VALUE')]:
            obj={'kind':'physical','definition':{'dimensions':{source:{'primary_key':True}}},
                 'field_mappings':{source:{'kind':'physical','column':column,'source_refs':['model#/entities/'+source]}}}
            if source=='first': first=obj
            else: second=obj
        with self.assertRaisesRegex(ValueError,'incompatible_shared_view_grain'):
            self.generate(views={'events':first,'visits':second})

    def test_unrelated_changes_never_hide_an_unbound_dependency_or_broken_consumer(self):
        self.packet=packet({'other.view':json.dumps(OTHER),'dependent.topic':json.dumps(
            {'base_view':NAME,'joins':{},'fields':[NAME+'.missing']})})
        r=self.generate(topics=self.topic)
        self.assertEqual('failed',r['check']['status'])
        self.assertIn('dependent.topic',r['check']['validation_scope']['files'])
        self.assertIn('reference.unresolved',{f['code'] for f in r['check']['findings']})
        self.assertEqual(['other.view'],r['check']['validation_scope']['excluded_files'])

    def test_ambiguity_preserves_case_and_requires_exact_path(self):
        self.packet=packet({'another.view':json.dumps(BASE),'case.view':json.dumps({**BASE,'table_name':'events'})})
        with self.assertRaisesRegex(ValueError,'ambiguous_view_match'):
            self.generate(topics=self.topic)
        r=self.generate(topics=self.topic,decisions={'events':{'action':'reuse','path':PATH,'reference':'chosen'}})
        self.assertEqual(NAME,json.loads(r['files']['brief.topic'])['base_view'])
        self.assertEqual('passed',r['check']['status'],r['check'])

    def test_existing_target_or_presence_of_empty_native_names_requires_packet(self):
        spec=spec_for(self.ctx,self.packet,topics=self.topic)
        with self.assertRaisesRegex(ValueError,'existing_destination_inventory_required'):
            gen.generate_model(spec,self.ctx,MODEL,PLACEMENT)
        self.ctx['view_names']={}
        del spec['pins']['destination_sha256'],spec['target']
        spec['pins']['context_sha256']=contract.canonical_hash(self.ctx)
        approve(spec)
        with self.assertRaisesRegex(ValueError,'existing_destination_inventory_required'):
            gen.generate_model(spec,self.ctx,MODEL,PLACEMENT)

    def test_stale_pins_explicit_create_and_private_cli_artifact(self):
        spec=spec_for(self.ctx,self.packet,topics=self.topic)
        stale=copy.deepcopy(spec)
        stale['pins']['destination_sha256']='e'*64
        approve(stale)
        with self.assertRaisesRegex(ValueError,'stale_pins'):
            gen.generate_model(stale,self.ctx,MODEL,PLACEMENT,self.packet)
        self.ctx['bindings']['events']['namespace']['table']='BRAND_NEW'
        with self.assertRaisesRegex(ValueError,'explicit_new_view'):
            self.generate(views={'events':measure('total','first')})
        created=self.generate(views={'events':measure('total','first')},
                              decisions={'events':{'action':'create','reference':'approved-new-view'}})
        self.assertEqual({'events.view'},set(created['files']))
        self.ctx=context()
        with tempfile.TemporaryDirectory() as tmp,patch('builtins.print'):
            root=Path(tmp).resolve()
            args=[]
            for key,v in [('spec',spec),('context',self.ctx),('model-version',MODEL),
                          ('placement-version',PLACEMENT),('destination',self.packet)]:
                (root/key).write_text(json.dumps(v))
                args.extend(['--'+key,str(root/key)])
            self.assertEqual(0,gen.main(args+['--output',str(root/'out')]))
            self.assertEqual({'brief.topic','GENERATION_MANIFEST.json','STATIC_CHECK.json'},
                             {p.name for p in (root/'out').iterdir()})

    def test_implicit_field_retarget_needs_reviewed_override(self):
        self.ctx['bindings']['events']['columns']['OTHER']='number'
        item={'kind':'physical','definition':{'dimensions':{'id':{}}},
              'field_mappings':{'id':{'kind':'physical','column':'OTHER','source_refs':['model#/entities/first']}}}
        with self.assertRaisesRegex(ValueError,'conflicting_view_leaf'):
            self.generate(views={'events':item})

    def test_case_only_filename_is_not_evidence_for_new_physical_view(self):
        default=dict(BASE)
        default.pop('table_name')
        self.packet=packet({PATH:json.dumps(OTHER),'events.view':json.dumps(default)})
        self.ctx['bindings']['renamed']=self.ctx['bindings'].pop('events')
        with self.assertRaisesRegex(ValueError,'incomplete_relation_identity'):
            self.generate(views={'renamed':measure('count','first')},
                          decisions={'renamed':{'action':'create','reference':'requested'}})

    def test_scope_propagates_across_global_relationships_and_projects_disconnected_rows(self):
        files={k+'.view':json.dumps({'catalog':'A','schema':'B','table_name':'T'+k}) for k in 'abcd'}
        edges=[{'join_from_view':x,'join_to_view':y} for x,y in ('ab','cd')]
        files['relationships']=json.dumps(edges)
        got=reuse.validation_scope(files,files,{'a.view'},{},None)
        self.assertEqual({'a.view','b.view','relationships'},set(got))
        self.assertEqual(edges[:1],json.loads(got['relationships']))
        self.assertEqual(files,reuse.validation_scope(files,files,{'relationships'},{},None))

    def test_target_field_alias_and_scoped_filters_follow_actual_field(self):
        base={**BASE,'dimensions':{'native_key':{'sql':'"ID"'}}}
        self.packet=packet({PATH:json.dumps(base)})
        item={'kind':'physical','definition':{'dimensions':{'legacy_key':{}}},
              'field_mappings':{'legacy_key':{'kind':'physical','column':'ID','source_refs':['model#/entities/first']}}}
        reviewed=destination.review_destination(self.packet)
        spec=spec_for(self.ctx,self.packet,views={'events':item},topics={
            'brief':{'base_view':'events','joins':{},'fields':['events.legacy_key','-events.*'],
                     'default_filters':{'events.legacy_key':{'is':'events.legacy_key'}},
                     'access_filters':[{'field':'events.legacy_key','user_attribute':'user'}]}})
        _,plans,names=reuse.view_plan(spec,self.ctx,reviewed)
        mapped,_=reuse.remap_spec(spec,self.ctx,names,reviewed,plans)
        topic=mapped['topics']['brief']
        self.assertEqual([NAME+'.native_key','-'+NAME+'.*'],topic['fields'])
        self.assertEqual({NAME+'.native_key':{'is':'events.legacy_key'}},topic['default_filters'])
        self.assertEqual(NAME+'.native_key',topic['access_filters'][0]['field'])

    def test_two_unseen_names_cannot_both_create_one_relation(self):
        self.ctx['bindings']['events']['namespace']['table']='FRESH'
        self.ctx['bindings']['second']=copy.deepcopy(self.ctx['bindings']['events'])
        views={name:measure('count','first') for name in ('events','second')}
        with self.assertRaisesRegex(ValueError,'duplicate_new_physical_view'):
            self.generate(views=views,decisions={k:{'action':'create','reference':'reviewed'} for k in views})

    def test_existing_topic_access_and_inherited_field_governance(self):
        with self.assertRaisesRegex(ValueError,'access_contract'):
            reuse.object_edits({'required_access_grants':['staff']},{'required_access_grants':[]})
        self.packet=packet({PATH:json.dumps({**BASE,'measures':{'n':{'aggregate_type':'count',
                        'required_access_grants':['staff']}}})})
        with self.assertRaisesRegex(ValueError,'existing_field_behavior_requires_review'):
            self.generate(views={'events':measure('n','first')})

    def test_security_changes_to_one_role_do_not_leak_to_a_second(self):
        self.ctx['bindings']['secondary_role']=copy.deepcopy(self.ctx['bindings']['events'])
        other=measure('safe','second')
        other['definition']['measures']['safe']['required_access_grants']=['limited']
        with self.assertRaisesRegex(ValueError,'incompatible_shared_field_definition'):
            self.generate(views={'events':measure('safe','first'),'secondary_role':other})


    def test_cli_loads_exact_current_inventory_from_engagement(self):
        import guided_workflow as guided
        from test_guided_workflow import collector
        with tempfile.TemporaryDirectory() as tmp, patch.object(guided,'_assess_repository',collector):
            root=Path(tmp).resolve()
            source,run=root/'source',root/'run'
            source.mkdir()
            guided.start_engagement(source,run,{})
            raw=root/'captured.json'
            raw.write_text(json.dumps(self.packet))
            guided.record_evidence(run,raw,destination.KIND)
            spec=spec_for(self.ctx,self.packet,topics=self.topic)
            args=['--run',str(run)]
            for name,value in [('spec',spec),('context',self.ctx),('model-version',MODEL),('placement-version',PLACEMENT)]:
                file=root/(name+'.json')
                file.write_text(json.dumps(value))
                args.extend(['--'+name,str(file)])
            with patch('builtins.print'):
                self.assertEqual(0,gen.main(args+['--output',str(root/'out')]))
                self.assertEqual(NAME,json.loads((root/'out'/'brief.topic').read_bytes())['base_view'])
                raw.write_text('{}')
                self.assertNotEqual(0,gen.main(args+['--output',str(root/'second')]))
                self.assertFalse((root/'second').exists())

    def test_recognized_filename_and_verified_namespace_can_match_without_materializing_table_name(self):
        base=copy.deepcopy(BASE)
        del base['table_name']
        self.packet=packet({PATH:json.dumps(OTHER),'EVENTS.view':json.dumps(base)})
        r=self.generate(topics=self.topic)
        self.assertEqual('passed',r['check']['status'],r['check'])
        self.assertEqual({'brief.topic'},set(r['files']))
        self.assertEqual('EVENTS',json.loads(r['files']['brief.topic'])['base_view'])
        self.assertNotIn('table_name',json.loads(r['effective_files']['EVENTS.view']))


    def test_filter_only_mapping_has_lineage_no_column_and_single_authored_property(self):
        item=control_field('period',{'type':'string'},filter_mapping(kind='filter_only'))
        result=self.generate(views={'events':item})
        self.assertEqual('passed',result['check']['status'],result['check'])
        self.assertEqual({PATH},set(result['files']))
        self.assertEqual({'filters':{'period':{'type':'string'}}},json.loads(result['files'][PATH]))
        self.assertEqual([{'kind':'filter_only_field','target':NAME+'.period','source_refs':['model#/entities/first']}],
                         result['manifest']['field_mappings'])
        self.assertNotIn('period',result['validation_context']['bindings'][NAME]['columns'])

    def test_inherited_filter_no_op_and_sparse_label_keeps_suggestions_defaults_and_grants(self):
        observed={'type':'string','suggestion_list':[{'value':'A','label':'Alpha'}],
                  'default_filter':{'is':'A'},'required_access_grants':['viewer']}
        self.ctx['access_grants']=['viewer']
        self.packet=packet({PATH:json.dumps({**BASE,'filters':{'mode':observed}})})
        result=self.generate(views={'events':control_field('mode',dict(observed))})
        self.assertEqual({},result['files'])
        self.assertEqual('passed',result['check']['status'],result['check'])
        changed=self.generate(views={'events':control_field('mode',{'label':'Mode selector'})})
        self.assertEqual({'filters':{'mode':{'label':'Mode selector'}}},json.loads(changed['files'][PATH]))
        self.assertEqual({**observed,'label':'Mode selector'},json.loads(changed['effective_files'][PATH])['filters']['mode'])
        with self.assertRaisesRegex(ValueError,'conflicting_view_leaf_requires_reviewed_override'):
            self.generate(views={'events':control_field('mode',{'type':'number'})})

    def test_filter_mapping_source_coverage_and_kind_are_mandatory(self):
        for mapping,reason in [({'kind':'filter_only','source_refs':[]},'source_references'),
                               ({'kind':'filter_only_field','source_refs':['model#/absent']},'source_reference_unresolved'),
                               ({**filter_mapping(),'column':'ID'},'nonphysical_column'),
                               ({**filter_mapping(),'output':'rendered'},'output_placement'),
                               ({'kind':'physical','column':'ID','source_refs':['model#/entities/first']},'filter_mapping_category')]:
            with self.subTest(mapping=mapping), self.assertRaisesRegex(ValueError,reason):
                self.generate(views={'events':control_field('mode',{'type':'string'},mapping)})
        with self.assertRaisesRegex(ValueError,'filter_only_field_definition'):
            self.generate(views={'events':control_field('mode',{'type':'string','sql':'1'})})
        with self.assertRaisesRegex(ValueError,'field_category_conflict'):
            self.generate(views={'events':control_field('id',{'type':'number'})})
        self.packet=packet({PATH:json.dumps({**BASE,'filters':{'count':{'type':'number'}}})})
        with self.assertRaisesRegex(ValueError,'field_category_conflict'):
            self.generate(views={'events':measure('count','first')})

    def test_local_control_provenance_and_bound_field_are_scoped_to_one_topic(self):
        control={'type':'string','suggest_from_field':'events.id','bind_to':['events.id']}
        topics={**self.topic,'lookup':{'base_view':'events','joins':{},'views':{'events':{'filters':{'mode':control}}}}}
        mapping={'lookup':{'events':{'mode':filter_mapping()}}}
        result=self.generate(topics=topics,topic_filter_mappings=mapping)
        self.assertEqual({'brief.topic','lookup.topic'},set(result['files']))
        self.assertNotIn('filters',json.loads(result['effective_files'][PATH]))
        self.assertNotIn('views',json.loads(result['files']['brief.topic']))
        published=json.loads(result['files']['lookup.topic'])['views'][NAME]['filters']['mode']
        self.assertEqual(NAME+'.id',published['suggest_from_field'])
        self.assertEqual([NAME+'.id'],published['bind_to'])
        self.assertEqual('lookup',result['manifest']['field_mappings'][0]['topic'])
        self.assertEqual(NAME+'.mode',result['manifest']['field_mappings'][0]['target'])
        with self.assertRaisesRegex(ValueError,'topic_filter_mapping_required'):
            self.generate(topics=topics)
        stale=copy.deepcopy(mapping)
        stale['lookup']['events']['other']=filter_mapping()
        with self.assertRaisesRegex(ValueError,'topic_filter_mapping_scope'):
            self.generate(topics=topics,topic_filter_mappings=stale)

    def test_scoped_override_reuses_view_lineage_and_identical_inherited_definition(self):
        existing={'type':'string','label':'Existing'}
        self.packet=packet({PATH:json.dumps({**BASE,'filters':{'mode':existing}})})
        item=control_field('mode',existing)
        topics={'local':{'base_view':'events','joins':{},'views':{'events':{'filters':{'mode':existing}}}}}
        result=self.generate(views={'events':item},topics=topics)
        self.assertEqual('passed',result['check']['status'],result['check'])
        self.assertEqual({'local.topic'},set(result['files']))
        self.assertNotIn('views',json.loads(result['files']['local.topic']))
        self.assertEqual({'global','local'},{r.get('topic','global') for r in result['manifest']['field_mappings']})
        topics['local']['views']['events']['filters']['mode']={'label':'Local only'}
        result=self.generate(views={'events':item},topics=topics)
        self.assertEqual({'label':'Local only'},json.loads(result['files']['local.topic'])['views'][NAME]['filters']['mode'])
        self.assertEqual(existing,json.loads(result['effective_files'][PATH])['filters']['mode'])

    def test_dynamic_consumers_suggestion_literals_and_source_ids_remap_independently(self):
        self.packet=packet({PATH:json.dumps({**BASE,'filters':{'control':{'type':'string'}}})})
        label='Show events.legacy and ${events.legacy} / {{filters.events.legacy.value}}'
        item=control_field('legacy',{'type':'string','label':label,'description':label,
                           'suggestion_list':[{'value':'events.legacy','label':label}],
                           'default_filter':{'is':'events.legacy'}})
        expression="CASE {{filters.events.legacy.value}} WHEN 'events.legacy' THEN {{# events.legacy.filter }} " +                    "${events.id} {{/ events.legacy.filter }} END -- {{filters.events.legacy.value}}"
        item['definition']['dimensions']={'choice':{'sql':expression}}
        item['field_mappings']['choice']={'kind':'derived','source_refs':['model#/entities/second']}
        spec=spec_for(self.ctx,self.packet,views={'events':item},decisions={
            'events':{'action':'extend','reference':'reviewed reference','field_names':{'legacy':'control'}}})
        dest=destination.review_destination(self.packet)
        _,plans,aliases=reuse.view_plan(spec,self.ctx,dest)
        mapped,_=reuse.remap_spec(spec,self.ctx,aliases,dest,plans)
        body=mapped['views'][NAME]['definition']
        sql=body['dimensions']['choice']['sql']
        self.assertIn('{{filters.'+NAME+'.control.value}}',sql)
        self.assertIn('{{# '+NAME+'.control.filter }}',sql)
        self.assertIn('{{/ '+NAME+'.control.filter }}',sql)
        self.assertIn("'events.legacy'",sql)
        self.assertTrue(sql.endswith('-- {{filters.events.legacy.value}}'))
        self.assertEqual({'is':'events.legacy'},body['filters']['control']['default_filter'])
        self.assertEqual(label,body['filters']['control']['label'])
        self.assertEqual(label,body['filters']['control']['description'])
        self.assertEqual([{'value':'events.legacy','label':label}],body['filters']['control']['suggestion_list'])


    def test_structured_filter_leaves_keep_sibling_settings(self):
        inherited={'type':'string','label':'Pinned control'}
        self.packet=packet({PATH:json.dumps({**BASE,'filters':{'mode':inherited}})})
        for prop,setting in [('default_filter',{'is':'A'}),('suggestion_list',[{'value':'A','label':'Alpha'}])]:
            with self.subTest(prop=prop):
                result=self.generate(views={'events':control_field('mode',{prop:setting})})
                self.assertEqual({'filters':{'mode':{prop:setting}}},json.loads(result['files'][PATH]))
                self.assertEqual({**inherited,prop:setting},json.loads(result['effective_files'][PATH])['filters']['mode'])
                self.assertEqual('passed',result['check']['status'],result['check'])

    def test_existing_topic_only_control_patch_preserves_other_topics_and_global_filter(self):
        observed={**BASE,'filters':{'mode':{'type':'string','label':'Global'}}}
        old={'base_view':NAME,'joins':{},'fields':[NAME+'.id'],'description':'Retain these notes.'}
        self.packet=packet({PATH:json.dumps(observed),'brief.topic':json.dumps(old),'second.topic':json.dumps(old)})
        spec={'brief':{'base_view':'events','views':{'events':{'filters':{'mode':{'label':'Local'}}}}}}
        result=self.generate(topics=spec,topic_filter_mappings={'brief':{'events':{'mode':filter_mapping()}}})
        self.assertEqual({'brief.topic'},set(result['files']))
        self.assertEqual({'views':{NAME:{'filters':{'mode':{'label':'Local'}}}}},json.loads(result['files']['brief.topic']))
        self.assertEqual('Retain these notes.',json.loads(result['effective_files']['brief.topic'])['description'])
        self.assertEqual(json.dumps(old),result['effective_files']['second.topic'])
        self.assertEqual(json.dumps(observed),result['effective_files'][PATH])
        self.assertEqual('passed',result['check']['status'],result['check'])


    def test_net_new_controls_are_generated_with_no_physical_column_or_metric_output(self):
        self.ctx['bindings']['events']['columns']={}
        item=control_field('input_period',{'type':'timestamp'})
        spec=spec_for(self.ctx,self.packet,views={'events':item},topics={
            'brief':{'base_view':'events','joins':{},'views':{'events':{'filters':{'input_period':{'label':'Reporting period'}}}}}})
        spec['target']='new_model'
        spec['pins'].pop('destination_sha256')
        approve(spec)
        r=gen.generate_model(spec,self.ctx,MODEL,PLACEMENT)
        self.assertEqual('passed',r['check']['status'],r['check'])
        definition=json.loads(r['files']['events.view'])
        self.assertEqual({'input_period':{'type':'timestamp'}},definition['filters'])
        self.assertNotIn('dimensions',definition)
        self.assertNotIn('measures',definition)
        self.assertEqual([('global','events.input_period'),('brief','events.input_period')],
                         [(m.get('topic','global'),m['target']) for m in r['manifest']['field_mappings']])


    def test_legacy_metric_bundle_retains_original_candidate_hash_and_mapping_shape(self):
        spec=spec_for(self.ctx,self.packet,views={'events':measure('n','first')})
        spec.pop('target')
        spec['pins'].pop('destination_sha256')
        approve(spec)
        r=gen.generate_model(spec,self.ctx,MODEL,PLACEMENT)
        expected={'events.view':json.dumps({'catalog':'ANALYTICS','schema':'GOLD','table_name':'EVENTS',
                                            'measures':{'n':{'aggregate_type':'count'}}},sort_keys=True)}
        self.assertEqual(expected,r['files'])
        self.assertEqual(contract.canonical_hash(expected),r['manifest']['candidate_sha256'])
        self.assertEqual([{'target':'events.n','kind':'aggregate','source_refs':['model#/entities/first']}],
                         r['manifest']['field_mappings'])


    def test_existing_control_grants_cannot_be_replaced_or_masked_by_a_mapping(self):
        secured={'type':'string','required_access_grants':['viewer']}
        self.packet=packet({PATH:json.dumps({**BASE,'filters':{'mode':secured}})})
        self.ctx['access_grants']=['viewer','other']
        for patch in ({'required_access_grants':[]},{'required_access_grants':['other']},
                      {'ignored_props':{'required_access_grants':'shallow'}}):
            with self.subTest(patch=patch):
                pointer='/filters/mode/'+next(iter(patch))
                with self.assertRaisesRegex(ValueError,'existing_access_contract_requires_review'):
                    self.generate(views={'events':control_field('mode',patch)},decisions={
                                  'events':{'action':'extend','reference':'ordinary mapping review','overrides':[pointer]}})
                topics={'brief':{'base_view':'events','joins':{},'views':{'events':{'filters':{'mode':patch}}}}}
                with self.assertRaisesRegex(ValueError,'existing_access_contract_requires_review'):
                    self.generate(topics=topics,topic_filter_mappings={'brief':{'events':{'mode':filter_mapping()}}})

    def test_topic_role_honors_grants_from_its_parent_view_chain(self):
        secured={'type':'number','required_access_grants':['viewer']}
        views={'base':{'filters':{'mode':secured}},'indirect':{'extends':['base']}}
        topic={'views':{'reader':{'extends':['indirect'],'filters':{'mode':{'required_access_grants':[]}}}}}
        with self.assertRaisesRegex(ValueError,'existing_access_contract_requires_review'):
            reuse.sparse_topic_filters(topic,{},lambda name:views.get(name,{}))


@unittest.skipUnless(contract.yaml is not None and contract.sqlglot is not None,'Approved YAML/SQL runtimes required')
class ActualParserReuseTests(unittest.TestCase):
    def test_existing_nested_authored_leaf_keeps_comments_priorities_and_exact_field_ids(self):
        yaml=contract.yaml
        source='# keep this note\r\ncatalog: ANALYTICS\r\nschema: GOLD\r\ntable_name: EVENTS\r\ndimensions:\r\n  id:\r\n    primary_key: true\r\n'
        raw=packet({PATH:source},authored={PATH:source})
        ctx=context()
        spec=spec_for(ctx,raw,views={'events':measure('how_many','first')},
                      topics={'brief':{'base_view':'events','joins':{},'fields':['events.how_many']}})
        r=gen.generate_model(spec,ctx,MODEL,PLACEMENT,raw)
        self.assertEqual('passed',r['check']['status'],r['check'])
        self.assertTrue(r['files'][PATH].startswith(source))
        self.assertEqual({'aggregate_type':'count'},yaml.safe_load(r['files'][PATH])['measures']['how_many'])
        self.assertEqual([NAME+'.how_many'],yaml.safe_load(r['files']['brief.topic'])['fields'])
        self.assertEqual('server-tag',r['manifest']['file_checksums'][PATH])
        self.assertFalse(r['check']['security_verified'])
        with tempfile.TemporaryDirectory() as tmp:
            output=Path(tmp).resolve()/'candidate'
            gen.write_candidate(r,output)
            self.assertEqual((output/PATH).read_bytes(),r['files'][PATH].encode())
