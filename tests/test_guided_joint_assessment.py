"""Exercise the guided entrypoints without installing a peer skill or starting workers."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/data-model-accelerator/scripts'
sys.path.insert(0, str(SCRIPTS))
import guided_workflow as guided


class JointAssessment(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.repo = root / 'input'
        self.repo.mkdir()
        self.run_dir = root / 'saved'
        (self.repo / 'orders.sql').write_text('select 1 as id')

    def cli(self, command, *args):
        flags = [] if command == 'joint-assessment' else ['--no-render']
        result = subprocess.run([sys.executable, '-I', '-S', '-B', str(SCRIPTS / 'guided_workflow.py'),
                                 command, '--run', str(self.run_dir), *flags, *map(str, args)],
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def snapshot(self):
        return {str(p.relative_to(self.run_dir)): p.read_bytes()
                for p in self.run_dir.rglob('*') if p.is_file()}

    def test_migration_cli_shows_both_roles_without_changing_durable_json_or_delivering(self):
        summary = self.cli('start', '--repo', self.repo, '--set', 'engagement_type=migration',
                           '--set', 'migration_scope=model_only')
        self.assertIn('DMA coordinates', summary)
        self.assertIn('dispatches no agents', summary)
        self.assertIn('- DMA | ', summary)
        self.assertIn('- OAA | ', summary)
        before = self.snapshot()
        view = json.loads(self.cli('joint-assessment'))
        self.assertEqual(view['scope'], 'model_only')
        self.assertEqual(view['intent'], 'migration')
        self.assertEqual(view['observations']['trusted_output_references'], 0)
        self.assertIn('trusted_outputs', view['observations']['unresolved_inputs'])
        self.assertIn('No trusted output', view['actions']['oaa'])
        self.assertIn('downstream impact only', view['actions']['oaa'])
        self.assertTrue(view['review_only'])
        self.assertFalse(view['agents_dispatched'] or view['authorizes_write'])
        state = guided.load_engagement(self.run_dir)
        self.assertEqual(state, json.loads(self.cli('status', '--json')))
        self.assertEqual(before, self.snapshot())
        self.assertNotIn('joint_assessment', state)
        self.assertNotIn('frontend_continuations', state['workflow'])
        self.assertFalse(state.get('operations', {}).get('attempts'))

    def test_partial_tracker_scope_and_known_corrections(self):
        state = guided.start_engagement(self.repo, self.run_dir, {
            'engagement_type': 'migration', 'migration_scope': 'full_dashboard',
            'trusted_outputs': ['stated-baseline'], 'retained_behavior': ['totals'], 'corrected_behavior': []})
        state['migration_workbook'] = {'choice': 'use_existing', 'status': 'needs_preview'}
        state['workflow']['design'] = {'existing_models': [{'id': 'private-model'}], 'assets': []}
        view = guided.joint_assessment(state)
        self.assertEqual(view['observations']['saved_tracker_status'], 'needs_preview')
        self.assertEqual(view['observations']['unresolved_inputs'], [])
        self.assertIn('inventoried models', view['actions']['dma'])
        self.assertIn('confirmed Migrate rows', view['actions']['oaa'])
        self.assertNotIn('No trusted output', view['actions']['oaa'])
        self.assertNotIn('private-model', json.dumps(view))

    def test_refactor_after_intake_and_legacy_resume_never_enters_migration_routing(self):
        self.assertNotIn('Assessment guidance', self.cli('init', '--repo', self.repo))
        summary = self.cli('answer', '--set', 'engagement_type=refactor')
        self.assertIn('public fields', summary)
        state = guided.load_engagement(self.run_dir)
        state.pop('workflow')
        guided._save(self.run_dir, state, 'legacy_discovery_fixture')
        revision = self.run_dir / 'revisions' / ('%06d.json' % state['revision'])
        saved = revision.read_bytes()
        self.assertIn('- OAA | ', self.cli('resume'))
        resumed = guided.load_engagement(self.run_dir)
        self.assertEqual(resumed['engagement_id'], state['engagement_id'])
        self.assertEqual(revision.read_bytes(), saved)
        self.assertTrue({'workflow', 'migration_route', 'migration_workbook'}.isdisjoint(resumed))
        with patch.dict(sys.modules, {'migration_routing': None, 'guided_migration_workbook': None}):
            self.assertEqual(guided.joint_assessment(resumed)['intent'], 'refactor')

    def test_recorded_inputs_remain_private_and_deferred_work_stays_deferred(self):
        state = guided.start_engagement(self.repo, self.run_dir, {
            'engagement_type': 'refactor', 'trusted_outputs': ['private-output'],
            'semantic_target': 'omni', 'migration_scope': 'model_semantic'})
        import frontend_continuation as frontend
        frontend.choose(state, dict(schema_version=2, choice='not_now', domain_id=None,
                                    task_mode='enhancement', request_reference='defer', topic_names=[],
                                    target_surfaces=['app']))
        snapshot = frontend.scoped_context(state, None)
        state['workflow']['consumer_contracts'] = {'contracts': [
            {'consumer_ids': ['private-consumer']}, {'consumer_ids': ['private-consumer']}]}
        state['readiness']['platform']['coverage']['complete'] = False
        before = copy.deepcopy(state)
        view = guided.joint_assessment(state)
        self.assertEqual(view['observations']['recorded_consumers'], 1)
        self.assertEqual(view['observations']['frontend_choices'], ['not_now'])
        self.assertEqual(view['observations']['source_scan'], 'unresolved')
        self.assertIn('deferred', view['actions']['oaa'])
        self.assertNotIn('private-', json.dumps(view))
        self.assertEqual(state, before)
        self.assertEqual(frontend.scoped_context(state, None), snapshot)

    def test_oaa_owned_gap_preserves_restrictions_and_holds_on_source_drift(self):
        route = dict(schema_version=1, coordinator='oaa', coordinator_id='oaa-project', method='accelerator',
                     decision_sha256='a'*64, source_platform='sigma', source_revision='s1',
                     assets=[dict(asset_type='workbook', asset_id='1')], destination='workbook',
                     treatment='preserve', model_id='model', target_origin='https://example.invalid',
                     gap_ids=['joins'], confirmed_wave_sha256=None, allow_model_changes=True,
                     allow_warehouse_changes=False, authorizes_target_write=False)
        state = guided.start_engagement(self.repo, self.run_dir, migration_route=route)
        self.assertIn('OAA coordinates', self.cli('status'))
        view = json.loads(self.cli('joint-assessment'))
        self.assertEqual(view['scope'], 'model_semantic')
        self.assertEqual(view['observations']['destination'], 'workbook')
        self.assertIn('Exclude warehouse changes', view['actions']['dma'])
        self.assertIn('named model gaps', view['actions']['dma'])
        (self.repo / 'orders.sql').write_text('select 2 as id')
        self.assertIn('Reconcile the saved source', self.cli('resume'))
        self.assertEqual(json.loads(self.cli('joint-assessment'))['observations']['route'], 'unresolved')
        self.assertEqual(guided.load_engagement(self.run_dir)['migration_route'], state['migration_route'])

    def test_other_intents_do_not_even_load_the_assessment(self):
        with patch.dict(sys.modules, {'accelerator_start': None}):
            for intent in (None, 'new_model', 'blind_test', 'unknown'):
                self.assertIsNone(guided.joint_assessment({'answers': {'engagement_type': intent}}))
        self.assertNotIn('Assessment guidance', self.cli('start', '--repo', self.repo, '--set', 'engagement_type=new_model'))
        self.assertNotIn('Assessment guidance', self.cli('resume'))
        self.assertIsNone(json.loads(self.cli('joint-assessment')))


if __name__ == '__main__':
    unittest.main()
