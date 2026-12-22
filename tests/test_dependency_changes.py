"""Offline dependency inventory tests using synthetic, disposable source trees."""
import hashlib
from io import StringIO
import json
from pathlib import Path
import runpy
import stat
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/check_dependency_changes.py'
scan = runpy.run_path(str(SCRIPT))['scan']


class DependencyChanges(unittest.TestCase):
    def test_checked_out_manifests(self):
        result = scan()
        self.assertTrue(result['passed'], result)
        self.assertGreater(result['checked'], 0)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.inventory = self.root / 'dependency-inventory.json'
        self.original = b'synthetic==1.0\n'
        self.payload = self.add('requirements.txt', self.original)
        self.pin = hashlib.sha256(self.original).hexdigest()
        self.freeze({'requirements.txt': self.pin})

    def add(self, name, content=b'fixture'):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def freeze(self, entries):
        self.inventory.write_text(json.dumps({'schema_version': 1, 'manifests': entries, 'imports': {}}), encoding='utf-8')

    def test_zip_without_git_line_endings_and_real_changes(self):
        self.assertTrue(scan(self.root)['passed'])
        self.payload.write_bytes(self.original.replace(b'\n', b'\r\n'))
        self.assertTrue(scan(self.root)['passed'])
        for data in (b'synthetic==2.0\n', self.original + b'\n', b'synthetic==1.0', b'synthetic==1.0 \r\n'):
            with self.subTest(content=data):
                self.payload.write_bytes(data)
                result = scan(self.root)
                self.assertFalse(result['passed'])
                self.assertEqual(result['changed'], ['requirements.txt'])

    def test_import_only_and_automation_changes_require_review(self):
        path = self.add('skills/test/scripts/probe.py', b'import pathlib\n')
        self.assertTrue(scan(self.root)['passed'])
        for data in (b'import unreviewed', b'from unreviewed import version',
                     b'importlib.import_module("unreviewed")', b'__import__("unreviewed")'):
            path.write_bytes(data)
            result = scan(self.root)
            self.assertFalse(result['passed'])
            self.assertEqual(result['imports_changed'], ['skills/test/scripts/probe.py'])
        path.write_bytes(b'from . import sibling')
        self.add('.github/workflows/build.yml', b'name: test')
        self.assertEqual(scan(self.root)['added'], ['.github/workflows/build.yml'])

    def test_binary_lock_does_not_normalize_bytes(self):
        lock = self.add('bun.lockb', self.original)
        self.freeze({'requirements.txt': self.pin, 'bun.lockb': self.pin})
        self.assertTrue(scan(self.root)['passed'])
        lock.write_bytes(self.original.replace(b'\n', b'\r\n'))
        self.assertEqual(scan(self.root)['changed'], ['bun.lockb'])

    def test_new_manifests_anywhere_and_no_unreviewed_content_reads(self):
        paths = [
            '.github/requirements/native-wheels.json', '.github/requirements/lock-metadata.json',
            '.github/requirements/browser.in', 'src/requirements/development.txt',
            'src/requirements-parser.txt', 'ci/test-requirements.in', 'jobs/constraints.txt',
            'pyproject.toml', 'python/setup.py', 'setup.cfg', 'Pipfile', 'Pipfile.lock',
            'backend/uv.lock', 'backend/poetry.lock', 'pylock.dev.toml', 'pdm.lock',
            'app/PACKAGE.JSON', 'app/package-lock.json', 'app/npm-shrinkwrap.json',
            'frontend/yarn.lock', 'pnpm-lock.yaml', 'pnpm-workspace.yaml', 'app/bun.lockb', 'deno.jsonc',
        ]
        for name in paths:
            self.add(name, b'raise RuntimeError("must never execute")')
        self.add('.gitignore', b'*\n')
        self.add('docs/requirements.md')
        read = Path.read_bytes
        def only_baseline(path):
            self.assertEqual(path, self.payload)
            return read(path)
        with patch.object(Path, 'read_bytes', only_baseline):
            result = scan(self.root)
        self.assertFalse(result['passed'])
        self.assertEqual(result['checked'], 1)
        self.assertEqual(result['added'], sorted(paths))

    def test_removal_and_rename_require_review(self):
        self.payload.rename(self.root / 'requirements-dev.txt')
        result = scan(self.root)
        self.assertFalse(result['passed'])
        self.assertEqual(result['added'], ['requirements-dev.txt'])
        self.assertEqual(result['removed'], ['requirements.txt'])

    def test_private_work_and_local_environments_are_not_enumerated(self):
        for name in ('.git', '.venv', 'venv', 'node_modules', 'engagements', 'outputs', 'workspaces'):
            self.add(name + '/package.json')
        listing = Path.iterdir
        def only_source(path):
            self.assertEqual(path, self.root)
            return listing(path)
        with patch.object(Path, 'iterdir', only_source):
            self.assertTrue(scan(self.root)['passed'])

    def test_links_and_windows_junctions_cannot_hide_manifests(self):
        nested = self.add('app/ordinary.txt').parent
        original = Path.lstat
        for target in (nested, self.payload, self.inventory):
            for mode, attributes in ((stat.S_IFLNK, 0), (stat.S_IFDIR, stat.FILE_ATTRIBUTE_REPARSE_POINT)):
                def simulated(path):
                    if path == target:
                        return SimpleNamespace(st_mode=mode, st_file_attributes=attributes)
                    return original(path)
                with self.subTest(target=target, mode=mode), patch.object(Path, 'lstat', simulated):
                    result = scan(self.root)
                    self.assertFalse(result['passed'])
                    self.assertTrue(result['errors'])

    def test_missing_malformed_duplicate_or_unsafe_inventory_never_passes(self):
        self.inventory.unlink()
        self.assertFalse(scan(self.root)['passed'])
        for text in ('{}', 'not json', '{"schema_version":1,"schema_version":1,"manifests":{}}',
                     '{"schema_version":1,"manifests":{"requirements.txt":"x","requirements.txt":"' + self.pin + '"}}'):
            self.inventory.write_text(text, encoding='utf-8')
            self.assertFalse(scan(self.root)['passed'])
        for entries in ({}, {'requirements.txt': 'bad'}, {'../requirements.txt': self.pin},
                        {'C:/requirements.txt': self.pin}, {'app\\requirements.txt': self.pin},
                        {'requirements.txt': self.pin, 'Requirements.txt': self.pin}):
            self.freeze(entries)
            self.assertEqual(scan(self.root)['errors'], ['inventory_invalid_or_unreadable'])

    def test_unreadable_manifest_holds_without_disclosing_context(self):
        with patch.object(Path, 'read_bytes', side_effect=OSError('private fixture detail')):
            result = scan(self.root)
        self.assertFalse(result['passed'])
        self.assertTrue(result['errors'])
        self.assertNotIn('private fixture detail', str(result))

    def test_cli_cannot_grant_itself_approval(self):
        with patch.object(sys, 'argv', [str(SCRIPT), '--approve']), patch.object(sys, 'stderr', StringIO()):
            with self.assertRaises(SystemExit) as caught:
                runpy.run_path(str(SCRIPT), run_name='__main__')
        self.assertEqual(caught.exception.code, 2)


if __name__ == '__main__':
    unittest.main()
