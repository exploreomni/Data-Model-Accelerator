"""Offline guided tour contract. Exercises the checkout's own entry with fictional inputs only."""
import importlib.util
import json
from functools import partial
from pathlib import Path
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location('tour_fixture', Path(__file__).with_name('test_accelerator_start.py'))
fixture = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fixture)
entry = fixture.START


class InteractiveTour(unittest.TestCase):
    def scene(self, *answers):
        result = entry.start('tour', tour_choices=answers)
        self.assertEqual(result['intent'], 'tour')
        self.assertTrue(result['sample_only'])
        for key in ('authorizes_read', 'authorizes_write', 'agents_dispatched', 'paired_assessment',
                    'created_project', 'starts_work'):
            self.assertIs(result[key], False)
        for key in ('setup', 'interview', 'configuration', 'coordinator', 'joint_assessment', 'project'):
            self.assertNotIn(key, result)
        return result

    def test_single_folder_invitation_precedes_setup(self):
        root = fixture.SCRIPTS.parents[2]
        readme = (root / 'README.md').read_text(encoding='utf-8')
        intro = readme.split('## ', 1)[0]
        self.assertIn('Show me around', intro)
        self.assertIn('either accelerator folder', intro)
        self.assertIn('no sign-in', intro.lower())
        self.assertIn('Download ZIP', intro)
        self.assertNotIn('git clone', intro.lower())
        self.assertNotIn('filter mistake', readme.lower())

    def test_sample_is_one_decision_at_a_time(self):
        intro = self.scene()
        self.assertEqual(list(intro['choices']), ['migration', 'refactor', 'build'])
        for amount in ('$900', '$100', '$800'):
            self.assertIn(amount, intro['message'])
        self.assertNotIn('West', intro['message'])
        audience = self.scene('migration')
        self.assertIn('Data Model Accelerator', audience['message'])
        self.assertIn('Artifact Accelerator', audience['message'])
        self.assertNotIn('Excel', audience['message'])
        self.assertEqual(self.scene('1'), audience)
        for choice, label in [('share', 'dashboard'), ('edit', 'workbook'), ('guide', 'App')]:
            with self.subTest(choice=choice):
                step = self.scene('migration', choice)
                self.assertIn('Omni ' + label, step['message'])
                self.assertEqual(list(step['choices']), ['tracker', 'check'])
                self.assertIn('optional Excel', step['message'])

    def test_preview_and_correct_an_intentional_filter_mismatch(self):
        path = ('migration', 'edit', 'tracker')
        table = self.scene(*path)['message']
        for label in ('Assets', '001', '002', '🟨 Owner', '🟨 Decision', '🟨 Priority'):
            self.assertIn(label, table)
        for key, name in [('weekly', 'Weekly Sales'), ('store', 'Store Summary')]:
            question = self.scene(*path, key)['message']
            self.assertIn(name, question)
            self.assertIn('Migrate, Tier 1, order 1', question)
            self.assertIn('deferred', question)
            self.assertIn('confirm', question)
            self.assertIn('| West | $520 | $800 |', question)
            self.assertIn('| Reset | $800 | $800 |', question)
            self.assertNotIn('$280', question)
            for choice in ('filter', 'math', 'help'):
                review = self.scene(*path, key, choice)
                self.assertIn('$280', review['message'])
                self.assertIn('$520 for West', review['message'])
                self.assertIn('Tracker update', review['message'])
                self.assertNotIn('handoff', review)

    def test_skip_tracker_and_navigate_without_retaining_old_choices(self):
        path = ('migration', 'share', 'check')
        self.assertEqual(self.scene('1', '2', '2'), self.scene(*path))
        self.assertEqual(self.scene(*path)['tour_step'], 'compare')
        self.assertNotIn('Tracker update', self.scene(*path, 'filter')['message'])
        self.assertEqual(self.scene(*path, 'back'), self.scene('migration', 'share'))
        self.assertEqual(self.scene(*path, 'back', 'back', 'guide'), self.scene('migration', 'guide'))
        self.assertEqual(self.scene(*path, 'restart'), self.scene())
        self.assertEqual(self.scene('back'), self.scene())
        self.assertEqual(self.scene(*path, 'filter', '2'), self.scene())

    def test_refactor_and_new_examples_have_no_migration_offers(self):
        self.assertIn('shows $900', self.scene('refactor')['message'])
        self.assertEqual(self.scene('build')['navigation']['own'], 'Use my own question')
        for action in ('copies', 'reuse'):
            compare = self.scene('refactor', action)['message']
            self.assertIn('| Weekly Sales | $800 | $800 |', compare)
            self.assertIn('| Store Summary | $800 | $800 |', compare)
            self.assertNotIn('Excel', compare)
        self.assertIn('drift', self.scene('refactor', 'copies')['message'])
        self.assertIn('Net sales', self.scene('build', 'total')['message'])
        regions = self.scene('build', 'regions')['message']
        self.assertIn('West $520', regions)
        self.assertIn('East $280', regions)
        self.assertNotIn('tracker', regions)

    def test_regional_comparison_shows_proportional_bars_and_readable_amounts(self):
        message = self.scene('build', 'regions')['message']
        self.assertIn('$240', message)
        self.assertIn('$800', message)
        rows = [line.split() for line in message.splitlines() if '█' in line]
        self.assertEqual(rows, [['West', '$520', '█' * 13], ['East', '$280', '█' * 7]])
        guide = (fixture.SCRIPTS.parent / 'references/start-omni.md').read_text(encoding='utf-8')
        chart = message.split('```text\n', 1)[1].split('\n```', 1)[0]
        self.assertIn(chart, guide)

    def test_every_offered_path_terminates_or_restarts(self):
        def walk(path):
            self.assertLessEqual(len(path), 5)
            scene = self.scene(*path)
            self.assertEqual(scene['tour_choices'], path)
            self.assertTrue(scene['message'].startswith('**Sample**'))
            self.assertEqual(scene['message'].count('**Sample**'), 1)
            self.assertEqual(self.scene(*path, 'back'), self.scene(*path[:-1]))
            self.assertEqual(self.scene(*path, 'restart'), self.scene())
            stopped = self.scene(*path, 'stop')
            self.assertEqual(stopped['next_action'], 'end_tour')
            self.assertIn('Sample', stopped['message'])
            handoff = self.scene(*path, 'own')
            self.assertEqual(handoff['next_action'], 'handoff')
            self.assertNotIn('Sample', handoff['message'])
            self.assertEqual(handoff, self.scene('own'))
            if scene['tour_step'] == 'review':
                self.assertEqual(set(scene['choices']), {'own', 'restart', 'stop'})
                return 1
            return sum(walk([*path, choice]) for choice in scene['choices'])

        self.assertEqual(walk([]), 31)

    def test_leave_at_any_step_drops_all_fictional_choices(self):
        initial = self.scene('own')
        self.assertEqual(initial['message'], 'What would you like to do with your report?')
        self.assertEqual(initial['handoff'], {})
        for path in [('migration', 'edit', 'tracker', 'store'), ('refactor', 'reuse'), ('build', 'regions')]:
            handoff = self.scene(*path, 'own')
            self.assertEqual(handoff, initial)
            self.assertNotIn('tour_choices', handoff)
            self.assertNotIn('Store Summary', json.dumps(handoff))
            self.assertNotIn('workbook', json.dumps(handoff))
            self.assertEqual(handoff['choices'], {})
            self.assertNotIn('handoff', self.scene(*path, 'stop'))
        self.assertEqual(self.scene('1', '1', '2', '1', '1'), self.scene('migration', 'own'))

    def test_tour_never_inspects_setup_or_propagates_inputs(self):
        with patch.object(entry, '_setup', side_effect=AssertionError('setup was called')):
            for path in ([], ['migration', 'edit'], ['build', 'own'], ['stop']):
                result = entry.start('tour', workspace='PRIVATE_VALUE', saved_work=True,
                                     connections={'omni': 'PRIVATE_VALUE'}, source='PRIVATE_VALUE',
                                     need=('publish',), observed=('runner:publish',), tour_choices=path)
                self.assertEqual(result, self.scene(*path))
                self.assertNotIn('PRIVATE_VALUE', json.dumps(result))
                self.assertNotIn('tour_choices', entry.diagnostic(result))

    def test_invalid_or_mixed_history_fails_before_setup(self):
        with patch.object(entry, '_setup', side_effect=AssertionError('setup was called')):
            for intent in entry.INTENTS:
                if intent != 'tour':
                    with self.assertRaises(entry.SetupSelectionError):
                        entry.start(intent, tour_choices=['migration'])
            for path in (['migration', 'store'], ['PRIVATE_VALUE'], ['own', 'migration'], ['stop', 'build'],
                         ['build', '4'], [True], 'migration', ['back'] * 17):
                with self.assertRaises(entry.SetupSelectionError) as blocked:
                    entry.start('tour', tour_choices=path)
                self.assertNotIn('PRIVATE_VALUE', str(blocked.exception))

    def test_cli_across_hosts_without_setup_or_project(self):
        fixture.StartTests.setUp(self)
        for other in self.entries.values():
            other.with_name('accelerator_setup.py').unlink()
        before = {f: f.read_bytes() for f in self.folder.rglob('*') if f.is_file()}
        for host in ('claude_code', 'codex', 'cursor'):
            for role in self.entries:
                result = fixture.StartTests.cli(self, role, '--intent', 'tour', '--host', host,
                                                '--tour-choice', 'migration', '--tour-choice', 'edit',
                                                '--tour-choice', 'check', '--connections-stdin')
                self.assertEqual(result, self.scene('migration', 'edit', 'check'))
        self.assertEqual(before, {f: f.read_bytes() for f in self.folder.rglob('*') if f.is_file()})

    def test_handoff_returns_to_regular_scoped_intake(self):
        fixture.StartTests.setUp(self)
        for role in self.entries:
            cli = partial(fixture.StartTests.cli, self, role)
            error = cli('--intent', 'tour', '--tour-choice', 'PRIVATE_VALUE', expected=2)
            self.assertNotIn('PRIVATE_VALUE', json.dumps(error))
            cli('--intent', 'net-new', '--tour-choice', 'build', expected=2)
            leave = cli('--intent', 'tour', '--tour-choice', 'migration', '--tour-choice', 'share',
                        '--tour-choice', 'check', '--tour-choice', 'own')
            self.assertEqual(leave['handoff'], {})
            # Only the real user request selects the next route.
            result = cli('--intent', 'migration', '--source', 'Sigma')
            self.assertEqual(result['interview']['step'], 'choose_report')
            self.assertNotIn('tour_choices', result)
            self.assertNotIn('configuration', result['interview'])
            self.assertEqual(cli('--intent', 'resume')['next_action'], 'resume_existing')
            for track, intent, action in [('build', 'refactor', 'assess_together'),
                                          ('refactor', 'net-new', 'existing_workflow')]:
                leave = cli('--intent', 'tour', '--tour-choice', track, '--tour-choice', 'own')
                self.assertEqual(leave['handoff'], {})
                real = cli('--intent', intent)
                self.assertEqual(real['next_action'], action)
                self.assertNotIn('interview', real)
                self.assertNotIn('tour_choices', real)
                self.assertEqual(real['coordinator'], 'dma' if intent == 'refactor' else None)


if __name__ == '__main__':
    unittest.main()
