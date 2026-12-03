"""Dependency-free Windows route tests. Win32 enforcement has a separate native smoke."""
from contextlib import contextmanager
import base64
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/data-model-accelerator/scripts'))
import deployment_authority as authority
import omni_native as native
import workflow_files
import test_omni_native_independent as native_fixture
from test_windows_guided import WindowsRoutingDouble


class ModelFilesDouble(WindowsRoutingDouble):
    def __init__(self):
        super().__init__()
        self.protected_directories = []
        self.private_reads = []
        self.denied = set()

    @contextmanager
    def pinned_directory(self, path, *, private_root=False):
        if private_root:
            self.protected_directories.append(path)
        if not path.exists():
            raise FileNotFoundError(path)
        with super().pinned_directory(path, private_root=private_root) as directory:
            yield directory

    def read(self, root, relative, maximum, *, private=False):
        path = root.path / relative
        if private:
            self.private_reads.append(path)
            if path in self.denied:
                raise ValueError('private dacl rejected')
        return self.read_path(path, maximum)

    def atomic_write(self, root, name, data, *, replace, require_existing=False):
        if require_existing and not (root.path / name).exists():
            raise FileNotFoundError(name)
        super().atomic_write(root, name, data, replace=replace)

    def private_write(self, path, data, replace=False):
        with self.pinned_directory(path.parent) as root:
            self.atomic_write(root, path.name, data, replace=replace, require_existing=replace)


class WindowsModelRoutingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.candidate = self.root / 'candidate'
        self.candidate.mkdir()
        self.files = ModelFilesDouble()
        for module in (native, workflow_files):
            route = patch.object(module, 'windows', self.files)
            route.start()
            self.addCleanup(route.stop)
        self.target = {'example': 'pinned'}
        self.policy = {'schema_version': 1, 'kind': 'deployment_runner_policy',
                       'mode': 'simulation', 'runner_id': 'local', 'allowed_actions': ['deploy_development'],
                       'destinations': {'dev': self.target}, 'state_root': str(self.root / 'state'),
                       'issuers': {'test': {'actors': ['reviewer'], 'purposes': ['deployment_approval'],
                                           'public_key': base64.b64encode(bytes(32)).decode()}}}
        self.policy_path = self.root / 'policy.json'
        self.policy_path.write_text(json.dumps(self.policy))

    def test_isolated_cli_starts_without_posix_lock_module(self):
        probe = ("import runpy, sys\n"
                 "sys.modules['fcntl'] = None\n"
                 "sys.argv = sys.argv[1:]\n"
                 "runpy.run_path(sys.argv[0], run_name='__main__')\n")
        result = subprocess.run([sys.executable, '-I', '-S', '-B', '-c', probe, native.__file__, '--help'],
                                cwd=self.root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('--candidate-root', result.stdout)

    def test_model_only_policy_reads_require_private_parent_and_private_file(self):
        for operation in ('inspect', 'validate', 'update_and_validate'):
            policy, digest = native._policy(self.policy_path, self.candidate, 'dev', self.target,
                                            model_operation=operation)
            self.assertEqual((policy, digest), (self.policy, authority.hash_json(self.policy)))
        self.assertEqual(self.files.protected_directories, [self.root] * 3)
        self.assertEqual(self.files.private_reads, [self.policy_path] * 3)
        for operation in ('query', None):
            with self.assertRaisesRegex(ValueError, 'qualified POSIX runner'):
                native._policy(self.policy_path, self.candidate, 'dev', self.target, model_operation=operation)
        with self.assertRaisesRegex(ValueError, 'qualified POSIX runner'):
            authority.load_policy(self.policy_path)
        self.assertEqual(len(self.files.private_reads), 3)
        self.files.denied.add(self.policy_path)
        with self.assertRaisesRegex(ValueError, 'private dacl rejected'):
            native._policy(self.policy_path, self.candidate, 'dev', self.target, model_operation='validate')
        embedded = self.candidate / 'policy.json'
        embedded.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'outside'):
            native._policy(embedded, self.candidate, 'dev', self.target, model_operation='validate')
        self.assertNotIn(embedded, self.files.reads)
        self.assertFalse((self.root / 'state').exists())

    def test_journal_lock_resume_binding_and_missing_existing_record(self):
        request = {'run_id': 'model-change', 'operation': 'update_and_validate'}
        def open_journal(value=request):
            return native._Journal(self.policy, self.candidate, value, 'a' * 64)
        first = open_journal()
        journal_path = first.path
        try:
            with self.assertRaisesRegex(native.AdapterError, 'run_already_active'):
                open_journal()
            first.data['updates'] = [{'file': 'events.topic', 'state': 'intent'}]
            first.save()
        finally:
            first.close()
        with self.assertRaisesRegex(native.AdapterError, 'journal_binding_mismatch'):
            open_journal({**request, 'operation': 'validate'})
        self.files.denied.add(journal_path)
        with self.assertRaisesRegex(ValueError, 'private dacl rejected'):
            open_journal()
        self.files.denied.clear()
        resumed = open_journal()
        try:
            self.assertEqual(resumed.data['updates'], [{'file': 'events.topic', 'state': 'intent'}])
            journal_path.unlink()
            with self.assertRaises(FileNotFoundError):
                resumed.save()
        finally:
            resumed.close()
        self.assertFalse(self.files.active)
        self.assertIn(journal_path.parent, self.files.protected_directories)
        self.assertIn(journal_path, self.files.private_reads)

    def test_alias_of_candidate_is_rejected_even_for_a_new_child(self):
        alias = self.root / 'ALIAS'
        alias.mkdir()
        existing = Path.samefile
        def samefile(path, other):
            if {path, other} == {alias, self.candidate}:
                return True
            return existing(path, other)
        with patch.object(Path, 'samefile', samefile):
            with self.assertRaisesRegex(ValueError, 'outside'):
                authority.outside(alias / 'new-state', (self.candidate,))
        self.assertFalse((alias / 'new-state').exists())

    def inspected_request(self):
        uid = native_fixture.uid
        target = {'instance_url': 'https://synthetic-native.omniapp.co', 'model_id': uid(1), 'branch_id': uid(2),
                  'connection_id': uid(3), 'environment_connection_id': uid(3), 'principal_id': uid(5),
                  'environment': 'development'}
        self.policy['destinations']['dev'] = target
        self.policy_path.write_text(json.dumps(self.policy))
        files = native_fixture.candidate()
        remote = native_fixture.Remote(target, files)
        opts = {'policy_path': self.policy_path, 'candidate_root': self.candidate, 'transport': remote}
        observed = native.inspect_remote(target, destination_id='dev', **opts)
        self.assertEqual(observed['expected_remote'], remote.expected())
        request = {'schema_version': 1, 'kind': 'omni_native_request', 'run_id': 'validate',
                   'operation': 'validate', 'destination_id': 'dev', 'target': target,
                   'files': files, 'context': native_fixture.context(), 'expected_remote': observed['expected_remote'],
                   'warning_policy': 'fail', 'commit_message': 'Synthetic validation'}
        return request, remote, opts

    def test_public_native_route_reads_existing_model_and_refuses_unsigned_mutation(self):
        request, remote, opts = self.inspected_request()
        # This test covers native routing and journal behavior. The opt-in smoke runs the real static checker.
        with patch.object(native, 'check_model', return_value={'status': 'passed'}):
            receipt = native.run(request, **opts)
            self.assertEqual(receipt['status'], 'simulated_passed', receipt)
            self.assertFalse(receipt['native_verified'])
            remote.calls.clear()
            denied = native.run({**request, 'run_id': 'change', 'operation': 'update_and_validate'}, **opts)
            self.assertEqual(denied['code'], 'authorization.attestation_invalid')
            self.assertEqual(remote.calls, [])
        self.assertFalse((self.root / 'state' / 'change.json').exists())

    def test_post_approval_model_change_reconciles_a_lost_response(self):
        request, remote, opts = self.inspected_request()
        topic = next(name for name in request['files'] if name.endswith('.topic'))
        request.update(operation='update_and_validate', run_id='topic-edit')
        request['files'][topic] += '\ndescription: Reviewed topic change\n'
        previous_checksum = remote.snapshot(remote.files)['checksums'][topic]
        # Isolate post-approval filesystem and transport behavior. The native smoke exercises the signer and YAML.
        with patch.object(native, 'check_model', return_value={'status': 'passed'}), \
                patch.object(native, '_approval', return_value={'id': 'simulation-only'}):
            remote.write_error = native.TransportError('transport.timeout', uncertain=True)
            remote.write_commits_before_error = True
            self.assertEqual(native.run(request, **opts)['status'], 'pending')
            remote.write_error = None
            resumed = native.run(request, **opts)
        self.assertEqual(resumed['status'], 'simulated_passed', resumed)
        self.assertFalse(resumed['native_verified'])
        writes = [call['body'] for call in remote.calls if call['method'] == 'POST']
        self.assertEqual(len(writes), 1)
        self.assertEqual((writes[0]['fileName'], writes[0]['previousChecksum'], writes[0]['branchId']),
                         (topic, previous_checksum, request['target']['branch_id']))
        self.assertEqual(remote.files, request['files'])

    def test_private_receipt_create_only_and_public_input_bounds(self):
        receipt = self.root / 'receipt.json'
        native._private_file(receipt, {'status': 'pending'})
        with self.assertRaisesRegex(native.AdapterError, 'output_exists'):
            native._private_file(receipt, {'status': 'other'})
        self.assertEqual(json.loads(native._read(receipt)), {'status': 'pending'})
        self.assertIn(receipt, self.files.reads)
        with patch.object(native, 'MAX_BYTES', 2), self.assertRaisesRegex(ValueError, 'size'):
            native._read(receipt)
