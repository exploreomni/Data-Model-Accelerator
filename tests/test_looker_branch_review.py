"""Synthetic host and local request double. No external connections."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_looker_wave_client as wire
import test_looker_branch_check as chat
from accelerator_start import branch_review_step
from looker_branch_review import GuidedBranchReview
import looker_branch_audit as audit
from omni_wave_receipt import digest


ENTRY = dict(intent='resume', next_action='review_migration_branches')


class Host(chat.Vault):
    def __init__(self):
        super().__init__(*chat.H.setup({'label':'Display'}))
        self.project.update(target=deepcopy(wire.TARGET), connection_id='connection')
        self.project['migration_route'].update(model_id='model', target_origin=wire.ORIGIN, allow_model_changes=True)
        self.overrides = {}
        self.locked = False

    @contextmanager
    def cleanup_lock(self, model):
        assert not self.locked
        self.locked = True
        try:
            yield
        finally:
            self.locked = False

    def branch_proof(self, row):
        change = self.overrides.get(row['id'], {})
        if change is None:
            return None
        proof = dict(wire.proof(row), created_name=row['name'], merged_updated_at=row['updatedAt'],
                     engagement_id='project', issued_at=self.project['issued_at'], expires_at=self.project['expires_at'])
        proof.update(change)
        return proof


class Review(unittest.TestCase):
    def setUp(self):
        self.host = Host()
        self.remote = wire.Fixture()
        self.rows = self.remote.shared['branches']
        self.rows[0]['createdById'] = 'creator'
        self.session = GuidedBranchReview(self.host, transport=self.remote)

    def step(self, action='audit', ref=None):
        return branch_review_step(ENTRY, self.session, action, reference=ref)

    def review(self):
        self.assertEqual(self.step()['next_action'], 'review_inventory')
        self.assertEqual(self.remote.calls, [])
        return self.step('review')

    def ticket(self):
        ref, = self.review()['eligible']
        self.assertEqual(self.step('request_cleanup', ref)['next_action'], 'separate_cleanup')
        self.assertTrue(all(c[0] == 'GET' for c in self.remote.calls))
        return ref

    def test_get_only_all_59_counted_once_private_reasons_and_unmatched_names(self):
        for i in range(1, 59):
            key = 'item' + str(i)
            name = 'looker-wave51' if i == 50 else 'internal-' + key
            self.rows.append(dict(self.rows[0], id=key, name=name))
            if i >= 50:
                self.host.overrides[key] = None
        self.host.overrides['item1'] = dict(merged=False)
        self.host.overrides['item2'] = dict(merged=False, drafts_clear=False, draft_count=1)
        self.rows[3]['updatedAt'] = datetime.now(timezone.utc).isoformat()
        self.host.overrides['item3'] = dict(merged=False)
        result = self.review()
        self.assertEqual(result['next_action'], 'review_branches')
        self.assertEqual(result['total'], 59)
        self.assertEqual(result['verified_migrations'], 50)
        self.assertEqual(result['groups'], dict(merged=47, idle=1, active=1, unverified=2, unrelated=8))
        self.assertEqual(len(result['eligible']), 47)
        self.assertFalse(result['authorizes_write'])
        self.assertEqual([c[0] for c in self.remote.calls], ['GET', 'GET'])
        for private in ('creator', 'wave-9', 'internal-', 'looker-wave51', wire.ORIGIN):
            self.assertNotIn(private, str(result))
        report = self.host.read('branch_report', self.session.report)
        self.assertEqual(len(report['branches']), 59)
        self.assertEqual(report['branches'][0]['review_reasons'], ['merged','idle_over_7_days'])
        self.assertEqual(len({row['reference'] for row in report['branches']}), 59)

    def test_51_verified_legacy_names_never_prove_ownership(self):
        for i in range(1, 59):
            key = 'id' + str(i)
            self.rows.append(dict(self.rows[0], id=key, name=('oaa-batch' if i <= 50 else 'other-') + key))
            if i > 50:
                self.host.overrides[key] = None
        result = self.review()
        self.assertEqual((result['verified_migrations'], result['groups']['unrelated']), (51, 8))
        self.assertEqual(len(result['eligible']), 51)

    def test_exact_boundary_and_foreign_draft_renamed_missing_stale_unmerged(self):
        self.host.overrides['dev'] = dict(merged=False)
        data = audit.inventory(wire.TARGET, 'connection', self.rows, self.host.branch_proof)
        now = datetime(2020, 12, 28, tzinfo=timezone.utc)
        self.assertEqual(audit.audit(data, 'simulation', now=now)['review_count'], 0)
        self.assertEqual(audit.audit(data, 'simulation', now=now + timedelta(seconds=1))['review_count'], 1)
        self.review()
        for change in (None, dict(merged=False), dict(merged_updated_at='old'), dict(expires_at=1),
                       dict(engagement_id='other'), dict(draft_count=1, drafts_clear=False),
                       dict(created_name='before'), dict(merged=None), dict(drafts_clear=False)):
            self.host.overrides['dev'] = change
            result = self.step()
            self.assertEqual(result['eligible'], [])
            ref = self.host.read('branch_report', self.session.report)['branches'][0]['reference']
            self.assertEqual(self.step('request_cleanup', ref)['next_action'], 'review_pending')
        self.host.overrides.clear()
        self.rows[0].pop('createdById')
        self.assertFalse(self.step()['eligible'])
        self.assertTrue(all(c[0] == 'GET' for c in self.remote.calls))

    def test_other_projects_and_missing_authority_never_connect(self):
        p = self.host.project
        for change in (dict(intent='refactor'), dict(intent='net-new'), dict(confirmed=False),
                       dict(omni_route='offline'), dict(prepare_only=True), dict(mode='qualified_host'),
                       dict(migration_route=dict(p['migration_route'], source_platform='sigma')),
                       dict(migration_route=dict(p['migration_route'], destination='app'))):
            self.host.record('project','active',dict(p, **change))
            self.assertEqual(self.step()['next_action'], 'review_pending')
        self.host.publish()
        self.host.approve = False
        self.assertEqual(self.review()['next_action'], 'review_inventory')
        self.assertEqual(self.remote.calls, [])

    def test_incomplete_inventory_is_held_without_a_partial_report(self):
        self.remote.more = True
        self.assertEqual(self.review()['next_action'], 'review_pending')
        self.assertIsNone(self.session.report)

    def test_stale_ticket_and_expired_read_scope_do_not_dispatch(self):
        ref = self.ticket()
        record = self.host.recorded['branch_ticket', ref]
        record['expires_at'] = 1
        self.assertEqual(self.session.cleanup(ref)['next_action'], 'cleanup_held')
        self.host.recorded['approval', record['inventory_scope']]['expires_at'] = 1
        self.assertEqual(self.step()['next_action'], 'review_inventory')
        self.host.project['expires_at'] = 1
        before = deepcopy(self.host.recorded)
        expired = self.step('review')
        self.assertEqual(expired['next_action'], 'review_pending')
        self.assertEqual(expired['reason'], 'session_expired')
        self.assertFalse(expired['authorizes_read'] or expired['authorizes_write'] or expired['release_approved'])
        self.assertIn('Prepare a lead handoff', expired['choices'])
        self.assertEqual(before, self.host.recorded)
        self.assertIsNone(self.session.pending)
        self.assertIsNone(self.session.report)
        self.assertEqual([c[0] for c in self.remote.calls], ['GET','GET'])

    def test_unknown_name_or_mutated_row_never_qualifies(self):
        self.rows[0]['name'] = 'main'
        self.assertEqual(self.review()['eligible'], [])
        self.rows[0]['name'] = 'wave-9'
        self.host.overrides['dev'] = dict(row_sha256=digest('another row'))
        self.assertEqual(self.step()['next_action'], 'review_pending')
        self.assertIsNone(self.session.report)
        self.assertEqual([c[0] for c in self.remote.calls], ['GET'] * 4)

    def test_missing_branch_after_unexpected_loss_of_neighbor_is_not_success(self):
        self.rows.append(dict(self.rows[0], id='neighbor', name='other'))
        self.host.overrides['neighbor'] = None
        ref = self.ticket()
        # The synthetic service drops every branch on DELETE.
        self.assertEqual(self.session.cleanup(ref)['next_action'], 'cleanup_held')
        self.assertEqual(self.step('reconcile', ref)['next_action'], 'review_pending')
        self.assertEqual(self.session.cleanup(ref)['next_action'], 'cleanup_held')
        self.assertEqual([c[0] for c in self.remote.calls].count('DELETE'), 1)

    def test_read_only_engagement_and_per_branch_lead_decision(self):
        self.host.project['migration_route']['allow_model_changes'] = False
        self.assertEqual(self.review()['eligible'], [])
        self.assertTrue(all(c[0] == 'GET' for c in self.remote.calls))

    def test_decline_hold_wrong_reviewer_and_stopped_session(self):
        ref, = self.review()['eligible']
        self.host.approve = False
        self.assertEqual(self.step('request_cleanup',ref)['next_action'], 'held')
        self.assertEqual(self.session.cleanup(ref)['next_action'], 'cleanup_held')
        self.host.approve = True
        self.step('request_cleanup', ref)
        approval = self.host.recorded['approval', digest(self.host.read('branch_ticket',ref))]
        approval['reviewer_ref'] = 'other'
        self.assertEqual(self.session.cleanup(ref)['next_action'], 'cleanup_held')
        approval['reviewer_ref'] = 'lead'
        self.assertEqual(self.step('hold', ref)['next_action'], 'held')
        self.assertEqual(self.session.cleanup(ref)['next_action'], 'cleanup_held')
        self.step('stop')
        self.assertEqual(self.session.cleanup(ref)['next_action'], 'cleanup_held')
        self.assertTrue(all(c[0] == 'GET' for c in self.remote.calls))

    def test_rename_or_draft_after_approval_blocks_delete(self):
        ref = self.ticket()
        self.rows[0]['name'] = 'changed'
        self.assertEqual(self.session.cleanup(ref)['next_action'], 'cleanup_held')
        self.rows[0]['name'] = 'wave-9'
        self.host.overrides['dev'] = dict(draft_count=1, drafts_clear=False)
        self.assertEqual(self.session.cleanup(ref)['next_action'], 'cleanup_held')
        self.assertTrue(all(c[0] == 'GET' for c in self.remote.calls))

    def test_hold_revokes_another_sessions_ticket_until_fresh_review(self):
        ref = self.ticket()
        other = GuidedBranchReview(self.host, transport=self.remote)
        second, = other.step()['eligible']
        self.assertEqual(other.step('hold', reference=second)['next_action'], 'held')
        self.assertEqual(self.session.cleanup(ref)['next_action'], 'cleanup_held')
        self.assertTrue(all(c[0] == 'GET' for c in self.remote.calls))
        new, = self.step()['eligible']
        self.assertEqual(self.step('request_cleanup', new)['next_action'], 'separate_cleanup')
        self.assertEqual(self.session.cleanup(new)['next_action'], 'cleanup_verified')

    def test_no_delete_if_private_attempt_cannot_be_confirmed(self):
        ref = self.ticket()
        record = self.host.record
        self.host.record = lambda kind, key, data: None if kind == 'branch_attempt' else record(kind, key, data)
        self.assertEqual(self.session.cleanup(ref)['next_action'], 'cleanup_held')
        self.assertTrue(all(c[0] == 'GET' for c in self.remote.calls))

    def test_last_inventory_read_can_veto_delete_after_initial_check(self):
        ref = self.ticket()
        def refresh(req, timeout):
            if len(self.remote.calls) == 5:
                self.rows[0]['id'] = 'replacement'
            return self.remote(req, timeout)
        self.session.transport = refresh
        self.assertEqual(self.session.cleanup(ref)['next_action'], 'cleanup_held')
        self.assertTrue(all(c[0] == 'GET' for c in self.remote.calls))
        self.assertEqual(len(self.remote.calls), 6)

    def test_separate_cleanup_reads_back_once_and_never_replays(self):
        ref = self.ticket()
        self.assertEqual(self.session.cleanup('a'*16)['next_action'], 'cleanup_held')
        self.assertEqual(self.session.cleanup(ref)['next_action'], 'cleanup_verified')
        self.assertEqual(self.remote.shared['branches'], [])
        self.assertEqual(self.session.cleanup(ref)['next_action'], 'cleanup_held')
        self.assertEqual([c[0] for c in self.remote.calls].count('DELETE'), 1)
        self.assertEqual(self.remote.calls[-1][0], 'GET')

    def test_uncertain_response_resume_reconciles_without_delete(self):
        ref = self.ticket()
        self.remote.delete_confirmed = False
        self.assertEqual(self.session.cleanup(ref)['next_action'], 'cleanup_held')
        self.session = GuidedBranchReview(self.host, transport=self.remote)
        self.assertEqual(self.step()['eligible'], [])
        self.assertEqual(self.step('reconcile', ref)['next_action'], 'review_pending')
        self.rows.clear()
        self.host.project['expires_at'] += 100
        self.assertEqual(self.step()['next_action'], 'review_inventory')
        self.assertEqual(self.step('review')['next_action'], 'review_branches')
        self.assertEqual(self.step('reconcile', ref)['next_action'], 'absence_verified')
        self.assertEqual([c[0] for c in self.remote.calls].count('DELETE'), 1)
