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
