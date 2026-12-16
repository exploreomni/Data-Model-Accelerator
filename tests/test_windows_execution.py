"""Offline route contracts, with no provider, tool execution or signature claims."""
import base64
from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/data-model-accelerator/scripts'))
import deployment_authority as authority
import deployment_workflow as deploy
import engagement_stages as stages
import guided_workflow as guided
import lint_delivery as lint
import migration_collectors as collect
import omni_native as native
import windows_process
import workflow_files
import test_omni_native_independent as fixture
import test_deployment_adapters as adapters
from native_windows_model_smoke import start_design
from test_windows_omni_model import ModelFilesDouble


class ExecutionFiles(ModelFilesDouble):
    def pinned_directory(self, path, *, private_root=False):
        return super().pinned_directory(Path(path), private_root=private_root)

    def pinned_private_file(self, root, name):
        self.read(root, name, 1024, private=True)
        return nullcontext()


class WindowsExecution(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.candidate = self.root / 'candidate files'
        self.candidate.mkdir()
        self.files = ExecutionFiles()
        for module in (workflow_files, native):
            route = patch.object(module, 'windows', self.files)
            route.start()
            self.addCleanup(route.stop)
        uid = fixture.uid
        self.target = {'instance_url': 'https://synthetic-native.omniapp.co', 'model_id': uid(1), 'branch_id': uid(2),
                       'connection_id': uid(3), 'environment_connection_id': uid(3), 'principal_id': uid(5),
                       'environment': 'development'}
        self.policy = {'schema_version': 1, 'kind': 'deployment_runner_policy', 'runner_id': 'sim',
                       'mode': 'simulation', 'state_root': str(self.root / 'runner'), 'journal_key_env': 'TEST_KEY',
                       'allowed_actions': ['deploy_development'], 'destinations': {'dev': self.target},
                       'windows_operations': ['omni_query_execute'],
                       'issuers': {'test': {'actors': ['reviewer'], 'purposes': ['deployment_approval'],
                                           'public_key': base64.b64encode(bytes(32)).decode()}}}
        self.path = self.root / 'policy.json'
        self.save()
        self.remote = fixture.Remote(self.target, fixture.candidate())
        self.remote.query_reply = native.Response(200, b'[{"fleet.journeys":7}]', 'application/json')
        self.request = {'schema_version': 1, 'kind': 'omni_native_request', 'run_id': 'readback',
                        'operation': 'query', 'query_mode': 'execute', 'timezone': 'UTC',
                        'destination_id': 'dev', 'target': self.target, 'files': fixture.candidate(),
                        'expected_remote': self.remote.expected(), 'context': fixture.context(),
                        'warning_policy': 'fail', 'commit_message': 'Review current branch',
                        'query': {'modelId': self.target['model_id'], 'table': 'fleet', 'limit': 10,
                                  'fields': ['fleet.journeys'], 'filters': {'fleet.id': {'is': 2}}}}
        self.bound = native.request_bindings(self.request, authority.hash_json(self.policy))

    def save(self):
        self.path.write_bytes(fixture.canonical(self.policy))

    def query(self):
        # The approved-runtime smoke tests real signatures and static parsing.
        def verified(envelope, policy, *, purpose, bindings):
            if purpose != 'deployment_approval' or bindings != self.bound:
                raise ValueError('changed approval')
            proof = {k: True for k in ('principal_namespace_verified', 'permissions_verified',
                'existing_destination_approved', 'synthetic_data_only', 'isolated_destination', 'branch_exclusive')}
            proof.update(target_sha256=fixture.digest(self.target), audience_sha256='a'*64, access_policy_sha256='b'*64,
                         evidence_sha256='c'*64, evidence_reference='synthetic', effective_timezone='UTC')
            return {'id': 'synthetic-approval', 'claims': {'preflight': proof}}
        with patch.object(native, 'verify_attestation', side_effect=verified), \
                patch.object(native, 'check_model', return_value={'status': 'passed'}):
            return collect.collect_omni(self.request, candidate_root=self.candidate, policy_path=self.path,
                                        transport=self.remote, approval={})

    def test_result_binds_branch_filters_and_access_without_claiming_parity(self):
        result = self.query()
        self.assertEqual(result['status'], 'collected', result)
        self.assertEqual(result['payload'], [{'fleet.journeys': 7}])
        self.assertFalse(result['native_verified'] or result['execution_observed'] or result['acceptance_ready'])
        self.assertEqual(result['audience_sha256'], 'a'*64)
        self.assertEqual(result['access_policy_sha256'], 'b'*64)
        self.assertEqual(result['remote_after'], self.request['expected_remote'])
        self.assertEqual(result['query']['branchId'], self.target['branch_id'])
        self.assertEqual(result['query']['query'], self.request['query'])
        self.assertNotIn('fleet', json.dumps(collect.public_summary(result)))
        self.assertEqual(self.query()['status'], 'blocked')
        self.assertEqual(sum(call['method']=='POST' for call in self.remote.calls), 1)

    def test_wrong_identity_or_branch_drift_never_submits(self):
        self.remote.wrong_principal = True
        self.assertEqual(self.query()['code'], 'identity.principal_mismatch')
        self.remote.wrong_principal = False
        self.remote.version += 1
        self.assertEqual(self.query()['code'], 'snapshot.baseline_changed')
        self.assertFalse(any(call['method']=='POST' for call in self.remote.calls))

    def test_changed_filters_or_plan_only_policy_never_accesses_remote(self):
        self.policy['windows_operations'] = ['omni_query_plan']
        self.save()
        self.assertEqual(self.query()['status'], 'blocked')
        native._policy(self.path, self.candidate, 'dev', self.target, model_operation='query', query_mode='plan')
        for operation in ('query', 'update_and_validate'):
            with self.assertRaisesRegex(ValueError, 'not provisioned'):
                native._policy(self.path, self.candidate, 'dev', self.target, model_operation=operation, query_mode='execute')
        self.policy['windows_operations'] = ['omni_query_execute']
        self.save()
        self.request['query']['filters'] = {}
        self.assertEqual(self.query()['code'], 'authorization.attestation_invalid')
        self.assertFalse(self.remote.calls)

    def test_interrupted_submission_is_not_replayed(self):
        self.remote.query_error = native.TransportError('transport.timeout', uncertain=True)
        self.assertEqual(self.query()['status'], 'pending')
        self.remote.query_error = None
        self.assertEqual(self.query()['code'], 'query.unknown_outcome_requires_reconciliation')
        self.assertEqual(sum(call['method']=='POST' for call in self.remote.calls), 1)

    def test_review_is_separate_from_release_and_private_state_survives_resume(self):
        self.policy['windows_operations'] = ['design_review']
        self.save()
        authority.load_policy(self.path, windows_operation='design_review')
        with self.assertRaisesRegex(ValueError, 'not provisioned'):
            deploy.load_policy(self.path)
        self.policy['windows_operations'].append('engineering_release')
        self.save()
        policy, _ = deploy.load_policy(self.path)
        root = deploy._root(policy)
        with patch.dict(os.environ, TEST_KEY='s'*32), deploy._runner_lock(policy):
            path = root / 'active.json'
            event = deploy._seal({'event': 'submit'}, policy)
            deploy._write(path, event, replace=False)
            self.assertEqual(deploy._read_record(path, policy), event)
            with self.assertRaises(FileExistsError):
                deploy._write(path, event, replace=False)
            path.write_text(json.dumps(dict(event, event='changed')))
            with self.assertRaisesRegex(ValueError, 'integrity failed'):
                deploy._read_record(path, policy)
            self.files.denied.add(path)
            with self.assertRaisesRegex(ValueError, 'private dacl'):
                deploy._read_record(path, policy)

    def test_non_omni_design_requires_exact_review_and_rechecks_policy_on_resume(self):
        self.policy.update(mode='live', windows_operations=['design_review'])
        self.save()
        run, state = start_design(self.root, semantic_target='retain_existing')
        bindings = stages.review_bindings(state, ['events'])
        envelope = {'payload': {'id': 'review', 'review_reference': 'synthetic', 'bindings': bindings}}
        def verify(value, policy, *, purpose, bindings):
            self.assertEqual(purpose, 'model_signoff')
            self.assertEqual(value['payload']['bindings'], bindings)
            return value['payload']
        with self.assertRaises(ValueError):
            guided.stage_action(run, 'approve-design', entities=['events'], policy=self.path, attestation=envelope)
        with patch.object(authority, 'verify_attestation', side_effect=verify):
            guided.stage_action(run, 'approve-design', entities=['events'], policy=self.path, attestation=envelope)
            self.assertEqual(stages.approved_entities(guided.resume_engagement(run)), {'events'})
            self.policy['windows_operations'] = ['engineering_release']
            self.save()
            self.assertEqual(stages.approved_entities(guided.resume_engagement(run)), set())

    def test_changed_implementation_invalidates_snapshot(self):
        content = b'SELECT 1'
        (self.candidate / 'model.sql').write_bytes(content)
        plan = {'plan_sha256': 'a'*64, 'artifact_root': str(self.candidate),
                'artifact_manifest': [{'path':'model.sql', 'sha256':hashlib.sha256(content).hexdigest()}]}
        root = deploy._root(self.policy)
        snapshot = deploy._snapshot(plan, root)
        self.assertEqual((snapshot / 'model.sql').read_bytes(), content)
        (snapshot / 'model.sql').write_bytes(b'SELECT 2')
        with self.assertRaisesRegex(ValueError, 'Release file changed'):
            deploy._snapshot(plan, root)

    def test_interrupted_engineering_release_keeps_claim_and_requires_reconciliation(self):
        target = adapters.target('snowflake_sql')
        self.policy.update(windows_operations=['engineering_release'], destinations={'dev':target})
        self.save()
        artifact = adapters.artifact()
        path = self.candidate / artifact['path']
        path.parent.mkdir()
        path.write_bytes(artifact.pop('content').encode())
        plan = {'schema_version':1, 'kind':'deployment_plan', 'id':'review-123', 'mode':'simulation',
                'artifact_root':str(self.candidate), 'artifact_manifest':[artifact],
                'target':target, 'destination_id':'dev', 'policy_sha256':deploy.digest(self.policy),
                'action':'deploy_development', 'required_checks':sorted(deploy.REQUIRED_CHECKS),
                'bindings':{'engagement_id':'example', 'context_sha256':'a'*64, 'handoff_manifest_sha256':'b'*64},
                'native':adapters.plan('snowflake_sql')}
        plan['plan_sha256'] = deploy.digest(plan)
        source = self.root / 'plan.json'
        source.write_bytes(fixture.canonical(plan))
        model = {'payload':{'mode':'simulation', 'bindings':deploy.model_bindings(plan)}}
        approval = {'payload':{'mode':'simulation', 'bindings':deploy.approval_bindings(plan)}}
        calls = []
        def interrupted(operation):
            calls.append(operation)
            raise TimeoutError('simulated interruption')
        with patch.dict(os.environ, TEST_KEY='s'*32), patch.object(deploy, '_current', return_value=self.policy):
            with self.assertRaises(ValueError):
                deploy.submit(source, self.path, model, approval, transport=interrupted)
            self.assertFalse(calls)
            # Isolate runner state transitions from the approved-runtime crypto test.
            with patch.object(deploy, '_approval'):
                record = deploy.submit(source, self.path, model, approval, transport=interrupted)
                self.assertEqual(record['state'], 'unknown_remote_state')
                self.assertEqual(deploy.status(self.path, record['operation_id'])['state'], 'unknown_remote_state')
                with self.assertRaisesRegex(ValueError, 'active|recovery'):
                    deploy.submit(source, self.path, model, approval, transport=interrupted)
        self.assertEqual(len(calls), 1)

    def test_lint_requires_pinned_python_and_clean_environment(self):
        with patch.dict(os.environ, TEST_CREDENTIAL='private-fixture', DMA_LINT_PYTHON_SHA256=''), \
                patch.object(tempfile, 'gettempdir', return_value=str(self.root)), \
                patch.object(windows_process, 'run', return_value=subprocess.CompletedProcess([],0,b'[]',b'')) as runner:
            with self.assertRaisesRegex(ValueError, 'DMA_LINT_PYTHON_SHA256'):
                lint._run('python.exe', ['-c', 'pass'], self.root, 3, 500)
            runner.assert_not_called()
            os.environ['DMA_LINT_PYTHON_SHA256'] = 'a'*64
            with lint._scratch('test-lint-') as work:
                self.assertEqual(lint._run('python.exe', ['-c', 'pass'], work, 3, 500), (0, b'[]', b''))
            args, kwargs = runner.call_args
            self.assertEqual(args[0][1:4], ['-I', '-X', 'utf8'])
            self.assertNotIn('TEST_CREDENTIAL', kwargs['env'])
            self.assertEqual(kwargs['expected_sha256'], 'a'*64)
            self.assertEqual(kwargs['max_stdout'], 500)
            self.assertEqual(kwargs['timeout'], 3)
            self.assertIn(work, self.files.protected_directories)

    def test_deploy_executor_rejects_wrong_image_and_redacts_credentials(self):
        executable = self.root / 'approved path.exe'
        executable.write_bytes(b'tool')
        tool = {'path': str(executable), 'sha256': hashlib.sha256(b'tool').hexdigest()}
        policy = dict(self.policy, tools={'approved': tool})
        sender = deploy.NativeTransport(policy, self.candidate)
        operation = {'argv': ['approved', 'arg with spaces'], 'auth_env': ['TEST_AUTH']}
        result = subprocess.CompletedProcess([], 0, b'private-fixture', b'')
        with patch.dict(os.environ, TEST_AUTH='private-fixture', TEST_KEY='s'*32), \
                patch.object(windows_process, 'run', return_value=result) as execute:
            self.assertEqual(sender._process(operation, 3)['stdout'], '[REDACTED]')
            self.assertNotIn('TEST_KEY', execute.call_args.kwargs['env'])
            self.assertEqual(execute.call_args.args[0], [str(executable), 'arg with spaces'])
            with self.assertRaisesRegex(ValueError, 'credential environment'):
                sender._process(dict(operation, auth_env=['test_key']), 3)
            executable.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'executable changed'):
                sender._process(operation, 3)
            self.assertEqual(execute.call_count, 1)


if __name__ == '__main__':
    unittest.main()
