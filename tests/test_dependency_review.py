"""Offline policy tests. All artifact metadata and operator responses are synthetic."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import importlib.util
import json
from pathlib import Path
import re
import unittest
from unittest.mock import Mock


ROOT = Path(__file__).resolve().parents[1]
SKILL = next((ROOT / 'skills').glob('*-accelerator'))
SCRIPTS = SKILL / 'scripts'


def load(name):
    spec = importlib.util.spec_from_file_location('_test_' + name, SCRIPTS / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gate = load('dependency_review')
start = load('accelerator_start')


class DependencyReview(unittest.TestCase):
    def setUp(self):
        self.scope = dict(action='import', context_sha256=gate.digest('synthetic-context'), packages=[
            dict(name=name, source='https://example.invalid/' + name, version='1.2.3', sha256=gate.digest(name))
            for name in ['direct', 'transitive', 'bundled-native']])
        now = datetime.now(timezone.utc)
        self.past = (now - timedelta(minutes=1)).isoformat()
        self.future = (now + timedelta(minutes=1)).isoformat()
        self.review = dict(scope_sha256=gate.digest(self.scope), reviewed_at=self.past, expires_at=self.future,
                           open_advisories=0, verdict='cleared', evidence={k: gate.digest(k) for k in gate.EVIDENCE})
        self.host = Mock()
        self.host.dependency_review.return_value = self.review
        self.host.measured_dependencies.return_value = [x['sha256'] for x in self.scope['packages']]
        self.host.authorize_dependency.side_effect = lambda binding: dict(
            binding, decision='approved', reference='operator-1', expires_at=self.future)

    def held(self, scope=None):
        result = start.dependency_step(self.scope if scope is None else scope, host=self.host)
        self.assertEqual(result['status'], 'held')
        self.assertFalse(result['execution_authorized'] or result['installs_dependencies'])
        return result

    def test_all_entries_and_specialists_preserve_the_same_rule(self):
        paths = [ROOT / 'AGENTS.md', ROOT / 'CLAUDE.md', SKILL / 'references/start-omni.md']
        paths.extend((ROOT / '.cursor/rules').glob('*.mdc'))
        paths.extend((ROOT / 'skills').glob('*/SKILL.md'))
        for path in paths:
            with self.subTest(path=path):
                text = path.read_text(encoding='utf-8')
                self.assertIn(gate.RULE, text)
                match = re.search(r'\[Dependency vetting\]\(([^)]+)\)', text)
                self.assertIsNotNone(match)
                self.assertEqual((path.parent / match[1]).resolve(), SKILL / 'references/dependency-vetting.md')
        if SKILL.name == 'data-model-accelerator':
            self.assertIn(gate.RULE, load('diagnostic_policy').SPECIALIST_RULE)
        else:
            self.assertEqual(load('analyst_project').DEPENDENCY_RULE, gate.RULE)

    def test_onboarding_stays_neutral_and_grants_no_installation(self):
        for intent in ('welcome', 'migration', 'pre-migration-refactor', 'refactor', 'net-new', 'repair', 'resume'):
            with self.subTest(intent=intent):
                result = start.start(intent)
                self.assertFalse(result['authorizes_write'] or result['agents_dispatched'])
                policy = result['setup']['dependency_policy']
                self.assertEqual(policy['rule'], gate.RULE)
                self.assertFalse(policy['install_authorized'] or policy['execution_authorized'])

    def test_exact_fresh_review_and_approval_are_both_needed(self):
        for action in gate.ACTIONS:
            with self.subTest(action=action):
                self.scope['action'] = action
                self.review['scope_sha256'] = gate.digest(self.scope)
                self.host.reset_mock()
                reply = start.dependency_step(self.scope, host=self.host)
                self.assertEqual(reply['status'], 'verified')
                self.assertFalse(reply['execution_authorized'] or reply['installs_dependencies'])
                self.assertNotIn('example.invalid', json.dumps(reply))
                self.host.authorize_dependency.assert_called_once_with(dict(
                    scope_sha256=gate.digest(self.scope), review_sha256=gate.digest(self.review)))
                self.assertEqual(self.host.measured_dependencies.called, action not in ('acquire', 'add', 'update'))

    def test_reader_use_requires_independent_need_before_scope_review(self):
        for action in ('acquire', 'install', 'import'):
            for purpose, names in [
                ('disclosure-pdf', ['PyPDF']), ('disclosure-png', ['PyPNG']),
                ('disclosure-jpeg', ['simplejpeg', 'numpy']), ('training-guide', ['pypdf']),
                ('numeric-analysis', ['pandas', 'numpy']),
            ]:
                with self.subTest(action=action, purpose=purpose):
                    self.scope.update(action=action, packages=[
                        dict(name=n, version='1.0', source='https://example.invalid/' + n, sha256=gate.digest(n))
                        for n in names])
                    key = gate.digest(self.scope)
                    self.review['scope_sha256'] = key
                    self.host.measured_dependencies.return_value = [x['sha256'] for x in self.scope['packages']]
                    self.host.reset_mock()
                    for invalid in (None, True, dict(scope_sha256='0'*64, purpose=purpose),
                                    dict(scope_sha256=key, purpose='onboarding')):
                        self.host.dependency_need.return_value = invalid
                        self.assertEqual(self.held()['reason'], 'optional_dependency_not_requested')
                    self.host.dependency_review.assert_not_called()
                    self.host.authorize_dependency.assert_not_called()
                    self.host.dependency_need.return_value = dict(scope_sha256=key, purpose=purpose)
                    self.assertEqual(start.dependency_step(self.scope, host=self.host)['status'], 'verified')
                    self.host.authorize_dependency.assert_called_once()

    def test_reader_requests_cannot_bundle_unrelated_or_partial_deps(self):
        for purpose, names in [('disclosure-png', ['pypng', 'numpy']),
                               ('disclosure-jpeg', ['simplejpeg']),
                               ('disclosure-pdf', ['pypdf', 'pypng']),
                               ('numeric-analysis', ['numpy', 'simplejpeg']),
                               ('training-guide', ['pypdf', 'PYPDF'])]:
            self.scope.update(action='install', packages=[
                dict(name=n, version='1.0', source='https://example.invalid/' + n, sha256=gate.digest(n))
                for n in names])
            self.host.dependency_need.return_value = dict(scope_sha256=gate.digest(self.scope), purpose=purpose)
            self.held()
        self.host.authorize_dependency.assert_not_called()

    def test_no_reader_bootstrap_even_with_ambient_packages(self):
        import sys
        from unittest.mock import patch
        watched = {'png', 'numpy', 'pypdf', 'simplejpeg'}
        seen = []
        import builtins
        original = builtins.__import__

        def track(name, *args, **kwargs):
            if name.split('.')[0] in watched:
                seen.append(name)
                raise AssertionError(name)
            return original(name, *args, **kwargs)

        with patch.dict(sys.modules, {name: None for name in watched}), patch('builtins.__import__', track):
            for intent in start.INTENTS:
                result = start.start(intent)
                self.assertFalse(result['authorizes_write'])
                self.assertFalse(any(name in json.dumps(result).lower() for name in ('pypdf', 'pypng', 'simplejpeg', 'numpy')))
        self.assertEqual(seen, [])

    def test_request_cannot_supply_its_own_approval_or_unpinned_code(self):
        self.assertEqual(start.dependency_step(self.scope)['status'], 'held')
        self.held(dict(self.scope, approved=True))
        for patch in (dict(version='latest'), dict(version='1.*'), dict(version='>=1.0'),
                      dict(sha256='x'), dict(source='https://user:password@example.invalid/pkg'),
                      dict(source='http://example.invalid/pkg'), dict(source='https://example.invalid/pkg?token=x')):
            self.held(dict(self.scope, packages=[dict(self.scope['packages'][0], **patch)]))
        self.host.dependency_review.assert_not_called()

    def test_review_cannot_be_replayed_after_changes(self):
        for patch in (dict(action='install'), dict(context_sha256=gate.digest('other')),
                      dict(packages=self.scope['packages'][:-1])):
            self.held(dict(self.scope, **patch))
        for key, value in [('version', '1.2.4'), ('sha256', 'd' * 64), ('source', 'https://example.invalid/new')]:
            changed = deepcopy(self.scope)
            changed['packages'][-1][key] = value
            self.held(changed)
        self.host.authorize_dependency.assert_not_called()

    def test_missing_dated_evidence_and_open_findings_block(self):
        self.assertEqual(set(gate.EVIDENCE), {'reuse', 'license', 'provenance', 'advisories',
                                              'permissions', 'transitive', 'bundled'})
        for key in gate.EVIDENCE:
            review = deepcopy(self.review)
            del review['evidence'][key]
            self.host.dependency_review.return_value = review
            self.held()
        for patch in (dict(unrecognized='unsafe'), dict(reviewed_at=self.future), dict(expires_at=self.past), dict(expires_at='invalid'),
                      dict(verdict='pending'), dict(open_advisories=1), dict(open_advisories=False)):
            self.host.dependency_review.return_value = dict(self.review, **patch)
            self.held()
        self.host.authorize_dependency.assert_not_called()

    def test_changed_or_unmeasured_artifact_blocks_before_consent(self):
        measured = self.host.measured_dependencies.return_value
        for pins in ([], None, measured[::-1], measured[:-1] + ['0' * 64]):
            self.host.measured_dependencies.return_value = pins
            self.assertEqual(self.held()['reason'], 'dependency_bytes_changed')
        self.host.authorize_dependency.assert_not_called()

    def test_denied_expired_forged_and_stale_grants_block(self):
        valid = self.host.authorize_dependency.side_effect
        for patch in (dict(reference=''), dict(expires_at=self.past), dict(decision='declined'),
                      dict(review_sha256='c' * 64), dict(scope_sha256='d' * 64)):
            self.host.authorize_dependency.side_effect = lambda binding: dict(valid(binding), **patch)
            self.held()
        def changed(binding):
            self.review['evidence']['advisories'] = '1' * 64
            return valid(binding)
        self.host.authorize_dependency.side_effect = changed
        self.held()

    def test_host_errors_do_not_leak(self):
        self.host.dependency_review.side_effect = ValueError('private details')
        self.assertNotIn('private details', json.dumps(self.held()))


if __name__ == '__main__':
    unittest.main()
