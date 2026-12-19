"""The workspace check is read-only and follows the selected workflow."""
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location('workspace_start', Path(__file__).with_name('test_accelerator_start.py'))
fixtures = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixtures)


class WorkspaceTests(unittest.TestCase):
    setUp = fixtures.StartTests.setUp
    cli = fixtures.StartTests.cli

    def test_explicit_parent_from_either_checkout_matches_the_absolute_workspace(self):
        for role, entry in self.entries.items():
            args = ('--host', 'codex', '--intent', 'net-new', '--workspace')
            absolute = self.cli(role, *args, self.folder)
            relative = self.cli(role, *args, '..', cwd=entry.parents[3])
            self.assertEqual(relative, absolute)
            self.assertEqual(relative['setup']['pair'], 'compatible_entry')
            task = relative['setup']['task']
            self.assertIsNone(task['first_hold'])
            self.assertEqual(Path(task['work_parent']), self.folder)
            self.assertFalse(task['workspace_created'])

    def test_parent_shorthand_does_not_normalize_unsafe_paths(self):
        entry = self.entries['oaa']
        cwd = entry.parents[3]
        opts = ('--host', 'cursor', '--intent', 'net-new', '--save-only')
        self.cli('oaa', *opts, '--workspace', '..', cwd=entry.parents[1], expected=2)
        # A normalization through "link/.." could silently select a different
        # workspace. Reject the path even on hosts without link privileges.
        self.cli('oaa', *opts, '--workspace', self.folder / 'link' / '..', expected=2)
        unsafe = self.cli('oaa', *opts, '--work-parent', self.folder / 'link' / '..', cwd=cwd)
        self.assertEqual(unsafe['setup']['task']['first_hold']['step'], 'workspace')
        outside = self.folder / 'outside'
        outside.mkdir()
        linked = self.folder / 'link'
        try:
            linked.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            verifier = fixtures.FIXTURES.S
            with patch.object(verifier, '_stat', side_effect=ValueError('reparse point')):
                result = verifier.check_task({'host': 'cursor'}, linked, [], [], 'offline')
        else:
            result = self.cli('oaa', *opts, '--work-parent', linked, cwd=cwd)['setup']['task']
        self.assertEqual(result['first_hold']['step'], 'workspace')
        self.assertIsNone(result['work_parent'])

    def test_new_artifact_cannot_use_a_non_sibling_parent(self):
        nested = self.folder / 'private'
        nested.mkdir()
        for role in self.entries:
            for intent, flags in [('net-new', []), ('net-new', ['--focus', 'artifacts']),
                                  ('migration', []), ('refactor', ['--focus', 'artifacts']),
                                  ('pre-migration-refactor', ['--focus', 'artifacts'])]:
                with self.subTest(role=role, intent=intent, flags=flags):
                    result = self.cli(role, '--host', 'codex', '--intent', intent, *flags,
                                      '--work-parent', nested, '--route', 'offline')
                    task = result['setup']['task']
                    self.assertIsNone(task['work_parent'])
                    self.assertEqual(task['first_hold']['step'], 'workspace')
                    self.assertIn('Artifact Accelerator', task['first_hold']['recovery'])
                    if intent == 'net-new':
                        self.assertEqual(result['next_action'], 'recover')
        self.assertEqual(list(nested.iterdir()), [])

    def test_save_only_checks_the_draft_parent_without_routing_or_connecting(self):
        nested = self.folder / 'private'
        nested.mkdir()
        args = ('--save-only', '--host', 'codex', '--work-parent', nested, '--intent')
        for intent in ('net-new', 'migration', 'refactor', 'pre-migration-refactor', 'unsure'):
            result = self.cli('oaa', *args, intent)
            self.assertEqual(result, self.cli('dma', *args, intent))
            self.assertEqual(result['next_action'], 'save_interview')
            self.assertEqual(result['intent'], intent)
            self.assertIn('Record confirmed answers and leave undecided choices open.', result['message'])
            if intent == 'unsure':
                self.assertIn('Leave the project type open.', result['message'])
                self.assertNotIn('Keep the user’s stated goal.', result['message'])
            else:
                self.assertIn('Keep the user’s stated goal.', result['message'])
                self.assertNotIn('Leave the project type open.', result['message'])
            self.assertFalse(result['paired_assessment'] or result['authorizes_read'])
            self.assertFalse({'coordinator', 'interview', 'joint_assessment'} & result.keys())
            task = result['setup']['task']
            self.assertEqual(Path(task['work_parent']), nested)
            self.assertIsNone(task['first_hold'])
            self.assertEqual(task['operations'], {})
            self.assertEqual(task['route'], 'offline')
        for intent in ('tour', 'resume', 'welcome', 'repair'):
            self.cli('dma', *args, intent, expected=2)
        for flags in [('--focus', 'models'), ('--need', 'query'), ('--route', 'mcp'), ('--connections-stdin',)]:
            self.cli('oaa', *args, 'migration', *flags, expected=2)
        blocked = self.cli('dma', '--save-only', '--host', 'codex', '--intent', 'net-new',
                           '--work-parent', self.entries['oaa'].parent)
        self.assertEqual(blocked['next_action'], 'recover')
        self.assertEqual(blocked['setup']['task']['first_hold']['step'], 'workspace')
        self.assertEqual(blocked['message'], blocked['setup']['task']['first_hold']['recovery'])
        self.assertEqual(list(nested.iterdir()), [])

    def test_resume_model_work_and_repairs_keep_the_selected_parent(self):
        nested = self.folder / 'private'
        nested.mkdir()
        for intent, flags in [('resume', []), ('repair', ['--focus', 'artifacts']),
                              ('refactor', []), ('pre-migration-refactor', []),
                              ('migration', ['--focus', 'models']), ('net-new', ['--focus', 'models'])]:
            result = self.cli('dma', '--host', 'codex', '--intent', intent, *flags, '--work-parent', nested)
            self.assertEqual(Path(result['setup']['task']['work_parent']), nested)
            self.assertIsNone(result['setup']['task']['first_hold'])
        self.assertEqual(list(nested.iterdir()), [])

    def test_renamed_oaa_repository_and_installed_skills_are_distinct(self):
        renamed = self.entries['oaa'].parents[3].rename(self.folder / 'renamed')
        outside = self.folder / 'private'
        outside.mkdir()
        args = ('--host', 'codex', '--intent', 'net-new', '--focus', 'artifacts',
                '--companion-root', renamed / 'skills', '--work-parent', outside)
        installed = self.cli('dma', *args)
        self.assertIsNone(installed['setup']['task']['first_hold'])
        verifier = fixtures.FIXTURES.S
        manifest = dict(name=verifier.OAA, version='1.0.0', skills=verifier.OAA_SKILLS)
        (renamed / 'package.json').write_text(json.dumps(manifest), encoding='utf-8')
        checkout = self.cli('dma', *args)
        self.assertEqual(checkout['setup']['task']['first_hold']['step'], 'workspace')
        self.assertIsNone(checkout['setup']['task']['work_parent'])


if __name__ == '__main__':
    unittest.main()
