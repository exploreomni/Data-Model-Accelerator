"""Rehearse branch recovery from both trusted checkouts with in-memory host fixtures."""
import argparse
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

TESTS = Path(__file__).resolve().parent
DMA = TESTS.parent / 'skills/data-model-accelerator/scripts'
sys.path[:0] = [str(TESTS), str(DMA)]
import accelerator_start as dma
import test_looker_branch_check as check
import test_looker_branch_review as review


def load_entry(root):
    # The caller explicitly selects a reviewed checkout. Never import from
    # discovery results, project records or the host's installed copies.
    scripts = root.resolve(strict=True) / 'skills/omni-artifact-accelerator/scripts'
    for name in ('accelerator_start.py', 'accelerator_setup.py', 'windows_files.py'):
        path = scripts / name
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError('Use the original reviewed checkout.')
    path = scripts / 'accelerator_start.py'
    if path.read_text(encoding='utf-8') != (DMA / path.name).read_text(encoding='utf-8'):
        raise ValueError('Select matching launcher versions.')
    spec = importlib.util.spec_from_file_location('paired_oaa_start', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SyntheticHost:
    """Only the host reconstructs scope. The launcher receives no project data."""
    def __init__(self, route):
        self.route = route
        self.comparison = route == 'check_saved_branch'
        if self.comparison:
            self.vault = check.Vault(*check.H.setup({'label': 'Display only'}))
            self.reply = self.vault.send
        else:
            self.vault = review.Host()
            self.reply = review.wire.Fixture()
            self.reply.shared['branches'][0]['createdById'] = 'creator'
        self.vault.approve = False
        self.saved = self.vault.read('project', 'active')
        self.methods = []
        self.fresh = None

    def transport(self, request, timeout):
        self.methods.append(request.get_method())
        if request.get_method() != 'GET' or request.has_header('Authorization'):
            raise AssertionError('Only simulated unauthenticated reads are expected.')
        return self.reply(request, timeout)

    def session(self):
        if self.comparison:
            return check.GuidedBranchCheck(self.vault, self.vault.register, transport=self.transport)
        return review.GuidedBranchReview(self.vault, transport=self.transport)

    def reconnect(self, route):
        current = self.vault.read('project', 'active')
        # Only the session lifetime may change. Check the entire private
        # project, including principal, account, route, branch and evidence.
        current.update(issued_at=self.saved['issued_at'], expires_at=self.saved['expires_at'])
        if route != self.route or current != self.saved:
            return None
        now = int(time.time())
        self.vault.project.update(issued_at=now, expires_at=now + 3600)
        self.fresh = self.session()
        self.fresh.step = Mock(wraps=self.fresh.step)
        return self.fresh


class BranchRecoveryJourney(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(prefix='b')
        cls.addClassCleanup(folder.cleanup)
        work = Path(folder.name).resolve()
        cls.entries = []
        for launcher, peer in ((dma, cls.oaa), (cls.oaa, dma)):
            companion = Path(peer.__file__).parents[2]
            for comparison in (True, False):
                entry = launcher.start('resume', host='codex', companion_root=companion, work_parent=work,
                                      check_branch=comparison, review_branches=not comparison)
                step = launcher.branch_check_step if comparison else launcher.branch_review_step
                route = 'check_saved_branch' if comparison else 'review_migration_branches'
                cls.entries.append((launcher, entry, step, route))

    def setUp(self):
        for target in ('api_setup.setup_action', 'looker_wave_client.credentials', 'looker_wave_client.build_opener'):
            guard = patch(target, side_effect=AssertionError('Offline fixtures only.'))
            blocked = guard.start()
            self.addCleanup(guard.stop)
            self.addCleanup(blocked.assert_not_called)

    def assert_safe(self, reply, action):
        self.assertEqual(reply['next_action'], action)
        for field in ('authorizes_read', 'authorizes_write', 'release_approved'):
            self.assertIs(reply[field], False)
        for private in ('private fixture', 'lead-evidence', 'instance_url', 'scoped', 'wave-9', 'omniapp.co'):
            self.assertNotIn(private, json.dumps(reply))

    def exercise(self, *, expired):
        for launcher, entry, step, route in self.entries:
            with self.subTest(launcher=launcher.__name__, route=route):
                self.assertEqual(entry['next_action'], route)
                self.assertFalse(entry['authorizes_read'] or entry['authorizes_write'] or entry['created_project'])
                host = SyntheticHost(route)
                ask = 'review_metadata' if host.comparison else 'review_inventory'
                old = host.session() if expired else None
                if expired:
                    self.assert_safe(step(entry, old), ask)
                    host.vault.project['expires_at'] = 1
                before = deepcopy(host.vault.recorded)
                pending = step(entry, old, 'review') if expired else step(entry, None)
                self.assert_safe(pending, 'review_pending')
                self.assertEqual(pending['reason'], 'session_expired' if expired else 'service_unavailable')
                self.assertEqual(host.vault.recorded, before)
                reconnect = Mock(wraps=host.reconnect)
                result = launcher.branch_recovery_step(entry, pending, 'Use an approved connection', reconnect=reconnect)
                self.assert_safe(result, 'confirm_branch_scope')
                reconnect.assert_called_once_with(route)
                self.assertIsNot(host.fresh, old)
                host.fresh.step.assert_not_called()
                self.assertEqual(host.vault.reviews, [])
                self.assertEqual(host.methods, [])

                # Explicit fresh request, denial, then a separate request and lead decision.
                self.assert_safe(step(entry, host.fresh), ask)
                denied = step(entry, host.fresh, 'review')
                self.assert_safe(denied, 'review_pending' if host.comparison else 'review_inventory')
                self.assertNotIn('recovery', denied)
                self.assert_safe(step(entry, host.fresh), ask)
                self.assertEqual(host.methods, [])
                host.vault.approve = True
                done = step(entry, host.fresh, 'review')
                self.assert_safe(done, 'comparison_complete' if host.comparison else 'review_branches')
                self.assertEqual(host.vault.reviews, ['metadata' if host.comparison else 'branch_inventory'] * 2)
                self.assertTrue(host.methods)
                self.assertEqual(set(host.methods), {'GET'})
                self.assertFalse(host.vault.operator.queries)
                self.assertFalse(any(kind in ('branch_ticket', 'branch_attempt') for kind, _ in host.vault.recorded))

    def test_missing_service_requires_fresh_request_and_read_approval(self):
        self.exercise(expired=False)

    def test_expired_session_does_not_replay_pending_review(self):
        self.exercise(expired=True)

    def test_host_refuses_changed_project_account_or_branch(self):
        for launcher, entry, step, route in self.entries:
            for field in ('engagement_id', 'principal_id', 'connection_id', 'branch_id'):
                with self.subTest(launcher=launcher.__name__, route=route, field=field):
                    host = SyntheticHost(route)
                    pending = step(entry, None)
                    project = host.vault.project
                    (project['target'] if field == 'branch_id' else project)[field] = 'other'
                    reconnect = Mock(wraps=host.reconnect)
                    held = launcher.branch_recovery_step(entry, pending, 'Use an approved connection', reconnect=reconnect)
                    reconnect.assert_called_once_with(route)
                    self.assert_safe(held, 'review_pending')
                    self.assertEqual(held['reason'], 'connection_unverified')
                    self.assertIsNone(host.fresh)
                    self.assertFalse(host.methods or host.vault.reviews)

    def test_failed_reconnection_only_offers_private_draft_or_pause(self):
        for launcher, entry, step, route in self.entries:
            with self.subTest(launcher=launcher.__name__, route=route):
                host = SyntheticHost(route)
                host.vault.project['expires_at'] = 1
                before = deepcopy(host.vault.recorded)
                pending = step(entry, host.session())
                self.assertEqual(pending['reason'], 'session_expired')
                reconnect = Mock(side_effect=RuntimeError('private fixture'))
                recover = launcher.branch_recovery_step
                held = recover(entry, pending, 'Use an approved connection', reconnect=reconnect)
                self.assert_safe(held, 'review_pending')
                self.assertEqual(held['choices'], ['Prepare a lead handoff', 'Save and pause'])
                draft = recover(entry, held, 'Prepare a lead handoff')
                self.assert_safe(draft, 'show_branch_handoff')
                self.assertIs(draft['sent'], False)
                self.assert_safe(recover(entry, held, 'Save and pause'), 'paused')
                reconnect.assert_called_once_with(route)
                self.assertEqual(host.vault.recorded, before)
                self.assertFalse(host.methods or host.vault.reviews)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--oaa-checkout', required=True, type=Path)
    BranchRecoveryJourney.oaa = load_entry(parser.parse_args().oaa_checkout)
    unittest.main(argv=[sys.argv[0]], verbosity=2)
