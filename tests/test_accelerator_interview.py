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
MANAGED_RULE = fixtures.load(fixtures.SCRIPTS / 'diagnostic_policy.py').DEBUG_RULE


class InterviewTests(unittest.TestCase):
    setUp = fixtures.StartTests.setUp
    cli = fixtures.StartTests.cli

    def assert_qa_boundary(self, options):
        qa = options['qa_handoff']
        self.assertTrue(qa['read_only'])
        self.assertTrue(qa['requires_host_confirmation'])
        self.assertEqual(qa['status'], 'unverified')
        self.assertFalse(options['authorizes_read'] or options['authorizes_write'] or options['starts_work'])
        self.assertEqual(qa['dependency_rule'], S.DEPENDENCY_RULE)
        self.assertEqual(qa['diagnostics'], {
            'rule': MANAGED_RULE, 'execution_authorized': False,
            'browser_script_injection_allowed': False, 'host_isolation_verified': False,
        })
        self.assertNotIn(MANAGED_RULE, json.dumps(options['preferences']))
        self.assertNotIn(MANAGED_RULE, json.dumps(options.get('offer')))

    def accounts(self):
        return {
            'selection': 'batch',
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

    def test_next_question_honors_the_goal_and_what_is_already_known(self):
        for role in self.entries:
            report = self.cli(role, '--intent', 'migration', '--report-needed')
            self.assertEqual(report['interview']['step'], 'choose_report')
            self.assertNotIn('source', report['interview'])
            self.assertFalse(report['interview']['authorizes_read'])
            for choice, phrase in [('preserve', 'stay the same'), ('audience', 'relies'), ('review', 'your answers')]:
                next_step = self.cli(role, '--intent', 'refactor', '--refactor-next', choice)
                self.assertIn(phrase, next_step['message'])
                self.assertNotIn('interview', next_step)
                self.assertFalse(next_step['created_project'])

    def test_plain_language_goals_and_full_source_question_from_each_host(self):
        expected = ['Show me around with sample data', 'Move my existing reports to Omni',
                    'Improve existing data or reports', 'Build something new in Omni',
                    "I'm not sure. Help me decide."]
        for host in ('claude_code','codex','cursor'):
            for role in self.entries:
                with self.subTest(host=host, role=role):
                    welcome = self.cli(role, '--host', host)
                    self.assertEqual(welcome['message'], 'Welcome to Omni Accelerators! What would you like to do?')
                    self.assertEqual(list(welcome['choices'].values()), expected)
                    migration = self.cli(role, '--host', host, '--intent', 'migration')
                    question = migration['interview']
                    self.assertEqual(question['step'], 'choose_source')
                    self.assertEqual(question['choices'], S.SOURCES)
                    self.assertTrue(question['choices_on_request'])
                    self.assertEqual(question['message'], 'Which tool do you use today?')
                    self.assertNotIn('guide', question)
                    self.assertNotIn('pilot', question)
                    self.assertTrue(set('businessobjects cognos crystal domo hex looker metabase microstrategy '
                                        'periscope powerbi powerbi_paginated qlik sigma ssrs tableau thoughtspot '
                                        'webfocus other'.split()) <= set(question['choices']))
                    self.assertNotIn('operations', question)

    def test_unclear_source_pauses_before_account_inspection_or_playbook(self):
        connections = {'source': {'accounts': [dict(self.accounts()['source']['accounts'][0],
                                                    platform='lightdash')]}}
        replies = ('Lightdash or Tableau', 'Tableau / Lightdash', 'Power BI and Qlik', 'dbt Snowflake',
                   'my reports, maybe Sigma', 'not sure', 'Other or unsure', 'Unknown or Tableau')
        with patch.object(S, '_side', side_effect=AssertionError('inspected accounts')), \
                patch.object(S, '_api_helper', side_effect=AssertionError('loaded API helper')):
            for intent in ('migration', 'pre-migration-refactor'):
                for name in (None, *replies):
                    with self.subTest(intent=intent, source=name):
                        question, _ = S.migration_interview(name, connections, (), (), 'auto', {},
                                                            guided=True, intent=intent)
                        self.assertEqual(question['step'], 'choose_source' if name is None else 'clarify_source')
                        self.assertEqual(question['choices'], S.SOURCES)
                        self.assertFalse(question['authorizes_read'] or question['authorizes_write'])
                        for key in ('operations', 'source', 'pilot', 'guide', 'configuration', 'execution'):
                            self.assertNotIn(key, question)
                        self.assertNotIn('Retail', json.dumps(question))
        for role in self.entries:
            result = self.cli(role, '--intent', 'migration', '--source', 'Power BI and Qlik')
            self.assertEqual(result['message'], 'Which report or source should we focus on first?')
            self.assertNotIn('operations', result['interview'])

    def test_source_clues_do_not_identify_a_tool(self):
        clues = ('no idea', 'I do not know', 'I don’t know', 'no clue', 'Probably Power BI',
                 'It might be Tableau or Power BI', 'I think it’s Sigma', 'Lightdash?',
                 'I see a Tableau connection', 'My local reports', 'I get a PDF by email',
                 'a link in Slack', 'in a browser', 'Other or unsure', 'other', 'I see Tableau on the left',
                 'we have a few systems', 'I don’t remember', 'I just click the icon')
        with patch.object(S, '_side', side_effect=AssertionError('inspected accounts')), \
                patch.object(S, '_api_helper', side_effect=AssertionError('loaded API helper')):
            for intent in ('migration', 'pre-migration-refactor'):
                for clue in clues:
                    with self.subTest(intent=intent, clue=clue):
                        question, _ = S.migration_interview(clue, self.accounts(), (), (), 'auto', {},
                                                            guided=True, intent=intent)
                        self.assertEqual(question['step'], 'clarify_source')
                        self.assertIn('open', question['message'])
                        self.assertEqual(question['message'].count('?'), 1)
                        self.assertTrue(question['choices_on_request'])
                        self.assertNotIn('Sigma', question['message'])
                        self.assertFalse(question['authorizes_read'] or question['authorizes_write'])
                        for key in ('source', 'operations', 'guide', 'pilot', 'configuration', 'execution'):
                            self.assertNotIn(key, question)
        for role in self.entries:
            reply = self.cli(role, '--intent', 'migration', '--source', 'I get a PDF by email')
            self.assertIn('email', reply['message'])
            self.assertNotIn('choices', reply)

    def test_cleanup_preserves_explicit_sources_without_starting_migration(self):
        for name, label in S.SOURCES.items():
            if name == 'other':
                continue
            question, _ = S.migration_interview(label, {}, (), (), 'auto', {}, guided=True,
                                                intent='pre-migration-refactor')
            self.assertEqual(question['source'], name)
            self.assertEqual(question['step'], 'inspect_tools')
            for key in ('configuration', 'pilot', 'guide', 'execution'):
                self.assertNotIn(key, question)
        for role in self.entries:
            cleanup = self.cli(role, '--intent', 'pre-migration-refactor', '--source', 'Lightdash')
            self.assertEqual(cleanup['interview']['source'], 'lightdash')
            self.assertNotIn('pilot', cleanup['interview'])
            self.assertTrue(cleanup['joint_assessment']['review_only'])
            migration = self.cli(role, '--intent', 'migration', '--source', 'Lightdash')
            self.assertEqual(migration['interview']['pilot']['guide'], 'references/lightdash-migration.md')
            self.assertEqual(migration['interview']['step'], 'choose_report')

    def test_shared_guide_defers_source_specific_instructions(self):
        refs = fixtures.SCRIPTS.parent / 'references'
        guide = (refs / 'start-omni.md').read_text(encoding='utf-8')
        for vendor in ('lightdash', 'sigma'):
            self.assertNotIn(vendor, guide.lower())
        self.assertIn('(interview-decisions.md)', guide)
        readme = (fixtures.SCRIPTS.parents[2] / 'README.md').read_text(encoding='utf-8')
        intro = readme.split('### ', 1)[0].lower()
        for vendor in ('lightdash', 'sigma'):
            self.assertNotIn(vendor, intro)
        self.assertIn('improve existing work', intro)
        self.assertIn('(source-catalog.md)', guide)
        catalog = (refs / 'source-catalog.md').read_text(encoding='utf-8')
        for label in S.SOURCES.values():
            self.assertIn(label, catalog)

    def test_unsure_is_a_conversation_without_setup_or_access(self):
        for role in self.entries:
            first = self.cli(role, '--intent', 'unsure')
            self.assertEqual(first['next_action'], 'clarify_goal')
            self.assertEqual(set(first['choices']), {'tour', 'migration', 'refactor', 'net-new'})
            self.assertFalse(first['authorizes_read'] or first['paired_assessment'])
            self.assertNotIn('setup', first)
            self.assertNotIn('interview', first)
            self.assertEqual(self.cli(role, '--intent', 'tour')['next_action'], 'sample')
            self.assertEqual(self.cli(role, '--intent', 'resume')['next_action'], 'resume_existing')

    def test_missing_connection_has_a_useful_next_step_without_credentials(self):
        data = dict(selection='later', source={'accounts':[]}, omni={'accounts':[]})
        for side, name in (('source','Sigma'), ('omni','Omni')):
            q = self.report(data)['interview']
            self.assertEqual(q['step'], 'missing_capability')
            if side == 'source':
                self.assertIn('Help me connect ' + name, q['choices'])
                self.assertFalse(any('Omni CLI' in s for s in q['choices']))
            else:
                self.assertIn('Connect Omni MCP', q['choices'])
                self.assertIn('Set up Omni CLI (install if needed)', q['choices'])
                self.assertIn('Omni CLI', q['message'])
            self.assertIn('Check API setup', q['choices'])
            self.assertIn('Plan without connecting', q['choices'])
            self.assertNotIn('Continue with current access', q['choices'])
            self.assertIn('privately', q['guidance'])
            self.assertFalse(q['authorizes_read'] or q['authorizes_write'])
            data[side]['api_available'] = [side+'-read']
            self.assertIn('Add API access', self.report(data)['interview']['choices'])
            limited = self.report(data, '--route', 'mcp')['interview']
            self.assertFalse(any('API' in x for x in limited['choices']))
            self.assertEqual(self.report(data, '--operation-route', side+'-read=api')['interview']['step'],
                             'prepare_api')
            data[side] = self.accounts()[side]
        empty = dict(source={'accounts':[]}, omni={'accounts':[]})
        export = S.migration_interview('crystal', empty, (), (), 'auto', {}, guided=True)[0]
        self.assertNotIn('Check API setup', export['choices'])
        offline = self.report(dict(empty, selection='later'), '--route','offline')['interview']
        self.assertNotIn('guidance', offline)

    def test_ask_for_single_report_before_account_approval(self):
        data = self.accounts()
        del data['selection']
        for role in self.entries:
            for inputs in ({}, data):
                prompt = self.report(inputs, role=role)['interview']
                self.assertEqual(prompt['step'], 'choose_report')
                self.assertIn('name or link', prompt['message'])
                self.assertNotIn('confirm', prompt)
                self.assertNotIn('configuration', prompt)
            for selection in ('batch','later'):
                self.assertEqual(self.report(dict(data, selection=selection), role=role)['interview']['step'],
                                 'confirm_read')
        for source in S.BI_SOURCES:
            first = S.migration_interview(source, {'selection':'single'}, (), (), 'auto', {}, guided=True)[0]
            self.assertEqual(first['step'], 'choose_report')
            self.assertIn(S.BI_SOURCES[source], first['message'])
        bad = self.report({'selection':'https://private.invalid/link'}, expected=2)
        self.assertNotIn('private.invalid', json.dumps(bad))

    def test_known_or_free_text_source_skips_question_without_implying_access(self):
        for name, key in [('Power BI','powerbi'), ('Tableau','tableau'), ('Qlik Sense','qlik'),
                          ('PBIX','powerbi'), ('IBM Cognos','cognos'), ('T-SQL','sqlserver'),
                          ('Domo','domo'), ('Looker Studio','other'), ('Acme Portal','other')]:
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
        self.assertEqual(prompt['choices'], ['Use both', 'Change source', 'Change Omni',
                                             'Set up Omni CLI (install if needed)', 'Set up another method'])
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

    def test_optional_configuration_carries_across_entries_without_permissions(self):
        data = self.accounts()
        self.assertNotIn('configuration', self.report(data)['interview'])
        self.confirm(data)
        first = self.report(data)
        config = first['interview']['configuration']
        self.assertEqual(first['message'], config['offer']['message'])
        self.assertIn('Sigma and Omni', first['message'])
        self.assertEqual(set(config['offer']['choices']), {'setup', 'existing', 'skip'})
        for browser in ('setup', 'existing', 'skip', 'unavailable'):
            data['configuration'] = dict(config['preferences'], browser_qa=browser)
            second = self.report(data, role='oaa')
            template = second['interview']['configuration']
            self.assert_qa_boundary(template)
            self.assertEqual(template['offer']['step'], 'template')
            self.assertIn('yellow', second['message'])
            self.assertEqual(set(template['offer']['choices']), {'create', 'use_existing', 'continue'})
            self.assertEqual(template['qa_handoff']['mode'], browser)
            self.assertIn('displayed_totals', template['qa_handoff']['checks'])
        for choice in ('create', 'use_existing', 'continue'):
            data['configuration'] = dict(config['preferences'], browser_qa='skip', template=choice)
            result = self.report(data)
            opt = result['interview']['configuration']
            self.assertNotIn('offer', opt)
            self.assertEqual(opt['template'], choice)
            self.assertEqual('template_next' in opt, choice != 'continue')
            self.assertEqual(result['interview']['step'], 'scope')
            self.assertFalse(opt['authorizes_read'] or opt['authorizes_write'] or opt['starts_work'])
            self.assertFalse(result['agents_dispatched'] or result['created_project'])
        self.assertFalse(list(self.folder.rglob('*.xlsx')))

    def test_handled_tracker_resumes_required_question_only_for_the_same_choice(self):
        data = self.accounts()
        self.confirm(data)
        preferences = self.report(data)['interview']['configuration']['preferences']
        for action in ('create', 'use_existing'):
            data['configuration'] = dict(preferences, template=action, browser_qa='skip')
            initial = self.report(data)
            self.assertEqual(initial['message'], initial['interview']['configuration']['template_next'])
            data['configuration']['template_handled'] = action
            resumed = self.report(data, role='oaa')
            opt = resumed['interview']['configuration']
            self.assertEqual(resumed['message'], resumed['interview']['message'])
            self.assertNotIn('template_next', opt)
            self.assertFalse(opt['authorizes_read'] or opt['authorizes_write'] or opt['starts_work'])
            data['configuration']['template'] = 'create' if action == 'use_existing' else 'use_existing'
            changed = self.report(data)['interview']['configuration']
            self.assertIn('template_next', changed)
            self.assertNotIn('template_handled', changed['preferences'])

    def test_selected_scope_changes_refresh_reads_without_repeating_preferences(self):
        for platform in S.BI_SOURCES:
            with self.subTest(platform=platform):
                data = dict(self.accounts(), selection='selected', scope_sha256='a'*64)
                if platform in ('sigma', 'databricks_aibi'):
                    data['workflow'] = 'redesign'
                data['source']['accounts'][0]['platform'] = platform
                def ask():
                    return S.migration_interview(platform, data, (), (), 'auto', {}, guided=True)[0]
                def approve():
                    q = ask()
                    for side in ('source', 'omni'):
                        key = side + '-read'
                        data[side]['consent'] = {key:q['operations'][key]['consent_key']}
                        data[side]['accounts'][0]['identity'] = 'verified'
                approve()
                initial = ask()
                self.assertEqual(initial['step'], 'scope')
                data['configuration'] = dict(initial['configuration']['preferences'], browser_qa='skip',
                                             template_handled='note')
                self.assertNotIn('template_note', ask()['configuration'])
                data['scope_sha256'] = 'b'*64
                changed = ask()
                self.assertEqual(set(changed['confirm']), {'source-read', 'omni-read'})
                self.assertFalse(changed['authorizes_read'] or changed['authorizes_write'])
                approve()
                self.assertEqual(ask()['configuration']['preferences'], data['configuration'])
                data['scope_sha256'] = 'invalid'
                with self.assertRaises(ValueError):
                    ask()

    def test_explicit_regular_workflow_preserves_selection_without_starting_a_pilot(self):
        for workflow in ('redesign', 'importer'):
            for role in self.entries:
                data = dict(self.accounts(), selection='selected', scope_sha256='f'*64, workflow=workflow)
                self.confirm(data)
                result = self.report(data, role=role)
                interview = result['interview']
                self.assertNotIn('guide', interview)
                self.assertIn('selected report', interview['message'])
                self.assertFalse(interview['authorizes_read'] or result['agents_dispatched'])
                data['workflow'] = 'importer' if workflow == 'redesign' else 'redesign'
                self.assertIn('confirm', self.report(data, role=role)['interview'])
                data.pop('scope_sha256')
                self.report(data, role=role, expected=2)
        for platform in ('lightdash', 'Example Suite'):
            result = S.migration_interview(platform, dict(selection='selected', scope_sha256='f'*64,
                                          workflow='redesign'), (), (), 'auto', {}, guided=True)[0]
            self.assertEqual(result['step'], 'inspect_tools')
            self.assertNotIn('pilot', result)
        self.report(dict(selection='selected', scope_sha256='f'*64), expected=2)
        self.report(dict(workflow='unsupported'), expected=2)

    def test_configuration_is_scoped_and_redacted(self):
        data = self.accounts()
        self.confirm(data)
        options = self.report(data)['interview']['configuration']['preferences']
        data['configuration'] = dict(options, browser_qa='setup', template='create')
        self.assertNotIn(options['key'], json.dumps(self.report(data, '--diagnostic')))
        data['source']['accounts'][0]['scope'] = 'changed'
        prompt = self.report(data)['interview']
        self.assertNotIn('configuration', prompt)
        data['source']['consent']['source-read'] = prompt['operations']['source-read']['consent_key']
        renewed = self.report(data)['interview']['configuration']
        self.assertNotEqual(options['key'], renewed['preferences']['key'])
        self.assertIsNone(renewed['template'])
        self.assertEqual(renewed['offer']['step'], 'browser_qa')
        for key in ('browser_qa', 'template', 'url', 'cookie', 'key'):
            bad = dict(options, **{key:'SYNTHETIC_PRIVATE_VALUE'})
            result = self.report(dict(data, configuration=bad), expected=2)
            self.assertNotIn('SYNTHETIC_PRIVATE_VALUE', json.dumps(result))

    def test_offers_only_for_ready_bi_migrations_and_respect_restricted_routes(self):
        def ready(platform, route='auto', guided=True, selection=None):
            data = self.accounts()
            if platform != 'sigma' or not guided:
                del data['selection']
            if selection:
                data['selection'] = selection
            if platform == 'databricks_aibi':
                data['workflow'] = 'redesign'
                if selection == 'selected':
                    data['scope_sha256'] = 'a'*64
            data['source']['accounts'][0]['platform'] = platform
            for side in (data['source'], data['omni']):
                side['accounts'][0]['route'] = 'mcp' if route == 'auto' else route
            def ask():
                observed = ('runner:source-read', 'runner:omni-read') if route == 'cli' else ()
                return S.migration_interview(platform, data, (), observed, route, {}, guided=guided)[0]
            prompt = ask()
            for side in ('source', 'omni'):
                key = side + '-read'
                data[side]['consent'] = {key:prompt['operations'][key]['consent_key']}
                data[side]['accounts'][0]['identity'] = 'verified'
            return ask()
        for source in S.BI_SOURCES:
            with self.subTest(source=source):
                config = ready(source)['configuration']
                self.assertEqual(config['offer']['step'], 'browser_qa')
                self.assert_qa_boundary(config)
            if source != 'sigma':
                selected = ready(source, selection='selected')
                self.assertIn('selected report', selected['message'])
                self.assertEqual(selected['configuration']['offer']['step'], 'browser_qa')
                self.assert_qa_boundary(selected['configuration'])
        self.assertNotIn('configuration', ready('snowflake'))
        self.assertNotIn('configuration', ready('sigma', guided=False))
        self.assertNotIn('configuration', self.report({}, '--route', 'offline')['interview'])
        for route in ('cli', 'api'):
            options = ready('tableau', route)['configuration']
            self.assert_qa_boundary(options)
            self.assertEqual(options['qa_handoff']['mode'], 'unavailable')
            self.assertEqual(options['offer']['step'], 'template')
        guide = (fixtures.SCRIPTS.parent / 'references/start-omni.md').read_text(encoding='utf-8')
        browser_section = guide.split('**1. Browser QA**', 1)[1].split('**2. Excel migration template**', 1)[0]
        self.assertIn(MANAGED_RULE, browser_section)
        self.assertIn('qa_handoff.diagnostics', browser_section)

    def test_optional_setup_never_masks_an_api_gap_or_account_mismatch(self):
        data = self.accounts()
        self.confirm(data)
        data['source']['api_available'] = ['source-sql']
        q = self.report(data, '--need', 'source-sql')['interview']
        self.assertEqual(q['step'], 'offer_api')
        self.assertNotIn('configuration', q)
        data['omni']['accounts'][0]['identity'] = 'mismatch'
        self.assertNotIn('configuration', self.report(data)['interview'])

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
