"""Offline routing, worker reservations, pinned frontend context and tracker handoff."""
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/data-model-accelerator/scripts'
sys.path.insert(0, str(SCRIPTS))
import frontend_continuation as frontend
import guided_migration_workbook as workbook
import guided_workflow as guided
import migration_register
import migration_routing as routing
import run_control


class Routing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source = self.root / 'input'
        self.source.mkdir()
        self.run_dir = self.root / 'run'
        (self.source / 'query.sql').write_text('select 1 as id')
        self.route = dict(schema_version=1, coordinator='oaa', coordinator_id='eng-9',
                          decision_sha256='d'*64, source_platform='sigma', source_revision='revision-4',
                          assets=[dict(asset_type='dashboard', asset_id='007')], method='accelerator',
                          destination='dashboard', treatment='preserve', target_origin='https://example.invalid',
                          model_id='demo', gap_ids=['orders.missing_total'], confirmed_wave_sha256=None,
                          allow_model_changes=True, allow_warehouse_changes=False, authorizes_target_write=False)
        self.request = dict(schema_version=2, task_mode='migration', target_surfaces=['dashboard'],
                            request_reference='owner-choice-2', domain_id=None, choice='prepare_handoff',
                            topic_names=['orders'], dashboard_ids=['007'], app_ids=[],
                            destination=dict(base_url=self.route['target_origin'], model_id='demo', branch_id=None))
        self.task = dict(schema_version=1, work_id='lookup', attempt_id='lookup-1', role='source_specialist',
                         scope_ids=['orders'], source_paths=['query.sql'])

    def start(self, **changes):
        return guided.start_engagement(self.source, self.run_dir, migration_route=dict(self.route, **changes))

    def cli(self, *args):
        result = subprocess.run([sys.executable, '-I', '-S', '-B', str(SCRIPTS / 'guided_workflow.py'), *map(str, args)],
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_scoped_interview_reaches_the_same_coordinator(self):
        goal = dict(id='preserve', status='confirmed', value='Keep filter behavior', ref='turn-2')
        shared = guided.interview.handoff(dict(id=self.route['coordinator_id'], interview_log=[goal]))
        self.start(interview=shared)
        current = self.cli('interview', '--run', self.run_dir)
        self.assertEqual(current['coordinator'], 'oaa')
        self.assertIn('Keep filter behavior', json.dumps(current))
        self.assertFalse(current['authorizes_write'])
        saved = guided.load_engagement(self.run_dir)
        self.assertIn('priority_domain', saved['readiness']['missing_answers'])
        self.assertIn('OAA interview', current['questions'][0])
        self.assertNotIn('report, or decision should we handle first', json.dumps(current))
        self.assertEqual(len([a for a in saved['next_actions'] if a['id'].startswith('answer_')]), 1)
        with self.assertRaisesRegex(ValueError, 'original coordinator'):
            guided.interview_status(self.run_dir, dict(revision=current['revision'],
                items=[dict(goal, value='Remove filters', ref='turn-3')]))
        shared['items'][0]['value'] = 'Replace filters'
        with self.assertRaises(ValueError):
            routing.assess(dict(self.route, interview=shared))

    def test_check_before_intake_no_directory_for_reuse_unknown_or_missing_scope(self):
        route_path, checks = self.root / 'route.json', self.root / 'checks.json'
        self.route.update(gap_ids=[])
        route_path.write_text(json.dumps(self.route))
        hashes = {k: frontend.digest(k) for k in routing.COMPARISONS}
        comparison = dict(decision_sha256=self.route['decision_sha256'], source=hashes, target=hashes.copy())
        checks.write_text(json.dumps(comparison))
        result = self.cli('assess-migration', '--document', route_path, '--comparison', checks)
        self.assertEqual(result['status'], 'reuse_existing')
        self.assertIn('Reuse', result['next_step'])
        for alt in (dict(source_platform='looker'), dict(treatment='redesign'), dict(method='importer')):
            self.assertNotIn('next_step', routing.assess(dict(self.route, **alt)))
        self.assertFalse(result['live_verification'] or result['model_intake'])
        self.assertEqual(routing.assess(self.route)['status'], 'return_to_coordinator')
        for name in hashes:
            comparison['target'] = {**hashes, name: 'c'*64}
            self.assertEqual(routing.assess(self.route, comparison)['status'], 'confirm_mismatch')
            del comparison['target'][name]
            self.assertEqual(routing.assess(self.route, comparison)['status'], 'incomplete_evidence')
        for method in ('accelerator', 'importer'):
            with self.assertRaisesRegex(ValueError, 'No scoped DMA'):
                self.start(method=method)
        with self.assertRaisesRegex(ValueError, 'No scoped DMA'):
            self.start(allow_model_changes=False, gap_ids=['gap'])
        self.assertFalse(self.run_dir.exists())

    def test_bad_requests_and_non_migration_are_rejected_before_intake(self):
        for changes in [dict(authorizes_target_write=True), dict(source_revision=''), dict(coordinator='auto'),
                        dict(method='mcp'), dict(gap_ids=['a', 'a']), dict(decision_sha256='missing'),
                        dict(target_origin='https://u:password@example.invalid'), dict(allow_model_changes=1),
                        dict(assets=self.route['assets']*2), dict(schema_version=True), dict(raw_response={})]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.start(**changes)
        with self.assertRaisesRegex(ValueError, 'engagement_type'):
            guided.start_engagement(self.source, self.run_dir, {'engagement_type': 'new_model'}, migration_route=self.route)
        self.assertFalse(self.run_dir.exists())

    def test_reviewed_gap_retains_the_coordinator_and_requires_permission(self):
        route = {**self.route, 'gap_ids': ['joins'], 'allow_model_changes': False,
                 'assets': [{'asset_type': 'workbook', 'asset_id': '007'}]}
        observed = {k: frontend.digest(k) for k in routing.COMPARISONS}
        comparison = dict(decision_sha256=route['decision_sha256'], source=observed, target=observed.copy())
        self.assertEqual(routing.assess(route, comparison)['status'], 'reconcile_gap')
        comparison['target']['joins'] = 'a'*64
        result = routing.assess(route, comparison)
        self.assertEqual(result['status'], 'model_changes_restricted')
        self.assertIn('fanout', result['evidence_to_check']['joins'])
        self.assertFalse(result['model_intake'])
        route['allow_model_changes'] = True
        self.assertTrue(routing.assess(route, comparison)['model_intake'])
        comparison['target']['filters'] = 'b'*64
        self.assertEqual(routing.assess(route, comparison)['status'], 'reconcile_gap')
        comparison['decision_sha256'] = 'e'*64
        with self.assertRaisesRegex(ValueError, 'current migration decision'):
            routing.assess(route, comparison)

    def test_destination_evidence_requires_original_origin_and_model(self):
        from test_omni_destination import captured, reseal
        self.start()
        path = self.root / 'destination.json'
        for model, origin in [('shared', self.route['target_origin']), ('demo', 'https://other.invalid'),
                              ('demo', self.route['target_origin'])]:
            packet = captured()
            for layer in (packet, packet['authored'], packet['effective']):
                layer['target'] = dict(layer['target'], model_id=model, instance_url=origin)
            path.write_text(json.dumps(reseal(packet)))
            if model != self.route['model_id'] or origin != self.route['target_origin']:
                with self.assertRaisesRegex(ValueError, 'exact Omni model'):
                    guided.record_evidence(self.run_dir, path, 'omni_destination_inventory')
            else:
                guided.record_evidence(self.run_dir, path, 'omni_destination_inventory')
        current = guided.load_engagement(self.run_dir)['evidence']
        self.assertEqual(sum(row['kind'] == 'omni_destination_inventory' for row in current), 1)

    def test_cli_retries_retain_coordinator_restrictions_and_source(self):
        route = self.root / 'route.json'
        route.write_text(json.dumps(self.route), encoding='utf-8-sig')
        state = self.cli('start', '--run', self.run_dir, '--repo', self.source, '--migration-route', route,
                         '--no-render', '--json')
        self.assertEqual(state['answers']['modeling_scope'], 'omni_native_only')
        self.assertEqual(state['answers']['migration_scope'], 'model_semantic')
        self.assertEqual(self.start()['engagement_id'], state['engagement_id'])
        self.assertEqual(guided.resume_engagement(self.run_dir)['migration_route'], self.route)
        with self.assertRaisesRegex(ValueError, 'differ'):
            guided.start_engagement(self.source, self.run_dir, readiness_options={'new_option': True},
                                    migration_route=self.route)
        for changes in (dict(coordinator='dma'), dict(method='importer'), dict(source_revision='new'),
                        dict(model_id='elsewhere'), dict(destination='app')):
            with self.assertRaisesRegex(ValueError, 'differ'):
                self.start(**changes)
        for answer in [dict(engagement_type='new_model'), dict(modeling_scope='warehouse_and_semantic'),
                       dict(migration_scope='full_dashboard')]:
            with self.assertRaisesRegex(ValueError, 'conflicts'):
                guided.update_answers(self.run_dir, answer)
        (self.source / 'query.sql').write_text('select 2 as id')
        changed = guided.resume_engagement(self.run_dir)
        self.assertIn('Source changed', changed['next_actions'][0]['action'])
        with self.assertRaisesRegex(ValueError, 'Source changed'):
            frontend.choose(changed, self.request)

    def test_worker_cannot_expand_assets_or_warehouse_or_change_owner(self):
        state = self.start()
        with self.assertRaisesRegex(ValueError, 'Warehouse work'):
            guided.stage_action(self.run_dir, 'stage', stage='implementation', entities=['orders'])
        with self.assertRaisesRegex(ValueError, 'Warehouse implementation'):
            guided.stage_action(self.run_dir, 'plan-tasks', document={'tasks': [{'stage': 'implementation'}]})
        for changes in (dict(role='warehouse_architect'), dict(migration_assets=[dict(asset_type='look', asset_id='007')])):
            with self.assertRaises(ValueError):
                run_control.claim_work(state, {**self.task, **changes})
        claim = run_control.claim_work(state, self.task)
        self.assertEqual(claim['migration_route'], self.route)
        self.assertEqual(run_control.claim_work(state, self.task)['action'], 'already_active')
        request = {k: claim[k] for k in ('attempt_id', 'fingerprint')}
        result = run_control.prepare_dispatch(state, request)
        self.assertEqual(result['migration_route'], self.route)
        self.assertFalse(result['agents_dispatched'])
        state['migration_route']['decision_sha256'] = 'f'*64
        with self.assertRaisesRegex(ValueError, 'changed'):
            run_control.prepare_dispatch(state, request)

    def test_frontend_context_is_bound_and_cannot_retarget_or_relaunch(self):
        state = self.start()
        for changes in (dict(task_mode='net-new'), dict(choice='continue_now'), dict(target_surfaces=['app']),
                        dict(dashboard_ids=['008']), dict(destination={**self.request['destination'], 'model_id':'other'})):
            with self.assertRaises(ValueError):
                frontend.choose(state, {**self.request, **changes})
        identity = frontend.choose(state, self.request)
        self.assertEqual(frontend.choose(state, self.request), identity)
        self.assertEqual(frontend.item(state, identity)['mode'], 'independent')
        folder = self.root / 'handoff'
        frontend.prepare(state, identity, self.source, folder, 'owner-review')
        packet = json.loads((folder / 'continuation.json').read_bytes())
        context = json.loads((folder / 'inputs/domain-context.json').read_bytes())
        self.assertEqual(context['migration_route'], self.route)
        self.assertEqual(packet['scope_sha256'], frontend.digest(context))
        self.assertEqual(packet['scope_sha256'], frontend.digest(frontend.scoped_context(state, None)))
        self.assertFalse(packet['authorizes_target_write'])
        self.assertIn('existing OAA project', (folder / 'CONTINUE.txt').read_text())
        state['migration_route']['decision_sha256'] = 'f'*64
        with self.assertRaisesRegex(ValueError, 'stale'):
            frontend.item(state, identity)

    def test_ambiguous_typed_ids_do_not_collapse_on_handoff(self):
        state = self.start(assets=self.route['assets'] + [dict(asset_type='look', asset_id='007')])
        for request in (self.request, dict(self.request, app_ids=['007'])):
            with self.assertRaisesRegex(ValueError, 'typed migration'):
                frontend.choose(state, request)

    def test_dma_ownership_and_legacy_isolation(self):
        route = {**self.route, 'coordinator':'dma', 'gap_ids':[]}
        state = guided.start_engagement(self.source, self.run_dir, dict(migration_scope='full_dashboard'), migration_route=route)
        self.assertEqual(state['engagement_id'], route['coordinator_id'])
        identity = frontend.choose(state, {**self.request, 'choice':'continue_now'})
        self.assertEqual(frontend.item(state, identity)['mode'], 'integrated')
        for kind in ('migration', 'new_model'):
            saved = guided.start_engagement(self.source, self.root / kind, dict(engagement_type=kind))
            self.assertNotIn('migration_route', frontend.scoped_context(saved, None))
            self.assertNotIn('migration_route_sha256', saved['inputs']['target'])
            self.assertNotIn('migration_route', guided.resume_engagement(self.root / kind))

    def test_receipt_bytes_survive_adopt_and_typed_scope_is_rechecked(self):
        inventory = dict(platform='Sigma', instance='source-1', scope='workspace', coverage='partial',
                         captured_at='2026-01-01T00:00:00Z', assets=[
                             dict(asset_type='dashboard', asset_id='007', title='Orders'),
                             dict(asset_type='report', asset_id='007', title='Legacy')])
        path = self.root / 'inventory.json'
        path.write_text(json.dumps(inventory))
        tracker = self.root / 'tracker.csv'
        tracker.write_text('Source ID,Asset type,Priority tier,Priority order,Scope decision,Business owner,Date migrated\n'
                           '007,dashboard,Tier 1,2,migrate,Analyst,\n007,report,Tier 1,1,hold,Analyst,\n')
        config = dict(instance='source-1')
        mapping = self.root / 'mapping.json'
        mapping.write_text(json.dumps(config))
        preview = migration_register.preview(inventory, tracker, config)
        wave = migration_register.confirm(inventory, tracker, config, preview['preview_sha256'], 'user-choice')
        receipt = self.root / 'oaa.json'
        receipt.write_bytes((json.dumps(wave, indent=2)+'\n').encode())
        self.route.update(confirmed_wave_sha256=hashlib.sha256(receipt.read_bytes()).hexdigest())
        source = dict(inventory=path, source_evidence='approved_retained_inventory', source_ref='listing')
        state = guided.start_engagement(self.source, self.run_dir, migration_route=self.route, workbook_source=source)
        resumed = guided.start_engagement(self.source, self.run_dir, migration_route=self.route, workbook_source=source)
        self.assertEqual(state['engagement_id'], resumed['engagement_id'])
        with self.assertRaisesRegex(ValueError, 'Tracker inputs differ'):
            guided.start_engagement(self.source, self.run_dir, migration_route=self.route,
                                    workbook_source=dict(source, source_ref='other'))
        with self.assertRaisesRegex(ValueError, 'Adopt'):
            frontend.choose(state, self.request)
        with self.assertRaisesRegex(ValueError, 'Keep the OAA'):
            workbook.apply(self.run_dir, 'create')
        workbook.apply(self.run_dir, 'use_existing', tracker=tracker, config=mapping)
        other = self.root / 'reformatted.json'
        other.write_text(json.dumps(wave))
        with self.assertRaisesRegex(ValueError, 'wave pin changed'):
            workbook.apply(self.run_dir, 'adopt', receipt=other)
        confirmed = workbook.apply(self.run_dir, 'adopt', receipt=receipt)
        self.assertEqual(routing.current(confirmed), self.route)
        self.assertEqual(routing.current(guided.resume_engagement(self.run_dir)), self.route)
        self.assertEqual(run_control.claim_work(confirmed, self.task)['migration_first_batch']['asset_count'], 1)
        stale = copy.deepcopy(confirmed)
        stale['migration_route']['assets'][0]['asset_type'] = 'report'
        with self.assertRaisesRegex(ValueError, 'first batch'):
            routing.current(stale)
        tracker.write_text(tracker.read_text().replace('Tier 1,2','Tier 1,1'))
        with self.assertRaisesRegex(ValueError, 'First batch changed'):
            frontend.choose(confirmed, self.request)


if __name__ == '__main__':
    unittest.main()
