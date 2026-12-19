"""Synthetic host observations for one new Sigma migration. No connector or secret access."""
import importlib.util
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location('sigma_entry', Path(__file__).with_name('test_accelerator_interview.py'))
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


class GuidedReport(unittest.TestCase):
    report = fixture.InterviewTests.report

    def setUp(self):
        fixture.InterviewTests.setUp(self)
        self.data = fixture.InterviewTests.accounts(self)
        del self.data['selection']
        self.sigma = self.data['source']
        self.sigma['accounts'][0]['operations'].append('source-definition')
        self.asset = dict(scope_sha256='a'*64, preference='workbook', checks={})
        self.data['report'] = self.asset

    def question(self, *args, role='oaa'):
        result = self.report(self.data, *args, role=role)['interview']
        self.assertFalse(result['authorizes_read'] or result['authorizes_write'] or result['verified_access'])
        return result

    def confirm(self):
        question = self.question()
        for key in question['confirm']:
            side = self.data[key.split('-')[0]]
            side.setdefault('consent', {})[key] = question['operations'][key]['consent_key']
            side['accounts'][0]['identity'] = 'verified'
        return question

    def ready(self):
        self.confirm()
        self.asset['checks'] = {k:'checked' for k in ('source-read', 'omni-read', 'source-definition')}
        self.asset.update(hidden_dependencies=False, custom_sql=False, input_tables='none')

    def test_single_report_skips_scope_and_never_grants_a_read(self):
        question = self.confirm()
        self.assertEqual(question['guide'], 'references/sigma-interview.md')
        guide = (fixture.fixtures.SCRIPTS.parent / question['guide']).read_text(encoding='utf-8')
        self.assertIn('scope_sha256', guide)
        self.assertIn('interview.resume', guide)
        self.assertEqual(question['confirm'], ['source-read','omni-read','source-definition'])
        self.assertEqual(self.question(role='dma')['step'], 'check_read')
        self.asset['checks'] = {k:'checked' for k in ('source-read', 'omni-read', 'source-definition')}
        self.assertEqual(self.question()['step'], 'inspect_report')
        self.asset.update(hidden_dependencies=False, custom_sql=False, input_tables='none')
        next_step = self.question()
        self.assertEqual(next_step['step'], 'assess_destination')
        self.assertEqual(next_step['pending_reads'], [])
        self.assertNotIn('source-sql', next_step['operations'])
        config = next_step['configuration']
        self.assertEqual(config['offer']['step'], 'browser_qa')
        self.data['configuration'] = dict(config['preferences'], browser_qa='existing')
        next_step = self.question(role='dma')
        self.assertEqual(next_step['step'], 'assess_destination')
        self.assertNotIn('offer', next_step['configuration'])
        self.assertIn('Excel', next_step['configuration']['template_note'])
        self.assertFalse(next_step['configuration']['starts_work'])
        self.asset['scope_sha256'] = 'b' * 64
        self.asset.pop('checks')
        self.assertEqual(self.confirm()['confirm'], ['source-read','omni-read','source-definition'])
        self.assertEqual(self.question()['step'], 'check_read')
        self.asset['checks'] = {k:'checked' for k in ('source-read', 'omni-read', 'source-definition')}
        again = self.question()['configuration']
        self.assertNotIn('offer', again)
        self.assertEqual(again['qa_handoff']['mode'], 'existing')
        self.assertTrue(again['qa_handoff']['requires_host_confirmation'])
        self.assertEqual(again['qa_handoff']['status'], 'unverified')

    def test_late_report_keeps_skips_but_never_account_grants(self):
        del self.data['report']
        self.data['selection'] = 'later'
        before = self.confirm()
        initial = self.question()['configuration']
        self.data['configuration'] = dict(initial['preferences'], browser_qa='skip', template='continue')
        self.data['report'] = self.asset
        q = self.confirm()
        self.assertEqual(q['confirm'], ['source-read', 'omni-read', 'source-definition'])
        for key in before['confirm']:
            self.assertNotEqual(q['operations'][key]['consent_key'], before['operations'][key]['consent_key'])
        self.assertEqual(self.question()['step'], 'check_read')
        self.asset['checks'] = {key:'checked' for key in q['confirm']}
        self.asset.update(custom_sql=False, hidden_dependencies=False, input_tables='none')
        review = self.question(role='dma')
        self.assertEqual(review['step'], 'assess_destination')
        config = review['configuration']
        self.assertEqual(config['preferences'], self.data['configuration'])
        for reminder in ('offer', 'template_next', 'template_note'):
            self.assertNotIn(reminder, config)
        self.assertFalse(config['starts_work'] or config['authorizes_read'] or config['authorizes_write'])

    def test_failed_probe_offers_only_the_missing_operation_then_export(self):
        self.ready()
        self.sigma['api_available'] = ['source-definition']
        self.asset['checks']['source-definition'] = 'unavailable'
        self.assertEqual(self.question()['step'], 'offer_api')
        # Exercise both hosts independently of the machine running the test.
        desktop = {k: os.environ[k] for k in ('SYSTEMROOT', 'WINDIR', 'PATH', 'TMP', 'TEMP', 'TMPDIR')
                   if k in os.environ}
        for mode, signals in [('local', desktop), ('restricted', dict(desktop, CI='true'))]:
            with self.subTest(mode=mode), patch.dict(os.environ, signals, clear=True):
                retry = self.question('--operation-route', 'source-definition=api', '--environment', 'local')
                self.assertEqual(retry['step'], 'prepare_api')
                self.assertEqual(retry['execution']['environment'], mode)
                self.assertEqual('Open private .env' in retry['choices'], mode == 'local')
                self.assertEqual(retry['pending_reads'], ['source-definition'])
                self.assertEqual(retry['operations']['source-read']['route'], 'mcp')
        self.sigma['declined_api'] = ['source-definition']
        missing = self.question()
        self.assertEqual(missing['step'], 'request_evidence')
        self.assertEqual(missing['pending_reads'], ['source-definition'])
        self.asset['checks']['source-definition'] = 'export'
        self.assertEqual(self.question()['step'], 'check_read')
        self.assertEqual(self.question('--operation-route','source-definition=offline')['step'], 'assess_destination')

    def test_sql_api_cloud_produces_no_local_prompt(self):
        self.ready()
        self.asset['custom_sql'] = True
        self.sigma['api_available'] = ['source-sql']
        self.assertEqual(self.question()['step'], 'offer_api')
        q = self.question('--environment','cloud','--operation-route','source-sql=api')
        self.assertEqual(q['step'], 'prepare_api')
        self.assertEqual(q['execution']['methods'], ['host_secret_store'])
        self.assertIn('export', q['message'])
        self.assertEqual(q['operations']['omni-read']['route'], 'mcp')
        self.assertEqual(q['pending_reads'], ['source-sql'])

    def test_finish_available_lineage_check_before_requesting_extra_sql_access(self):
        self.ready()
        self.asset.update(hidden_dependencies=True, custom_sql=True)
        self.sigma['accounts'][0]['operations'].append('source-lineage')
        self.sigma['api_available'] = ['source-sql']
        self.assertEqual(self.confirm()['confirm'], ['source-lineage'])
        self.assertEqual(self.question()['step'], 'check_read')
        self.asset['checks']['source-lineage'] = 'checked'
        self.assertEqual(self.question()['step'], 'offer_api')

    def test_resume_keeps_preferences_but_requires_fresh_identity_and_scope(self):
        self.ready()
        self.asset['custom_sql'] = True
        self.sigma['declined_api'] = ['source-sql']
        brief = self.question('--environment','cloud')['resume']
        self.assertEqual(brief, dict(scope_sha256='a'*64, preference='workbook', declined_api=['source-sql']))
        del self.asset['preference'], self.sigma['declined_api'], self.sigma['consent'], self.asset['checks']
        self.asset['resume'] = brief
        self.sigma['api_available'] = ['source-sql']
        q = self.question('--environment','local',role='dma')
        self.assertEqual(q['step'], 'confirm_read')
        self.assertEqual(q['resume'], brief)
        self.assertEqual(q['operations']['source-sql']['status'], 'deferred')
        self.asset['scope_sha256'] = 'b'*64
        q = self.question()
        self.assertEqual(q['resume']['preference'], 'undecided')
        self.assertEqual(q['resume']['declined_api'], [])
        self.assertIn('omni-read', q['confirm'])

    def test_inputs_and_hidden_dependencies_require_lineage_before_choices(self):
        self.ready()
        self.asset.update(hidden_dependencies=True, input_tables='unknown')
        self.assertEqual(self.question()['operation'], 'source-lineage')
        args = ('--operation-route','source-lineage=offline')
        self.asset['checks']['source-lineage'] = 'export'
        self.assertEqual(self.question(*args)['step'], 'input_usage')
        self.asset['input_tables'] = 'read_only'
        self.assertEqual(self.question(*args)['step'], 'input_source')
        self.asset['input_source'] = 'snapshot_with_owner'
        self.assertEqual(self.question(*args)['step'], 'assess_destination')
        self.asset.update(input_tables='editable', delivery='review_only')
        q = self.question(*args)
        self.assertIn('comparison', q['delivery_notice'])
        self.assertEqual(q['step'], 'assess_destination')

    def test_offline_and_redacted_paths(self):
        self.asset.update(custom_sql=True, hidden_dependencies=False, input_tables='none')
        self.assertEqual(self.question('--route','offline')['step'], 'request_evidence')
        self.asset['checks'] = {k:'export' for k in ('source-read','source-definition','source-sql','omni-read')}
        self.assertEqual(self.question('--route','offline')['step'], 'assess_destination')
        diag = self.report(self.data, '--diagnostic')
        self.assertNotIn('scope_sha256', json.dumps(diag))
        self.assertNotIn('account', json.dumps(diag))

    def test_progress_holds_the_original_request_across_sessions(self):
        self.ready()
        self.asset.update(requested_at='2020-01-01T09:00:00-06:00', custom_sql=True)
        self.sigma['api_available'] = ['source-sql']
        blocked = self.question('--environment','cloud')
        progress = blocked['progress']
        self.assertTrue(progress['blocked'])
        self.assertEqual(progress['destination_preference'], 'workbook')
        self.assertEqual(progress['next_step'], 'offer_api')
        self.assertFalse(progress['result_checked'] or progress['target_written'])
        self.assertFalse(progress['within_target'])
        self.assertGreater(progress['request_to_blocker'], 300)
        self.asset['resume'] = blocked['resume']
        del self.asset['requested_at'], self.sigma['consent'], self.asset['checks']
        resumed = self.question('--environment','local',role='dma')
        self.assertEqual(resumed['step'], 'confirm_read')
        self.assertEqual(resumed['resume'], blocked['resume'])
        self.assertEqual(resumed['progress']['request_to_blocker'], progress['request_to_blocker'])
        self.assertGreaterEqual(resumed['progress']['elapsed_seconds'], progress['elapsed_seconds'])
        self.assertFalse(resumed['progress']['blocked'] or resumed['progress']['result_checked'])
        self.asset['scope_sha256'] = 'b'*64
        changed = self.question()
        self.assertIsNone(changed['progress']['elapsed_seconds'])
        self.assertNotIn('first_blocked_at', changed['resume'])

    def test_progress_cannot_confuse_setup_for_a_checked_query(self):
        self.ready()
        before = self.question()['progress']
        self.assertIsNone(before['elapsed_seconds'])
        self.assertIsNone(before['within_target'])
        self.assertFalse(before['result_checked'] or before['target_written'])
        self.asset['requested_at'] = '2020-01-01T15:00:00Z'
        result = self.question()
        self.assertEqual(result['step'], 'assess_destination')
        self.assertIn('Workbook preferred', result['message'])
        self.assertIn('Five minutes', result['message'])
        self.assertTrue(result['progress']['progress_due'])
        self.assertFalse(result['progress']['within_target'])
        self.assertIsNone(result['progress']['request_to_blocker'])
        self.assertNotIn('Retail', json.dumps(result['progress']))
        self.assertNotIn('requested_at', json.dumps(self.report(self.data, '--diagnostic')))

    def test_request_clock_rejects_future_invalid_and_restarted_timing(self):
        saved = dict(scope_sha256='a'*64, requested_at='2020-01-01T15:00:00Z')
        for extra in (dict(requested_at='2020-01-01T15:00:00'), dict(requested_at=True),
                      dict(requested_at='2088-01-01T15:00:00Z'),
                      dict(requested_at='2020-01-01T15:01:00Z', resume=saved),
                      dict(resume=dict(saved, first_blocked_at='2020-01-01T14:59:59Z')),
                      dict(resume=dict(saved, result_checked=True))):
            result = self.report(dict(self.data, report=dict(self.asset, **extra)), expected=2)
            self.assertEqual(result['next_action'], 'recover')
            self.assertNotIn('requested_at', json.dumps(result))

    def test_reject_foreign_or_private_report_context(self):
        for extra in (dict(url='https://private.invalid/secret'), dict(checks={'source-sql':'raw'}),
                      dict(resume={'consent':True}), dict(custom_sql='yes'), dict(scope_sha256='unsafe')):
            result = self.report(dict(self.data, report=dict(self.asset, **extra)), expected=2)
            self.assertEqual(result['next_action'], 'recover')
            self.assertNotIn('private.invalid', json.dumps(result))
        self.assertEqual(self.report(self.data,'--focus','models', expected=2)['next_action'], 'recover')


if __name__ == '__main__':
    unittest.main()
