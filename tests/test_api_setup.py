"""Offline local-profile lifecycle. No real credentials, process launches or network."""
from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path, PureWindowsPath
import stat
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / 'skills/data-model-accelerator/scripts/api_setup.py'
spec = importlib.util.spec_from_file_location('fixture_api_setup', SCRIPT)
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)

ORIGIN = 'https://api.example.invalid'
OTHER = 'https://other.example.invalid'
PROFILE = 'test-profile'
CLIENT, SECRET, AMBIENT = 'fixture-client-41', 'fixture-only-XyZ=+', 'ambient-fixture-33'
RAW = f'API_ORIGIN={ORIGIN}\r\nSIGMA_CLIENT_ID={CLIENT}\r\nSIGMA_CLIENT_SECRET={SECRET}\r\n'.encode()


class ProfileLifecycle(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.parent = Path(folder.name).resolve() / 'isolated parent'
        if os.name == 'nt':
            setup._win().mkdir_private(self.parent)
        else:
            self.parent.mkdir(mode=0o700)
        self.root = self.parent / 'profile storage'
        self.path = self.root / 'sigma-test-profile.env'
        self.replace(patch.object(setup, '_directory', return_value=self.root))
        self.launch = self.replace(patch.object(setup.subprocess, 'Popen'))
        self.visible = self.replace(patch.object(setup, '_visible_windows_station', return_value=True))
        self.launch.return_value.wait.return_value = 0
        # No credentials from the machine or remote-session markers enter this fixture.
        env = {k: os.environ[k] for k in ('SYSTEMROOT', 'WINDIR') if k in os.environ}
        env.update(HOME=str(self.parent), SIGMA_CLIENT_SECRET=AMBIENT, EDITOR=AMBIENT, LOCALAPPDATA=str(self.parent))
        self.replace(patch.dict(os.environ, env, clear=True))

    def replace(self, patcher):
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def cli(self, action, *options, provider='sigma', profile=PROFILE, origin=ORIGIN, ok=True):
        cmd = [action, '--environment', 'local', '--provider', provider, '--profile', profile, '--origin', origin, *options]
        before = dict(os.environ)
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), patch.object(sys, 'stdin', None):
            try:
                code = setup.main(cmd)
            except SystemExit as exc:  # argparse rejects malformed arguments
                code = exc.code
        self.assertEqual(dict(os.environ), before)
        for value in (CLIENT, SECRET, AMBIENT, str(self.path)):
            self.assertNotIn(value, out.getvalue() + err.getvalue())
        self.assertEqual(code, 0 if ok else 2)
        if not out.getvalue() and not ok:
            self.assertTrue(err.getvalue())
            return {}
        report = json.loads(out.getvalue())
        for flag in ('access_verified', 'query_authorized', 'write_authorized'):
            self.assertIs(report[flag], False)
        self.assertIs(report['credentials_checked'], action == 'check' and ok)
        self.assertEqual('api_profile' in report, action == 'check' and ok)
        return report

    def save(self, data):
        # Simulate an editor saving via a replacement file. On NTFS this inherits
        # permissions from the real protected folder made by prepare().
        replacement = self.root / 'editor.tmp'
        replacement.write_bytes(data)
        if os.name != 'nt':
            replacement.chmod(0o600)
        os.replace(replacement, self.path)

    def test_plan_is_read_only_and_check_never_uses_ambient_secrets(self):
        plan = self.cli('plan')
        self.assertEqual(plan['status'], 'check_connector_first')
        self.assertEqual(plan['fields'], ['SIGMA_CLIENT_ID', 'SIGMA_CLIENT_SECRET'])
        self.cli('check', ok=False)
        self.cli('plan', '--open-local', ok=False)
        self.cli('check', '--open-local', ok=False)
        self.assertFalse(self.root.exists())
        self.launch.assert_not_called()

    def test_create_once_replacement_bom_crlf_and_retry(self):
        prepared = self.cli('prepare')
        self.assertEqual(prepared['status'], 'template_created')
        self.assertEqual(prepared['next_action'], 'offer_open_private_file')
        if os.name != 'nt':
            self.assertEqual(stat.S_IMODE(self.root.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        template = self.path.read_text(encoding='utf-8')
        self.assertIn('API_ORIGIN=' + ORIGIN, template.splitlines())
        self.assertIn('SIGMA_CLIENT_SECRET=', template.splitlines())
        self.assertNotIn(AMBIENT, template)
        self.cli('check', ok=False)
        self.save(b'\xef\xbb\xbf' + RAW)
        self.assertEqual(self.cli('check')['status'], 'local_values_present')
        existing = self.cli('prepare')
        self.assertEqual(existing['status'], 'existing_preserved')
        self.assertEqual(existing['next_action'], 'check_existing_profile')
        self.assertEqual(self.path.read_bytes(), b'\xef\xbb\xbf' + RAW)
        with self.assertRaises(FileExistsError):
            setup._create(self.root, self.path.name, b'never overwrite')
        self.assertEqual(self.path.read_bytes(), b'\xef\xbb\xbf' + RAW)
        before = dict(os.environ)
        self.assertEqual(setup.credentials('sigma', PROFILE, ORIGIN),
                         {'SIGMA_CLIENT_ID': CLIENT, 'SIGMA_CLIENT_SECRET': SECRET})
        self.save(RAW.replace(SECRET.encode(), b'second-fixture'))
        self.assertEqual(setup.credentials('sigma', PROFILE, ORIGIN)['SIGMA_CLIENT_SECRET'], 'second-fixture')
        self.assertEqual(dict(os.environ), before)
        self.assertEqual(list(self.root.iterdir()), [self.path])
        self.launch.assert_not_called()

    def test_local_editor_uses_fixed_executable_clean_env_and_no_shell(self):
        self.cli('prepare')
        self.save(RAW)
        with patch.object(sys, 'platform', sys.platform if os.name == 'nt' else 'darwin'):
            self.assertEqual(self.cli('prepare', '--open-local')['status'], 'existing_preserved')
            self.launch.assert_called_once()
            args, options = self.launch.call_args
            command, = args
            self.assertEqual(command[-1], str(self.path))
            if os.name == 'nt':
                self.assertTrue(Path(command[0]).is_absolute())
                self.assertEqual(Path(command[0]).name.lower(), 'notepad.exe')
            else:
                self.assertEqual(command[:-1], ['/usr/bin/open', '-a', '/System/Applications/TextEdit.app'])
            self.assertIs(options['shell'], False)
            self.assertNotIn('EDITOR', options['env'])
            for key in ('stdin', 'stdout', 'stderr'):
                self.assertEqual(options[key], setup.subprocess.DEVNULL)
            for value in (CLIENT, SECRET, AMBIENT):
                self.assertNotIn(value, repr(self.launch.call_args))
            if os.name != 'nt':
                self.launch.return_value.wait.return_value = 1
                self.assertEqual(self.cli('prepare', '--open-local', ok=False)['status'], 'editor_unavailable')
            self.launch.side_effect = OSError(SECRET)
            self.cli('prepare', '--open-local', ok=False)
        self.assertEqual(self.path.read_bytes(), RAW)

    def test_remote_markers_block_even_explicit_local_requests(self):
        for remote in ('SSH_CONNECTION', 'CI', 'VSCODE_AGENT_FOLDER', 'CODESPACES'):
            with self.subTest(remote=remote), patch.dict(os.environ, {remote: '1'}):
                for flags in ([], ['--open-local']):
                    report = self.cli('prepare', *flags, ok=False)
                    self.assertEqual(report['status'], 'local_session_required')
                    self.assertEqual(report['next_action'], 'offer_managed_or_offline')
                    self.assertNotIn('Open private file', report['choices'])
        self.assertFalse(self.root.exists())
        self.launch.assert_not_called()

    def test_in_process_actions_match_cli_without_input_or_secret_output(self):
        def action(step, **options):
            with patch.object(sys, 'stdin', None), redirect_stdout(io.StringIO()) as out, \
                    redirect_stderr(io.StringIO()) as err:
                result = setup.setup_action(step, 'sigma', PROFILE, ORIGIN, environment='local', **options)
            self.assertEqual(out.getvalue() + err.getvalue(), '')
            for private in (CLIENT, SECRET, AMBIENT, str(self.path)):
                self.assertNotIn(private, json.dumps(result))
            if result['status'] != 'local_values_present':
                self.assertNotIn('api_profile', result)
                self.assertNotIn(ORIGIN, json.dumps(result))
                self.assertNotIn(PROFILE, json.dumps(result))
            return result

        self.assertEqual(action('plan'), self.cli('plan'))
        self.assertFalse(self.root.exists())
        with patch.object(setup, '_editor', return_value=['fixture-editor']):
            opened = action('prepare', open_local=True)
        self.assertEqual(opened['status'], 'template_created')
        self.assertIn('Saved', opened['choices'])
        self.assertFalse(opened['credentials_checked'])
        self.assertEqual(action('check')['next_action'], 'review_existing_profile_locally')
        self.save(RAW)
        verified = action('check')
        self.assertEqual(verified, self.cli('check'))
        self.assertEqual(verified['api_profile'], setup.profile_reference('sigma', PROFILE, ORIGIN))
        self.assertEqual(verified['next_action'], 'verify_selected_identity_and_scope_read_only')
        self.launch.assert_called_once()

    def test_editor_failure_then_retry_reopens_the_same_template(self):
        self.launch.side_effect = OSError(SECRET)
        with patch.object(setup, '_editor', return_value=['fixture-editor']):
            result = self.cli('prepare', '--open-local', ok=False)
            self.assertEqual(result['status'], 'editor_unavailable')
            self.assertEqual(result['next_action'], 'retry_editor_or_use_alternative')
            self.assertIn('Reopen private file', result['choices'])
            self.assertEqual(self.path.read_bytes(), setup._template('sigma', ORIGIN))
            self.launch.side_effect = None
            retry = self.cli('prepare', '--open-local')
        self.assertEqual(retry['status'], 'existing_preserved')
        self.assertEqual(retry['next_action'], 'confirm_editor_visible_save_then_check')
        self.assertEqual(self.launch.call_count, 2)
        self.save(RAW)
        self.cli('check')
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_notepad_failure_and_running_editor_do_not_imply_a_save(self):
        with patch.object(sys, 'platform', 'win32'), patch.object(setup, '_editor', return_value=['notepad.exe']):
            self.launch.return_value.wait.return_value = 1
            self.assertEqual(self.cli('prepare', '--open-local', ok=False)['status'], 'editor_unavailable')
            self.launch.return_value.wait.side_effect = setup.subprocess.TimeoutExpired('notepad', 0.5)
            result = self.cli('prepare', '--open-local')
            self.assertIn('confirm_editor_visible', result['next_action'])
            self.assertIn('Notepad', result['message'])
            self.assertIn('API_ORIGIN', result['message'])
            self.assertIn('The file looks different', result['choices'])
            self.assertFalse(result['credentials_checked'])
            self.launch.return_value.wait.assert_called_with(timeout=0.5)
            self.cli('check', ok=False)

    def test_disposable_editor_save_proof_requires_matching_location_and_content(self):
        spec = importlib.util.spec_from_file_location(
            'marker_probe', Path(__file__).with_name('native_windows_storage_probe.py'))
        probe = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(probe)
        marker = 'a' * 32
        sample = ('Synthetic storage test ' + marker).encode('ascii')
        location = '1' * 64
        for end in (b'\nOK', b'\r\nOK\r\n'):
            probe._verify_save(sample + end, sample, location, location)
            probe._verify_save(b'\xef\xbb\xbf' + sample + end, sample, location, location)
        for raw, actual in ((sample, location), (sample + b'\nOK', '2' * 64), (b'other\nOK', location),
                            (sample + b'\nOK\nextra', location), (sample + b'\xff', location)):
            with self.assertRaises(ValueError):
                probe._verify_save(raw, sample, location, actual)
        for invalid in ('../sample', marker + 'a', ''):
            with self.assertRaises(ValueError):
                probe.observe(None, self.parent, invalid)
        with self.assertRaises(ValueError):
            probe.observe(None, self.parent, marker, create=True, expected_location=location)
        self.launch.assert_not_called()

    def test_windows_chat_launch_uses_system_notepad_without_shell_or_credentials(self):
        import ctypes
        system = self.parent / 'System Folder'
        process = SimpleNamespace(name='nt', environ={'SESSIONNAME': 'Console', 'SIGMA_CLIENT_SECRET': AMBIENT,
                                                    'EDITOR': 'untrusted', 'PATH': 'untrusted'})
        def system_directory(buf, size):
            buf.value = str(system)
            return len(buf.value)
        with patch.object(setup, 'os', process), patch.object(setup, 'sys', SimpleNamespace(platform='win32')), \
                patch.object(ctypes, 'windll', create=True) as win:
            win.kernel32.GetSystemDirectoryW.side_effect = system_directory
            setup._open_editor(self.path)
        self.launch.assert_called_once_with([str(system / 'notepad.exe'), str(self.path)], shell=False,
            env={}, stdin=setup.subprocess.DEVNULL, stdout=setup.subprocess.DEVNULL,
            stderr=setup.subprocess.DEVNULL, close_fds=True)
        self.launch.return_value.wait.assert_called_once_with(timeout=0.5)

    def test_invisible_windows_station_blocks_editor(self):
        self.visible.return_value = False
        with patch.object(setup, 'os', SimpleNamespace(name='nt', environ={})):
            with self.assertRaisesRegex(setup.SetupError, 'editor_unavailable'):
                setup._open_editor(self.path, environment='local')
        self.launch.assert_not_called()

    def test_reopening_preserves_partial_values_bom_crlf_and_custom_edits(self):
        self.cli('prepare')
        original = self.path.read_bytes()
        for data in (original.replace(b'ID=', b'ID=' + CLIENT.encode()),
                     original + b'# hand edited\n', b'\xef\xbb\xbf' + original.replace(b'\n', b'\r\n'), RAW):
            self.save(data)
            with patch.object(setup, '_open_editor') as open_editor:
                result = self.cli('prepare', '--open-local')
            open_editor.assert_called_once_with(self.path, environment='local')
            self.assertEqual(result['status'], 'existing_preserved')
            self.assertEqual(self.path.read_bytes(), data)
            checked = self.cli('check', ok=data == RAW)
            if data != RAW:
                self.assertEqual(checked['status'], 'credentials_incomplete')
                self.assertIn('Reopen private file', checked['choices'])

    def test_denied_editor_does_not_retry_or_replace_existing_values(self):
        self.cli('prepare')
        self.save(RAW)
        self.launch.side_effect = PermissionError(SECRET)
        with patch.object(setup, '_editor', return_value=['fixture-editor']):
            denied = self.cli('prepare', '--open-local', ok=False)
        self.assertEqual(denied['status'], 'editor_denied')
        self.assertEqual(denied['next_action'], 'offer_managed_or_offline')
        self.assertNotIn('Reopen private file', denied['choices'])
        self.launch.assert_called_once()
        self.assertEqual(self.path.read_bytes(), RAW)

    def test_competing_create_never_overwrites_the_saved_file_or_launches_the_editor(self):
        self.cli('prepare')
        self.save(RAW)
        # Simulate a competing save after the existence test but before exclusive creation.
        with patch.object(setup.os.path, 'lexists', return_value=False):
            result = self.cli('prepare', '--open-local', ok=False)
        self.assertEqual(result['next_action'], 'offer_managed_or_offline')
        self.launch.assert_not_called()
        self.assertEqual(self.path.read_bytes(), RAW)

    def test_host_arguments_are_validated_before_any_local_access(self):
        for field, value in [('action', SECRET), ('provider', SECRET), ('profile', '../' + SECRET),
                             ('profile', 'retail-secret-test'), ('profile', 'x' * 44),
                             ('origin', 'https://token.example.invalid'), ('origin', ORIGIN + '?' + SECRET),
                             ('environment', SECRET), ('open_local', SECRET)]:
            request = dict(action='prepare', provider='sigma', profile=PROFILE, origin=ORIGIN, environment='local')
            request[field] = value
            result = setup.setup_action(**request)
            self.assertNotIn(str(value), json.dumps(result))
            self.assertNotIn('api_profile', result)
            self.assertFalse(result['credentials_checked'])
            self.assertEqual(result['next_action'], 'offer_managed_or_offline')
        for alias in ('retail-api_key', 'user_token', 'sk-' + 'demo' * 3):
            with self.assertRaisesRegex(setup.SetupError, '^invalid_profile$'):
                setup.public_profile_reference('sigma', alias, ORIGIN)
        with patch.object(setup, 'credentials', side_effect=setup.SetupError(SECRET)):
            self.assertEqual(self.cli('check', ok=False)['status'], 'local_setup_unavailable')
        self.assertFalse(self.root.exists())
        self.launch.assert_not_called()

    def test_malformed_arguments_never_echo_values(self):
        self.cli('plan', '--token', SECRET, ok=False)
        self.cli('prepare', '--prompt-local', ok=False)  # Removed entry method must stay unavailable.
        self.cli('prepare', provider=SECRET, ok=False)
        self.cli(SECRET, ok=False)
        self.assertFalse(self.root.exists())

    def test_unc_is_rejected_before_any_volume_check(self):
        # Pure paths don't perform any I/O, even if this check regresses.
        unc = PureWindowsPath(r'\\fixture.invalid\storage\private')
        with patch.object(setup, 'os', SimpleNamespace(name='nt', environ={})), patch.object(setup, '_win') as win:
            with self.assertRaises(setup.SetupError):
                setup._safe_location(unc)
            win.assert_not_called()

    def test_invalid_locations_and_binding_do_not_create_any_profile(self):
        for origin in ('http://api.example.invalid', ORIGIN + '/path', ORIGIN + '?' + SECRET,
                       'https://' + SECRET + '@example.invalid', ORIGIN + ':19999'):
            self.cli('prepare', origin=origin, ok=False)
        self.cli('prepare', profile='../wrong', ok=False)
        self.cli('prepare', provider='powerbi', ok=False)
        with patch.dict(os.environ, {'OneDrive': str(self.parent)}):
            self.cli('prepare', ok=False)
        (self.parent / '.git').mkdir()
        self.cli('prepare', ok=False)
        self.assertFalse(self.root.exists())

    def test_origin_mismatch_stops_read_and_editor(self):
        self.cli('prepare')
        self.save(RAW)
        for action, flags in [('check', []), ('prepare', ['--open-local'])]:
            report = self.cli(action, *flags, origin=OTHER, ok=False)
            self.assertEqual(report['status'], 'profile_origin_mismatch')
            self.assertEqual(report['next_action'], 'confirm_profile_and_origin')
        self.assertEqual(self.path.read_bytes(), RAW)
        self.launch.assert_not_called()

    def test_invalid_content_never_leaks_and_can_be_replaced(self):
        self.cli('prepare')
        for invalid in (RAW + b'SIGMA_CLIENT_SECRET=duplicate', RAW + b'LOOKER_ACCESS_TOKEN=wrong',
                        RAW + b'API_ORIGIN=' + ORIGIN.encode(), RAW + b'export KEY=value',
                        RAW.replace(SECRET.encode(), b''), RAW.replace(SECRET.encode(), b'REPLACE_LOCALLY'),
                        RAW.replace(SECRET.encode(), b'Placeholder'), RAW.replace(SECRET.encode(), b'$(shell)'),
                        RAW.replace(SECRET.encode(), b'"quoted"'), RAW + b'\xff', RAW + b'#' * setup.LIMIT):
            self.save(invalid)
            self.cli('check', ok=False)
        self.save(RAW.replace(SECRET.encode(), PROFILE.encode()))
        self.assertEqual(self.cli('check', ok=False)['status'], 'invalid_profile')
        self.save(RAW)
        self.cli('check')

    def test_hard_linked_file_cannot_be_read_or_opened(self):
        self.cli('prepare')
        self.save(RAW)
        os.link(self.path, self.root / 'other')
        self.cli('check', ok=False)
        self.cli('prepare', '--open-local', ok=False)
        self.launch.assert_not_called()

    def test_insecure_profile_storage_is_rejected(self):
        self.cli('prepare')
        self.save(RAW)
        if os.name == 'nt':
            # Replacing the protected directory with an ordinary one must fail,
            # even when the replacement contains a valid, protected leaf.
            self.root.rename(self.parent / 'original')
            self.root.mkdir()
            win = setup._win()
            win.private_write(self.path, RAW)
            self.assertEqual(win.read_path(self.path, len(RAW)), RAW)
            with self.assertRaises(ValueError):
                win.check_private_project(self.root)
            self.cli('check', ok=False)
            self.cli('prepare', '--open-local', ok=False)
            self.launch.assert_not_called()
            return
        for path, mode in ((self.path, 0o640), (self.root, 0o750), (self.parent, 0o770)):
            with self.subTest(mode=mode):
                original = stat.S_IMODE(path.stat().st_mode)
                path.chmod(mode)
                try:
                    self.cli('check', ok=False)
                finally:
                    path.chmod(original)
        self.path.rename(self.root / 'elsewhere')
        self.path.symlink_to('elsewhere')
        self.cli('check', ok=False)
        self.cli('prepare', '--open-local', ok=False)
        self.launch.assert_not_called()
        self.path.unlink()
        (self.root / 'elsewhere').rename(self.path)
        target = self.parent / 'real'
        self.root.rename(target)
        self.root.symlink_to(target, target_is_directory=True)
        self.cli('check', ok=False)
        self.cli('prepare', ok=False)
