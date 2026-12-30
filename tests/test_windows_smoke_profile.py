"""Synthetic smoke profile metadata only. Never load optional dependencies."""
from datetime import datetime, timezone, timedelta
from hashlib import sha256
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_windows_smoke as smoke

profile = smoke.profile


def permit(scope):
    now = datetime.now(timezone.utc)
    review = dict(scope_sha256=profile.digest(scope), reviewed_at=now.isoformat(),
                  expires_at=(now + timedelta(minutes=10)).isoformat(), verdict='cleared', open_advisories=0,
                  evidence={k: profile.digest(k) for k in profile.policy.EVIDENCE})
    return dict(decision='approved', scope_sha256=profile.digest(scope), reference='operator-1',
                review=review, review_sha256=profile.digest(review),
                expires_at=(datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat())


def wheel(name, version, requires, tag='py3-none-any'):
    # No executable package payload. Metadata plus a synthetic data file only.
    data = BytesIO()
    with ZipFile(data, 'w') as archive:
        prefix = f'{name}-{version}.dist-info/'
        metadata = f'Name: {name}\nVersion: {version}\n'
        metadata += ''.join(f'Requires-Dist: {dep}\n' for dep in sorted(requires))
        archive.writestr(prefix + 'METADATA', metadata.encode('utf-8'))
        archive.writestr(prefix + 'WHEEL', f'Tag: {tag}\n'.encode('utf-8'))
        archive.writestr(profile.IMPORTS[name][0] + '/sample.txt', b'synthetic')
    return data.getvalue()


class StagingLifetime(unittest.TestCase):
    def test_windows_private_job_owns_staging_and_receives_approved_packet(self):
        activation = {'scope': {'runtime': {'executable_sha256': 'a' * 64}}, 'grant': {'reference': 'synthetic'}}
        files = SimpleNamespace(mkdir_private=Mock(side_effect=lambda path: path.mkdir()))
        module = 'test_modeling_lints'
        staged = []
        class ProcessError(RuntimeError):
            pass

        def launch(args, *, input_bytes, expected_sha256, cwd, env, **kwargs):
            self.assertEqual(json.loads(input_bytes), activation)
            self.assertNotIn('synthetic', str(args))
            self.assertNotIn('synthetic', str(env))
            self.assertEqual(expected_sha256, 'a' * 64)
            files.mkdir_private.assert_called_with(cwd)
            self.assertEqual(env['TMPDIR'], str(cwd))
            with patch.object(Path, 'cwd', return_value=cwd), patch.dict(os.environ, env, clear=True):
                with profile._staging_directory() as folder:
                    library = Path(folder) / 'fixture.pyd'
                    library.write_bytes(b'inert')
                    self.assertEqual(library.parent.parent, cwd)
                self.assertTrue(library.exists(), 'native library removed before child exit')
                staged.append(library)
            if timed_out:
                raise ProcessError('windows_process.timeout')
            report = dict(status='PASSED', module=module, discovered=1, executed=1, passed=1)
            return subprocess.CompletedProcess(args, 0, json.dumps(report).encode('utf-8'))

        process = SimpleNamespace(run=launch, ProcessError=ProcessError)
        with patch.object(sys, 'platform', 'win32'), patch.object(sys, 'path', list(sys.path)), \
                patch.dict(sys.modules, windows_files=files, windows_process=process), \
                patch.dict(os.environ, SYSTEMROOT=str(profile.ROOT)), patch.object(smoke.shutil, 'which', return_value=None):
            for timed_out in (False, True):
                if timed_out:
                    with self.assertRaises(subprocess.TimeoutExpired):
                        smoke._isolated(module, 1, activation)
                else:
                    self.assertEqual(smoke._isolated(module, 1, activation)['status'], 'PASSED')
                self.assertFalse(staged[-1].exists(), 'parent failed to clean up staging')
        self.assertEqual(len(staged), 2)

    def test_windows_refuses_unbound_working_directory_and_posix_cleanup_is_immediate(self):
        with patch.object(sys, 'platform', 'win32'), patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(profile.Hold, 'private_worker_directory_required'):
                with profile._staging_directory():
                    self.fail('staged without a private Windows job')
        with patch.object(sys, 'platform', 'darwin'):
            with profile._staging_directory() as folder:
                self.assertTrue(Path(folder).is_dir())
            self.assertFalse(Path(folder).exists())


class SmokeProfile(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.folder = self.root / 'local wheels'
        self.folder.mkdir()
        self.pins = profile.locks()
        self.paths = {}
        for name, (version, _) in self.pins.items():
            path = self.folder / f'{name}-{version}-py3-none-any.whl'
            data = wheel(name, version, profile.REQUIRES[name])
            path.write_bytes(data)
            self.pins[name] = (version, {sha256(data).hexdigest()})
            self.paths[name] = path
        self.versions = {name: pin[0] for name, pin in self.pins.items()}
        self.runtime = dict(python=[3, 12, 9], platform='win_amd64', executable_sha256='a' * 64,
                            environment_sha256='b' * 64)
        self.visibility = profile.visibility
        self.enterContext(patch.object(profile, 'visibility', return_value='absent_from_checked_locations'))
        self.stage = self.enterContext(patch.object(profile, '_stage', side_effect=AssertionError))
        self.process = self.enterContext(patch.object(smoke, '_isolated', side_effect=AssertionError))

    def synthetic(self):
        self.enterContext(patch.object(profile, 'runtime', return_value=self.runtime))
        self.enterContext(patch.object(profile, 'locks', return_value=self.pins))
        self.gate = self.enterContext(patch.object(smoke.runpy, 'run_path',
                                                   return_value={'scan': lambda: {'passed': True}}))

    def inspect(self, approve=None):
        result = smoke.profile_step(['DMA'], wheelhouse=self.folder, approve=approve)
        self.assertNotIn(str(self.root), json.dumps(result))
        return result

    def test_expected_lock_closure_and_changed_lock_hold(self):
        self.assertEqual(set(profile.locks()), {'cryptography', 'cffi', 'pycparser', 'sqlglot', 'pyyaml'})
        self.assertTrue(all(pins for version, pins in profile.locks().values()))
        with patch.dict(profile.LOCKS, {profile.DEPLOY: '0' * 64}), self.assertRaisesRegex(profile.Hold, 'lock_changed'):
            profile.locks()

    def test_version_isolation_and_real_venv_marker_before_approval(self):
        executable = self.root / 'Scripts' / 'python.exe'
        executable.parent.mkdir()
        executable.write_bytes(b'fixture')
        worker = SimpleNamespace(executable=str(executable), implementation=sys.implementation,
                                 version_info=(3, 14, 10), path=[],
                                 flags=SimpleNamespace(no_site=True, isolated=True, dont_write_bytecode=True))
        approve = Mock()
        with patch.object(profile, 'sys', worker), patch.object(profile.sysconfig, 'get_platform', return_value='win-amd64'):
            self.assertEqual(self.inspect(approve)['reason'], 'python312_required')
            worker.version_info = (3, 12, 9)
            self.assertEqual(self.inspect(approve)['reason'], 'private_venv_required')
            cfg = self.root / 'pyvenv.cfg'
            cfg.write_text('home = fixture\ninclude-system-site-packages = true\n', encoding='utf-8')
            self.assertEqual(self.inspect(approve)['reason'], 'private_venv_required')
            cfg.write_text('home = fixture\ninclude-system-site-packages = false\n', encoding='utf-8')
            self.assertEqual(profile.runtime()['platform'], 'win_amd64')
            worker.path = [str(self.root / 'site-packages')]
            self.assertEqual(self.inspect(approve)['reason'], 'isolated_runner_required')
        approve.assert_not_called()
        self.process.assert_not_called()

    def test_no_profile_and_review_only_do_not_load_dependencies(self):
        self.synthetic()
        response = smoke.profile_step(['DMA'])
        self.assertEqual(response['status'], 'PENDING')
        self.assertEqual(response['reason'], 'missing_wheel_folder')
        self.assertEqual([len(row['tests']) for row in response['dependency_holds']], [8, 7])
        self.assertEqual(response['dependency_holds'][0]['required_versions']['cffi'], self.versions['cffi'])
        review = self.inspect()
        self.assertEqual(review['status'], 'REVIEW')
        self.assertEqual(set(review['wheels']), set(profile.REQUIRES))
        self.assertEqual(len(review['scope_sha256']), 64)
        self.stage.assert_not_called()
        self.process.assert_not_called()

    def test_wrong_or_missing_closure_stops_before_consent(self):
        self.synthetic()
        approve = Mock()
        extra = self.folder / 'foreign.pth'
        extra.write_bytes(b'fixture')
        self.assertEqual(self.inspect(approve)['reason'], 'unexpected_profile_file')
        extra.unlink()
        path = self.paths['pycparser']
        path.rename(self.folder / 'pycparser-0.1-py3-none-any.whl')
        self.assertEqual(self.inspect(approve)['reason'], 'wrong_package_version')
        (self.folder / 'pycparser-0.1-py3-none-any.whl').unlink()
        self.assertEqual(self.inspect(approve)['reason'], 'missing_wheel')
        approve.assert_not_called()
        self.process.assert_not_called()

    def test_signing_wheel_and_python_312_markers(self):
        version, hashes = profile.locks()['cryptography']
        self.assertIn(profile.SIGNING_WHEELS['win_amd64'], hashes)
        tag = 'cp311-abi3-win_amd64'
        for bound in ('3.11', '3.13'):
            requires = {'cffi', f'typing-extensions; python_full_version < "{bound}"'}
            data = wheel('cryptography', version, requires, tag)
            if bound == '3.11':
                self.assertEqual(profile._wheel(data, 'cryptography', version, 'win_amd64'), [tag])
            else:
                with self.assertRaisesRegex(profile.Hold, 'unsupported_wheel_dependencies'):
                    profile._wheel(data, 'cryptography', version, 'win_amd64')

    def test_dependencies_and_wheel_platform_independently_checked(self):
        for requires, tag, reason in [({'unknown'}, 'py3-none-any', 'unsupported_wheel_dependencies'),
                                      ({'cffi'}, 'cp312-cp312-win_arm64', 'wrong_wheel_platform')]:
            with self.subTest(reason=reason), self.assertRaisesRegex(profile.Hold, reason):
                profile._wheel(wheel('cryptography', '1', requires, tag), 'cryptography', '1', 'win_amd64')

    def test_declined_expired_edited_or_untrusted_approval_cannot_run(self):
        self.synthetic()
        for approve, reason in [
                (True, 'approval_required'), (lambda _: None, 'approval_declined'),
                (lambda _: {'decision': 'declined'}, 'approval_declined'),
                (lambda _: True, 'approval_required'),
                (lambda s: dict(permit(s), review=None), 'dependency_review_required'),
                (lambda s: dict(permit(s), review_sha256='0' * 64), 'dependency_review_required'),
                (lambda scope: dict(permit(scope), expires_at='2000-01-01T00:00:00Z'), 'approval_expired'),
                (lambda scope: dict(permit(scope), scope_sha256='x'), 'approval_required'),
                (Mock(side_effect=ValueError('private diagnostic')), 'approval_unavailable')]:
            with self.subTest(reason=reason):
                result = self.inspect(approve)
                self.assertEqual(result['status'], 'PENDING')
                self.assertEqual(result['reason'], reason)
                self.assertNotIn('private diagnostic', str(result))
        self.process.assert_not_called()

    def test_tampered_after_review_fails_before_spawn_and_again_before_staging(self):
        self.synthetic()
        scope, _ = profile.review(self.folder, smoke.selection(['DMA']))
        def tamper(request):
            self.paths['cffi'].write_bytes(b'changed')
            return permit(request)
        self.assertEqual(self.inspect(tamper)['reason'], 'unapproved_wheel_hash')
        with self.assertRaisesRegex(profile.Hold, 'unapproved_wheel_hash'):
            with profile.verified(self.folder, scope, permit(scope)):
                self.fail('unverified package profile enabled')
        self.stage.assert_not_called()
        self.process.assert_not_called()

    def test_gate_still_required_and_profile_is_limited_to_approved_modules(self):
        self.synthetic()
        self.gate.return_value = {'scan': lambda: {'passed': False}}
        self.assertEqual(self.inspect(permit)['reason'], 'encoding_gate_failed')
        self.process.assert_not_called()
        self.gate.return_value = {'scan': lambda: {'passed': True}}
        def dispatch(name, timeout, activation):
            self.assertGreater(timeout, 0)
            if name in profile.MODULES:
                self.assertEqual(activation['scope']['modules'], smoke.selection(['DMA']))
                self.assertEqual(set(activation['scope']['wheels']), set(profile.REQUIRES))
                profile.check_grant(activation['scope'], activation['grant'])
            else:
                self.assertIsNone(activation)
            return dict(module=name, discovered=1, passed=1, executed=1, status='PASSED')
        self.process.side_effect = dispatch
        result = self.inspect(permit)
        self.assertEqual(result['status'], 'PASSED')
        self.assertEqual(result['executed'], len(smoke.selection(['DMA'])))
        self.assertEqual(self.process.call_count, result['executed'])
        self.stage.assert_not_called()

    def test_private_child_rejects_unapproved_module_and_revalidates_scope(self):
        self.synthetic()
        scope, _ = profile.review(self.folder, smoke.selection(['DMA']))
        packet = dict(directory=str(self.folder), scope=scope, grant=permit(scope))
        def child(module):
            stream = SimpleNamespace(buffer=BytesIO(smoke._payload(packet)))
            with patch.object(smoke.sys, 'stdin', stream), patch.object(smoke.sys, 'stdout', StringIO()):
                return smoke._profile_child(module)
        with self.assertRaisesRegex(profile.Hold, 'profile_scope'):
            child('test_looker_compiled_evidence')
        with patch.object(profile, 'verified') as verify, patch.object(
                smoke, 'run_module', return_value={'status': 'PASSED'}) as execute:
            self.assertEqual(child('test_modeling_lints'), 0)
            verify.assert_called_once_with(str(self.folder), scope, packet['grant'])
            execute.assert_called_once_with('test_modeling_lints')
        packet['scope']['code_sha256'] = 'x' * 64
        packet['grant'] = permit(scope)
        with self.assertRaisesRegex(profile.Hold, 'profile_changed'):
            child('test_modeling_lints')
        self.stage.assert_not_called()

    def test_cli_does_not_accept_activation(self):
        for arguments in (['--profile-wheels', str(self.folder)], ['--approve'],
                          ['--dependency-status', '--module', 'test_engagement_stages']):
            with self.subTest(arguments=arguments), patch.object(sys, 'argv', ['smoke', *arguments]), \
                    patch.object(sys, 'stderr', StringIO()), self.assertRaises(SystemExit) as caught:
                smoke.main()
            self.assertEqual(caught.exception.code, 2)
        self.process.assert_not_called()
        self.stage.assert_not_called()

    def test_visibility_inspects_metadata_only(self):
        worker = SimpleNamespace(base_prefix=str(self.root), platform='win32',
                                 executable=str(self.root / 'Scripts' / 'python.exe'))
        with patch.object(profile, 'sys', worker):
            self.assertEqual(self.visibility('pyyaml'), 'absent_from_checked_locations')
            metadata = self.root / 'Lib' / 'site-packages' / 'PyYAML-6.0.5.dist-info'
            metadata.mkdir(parents=True)
            self.assertEqual(self.visibility('pyyaml'), 'hidden_by_isolation')
            self.assertEqual(self.visibility('cryptography'), 'absent_from_checked_locations')


if __name__ == '__main__':
    unittest.main()
