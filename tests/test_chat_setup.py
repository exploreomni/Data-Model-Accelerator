"""Non-interactive, synthetic migration setup across both entry points."""
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location('entry_fixture', Path(__file__).with_name('test_accelerator_start.py'))
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
S = fixture.FIXTURES.S


def accounts(platform='sigma', routes=('cli', 'api')):
    return dict(source={'accounts': [dict(id=route, route=route, platform=platform, operations=['source-read'])
                                    for route in routes]},
                omni={'accounts': [dict(id='target', route='mcp', platform='omni', operations=['omni-read'])]})


class ChatSetup(unittest.TestCase):
    setUp = fixture.StartTests.setUp

    def interview(self, info, platform='sigma', *, win=True, route='auto', observed=(), guided=True):
        with patch.object(S, '_windows', return_value=object() if win else None):
            result, evidence = S.migration_interview(
                platform, dict(info, selection='later') if guided else info,
                (), observed, 'auto', {'source-read': route}, guided=guided)
            with patch.object(S, '_work_parent', return_value='fixture'):
                task = S.check_task({'host':'codex'}, None, ['source-read'], evidence, 'auto',
                                    overrides={'source-read':route})
        self.assertFalse(result['authorizes_write'] or result['authorizes_read'])
        self.assertNotEqual(task['operations']['source-read']['status'], 'windows_cli_preview')
        return result

    def test_omni_choices_are_separate_from_source_for_every_bi_tool(self):
        for platform in S.BI_SOURCES:
            with self.subTest(platform=platform):
                data = accounts(platform, routes=('mcp',))
                if platform == 'databricks_aibi':
                    data['workflow'] = 'redesign'
                data['omni']['accounts'] = []
                q = self.interview(data, platform)
                self.assertEqual(q['operation'], 'omni-read')
                self.assertEqual(q['choices'][:2], ['Connect Omni MCP', 'Set up Omni CLI (install if needed)'])
                self.assertEqual(q['operations']['source-read']['route'], 'mcp')
                self.assertNotIn('consent_key', q['operations']['omni-read'])
                self.assertIn('Plan without connecting', q['choices'])

    def test_multiple_mcp_accounts_keep_cli_available_without_inventing_account_ids(self):
        data = accounts(routes=('mcp',))
        target = data['omni']['accounts']
        target.append(dict(target[0], id='second'))
        q = self.interview(data, win=False)
        self.assertEqual(set(q['choices']), {'target', 'second'})
        self.assertIn('Omni CLI', q['method_alternative'])
        self.assertIn(q['method_alternative'], q['message'])

    def test_omni_method_and_account_selection_precede_read_consent(self):
        data = accounts(routes=('mcp',))
        target = data['omni']
        target['accounts'].append(dict(target['accounts'][0], route='cli', id='local'))
        for win in (False, True):
            with self.subTest(win=win):
                q = self.interview(data, win=win, observed=['runner:omni-read'])
                self.assertEqual(q['step'], 'select_account')
                self.assertEqual(q['operation'], 'omni-read')
                self.assertIn('Omni CLI', q['choices']['local'])
                self.assertIn('Omni MCP', q['choices']['target'])
                self.assertNotIn('confirm', q)
                self.assertNotIn('consent_key', q['operations']['omni-read'])
        target['selected'] = {'omni-read': 'local'}
        held = self.interview(data)
        self.assertEqual(held['step'], 'connection_unavailable')
        self.assertNotIn('confirm', held)
        ready = self.interview(data, observed=['runner:omni-read'])
        self.assertEqual(ready['operations']['omni-read']['route'], 'cli')
        self.assertEqual(ready['operations']['source-read']['route'], 'mcp')
        self.assertEqual(ready['step'], 'confirm_read')
        self.assertFalse(any('MCP' in c for c in ready['choices']))

    def test_windows_detected_cli_remains_visible_without_granting_access(self):
        for platform in S.BI_SOURCES:
            with self.subTest(platform=platform):
                data = accounts(platform, routes=('mcp',))
                if platform == 'databricks_aibi':
                    data['workflow'] = 'redesign'
                target = data['omni']
                target['accounts'].append(dict(target['accounts'][0], route='cli', id='desktop'))
                prompt = self.interview(data, platform)
                self.assertEqual(prompt['step'], 'select_account')
                self.assertIn('Omni MCP', prompt['choices']['target'])
                self.assertIn('setup needed', prompt['choices']['desktop'])
                self.assertNotIn('consent_key', prompt['operations']['omni-read'])
                target['selected'] = {'omni-read': 'desktop'}
                self.assertEqual(self.interview(data, platform)['step'], 'connection_unavailable')
                ready = self.interview(data, platform, observed=['runner:omni-read'])
                self.assertEqual(ready['operations']['omni-read']['route'], 'cli')
                self.assertEqual(ready['step'], 'confirm_read')
                self.assertFalse(ready['authorizes_read'])

    def test_new_method_does_not_replace_confirmed_account_or_reuse_stale_consent(self):
        data = accounts(routes=('mcp',))
        target = data['omni']
        first = self.interview(data, win=False)
        self.assertTrue(any('Omni CLI' in c for c in first['choices']))
        target['consent'] = {'omni-read': first['operations']['omni-read']['consent_key']}
        target['accounts'][0]['identity'] = 'verified'
        target['accounts'].insert(0, dict(target['accounts'][0], route='cli', id='local'))
        ready = self.interview(data, win=False)
        self.assertEqual(ready['operations']['omni-read']['status'], 'reported_match')
        self.assertEqual(ready['confirm'], ['source-read'])
        target['accounts'][1]['scope'] = 'another-region'
        self.assertEqual(self.interview(data, win=False)['step'], 'select_account')
        target['selected'] = {'omni-read': 'local'}
        self.assertEqual(self.interview(data, win=False)['operations']['omni-read']['status'], 'confirm_read')

    def test_omni_explicit_setup_keeps_separate_source_and_omni_preferences(self):
        for method in ('mcp', 'cli', 'offline'):
            data = accounts('looker', routes=('mcp',))
            data['omni'] = {'accounts': []}
            q, _ = S.migration_interview('looker', data, (), (), 'auto', {'omni-read': method}, guided=True)
            self.assertEqual(q['operations']['source-read']['route'], 'mcp')
            if method == 'offline':
                self.assertEqual(q['operations']['omni-read']['status'], 'retained_evidence')
            else:
                self.assertEqual(q['step'], 'missing_capability')
                self.assertIn(method.upper(), q['choices'][0])
                self.assertEqual(q['choices'][1:], ['Plan without connecting'])

    def test_windows_unsupported_cli_never_requests_consent(self):
        for platform in ('sigma','looker','tableau','powerbi','domo'):
            for guided in (True,False):
                with self.subTest(platform=platform, guided=guided):
                    q = self.interview(accounts(platform), platform, guided=guided,
                                       observed=['api:source-read','cli:source-read'])
                    self.assertEqual(q['step'], 'offer_api')
                    self.assertNotIn('confirm', q)
                    self.assertEqual(q['operations']['omni-read']['account'], 'target')
                    self.assertNotIn('consent_key', q['operations']['source-read'])
        info = accounts(routes=('cli',))
        self.assertEqual(self.interview(info)['step'], 'connection_unavailable')
        info['source']['api_available'] = ['source-read']
        self.assertEqual(self.interview(info)['step'], 'offer_api')
        self.assertEqual(self.interview(info,route='cli')['step'], 'connection_unavailable')
        info['source']['selected'] = {'source-read':'cli'}
        self.assertEqual(self.interview(info)['step'], 'connection_unavailable')

    def test_mcp_qualified_cli_and_mac(self):
        for win in (False,True):
            both = self.interview(accounts(routes=('cli','api','mcp')), win=win)
            self.assertEqual(both['confirm'], ['source-read','omni-read'])
            self.assertEqual(both['operations']['source-read']['route'], 'mcp')
            q = self.interview(accounts(), win=win, observed=['runner:source-read'] if win else [])
            self.assertEqual(q['operations']['source-read']['route'], 'cli')
            self.assertEqual(q['step'], 'confirm_read')
        self.assertEqual(self.interview(accounts(), observed=['runner:omni-read'])['step'], 'offer_api')
        info = accounts(routes=('mcp',))
        info['omni']['accounts'][0]['route'] = 'cli'
        self.assertEqual(self.interview(info)['step'], 'connection_unavailable')
        self.assertNotIn('confirm', self.interview(info))

    def test_private_field_guide_only_for_selected_api(self):
        info = accounts('looker', routes=())
        info['source']['api_available'] = ['source-read']
        self.assertNotIn('field_guide', self.interview(info, 'looker'))
        api = S._api_helper()
        with patch.object(api, '_read', side_effect=AssertionError('unexpected file read')) as reader:
            with patch.object(api, 'migration_environment', return_value={
                    'methods': ['private_env'], 'message': 'Save locally.', 'environment':'local'}), \
                    patch.object(S, '_api_helper', return_value=api):
                choice = self.interview(info, 'looker', route='api')
            self.assertEqual(choice['step'], 'prepare_api')
            self.assertEqual(choice['field_guide']['options'],
                             [['LOOKER_ACCESS_TOKEN'], ['LOOKER_CLIENT_ID','LOOKER_CLIENT_SECRET']])
            reader.assert_not_called()

    def private_question(self):
        info = accounts('looker', routes=())
        info['source']['api_available'] = ['source-read']
        api = S._api_helper()
        with patch.object(api, 'migration_environment', return_value={
                'methods':['private_env'], 'message':'Save locally.', 'environment':'local'}), \
                patch.object(S, '_api_helper', return_value=api):
            q = self.interview(info, 'looker', route='api')
        self.assertIn('Compare field names', q['choices'])
        return {'intent':'migration', 'interview':q}, info

    def test_compare_public_names_never_registers_a_profile(self):
        result, info = self.private_question()
        before = json.dumps(info)
        step = fixture.START.private_profile_step
        reply = step(result, info, 'fields', credential_names=[
            'LOOKERSDK_CLIENT_ID', 'LOOKERSDK_CLIENT_SECRET', 'LOOKERSDK_BASE_URL',
            'OMNI_API_KEY', 'OTHER_FIELD'])
        hints = reply['field_guide']['name_hints']
        self.assertEqual(list(hints), ['LOOKERSDK_CLIENT_ID', 'LOOKERSDK_CLIENT_SECRET'])
        self.assertEqual(list(hints.values()), ['LOOKER_CLIENT_ID', 'LOOKER_CLIENT_SECRET'])
        self.assertEqual(reply['field_guide']['address_checks'], ['LOOKERSDK_BASE_URL'])
        self.assertNotIn('OMNI_API_KEY', json.dumps(reply))
        self.assertNotIn('OTHER_FIELD', json.dumps(reply))
        self.assertFalse(reply['credentials_checked'] or reply['access_verified'] or
                         reply['query_authorized'] or reply['write_authorized'])
        self.assertIn('LOOKERSDK_CLIENT_ID', step(result, info, 'fields')['message'])
        conflict = step(result, info, 'fields', credential_names=['LOOKER_CLIENT_ID', 'LOOKERSDK_CLIENT_ID'])
        self.assertEqual(conflict['field_guide']['name_hints'], {})
        self.assertEqual(conflict['field_guide']['ambiguous_fields'], ['LOOKER_CLIENT_ID'])
        for invalid in (['OTHER_FIELD='], 'OTHER_FIELD', ['OTHER_FIELD'] * 2, [None], {'OTHER_FIELD':1}):
            with self.assertRaises(ValueError) as error:
                step(result, info, 'fields', credential_names=invalid)
            self.assertNotIn('OTHER_FIELD', str(error.exception))
        self.assertEqual(json.dumps(info), before)
        omni = S._api_helper().profile_field_guide('omni', credential_names=['OMNI_API_KEY', 'LOOKER_CLIENT_ID'])
        self.assertEqual(list(omni['name_hints']), ['OMNI_API_KEY'])
        self.assertEqual(omni['name_hints']['OMNI_API_KEY'], 'OMNI_API_TOKEN')
        self.assertNotIn('LOOKER', str(omni))
        info['source']['declined_api'] = ['source-read']
        with self.assertRaises(ValueError):
            step(result, info, 'fields')

    def test_not_visible_or_wrong_editor_keeps_account_and_permissions_unchanged(self):
        result, info = self.private_question()
        before = json.dumps(info)
        step = fixture.START.private_profile_step
        with patch.dict(S.os.environ, {}, clear=True), patch('subprocess.Popen', side_effect=AssertionError):
            retry = step(result, info, 'not_visible', environment='local')
            self.assertIn('Reopen private file', retry['choices'])
            wrong = step(result, info, 'different_file', environment='local')
            self.assertNotIn('Reopen private file', wrong['choices'])
            with patch.dict(S.os.environ, {'SSH_TTY':'synthetic'}):
                remote = step(result, info, 'not_visible', environment='local')
                self.assertNotIn('Reopen private file', remote['choices'])
            result['interview']['execution']['environment'] = 'restricted'
            held = step(result, info, 'not_visible', environment='local')
            self.assertNotIn('Reopen private file', held['choices'])
            for reply in (retry, wrong, remote, held):
                self.assertIn('Continue without connecting', reply['choices'])
                self.assertFalse(reply['credentials_checked'] or reply['access_verified'] or
                                 reply['query_authorized'] or reply['write_authorized'])
            self.assertEqual(json.dumps(info), before)
            for action in ('open', 'saved'):
                with self.assertRaises(ValueError):
                    step(result, info, action, environment='local')

    def test_unsupported_or_declined_operation_never_opens_profile(self):
        info = accounts(routes=())
        self.assertEqual(self.interview(info,route='api')['step'], 'missing_capability')
        info['source'].update(api_available=['source-read'],declined_api=['source-read'])
        q = self.interview(info,route='api')
        self.assertEqual(q['operations']['source-read']['status'], 'deferred')
        with self.assertRaises(ValueError):
            fixture.START.private_profile_step({'intent':'net-new','interview':q}, info,'open',
                                               account='one',profile='test',origin='https://example.invalid')

    def test_scoped_reference_rechecks_identity_and_rejects_unexpected_values(self):
        info = accounts(routes=('api',))
        src = info['source']
        row = src['accounts'][0]
        ref = row['api_profile'] = dict(provider='sigma',profile='shop',origin='https://shop.example.invalid')
        src['selected'] = {'source-read':'api'}
        def ask(mode='local'):
            return S.migration_interview('sigma', info, (), (), 'auto', {}, environment=mode)[0]
        with patch.dict(S.os.environ, {}, clear=True):
            first = ask()
            src['consent'] = {'source-read':first['operations']['source-read']['consent_key']}
            row['identity'] = 'verified'
            self.assertEqual(ask()['operations']['source-read']['status'], 'reported_match')
            self.assertEqual(ask('restricted')['step'], 'connection_unavailable')
            for key, changed in [('profile','new'),('origin','https://another.example.invalid')]:
                with patch.dict(ref,{key:changed}):
                    self.assertEqual(ask()['operations']['source-read']['status'], 'confirm_read')
            for data in [dict(provider='omni'),dict(origin='https://example.invalid/data'),dict(secret='bad')]:
                with patch.dict(ref,data), self.assertRaises(ValueError):
                    ask()
            row['route'] = 'mcp'
            with self.assertRaises(ValueError):
                ask()

    def test_missing_or_different_guide_only_blocks_new_joint_setup(self):
        path = self.entries['dma'].parent.parent / 'references/api-setup.md'
        for missing in (False,True):
            if missing:
                path.unlink()
            else:
                path.write_text('other release', encoding='utf-8')
            for role in self.entries:
                entry = fixture.load(self.entries[role])
                opts = dict(host='cursor', workspace=self.folder, work_parent=self.folder)
                self.assertEqual(entry.start('migration',source='sigma',**opts)['next_action'], 'recover')
                for intent, action in [('resume','resume_existing'),('net-new','existing_workflow'),
                                       ('refactor','assess_together'),('tour','sample')]:
                    self.assertEqual(entry.start(intent,**opts)['next_action'],action)

    def test_setup_guides_cannot_request_shell_entry(self):
        root = Path(__file__).resolve().parents[1]
        skill = fixture.SCRIPTS.parent
        for path in (root / 'AGENTS.md', root / 'CLAUDE.md', skill / 'SKILL.md',
                     *sorted((root / '.cursor/rules').glob('*.mdc')),
                     skill / 'references/start-omni.md', skill / 'references/api-setup.md'):
            text = path.read_text(encoding='utf-8').lower()
            self.assertIn('in chat', text, path)
            self.assertNotRegex(text, r'--prompt-local|masked.local.prompt|read-host|\$env:|setx |\bgetpass\b')
            if path.name in ('api-setup.md','start-omni.md'):
                self.assertNotIn('```powershell', text)
                self.assertIn('.env', text)
