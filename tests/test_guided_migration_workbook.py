"""First-party, offline regression through the actual DMA command line."""
import csv
import json
from pathlib import Path
from runpy import run_path
import subprocess
import sys
import tempfile
import unittest

_text = run_path(str(Path(__file__).with_name('text_fixtures.py')))
read_utf8, write_utf8 = _text['read_utf8'], _text['write_utf8']

SCRIPT = Path(__file__).resolve().parents[1] / 'skills/data-model-accelerator/scripts/guided_workflow.py'


class MigrationWorkbookTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.repo = self.root / 'input'
        self.repo.mkdir()
        write_utf8(self.repo / 'orders.sql', 'select 1 as order_id')
        self.run_dir = self.root / 'run'
        self.inventory = self.root / 'source-inventory.json'
        write_utf8(self.inventory, json.dumps({'platform': 'Source BI', 'instance': 'source-1', 'scope': 'workspace',
            'coverage': 'partial', 'captured_at': '2026-01-01T00:00:00Z',
            'assets': [{'asset_type': 'dashboard', 'asset_id': '007', 'title': 'Order summary'},
                       {'asset_type': 'report', 'asset_id': '007', 'title': 'Legacy report'}]}))
        self.source_args = ['--inventory', str(self.inventory), '--source-evidence', 'approved_retained_inventory',
                            '--source-ref', 'user-selected offline export']

    def cli(self, action, *args, failure=None):
        result = subprocess.run([sys.executable, '-I', '-S', '-B', str(SCRIPT), action,
                                 '--run', str(self.run_dir), '--no-render', '--json', *map(str, args)],
                                capture_output=True, text=True, timeout=60)
        if failure:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(failure, result.stderr)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def start(self, kind, *args):
        return self.cli('start', '--repo', self.repo, '--set', 'engagement_type=' + kind, *args)

    def act(self, action, *args, **kwargs):
        return self.cli('migration-workbook', '--action', action, *args, **kwargs)

    def test_single_sigma_pilot_keeps_one_coordinator_and_skips_duplicate_inventory(self):
        route = dict(schema_version=1, coordinator='oaa', coordinator_id='eng-9', decision_sha256='a'*64,
                     method='accelerator', source_platform='sigma', source_revision='revision-4',
                     assets=[dict(asset_type='workbook', asset_id='007')], destination='dashboard',
                     treatment='preserve', target_origin='https://example.invalid', model_id='demo',
                     gap_ids=['fields'], confirmed_wave_sha256=None, allow_model_changes=True,
                     allow_warehouse_changes=False, authorizes_target_write=False, pilot_review='sigma-tabs-v1')
        path = self.root / 'route.json'
        for change in (dict(source_platform='tableau'), dict(method='importer'), dict(treatment='redesign'),
                       dict(coordinator='dma'), dict(allow_warehouse_changes=True), dict(pilot_review='unknown'),
                       dict(assets=route['assets'] + [dict(asset_type='workbook', asset_id='008')])):
            write_utf8(path, json.dumps(dict(route, **change)))
            self.cli('start', '--repo', self.repo, '--migration-route', path, failure='Keep the Sigma pilot')
        write_utf8(path, json.dumps(route))
        write_utf8(self.inventory, 'This unrelated inventory must never be opened.')
        state = self.start('migration', '--migration-route', path, *self.source_args)
        self.assertNotIn('migration_workbook', state)
        self.assertEqual(state['migration_route']['pilot_review'], route['pilot_review'])
        self.assertNotIn('migration_workbook', self.cli('resume'))

    def test_net_new_and_destination_only_do_not_offer(self):
        state = self.start('new_model', '--set', 'semantic_target=omni')
        self.assertNotIn('migration_workbook', state)
        self.assertNotIn('migration_workbook', self.cli('resume'))
        self.act('observe', *self.source_args, failure='Record migration intent')
        self.cli('answer', '--set', 'engagement_type=migration')
        self.act('create', failure='Capture the previous platform inventory')
        write_utf8(self.inventory, '{"platform":"Omni","connection":"ready"}')
        self.act('observe', *self.source_args, failure='source_capture_identity_required')
        self.assertNotIn('migration_workbook', self.cli('status'))

    def test_observe_create_resume_and_continue(self):
        state = self.start('migration', '--set', 'migration_scope=model_only', *self.source_args)
        self.assertEqual(state['migration_workbook']['status'], 'offered')
        self.assertTrue(any(action['id'] == 'migration_workbook' for action in state['next_actions']))
        created = self.act('create')['migration_workbook']
        tracker = Path(created['tracker'])
        self.assertTrue(tracker.is_file() and tracker.is_relative_to(self.run_dir))
        self.assertEqual(self.act('create')['migration_workbook'], created)
        self.assertEqual(self.cli('resume')['migration_workbook'], created)
        changes = json.loads(read_utf8(self.inventory))
        changes['coverage'] = 'complete'
        write_utf8(self.inventory, json.dumps(changes))
        self.act('observe', *self.source_args)
        refreshed = self.act('create')['migration_workbook']
        self.assertNotEqual(refreshed['tracker'], str(tracker))
        self.assertTrue(tracker.is_file())
        self.act('continue')
        resumed = self.cli('resume')
        self.assertEqual(resumed['migration_workbook']['status'], 'continued')
        self.assertFalse(any(a['id'] == 'migration_workbook' for a in resumed['next_actions']))
        self.assertEqual(resumed['answers']['migration_scope'], 'model_only')

    def test_adopt_cross_accelerator_wave_with_original_confirmation(self):
        self.start('migration', '--set', 'migration_scope=model_only', *self.source_args)
        tracker = self.root / 'source-priorities.csv'
        tracker.write_text('Source ID,Asset type,Priority tier,Priority order,Scope decision,Business owner,Date migrated\n'
                           '007,dashboard,Tier 1,2,migrate,Analyst,\n', encoding='utf-8')
        config = self.root / 'mapping.json'
        write_utf8(config, '{"instance":"source-1"}')
        def shared_register(action, *arguments):
            command = [sys.executable, '-I', '-S', '-B', str(SCRIPT.with_name('migration_register.py')),
                       action, '--inventory', str(self.inventory), '--tracker', str(tracker), '--config', str(config)]
            result = subprocess.run([*command, *arguments], check=True, capture_output=True, text=True, timeout=60)
            return json.loads(result.stdout)
        preview = shared_register('preview')
        wave = shared_register('confirm', '--digest', preview['preview_sha256'], '--confirmation-ref', 'original-owner-response')
        handoff = self.root / 'confirmed-wave.json'
        self.act('use_existing', '--tracker', tracker, '--config', config)
        write_utf8(handoff, json.dumps(preview))
        self.act('adopt', '--receipt', handoff, failure='confirmed-wave receipt is required')
        altered = {**wave, 'assets': [{**wave['assets'][0], 'asset_type': 'report'}]}
        write_utf8(handoff, json.dumps(altered))
        self.act('adopt', '--receipt', handoff, failure='differs from the verified first batch')
        self.assertNotIn('confirmation', self.cli('status')['migration_workbook'])
        write_utf8(handoff, json.dumps(wave))
        approved = self.act('adopt', '--receipt', handoff)['migration_workbook']
        self.assertEqual(approved['migration_scope'], 'model_only')
        receipt = approved['confirmation']
        self.assertEqual(json.loads(read_utf8(Path(receipt['path']))), wave)
        self.assertEqual(self.act('adopt', '--receipt', handoff)['migration_workbook'], approved)
        self.assertEqual(self.cli('resume')['migration_workbook']['confirmation'], receipt)
        write_utf8(tracker, read_utf8(tracker).replace('Tier 1,2', 'Tier 1,3'))
        self.act('adopt', '--receipt', handoff, failure='confirm its exact digest')
        self.assertNotIn('confirmation', self.cli('status')['migration_workbook'])

    def test_import_confirm_resume_and_invalidate_after_edit(self):
        self.start('migration', '--set', 'migration_scope=model_only')
        self.cli('assess', *self.source_args)
        tracker = self.root / 'customer.csv'
        def write(priority):
            with tracker.open('w', encoding='utf-8-sig', newline='') as out:
                writer = csv.writer(out)
                writer.writerow(['Source ID', 'Asset type', 'Priority tier', 'Priority order', 'Scope decision', 'Business owner', 'Date migrated'])
                writer.writerow(['007', 'dashboard', 'Tier 1', priority, 'migrate', 'Analyst', ''])
        write('2')
        original = tracker.read_bytes()
        config = self.root / 'mapping.json'
        write_utf8(config, '{"instance":"source-1"}')
        self.act('use_existing', '--tracker', tracker, '--config', config)
        preview = self.act('preview')['migration_workbook']['preview']
        self.assertEqual((preview['proposed_count'], preview['held_count']), (1, 1))
        claim = self.root / 'claim.json'
        request = {'schema_version': 1, 'work_id': 'read-model', 'attempt_id': 'first-attempt',
                   'role': 'source_specialist', 'scope_ids': ['orders'], 'source_paths': ['orders.sql'],
                   'migration_assets': [{'asset_type': 'dashboard', 'asset_id': '007'}]}
        write_utf8(claim, json.dumps(request))
        self.cli('claim-work', '--document', claim, failure='confirmed current first batch')
        self.act('confirm', '--digest', 'wrong', '--confirmation-ref', 'response-1', failure='current preview')
        state = self.act('confirm', '--digest', preview['preview_sha256'], '--confirmation-ref', 'response-1')
        receipt = state['migration_workbook']['confirmation']
        self.assertEqual(json.loads(read_utf8(Path(receipt['path'])))['assets'][0]['asset_id'], '007')
        self.assertEqual(self.cli('resume')['migration_workbook']['confirmation'], receipt)
        self.assertEqual(tracker.read_bytes(), original)
        bad = {**request, 'migration_assets': [{'asset_type': 'report', 'asset_id': '007'}]}
        write_utf8(claim, json.dumps(bad))
        self.cli('claim-work', '--document', claim, failure='outside the confirmed first batch')
        write_utf8(claim, json.dumps(request))
        reservation = self.cli('claim-work', '--document', claim)['last_work_action']
        packet = reservation['migration_first_batch']
        prepare = self.root / 'dispatch.json'
        write_utf8(prepare, json.dumps({k: reservation[k] for k in ('attempt_id', 'fingerprint')}))
        result = self.cli('prepare-dispatch', '--document', prepare)['last_work_action']
        self.assertEqual(result['migration_first_batch'], packet)
        self.assertEqual(packet['assets'], request['migration_assets'])
        self.assertEqual(packet['migration_scope'], 'model_only')
        self.assertEqual(packet['scope_use'], 'model_dependencies_only')
        self.assertEqual(packet['confirmation_sha256'], receipt['sha256'])
        self.assertIn('migration_work_log.py', packet['instruction'])
        self.assertNotIn('tracker', packet)
        write('3')
        stale = self.cli('resume')['migration_workbook']
        self.assertEqual(stale['status'], 'needs_preview')
        self.assertNotIn('confirmation', stale)
        self.cli('claim-work', '--document', claim, failure='confirmed current first batch')
        self.assertTrue(Path(receipt['path']).is_file())
        self.assertEqual(self.cli('status')['answers']['migration_scope'], 'model_only')


if __name__ == '__main__':
    unittest.main()
