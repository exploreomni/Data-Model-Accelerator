"""Synthetic local intake. No real settings, browser, tenant or connector."""
import secrets
from contextlib import redirect_stdout, redirect_stderr
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = next((ROOT / 'skills').glob('*-accelerator/scripts/text_recovery.py')).parent
sys.path.insert(0, str(SCRIPTS))
import accelerator_start as start
import api_setup as setup
import text_recovery as intake

TITLE = 'Résidence · Spring ’27 — Move-in'
LEGACY = TITLE.encode('cp1252')


class TextRecovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / 'project'
        self.evidence = self.root / 'evidence'
        for folder in (self.root, self.evidence):
            if os.name == 'nt':
                intake.W.mkdir_private(folder)
            else:
                folder.mkdir(mode=0o700)
        self.source = self.root / 'rules.txt'
        self.source.write_bytes(LEGACY)

    def select(self, source=None, purpose='rules', task='first', **options):
        return start.guided_text_input(source or self.source, purpose=purpose, task_id=task,
                                       evidence_dir=self.evidence, **options)

    def test_valid_input_no_extra_prompt_no_evidence(self):
        for bom in ('', '\ufeff'):
            text = TITLE + '\n東京 · e\u0301 🌍'
            original = (bom + text).encode('utf-8')
            self.source.write_bytes(original)
            current = self.select()
            self.assertEqual(current.check()['status'], 'ready')
            self.assertEqual(current.selected_path(), self.source)
            self.assertEqual(self.source.read_bytes(), original)
        self.assertFalse(list(self.evidence.iterdir()))

    def test_cancel_hides_lines_and_requires_fresh_preview(self):
        session = self.select()
        self.assertEqual(session.check()['next_action'], 'review_encoding')
        self.assertIn('rules.txt', session.check()['message'])
        self.assertEqual(session.approve(decision_ref='chat')['status'], 'held')
        self.assertEqual(session.preview(lambda _: False)['status'], 'held')
        rendered = []
        result = session.preview(lambda lines: rendered.extend(lines) is None)
        self.assertEqual(result['status'], 'awaiting_approval')
        self.assertIn('·', rendered[0][1])
        self.assertIn('é', rendered[0][1])
        self.assertNotIn('Spring', repr((result, rendered)))
        self.assertEqual(session.cancel()['status'], 'cancelled')
        self.assertEqual(session.approve(decision_ref='chat')['status'], 'held')
        self.assertFalse(list(self.evidence.iterdir()))
        self.assertFalse(list(self.root.glob('utf8-*')))

    def test_approval_bound_to_task_source_and_verified_copy(self):
        session = self.select()
        session.preview(lambda _: True)
        self.assertEqual(session.approve(decision_ref='chat/selection-1')['status'], 'recovered')
        target = session.selected_path()
        self.assertEqual(target.read_bytes(), TITLE.encode('utf-8'))
        self.assertEqual(self.source.read_bytes(), LEGACY)
        record, = self.evidence.iterdir()
        raw = record.read_bytes()
        self.assertNotIn(b'Spring', raw)
        self.assertNotIn(b'chat/', raw)
        self.assertEqual(json.loads(raw)['source_sha256'], hashlib.sha256(LEGACY).hexdigest())
        if os.name != 'nt':
            self.assertFalse((target.stat().st_mode | record.stat().st_mode) & 0o077)
        self.assertEqual(self.select().selected_path(), target)
        self.assertEqual(self.select(task='other').check()['status'], 'review_encoding')
        self.assertEqual(len(list(self.evidence.iterdir())), 1)
        target.write_bytes(b'unrelated')
        self.assertEqual(self.select().check()['status'], 'held')
        with self.assertRaises(ValueError):
            self.select().selected_path()
        self.source.write_bytes(LEGACY + b'!')
        self.assertEqual(self.select().check()['status'], 'review_encoding')

    def test_changed_or_replaced_after_preview(self):
        for data in (LEGACY, LEGACY + b'!'):
            session = self.select()
            session.preview(lambda _: True)
            other = self.root / 'replacement.txt'
            other.write_bytes(data)
            other.replace(self.source)
            self.assertEqual(session.approve(decision_ref='chat')['status'], 'held')
        self.assertFalse(list(self.root.glob('utf8-*')))

    def test_no_linked_source_or_shared_evidence(self):
        linked = self.root / 'linked.txt'
        os.link(self.source, linked)
        self.assertEqual(self.select(linked).check()['status'], 'held')
        linked.unlink()
        if os.name != 'nt':
            linked.symlink_to(self.source)
            self.assertEqual(self.select(linked).check()['status'], 'held')
            self.evidence.chmod(0o755)
            self.assertEqual(self.select().check()['status'], 'held')
        self.assertFalse(list(self.evidence.iterdir()))

    def test_collision_read_only_and_invalid_receipt(self):
        session = self.select()
        session.preview(lambda _: True)
        target = self.root / ('utf8-' + '0' * 32 + '.txt')
        target.write_bytes(b'unrelated')
        with patch('secrets.token_hex', return_value='0' * 32):
            self.assertEqual(session.approve(decision_ref='chat')['status'], 'held')
        self.assertEqual(target.read_bytes(), b'unrelated')
        self.assertFalse(list(self.evidence.iterdir()))
        session.preview(lambda _: True)
        with patch.object(session.approve.__globals__['R'], '_new_private_file', side_effect=PermissionError):
            self.assertEqual(session.approve(decision_ref='chat')['status'], 'held')
        session.preview(lambda _: True)
        self.assertEqual(session.approve(decision_ref='chat')['status'], 'recovered')
        record, = self.evidence.iterdir()
        record.write_bytes(b'{"destination":"../rules.txt"}')
        self.assertEqual(session.check()['status'], 'held')
        self.assertEqual(self.source.read_bytes(), LEGACY)

    def test_unsupported_ambiguous_signed_and_secret_inputs_never_preview(self):
        marker = secrets.token_hex(12).encode()
        for raw in (b'\x81', b'a\0b', b'\xef\xbb\xbf\xe9', b'\xff\xfe\x00', b'\xc3\xa9\x97',
                    b'API_KEY=' + marker + LEGACY, b'-----BEGIN TEST RECORD-----\n' + LEGACY):
            self.source.write_bytes(raw)
            self.assertEqual(self.select().check()['status'], 'held')
        self.source.write_bytes(LEGACY)
        self.assertEqual(self.select(signed=True).check()['status'], 'held')
        for name in ('.env', 'secrets.txt', 'credentials.csv', 'policy.json'):
            path = self.root / name
            path.write_bytes(LEGACY)
            session = self.select(path, 'csv' if path.suffix == '.csv' else 'rules')
            self.assertEqual(session.preview(lambda lines: self.fail('disclosed'))['status'], 'held')
        self.assertFalse(list(self.evidence.iterdir()))

    def test_excel_csv_matches_after_explicit_approval_only(self):
        tracker = self.root / 'tracker.csv'
        text = ('Asset type,Source ID,Scope decision,Priority tier,Priority order,Business owner,Date migrated\r\n'
                'Dashboard,0007,Migrate,Tier 1,1,"Résidence · Team, A\r\nB",\r\n')
        inventory = dict(platform='Looker', instance='sample', scope='Shared', captured_at='2026-01-01',
                         coverage='complete', assets=[dict(asset_type='Dashboard', asset_id='0007', title='Sales')])
        legacy = text.encode('cp1252')
        tracker.write_bytes(legacy)
        mapping = {'instance': inventory['instance']}
        preview = intake.R.preview(inventory, tracker, mapping, guided=True)
        self.assertEqual(preview['next_action'], 'review_encoding')
        self.assertNotIn('preview_sha256', preview)
        session = self.select(tracker, 'tracker')
        session.preview(lambda _: True)
        self.assertEqual(session.approve(decision_ref='chat')['status'], 'recovered')
        copy = session.selected_path()
        self.assertEqual(copy.read_bytes(), text.encode('utf-8'))
        self.assertEqual(tracker.read_bytes(), legacy)
        parsed = intake.R.tracker_tools.csv_data
        self.assertEqual(parsed(copy.read_bytes())[:2], parsed(('\ufeff' + text).encode('utf-8'))[:2])
        self.assertIn('preview_sha256', intake.R.preview(inventory, copy, mapping, guided=True))
        tracker.write_bytes(b'a,b\r\nx,\xe9,y')
        self.assertEqual(self.select(tracker, 'tracker').check()['status'], 'held')

    def test_private_profile_bom_and_bad_encoding_editor_only(self):
        origin = 'https://api.example.invalid'
        template = setup._template('sigma', origin)
        setup._parse('sigma', origin, b'\xef\xbb\xbf' + template, partial=True)
        args = ('sigma', 'test-profile', origin)
        with (patch.object(setup, '_directory', return_value=self.root),
              patch.object(setup, '_safe_location', return_value=self.root),
              patch.object(setup, '_local'), patch.object(setup.os.path, 'lexists', return_value=True),
              patch.object(setup, '_open_editor') as editor,
              patch.object(setup, '_read', return_value=template + b'fixture-private\x97') as reader):
            check = setup.setup_action('check', *args, environment='local')
            self.assertEqual(check['status'], 'profile_encoding')
            editor.assert_not_called()
            result = setup.setup_action('prepare', *args, open_local=True, environment='local')
            self.assertEqual(result['status'], 'review_encoding')
            self.assertNotIn('fixture-private', repr((check, result)))
            editor.assert_called_once()
            reader.return_value = setup._template('sigma', 'https://other.example.invalid')
            self.assertEqual(setup.setup_action('prepare', *args, open_local=True,
                                               environment='local')['status'], 'profile_origin_mismatch')
            reader.return_value += b'\x97'
            self.assertEqual(setup.setup_action('prepare', *args, open_local=True,
                                               environment='local')['status'], 'profile_origin_mismatch')
            editor.assert_called_once()
        self.assertFalse(list(self.evidence.iterdir()))
        self.assertFalse(list(self.root.glob('utf8-*')))

    def test_guided_tracker_pauses_before_selection_and_recovers_without_confirmation(self):
        sys.path.insert(0, str(ROOT / 'tests'))
        try:
            import test_guided_migration_workbook as fixture
        finally:
            sys.path.pop(0)
        project = fixture.MigrationWorkbookTests()
        self.addCleanup(project.doCleanups)
        project.setUp()
        project.start('migration', '--set', 'migration_scope=model_only')
        project.cli('assess', *project.source_args)
        tracker = self.root / 'tracker.csv'
        raw = (b'Source ID,Asset type,Priority tier,Priority order,Scope decision,Business owner,Date migrated\r\n'
               b'007,dashboard,Tier 1,1,Migrate,R\xe9sidence,\r\n007,report,Tier 1,2,Defer,Other,\r\n')
        tracker.write_bytes(raw)
        config = self.root / 'mapping.json'
        config.write_bytes(b'{"instance":"source-1"}')
        before = project.cli('status')['migration_workbook']
        review = project.act('use_existing', '--tracker', tracker, '--config', config)
        self.assertEqual(review['next_action'], 'review_encoding')
        self.assertEqual(project.cli('resume')['migration_workbook'], before)
        session = self.select(tracker, 'tracker')
        session.preview(lambda _: True)
        session.approve(decision_ref='chat')
        project.act('use_existing', '--tracker', session.selected_path(), '--config', config)
        book = project.act('preview')['migration_workbook']
        self.assertEqual(book['preview']['proposed_count'], 1)
        self.assertNotIn('confirmation', book)
        self.assertEqual(tracker.read_bytes(), raw)

    def test_rules_proposed_verbatim_and_legacy_holds_before_write(self):
        import business_rules
        args = ['--rule-id', 'sample', '--domain', 'sales', '--source-reference', 'synthetic',
                '--output', str(self.root / 'proposed.json'), '--text-file', str(self.source)]
        errors = io.StringIO()
        with patch('omni_native._private_file') as save, redirect_stderr(errors), redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit):
                business_rules.main(args)
            self.assertIn('private preview', errors.getvalue())
            save.assert_not_called()
            self.source.write_bytes(('\ufeff' + TITLE).encode('utf-8'))
            business_rules.main(args)
            self.assertEqual(save.call_args.args[1]['rules'][0]['statement'], TITLE)


if __name__ == '__main__':
    unittest.main()
