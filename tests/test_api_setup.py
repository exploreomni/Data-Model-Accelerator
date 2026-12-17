"""Offline local-profile lifecycle. No real credentials, process launches or network."""
from contextlib import nullcontext, redirect_stderr, redirect_stdout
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
import warnings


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
        self.masked = self.replace(patch.object(setup.getpass, 'getpass'))
        # No credentials from the machine or remote-session markers enter this fixture.
        env = {k: os.environ[k] for k in ('SYSTEMROOT', 'WINDIR') if k in os.environ}
        env.update(HOME=str(self.parent), SIGMA_CLIENT_SECRET=AMBIENT, EDITOR=AMBIENT, LOCALAPPDATA=str(self.parent))
        self.replace(patch.dict(os.environ, env, clear=True))

    def replace(self, patcher):
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def cli(self, action, *options, provider='sigma', profile=PROFILE, origin=ORIGIN, ok=True, tty=False):
        cmd = [action, '--provider', provider, '--profile', profile, '--origin', origin, *options]
        before = dict(os.environ)
        out, err = io.StringIO(), io.StringIO()
        err.isatty = lambda: tty
        with redirect_stdout(out), redirect_stderr(err), patch.object(sys, 'stdin', io.StringIO()) as stdin:
            stdin.isatty = lambda: tty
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
        self.cli('check', '--prompt-local', ok=False)
        self.assertFalse(self.root.exists())
        self.launch.assert_not_called()
        self.masked.assert_not_called()

    def test_create_once_replacement_bom_crlf_and_retry(self):
        self.assertEqual(self.cli('prepare')['status'], 'template_created')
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
        self.assertEqual(self.cli('prepare')['status'], 'existing_preserved')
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
        self.masked.assert_not_called()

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

    def test_no_remote_or_implicit_prompt_or_editor(self):
        for remote in ('SSH_CONNECTION', 'CI', 'VSCODE_AGENT_FOLDER', 'CODESPACES'):
            with self.subTest(remote=remote), patch.dict(os.environ, {remote: '1'}):
                self.cli('prepare', ok=False)
                for option in ('--open-local', '--prompt-local'):
                    report = self.cli('prepare', option, tty=True, ok=False)
                    self.assertEqual(report['status'], 'local_session_required')
        self.cli('prepare', '--prompt-local', ok=False)
        self.cli('prepare', '--open-local', '--prompt-local', ok=False)
        self.assertFalse(self.root.exists())
        self.launch.assert_not_called()
        self.masked.assert_not_called()

    def test_masked_prompt_creates_only_a_complete_profile(self):
        self.masked.side_effect = [CLIENT, '']
        self.cli('prepare', '--prompt-local', tty=True, ok=False)
        self.assertFalse(self.path.exists())
        self.masked.side_effect = [CLIENT, SECRET]
        self.cli('prepare', '--prompt-local', tty=True)
        self.cli('check')
        self.masked.reset_mock()
        self.cli('prepare', '--prompt-local', tty=True)
        self.masked.assert_not_called()
        self.launch.assert_not_called()

    def test_editor_failure_then_masked_prompt_fills_only_blank_template(self):
        self.launch.side_effect = OSError(SECRET)
        with patch.object(sys, 'platform', 'win32' if os.name == 'nt' else 'darwin'):
            result = self.cli('prepare', '--open-local', ok=False)
        self.assertEqual(result['status'], 'editor_unavailable')
        self.assertIn('prompt', result['next_action'])
        self.masked.assert_not_called()
        self.assertEqual(self.path.read_bytes(), setup._template('sigma', ORIGIN, False))
        self.masked.side_effect = [CLIENT, SECRET]
        self.assertEqual(self.cli('prepare', '--prompt-local', tty=True)['status'], 'template_filled')
        self.assertEqual(self.masked.call_count, 2)
        self.cli('check')
        self.assertEqual(setup.credentials('sigma', PROFILE, ORIGIN)['SIGMA_CLIENT_SECRET'], SECRET)
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_notepad_failure_and_running_editor_do_not_imply_a_save(self):
        with patch.object(sys, 'platform', 'win32'), patch.object(setup, '_editor', return_value=['notepad.exe']):
            self.launch.return_value.wait.return_value = 1
            self.assertEqual(self.cli('prepare', '--open-local', ok=False)['status'], 'editor_unavailable')
            self.launch.return_value.wait.side_effect = setup.subprocess.TimeoutExpired('notepad', 0.5)
            result = self.cli('prepare', '--open-local')
            self.assertIn('confirm_editor_visible', result['next_action'])
            self.launch.return_value.wait.assert_called_with(timeout=0.5)
            self.cli('check', ok=False)
            self.masked.assert_not_called()

    def test_invisible_windows_station_blocks_editor(self):
        self.visible.return_value = False
        with patch.object(setup, 'os', SimpleNamespace(name='nt', environ={})):
            with self.assertRaisesRegex(setup.SetupError, 'editor_unavailable'):
                setup._open_editor(self.path)
        self.launch.assert_not_called()

    def test_prompt_retry_preserves_partial_input_and_custom_edits(self):
        self.cli('prepare')
        original = self.path.read_bytes()
        for data in (original.replace(b'ID=', b'ID=' + CLIENT.encode()),
                     original + b'# hand edited\n', RAW, RAW.replace(ORIGIN.encode(), OTHER.encode())):
            self.save(data)
            self.cli('prepare', '--prompt-local', tty=True, ok=data == RAW)
            self.assertEqual(self.path.read_bytes(), data)
        self.masked.assert_not_called()

    def test_cancelled_or_unsafe_prompt_leaves_blank_template_recoverable(self):
        self.cli('prepare')
        blank = b'\xef\xbb\xbf' + self.path.read_bytes().replace(b'\n', b'\r\n')
        self.save(blank)
        self.cli('prepare', '--prompt-local', ok=False)
        with patch.dict(os.environ, {'SSH_CONNECTION': 'test'}):
            self.cli('prepare', '--prompt-local', ok=False, tty=True)
        self.masked.assert_not_called()
        for attempt in ([CLIENT, EOFError(SECRET)], [CLIENT, '']):
            self.masked.side_effect = attempt
            self.cli('prepare', '--prompt-local', ok=False, tty=True)
            self.assertEqual(self.path.read_bytes(), blank)
        self.masked.side_effect = [CLIENT, SECRET]
        self.cli('prepare', '--prompt-local', tty=True)
        self.cli('check')

    def test_editor_save_during_prompt_wins(self):
        self.cli('prepare')
        def changed(prompt):
            if 'CLIENT_ID' in prompt:
                self.save(RAW)
                return 'other-id'
            return 'other-value'
        self.masked.side_effect = changed
        result = self.cli('prepare', '--prompt-local', ok=False, tty=True)
        self.assertEqual(result['status'], 'profile_changed')
        self.assertEqual(self.path.read_bytes(), RAW)
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_windows_competing_save_is_never_replaced(self):
        win = setup._win()
        path = PureWindowsPath(r'C:\fixture\private\local.env')
        with patch.object(win, 'canonical_path', return_value=path), \
                patch.object(win, 'pinned_directory', return_value=nullcontext(SimpleNamespace(handle=1))), \
                patch.object(win, '_child', side_effect=[nullcontext(2), nullcontext(3)]) as child, \
                patch.object(win, '_private'), patch.object(win, '_write'), \
                patch.object(win, '_read_handle', return_value=b'edit'), \
                patch.object(win, '_remove') as remove, patch.object(win, '_rename') as rename:
            with self.assertRaises(win.ReadChanged):
                win.fill_private_template(path, b'original', b'complete')
            self.assertEqual(child.call_args.kwargs['share'], 0)
            remove.assert_called_once_with(2)  # Only the staged file.
            rename.assert_not_called()

    def test_malformed_arguments_never_echo_values(self):
        self.cli('plan', '--token', SECRET, ok=False)
        self.cli('prepare', provider=SECRET, ok=False)
        self.cli(SECRET, ok=False)
        self.assertFalse(self.root.exists())

    def test_prompt_refuses_echo_fallback_without_creating_a_file(self):
        def unsafe_prompt(prompt):
            warnings.warn(SECRET, setup.getpass.GetPassWarning)
            return SECRET
        self.masked.side_effect = unsafe_prompt
        self.cli('prepare', '--prompt-local', tty=True, ok=False)
        self.assertFalse(self.path.exists())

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
