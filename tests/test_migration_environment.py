"""Offline migration credential guidance and session guards for both accelerators."""
from contextlib import redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / 'skills/data-model-accelerator/scripts/api_setup.py'
spec = importlib.util.spec_from_file_location('environment_setup', SCRIPT)
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)

ARGS = ['--provider', 'sigma', '--profile', 'shop', '--origin', 'https://shop.example.invalid']
PRIVATE = 'fixture-private-value'


class MigrationEnvironment(unittest.TestCase):
    def setUp(self):
        self.process = self.mock('os', SimpleNamespace(environ={}))
        self.system = self.mock('sys', SimpleNamespace(platform='linux'))
        self.forbidden = [self.mock(name) for name in (
            '_directory', '_read', '_create', '_open_editor', '_template', 'credentials')]

    def mock(self, name, *values):
        patcher = patch.object(setup, name, *values)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def tearDown(self):
        for method in self.forbidden:
            method.assert_not_called()

    def command(self, action, *args):
        result = io.StringIO()
        with redirect_stdout(result):
            status = setup.main([action, *ARGS, *args])
        self.assertEqual(status, 0 if action == 'plan' else 2)
        self.assertNotIn(PRIVATE, result.getvalue())
        response = json.loads(result.getvalue())
        for key in ('credentials_checked', 'access_verified', 'query_authorized', 'write_authorized'):
            self.assertFalse(response[key])
        if action != 'plan':
            self.assertEqual(response['status'], 'local_session_required')
        return response

    def assert_managed(self, result, expected):
        self.assertEqual(result['environment'], expected)
        self.assertEqual(result['methods'], ['host_secret_store'])
        self.assertIn('export', result['message'])
        self.assertNotIn(PRIVATE, str(result))
        self.assertNotIn('.env', result['message'])

    def test_ambiguous_host_never_implies_local_access(self):
        self.process.environ = {'CLAUDECODE': '1', 'TERM': 'xterm', 'HOME': PRIVATE}
        for platform in ('darwin', 'win32', 'linux'):
            self.system.platform = platform
            self.assert_managed(setup.migration_environment(), 'unknown')
        self.assert_managed(self.command('plan'), 'unknown')

    def test_explicit_and_detected_desktops_offer_local_options(self):
        for platform, terminal in [('win32', {'SESSIONNAME': 'Console'}),
                                   ('darwin', {'TERM_PROGRAM': 'Apple_Terminal'})]:
            self.system.platform = platform
            self.process.environ = dict(terminal, CLAUDE_CODE_REMOTE='false')
            expected = setup.migration_environment('local')
            self.assertEqual(setup.migration_environment(), expected)
            self.assertEqual(expected['environment'], 'local')
            self.assertEqual(expected['methods'], ['host_secret_store', 'masked_local_prompt', 'private_env'])
            self.assertEqual(self.command('plan', '--environment', 'local')['methods'], expected['methods'])

    def test_cloud_signals_override_a_local_claim(self):
        self.system.platform = 'darwin'
        for marker in ('CLAUDE_CODE_REMOTE', 'CLAUDE_CODE_REMOTE_ENVIRONMENT_TYPE',
                       'CLAUDE_CODE_REMOTE_SESSION_ID', 'CODESPACES', 'CODEX_CLOUD'):
            self.process.environ = {marker: PRIVATE, 'TERM_PROGRAM': 'iTerm.app'}
            self.assert_managed(setup.migration_environment(), 'cloud')
            self.assert_managed(self.command('plan', '--environment', 'local'), 'cloud')
            self.assert_managed(self.command('prepare', '--open-local'), 'cloud')
            self.assert_managed(self.command('prepare', '--prompt-local', '--environment', 'local'), 'cloud')
            self.assert_managed(self.command('check'), 'cloud')

    def test_restricted_sessions_block_before_any_profile_access(self):
        for signal in ('SSH_CONNECTION', 'SSH_TTY', 'SSH_CLIENT', 'REMOTE_CONTAINERS',
                       'VSCODE_AGENT_FOLDER', 'CI', 'SESSIONNAME'):
            self.process.environ = {signal: 'RDP-' + PRIVATE}
            self.assert_managed(setup.migration_environment('local'), 'restricted')
            self.assert_managed(self.command('prepare'), 'restricted')
            self.assert_managed(self.command('check', '--environment', 'local'), 'restricted')

    def test_reported_environment_survives_a_clean_process(self):
        self.system.platform = 'win32'
        self.process.environ = {'SESSIONNAME': 'Console'}
        for mode in ('unknown', 'cloud', 'restricted'):
            for action in ('plan', 'prepare', 'check'):
                self.assert_managed(self.command(action, '--environment', mode), mode)
            with self.assertRaisesRegex(setup.SetupError, 'local_session_required'):
                setup.prepare('sigma', 'shop', ARGS[-1], environment=mode, open_local=True)

    def test_explicit_auto_requires_current_host_evidence(self):
        self.assert_managed(self.command('prepare', '--environment', 'auto', '--open-local'), 'unknown')
        self.assert_managed(self.command('prepare', '--environment', 'auto', '--prompt-local'), 'unknown')
        self.assert_managed(self.command('check', '--environment', 'auto'), 'unknown')

    def test_detector_does_not_enumerate_environment_or_inspect_credentials(self):
        class Signals(dict):
            def __iter__(self):
                raise AssertionError('environment enumeration')

            def get(self, key, default=None):
                if key in ('SIGMA_CLIENT_SECRET', 'OMNI_API_TOKEN'):
                    raise AssertionError('credential inspected')
                return super().get(key, default)

        self.process.environ = Signals(SIGMA_CLIENT_SECRET=PRIVATE, OMNI_API_TOKEN=PRIVATE)
        self.assert_managed(setup.migration_environment(), 'unknown')
        with self.assertRaisesRegex(setup.SetupError, '^invalid_environment$'):
            setup.migration_environment(PRIVATE)

    def test_a_previous_local_plan_cannot_override_a_changed_session(self):
        self.assertEqual(self.command('plan', '--environment', 'local')['environment'], 'local')
        self.process.environ['CLAUDE_CODE_REMOTE'] = 'true'
        self.assert_managed(self.command('prepare', '--environment', 'local'), 'cloud')
        self.assert_managed(self.command('check', '--environment', 'local'), 'cloud')


if __name__ == '__main__':
    unittest.main()
