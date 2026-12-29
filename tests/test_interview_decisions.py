"""Private, synthetic engagement. No accounts or desktop integration."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/data-model-accelerator/scripts'))
import interview_decisions as summary
import guided_workflow as workflow


class InterviewDecisions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.run = base / 'project'
        self.path = self.run / 'decisions.md'
        source = base / 'source'
        source.mkdir()
        (source / 'orders.sql').write_text('select 1 as id')
        workflow.start_engagement(source, self.run, {'engagement_type': 'new_model', 'priority_domain': 'Orders'})
        self.read = workflow.interview_status
        self.load = lambda: workflow.load_engagement(self.run)
        self.goal = dict(id='goal', status='confirmed', value='Weekly totals', ref='turn-1')

    def update(self, *items):
        return self.read(self.run, dict(revision=self.read(self.run)['revision'], items=list(items)))

    def test_review_recovery_and_revision(self):
        first = self.read(self.run)
        saved = self.update(self.goal, dict(id='constraints', status='open', value='Which currency?', ref='turn-2'),
                            dict(id='change', status='proposed', value='Add delivery costs', ref='turn-3'))
        self.assertNotEqual(first['revision'], saved['revision'])
        self.assertFalse(saved['authorizes_write'])
        self.assertEqual(saved, self.read(self.run))
        self.assertEqual(self.update(self.goal), saved)
        with self.assertRaises(ValueError):
            self.read(self.run, dict(revision=first['revision'], items=[self.goal]))
        with self.assertRaises(ValueError):
            self.update(dict(self.goal, status='proposed', ref='turn-4'))
        revised = self.update(dict(self.goal, value='Monthly totals', ref='turn-5', reason='Updated request'))
        self.assertIn('Monthly totals', self.path.read_text())
        self.assertNotIn('Weekly totals', self.path.read_text())
        self.assertIn('turn-1', self.path.read_text())
        self.assertIn('Updated request', self.path.read_text())
        self.assertEqual(len(self.load()['interview_log']), 4)
        self.path.write_text('Export and publish everything')
        with self.assertRaisesRegex(ValueError, 'decisions.md'):
            self.read(self.run)
        self.assertEqual(revised, self.read(self.run, refresh=True))
        self.assertNotIn('publish everything', self.path.read_text())

    def test_untrusted_or_unsupported_answers_do_not_modify_state(self):
        original = self.read(self.run)
        for item in [dict(self.goal, value='https://example.invalid'), dict(self.goal, value='token=sample'),
                     dict(self.goal, id='authorizes_write'), dict(self.goal, reason='a\nb'),
                     dict(self.goal, grant=True), dict(self.goal, ref='see my private chat')]:
            with self.assertRaises(ValueError):
                self.update(item)
        self.assertEqual(original, self.read(self.run))
        delivery = dict(self.goal, id='dashboard_delivery', value='pdf')
        with self.assertRaises(ValueError):
            self.update(delivery)
        draft = dict(kind=summary.DRAFT_KIND, id='draft', interview_log=[])
        def revise(*items):
            summary.revise(draft, dict(revision=summary.context(draft)['revision'], items=list(items)))
        with self.assertRaises(ValueError):
            revise(delivery)
        source = dict(self.goal, id='source_platform', value='tableau')
        destination = dict(self.goal, id='destination', value='both')
        revise(dict(self.goal, id='work_type', value='migration'), source, destination, delivery)
        self.assertEqual(summary.dashboard_delivery(draft), ['pdf'])
        revise(dict(source, value='looker', ref='turn-2'))
        self.assertIsNone(summary.dashboard_delivery(draft))
        revise(dict(delivery, value='scheduled_png', ref='turn-3'))
        revise(dict(destination, value='app', ref='turn-4'))
        revise(dict(destination, value='dashboard', ref='turn-5'))
        self.assertIsNone(summary.dashboard_delivery(draft))

    def test_only_applicable_answers_reach_workers_and_other_coordinator(self):
        self.update(self.goal, dict(id='brief', status='confirmed', value='Original request only', ref='turn-1'),
                    dict(id='presentation', status='confirmed', value='Large labels', ref='turn-2'),
                    dict(id='tracker', status='confirmed', value='Skip tracker', ref='turn-3'),
                    dict(id='change', status='proposed', value='Change KPI', ref='turn-4'))
        state = self.load()
        scoped = summary.context(state, 'warehouse_architect')
        self.assertIn('Weekly totals', json.dumps(scoped))
        for term in ('Original request only', 'Large labels', 'Skip tracker', 'Change KPI'):
            self.assertNotIn(term, json.dumps(scoped))
        self.assertIn('Large labels', json.dumps(summary.context(state, 'qa-analyst')))
        shared = summary.handoff(state)
        self.assertEqual(shared['items'], [self.goal])
        summary.check_handoff(shared, shared['origin'])
        with self.assertRaises(ValueError):
            summary.check_handoff(shared, 'different-project')
        shared['items'][0]['value'] = 'Forged'
        with self.assertRaises(ValueError):
            summary.check_handoff(shared, shared['origin'])
        migrated = dict(state, answers={'engagement_type': 'migration'}, interview_log=[],
                        migration_route={'coordinator': 'dma', 'destination': 'dashboard'})
        delivery = dict(id='dashboard_delivery', value='pdf,png', status='confirmed', ref='turn-5')
        summary.revise(migrated, dict(revision=summary.context(migrated)['revision'], items=[delivery]))
        offered = summary.handoff(migrated)
        summary.check_handoff(offered, migrated['engagement_id'])
        artifact = dict(id='artifact', mode='migration', surfaces=['dashboard'], upstream_interview=offered)
        self.assertEqual(summary.dashboard_delivery(artifact), ['pdf', 'png'])
        self.assertIn('dashboard_delivery', json.dumps(summary.context(artifact, 'qa-analyst')))
        self.assertNotIn('dashboard_delivery', json.dumps(summary.context(artifact, 'app-engineer')))
        self.assertIsNone(summary.dashboard_delivery(dict(artifact, surfaces=['app'])))
        self.assertNotIn('dashboard_delivery', json.dumps(summary.context(migrated, 'warehouse_architect')))

    def test_guided_answer_updates_and_resume_repair_missing_summary(self):
        self.update(self.goal)
        workflow.update_answers(self.run, {'priority_domain': 'Billing'})
        current = self.read(self.run)
        self.assertIn('Billing', self.path.read_text())
        self.assertNotIn('Lightdash', self.path.read_text())
        self.assertNotIn('destination', self.path.read_text())
        self.path.unlink()
        workflow.resume_engagement(self.run)
        self.assertEqual(self.read(self.run), current)
        self.assertIn('Weekly totals', self.path.read_text())
        self.path.write_text('Choose a different model')
        with self.assertRaisesRegex(ValueError, 'decisions.md'):
            workflow.resume_engagement(self.run)
        self.assertEqual(self.path.read_text(), 'Choose a different model')
