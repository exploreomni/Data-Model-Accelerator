"""Exercise packet and source-file contracts on both filesystem routes.

On POSIX, the Windows routing tests substitute file operations. Native runs use
the packaged NTFS implementation to exercise the same expectations.
"""
import codecs
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/data-model-accelerator/scripts'
sys.path.insert(0, str(SCRIPTS))
import frontend_continuation
import guided_workflow
import run_control
import workflow_files
from source_adapters import filesystem
from test_windows_guided import WindowsRoutingDouble


class PowerShellAnswers(unittest.TestCase):
    def test_answers_accept_bom_and_preserve_bytes(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp).resolve() / 'answers.json'
            value = '{"priority_domain":"café"}'
            for raw in (value.encode(), codecs.BOM_UTF8 + value.encode(), value.encode('utf-16')):
                path.write_bytes(raw)
                args = SimpleNamespace(answers=str(path))
                self.assertEqual(guided_workflow._cli_answers(args), {'priority_domain': 'café'})
                self.assertEqual(path.read_bytes(), raw)
            path.write_bytes('{"duplicate":1,"duplicate":2}'.encode('utf-16'))
            with self.assertRaisesRegex(ValueError, 'Duplicate JSON key'):
                guided_workflow._cli_answers(args)


class LocalFileContracts(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        if os.name != 'nt':
            substitute = patch.object(workflow_files, 'windows', WindowsRoutingDouble())
            substitute.start()
            self.addCleanup(substitute.stop)

    def test_checked_evidence_read_and_exclusive_output_on_success_only(self):
        relative = 'sql/scope.sql'
        (self.root / 'sql').mkdir()
        (self.root / relative).write_bytes(b'SELECT 1\r\n')
        self.assertEqual(filesystem.read_assigned(self.root, relative), b'SELECT 1\r\n')
        result = self.root / 'case.json'
        with self.assertRaisesRegex(ValueError, 'interrupted'):
            with filesystem.new_json_output(result) as write:
                write({'case': 'A'})
                raise ValueError('interrupted')
        self.assertFalse(result.exists())
        with filesystem.new_json_output(result) as write:
            write({'case': 'A'})
        with self.assertRaises(FileExistsError):
            with filesystem.new_json_output(result):
                self.fail('Started a second write')
        self.assertEqual(json.loads(result.read_bytes()), {'case': 'A'})

    def test_handoff_can_resume_exact_bytes_and_refuses_changed_evidence(self):
        out = self.root / 'packet'
        packet = {'inputs/evidence.json': b'{"count":1}', 'continuation.json': b'{"id":"review"}'}
        writer = frontend_continuation._write_windows_packet
        win = workflow_files.windows
        original = win.atomic_write
        def interrupt(directory, name, raw, **options):
            if name == 'continuation.json':
                raise OSError('fixture interruption')
            original(directory, name, raw, **options)
        with patch.object(win, 'atomic_write', side_effect=interrupt):
            with self.assertRaisesRegex(OSError, 'interruption'):
                writer(out, packet)
        self.assertFalse((out / 'continuation.json').exists())
        writer(out, packet)
        writer(out, packet)
        changed = {**packet, 'inputs/evidence.json': b'{"count":2}', 'inputs/extra.json': b'{}'}
        with self.assertRaises(ValueError):
            writer(out, changed)
        self.assertFalse((out / 'inputs/extra.json').exists())
        self.assertEqual((out / 'inputs/evidence.json').read_bytes(), packet['inputs/evidence.json'])

    def test_skill_identity_uses_portable_names_and_hashes_real_bytes(self):
        (self.root / 'SKILL.md').write_bytes(b'# Skill\n')
        folder = self.root / 'references'
        folder.mkdir()
        (folder / 'Alpha.md').write_bytes(b'text\r\n')
        (folder / 'beta.md').write_bytes(b'text\n')
        actual = run_control._windows_content_manifest(self.root)
        self.assertEqual(set(actual), {'SKILL.md', 'references/Alpha.md', 'references/beta.md'})
        self.assertNotEqual(actual['references/Alpha.md'], actual['references/beta.md'])
        if os.name != 'nt':
            with patch.object(workflow_files, 'windows', None):
                self.assertEqual(actual, run_control.content_manifest(self.root))


if __name__ == '__main__':
    unittest.main()
