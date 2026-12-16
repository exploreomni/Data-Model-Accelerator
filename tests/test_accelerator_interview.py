"""Both installed entries, nonsecret fixture observations and no external operations."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location('interview_entry', Path(__file__).with_name('test_accelerator_start.py'))
fixtures = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixtures)
S = fixtures.FIXTURES.S


class InterviewTests(unittest.TestCase):
    setUp = fixtures.StartTests.setUp
    cli = fixtures.StartTests.cli

    def accounts(self):
        return {
            'source': {'accounts':[dict(id='src', label='Retail · Analyst', route='mcp', platform='sigma',
                                        operations=['source-read'])]},
            'omni': {'accounts':[dict(id='dest', label='Sales sandbox · Builder', route='mcp', platform='omni',
                                      operations=['omni-read'])]},
        }

    def report(self, connections, *flags, role='dma', expected=0):
        command = [sys.executable, '-I', '-S', '-B', str(self.entries[role]), '--host', 'cursor',
                   '--intent', 'migration', '--source', 'Sigma', '--connections-stdin', *flags]
        proc = subprocess.run(command, input=json.dumps(connections).encode(), cwd=self.folder, capture_output=True)
        self.assertEqual(proc.returncode, expected, proc.stderr)
        value = json.loads(proc.stdout)
        self.assertFalse(value['authorizes_write'])
        return value

    def confirm(self, connections):
        first = self.report(connections)['interview']
        for side in ('source','omni'):
            key = side+'-read'
            connections[side]['consent'] = {key:first['operations'][key]['consent_key']}
            connections[side]['accounts'][0]['identity'] = 'verified'

    def test_four_goals_and_full_source_question_from_each_host(self):
        expected = ['Take a guided tour with sample data', 'Lift and shift an existing BI environment to Omni',
                    'Refactor your environment before migrating', 'Create a new Omni artifact']
        for host in ('claude_code','codex','cursor'):
            for role in self.entries:
                with self.subTest(host=host, role=role):
                    welcome = self.cli(role, '--host', host)
                    self.assertEqual(list(welcome['choices'].values()), expected)
                    migration = self.cli(role, '--host', host, '--intent', 'migration')
                    question = migration['interview']
                    self.assertEqual(question['step'], 'choose_source')
                    self.assertEqual(question['choices'], S.SOURCES)
                    self.assertTrue(set('businessobjects cognos crystal domo hex looker metabase microstrategy '
                                        'periscope powerbi powerbi_paginated qlik sigma ssrs tableau thoughtspot '
                                        'webfocus other'.split()) <= set(question['choices']))
                    self.assertNotIn('operations', question)

    def test_known_or_free_text_source_skips_question_without_implying_access(self):
        for name, key in [('Power BI','powerbi'), ('Tableau','tableau'), ('Qlik Sense','qlik'),
                          ('Domo','domo'), ('Looker Studio','other'), ('My local reports','other')]:
            result = self.cli('dma', '--intent', 'migration', '--source', name)
            self.assertEqual(result['interview']['source'], key)
            self.assertEqual(result['interview']['step'], 'inspect_tools')
            self.assertNotIn('choices', result['interview'])
            self.assertFalse(result['interview']['authorizes_read'])

    def test_refactor_before_migration_is_review_only_and_old_paths_keep_their_scope(self):
        result = self.cli('oaa', '--intent', 'pre-migration-refactor', '--source', 'tableau')
        self.assertEqual(result['coordinator'], 'dma')
        review = result['joint_assessment']
        self.assertTrue(review['review_only'])
        self.assertIn('same coordinator', review['follow_up'])
        self.assertEqual(result['interview']['source'], 'tableau')
        for intent in ('refactor','tour','repair','net-new','resume'):
            plain = self.cli('oaa', '--intent', intent)
            self.assertNotIn('interview', plain)
            self.assertNotIn('follow_up', plain.get('joint_assessment', {}))
            if intent == 'tour':
                self.assertNotIn('setup', plain)
        self.assertEqual(self.cli('dma', '--intent', 'net-new', '--focus', 'models')['coordinator'], 'dma')

    def test_account_confirmation_bound_to_scope_then_host_identity(self):
        data = self.accounts()
        start = self.report(data)
        self.assertEqual(start, self.report(data, role='oaa'))
        prompt = start['interview']
        self.assertEqual(prompt['choices'], ['Use both','Change source','Change Omni','Set up another method'])
        self.assertIn('Retail · Analyst and Omni for Sales sandbox · Builder', start['message'])
        self.confirm(data)
        account = data['source']['accounts'][0]
        account.pop('identity')
        self.assertEqual(self.report(data)['interview']['step'], 'verify_identity')
        account['identity'] = 'verified'
        ready = self.report(data)['interview']
        self.assertEqual(ready['step'], 'scope')
        self.assertFalse(ready['verified_access'] or ready['authorizes_read'])
        account['scope'] = 'other-region'
        changed = self.report(data)['interview']
        self.assertEqual(changed['confirm'], ['source-read'])
        self.assertEqual(changed['operations']['omni-read']['status'], 'reported_match')

    def test_ambiguous_accounts_wrong_vendor_and_mismatch_are_scoped(self):
        data = self.accounts()
        accounts = data['source']['accounts']
        accounts.extend([dict(accounts[0], id='alt', label='Warehouse'), dict(accounts[0], id='third', platform='domo')])
        options = self.report(data)['interview']
        self.assertEqual(options['step'], 'select_account')
        self.assertEqual(set(options['choices']), {'src','alt'})
        data['source']['selected'] = {'source-read':'third'}
        self.assertEqual(self.report(data)['interview']['step'], 'selection_unavailable')
        data['source']['selected'] = {'source-read':'alt'}
        accounts[1]['identity'] = 'mismatch'
        result = self.report(data, '--need','source-read','--observed','mcp:source-read',
                             '--observed','runner:source-read','--need','omni-read')
        self.assertEqual(result['interview']['step'], 'identity_mismatch')
        self.assertIsNone(result['setup']['task']['operations']['source-read']['route'])
        self.assertEqual(result['setup']['task']['operations']['omni-read']['route'], 'mcp')
        data['source'] = {'accounts':[]}
        self.assertIn('Provide an approved export', self.report(data)['interview']['choices'])

    def test_mcp_first_api_gap_is_optional_and_specific_to_one_operation(self):
        data = self.accounts()
        data['source']['api_available'] = ['source-sql','source-read']
        self.confirm(data)
        self.assertEqual(self.report(data)['interview']['step'], 'scope')
        flags = ('--need','source-read','--need','omni-read','--need','source-sql')
        offer = self.report(data, *flags)['interview']
        self.assertEqual((offer['step'],offer['operation']), ('offer_api','source-sql'))
        data['source']['declined_api'] = ['source-sql']
        declined = self.report(data, *flags)
        self.assertEqual(declined['interview']['operations']['source-sql']['status'], 'deferred')
        self.assertEqual([row['step'] for row in declined['setup']['task']['holds']], ['source-sql'])
        del data['source']['declined_api']
        scoped = (*flags, '--source-route','mcp','--omni-route','mcp','--operation-route','source-sql=api')
        self.assertEqual(self.report(data, *scoped)['interview']['step'], 'prepare_api')
        data['source']['accounts'].append(dict(id='src2', label='SQL access', route='api', platform='sigma',
                                               operations=['source-sql']))
        selected = self.report(data, *scoped)
        self.assertEqual(selected['interview']['confirm'], ['source-sql'])
        self.assertEqual([x['route'] for x in selected['setup']['task']['operations'].values()], ['mcp','mcp','api'])
        self.assertFalse(selected['setup']['task']['verified_access'])
        data['source']['declined_api'] = ['source-sql']
        self.assertEqual(self.report(data, *scoped)['interview']['operations']['source-sql']['status'], 'deferred')

    def test_invalid_reports_and_diagnostics_never_repeat_inputs(self):
        data = self.accounts()
        diagnostic = self.report(data, '--diagnostic')
        self.assertNotIn('Retail', json.dumps(diagnostic))
        self.assertNotIn('consent_key', json.dumps(diagnostic))
        data['source']['accounts'][0]['credential'] = 'SYNTHETIC_PRIVATE_VALUE'
        result = self.report(data, expected=2)
        self.assertNotIn('SYNTHETIC_PRIVATE_VALUE', json.dumps(result))
        self.assertEqual(result['next_action'], 'recover')

    def test_windows_runner_and_global_offline_cannot_be_bypassed_by_overrides(self):
        info = {'host':'cursor', **{k:{'root':str(p.parents[2])} for k,p in self.entries.items()}}
        with patch.object(S, '_windows') as windows:
            windows.return_value.no_links.side_effect = lambda path: path
            opts = S.operation_routes('auto', 'api', 'mcp', ['query=cli'])
            result = S.check_task(info, self.folder, ['source-read','omni-read','query'],
                                  ['api:source-read','mcp:omni-read','cli:query'], 'auto', overrides=opts)
            self.assertEqual([v['route'] for v in result['operations'].values()], ['api','mcp','cli'])
            self.assertEqual(result['operations']['query']['status'], 'runner_required')
        with self.assertRaises(ValueError):
            S.operation_routes('offline', 'api')
        with self.assertRaises(ValueError):
            S.operation_routes('auto', operation_route=['source-read=api','source-read=cli'])
