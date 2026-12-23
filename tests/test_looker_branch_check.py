"""Synthetic signed-in chat, registered Looker captures and offline Omni responses."""
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_looker_wave_host as H
import test_looker_wave_index as I
from accelerator_start import branch_check_step
from looker_branch_check import GuidedBranchCheck, capture_roster
from omni_wave_receipt import digest

ENTRY = {'intent':'resume', 'next_action':'check_saved_branch'}


class Vault:
    """Synthetic host only. No project or CLI parameter supplies these methods."""
    def __init__(self, plan, inputs):
        self.plan, self.inputs = plan, inputs
        self.recorded, self.reviews = {}, []
        self.approve = True
        self.operator = I.Manifest(plan)
        self.rules = dict(limits=dict(seconds=120, plans=24, rows=6, metadata=300),
                          cases={k:'ungoverned' for k in inputs['requests']},
                          new_names={'base.new':'ungoverned'}, access={})
        self.roster = dict(target=deepcopy(plan['target']), folder_id='folder', inputs_sha256=digest(inputs), mapping={}, populations={},
                           baseline_sha256=digest(plan['baseline']))
        for doc in self.operator.docs:
            copy = {k:v for k,v in doc.items() if k != 'version_sha256'}
            evidence = dict(copy, target=plan['target'], workbook_names=[],
                            bindings=self.operator.bindings[doc['dashboard_id']])
            self.record('document', digest(evidence), evidence)
            self.roster['mapping'][doc['document_id']] = dict(copy, version_sha256=digest(evidence))
        for cid,item in inputs['requests'].items():
            binding = dict(target=plan['target'], **{k:item[k] for k in ('case_sha256','scope_sha256','principal_ref')})
            self.roster['populations'][cid] = dict(binding_sha256=digest(binding), user_id=None,
                                                   evidence_sha256=digest(['user', cid]))
        now = int(time.time())
        route = dict(schema_version=1, coordinator='oaa', coordinator_id='project', method='accelerator',
                     source_platform='looker', source_revision='r1', destination='dashboard', treatment='preserve',
                     decision_sha256=digest('chosen'), model_id=plan['target']['model_id'],
                     target_origin=plan['target']['instance_url'], gap_ids=[], confirmed_wave_sha256=None,
                     assets=[dict(asset_type='dashboard',asset_id=k) for k in plan['portfolio']['dashboard_ids']],
                     allow_model_changes=False, allow_warehouse_changes=False, authorizes_target_write=False)
        self.project = dict(mode='simulation', engagement_id='project', target=plan['target'], confirmed=True,
                            wave_id=plan['wave_id'], api_profile='scoped', credential_revision='v1', lead_ref='lead',
                            intent='migration', migration_route=route, prepare_only=False, omni_route='api', principal_id='operator',
                            connection_id='conn', environment_connection_id='test-environment',
                            baseline_sha256=digest(plan['baseline']), issued_at=now-5, expires_at=now+3600)
        self.publish()

    def publish(self):
        for k,obj in [('roster',self.roster), ('policy',self.rules)]:
            self.project[k+'_sha256'] = digest(obj)
            self.record(k, digest(obj), obj)
        self.recorded['project','active'] = self.project

    def record(self, kind, key, data):
        self.recorded[kind,key] = deepcopy(data)

    def read(self, kind, key):
        return deepcopy(self.recorded.get((kind,key)))

    def review(self, scope):
        self.reviews.append(scope['permission'])
        if self.approve:
            self.record('approval', digest(scope), dict(scope_sha256=digest(scope), decision='approved',
                        reviewer_ref='lead', reference='lead-evidence', issued_at=self.project['issued_at'],
                        expires_at=self.project['expires_at']))

    def register(self, **scope):
        return deepcopy(dict(inputs=self.inputs, portfolio=self.inputs['portfolio'],
                        looker_regression=self.plan['looker_regression']))

    def send(self, request, timeout):
        path = urlsplit(request.full_url).path
        assert request.get_method() == ('POST' if path.endswith('/run') else 'GET')
        assert not request.has_header('Authorization')
        if path != '/api/v1/documents':
            return self.operator.transport(request, timeout)
        docs = self.operator.docs
        page = dict(pageInfo=dict(hasNextPage=False, totalRecords=len(docs)),
                    records=[dict(identifier=d['document_id'], connectionId='conn',folder=dict(id='folder'),
                                  deleted=False, hasDashboard=True, updatedAt=d['updatedAt']) for d in docs])
        return 200, 'application/json', json.dumps(page).encode()


class Guided(unittest.TestCase):
    def session(self, edit=None, setup=None):
        self.v = Vault(*(setup or H.setup(edit or {'label':'Display only'})))
        self.session_host = GuidedBranchCheck(self.v, self.v.register, transport=self.v.send)
        self.op = self.v.operator
        return self.step()

    def step(self, action='check'):
        result = branch_check_step(ENTRY, self.session_host, action)
        self.assertFalse(result['authorizes_write'] or result['release_approved'])
        for text in ('SELECT ', 'instance_url', 'user_id', 'subject-b', 'lead-evidence', 'Bearer ', 'scoped'):
            self.assertNotIn(text, json.dumps(result))
        return result

    def test_label_no_documents_or_queries_approval_reuse_and_revocation(self):
        self.assertEqual(self.session()['next_action'], 'review_metadata')
        self.assertFalse(self.v.reviews or self.op.queries)
        for action in ('review','check'):
            result = self.step(action)
            self.assertEqual(result['next_action'], 'comparison_complete', result)
            self.assertEqual(result['counts']['manifest_pages'], 2)
            for key in ('documents','plans','data_queries','candidates'):
                self.assertEqual(result['counts'][key], 0)
        self.assertEqual(self.v.reviews, ['metadata'])
        pointers = [v for (kind,_),v in self.v.recorded.items() if kind == 'decision']
        self.assertEqual(len(pointers), 1)
        self.assertEqual(set(pointers[0]), {'engagement_id','permission','scope_sha256','reference','expires_at'})
        self.v.recorded.pop(('approval', pointers[0]['scope_sha256']))
        self.assertEqual(self.step()['next_action'], 'review_metadata')
        self.assertFalse(self.op.queries)
        self.v.project['credential_revision'] = 'changed'
        self.assertEqual(self.step()['next_action'], 'review_metadata')
        self.v.approve = False
        self.assertEqual(self.step('review')['next_action'], 'review_pending')

    def test_addition_only_plans_and_sample_counterexample_never_runs(self):
        p, inputs = H.setup({})
        p['changes'] = p['resolved_changes'] = {'base.view':'{"dimensions":{"id":{},"new":{"hidden":true}}}'}
        self.session(setup=(p,inputs))
        self.assertEqual(self.step('review')['next_action'], 'review_plans')
        self.assertFalse(self.op.queries)
        result = self.step('review')
        self.assertEqual(result['next_action'], 'comparison_complete', result)
        self.assertEqual(result['counts']['candidates'], 0)
        self.assertEqual(result['counts']['samples'], 1)
        self.assertEqual(result['verdicts']['same_sql'], 1)
        self.op.branch_sql = 'SELECT id+1 FROM base'
        self.assertEqual(self.step()['next_action'],'review_pending')
        self.assertTrue(all(q.get('planOnly') for _,q in self.op.queries))

    def test_bounded_sql_change_rerun_main_and_branch_changes_require_new_data_grant(self):
        self.session({'sql':'id + 0'})
        self.op.branch_sql = 'SELECT id+0 FROM base'
        self.assertEqual(self.step('review')['next_action'], 'review_plans')
        self.assertEqual(self.step('review')['next_action'], 'review_rows')
        self.assertTrue(all(q.get('planOnly') for _,q in self.op.queries))
        result = self.step('review')
        self.assertEqual(result['next_action'], 'comparison_complete', result)
        self.assertEqual(result['counts']['data_queries'], 3)
        self.assertEqual(result['counts']['documents'], 0)
        self.assertEqual(result['counts']['candidates'], 1)
        self.assertEqual(result['verdicts']['sql_changed_same_rows'], 1)
        self.assertEqual([q.get('branchId') for _,q in self.op.queries[-3:]], [None,'dev',None])
        self.op.plan['changes'] = {'base.view':'{"dimensions":{"id":{"sql":"id+1"}}}'}
        self.op.branch_sql = 'SELECT id+1 FROM base'
        self.op.branch_value = 12
        self.assertEqual(self.step()['next_action'], 'review_rows')
        changed = self.step('review')
        self.assertEqual(changed['verdicts']['DIFFERS'], 1)
        self.assertEqual(changed['next_action'], 'review_pending')
        self.assertEqual(self.v.reviews, ['metadata','plans','rows','rows'])

    def test_incomplete_data_budget_cannot_start_a_partial_comparison(self):
        self.session({'sql':'id + 0'})
        self.op.branch_sql = 'SELECT id+0 FROM base'
        self.v.rules['limits']['rows'] = 2
        self.v.publish()
        self.assertEqual(self.step()['next_action'], 'review_metadata')
        self.assertEqual(self.step('review')['next_action'], 'review_plans')
        self.assertEqual(self.step('review')['next_action'], 'review_pending')
        self.assertTrue(self.op.queries)
        self.assertTrue(all(q.get('planOnly') for _,q in self.op.queries))
        self.assertEqual(self.v.reviews, ['metadata','plans'])

    def test_snapshot_time_is_charged_to_the_same_dispatch_budget(self):
        self.session()
        seen = []
        set_deadline = H.LookerWaveHost.set_wave_deadline
        def check(host, deadline):
            original = host.client.wave_deadline
            set_deadline(host, deadline + 10)
            seen.append((original, host.client.wave_deadline))
        with patch.object(H.LookerWaveHost, 'set_wave_deadline', check):
            self.assertEqual(self.step('review')['next_action'], 'comparison_complete')
        self.assertEqual(len(seen), 1)
        self.assertIsNotNone(seen[0][0])
        self.assertEqual(seen[0][0], seen[0][1])

    def test_mismatch_is_not_attributed_if_the_branch_changed_during_comparison(self):
        self.session({'sql':'id + 1'})
        self.op.branch_sql = 'SELECT id+1 FROM base'
        self.op.branch_value = 12
        self.assertEqual(self.step('review')['next_action'], 'review_plans')
        self.assertEqual(self.step('review')['next_action'], 'review_rows')
        def move(request, timeout):
            result = self.v.send(request, timeout)
            if sum(not q.get('planOnly') for _,q in self.op.queries) == 3:
                self.op.plan['changes'] = {'base.view':'{"dimensions":{"id":{"sql":"id+2"}}}'}
            return result
        self.session_host.transport = move
        held = self.step('review')
        self.assertEqual(held['next_action'], 'review_pending')
        self.assertNotIn('verdicts', held)

    def test_expiry_missing_scope_wrong_route_and_account_change_block_before_dispatch(self):
        self.session()
        for field,value in [('source_platform','sigma'), ('destination','app'), ('method','importer')]:
            with patch.dict(self.v.project['migration_route'], {field:value}):
                self.assertEqual(self.step()['next_action'], 'resume_existing')
        for field,value in [('omni_route','offline'), ('prepare_only',True)]:
            with patch.dict(self.v.project, {field:value}):
                self.assertEqual(self.step()['next_action'], 'review_pending')
        for field,value in [('intent','net-new'), ('intent','refactor'), ('confirmed',False)]:
            with patch.dict(self.v.project, {field:value}):
                self.assertEqual(self.step()['next_action'], 'resume_existing')
        self.assertEqual(self.step()['next_action'], 'review_metadata')
        self.v.project['connection_id'] = 'wrong'
        self.assertEqual(self.step('review')['next_action'], 'review_pending')
        self.assertFalse(self.v.reviews)
        self.v.project['expires_at'] = 1
        expired = self.step()
        self.assertEqual(expired['next_action'], 'review_pending')
        self.assertEqual(expired['reason'], 'session_expired')
        self.assertIn('Use an approved connection', expired['choices'])
        self.assertFalse(expired['authorizes_read'] or self.v.reviews)
        self.assertIsNone(self.session_host._pending)
        self.assertFalse(self.op.queries)

    def test_missing_policy_binding_stale_document_and_missing_prior_hold(self):
        self.session({'sql':'id+0'})
        self.v.rules['cases'].clear()
        self.v.publish()
        self.step()
        self.assertEqual(self.step('review')['next_action'], 'review_pending')
        self.v.rules['cases']['one'] = 'ungoverned'
        self.v.publish()
        self.op.docs[0]['updatedAt'] = '2026-01-04T00:00:00Z'
        self.step()
        self.assertEqual(self.step('review')['next_action'], 'review_pending')
        self.assertFalse(self.op.queries)
        self.v.inputs['prior'].clear()
        self.assertEqual(self.step()['next_action'], 'review_pending')

    def test_chat_profile_private_setup_never_connects_or_substitutes_an_ambient_key(self):
        self.session()
        self.v.project.update(mode='qualified_host', environment='local')
        self.v.inputs['mode'] = 'qualified_host'
        self.v.roster['inputs_sha256'] = digest(self.v.inputs)
        self.v.publish()
        self.session_host.transport = None
        with tempfile.TemporaryDirectory() as tmp:
            import api_setup
            parent = Path(tmp).resolve() / 'secure'
            if os.name == 'nt':
                api_setup._win().mkdir_private(parent)
            else:
                parent.mkdir(mode=0o700)
            home = parent / 'profiles'
            env = {k:os.environ[k] for k in ('SYSTEMROOT','WINDIR') if k in os.environ}
            ambient_marker = 'synthetic-ambient-' + Path(tmp).name
            saved_marker = 'synthetic-saved-' + Path(tmp).name
            env.update(HOME=str(parent), LOCALAPPDATA=str(parent))
            field_name, = api_setup.KEYS['omni']
            self.assertEqual(field_name, 'OMNI_API_TOKEN')
            env[field_name] = ambient_marker
            with patch.dict(os.environ, env, clear=True), patch('api_setup._directory',return_value=home), \
                    patch('api_setup._open_editor') as editor, patch('looker_branch_check.LookerWaveClient') as client:
                self.assertEqual(self.step('open_profile')['next_action'],'review_pending')
                editor.assert_not_called()
                self.assertEqual(self.step()['choices'], ['Open private file','Pause'])
                self.assertFalse(home.exists())
                opened = self.step('open_profile')
                self.assertIn('Saved',opened['choices'])
                editor.assert_called_once()
                file = editor.call_args.args[0]
                original = file.read_bytes()
                with patch('api_setup.setup_action', side_effect=AssertionError) as setup:
                    retry = self.step('not_visible')
                    self.assertIn('Reopen private file', retry['choices'])
                    setup.assert_not_called()
                    editor.assert_called_once()
                self.assertIn('Saved', self.step('open_profile')['choices'])
                self.assertEqual(editor.call_count, 2)
                wrong = self.step('different_file')
                self.assertNotIn('Reopen private file', wrong['choices'])
                self.assertEqual(self.step('open_profile')['next_action'], 'review_pending')
                self.assertEqual(editor.call_count, 2)
                self.step()
                self.step('open_profile')
                self.v.project['credential_revision'] = 'v2'
                self.v.publish()
                self.assertEqual(self.step('not_visible')['next_action'], 'review_pending')
                self.assertEqual(self.step('open_profile')['next_action'], 'review_pending')
                self.assertEqual(editor.call_count, 3)
                self.assertEqual(file.read_bytes(), original)
                self.assertFalse(self.v.reviews or self.op.queries)
                self.step()
                self.assertIn('Saved', self.step('open_profile')['choices'])
                field = (field_name + '=').encode('ascii')
                saved = original.replace(field, field + saved_marker.encode('utf-8'))
                self.assertNotIn(ambient_marker.encode('utf-8'), saved)
                file.write_bytes(saved)
                result = self.step('saved')
                self.assertEqual(result['next_action'],'review_metadata')
                self.assertNotIn('synthetic-', json.dumps(result))
                client.assert_not_called()

    def test_capture_roster_held_on_gaps_and_freshness_change(self):
        self.session()
        docs = [self.v.read('document',i['version_sha256']) for i in self.v.roster['mapping'].values()]
        def capture(items):
            return capture_roster(self.v, self.v.register(), self.v.plan['baseline'], 'folder',
                                  items, self.v.roster['populations'])
        with self.assertRaises(ValueError):
            capture(docs[:-1])
        with self.assertRaises(ValueError):
            capture([docs[0],docs[0]])
        self.v.project['roster_sha256'] = capture(docs)
        self.assertEqual(self.step()['next_action'], 'review_metadata')
        self.assertEqual(self.step('review')['next_action'], 'comparison_complete')
        self.op.docs[0]['updatedAt'] = '2026-01-02T00:00:00Z'
        self.assertEqual(self.step()['next_action'],'review_pending')
        self.assertFalse(self.op.queries)

    def test_dispatch_and_evidence_failure_hold_safely(self):
        self.session()
        original = self.v.record
        for blocked in ('decision','dispatch','governance','comparison'):
            def fail(kind,key,detail):
                if kind == blocked:
                    raise RuntimeError('Bearer private')
                original(kind,key,detail)
            with patch.object(self.v,'record',side_effect=fail):
                self.assertEqual(self.step('review' if blocked == 'decision' else 'check')['next_action'],
                                 'review_pending')
        self.assertFalse(self.op.queries)

    def test_access_change_uses_independent_case_and_topic_evidence(self):
        self.session(setup=H.setup({'access_filters':[{'field':'base.id'}]},topic=True))
        self.v.rules.update(cases={'one':'rule-1'}, access={'sales':'scope-1'})
        self.v.publish()
        self.step()
        self.assertEqual(self.step('review')['next_action'], 'review_pending')
        context = next(k for kind,k in self.v.recorded if kind == 'context')
        self.v.record('probe',digest([context,'cases','one','rule-1']),H.predicate('one'))
        key = digest([context,'access','sales','scope-1'])
        self.v.record('probe',key,dict(kind='restricted_plan', context_sha256=context, topic='sales',
                      user_id=H.USER, control_id=H.CONTROL, case_id='one',
                      expected={side:dict(restricted=H.stamp(H.RESTRICTED),control=H.stamp(H.SQL))
                                for side in ('main','branch')}))
        self.assertEqual(self.step()['next_action'],'review_plans')
        passed = self.step('review')
        self.assertEqual(passed['next_action'],'comparison_complete',passed)
        self.assertEqual(passed['counts']['governance_plans'], 6)
        self.assertEqual(passed['access_checks'], {'restricted_plan':1})
        self.assertEqual(passed['counts']['data_queries'],0)
        self.op.user_filter = False
        self.assertEqual(self.step()['next_action'],'review_pending')
        self.assertTrue(all(q.get('planOnly') for _,q in self.op.queries))

    def test_no_credential_or_approval_from_chat_or_simulation(self):
        self.session()
        self.session_host.transport = None
        with patch('api_setup.setup_action') as setup:
            self.assertEqual(self.step()['next_action'], 'review_pending')
            setup.assert_not_called()
        with self.assertRaises(ValueError):
            self.step('approve')
        self.assertFalse(self.v.reviews)
        self.assertEqual(self.step('stop')['next_action'], 'paused')

    def test_manual_signoff_stays_distinct_and_requires_independent_predicate_checks(self):
        self.session(setup=H.setup({'access_filters':[{'field':'base.id'}]},topic=True))
        self.v.rules.update(cases={'one':'rule-1'}, access={'sales':'scope-1'})
        self.v.publish()
        self.step()
        self.assertEqual(self.step('review')['next_action'], 'review_pending')
        context = next(k for kind,k in self.v.recorded if kind == 'context')
        today = datetime.now(timezone.utc).date().isoformat()
        manual = dict(kind='manual', context_sha256=context, topic='sales', user_id=H.USER,
                      tester_ref='reviewer', result='pass', checked_on=today, expires_on=today,
                      evidence_sha256=digest('manual'), expected_scope_sha256=digest('population'),
                      observed_scope_sha256=digest('population'))
        self.v.record('probe',digest([context,'access','sales','scope-1']),manual)
        self.v.record('manual',digest(manual),digest(manual))
        self.assertEqual(self.step()['next_action'], 'review_pending')
        self.v.record('probe',digest([context,'cases','one','rule-1']),H.predicate('one'))
        self.assertEqual(self.step()['next_action'],'review_plans')
        result = self.step('review')
        self.assertEqual(result['next_action'], 'comparison_complete', result)
        self.assertEqual(result['access_checks'], {'manual':1})
        self.assertIn('Manual', result['message'])
        self.v.recorded.pop(('manual',digest(manual)))
        self.assertEqual(self.step()['next_action'], 'review_pending')


if __name__ == '__main__':
    unittest.main()
