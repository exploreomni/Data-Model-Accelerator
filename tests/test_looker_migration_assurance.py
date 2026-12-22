"""Exercise source-to-design and validation contracts with synthetic data and a recording transport."""
import copy
import hashlib
import json
from pathlib import Path
from runpy import run_path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_guided_workflow import BASE, collector, workflow
from test_engagement_stages import candidate
from test_omni_destination import captured
from test_windows_guided import WindowsRoutingDouble
import design_consistency
import engagement_stages as stages
import lint_delivery
import looker_grain
import looker_model_assurance as assurance
import migration_preflight
import modeling_lints
import workflow_files
from source_adapters import looker

write_utf8 = run_path(str(Path(__file__).with_name('text_fixtures.py')))['write_utf8']

PIN = 'a' * 64


def source_files():
    return {'sample.model.lkml':json.dumps({'includes':['/base.explore.lkml'], 'explores':[
                {'name':'reporting','extends__all':[['base']], 'label':'Reviewed label',
                 'access_filters':[{'field':'activity.region','user_attribute':'region'}],
                 'sql_always_where':'child condition', 'joins':[{'name':'detail','label':'Child'}]}]}),
            'base.explore.lkml':json.dumps({'explores':[{'name':'base','from':'activity',
                'required_access_grants':['staff'], 'sql_always_where':'parent condition',
                'access_filters':[{'field':'activity.team','user_attribute':'team'}],
                'joins':[{'name':'detail','type':'left_outer','required_access_grants':['private_detail']}]}],
                'views':[{'name':'activity','dimensions':[{'name':'score','required_access_grants':['sensitive']}]},
                         {'name':'detail'}]})}


def exported(files):
    # Exercise model includes, native declaration traversal, evidence links and the exported contract.
    with patch.object(looker, '_load_lookml', json.loads):
        report = looker.parse(files)
    return report, next(r for r in report['objects'] if r['kind']=='lookml_explore_review' and r['name']=='reporting')


class SourceTests(unittest.TestCase):
    def test_inheritance_source_and_grants(self):
        report,src = exported(source_files())
        details = src['details']
        self.assertEqual(details['sql_always_where'],'child condition')
        self.assertEqual([f['definition']['user_attribute'] for f in details['access_filters']],['team','region'])
        self.assertEqual(details['joins']['detail']['type'],'left_outer')
        self.assertEqual(details['joins']['detail']['label'],'Child')
        self.assertEqual({x['grant'] for x in details['grant_decisions']},{'private_detail','sensitive','staff'})
        self.assertTrue(all(set(x['options'])=={'grant','open','retire'} for x in details['grant_decisions']))
        self.assertEqual(len({e['sha256'] for e in details['source_chain']}),2)
        self.assertFalse(report['execution_performed'])
        for broken in ('missing','reporting'):
            files=source_files()
            model=json.loads(files['sample.model.lkml'])
            model['explores'][0]['extends__all']=[[broken]]
            files['sample.model.lkml']=json.dumps(model)
            with patch.object(looker,'_load_lookml',json.loads):
                result=looker.parse(files)
            self.assertFalse(any(o['kind']=='lookml_explore_review' and o['name']=='reporting' for o in result['objects']))
            self.assertIn('looker.explore_inheritance_unresolved',{g['code'] for g in result['gaps']})

    def test_standing_rules_and_exact_value_branches(self):
        _,src=exported(source_files())
        src['details']['grant_decisions']=[]
        topic={'label':'Reviewed label','access_filters':[],'always_where_filters':{'activity.active':{'is':True}},
               'views':{'spine':{'dimensions':{'count':{'ignored':False}}}}}
        views={'spine':{'query':{'base_view':'activity'},'dimensions':{'count':{'ignored':True}}}}
        row={'source':src,'source_sha256':assurance.digest(src),'access':[],'view_scope':['spine'],
             'spine_fields':['spine.count'],'properties':[],'grant_decisions':[],'reverse_joins':[],
             'always_where':{'activity.active':{'is':True}},
             'text_mappings':{'join.detail':{'disposition':'outside_selected_scope','reason':'Detail is excluded from this Topic','decision_sha256':PIN}}}
        for access in src['details']['access_filters']:
            d=access['definition']
            target={**d,'values_for_unfiltered':['approved scope']}
            row['access'].append({'source_field':d['field'],'source_attribute':d['user_attribute'],'target':target,
                                  'evidence_sha256':PIN,'nulls':'exclude'})
            row['access'][-1]['unfiltered_approval'] = dict(
                scope_sha256=assurance.unfiltered_scope(row['source_sha256'],row['access'][-1]),
                owner_decision_sha256='b'*64, approved_values=['approved scope'])
            topic['access_filters'].append(copy.deepcopy(target))
            topic['always_where_filters'][d['field']]={'not':None}
        def findings():
            out=[]
            assurance.check({'schema_version':1,'topics':{'reporting':row}},{'reporting':topic},views,[],out.append)
            return out
        self.assertEqual(findings(),[])
        # Editing the target and its expected mapping together cannot extend access.
        for mapping in (topic['access_filters'][1],row['access'][1]['target']):
            mapping['values_for_unfiltered']=['other']
        self.assertIn('migration.unfiltered_source_semantics_required',findings())
        for mapping in (topic['access_filters'][1],row['access'][1]['target']):
            mapping['values_for_unfiltered']=['approved scope']
        original = row['access'][1].pop('unfiltered_approval')
        self.assertIn('migration.unfiltered_source_semantics_required',findings())
        row['access'][1]['unfiltered_approval']=original
        self.assertEqual(findings(),[])
        del topic['always_where_filters']['activity.team']
        topic['access_filters'][1]['values_for_unfiltered']=['different']
        topic['views']['spine']['dimensions']['count'].clear()
        topic.update(label='New',synonyms=['autogenerated'])
        self.assertTrue({'migration.source_label_or_description_changed','migration.access_null_guard_required',
                         'migration.access_filter_contract_changed','migration.protected_feature_requires_source',
                         'migration.spine_field_needs_topic_override'}<=set(findings()))
        row['source_sha256']='0'*64
        self.assertIn('migration.source_evidence_required',findings())
        assurance.guard_shared({'x':'{"dimensions":{"id":{}}}'},{'x':'{"dimensions":{"id":{},"new":{}}}'},{'x'},json.loads)
        with self.assertRaisesRegex(ValueError,'additive'):
            assurance.guard_shared({'x':'{"dimensions":{"id":{}}}'},{'x':'{"dimensions":{}}'},{'x'},json.loads)
        for policy in ({'required_access_grants':['restricted']},{'always_where_filters':{'activity.region':{'not':None}}},
                       {'views':{'activity':{'dimensions':{'private':{'mask':'redact'}}}}}):
            with self.assertRaisesRegex(ValueError,'preserve_target_governance'):
                assurance.guard_topic_governance(policy,{'label':'changed'})

    def test_shared_and_topic_only_aliases_are_distinct(self):
        shared = {'base':{'dimensions':{'old':{}}}}
        topics = {'a':{'views':{'alias':{'extends':['base'],'dimensions':{'id':{}}},
                                'base':{'dimensions':{'old':{'label':'display'},'id':{}}}}}}
        self.assertEqual(assurance.topic_only_fields(topics,shared),{'alias.id','base.id'})

    def test_retired_field_cannot_survive_as_another_native_kind(self):
        _, source = exported(source_files())
        source['details'].update(label='Review', sql_always_where='', source_text={}, access_filters=[],
                                 grant_decisions=[{'scope':'field.items.score','grant':'private'}])
        decision = {'scope':'field.items.score','grant':'private','decision':'retire','decision_sha256':PIN,
                    'owner':'items','path':'/dimensions/score'}
        row = {'source':source,'source_sha256':assurance.digest(source),'access':[],'view_scope':['items'],
               'spine_fields':[],'properties':[],'grant_decisions':[decision],'reverse_joins':[]}
        def check(items):
            out = []
            assurance.check({'schema_version':1,'topics':{'reporting':row}},
                            {'reporting':{'label':'Review'}},{'items':items},[],out.append)
            return out
        self.assertEqual(check({}),[])
        self.assertIn('migration.retired_object_still_present',check({'measures':{'score':{}}}))
        decision['owner'] = 'absent'
        self.assertIn('migration.field_retirement_mapping_required',check({}))

    def test_guided_native_only_exact_decisions_and_review(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(workflow,'_assess_repository',collector):
            base=Path(tmp).resolve();source=base/'src';source.mkdir();run=base/'run'
            raw=source_files()
            for path,content in raw.items():write_utf8(source/path, content)
            proposal=candidate()
            for entity in proposal['entities']:
                entity['source_paths']=['sample.model.lkml','base.explore.lkml']
                entity['catalogue_pointers']=[]
            answers={**BASE,'semantic_target':'omni','modeling_scope':'omni_native_only','migration_scope':'model_semantic',
                     'input_handling':'metadata_only', 'deliverables':['implementation','documentation']}
            workflow.start_engagement(source,run,answers)
            report,src=exported(raw)
            path=base/'src-report.json';write_utf8(path, json.dumps(report))
            envelope={'design':proposal,'looker_scopes':[{'report_path':str(path),'report_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
                       'object_id':src['id'],'model_ids':['orders'],'asset_ids':['report:orders']}]}
            state=workflow.stage_action(run,'import-design',document=envelope)
            with self.assertRaisesRegex(ValueError,'destination'):
                stages.review_bindings(state,['orders'])
            dest=base/'destination.json';write_utf8(dest, json.dumps(captured()))
            workflow.record_evidence(run,dest,'omni_destination_inventory')
            state=workflow.status_engagement(run,refresh=True)
            design=stages.design(state)
            self.assertFalse(state['readiness']['generation_ready'])
            self.assertTrue(state['readiness']['omni_design_destination'])
            self.assertEqual(len(design['decisions']),3)
            response={'schema_version':1,'kind':'decision_responses','intent':'record_answers','design_id':design['id'],
                      'design_revision':design['revision'],'request_only':True,'answers':[
                          {'decision_id':d['id'],'answer':'Keep','option_id':'grant','rationale':'Source access policy'} for d in design['decisions']]}
            with self.assertRaisesRegex(ValueError,'stale'):
                workflow.stage_action(run,'answer-decisions',document={**response,'design_sha256':'0'*64})
            state=workflow.stage_action(run,'answer-decisions',document=response)
            pins=stages.review_bindings(state,['orders'])
            self.assertEqual(pins['design_sha256'],design['sha256'])
            fixture=GrainTests();fixture.setUp()
            probe=looker_grain.run({**fixture.spec,'design_sha256':design['sha256']},fixture.pre,fixture)
            receipt_path=base/'grain.json';write_utf8(receipt_path, json.dumps(probe))
            state=workflow.record_evidence(run,receipt_path,'looker_grain_evidence')
            recorded=next(r for r in state['evidence'] if r['kind']=='looker_grain_evidence')
            self.assertEqual(recorded['grain_summary']['evidence_mode'],'synthetic_fixture')
            self.assertEqual(recorded['assurance'],'recorded_unverified')
            review={'schema_version':1,'kind':'human_design_review','decision':'approve','reviewer':'reviewer',
                    'review_reference':'synthetic://human/approved','bindings':pins}
            state=workflow.stage_action(run,'approve-design',document=review,entities=['orders'])
            self.assertIn('orders',stages.require_stage(state,'semantic',['orders']))
            self.assertEqual(stages.approved_entities(state,stage='implementation'),set())
            self.assertEqual(stages.public_view(state)['requested_stages'],['semantic','validation'])
            workflow.stage_action(run,'stage',stage='semantic',entities=['orders'])
            artifacts=base/'artifacts';artifacts.mkdir()
            tasks={'schema_version':1,'tasks':[{'id':'topic','stage':'semantic','entity_ids':['orders'],'depends_on':[],
                'components':[],'outputs':['orders.topic.yaml']},{'id':'audit','stage':'validation','entity_ids':['orders'],
                'depends_on':['topic'],'components':[],'outputs':['audit.json']}]}
            state=workflow.stage_action(run,'plan-tasks',artifact_root=artifacts,document=tasks)
            by_id={r['id']:r for r in state['workflow']['last_plan']['tasks']}
            self.assertEqual(by_id['topic']['action'],'regenerate')
            self.assertEqual(by_id['audit']['action'],'blocked')
            scope = by_id['topic']['looker_source_scope']
            self.assertEqual(scope['orders'], {src['id']:assurance.digest(src)})
            output = 'orders.topic.yaml'
            write_utf8(artifacts/output, 'base_view: activity')
            hashes = {output:hashlib.sha256((artifacts/output).read_bytes()).hexdigest()}
            plan = state['workflow']['last_plan']
            import generate_omni_model
            import io
            from contextlib import redirect_stdout
            seed=base/'unchecked.json'
            write_utf8(seed, '{}')
            argv=['--run',str(run),'--task','topic','--output',str(base/'unchecked-candidate')]
            for flag in ('spec','context','model-version','placement-version'):
                argv += ['--'+flag,str(seed)]
            with redirect_stdout(io.StringIO()) as captured_result:
                self.assertEqual(generate_omni_model.main(argv),1)
            self.assertIn('generation.looker_',captured_result.getvalue())
            self.assertFalse((base/'unchecked-candidate').exists())
            registration = {'task_id':'topic','fingerprint':by_id['topic']['fingerprint'],'run_id':'source-test',
                            'plan_sha256':plan['plan_sha256'],'outputs':hashes,'evidence_reference':'local:test'}
            with self.assertRaisesRegex(ValueError,'generation.looker_'):
                workflow.stage_action(run,'record-task',artifact_root=artifacts,document=registration)
            with self.assertRaises(ValueError):
                workflow.stage_action(run,'stage',stage='implementation',entities=['orders'])
            write_utf8(dest, '{}')
            state=workflow.status_engagement(run, refresh=True)
            self.assertFalse(stages.approved_entities(state,stage='semantic'))

    def test_cross_join_is_not_a_column_and_preserves_physical_uncertainty(self):
        doc=candidate()
        edge=doc['relationships'][0]
        edge.update(predicate=' 1 = 1 ',from_columns=['1'],to_columns=['1'])
        result=design_consistency.assess_design(doc)
        self.assertIn('cross_join_grain_unverified',json.dumps(result))
        self.assertNotIn('relationship_column_missing',json.dumps(result))
        edge.update(predicate='1 = 2')
        self.assertIn('relationship_column_missing',json.dumps(design_consistency.assess_design(doc)))

    def test_delivery_relocated_filenames_and_win_native_read(self):
        doc={'files':[{'path':'bundle/db/items.sql'}],'models':[{'id':'sales','code':'source/items.sql'}]}
        self.assertEqual(modeling_lints._model_sql(doc)['sales']['path'],'bundle/db/items.sql')
        doc['files'].append({'path':'second/items.sql'})
        self.assertEqual(modeling_lints._model_sql(doc),{})
        with tempfile.TemporaryDirectory() as tmp, patch.object(workflow_files,'windows',WindowsRoutingDouble()) as backend:
            path=Path(tmp).resolve()/'one.sql';path.write_bytes(b'abc')
            self.assertEqual(lint_delivery._read(path,3),b'abc')
            self.assertIn(path,backend.reads)


class GrainTests(unittest.TestCase):
    def setUp(self):
        request = {
            'schema':'migration-preflight-request.v1','access_mappings':[],
            'access_model':'confirmed_unrestricted','source_mode':'retained_capture','source_capture_sha256':PIN,
            'source':{'principal_ref':'reader','evidence_ref':'source-proof','unrestricted_evidence_ref':'scope-source','groups':[]},
            'target':{'principal_ref':'reviewer','evidence_ref':'target-proof','unrestricted_evidence_ref':'scope-target'},
        }
        # CI also runs unittest under a normal interpreter. Exercise the operator's
        # isolated CLI for the receipt, independently of the test runner's flags.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve() / 'preflight.json'
            path.write_text(json.dumps(request), encoding='utf-8')
            result = subprocess.run([sys.executable,'-I','-S','-B',migration_preflight.__file__,
                                     '--request',str(path)], capture_output=True, check=True, timeout=15)
        self.pre = json.loads(result.stdout)
        self.assertTrue(self.pre['runtime']['isolated'])
        self.assertTrue(self.pre['parity_ready'])
        self.spec={'model':'source_model','relation':['approved','activity'],'keys':['entry_id'],
                   'cross_relation':None,'kind':'unique_key','expected':{'duplicate_rows':0},'design_sha256':PIN}
        self.calls=[]
        self.data=b'ROW_COUNT,DUPLICATE_ROWS,NULL_ROWS\r\n6,0,1\r\n'
        self.allowed=True

    def authorize(self,auth):
        self.calls.append(auth)
        return self.allowed

    def request(self,side,verb,path,body):
        self.calls.append((side,verb,path,body))
        if body:
            self.assertEqual(hashlib.sha256(body['sql'].encode()).hexdigest(),self.calls[0]['sql_sha256'])
        return 200,b'{"slug":"abc123"}' if body else self.data

    def observe(self,side,auth,result):
        return {'evidence_mode':'synthetic_fixture','principal_ref':auth['observed_user_id'],
                'result_sha256':result['sha256'],'evidence_ref':'fixture-observation',
                'sql_sha256':auth['sql_sha256'],'preflight_sha256':auth['preflight_sha256']}

    def test_bounded_execution_readback_and_no_warehouse_authority(self):
        for kind,keys,right,expected,raw in [
                ('unique_key',['entry_id'],None,{'duplicate_rows':0},self.data),
                ('join_fanout',{'left':['entry_id'],'right':['id']},['approved','detail'],{'extra_rows':0},
                 b'left_rows,joined_rows,extra_rows\n5,8,3\n'),
                ('cross_join',[],['approved','calendar'],{'cross_rows':9},b'left_rows,right_rows,cross_rows\n3,3,9\n')]:
            with self.subTest(kind=kind):
                self.calls.clear();self.data=raw
                spec={**self.spec,'kind':kind,'keys':keys,'cross_relation':right,'expected':expected}
                result=looker_grain.run(spec,self.pre,self)
                summary=looker_grain.inspect(result,PIN)
                self.assertEqual(summary['evidence_mode'],'synthetic_fixture')
                self.assertEqual(summary['matches_expectation'],kind != 'join_fanout')
                self.assertEqual([x[2] for x in self.calls[1:]],['/api/4.0/sql_queries','/api/4.0/sql_queries/abc123/run/csv'])
                self.assertEqual(result['preflight_sha256'],migration_preflight.digest(self.pre))
                self.assertNotIn('preflight',result)
                with self.assertRaisesRegex(ValueError,'invalid_grain_observation'):
                    looker_grain.inspect({**result,'observation':{**result['observation'],'preflight_sha256':'0'*64}},PIN)
                with self.assertRaisesRegex(ValueError,'stale'):looker_grain.inspect(result,'b'*64)
                with self.assertRaises(ValueError):looker_grain.inspect({**result,'result_csv':'1'},PIN)
        self.allowed=False;self.calls.clear()
        with self.assertRaisesRegex(ValueError,'read_only'):looker_grain.run(self.spec,self.pre,self)
        self.assertEqual(len(self.calls),1)
        for override in ({'relation':['events; DROP']},{'keys':['n']},{'sql':'SELECT 1'},{'expected':{}}):
            with self.assertRaises(ValueError):looker_grain.prepare({**self.spec,**override},self.pre)

    def test_templates_count_independently_known_duplicate_null_and_fanout_rows(self):
        import sqlite3
        db=sqlite3.connect(':memory:');self.addCleanup(db.close)
        db.execute('CREATE TABLE activity (entry_id INTEGER)')
        db.executemany('INSERT INTO activity VALUES (?)', [(1,), (1,), (2,), (None,)])
        db.execute('CREATE TABLE detail (id INTEGER)')
        db.executemany('INSERT INTO detail VALUES (?)', [(1,), (1,), (3,)])
        for kind, keys, right, expected, counts in [
                ('unique_key',['entry_id'],None,{'null_rows':1},(4,1,1)),
                ('join_fanout',{'left':['entry_id'],'right':['id']},['detail'],{'extra_rows':2},(4,6,2)),
                ('cross_join',[],['detail'],{'cross_rows':12},(4,3,12))]:
            plan=looker_grain.prepare({**self.spec,'relation':['activity'],'kind':kind,'keys':keys,
                                      'cross_relation':right,'expected':expected},self.pre)
            self.assertEqual(db.execute(plan['sql']).fetchall(), [counts])


class CandidateEntryTests(unittest.TestCase):
    def test_target_observations_bind_to_the_selected_destination(self):
        scope = {'environment':'test','warehouse':'bigquery','catalogue_sha256':'a'*64}
        caps = {**scope,'destination_sha256':'b'*64,'version':'observed build',
                'features':{'sql.corr':{'supported':True,'evidence_sha256':'c'*64}}}
        ctx = {**scope,'looker_migration':{'capabilities':caps}}
        self.assertEqual(assurance.target_capabilities(ctx,destination={'sha256':'b'*64},verify_destination=True),
                         {'sql.corr':True})
        for other in (None, {'sha256':'d'*64}):
            with self.subTest(other=other), self.assertRaisesRegex(ValueError,'destination_mismatch'):
                assurance.target_capabilities(ctx,destination=other,verify_destination=True)
        for item in ({'warehouse':'snowflake'}, {'version':''}, {'features':{'sql.corr':{'supported':True}}}):
            with self.subTest(item=item), self.assertRaisesRegex(ValueError,'invalid'):
                assurance.target_capabilities({**scope,'looker_migration':{'capabilities':{**caps,**item}}})

    def test_checker_executes_profile_for_requested_topic(self):
        from test_omni_contract import context
        from test_omni_filter_handoff import review_fixture
        import omni_contract as contract
        import omni_query_views as queries
        from types import SimpleNamespace
        from contextlib import ExitStack
        files=review_fixture()
        docs={k:json.loads(v) for k,v in files.items()}
        topic=docs['activity.topic']
        _,src=exported(source_files())
        src['details'].update(access_filters=[],grant_decisions=[],source_text={},sql_always_where='')
        src['details']['label']=topic.get('label','Original business label')
        topic['label']=src['details']['label']
        docs['activity.topic']=topic
        row={'source':src,'source_sha256':assurance.digest(src),'access':[],'view_scope':['events'],
             'spine_fields':[],'properties':[],'grant_decisions':[],'reverse_joins':[]}
        ctx=context();ctx['looker_migration']={'schema_version':1,'topics':{'activity':row}}
        with ExitStack() as stack:
            for module in (contract,queries):
                stack.enter_context(patch.object(module,'_load',json.loads))
                stack.enter_context(patch.object(module,'yaml',SimpleNamespace(YAMLError=ValueError,safe_dump=json.dumps)))
                stack.enter_context(patch.object(module,'sqlglot',object()))
            def checked():
                return contract.check_model({k:json.dumps(v) for k,v in docs.items()},ctx)
            result=checked()
            self.assertEqual(result['status'],'passed',result['findings'])
            docs['events.view']['measures']['count']['format'] = 'usd_2'
            self.assertIn('migration.target_capability_unverified',{f['code'] for f in checked()['findings']})
            caps = {k:ctx[k] for k in ('warehouse','environment','catalogue_sha256')}
            caps.update(destination_sha256='d'*64, version='tested release',
                        features={'format.usd_2':{'supported':False,'evidence_sha256':'e'*64}})
            ctx['looker_migration']['capabilities'] = caps
            self.assertIn('migration.use_usdcurrency_2',{f['code'] for f in checked()['findings']})
            caps['features']['format.usd_2']['supported'] = True
            supported = checked()
            self.assertEqual(supported['status'],'passed',supported['findings'])
            self.assertFalse(supported['native_verified'])
            del ctx['looker_migration']['capabilities'], docs['events.view']['measures']['count']['format']
            topic['label']='Rewritten label'
            self.assertIn('migration.source_label_or_description_changed',{r['code'] for r in checked()['findings']})
            ctx['looker_migration']['topics']['unknown']=row
            self.assertIn('migration.source_topic_unresolved',{r['code'] for r in checked()['findings']})

    def test_guided_registration_replays_source_selection_and_binds_generated_files(self):
        import generate_omni_model
        _,src=exported(source_files())
        src['details']['grant_decisions']=[]
        source_hash=assurance.digest(src)
        scope={'orders':{src['id']:source_hash}}
        profile={'schema_version':1,'topics':{'orders':{'source':src,'source_sha256':source_hash,'grant_decisions':[]}}}
        state={'answers':{},'workflow':{'design':{'decisions':[]},'responses':[]}}
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            paths={s:s+'.json' for s in ['spec','context','model_version','placement_version']}
            values={'spec':{'source_platform':'looker','pins':{},'topics':{'orders':{}}},'context':{'looker_migration':profile},
                    'model_version':{'id':'model'},'placement_version':{'id':'placement'}}
            for k,path in paths.items():write_utf8(root/path, json.dumps(values[k]))
            evidence={'inputs':paths,'output_paths':{'orders.topic':'models/orders.topic.yaml'}}
            outputs={'models/orders.topic.yaml':hashlib.sha256(b'base_view: a').hexdigest()}
            def checked():
                return assurance.verify_guided_generation(state,scope,evidence,root,list(outputs),outputs)
            with patch.object(generate_omni_model,'generate_model',return_value={'check':{'status':'passed'},
                    'files':{'orders.topic':'base_view: a'}}) as generator:
                self.assertFalse(checked()['native_verified'])
                self.assertEqual(generator.call_args.kwargs['context']['looker_migration'],profile)
                generator.return_value={'check':{'status':'passed'},'manifest':{'disposition':'no_op'},
                        'files':{},'validation_files':{'orders.topic':'base_view: a'},'effective_files':{'orders.topic':'base_view: a'}}
                self.assertFalse(checked()['native_verified'])
                outputs['models/orders.topic.yaml']='0'*64
                with self.assertRaisesRegex(ValueError,'output_bytes_changed'):checked()
                values['context']['looker_migration']['topics']['orders']['source']['name']='altered'
                write_utf8(root/paths['context'], json.dumps(values['context']))
                with self.assertRaisesRegex(ValueError,'selected_source_scope_changed'):checked()
        with self.assertRaisesRegex(ValueError,'import_explore_scope'):
            assurance.verify_guided_generation(state,{'orders':{}},None,None,[],{})

    def test_source_bound_reverse_alias_and_backing_identity(self):
        _,src=exported(source_files())
        src['details'].update(access_filters=[],grant_decisions=[],source_text={},sql_always_where='')
        src['details'].pop('label',None)
        row={'source':src,'source_sha256':assurance.digest(src),'access':[],'view_scope':['items','parent','parent_alias'],
             'spine_fields':[],'properties':[],'grant_decisions':[],'reverse_joins':[{'from':'items','shared':'parent','alias':'parent_alias'}]}
        shared={'parent':{'catalog':'demo','schema':'core','table_name':'PARENT'},'items':{}}
        global_rel=[{'join_from_view':'parent','join_to_view':'items'}]
        topic={'views':{'parent_alias':{'extends':['parent']}},'relationships':[{'join_from_view':'items','join_to_view':'parent_alias'}]}
        def errors():
            out=[]
            assurance.check({'schema_version':1,'topics':{'x':row}},{'x':topic},shared,global_rel,out.append)
            return out
        self.assertEqual(errors(),[])
        topic['views']['parent_alias']['table_name']='other'
        self.assertIn('migration.alias_backing_changed',errors())
        topic['relationships'][0]['join_to_view']='parent'
        self.assertIn('migration.reverse_join_needs_extends_alias',errors())


class WindowsInputTests(unittest.TestCase):
    def test_private_dictionary_projection_and_scanner_routes(self):
        from contextlib import redirect_stdout
        import io
        from types import SimpleNamespace
        from test_prepare_agent_input import PrepareAgentInputTests
        from test_data_dictionary_v2 import canonical
        from test_metadata_contract import dictionary
        from migrate_data_dictionary import migrate_file
        import privacy_contract
        import prepare_agent_input
        import sensitive_data
        case=PrepareAgentInputTests()
        case.setUp();self.addCleanup(case.doCleanups)
        with patch.object(workflow_files,'windows',WindowsRoutingDouble()) as fs:
            out=case.root/'staged'
            receipt=prepare_agent_input.prepare(case.source,case.request,out)
            self.assertEqual((out/'orders.sql').read_bytes(),case.content)
            self.assertTrue(receipt['files'])
            with patch.object(sensitive_data,'os',SimpleNamespace(name='nt')):
                self.assertEqual(sensitive_data.scan_file(out/'orders.sql')['status'],'clear')
            src=case.root/'legacy.json';write_utf8(src, json.dumps(canonical()))
            result=migrate_file(src,case.root/'dict.json')
            self.assertEqual(result['migration']['source_file_sha256'],hashlib.sha256(src.read_bytes()).hexdigest())
            src=case.root/'classified.json';write_utf8(src, json.dumps(dictionary(False)))
            path=case.root/'private.json'
            with redirect_stdout(io.StringIO()):
                self.assertEqual(privacy_contract.main(['migrate-dictionary','--input',str(src),'--output',str(path)]),0)
                self.assertEqual(privacy_contract.main(['migrate-dictionary','--input',str(src),'--output',str(path)]),1)
            self.assertTrue({case.source/'orders.sql',out/'orders.sql',case.root/'legacy.json',src}<=set(fs.reads))
