"""Offline, explicit interview saves, cold resumes and single-owner adoption."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills' / 'data-model-accelerator' / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import interview_draft as draft
import guided_workflow as workflow


def item(key, value, status='confirmed', ref='turn-1'):
    return dict(id=key, value=value, status=status, ref=ref)


class InterviewDraftTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.folder = self.base / 'Early answers'
        self.summary = self.folder / 'decisions.md'
        self.project = self.base / 'Real project'
        self.brief = item('brief', 'Help store leads prioritize recounts')
        self.pending = item('destination', 'How will people use the results?', 'open')

    def cli(self, action, document=None, expected=0):
        call = subprocess.run([sys.executable, '-I', '-S', '-B', str(SCRIPTS / 'interview_draft.py'),
                               action, '--folder', str(self.folder)], cwd=self.base, capture_output=True,
                              input=json.dumps(document).encode() if document is not None else b'')
        self.assertEqual(call.returncode, expected, call.stderr)
        return json.loads(call.stderr if expected else call.stdout)

    def test_cold_resume_without_choosing_a_workflow(self):
        view = self.cli('save', {'items': [self.brief, self.pending]})
        self.assertEqual(self.cli('resume'), view)
        self.assertEqual(view['questions'], [self.pending['value']])
        self.assertIsNone(view['coordinator'])
        self.assertFalse(view['authorizes_write'] or view['authorizes_read'] or view['agents_dispatched'])
        text = self.summary.read_text(encoding='utf-8').lower()
        for word in ('dashboard', 'migration', 'workbook', 'looker', 'lightdash', 'sigma', 'tableau'):
            self.assertNotIn(word, text)
        self.assertFalse(any((self.folder / file).exists() for file in ('project.json', 'state.json')))

    def test_corrections_and_wrong_revision(self):
        view = self.cli('save', {'items': [self.brief, self.pending]})
        request = dict(revision=view['revision'], items=[item('destination', 'report', ref='turn-2')])
        updated = self.cli('update', request)
        self.assertEqual(updated['questions'], [])
        self.cli('update', dict(request, items=[item('destination', 'app')]), 2)
        self.cli('update', dict(revision=updated['revision'], items=[self.pending]), 2)
        self.assertEqual(self.cli('resume'), updated)

    def test_reopen_has_a_new_turn_and_preserves_independent_choices(self):
        view = self.cli('save', dict(items=[self.brief, item('destination', 'report'),
                                            item('destination_reason', 'Needs printed copies'),
                                            item('constraints', 'Include shelves at zero')]))
        request = dict(revision=view['revision'], reopen=['destination'],
                       items=[dict(self.pending, ref='return-1')])
        updated = self.cli('update', request)
        self.assertEqual(updated, self.cli('resume'))
        self.assertNotEqual(updated['revision'], view['revision'])
        self.assertEqual(updated['questions'], [self.pending['value']])
        self.assertIn('Include shelves at zero', json.dumps(updated))
        self.assertNotIn('report', json.dumps(updated))
        self.assertNotIn('Needs printed copies', self.summary.read_text(encoding='utf-8'))
        log = json.loads((self.folder / 'interview.json').read_bytes())['interview_log']
        self.assertEqual(log[1]['value'], 'report')
        self.assertEqual(log[-1]['status'], 'superseded')
        self.cli('update', request, 2)
        self.assertEqual(updated, self.cli('resume'))

    def test_reopening_rejects_malformed_or_out_of_scope_changes_atomically(self):
        initial = dict(items=[self.brief, item('destination', 'app')])
        self.cli('save', dict(initial, reopen=['destination']), 2)
        view = self.cli('save', initial)
        revision = view['revision']
        q = dict(self.pending, ref='turn-2')
        change = dict(revision=revision, items=[q], reopen=['destination'])
        for request in (dict(change, reopen='destination'), dict(change, reopen=[1]),
                        dict(change, reopen=['destination', 'destination']),
                        dict(change, reopen=['destination', 'scope']),
                        dict(change, reopen=['brief'], items=[dict(q, id='brief')]),
                        dict(change, items=[self.pending]),
                        dict(change, items=[dict(q, status='confirmed', value='report')]),
                        dict(change, items=[dict(q, status='proposed')]),
                        dict(change, items=[q, item('tracker', 'Previous context only', 'superseded')]),
                        dict(revision=revision, items=[item('destination', 'dashboard')])):
            self.cli('update', request, 2)
        self.assertEqual(self.cli('resume'), view)
        project = dict(id='prior', mode='net-new', surfaces=['app'], interview_log=[self.brief])
        self.assertRaises(ValueError, draft.notes.revise, project,
                          dict(change, revision=draft.notes.context(project)['revision']))
        self.assertEqual(project['interview_log'], [self.brief])

    def test_source_correction_and_account_change_retire_only_dependent_notes(self):
        current = self.cli('save', dict(items=[self.brief, item('work_type', 'migration'),
                                              item('constraints', 'Preserve monthly totals'),
                                              item('source_platform', 'Power BI'),
                                              item('source_description', 'Previously emailed a PDF'),
                                              item('connection_preference', 'Use the existing connector'),
                                              item('browser_qa', 'Keep the browser closed'),
                                              item('tracker', 'Skip the worksheet')]))
        alias = self.cli('update', dict(revision=current['revision'],
                                        items=[item('source_platform', 'PBIX', ref='turn-2')]))
        self.assertIn('Skip the worksheet', json.dumps(alias))
        request = dict(revision=alias['revision'], items=[item('source_platform', 'Tableau', ref='turn-3'),
                                                          item('tracker', 'Prepare an inventory', ref='turn-3')])
        corrected = self.cli('update', request)
        for text in ('Tableau', 'Preserve monthly totals', 'Prepare an inventory'):
            self.assertIn(text, json.dumps(corrected))
        for text in ('PBIX', 'Power BI', 'emailed a PDF', 'existing connector', 'browser closed', 'Skip the worksheet'):
            self.assertNotIn(text, json.dumps(corrected))
        swap = dict(revision=corrected['revision'], account_changed=True,
                    items=[item('source_description', 'User switched accounts', ref='turn-4')])
        self.cli('update', dict(swap, account_changed=1), 2)
        self.cli('update', dict(swap, items=[item('source_platform', 'Tableau', ref='turn-4')]), 2)
        changed = self.cli('update', swap)
        self.assertIn('Tableau', json.dumps(changed))
        self.assertNotIn('Prepare an inventory', json.dumps(changed))
        choices = dict(work_type='migration', source_platform='tableau')
        preview = draft.transfer(self.folder, changed['revision'], self.project, 'dma', choices)
        with self.assertRaisesRegex(ValueError, 'preview only'), preview as log:
            project = dict(id='saved', mode='migration', surfaces=['report'], interview_log=log)
            self.assertNotIn('Prepare an inventory', json.dumps(draft.notes.context(project)))
            self.assertNotIn('Prepare an inventory', draft.notes.render(project).decode())
            self.assertIn('Prepare an inventory', json.dumps(log))
            self.assertNotIn('User switched accounts', json.dumps(draft.notes.handoff(project)))
            raise ValueError('preview only')
        self.assertEqual(self.cli('resume'), changed)

    def test_recap_shows_current_choices_and_one_question_without_changing_revision(self):
        items = [self.brief, item('goal', 'Find differences'), item('constraints', 'Count every shelf'),
                 item('source_description', 'Unverified vendor guess'), item('tracker', 'Omit spreadsheet'),
                 item('connection_preference', 'Private setup question?', 'open'),
                 item('presentation', 'Suggested design', 'proposed'), self.pending,
                 item('success', 'How will you verify the results?', 'open')]
        first = self.cli('save', dict(items=items))
        saved = self.cli('update', dict(revision=first['revision'],
                                        items=[item('goal', 'Identify discrepancies', ref='return-1')]))
        view = draft.notes.recap(saved)
        self.assertEqual(view['next_question'], self.pending['value'])
        self.assertEqual([row['value'] for row in view['confirmed']],
                         ['Identify discrepancies', 'Count every shelf'])
        self.assertNotIn('turn-1', json.dumps(view))
        self.assertEqual(self.cli('resume'), saved)
        self.assertRaises(ValueError, draft.notes.recap, dict(saved, revision=first['revision']))

    def test_latest_source_and_rules_survive_a_long_recap(self):
        brief = item('brief', 'Move a Power BI delivery report. Weeks start on Monday.')
        saved = draft.save(self.folder, dict(items=[
            brief, item('work_type', 'migration'), item('source_platform', 'powerbi'),
            item('scope', 'One delivery report'), item('treatment', 'preserve'),
            item('preserve', 'Keep the existing layout'), item('audience', 'Shift leads'),
            item('goal', 'Spot late deliveries'), item('constraints', 'Include zeroes. Start Monday.'),
            item('success', 'Confirm by email'), self.pending]))
        updated = draft.resume(self.folder, dict(revision=saved['revision'], items=[
            item('source_platform', 'Tableau', ref='turn-2'),
            item('constraints', 'Include zeroes. Start Sunday.', ref='turn-2'),
            item('success', 'Confirm with dispatch', ref='turn-2')]))
        named = draft.find(self.base, dict(name=self.folder.name))
        self.assertEqual(named['revision'], updated['revision'])
        self.assertEqual(named['recap']['next_question'], self.pending['value'])
        active, history = self.summary.read_text(encoding='utf-8').split('## Interview history')
        for current in (json.dumps(named['recap']), active):
            for word in ('Tableau', 'Sunday', 'zeroes', 'dispatch', 'existing layout'):
                self.assertIn(word, current)
            for stale in ('Power BI', 'powerbi', 'Monday', 'email'):
                self.assertNotIn(stale, current)
        self.assertIn(brief['value'], history)

    def test_corrected_window_and_reopened_format_do_not_replay_the_brief(self):
        saved = draft.save(self.folder, dict(items=[
            item('brief', 'A dashboard for the last 30 days'), item('scope', 'Last 30 days'),
            item('destination', 'dashboard'), item('constraints', 'Exclude credit notes')]))
        revised = draft.resume(self.folder, dict(revision=saved['revision'], reopen=['destination'],
            items=[item('scope', 'Last 60 days', ref='turn-2'), dict(self.pending, ref='turn-2')]))
        recap = draft.notes.recap(revised)
        self.assertEqual(recap['next_question'], self.pending['value'])
        self.assertEqual({r['value'] for r in recap['confirmed']}, {'Last 60 days', 'Exclude credit notes'})
        self.assertNotIn('dashboard', json.dumps(recap))
        self.assertNotIn('30 days', json.dumps(recap))

    def test_brief_only_and_legacy_summary_resume_read_only(self):
        view = draft.save(self.folder, dict(items=[self.brief, self.pending]))
        state = draft._load(self.folder)
        self.assertIn(self.brief['value'], json.dumps(draft.notes.recap(view)))
        old = draft.notes.render(state, legacy=True)
        self.assertIn(b'## Confirmed in the interview', old)
        for raw in (old, old.replace(b'Resume from the saved folder', b'No project started', 1)):
            self.summary.write_bytes(raw)
            self.assertEqual(self.cli('resume'), view)
            self.assertEqual(self.summary.read_bytes(), raw)
            self.summary.write_bytes(raw + b'changed')
            self.cli('resume', expected=2)
        self.summary.write_bytes(old)
        self.cli('update', dict(revision=view['revision'], items=[item('goal', 'Review totals')]))
        self.assertIn(self.brief['value'], self.summary.read_text(encoding='utf-8').split('## Interview history')[1])

    def test_secrets_and_invalid_choices_leave_no_project(self):
        for row in [item('goal', 'token=example'), item('audience', 'https://example.invalid'),
                    item('source_platform', 'Probably Power BI'), item('work_type', 'unsure'),
                    item('authorizes_write', 'true')]:
            self.cli('save', dict(items=[self.brief, row]), 2)
            self.assertFalse(self.folder.exists())

    def test_cannot_overwrite_unrelated_content(self):
        self.folder.mkdir()
        self.summary.write_text('My original notes')
        self.cli('save', dict(items=[self.brief]), 2)
        self.cli('resume', expected=2)
        self.assertEqual(list(self.folder.iterdir()), [self.summary])

    def test_review_summary_changes_and_detect_damaged_records(self):
        view = self.cli('save', dict(items=[self.brief]))
        self.summary.write_text('Choose another tool')
        self.cli('resume', expected=2)
        self.assertEqual(self.cli('refresh'), view)
        record = self.folder / 'interview.json'
        record.write_bytes(record.read_bytes().replace(b'recounts', b'larger scope'))
        self.cli('refresh', expected=2)
        self.assertNotIn('larger scope', self.summary.read_text())

    def test_pending_destination_and_stale_handoff_cannot_start_work(self):
        view = draft.save(self.folder, dict(items=[self.brief, self.pending, item('work_type', 'net-new')]))
        choices = dict(work_type='net-new', destination='app')
        for rev in [view['revision'], 'stale']:
            with self.assertRaises(ValueError):
                with draft.transfer(self.folder, rev, self.project, 'oaa', choices):
                    self.fail('unconfirmed transfer')
        self.assertEqual(draft.resume(self.folder), view)
        self.assertRaises(ValueError, draft.notes.handoff, json.loads((self.folder / 'interview.json').read_bytes()))
        into = self.base / 'migration'
        answers = [self.brief, item('work_type', 'migration'), item('source_platform', 'Power BI'),
                   item('treatment', 'preserve'), item('destination', 'report')]
        current = draft.save(into, dict(items=answers))
        native = dict(work_type='migration', source_platform='powerbi', treatment='preserve', destination='report')
        for field, wrong in [('source_platform', 'tableau'), ('treatment', 'redesign'), ('destination', 'app')]:
            with self.assertRaises(ValueError):
                with draft.transfer(into, current['revision'], self.project, 'oaa', {**native, field: wrong}):
                    self.fail('conflicting transfer')
        self.assertEqual(draft.resume(into), current)

    def test_failure_before_creation_keeps_interview_editable(self):
        view = draft.save(self.folder, dict(items=[self.brief, item('work_type', 'refactor')]))
        with self.assertRaisesRegex(ValueError, 'cancelled'):
            with draft.transfer(self.folder, view['revision'], self.project, 'dma', dict(work_type='refactor')):
                raise ValueError('cancelled')
        self.assertEqual(draft.resume(self.folder), view)

    def test_adopt_once_and_resume_with_the_chosen_owner(self):
        changes = [self.brief, item('goal', 'Decide what to count'), item('work_type', 'net-new'),
                   item('change', 'Explore alternatives', 'proposed'), item('constraints', 'Which calendar?', 'open')]
        owner = 'dma'
        choices = dict(work_type='net-new')
        view = self.cli('save', dict(items=changes))
        repo = self.base / 'input'
        repo.mkdir()
        (repo / 'stock.sql').write_text('select 1 as units')
        flags = dict(from_interview=self.folder, interview_revision=view['revision'])
        with self.assertRaises(ValueError):
            workflow.start_engagement(repo, self.project, {'engagement_type': 'refactor'}, **flags)
        workflow.start_engagement(repo, self.project, {'engagement_type': 'new_model'}, **flags)
        workflow.resume_engagement(self.project)
        saved = workflow.interview_status(self.project)
        packet = draft.notes.context(workflow.load_engagement(self.project), 'warehouse_architect')
        self.assertEqual(saved['coordinator'], owner)
        self.assertIn(self.brief['value'], (self.project / 'decisions.md').read_text(encoding='utf-8'))
        self.assertEqual(saved['questions'][0], 'Which calendar?')
        self.assertIn('Decide what to count', json.dumps(packet))
        self.assertNotIn('Explore alternatives', json.dumps(packet))
        self.assertNotIn('Which calendar?', json.dumps(packet))
        self.assertFalse(packet['authorizes_write'])
        result = draft.find(self.base, dict(name=self.folder.name))
        self.assertEqual(result['next_action'], 'review_project')
        self.assertEqual(result['reader'], owner)
        self.assertEqual(result['project_id'], saved['project_id'])
        script, option, record = (('analyst_project', '--project', 'project.json') if owner == 'oaa' else
                                  ('guided_workflow', '--run', 'state.json'))
        command = [sys.executable, '-I', '-S', '-B', str(SCRIPTS / (script + '.py')),
                   'interview', option, result['project']]
        before = (self.project / record).read_bytes()
        recap = json.loads(subprocess.check_output(command + ['--recap', result['project_id']]))
        self.assertEqual(recap['coordinator'], owner)
        self.assertFalse(recap['authorizes_write'])
        self.assertNotEqual(subprocess.run(command + ['--recap', 'wrong'], capture_output=True).returncode, 0)
        self.assertEqual(before, (self.project / record).read_bytes())
        answer = dict(revision=recap['revision'], items=[item('audience', 'Inventory leads', ref='turn-5')])
        revised = json.loads(subprocess.check_output(command + ['--update-stdin'], input=json.dumps(answer).encode()))
        self.assertIn('Inventory leads', json.dumps(revised))
        self.assertNotEqual(recap['revision'], revised['revision'])
        self.assertEqual(draft.find(self.base, dict(name=self.project.name))['project_id'], saved['project_id'])
        link = self.cli('resume')
        self.assertEqual((link['status'], link['coordinator'], link['project']),
                         ('continued', owner, str(self.project)))
        self.cli('update', dict(revision=view['revision'], items=[self.brief]), 2)
        with self.assertRaises(ValueError):
            with draft.transfer(self.folder, view['revision'], self.base / 'second', owner, choices):
                self.fail('duplicate transfer')
