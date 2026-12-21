"""Synthetic model inventory and receipt fixtures. No profile or network."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_looker_wave_client as F
import looker_branch_audit as audit

NOW = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)


class BranchAuditTests(unittest.TestCase):
    def setUp(self):
        for name in ('credentials', 'build_opener'):
            guard = patch.object(F.C, name, side_effect=AssertionError('unexpected live plumbing'))
            self.addCleanup(guard.stop)
            self.addCleanup(guard.start().assert_not_called)
        self.remote = F.Fixture()

    def client(self, verifier=None):
        return F.C.LookerWaveClient(F.ORIGIN, 'model', api_profile='fixture', authorize=F.approval,
                                   principal_id='operator', connection_id='connection',
                                   transport=self.remote, branch_proof=verifier)

    def test_read_only_report_matches_ids_not_names_and_marks_missing_fields(self):
        self.remote.shared['branches'] = [
            dict(F.BRANCH, name='wave-' + str(i), id=f'b{i:02d}', createdBy={'id': 'creator'},
                 updatedAt=None if i == 0 else F.BRANCH['updatedAt']) for i in range(57)]

        def verify(row):
            if int(row['id'][1:]) < 50:
                return dict(F.proof(row), created_name=row['name'], merged=row['id'] != 'b00')

        result = self.client(verify).audit_branches()
        self.assertEqual([(r[0],r[1]) for r in self.remote.calls],
                         [('GET','/api/v1/whoami'), ('GET','/api/v1/models')])
        self.assertEqual(self.remote.calls[-1][2], dict(modelId=['model'], include=['activeBranches']))
        self.assertFalse(result['authorization_granted'])
        self.assertEqual(result['mode'], 'simulation')
        self.assertEqual((result['branch_count'], result['migration_count'], result['review_count']), (57, 50, 49))
        first, last = result['branches'][0], result['branches'][-1]
        self.assertEqual(first['creator_id'], 'creator')
        self.assertIsNone(first['last_change'])
        self.assertIn('last_change_unknown', first['holds'])
        self.assertEqual(last['merge_state'], 'unknown')
        self.assertEqual(last['review_reasons'], [])
        self.assertIn('unverified_ownership', last['holds'])

    def test_seven_days_exactly_is_not_idle_and_unknown_dates_never_infer_age(self):
        seven = NOW - timedelta(days=7)
        for observed, expected in [(seven, []), (seven - timedelta(seconds=1), ['idle_over_7_days']),
                                   (NOW + timedelta(seconds=1), []), (seven.replace(tzinfo=None), [])]:
            self.remote.shared['branches'][0]['updatedAt'] = observed.isoformat()
            client = self.client(lambda row: dict(F.proof(row), merged=False))
            row = audit.audit(client.branch_inventory(F.TARGET), 'simulation', now=NOW)['branches'][0]
            self.assertEqual(row['review_reasons'], expected)
            self.assertIn('unmerged', row['holds'])
            self.assertIsNone(row['creator_id'])

    def test_unverified_merge_is_inconclusive_even_for_known_wave(self):
        result = self.client(lambda row: dict(F.proof(row), merged=None, merge_evidence_sha256=None)).audit_branches()
        self.assertEqual(result['migration_count'], 1)
        self.assertEqual(result['branches'][0]['merge_state'], 'unknown')
        self.assertIn('merge_unknown', result['branches'][0]['holds'])

    def test_pages_duplicates_foreign_rows_and_replayed_proof_never_claim_completeness(self):
        self.remote.more = True
        with self.assertRaisesRegex(ValueError, 'inventory_incomplete'):
            self.client().audit_branches()
        self.remote.more = False
        with self.assertRaisesRegex(ValueError, 'invalid_branch_proof'):
            self.client(lambda row: dict(F.proof(row), row_sha256=F.digest('other'))).audit_branches()
        for bad in [dict(F.BRANCH, id='another'), dict(F.BRANCH, name='another'),
                    dict(F.BRANCH, baseModelId='foreign'), dict(F.BRANCH, connectionId='foreign')]:
            self.remote.shared['branches'] = [F.BRANCH, bad]
            with self.assertRaises(ValueError):
                self.client().audit_branches()
        self.assertTrue(all(r[0] == 'GET' for r in self.remote.calls))

    def test_active_drafts_renames_and_unknown_clearance_hold_cleanup(self):
        for update, reason in [(dict(draft_count=1, drafts_clear=False), 'active_drafts'),
                               (dict(created_name='old-name'), 'renamed'),
                               (dict(draft_count=None), 'draft_clearance_unknown')]:
            client = self.client(lambda row: dict(F.proof(row), **update))
            result = client.audit_branches()
            self.assertEqual(result['review_count'], 1)
            self.assertIn(reason, result['branches'][0]['holds'])
            with self.assertRaisesRegex(ValueError, 'owned_merged_branch_required'):
                client.delete_branch(dict(F.TARGET, operation='delete_merged_branch', expected_main_sha256=None,
                                          expected_snapshot_sha256=F.digest(client.branch_inventory(F.TARGET))))
        self.assertTrue(all(r[0] == 'GET' for r in self.remote.calls))

    def test_cleanup_never_retries_an_unconfirmed_readback(self):
        self.remote.delete_confirmed = False
        client = self.client(F.proof)
        with self.assertRaisesRegex(ValueError, 'cleanup_readback'):
            client.delete_branch(dict(F.TARGET, operation='delete_merged_branch', expected_main_sha256=None,
                                      expected_snapshot_sha256=F.digest(client.branch_inventory(F.TARGET))))
        self.assertEqual(sum(r[0] == 'DELETE' for r in self.remote.calls), 1)


if __name__ == '__main__':
    unittest.main()
