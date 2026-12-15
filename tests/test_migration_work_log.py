"""Cross-team intake and work updates use the same portable receipt in both packages."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

script, = (Path(__file__).resolve().parents[1] / 'skills').glob('*/scripts/migration_work_log.py')
spec = importlib.util.spec_from_file_location('work_log', script)
log = importlib.util.module_from_spec(spec)
spec.loader.exec_module(log)
R = log.R


class LocalWorkLog(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source = {'platform': 'Sigma', 'instance': 'team1', 'coverage': 'partial', 'scope': 'Finance',
                       'captured_at': '2026-12-12', 'assets': [
                           {'asset_type': 'workbook', 'asset_id': '001', 'title': 'Overview'},
                           {'asset_type': 'workbook', 'asset_id': '002', 'title': 'Legacy'}]}
        self.path = self.root / 'intake.xlsx'
        self.path.write_bytes(R.excel.build([
            {'Source platform': 'Sigma', 'Asset type': 'Workbook', 'Source ID': '001', 'Scope decision': 'Migrate',
             'Priority tier': 'Tier 1', 'Priority order': '1', 'Business owner': 'Ops', 'Constraints or notes': 'Keep all filters'},
            {'Source platform': 'Sigma', 'Asset type': 'Workbook', 'Source ID': '002', 'Scope decision': 'Defer'}], 'team1'))
        result = R.preview(self.source, self.path)
        self.wave = R.confirm(self.source, self.path, None, result['preview_sha256'], 'Owner review-3')
        self.issue = dict(entry_id='QA-8', revision=1, previous_sha256=None, asset_type='workbook', asset_id='001',
                          kind='issue', team='QA', actor='reviewer', at='2026-12-12T14:00:00Z',
                          summary='Date control misses a source filter', evidence_ref='test-10', category='data',
                          candidate_version='r1', status='open', next_action='Check control mapping')

    def add(self, update):
        return log.record(self.root, self.source, self.path, None, self.wave, update)

    def test_two_teams_retry_conflict_resolution_retest_and_mappings(self):
        original = self.path.read_bytes()
        ticket = self.add(self.issue)
        self.assertEqual(self.add(self.issue), ticket)
        with self.assertRaisesRegex(ValueError, 'revision_conflict'):
            self.add({**self.issue, 'summary': 'Edited by a second agent'})
        fix = {**self.issue, 'revision': 2, 'previous_sha256': ticket['sha256'], 'status': 'fixed', 'actor': 'builder',
               'team': 'Artifacts', 'next_action': 'Retest saved filter', 'summary': 'Updated control binding',
               'candidate_version': 'r2', 'evidence_ref': 'artifact/r2'}
        updated = self.add(fix)
        handoff = log.report(self.root, 'Sigma', 'team1')
        self.assertEqual(handoff['asset_updates'][0]['Rework status'], 'Ready for retest')
        retest = {**fix, 'revision': 3, 'previous_sha256': updated['sha256'], 'status': 'verified',
                  'summary': 'Passed original filter case', 'next_action': 'Owner UAT', 'evidence_ref': 'qa/r2'}
        with self.assertRaisesRegex(ValueError, 'independent'):
            self.add(retest)
        self.add({**retest, 'team': 'QA', 'actor': 'reviewer'})
        for source_component, team in [('source/topic', 'Modeling'), ('source/tile', 'Artifacts')]:
            mapping = {k: self.issue[k] for k in log.BASE}
            mapping.update(entry_id=source_component, team=team, kind='mapping', component=source_component,
                           target_ref='omni/topic', candidate_version='r2', target_kind='Topic', status='mapped')
            self.add(mapping)
        out = log.report(self.root, 'Sigma', 'team1')
        self.assertEqual(len(out['work_log']), 3)
        self.assertEqual(len(out['mappings_and_artifacts']), 2)
        self.assertEqual(out['open_issues'], [])
        self.assertEqual(out['asset_updates'][0]['Rework status'], 'Closed')
        self.assertEqual(original, self.path.read_bytes())

    def test_history_order_across_time_zones(self):
        first = {**self.issue, 'at': '2026-12-12T13:00:00Z'}
        pin = self.add(first)
        self.add({**first, 'entry_id': 'QA-9', 'at': '2026-12-12T08:30:00-06:00'})
        self.assertEqual(['QA-8', 'QA-9'], [u['entry_id'] for u in log.report(self.root, 'Sigma', 'team1')['work_log']])
        with self.assertRaisesRegex(ValueError, 'predates'):
            self.add({**first, 'revision': 2, 'previous_sha256': pin['sha256'], 'at': '2026-12-12T06:00:00-06:00'})

    def test_scope_drift_and_revision_guards(self):
        with self.assertRaisesRegex(ValueError, 'outside_confirmed_wave'):
            self.add({**self.issue, 'asset_id': '002'})
        self.add(self.issue)
        with self.assertRaisesRegex(ValueError, 'previous_entry_changed'):
            self.add({**self.issue, 'revision': 2, 'previous_sha256': 'a' * 64})
        self.wave['assets'].append({'asset_type': 'workbook', 'asset_id': '002'})
        with self.assertRaisesRegex(ValueError, 'receipt_changed'):
            self.add({**self.issue, 'asset_id': '002'})
        self.assertFalse(log.report(self.root, 'Sigma', 'other')['work_log'])


if __name__ == '__main__':
    unittest.main()
