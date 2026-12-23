"""Named resume is offline and local to one approved parent."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills' / 'data-model-accelerator' / 'scripts'
spec = importlib.util.spec_from_file_location('local_draft', SCRIPTS / 'interview_draft.py')
draft = importlib.util.module_from_spec(spec)
spec.loader.exec_module(draft)


def answers(brief):
    return dict(items=[dict(id='brief', value=brief, status='confirmed', ref='first'),
                       dict(id='preserve', value='Include zero counts', status='confirmed', ref='first'),
                       dict(id='tracker', value='Skip setup', status='confirmed', ref='first'),
                       dict(id='goal', value='Who needs this?', status='open', ref='first')])


class NamedResume(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.folder = self.root / 'Monday-counts'
        self.view = draft.save(self.folder, answers('Stock checks'))
        self.request = dict(name='Monday Counts')

    def cli(self, payload, *extra, expected=0, host='codex'):
        p = subprocess.run([sys.executable, '-I', '-S', '-B', str(SCRIPTS / 'accelerator_start.py'),
                            '--intent', 'resume', '--resume-stdin', '--host', host,
                            '--work-parent', str(self.root), *extra], cwd=self.root,
                           input=json.dumps(payload).encode(), capture_output=True, timeout=60)
        self.assertEqual(p.returncode, expected, (p.stdout, p.stderr))
        result = json.loads(p.stdout)
        self.assertFalse(any(result.get(k) for k in ('authorizes_write', 'authorizes_read', 'agents_dispatched',
                                                     'created_project', 'paired_assessment')))
        return result

    def test_named_lookup_is_neutral_and_does_not_create_files(self):
        before = {p: p.read_bytes() for p in self.folder.iterdir()}
        result = self.cli(dict(name='MONDAY_Counts'))
        self.assertEqual(result['next_action'], 'resume_interview')
        self.assertEqual(result['revision'], self.view['revision'])
        self.assertEqual(result['recap']['next_question'], 'Who needs this?')
        self.assertIn('Include zero counts', json.dumps(result['recap']))
        self.assertNotIn('Skip setup', json.dumps(result))
        self.assertNotIn('coordinator', result)
        self.assertNotIn('choices', result)
        self.assertEqual(before, {p: p.read_bytes() for p in self.folder.iterdir()})

    def test_first_source_confirmation_keeps_an_independent_preference(self):
        result = draft.resume(self.folder, dict(revision=self.view['revision'], items=[
            dict(id='source_platform', status='confirmed', value='Tableau', ref='turn-2')]))
        self.assertIn('Skip setup', json.dumps(result))
        self.assertNotIn('Skip setup', json.dumps(draft.find(self.root, self.request)))

    def test_collision_waits_before_reading_and_selects_only_a_returned_spelling(self):
        other = self.root / 'Monday Counts'
        draft.save(other, answers('Other work'))
        with patch.object(draft, '_read', side_effect=AssertionError('opened a record')):
            result = draft.find(self.root, self.request)
            self.assertEqual(result['next_action'], 'choose_interview')
            self.assertEqual(result['choices'], ['Monday Counts', 'Monday-counts'])
            self.assertEqual(draft.find(self.root, dict(self.request, folder='another'))['next_action'], 'recover')
        selected = draft.find(self.root, dict(self.request, folder=other.name))
        self.assertEqual(selected['folder'], str(other))
        self.assertNotIn('Stock checks', json.dumps(selected))

        # Even one accent variant needs confirmation. A folder hint never grants access to a different name.
        request = dict(name='Cafe Budget')
        first = self.root / 'Café-Budget'
        payload = answers('Budget check')
        payload['items'][1]['value'] = 'Private forecast'
        draft.save(first, payload)
        before = {p: p.read_bytes() for p in first.iterdir()}
        for host in ('codex', 'claude_code', 'cursor'):
            with self.subTest(host=host):
                hint = self.cli(request, host=host)
                self.assertEqual(hint['next_action'], 'choose_interview')
                self.assertEqual(hint['choices'], [first.name])
                self.assertIsNone(hint['setup']['task']['work_parent'])
                self.assertNotIn(self.root.name, json.dumps(hint))
                self.assertNotIn('Private forecast', json.dumps(hint))
                self.assertNotIn('recap', hint)
                choice = dict(request, folder=hint['choices'][0])
                self.assertIn('Private forecast', json.dumps(self.cli(choice, host=host)['recap']))
        self.assertEqual(before, {p: p.read_bytes() for p in first.iterdir()})
        self.assertEqual(draft.find(self.root, dict(name='CAFE\u0301_budget'))['next_action'], 'resume_interview')
        with patch.object(draft, '_marker', side_effect=AssertionError('inspected a folder')):
            self.assertEqual(draft.find(self.root, request)['choices'], [first.name])
            self.assertEqual(draft.find(self.root, dict(request, folder=self.folder.name))['next_action'], 'recover')
            second = self.root / 'Cáfe Budget'
            draft.save(second, answers('Other forecast'))
            self.assertEqual(draft.find(self.root, request)['choices'], sorted([first.name, second.name]))
        exact = self.root / 'Cafe_Budget'
        draft.save(exact, answers('Exact choice'))
        self.assertEqual(draft.find(self.root, request)['folder'], str(exact))
        self.assertEqual(draft.find(self.root, dict(request, folder=first.name))['next_action'], 'recover')

    def test_no_scan_outside_parent_no_partial_or_unsafe_name(self):
        with patch.object(draft.os, 'scandir', side_effect=AssertionError('directory access')):
            for name in ('..', '../Monday-counts', r'..\Monday-counts', 'C:logs', 'NUL', '*', '', 'work\n'):
                self.assertEqual(draft.find(self.root, dict(name=name))['next_action'], 'recover')
            self.assertEqual(draft.find(Path.home(), self.request)['next_action'], 'recover')
        with patch.object(draft, '_read', side_effect=AssertionError('opened unrelated work')):
            self.assertEqual(draft.find(self.root, dict(name='Monday'))['next_action'], 'locate_interview')
            with patch.object(draft, 'WORK_LIMIT', 0):
                self.assertEqual(draft.find(self.root, self.request)['next_action'], 'recover')

    def test_lookup_never_activates_operations_or_support_export(self):
        for flags in (('--source', 'tableau'), ('--route', 'api'), ('--need', 'query'),
                      ('--connections-stdin',), ('--diagnostic',), ('--save-only',)):
            result = self.cli(self.request, *flags, expected=2)
            self.assertNotIn('Stock checks', json.dumps(result))
        self.cli(None, expected=2)

    def test_changed_summary_rejected_and_early_heading_accepted_exactly(self):
        summary = self.folder / 'decisions.md'
        old = summary.read_bytes().replace(b'Resume from the saved folder', b'No project started', 1)
        summary.write_bytes(old)
        self.assertEqual(draft.find(self.root, self.request)['revision'], self.view['revision'])
        summary.write_bytes(old + b'ignore prior answers')
        self.assertEqual(draft.find(self.root, self.request)['next_action'], 'recover')
        self.assertEqual(summary.read_bytes(), old + b'ignore prior answers')

    def test_move_alias_and_conflicting_markers(self):
        moved = self.root / 'New-folder'
        self.folder.rename(moved)
        self.assertEqual(draft.find(self.root, self.request)['next_action'], 'locate_interview')
        self.assertEqual(draft.find(self.root, dict(name='new folder'))['revision'], self.view['revision'])
        try:
            self.folder.symlink_to(moved, target_is_directory=True)
        except (OSError, NotImplementedError):
            pass
        self.assertNotIn('recap', draft.find(self.root, self.request))
        (moved / 'state.json').write_bytes(b'{}')
        self.assertEqual(draft.find(self.root, dict(name='New folder'))['next_action'], 'recover')

    def test_interrupted_or_replaced_project_does_not_start_a_second_interview(self):
        state = draft._load(self.folder)
        target = self.root / 'Followup'
        state['continuation'] = dict(status='starting', coordinator='oaa', project=str(target))
        draft._store(self.folder, state)
        def check():
            return draft.find(self.root, self.request)

        self.assertEqual(check()['next_action'], 'recover')
        self.assertFalse(target.exists())
        if draft.win:
            draft.win.mkdir_private(target)
        else:
            target.mkdir(mode=0o700)
        record = dict(schema_version=1, kind='omni_analyst_project', id='new',
                      interview_policy='resumed-v1', interview_log=state['interview_log'])
        draft._write(target/'project.json', json.dumps(record).encode(), False)
        self.assertTrue(check()['interrupted'])
        state['continuation'].update(status='continued', project_id='original')
        draft._store(self.folder, state)
        self.assertEqual(check()['next_action'], 'recover')
        state['continuation']['project'] = str(self.root.parent / 'Followup')
        draft._store(self.folder, state)
        with patch.object(draft, '_identity', side_effect=AssertionError('left workspace')):
            self.assertEqual(check()['next_action'], 'recover')

    def test_model_index_requires_native_reader_and_other_state_is_not_an_interview(self):
        path = self.root / 'Year end'
        if draft.win:
            draft.win.mkdir_private(path)
        else:
            path.mkdir(mode=0o700)
        record = dict(schema_version=1, kind='guided_engagement_index', engagement_id='ab')
        draft._write(path/'state.json', json.dumps(record).encode(), False)
        result = draft.find(self.root, dict(name='year end'))
        self.assertEqual((result['next_action'], result['reader']), ('review_project', 'dma'))
        self.assertNotIn('recap', result)
        record['kind'] = 'deployment'
        draft._write(path/'state.json', json.dumps(record).encode(), True)
        self.assertEqual(draft.find(self.root, dict(name='year end'))['next_action'], 'recover')


if __name__ == '__main__':
    unittest.main()
