"""Offline checks of path planning, verified entry and recovery from either accelerator."""
import errno
import json
import os
from pathlib import Path, PureWindowsPath
from runpy import run_path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch


ENTRY = run_path(str(Path(__file__).with_name('test_accelerator_start.py')))
S = ENTRY['FIXTURES'].S


def rejected():
    error = OSError('private-location')
    error.winerror = 206
    return error


class WindowsPaths(unittest.TestCase):
    def pair(self):
        fixture = ENTRY['StartTests']()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        return fixture

    def test_short_and_long_checkout_boundaries_use_utf16_units(self):
        for key, tail in S.SKILL_TAIL.items():
            # C:\ + parent name + separator + release tail + terminating NUL.
            base = 'C:\\' + 'a' * (255 - tail)
            self.assertIsNone(S.windows_path_advice(**{key: base}))
            for extra, excess in (('b', 1), ('\U0001f4c1', 2)):
                report = S.windows_path_advice(**{key: base + extra})
                self.assertEqual(report['excess_units'], {key: excess})
                self.assertFalse(report['blocking'])
                self.assertNotIn(base, json.dumps(report))

    def test_work_and_temporary_are_independent_without_scratch_writes(self):
        long = 'C:\\private-location\\' + 't' * 205
        with patch.object(tempfile, 'tempdir', None), patch.dict(os.environ, TMPDIR=long, TEMP='C:\\other'), \
                patch.object(tempfile, 'gettempdir', side_effect=AssertionError):
            advice = S.windows_path_advice(work_parent='C:\\Work', temporary=S._temporary_hint())
        self.assertEqual(list(advice['excess_units']), ['temporary'])
        self.assertNotIn('private-location', json.dumps(advice))
        advice = S.windows_path_advice(work_parent=long, temporary='C:\\Tmp')
        self.assertEqual(list(advice['excess_units']), ['workspace'])

    def test_long_readable_location_keeps_pair_ready_and_drift_separate(self):
        fixture = self.pair()
        entry = ENTRY['load'](fixture.entries['oaa'])
        with patch.object(sys, 'platform', 'win32'), patch.object(tempfile, 'tempdir', 'C:\\' + 't' * 202):
            clean = entry.start('migration', workspace=fixture.folder, host='codex')
            self.assertEqual(clean['next_action'], 'assess_together')
            self.assertIn('temporary', entry.diagnostic(clean)['windows_path_risks'])
            script = fixture.entries['dma']
            changed = script.read_bytes().replace(b'\n', b'\r\n')
            script.write_bytes(changed)
            result = entry.start('migration', workspace=fixture.folder, host='codex')
        self.assertEqual(result['next_action'], 'recover')
        self.assertEqual(result['setup']['dma']['status'], 'drift')
        self.assertIn('clean copy', result['message'])
        self.assertNotIn('reason', result)
        self.assertEqual(script.read_bytes(), changed)

    def test_unreadable_companion_stops_only_the_affected_work(self):
        fixture = self.pair()
        for owner, peer, focus in (('dma', 'oaa', 'models'), ('oaa', 'dma', 'artifacts')):
            entry = ENTRY['load'](fixture.entries[owner])
            verifier = entry._verifier()
            original = verifier._snapshot

            def inspect(folder, name):
                if name == entry.NAMES[peer]:
                    raise rejected()
                return original(folder, name)

            with patch.object(sys, 'platform', 'win32'), patch.object(entry, '_verifier', return_value=verifier), \
                    patch.object(verifier, '_snapshot', side_effect=inspect), \
                    patch.object(verifier, 'migration_interview', side_effect=AssertionError):
                for intent in ('migration', 'refactor', 'pre-migration-refactor', 'resume'):
                    result = entry.start(intent, workspace=fixture.folder, host='cursor')
                    self.assertEqual(result['pending_setup'], [peer])
                    self.assertEqual(result['next_action'], 'recover')
                    self.assertFalse(result['authorizes_read'] or result['authorizes_write'] or result['created_project'])
                    diagnostic = entry.diagnostic(result)
                    self.assertEqual(diagnostic['first_hold'], 'windows_path_too_long')
                    self.assertNotIn('private-location', json.dumps(result))
                    self.assertNotIn(str(fixture.folder), json.dumps(diagnostic))
                solo = entry.start('net-new', focus=focus, workspace=fixture.folder, host='cursor')
                self.assertEqual(solo['next_action'], 'existing_workflow')

    def test_error_requires_windows_length_code(self):
        with patch.object(sys, 'platform', 'win32'):
            self.assertTrue(S.windows_path_error(rejected()))
            entry = ENTRY['START']
            for error in (rejected(), OSError(errno.ENAMETOOLONG, 'private-location')):
                with patch.object(entry, '_verifier', side_effect=error):
                    report = entry.start('migration', host='codex')
                    self.assertEqual(report['pending_setup'], ['verified-entry'])
                    self.assertFalse(report['authorizes_write'] or report['authorizes_read'])
                    self.assertNotIn('private-location', json.dumps(report))
            self.assertTrue(S.windows_path_error(OSError(errno.ENAMETOOLONG, 'fixture')))
            for error in (FileNotFoundError(), PermissionError('206'), ValueError('path too long'),
                          UnicodeDecodeError('utf-8', b'\xff', 0, 1, 'invalid')):
                self.assertFalse(S.windows_path_error(error))
        with patch.object(sys, 'platform', 'darwin'):
            self.assertFalse(S.windows_path_error(rejected()))
            self.assertFalse(S.windows_path_error(OSError(errno.ENAMETOOLONG, 'fixture')))

    def test_workspace_error_stops_before_resume_or_creation(self):
        fixture = self.pair()
        entry = ENTRY['load'](fixture.entries['dma'])
        verifier = entry._verifier()
        with patch.object(sys, 'platform', 'win32'), patch.object(entry, '_verifier', return_value=verifier), \
                patch.object(verifier, '_work_parent', side_effect=rejected()):
            for intent in ('resume', 'refactor', 'net-new', 'migration'):
                result = entry.start(intent, host='claude_code', workspace=fixture.folder)
                self.assertEqual(result['pending_setup'], ['workspace'])
                self.assertEqual(result['reason'], 'windows_path_too_long')
                self.assertFalse(result['authorizes_write'] or result['created_project'])
                self.assertNotIn('private-location', json.dumps(result))
            unknown = entry.start('migration', workspace=fixture.folder)
            self.assertEqual(unknown['next_action'], 'recover')
            self.assertEqual(unknown['setup']['task']['first_hold']['step'], 'host')
            self.assertNotIn('setup', entry.start('tour'))

    def test_review_keeps_private_folder_checks_and_never_creates_a_copy(self):
        entry = ENTRY['START']
        setup = {k: {'root': None} for k in entry.NAMES}
        request = dict(reason='windows_path_too_long', setup=setup)
        folder = Path.cwd().anchor
        target = Path(folder) / 'Work'
        with patch.object(sys, 'platform', 'win32'), patch.object(entry, '_verifier', return_value=S), \
                patch.object(S, '_work_parent', return_value=str(target)) as check, \
                patch.object(S, '_api_helper') as guard, patch.object(S, '_stat', return_value=None) as stat:
            guard.return_value._safe_location.return_value = target
            checked = entry.review_windows_folder(request, target)
            self.assertEqual(checked['next_action'], 'confirm_clean_copy')
            self.assertFalse(checked['authorizes_write'] or checked['created_project'])
            check.assert_called_once_with(target, setup)
            for purpose in ('workspace', 'temporary'):
                retry = entry.review_windows_folder(request, target, purpose=purpose)
                self.assertEqual(retry['next_action'], 'recheck_location')
                self.assertFalse(retry['authorizes_write'])
            stat.return_value = object()
            self.assertEqual(entry.review_windows_folder(request, target)['next_action'], 'recover')
            stat.return_value = None
            guard.return_value._safe_location.return_value = target / ('a' * 120)
            self.assertEqual(entry.review_windows_folder(request, target)['next_action'], 'recover')
            guard.return_value._safe_location.side_effect = ValueError('local_unsynced_storage_required')
            self.assertEqual(entry.review_windows_folder(request, target)['next_action'], 'recover')
            guard.return_value._safe_location.side_effect = None
            check.side_effect = ValueError('app_storage_unverified')
            self.assertEqual(entry.review_windows_folder(request, target)['next_action'], 'recover')
            with self.assertRaises(entry.SetupSelectionError):
                entry.review_windows_folder({'setup': setup}, target)

    def test_long_checkout_forecast_uses_real_conventional_layout(self):
        entry = ENTRY['START']
        for key, name in entry.CHECKOUTS.items():
            self.assertIsNone(S.windows_path_advice(**{key: 'C:\\Work\\' + name + '\\skills'}))
            deep = 'C:\\' + 'Workspace\\' * 19 + name + '\\skills'
            self.assertIn(key, S.windows_path_advice(**{key: deep})['excess_units'])
        fixture = self.pair()
        # Open the same synthetic pair at two actual depths. Keep test files
        # themselves below legacy limits even on a short-path-only host.
        folder = fixture.folder
        nested = folder / ('w' * max(1, 117 - len(str(folder))))
        nested.mkdir()
        before = {}
        for role, path in fixture.entries.items():
            before[role] = ENTRY['load'](path).start('refactor', host='codex', workspace=folder)
        for name in entry.CHECKOUTS.values():
            (folder / name).rename(nested / name)
        for role, path in fixture.entries.items():
            test_entry = ENTRY['load'](nested / path.relative_to(folder))
            with patch.object(sys, 'platform', 'win32'):
                after = test_entry.start('refactor', host='codex', workspace=nested)
            self.assertEqual(before[role]['next_action'], after['next_action'])
            self.assertIn('dma', after['setup']['windows_path_advice']['excess_units'])
            self.assertEqual(after['setup'][role]['identity_sha256'], before[role]['setup'][role]['identity_sha256'])
        with patch.object(sys, 'platform', 'darwin'), patch.object(tempfile, 'tempdir', '/private/' + 'z' * 205):
            report = test_entry.start('refactor', host='codex', workspace=nested)
            self.assertNotIn('windows_path_advice', report['setup'])
            self.assertEqual(report['next_action'], 'assess_together')

    def test_release_tree_fits_a_125_unit_checkout(self):
        package = ENTRY['SCRIPTS'].parents[2]
        key = 'dma' if ENTRY['SCRIPTS'].parent.name == S.DMA else 'oaa'
        # CI checks the source tree, including examples that startup never scans.
        # Exclude private working directories and never follow a link or junction.
        def fail(error):
            raise error
        scanned = 0
        for folder, children, files in os.walk(package, onerror=fail):
            base = Path(folder)
            if base == package:
                children[:] = [d for d in children if d in {
                    'skills', 'scripts', 'tests', 'docs', 'harness', 'integrations',
                    '.github', '.cursor', 'browser_tests'}]
            children[:] = [d for d in children if d not in S.IGNORE and
                           not (base / d).is_symlink() and
                           not getattr((base / d).lstat(), 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT]
            for name in files:
                relative = (base / name).relative_to(package).as_posix()
                units = len(relative.encode('utf-16-le')) // 2
                self.assertLessEqual(125 + 1 + units, 259, relative)
                if relative.startswith('skills/'):
                    self.assertLessEqual(units - len('skills/'), S.SKILL_TAIL[key], relative)
                    scanned += 1
        self.assertGreater(scanned, 0)
        for length in (105, 125):
            checkout = 'C:\\' + 'a' * (length - 3)
            self.assertIsNone(S.windows_path_advice(dma=checkout + '\\skills', oaa=checkout + '\\skills'))

    def test_incomplete_or_absent_peer_offers_short_folder_before_any_parser(self):
        fixture = self.pair()
        nested = fixture.folder / ('x' * max(1, 101 - len(str(fixture.folder))))
        nested.mkdir()
        for name in ENTRY['START'].CHECKOUTS.values():
            (fixture.folder / name).rename(nested / name)
        dma = nested / fixture.entries['dma'].relative_to(fixture.folder)
        entry = ENTRY['load'](nested / fixture.entries['oaa'].relative_to(fixture.folder))
        with patch.object(sys, 'platform', 'win32'):
            dma.rename(nested / 'saved-entry')
            for status in ('incomplete', 'missing'):
                with self.subTest(status=status):
                    report = entry.start('migration', workspace=nested, host='codex', model_parsers=True)
                    self.assertEqual(report['setup']['dma']['status'], status)
                    self.assertEqual(report['pending_setup'], ['dma'])
                    self.assertTrue(report['setup']['windows_path_advice']['blocking'])
                    self.assertEqual(report['next_action'], 'recover')
                    self.assertEqual(report['choices'][0], 'Check a shorter private folder')
                    self.assertNotIn('parser_check', report['setup'])
                    self.assertNotIn('interview', report)
                    self.assertFalse(report['authorizes_write'] or report['authorizes_read'])
                    self.assertNotIn(str(nested), json.dumps(entry.diagnostic(report)))
                if status == 'incomplete':
                    dma.parents[2].rename(nested / 'saved-skills')
            with patch.object(Path, 'cwd', return_value=nested / entry.CHECKOUTS['oaa']):
                report = entry.start('refactor', host='cursor')
                self.assertEqual(report['reason'], 'incomplete_windows_checkout')
                self.assertEqual(entry.start('net-new', focus='artifacts', host='cursor')['next_action'],
                                 'existing_workflow')

    def test_checkout_preflight_needs_no_existing_pair_or_write(self):
        entry = ENTRY['START']
        target = Path(Path.cwd().anchor) / 'Work'
        with patch.object(sys, 'platform', 'win32'), patch.object(entry, '_verifier', return_value=S), \
                patch.object(S, '_work_parent'), patch.object(S, '_api_helper') as guard, \
                patch.object(S, '_stat', return_value=None):
            guard.return_value._safe_location.side_effect = lambda p: p
            report = entry.preflight_windows_checkout(target)
            self.assertEqual(report['next_action'], 'confirm_clean_copy')
            self.assertFalse(report['authorizes_read'] or report['authorizes_write'] or report['created_project'])
            deep = entry.preflight_windows_checkout(target / ('x' * 115))
            self.assertEqual(deep['next_action'], 'recover')
            guard.return_value._safe_location.side_effect = ValueError('app_storage_unverified')
            held = entry.preflight_windows_checkout(target)
            self.assertEqual(held['reason'], 'app_storage_unverified')
            self.assertIn('lasting folder', held['message'])

    def test_workspace_review_observes_artifact_adjacency_but_not_for_scratch(self):
        entry = ENTRY['START']
        target = Path(Path.cwd().anchor) / 'Work'
        setup = {'oaa': {'root': str(target / entry.CHECKOUTS['oaa'] / 'skills')},
                 'dma': {'root': None}, 'new_artifact': True}
        request = dict(reason='app_storage_unverified', setup=setup)
        with patch.object(sys, 'platform', 'win32'), patch.object(entry, '_verifier', return_value=S), \
                patch.object(S, '_work_parent'), patch.object(S, '_api_helper') as guard:
            guard.return_value._safe_location.side_effect = lambda p: p
            for purpose, folder, action in (('workspace', target, 'recheck_location'),
                                             ('workspace', target / 'Other', 'recover'),
                                             ('temporary', target / 'Other', 'recheck_location')):
                self.assertEqual(entry.review_windows_folder(request, folder, purpose=purpose)['next_action'], action)

    def test_app_roots_and_mixed_aliases_never_pass_as_work_folders(self):
        win = ENTRY['load'](ENTRY['SCRIPTS'] / 'windows_files.py')
        expanded = PureWindowsPath(r'C:\Work Space\Local Data')
        short = PureWindowsPath(r'C:\WORKSP~1\LOCALD~1')
        with patch.dict(os.environ, LOCALAPPDATA=r'C:\WORKSP~1\Local Data'), patch.object(win, '_api') as api:
            for path in (PureWindowsPath(r'C:\Users\Analyst\AppData\Local'), expanded):
                with self.assertRaisesRegex(ValueError, 'app_storage_unverified'):
                    win.check_durable_location(path, path, short)
            api.assert_not_called()

    def test_app_storage_reason_reaches_chat_before_workspace_use(self):
        fixture = self.pair()
        for role, script in fixture.entries.items():
            entry = ENTRY['load'](script)
            verifier = entry._verifier()
            with patch.object(sys, 'platform', 'win32'), patch.object(entry, '_verifier', return_value=verifier), \
                    patch.object(verifier, '_work_parent', side_effect=ValueError('app_storage_unverified')):
                for intent in ('migration', 'refactor', 'pre-migration-refactor', 'net-new', 'resume'):
                    with self.subTest(role=role, intent=intent):
                        result = entry.start(intent, workspace=fixture.folder)
                        self.assertEqual(result['reason'], 'app_storage_unverified')
                        self.assertIn('lasting folder', result['message'])
                        self.assertFalse(result['authorizes_write'] or result['authorizes_read'])
                        self.assertEqual(entry.diagnostic(result)['first_hold'], result['reason'])

    def test_tour_and_unsure_ignore_parser_option_without_inspecting_setup(self):
        for script in self.pair().entries.values():
            entry = ENTRY['load'](script)
            with patch.object(entry, '_setup', side_effect=AssertionError):
                for intent in ('tour', 'unsure'):
                    self.assertEqual(entry.start(intent, model_parsers=True), entry.start(intent))
                with self.assertRaises(entry.SetupSelectionError):
                    entry.start('unsure', model_parsers=True, save_only=True)
                with self.assertRaises(entry.SetupSelectionError):
                    entry.start('tour', model_parsers=True, check_branch=True)
