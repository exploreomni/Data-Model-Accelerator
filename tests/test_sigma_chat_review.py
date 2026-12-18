"""Synthetic in-process host. No converter, terminal, network, credential or target access."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'skills/data-model-accelerator/scripts'


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


chat = load(SCRIPTS / 'sigma_chat_review.py')
SCOPE = {'engagement_id': 'fixture-1', 'route': chat.ROUTES[0], 'source_sha256': 'a' * 64,
         'target_sha256': 'b' * 64, 'scope_sha256': 'c' * 64}


class Host:
    def __init__(self, decision='accept'):
        self.decision = decision
        self.shown, self.spent = [], set()
        self.proposal = {'schema_version': 'sigma-prepush-build.v1', 'route': SCOPE['route'],
                         'files': {'example.sql': "SELECT 'café'"}, 'production_ready': False,
                         'target_write_authority': False}
        self.state = {'operation': chat.PROTOCOL, 'qualified': True, 'revoked': False,
                      'converter_sha256': 'd' * 64, 'revision': 'r1', 'reviewer_ref': 'private-reviewer'}
        self.change_answer, self.change_proof = {}, {}

    def qualify_sigma_review(self, policy):
        pins = {k: policy['scope'][k] for k in ('source_sha256', 'target_sha256', 'route')}
        return {**pins, 'binding_sha256': chat.digest(policy), 'proposal': deepcopy(self.proposal),
                'proposal_sha256': chat.digest(self.proposal), **self.state}

    def present_sigma_review(self, challenge, proposal):
        self.shown.append((challenge, proposal))
        self.event = {'binding_sha256': chat.digest(challenge), 'displayed_sha256': chat.digest(proposal),
                      'reviewer_ref': self.state['reviewer_ref'], 'nonce': challenge['nonce'],
                      'decision': self.decision, 'receipt_ref': 'private-event-' + challenge['nonce']}
        return {**self.event, **self.change_answer}

    def verify_and_consume_sigma_review(self, claim):
        nonce = claim['challenge']['nonce']
        if nonce in self.spent or claim['receipt'] != self.event or self.state['revoked']:
            return None
        self.spent.add(nonce)
        return {'binding_sha256': chat.digest(claim), 'verified': True, 'consumed': True, 'revoked': False,
                **self.change_proof}


class Review(unittest.TestCase):
    def pending(self, host):
        result = chat.review_proposal(host, SCOPE.copy)
        self.assertEqual(result['status'], 'review_pending')
        self.assertNotIn('receipt_sha256', result)
        self.assertFalse(result['target_write_authority'])

    def test_decisions_come_only_from_host_and_never_confer_authority(self):
        for choice, expected in chat.DECISIONS.items():
            host = Host(choice)
            result = chat.review_proposal(host, SCOPE.copy)
            self.assertEqual(result['status'], expected)
            self.assertEqual(result['proposal_sha256'], chat.digest(host.shown[0][1]))
            self.assertEqual(host.spent, {host.shown[0][0]['nonce']})
            self.assertEqual(result['receipt_sha256'], chat.digest(host.event))
            self.assertFalse(any(result[k] for k in ('package_verified', 'migration_accepted', 'target_write_authority')))
            self.assertNotIn('private-', json.dumps(result))
        with self.assertRaises(TypeError):
            chat.review_proposal(Host(), SCOPE.copy, decision='accept')

    def test_missing_host_legacy_converter_or_bad_pin_never_prompts(self):
        for host in (None, {'approved': True}, object()):
            self.pending(host)
        for key, value in [('operation', 'legacy'), ('qualified', 1), ('revoked', True),
                           ('binding_sha256', 'f' * 64), ('reviewer_ref', ''), ('revision', ''),
                           ('source_sha256', 'b' * 64), ('target_sha256', 'a' * 64),
                           ('route', chat.ROUTES[1]), ('proposal_sha256', 'a' * 64)]:
            host = Host()
            host.state[key] = value
            self.pending(host)
            self.assertFalse(host.shown)
        host = Host()
        host.proposal['target_write_authority'] = True
        self.pending(host)
        self.assertFalse(host.shown)

    def test_warehouse_choice_is_explicit_and_reuse_stays_separate(self):
        host = Host()
        host.proposal['route'] = 'warehouse_first_refactor'
        route = lambda: dict(SCOPE, route=host.proposal['route'])
        self.assertEqual(chat.review_proposal(host, route)['status'], 'proposal_accepted')
        for choice in ('reuse_existing', 'unselected', None):
            host.proposal['route'] = choice
            self.assertEqual(chat.review_proposal(host, route)['status'], 'review_pending')
        self.assertEqual(len(host.shown), 1)

    def test_invalid_display_reviewer_decision_or_forged_event(self):
        for key, value in [('nonce', 'stale'), ('displayed_sha256', '0' * 64), ('reviewer_ref', 'other'),
                           ('decision', 'approve'), ('decision', 'accept'), ('receipt_ref', 'invented')]:
            host = Host('reject')
            host.change_answer[key] = value
            self.pending(host)
            self.assertFalse(host.spent)

    def test_changed_converter_proposal_or_scope_during_display(self):
        for key, value in [('revision', 'r2'), ('revoked', True), ('reviewer_ref', 'different'),
                           ('converter_sha256', '1' * 64), ('target_sha256', '1' * 64)]:
            host = Host()
            def display(*args):
                event = Host.present_sigma_review(host, *args)
                host.state[key] = value
                return event
            host.present_sigma_review = display
            self.pending(host)
            self.assertFalse(host.spent)
        host = Host()
        def swap_proposal(*args):
            event = Host.present_sigma_review(host, *args)
            host.proposal['files']['example.sql'] = 'SELECT 2'
            return event
        host.present_sigma_review = swap_proposal
        self.pending(host)
        self.assertFalse(host.spent)
        host = Host()
        def changed():
            if host.shown:
                return dict(SCOPE, route=chat.ROUTES[1])
            return SCOPE.copy()
        self.assertEqual(chat.review_proposal(host, changed)['status'], 'review_pending')
        self.assertFalse(host.spent)

    def test_receipt_expiry_replay_and_revocation(self):
        host = Host()
        with patch.object(chat.time, 'time', side_effect=[100, 101, 700]):
            self.pending(host)
        self.assertEqual(len(host.shown), 1)
        self.assertFalse(host.spent)
        with patch.object(chat.secrets, 'token_hex', return_value='a' * 64):
            self.assertEqual(chat.review_proposal(host, SCOPE.copy)['status'], 'proposal_accepted')
            self.pending(host)  # Host ledger also protects against a repeated nonce.
        self.assertEqual(len(host.spent), 1)
        host.change_answer = host.event.copy()
        self.pending(host)  # A previous event cannot answer a new challenge.
        for key, value in [('binding_sha256', 'f' * 64), ('verified', 1), ('consumed', False),
                           ('revoked', True), ('target_write_authority', True)]:
            host = Host()
            host.change_proof[key] = value
            self.pending(host)

    def test_cancel_and_unknown_receipt_do_not_retry_or_leak(self):
        host = Host()
        with patch.object(host, 'present_sigma_review', return_value=None):
            self.pending(host)
            self.assertFalse(host.spent)
        with patch.object(host, 'verify_and_consume_sigma_review', side_effect=TimeoutError('private-material')) as verify:
            result = chat.review_proposal(host, SCOPE.copy)
            self.assertEqual(result['status'], 'review_pending')
            self.assertNotIn('private-material', str(result))
            verify.assert_called_once()


if __name__ == '__main__':
    unittest.main()
