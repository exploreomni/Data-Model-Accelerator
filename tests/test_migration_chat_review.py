"""Two synthetic sources exercise the opt-in review contract. No source adapter is installed."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch


def load():
    path = Path(__file__).resolve().parents[1] / 'skills' / 'data-model-accelerator' / 'scripts/migration_chat_review.py'
    spec = importlib.util.spec_from_file_location('migration_chat_review', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


chat = load()
ROUTES = ('reconstruct',)


class Host:
    """Synthetic authenticated form and ledger, outside the coordinators."""

    def __init__(self, source='lightdash', decision='accept'):
        self.proposal = dict(schema_version='migration-proposal.v1', source_platform=source,
                             route=ROUTES[0], files={'source': 'synthetic-confidential café'},
                             production_ready=False, target_write_authority=False)
        self.scope = dict(source_platform=source, mode='migration', method='accelerator', express=False,
                          route=ROUTES[0], engagement_id='project', scope_sha256='a'*64, source_sha256='b'*64,
                          target_sha256='c'*64, proposal_sha256=chat.digest(self.proposal),
                          converter_sha256='d'*64, revision='1')
        self.decision = decision
        self.calls = []
        self.ledger = {}
        self.state = None

    def inspect_migration_review(self, policy):
        self.calls.append('inspect')
        saved = chat.digest(policy['scope']) in self.ledger
        return dict(binding_sha256=chat.digest(policy),
                    state=self.state or ('review_recorded' if saved else 'ready_to_review'))

    def resume_migration_review(self, policy):
        self.calls.append('resume')
        event = self.ledger.get(chat.digest(policy['scope']))
        if event:
            return dict(event, binding_sha256=chat.digest(policy))

    def qualify_migration_review(self, policy):
        self.calls.append('qualify')
        pins = {k: self.scope[k] for k in ('source_sha256', 'target_sha256', 'route', 'revision', 'converter_sha256')}
        return dict(pins, operation='migration-chat-review.v1', qualified=True, revoked=False,
                    proposal=deepcopy(self.proposal), proposal_sha256=chat.digest(self.proposal),
                    binding_sha256=chat.digest(policy), reviewer_ref='synthetic-confidential-account')

    def present_migration_review(self, challenge, proposal):
        self.calls.append('present')
        if self.decision is None:
            return None
        return dict(binding_sha256=chat.digest(challenge), displayed_sha256=chat.digest(proposal),
                    decision=self.decision, nonce=challenge['nonce'], reviewer_ref='synthetic-confidential-account',
                    receipt_ref='synthetic-confidential-event')

    def verify_and_consume_migration_review(self, claim):
        self.calls.append('consume')
        key = chat.digest(claim['challenge']['scope'])
        if key in self.ledger:
            raise AssertionError('repeat')
        answer = claim['receipt']
        self.ledger[key] = dict(decision=answer['decision'], receipt_sha256=chat.digest(answer),
                                proposal_sha256=answer['displayed_sha256'])
        return dict(binding_sha256=chat.digest(claim), verified=True, consumed=True, revoked=False)


class MigrationReviewTests(unittest.TestCase):
    def setUp(self):
        self.host = Host()
        self.flow = chat.MigrationReview('lightdash', ROUTES)

    def check_safe(self, result):
        self.assertNotIn('synthetic-confidential', repr(result))
        for key in ('target_write_authority', 'migration_accepted', 'package_verified'):
            self.assertIs(result[key], False)

    def test_both_sources_recover_every_decision_across_restart(self):
        for source in ('lightdash', 'tableau'):
            for decision, expected in chat.DECISIONS.items():
                host = Host(source, decision)
                first = chat.MigrationReview(source, ROUTES).review_proposal(host, host.scope.copy)
                self.assertEqual(first['status'], expected)
                self.check_safe(first)
                second = load().MigrationReview(source, ROUTES)
                for action in (second.resume_review, second.review_proposal):
                    result = action(host, host.scope.copy)
                    self.check_safe(result)
                    self.assertEqual(result['status'], 'review_already_recorded')
                    self.assertEqual(result['review_status'], expected)
                    self.assertEqual(result['receipt_sha256'], first['receipt_sha256'])
                self.assertEqual((host.calls.count('present'), host.calls.count('consume')), (1, 1))

    def test_recovery_and_status_never_prompt(self):
        h = self.host
        for state in sorted(chat._STATES):
            h.state = state
            status = self.flow.review_status(h, h.scope.copy)
            self.assertEqual(status['status'], state)
            self.check_safe(status)
            result = self.flow.resume_review(h, h.scope.copy)
            self.assertEqual(result['status'], 'review_pending')
            self.check_safe(result)
            if state != 'ready_to_review':
                self.assertEqual(self.flow.review_proposal(h, h.scope.copy)['status'], 'review_pending')
        self.assertEqual(set(h.calls), {'inspect', 'resume'})

    def test_unrelated_work_never_reaches_host(self):
        h = self.host
        for edit in (dict(source_platform='tableau'), dict(method='importer'), dict(express=True),
                     dict(route='reuse_existing'), dict(mode='refactor'), dict(mode='pre-migration-refactor'),
                     dict(mode='net-new'), dict(source_platform='other'), dict(source_platform='sigma'),
                     dict(scope_sha256=None), dict(decision='accept'), dict(proposal_sha256='')):
            for action in (self.flow.review_status, self.flow.resume_review, self.flow.review_proposal):
                result = action(h, dict(h.scope, **edit).copy)
                self.check_safe(result)
                self.assertEqual(result.get('reason', result['status']), 'current_converter_scope_required')
        self.assertEqual(h.calls, [])

    def test_generic_flow_cannot_claim_sigma_or_choose_a_provider_from_the_project(self):
        for source, routes in [('sigma', ROUTES), ('other', ROUTES), ('', ROUTES), ('lightdash', ()),
                               ('../custom', ROUTES), ('lightdash', 'route')]:
            with self.assertRaises(ValueError):
                chat.MigrationReview(source, routes)

    def test_missing_inspect_or_resume_cannot_open_a_form(self):
        for missing in ('inspect_migration_review', 'resume_migration_review', 'qualify_migration_review',
                        'present_migration_review', 'verify_and_consume_migration_review'):
            h = Host()
            setattr(h, missing, None)
            result = self.flow.review_proposal(h, h.scope.copy)
            self.assertEqual(result['reason'], 'authenticated_review_unavailable')
            self.assertFalse(h.calls)
            self.assertNotEqual(self.flow.review_status(h, h.scope.copy)['status'], 'ready_to_review')

    def test_cancel_and_unauthorized_text_cannot_consume(self):
        for decision, reason in [(None, 'review_deferred'), ('approve', 'unverified_review')]:
            h = Host(decision=decision)
            result = self.flow.review_proposal(h, h.scope.copy)
            self.assertEqual(result['reason'], reason)
            self.assertNotIn('consume', h.calls)

    def test_proposal_identity_or_authority_mismatch_blocks_before_display(self):
        for edit in (dict(source_platform='tableau'), dict(target_write_authority=True),
                     dict(production_ready=True), dict(schema_version='sigma-prepush-build.v1'),
                     dict(route='reuse_existing')):
            h = Host()
            h.proposal.update(edit)
            h.scope['proposal_sha256'] = chat.digest(h.proposal)
            self.assertEqual(self.flow.review_proposal(h, h.scope.copy)['status'], 'review_pending')
            self.assertNotIn('present', h.calls)

    def test_saved_scope_drift_stops_at_each_boundary(self):
        for boundary in ('resume', 'qualify', 'present', 'consume'):
            h = Host()

            def scope():
                return dict(h.scope, target_sha256='e'*64) if boundary in h.calls else h.scope.copy()

            self.assertEqual(self.flow.review_proposal(h, scope)['status'], 'review_pending')
            if boundary != 'consume':
                self.assertNotIn('consume', h.calls)
            if boundary in ('resume', 'qualify'):
                self.assertNotIn('present', h.calls)

    def test_changed_or_expired_proposal_is_not_consumed(self):
        h = self.host
        h.proposal['files']['source'] = 'changed'
        self.assertEqual(self.flow.review_proposal(h, h.scope.copy)['status'], 'review_pending')
        self.assertNotIn('present', h.calls)
        h = Host()
        with patch.object(chat.time, 'time', side_effect=lambda: 700 if 'present' in h.calls else 100):
            result = self.flow.review_proposal(h, h.scope.copy)
        self.assertEqual(result['reason'], 'review_changed_or_expired')
        self.assertNotIn('consume', h.calls)

    def test_no_receipt_replay_across_sources_or_projects(self):
        h = self.host
        self.flow.review_proposal(h, h.scope.copy)
        stale = next(iter(h.ledger.values())).copy()
        for change in (dict(source_platform='tableau'), dict(engagement_id='other'),
                       dict(target_sha256='f'*64), dict(revision='2')):
            scope = dict(h.scope, **change)
            flow = chat.MigrationReview(scope['source_platform'], ROUTES)
            self.assertEqual(flow.resume_review(h, scope.copy)['reason'], 'review_not_recorded')
        h.ledger[chat.digest(h.scope)] = dict(stale, proposal_sha256='f'*64)
        self.assertEqual(self.flow.review_proposal(h, h.scope.copy)['reason'], 'reconcile_host_receipt')
        self.assertEqual(h.calls.count('present'), 1)

    def test_lost_acknowledgment_reconciles_without_retry(self):
        h = self.host
        consume = h.verify_and_consume_migration_review

        def lost(claim):
            consume(claim)
            raise TimeoutError('synthetic-confidential')

        with patch.object(h, 'verify_and_consume_migration_review', side_effect=lost):
            pending = self.flow.review_proposal(h, h.scope.copy)
            self.check_safe(pending)
            self.assertEqual(pending['status'], 'review_pending')
            result = self.flow.resume_review(h, h.scope.copy)
        self.assertEqual(result['status'], 'review_already_recorded')
        self.assertEqual(h.calls.count('consume'), 1)

    def test_ambiguous_or_private_host_state_stays_private(self):
        h = self.host
        h.state = 'synthetic-confidential'
        self.assertEqual(self.flow.review_status(h, h.scope.copy)['status'], 'review_verification_required')
        result = self.flow.review_proposal(h, h.scope.copy)
        self.check_safe(result)
        self.assertEqual(result['reason'], 'review_verification_required')
        self.assertEqual(h.calls, ['inspect', 'inspect'])


if __name__ == '__main__':
    unittest.main()
