"""Windows routing contract tests. The filesystem double does not qualify Win32 locks or ACLs."""
from contextlib import contextmanager, redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/data-model-accelerator/scripts'
sys.path.insert(0, str(SCRIPTS))
import guided_workflow as guided
import platform_readiness
import run_source_adapter
import workflow_files
from test_engagement_stages import candidate


class WindowsRoutingDouble:
    def __init__(self):
        self.active = set()
        self.reads = []

    def no_links(self, path):
        path = Path(path).absolute()
        if any(part.is_symlink() for part in (path, *path.parents)):
            raise ValueError('link')
        return path

    canonical_path = no_links

    def check_workspace(self, path):
        if not self.no_links(path).is_dir():
            raise ValueError('workspace')
        return {'status': 'preview'}

    def mkdir_private(self, path):
        self.no_links(path).mkdir()

    def check_private_project(self, path):
        if not self.no_links(path).is_dir():
            raise ValueError('run')

    @contextmanager
    def pinned_directory(self, path, *, private_root=False):
        self.check_private_project(path)
        yield SimpleNamespace(path=Path(path))

    @contextmanager
    def locked(self, root, name, *, wait=False):
        lock = root.path / name
        if lock in self.active:
            raise BlockingIOError('busy')
        self.active.add(lock)
        try:
            yield
        finally:
            self.active.remove(lock)

    def read_path(self, path, maximum):
        path = self.no_links(path)
        self.reads.append(path)
        body = path.read_bytes()
        if len(body) > maximum:
            raise ValueError('size')
        return body

    def read(self, root, relative, maximum):
        return self.read_path(root.path / relative, maximum)

    def atomic_write(self, root, name, data, *, replace):
        with self.no_links(root.path / name).open('wb' if replace else 'xb') as output:
            output.write(data)

    def private_write(self, path, data):
        with self.pinned_directory(path.parent) as root:
            self.atomic_write(root, path.name, data, replace=False)

    def publish_directory(self, staged, destination):
        if destination.exists():
            raise FileExistsError()
        staged.rename(destination)


class WindowsGuidedTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.repo = self.root / 'source'
        self.repo.mkdir()
        self.run = self.root / 'runs' / 'one'
        self.double = WindowsRoutingDouble()
        route = patch.object(workflow_files, 'windows', self.double)
        route.start()
        self.addCleanup(route.stop)

    def cli(self, command, *args, render=False):
        opts = [] if render else ['--no-render']
        with redirect_stdout(io.StringIO()):
            self.assertEqual(guided.main([command, '--run', str(self.run), *opts, *map(str, args)]), 0)
        return guided.load_engagement(self.run)

    def test_existing_answers_status_resume_design_and_frontend_selection(self):
        before = set(self.root.iterdir())
        self.assertEqual(workflow_files.workspace_check(self.root)['operations']['guided_start'], 'windows_preview')
        self.assertEqual(set(self.root.iterdir()), before)
        model = candidate()
        for row in model['entities']:
            (self.repo / row['source_paths'][0]).write_text('select 1')
        (self.repo / '.env').write_text('unread')
        answers = self.root / 'answers.json'
        answers.write_text(json.dumps({'engagement_type': 'new_model', 'priority_domain': 'commerce',
            'framework': 'native_sql', 'warehouse': 'snowflake', 'semantic_target': 'omni',
            'deliverables': ['documentation']}))
        catalogue = self.root / 'catalogue.json'
        catalogue.write_text(json.dumps({'objects': {row['id']: {'id': row['id']} for row in model['entities']}}))
        state = self.cli('start', '--repo', self.repo, '--answers', answers, '--catalogue', catalogue, render=True)
        self.assertEqual(state['answers']['priority_domain'], 'commerce')
        self.assertTrue((self.run / 'START_HERE.html').is_file())
        self.assertIn(answers, self.double.reads)
        self.assertNotIn(self.repo / '.env', self.double.reads)
        original = state['inputs']['source']['fingerprint']
        self.assertEqual(self.cli('status')['inputs']['source']['fingerprint'], original)
        self.assertEqual(self.cli('resume')['inputs']['source']['fingerprint'], original)
        packet = self.root / 'packet.json'
        packet.write_text(json.dumps({'kind': 'looker_compiled_sql_evidence', 'schema_version': 1, 'cases': [],
            'coverage': [{'dashboard_id': 'r1', 'element_id': 'e1', 'state_id': 'base',
                          'status': 'unresolved', 'reason': 'Authorized inputs missing'}]}))
        self.cli('record-evidence', '--kind', 'looker_compiled_sql_evidence', '--path', packet)
        model_path = self.root / 'design.json'
        model_path.write_text(json.dumps(model))
        state = self.cli('import-design', '--document', model_path)
        self.assertEqual(state['workflow']['design']['id'], model['id'])
        request = self.root / 'choice.json'
        request.write_text(json.dumps({'schema_version': 2, 'choice': 'prepare_handoff', 'request_reference': 'local-choice',
            'domain_id': None, 'topic_names': [], 'target_surfaces': ['app'], 'task_mode': 'migration',
            'dashboard_ids': ['r1']}))
        state = self.cli('configure-frontend', '--document', request)
        self.assertTrue(state['workflow']['frontend_continuations']['items'])
        with self.assertRaisesRegex(ValueError, 'qualified POSIX runner'):
            guided.stage_action(self.run, 'approve-design', policy='test-policy')
        with guided._lock(self.run):
            with self.assertRaisesRegex(ValueError, 'Another workflow writer'):
                guided.resume_engagement(self.run)
        self.assertEqual(guided.load_engagement(self.run)['revision'], state['revision'])
        (self.run / 'state.json').unlink()
        self.assertEqual(self.cli('resume')['revision'], state['revision'] + 1)

    def test_readiness_and_snapshot_read_observed_files_only(self):
        nested = self.repo / 'nested'
        nested.mkdir()
        (nested / 'fact.sql').write_text('select 1')
        (self.repo / '.env').write_text('unread')
        (self.repo / '.Git').mkdir()
        (self.repo / '.Git' / 'config').write_text('unread')
        result = platform_readiness.assess_repository(self.repo, None, None)
        self.assertEqual(result['coverage']['scanned_files'], 1)
        files, _ = run_source_adapter.collect(self.repo)
        self.assertEqual(files, {'nested/fact.sql': 'select 1'})
        self.assertEqual(set(self.double.reads), {nested / 'fact.sql'})
        with self.assertRaisesRegex(ValueError, 'credential exclusions'):
            platform_readiness.assess_repository(self.repo, None, None, include_paths=['.Git'])

    def test_semantic_candidate_writer_preserves_registration_and_private_files(self):
        import omni_handoff as handoff
        summary = {'fixture': True}
        artifacts = {handoff.REVIEW_PATH: {'content': handoff._bytes(summary), 'category': 'documentation',
                                           'audiences': ['engineer']},
                     handoff.CONTEXT_PATH: {'content': b'{}', 'category': 'technical_audit', 'audiences': ['audit']}}
        registrations = [{'id': handoff.artifact_id(path), 'path': path, 'category': item['category'],
                          'audiences': item['audiences'], 'sha256': handoff._sha(item['content'])}
                         for path, item in artifacts.items()]
        reference = {'artifact_id': registrations[0]['id'], 'sha256': registrations[0]['sha256']}
        result = {'artifacts': artifacts, 'summary': summary, 'registrations': registrations, 'review_reference': reference}
        output = self.root / 'handoff'
        self.assertEqual(handoff.write_handoff(result, output), {'artifacts': registrations, 'omni': reference})
        for path, item in artifacts.items():
            self.assertEqual((output / path).read_bytes(), item['content'])
        with self.assertRaises(ValueError):
            handoff.write_handoff(result, output)


@unittest.skipUnless(os.name == 'nt', 'Requires a native Windows 11 x64 local NTFS workspace')
class NativeWindowsGuidedSmoke(unittest.TestCase):
    def test_private_run_recovery_and_writer_contention(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp)
            self.assertEqual(workflow_files.workspace_check(workspace)['platform']['status'], 'preview')
            source, run = workspace / 'source', workspace / 'run'
            source.mkdir()
            (source / 'fact.sql').write_bytes(b'select 1\r\n')
            state = guided.start_engagement(source, run)
            self.assertEqual(guided.status_engagement(run)['state_sha256'], state['state_sha256'])
            with guided._lock(run):
                with self.assertRaisesRegex(ValueError, 'Another workflow writer'):
                    guided.resume_engagement(run)
            (run / 'state.json').unlink()
            resumed = guided.resume_engagement(run)
            self.assertEqual(resumed['revision'], state['revision'] + 1)
            self.assertEqual(resumed['source_fingerprint'], state['source_fingerprint'])
            self.assertFalse(resumed['readiness']['execution_authorized'])
