"""Offline entry tests, including both directions and incomplete installations."""
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


def load(path):
    spec = importlib.util.spec_from_file_location('shared_start_test', path)
    obj = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


FIXTURES = load(Path(__file__).with_name('test_accelerator_setup.py'))
SCRIPTS = FIXTURES.SCRIPTS
START = load(SCRIPTS / 'accelerator_start.py')


class StartTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve() / 'my two checkouts'
        self.entries = {}
        for role, name in START.NAMES.items():
            skills = self.folder / START.CHECKOUTS[role] / 'skills'
            FIXTURES.bundle(skills, name)
            FIXTURES.put(skills.parent / 'AGENTS.md', '# Start Omni\n')
            FIXTURES.put(skills / name / 'references/api-setup.md', '# Private setup')
            scripts = skills / name / 'scripts'
            for filename in ('accelerator_start.py', 'accelerator_setup.py', 'windows_files.py', 'api_setup.py'):
                shutil.copyfile(SCRIPTS / filename, scripts / filename)
            self.entries[role] = scripts / 'accelerator_start.py'

    def cli(self, role, *args, expected=0, cwd=None):
        run = subprocess.run([sys.executable, '-I', '-S', '-B', str(self.entries[role]), *map(str, args)],
                             capture_output=True, text=True, cwd=cwd or self.folder)
        self.assertEqual(run.returncode, expected, run.stderr)
        result = json.loads(run.stdout)
        self.assertFalse(result['authorizes_write'])
        self.assertFalse(result.get('agents_dispatched'))
        self.assertFalse(result.get('created_project'))
        return result

    def assert_branch_recovery(self, role, option, step, expected_action):
        recover = load(self.entries[role]).branch_recovery_step
        for host in ('codex', 'claude_code', 'cursor'):
            with self.subTest(host=host, entry=role, operation=option):
                entry = self.cli(role, '--intent', 'resume', '--host', host, option,
                                 '--work-parent', self.folder)
                self.assertEqual(entry['next_action'], expected_action)
                self.assertFalse(entry['authorizes_read'])
                pending = step(entry, None)
                self.assertEqual(pending['next_action'], 'review_pending')
                self.assertEqual(pending['reason'], 'service_unavailable')
                self.assertFalse(pending['authorizes_read'] or pending['authorizes_write'] or pending['release_approved'])
                self.assertEqual(pending['choices'], ['Use an approved connection', 'Prepare a lead handoff',
                                                     'Save and pause'])
                self.assertEqual(list(pending['recovery']), pending['choices'])
                self.assertNotIn(str(self.folder), json.dumps(pending))
                self.assertEqual(step(entry, None, 'stop')['next_action'], 'paused')
                for choice in pending['choices']:
                    with self.assertRaises(ValueError):
                        step(entry, None, choice)
                connect, handoff, pause = pending['choices']
                calls = []

                class FreshSession:
                    def step(self, *args, **kwargs):
                        calls.append('unexpected replay')

                def reconnect(route):
                    calls.append(route)
                    return FreshSession()

                fresh = recover(entry, pending, connect, reconnect=reconnect)
                self.assertEqual(fresh['next_action'], 'confirm_branch_scope')
                draft = recover(entry, pending, handoff)
                self.assertEqual((draft['next_action'], draft['sent']), ('show_branch_handoff', False))
                self.assertIn(pending['operation'], draft['draft'])
                paused = recover(entry, pending, pause)
                self.assertEqual(paused['next_action'], 'paused')
                for reply in (fresh, draft, paused):
                    self.assertFalse(reply['authorizes_read'] or reply['authorizes_write'] or reply['release_approved'])
                    self.assertNotIn(str(self.folder), json.dumps(reply))
                self.assertEqual(calls, [expected_action])
        return entry

    def test_explicit_branch_check_requires_resume_and_a_matching_host_pair(self):
        for role in self.entries:
            entry = self.assert_branch_recovery(role, '--check-branch', START.branch_check_step, 'check_saved_branch')
            for intent in ('tour', 'welcome', 'migration', 'refactor', 'pre-migration-refactor', 'net-new'):
                with self.assertRaises(ValueError):
                    START.start(intent, check_branch=True)
            with self.assertRaises(ValueError):
                START.branch_check_step(entry, None, 'merge')
        self.entries['dma'].unlink()
        self.assertEqual(self.cli('oaa','--intent','resume','--check-branch','--host','codex',
                                  '--work-parent',self.folder)['next_action'], 'recover')

    def test_branch_review_is_separate_and_never_deletes_from_chat(self):
        for role in self.entries:
            entry = self.assert_branch_recovery(role, '--review-branches', START.branch_review_step,
                                                'review_migration_branches')
            for action in ('delete', 'cleanup', 'merge', 'request_cleanup', 'hold'):
                with self.assertRaises(ValueError):
                    START.branch_review_step(entry, None, action)
        for intent in ('tour', 'welcome', 'migration', 'refactor', 'pre-migration-refactor', 'net-new'):
            with self.assertRaises(ValueError):
                START.start(intent, review_branches=True)
        with self.assertRaises(ValueError):
            START.start('resume', review_branches=True, check_branch=True)
        self.entries['dma'].unlink()
        self.assertEqual(self.cli('oaa', '--intent', 'resume', '--review-branches', '--host', 'codex',
                                  '--work-parent', self.folder)['next_action'], 'recover')

    def test_branch_recovery_rejects_changed_choices_and_never_replays_expired_requests(self):
        for role in self.entries:
            module = load(self.entries[role])
            calls = []

            class Expired:
                def step(self, action, **options):
                    calls.append(action)
                    return dict(next_action='review_pending', reason='session_expired', message='private fixture')

            def unavailable(route):
                calls.append(route)
                raise RuntimeError('private fixture')

            entry = dict(intent='resume', next_action='review_migration_branches')
            pending = module.branch_review_step(entry, Expired(), 'reconcile', reference='private fixture')
            self.assertEqual(pending['reason'], 'session_expired')
            connect, handoff, pause = pending['choices']
            recover = module.branch_recovery_step
            for invalid in (dict(pending, operation='branch comparison'), dict(pending, authorizes_read=True),
                            dict(pending, choices=[connect]), dict(pending, reason='unknown'), None):
                with self.assertRaises(ValueError):
                    recover(entry, invalid, connect, reconnect=unavailable)
            for invalid in (None, dict(entry, next_action=[]), dict(entry, next_action='check_saved_branch'),
                            dict(entry, intent='welcome')):
                with self.assertRaises(ValueError):
                    recover(invalid, pending, connect, reconnect=unavailable)
            for choice in ('review', 'request_cleanup', 'reconcile', 'approve', pause, handoff):
                with self.assertRaises(ValueError):
                    recover(entry, pending, choice, reconnect=unavailable)
            self.assertEqual(calls, ['reconcile'])
            for factory in (None, True, lambda route: True, unavailable):
                blocked = recover(entry, pending, connect, reconnect=factory)
                self.assertEqual(blocked['next_action'], 'review_pending')
                self.assertEqual(blocked['choices'], [handoff, pause])
                with self.assertRaises(ValueError):
                    recover(entry, blocked, connect, reconnect=unavailable)
                draft = recover(entry, blocked, handoff)
                self.assertIn('cleanup on hold', draft['draft'])
                self.assertNotIn('private fixture', json.dumps([pending, blocked, draft]))
                self.assertEqual(recover(entry, blocked, pause)['next_action'], 'paused')
            self.assertEqual(calls, ['reconcile', 'review_migration_branches'])

    def test_unverified_branch_response_holds_and_preserves_real_comparison_findings(self):
        entry = dict(intent='resume', next_action='check_saved_branch')
        for role in self.entries:
            module = load(self.entries[role])

            class Session:
                def step(self, action):
                    if isinstance(response, Exception):
                        raise response
                    return response

            for response in (None, 'private fixture', RuntimeError('private fixture'),
                             dict(next_action='review_pending', message='private fixture'),
                             dict(next_action='comparison_complete', authorizes_write=True)):
                blocked = module.branch_check_step(entry, Session())
                self.assertEqual(blocked['reason'], 'review_unverified')
                self.assertNotIn('private fixture', json.dumps(blocked))
                self.assertEqual(blocked['choices'], ['Prepare a lead handoff', 'Save and pause'])
                self.assertEqual(module.branch_check_step(entry, Session(), 'stop')['next_action'], 'paused')
            response = dict(next_action='review_pending', reason='session_expired')
            pending = module.branch_check_step(entry, Session())
            self.assertIn('Use an approved connection', pending['choices'])
            response = dict(next_action='review_pending', message='Review the differences.',
                            verdicts={'DIFFERS': 1}, authorizes_read=False, authorizes_write=False,
                            release_approved=False)
            self.assertEqual(module.branch_check_step(entry, Session()), response)
            with self.assertRaises(ValueError):
                module.branch_recovery_step(entry, response, 'Use an approved connection')

    def test_smoke_setup_is_opt_in_and_requires_host_approval(self):
        calls = []
        def profile(*, approve):
            calls.append(approve)
            return {'status':'REVIEW' if approve is None else 'PENDING'}
        self.assertEqual(START.smoke_profile_step(None)['status'], 'PENDING')
        self.assertEqual(START.smoke_profile_step(profile, action='decline')['status'], 'PENDING')
        self.assertEqual(calls, [])
        self.assertEqual(START.smoke_profile_step(profile)['status'], 'REVIEW')
        for action, value in (('check', 'yes'), ('review', 'approved'), ('check', profile)):
            with self.assertRaises(ValueError):
                START.smoke_profile_step(profile, action=action, approve=value)
        self.assertEqual(START.smoke_profile_step(profile, action='review', approve=profile)['status'], 'PENDING')
        self.assertEqual(calls, [None, profile])

    def test_real_local_entries_and_host_prompts(self):
        result = START.start()
        name = SCRIPTS.parent.name
        self.assertIn(name, [START.NAMES[key] for key in result['ready_skills']])
        self.assertEqual(list(result['choices']), ['tour', 'migration', 'refactor', 'net-new', 'unsure'])
        saved = self.cli('oaa', '--saved-work')
        self.assertEqual(list(saved['choices']), [*result['choices'], 'resume'])
        root = SCRIPTS.parents[2]
        for path in (root / 'README.md', root / 'AGENTS.md', root / 'CLAUDE.md',
                     SCRIPTS.parent / 'agents/openai.yaml', SCRIPTS.parent / 'SKILL.md'):
            self.assertIn('Start Omni', path.read_text(encoding='utf-8'))
        rules = (root / '.cursor/rules').glob('*.mdc')
        self.assertTrue(any('references/start-omni.md' in p.read_text(encoding='utf-8') for p in rules))

    def test_clear_goals_skip_the_menu_and_ignore_unrelated_connections(self):
        for intent in ('refactor', 'net-new', 'repair', 'resume', 'unsure'):
            with self.subTest(intent=intent):
                expected = START.start(intent)
                self.assertEqual(expected, START.start(intent, source='Lightdash', saved_work=True,
                                                       connections={'source': {'accounts': []}}))
                self.assertNotIn('interview', expected)
                self.assertNotIn('pilot', expected)
                if intent != 'unsure':
                    self.assertNotIn('choices', expected)
        self.assertIn('pre-migration-refactor', START.INTENTS)
        self.assertNotIn('pre-migration-refactor', START.CHOICES)

    def test_both_entry_directions_same_result_no_writes(self):
        before = {p: p.read_bytes() for p in self.folder.rglob('*') if p.is_file()}
        for host in ('cursor', 'codex', 'claude_code'):
            for intent, owner in [('migration', 'oaa'), ('refactor', 'dma')]:
                args = ('--workspace', self.folder, '--host', host, '--intent', intent)
                result = self.cli('oaa', *args)
                self.assertEqual(result, self.cli('dma', *args))
                self.assertEqual(result['next_action'], 'assess_together')
                self.assertEqual(result['coordinator'], owner)
                self.assertEqual(result['setup']['host_activation'], 'unknown')
                review = result['joint_assessment']
                self.assertEqual(set(review['pending_evidence']), {'oaa', 'dma'})
                self.assertEqual(set(review['instructions']), {'oaa', 'dma'})
                self.assertTrue(all(Path(path).is_file() for path in review['instructions'].values()))
                self.assertTrue(review['review_only'])
        self.assertEqual(before, {p: p.read_bytes() for p in self.folder.rglob('*') if p.is_file()})

    def test_approved_parent_is_enough_and_renamed_workspace_explains_recovery(self):
        for role in self.entries:
            result = self.cli(role, '--intent', 'migration')
            self.assertEqual(result['next_action'], 'assess_together')
            error = self.cli(role, '--workspace', self.folder / 'other', expected=2)
            self.assertIn('--companion-root', error['message'])

    def test_discovery_from_either_checkout_or_primary_skill_is_read_only(self):
        flags = ('--host', 'codex', '--intent', 'migration')
        before = {p: p.read_bytes() for p in self.folder.rglob('*') if p.is_file()}
        for role, entry in self.entries.items():
            expected = self.cli(role, *flags, '--workspace', self.folder)
            for cwd in (entry.parents[3], entry.parents[1]):
                with self.subTest(role=role, cwd=cwd.name):
                    result = self.cli(role, *flags, cwd=cwd)
                    self.assertEqual(result, expected)
                    self.assertEqual(result['next_action'], 'assess_together')
                    task = result['setup']['task']
                    self.assertEqual(Path(task['work_parent']), self.folder)
                    self.assertFalse(task['verified_access'] or task['workspace_created'] or task['authorizes_write'])
        self.assertEqual(before, {p: p.read_bytes() for p in self.folder.rglob('*') if p.is_file()})
        peer = self.entries['dma'].with_name('accelerator_setup.py')
        peer.write_bytes(b'raise RuntimeError("never load a discovered peer")\n')
        blocked = self.cli('oaa', *flags, cwd=self.entries['oaa'].parents[3])
        self.assertEqual(blocked['setup']['pair'], 'entry_mismatch')
        self.assertEqual(blocked['next_action'], 'recover')

    def test_discovery_respects_explicit_roots_and_resume(self):
        cwd = self.entries['oaa'].parents[3]
        alternate = self.folder / 'selected' / 'skills'
        shutil.copytree(self.entries['dma'].parents[2], alternate)
        result = self.cli('oaa', '--intent', 'resume', '--companion-root', alternate,
                          '--work-parent', alternate.parent, cwd=cwd)
        self.assertEqual(result['next_action'], 'resume_existing')
        self.assertEqual(Path(result['setup']['dma']['root']), alternate)
        self.assertEqual(Path(result['setup']['task']['work_parent']), alternate.parent)
        self.cli('oaa', '--workspace', alternate.parent, expected=2, cwd=cwd)
        inspected = self.cli('oaa', '--inspect-root', alternate, cwd=cwd)
        self.assertEqual(inspected['next_action'], 'review_installation')
        self.assertEqual(inspected['setup']['oaa']['status'], 'missing')

    def test_discovery_excludes_unsafe_or_unrecognized_locations(self):
        entry = self.entries['oaa']
        checkout = entry.parents[3]
        with patch.object(Path, 'cwd', return_value=entry.parent):
            self.assertIsNone(START._checkout_workspace(entry))
        with patch.object(Path, 'cwd', return_value=checkout):
            with patch.object(Path, 'home', return_value=self.folder):
                self.assertIsNone(START._checkout_workspace(entry))
            with patch.object(Path, 'lstat', side_effect=PermissionError):
                self.assertIsNone(START._checkout_workspace(entry))
            (checkout / 'AGENTS.md').unlink()
            self.assertIsNone(START._checkout_workspace(entry))
            FIXTURES.put(checkout / 'AGENTS.md', '# Start Omni\n')
            peer = self.entries['dma'].parents[3]
            moved = peer.rename(self.folder / 'outside')
            try:
                peer.symlink_to(moved, target_is_directory=True)
            except (OSError, NotImplementedError):
                # Windows hosts without symlink privileges still test the reparse check.
                info = unittest.mock.Mock(st_mode=START.stat.S_IFDIR,
                                          st_file_attributes=START.stat.FILE_ATTRIBUTE_REPARSE_POINT)
                with patch.object(Path, 'lstat', return_value=info):
                    self.assertIsNone(START._checkout_workspace(entry))
            else:
                self.assertIsNone(START._checkout_workspace(entry))
        root = Path(entry.anchor)
        with patch.object(Path, 'cwd', return_value=root):
            self.assertIsNone(START._checkout_workspace(root / entry.relative_to(self.folder)))

    def test_discovery_keeps_standalone_work_and_explains_a_missing_peer(self):
        self.entries['oaa'].parents[3].rename(self.folder / 'renamed')
        cwd = self.entries['dma'].parents[3]
        for intent, action in [('migration', 'recover'), ('refactor', 'partial_assessment')]:
            result = self.cli('dma', '--intent', intent, cwd=cwd)
            self.assertEqual(result['next_action'], action)
            self.assertEqual(result['pending_setup'], ['oaa'])
            self.assertIn('Omni-Artifact-Accelerator', result['message'])
            self.assertIn('side by side', result['message'])
        for focus, action in [('models', 'existing_workflow'), ('artifacts', 'recover')]:
            result = self.cli('dma', '--intent', 'net-new', '--focus', focus, cwd=cwd)
            self.assertEqual(result['next_action'], action)
            if action == 'recover':
                self.assertIn('Omni-Artifact-Accelerator', result['message'])

    def test_explicit_scopes_only_restrict_delivery(self):
        model = self.cli('oaa', '--intent', 'migration', '--focus', 'models', '--companion-root',
                         self.entries['dma'].parents[2])
        self.assertEqual(model['coordinator'], 'dma')
        self.assertIn('consumers only', model['joint_assessment']['actions']['oaa'])
        artifact = self.cli('dma', '--intent', 'refactor', '--focus', 'artifacts', '--workspace', self.folder)
        self.assertEqual(artifact['coordinator'], 'oaa')
        self.assertIn('reuse only', artifact['joint_assessment']['actions']['dma'])

    def test_explicit_build_handoff_is_scoped_and_read_only(self):
        for role in self.entries:
            result = self.cli(role, '--intent', 'net-new', '--host', 'cursor', '--workspace', self.folder,
                              '--build-surface', 'report', '--build-surface', 'app', '--build-surface', 'dashboard')
            packet = result['build_handoff']
            self.assertEqual(packet['surfaces'], {'app': 'app_authoring', 'dashboard': 'dashboard_authoring',
                                                 'report': 'report_preparation'})
            self.assertEqual(packet['package_sha256'], result['setup']['oaa']['identity_sha256'])
            self.assertNotIn(str(self.folder), json.dumps(packet))
            self.assertEqual(packet['host_activation'], 'unknown')
            self.assertFalse(packet['authorizes_read'] or packet['authorizes_write'] or result['paired_assessment'])
            self.assertIsNone(packet['package_match'])
            held = self.cli(role, '--intent', 'net-new', '--host', 'codex', '--workspace', self.folder,
                            '--build-surface', 'report', '--need', 'render')
            self.assertEqual(held['build_handoff']['next_action'], 'recover')
            self.assertEqual(held['build_handoff']['hold'], 'render')
            self.assertIn('renderer', held['build_handoff']['message'])
            self.assertEqual(self.cli(role, '--intent', 'net-new', '--host', 'cursor', '--workspace', self.folder,
                                     '--build-surface', 'report', '--need', 'dashboard-write',
                                     expected=2)['next_action'], 'recover')
        for intent in ('migration', 'refactor', 'repair', 'resume', 'tour', 'welcome', 'unsure'):
            with self.assertRaises(ValueError):
                START.start(intent, build_surfaces=['report'])
        for options in (dict(build_surfaces=['other']), dict(build_surfaces=['report'], draft='update-app'),
                        dict(build_package_sha256='unverified'), dict(build_surfaces=['app'], focus='models')):
            with self.assertRaises(ValueError):
                START.start('net-new', **options)

    def test_peer_missing_or_incomplete_keeps_owner_and_pending_review(self):
        peer = self.entries['oaa'].parents[3]
        renamed = peer.rename(self.folder / 'other checkout')
        missing = self.cli('dma', '--intent', 'migration')
        renamed.rename(peer)
        self.assertEqual(missing['next_action'], 'recover')
        self.assertEqual(missing['pending_setup'], ['oaa'])
        self.assertEqual(missing['coordinator'], 'oaa')
        (self.entries['dma'].parent / 'guided_workflow.py').unlink()
        partial = self.cli('oaa', '--workspace', self.folder, '--intent', 'migration')
        # A long Windows temp path can put the old 152-unit layout over budget.
        checkout = self.entries['dma'].parents[3]
        units = len(str(checkout).encode('utf-16-le')) // 2
        if sys.platform == 'win32' and units + 1 + 152 > 259:
            self.assertEqual(partial['next_action'], 'recover')
            self.assertEqual(partial['reason'], 'incomplete_windows_checkout')
            self.assertEqual(partial['choices'][0], 'Check a shorter private folder')
            self.assertFalse(partial['authorizes_read'])
        else:
            self.assertEqual(partial['next_action'], 'partial_assessment')
            self.assertEqual(set(partial['joint_assessment']['instructions']), {'oaa'})
        self.assertEqual(partial['pending_setup'], ['dma'])
        self.assertEqual(partial['setup']['dma']['status'], 'incomplete')

    def test_recover_matching_crlf_copies_and_leave_user_work_untouched(self):
        for script in self.entries.values():
            script.write_bytes(script.read_bytes().replace(b'\n', b'\r\n'))
        saved = FIXTURES.put(self.folder / 'saved/decisions.md', 'keep\r\n')
        for role in self.entries:
            result = self.cli(role, '--intent', 'migration')
            self.assertEqual(result['next_action'], 'recover')
            self.assertEqual(set(result['pending_setup']), set(self.entries))
            self.assertFalse(result['authorizes_read'])
            self.assertIn('clean copy', result['message'])
            self.assertNotIn('interview', result)
            self.assertEqual(saved.read_bytes(), b'keep\r\n')
            FIXTURES.put(self.entries[role].with_name('migration_preflight.py'),
                         'raise RuntimeError("drifted copy must not load")')
            held = self.cli(role, '--intent', 'migration', '--model-parsers')
            self.assertEqual(held['next_action'], 'recover')
            self.assertNotIn('parser_check', held['setup'])

    def test_parser_check_is_explicit_and_before_credentials(self):
        for role, entry in self.entries.items():
            shutil.copyfile(SCRIPTS / 'migration_preflight.py', entry.with_name('migration_preflight.py'))
            result = self.cli(role, '--intent', 'migration', '--model-parsers')
            self.assertEqual(result['next_action'], 'recover')
            self.assertEqual(result['pending_setup'], ['model-parsers'])
            self.assertIn('3.12', result['message'])
            self.assertFalse(result['authorizes_read'] or result['setup']['parser_check']['install_authorized'])
            self.assertNotIn('interview', result)
            self.assertEqual(START.diagnostic(result)['first_hold'], 'model-parsers')
            self.assertNotIn('parser_check', self.cli(role, '--intent', 'migration')['setup'])

    def test_branch_label_pair_identity_and_unchanged_net_new(self):
        git = self.entries['dma'].parents[3] / '.git'
        FIXTURES.put(git / 'HEAD', 'ref: refs/heads/main\n')
        FIXTURES.put(git / 'refs/heads/main', 'a' * 40 + '\n')
        result = self.cli('oaa', '--intent', 'refactor')
        self.assertEqual(result['setup']['dma']['revision'], 'a' * 40)
        self.assertEqual(result['setup']['pair'], 'compatible_entry')
        peer = self.entries['dma'].with_name('accelerator_setup.py')
        before = peer.read_bytes()
        peer.write_bytes(before.replace(b'\n', b'\r\n'))
        for role in self.entries:
            check = self.cli(role, '--intent', 'migration')
            self.assertEqual(check['next_action'], 'recover')
            self.assertEqual(check['setup']['pair'], 'entry_mismatch')
            self.assertNotIn('joint_assessment', check)
        self.assertEqual(self.cli('oaa', '--intent', 'net-new')['next_action'], 'existing_workflow')
        self.assertNotEqual(peer.read_bytes(), before)

    def test_check_requested_operations_only(self):
        opts = ('--host', 'codex', '--intent', 'migration')
        for routes in ([], ['cli'], ['mcp'], ['cli', 'mcp']):
            flags = [v for r in routes for v in ('--observed', r + ':omni-read')]
            if len(routes) == 2:
                flags.extend(['--observed', 'runner:omni-read'])
            task = self.cli('oaa', *opts, '--need', 'omni-read', *flags)['setup']['task']
            self.assertEqual(task['operations']['omni-read']['route'],
                             routes[0] if len(routes) == 1 else None)
            if len(routes) == 2:
                self.assertEqual(task['operations']['omni-read']['status'], 'choose_connection')
                self.assertEqual(task['operations']['omni-read']['choices'][:2], ['Use Omni MCP', 'Use Omni CLI'])
            self.assertFalse(task['verified_access'] or task['authorizes_write'])
            self.assertNotIn('publish', task['operations'])
        task = self.cli('dma', *opts, '--route', 'offline', '--observed', 'mcp:source-read',
                        '--need', 'source-read', '--need', 'query')['setup']['task']
        self.assertEqual(task['first_hold']['step'], 'source-read')
        local = self.cli('dma', *opts)['setup']['task']
        self.assertIsNone(local['first_hold'])
        unsafe = self.cli('oaa', *opts, '--work-parent', self.entries['dma'].parent)
        self.assertEqual(unsafe['setup']['task']['first_hold']['step'], 'workspace')

    def test_windows_operations_and_safe_work_parent(self):
        verifier = FIXTURES.S
        info = {'host': 'cursor', **{role: {'root': str(path.parents[2])} for role, path in self.entries.items()}}
        def task(parent, route='auto'):
            return verifier.check_task(info, parent, ['omni-read', 'model-update', 'dashboard-write'],
                                       ['cli:omni-read', 'api:omni-read', 'runner:model-update'], route)
        with patch.object(verifier, '_windows') as windows:
            windows.return_value.no_links.side_effect = lambda path: path
            result = task(self.folder)
            self.assertIsNone(result['operations']['omni-read']['route'])
            self.assertEqual(result['operations']['omni-read']['status'], 'choose_connection')
            self.assertTrue(any('API' in item for item in result['operations']['omni-read']['choices']))
            self.assertEqual([h['step'] for h in result['holds']], ['omni-read', 'dashboard-write'])
            self.assertEqual(task(self.folder, 'cli')['operations']['omni-read']['status'], 'windows_cli_preview')
            self.assertEqual(task(self.folder, 'mcp')['operations']['model-update']['status'], 'runner_required')
            self.assertEqual(task(self.folder, 'offline')['operations']['model-update']['route'], None)
            self.assertEqual(task(self.entries['dma'].parents[3])['first_hold']['step'], 'workspace')
            with patch.dict(verifier.os.environ, OneDrive=str(self.folder)):
                self.assertEqual(task(self.folder)['first_hold']['step'], 'workspace')
            self.assertFalse(result['workspace_created'] or result['authorizes_write'])

    def test_missing_decision_support_blocks_new_owner_but_does_not_replace_saved_work(self):
        for role, owner, request in [('dma', 'oaa', 'migration'), ('oaa', 'dma', 'refactor')]:
            for key in ('scripts/interview_decisions.py', 'references/interview-decisions.md'):
                target = self.entries[owner].parents[1] / key
                original = target.read_bytes()
                target.unlink()
                try:
                    new = self.cli(role, '--intent', request)
                    self.assertEqual(new['next_action'], 'recover')
                    self.assertEqual(new['setup'][owner]['missing'], [START.NAMES[owner] + '/' + key])
                    saved = self.cli(role, '--intent', 'resume')
                    self.assertEqual(saved['next_action'], 'resume_existing')
                    self.assertNotIn('interview', saved)
                finally:
                    target.write_bytes(original)

    def test_non_joint_routes_ignore_missing_peer(self):
        self.entries['dma'].parents[3].rename(self.folder / 'other checkout')
        self.assertNotIn('setup', self.cli('oaa', '--intent', 'tour'))
        for intent, expected in [('tour', 'sample'), ('resume', 'resume_existing'),
                                 ('net-new', 'existing_workflow'), ('repair', 'existing_workflow')]:
            result = self.cli('oaa', '--intent', intent)
            self.assertNotIn('joint_assessment', result)
            self.assertFalse(result['paired_assessment'])
            self.assertEqual(result['next_action'], expected)
        self.cli('oaa', '--intent', 'resume', '--focus', 'models', expected=2)

    def test_outdated_install_as_data_never_a_dispatch_source(self):
        installed = self.folder / 'installed'
        FIXTURES.bundle(installed, START.NAMES['oaa'])
        FIXTURES.bundle(installed, START.NAMES['dma'])
        self.cli('oaa', '--inspect-root', installed, '--intent', 'migration', expected=2)
        peer = self.entries['dma'].parents[2]
        for name in FIXTURES.S.DMA_OPTIONAL[:3]:
            FIXTURES.put(peer / name / 'SKILL.md', 'reviewed')
            if name != FIXTURES.S.DMA_OPTIONAL[2]:
                FIXTURES.put(installed / name / 'SKILL.md', 'reviewed')
        stage = installed / FIXTURES.S.DMA_OPTIONAL[0]
        FIXTURES.put(stage / 'scripts/example.py', 'raise RuntimeError("never import this")')
        self.assertNotIn('stage_comparison', self.cli('oaa', '--workspace', self.folder)['setup']['dma'])
        result = self.cli('oaa', '--inspect-root', installed, '--companion-reference-root',
                          self.entries['dma'].parents[2])
        self.assertEqual(result['next_action'], 'review_installation')
        stages = result['setup']['dma']['stage_comparison']
        self.assertEqual([stages[name] for name in FIXTURES.S.DMA_OPTIONAL[:4]],
                         ['different', 'match', 'missing', 'unverified'])
        self.assertFalse(result['ready_skills'] or result['authorizes_read'])
        self.assertNotIn('never import this', json.dumps(result))
        FIXTURES.put(peer / FIXTURES.S.DMA_OPTIONAL[1] / 'SKILL.md', ' ')
        checked = self.cli('dma', '--inspect-root', installed, '--companion-reference-root',
                           self.entries['oaa'].parents[2])
        self.assertEqual(checked['setup']['dma']['stage_comparison'][FIXTURES.S.DMA_OPTIONAL[1]], 'unverified')
        for key in ('dma', 'oaa'):
            self.assertEqual(result['setup'][key]['status'], 'drift')
            self.assertEqual(result['setup'][key]['comparison'], 'different')


class BuildResumeTests(unittest.TestCase):
    """The host keeps a synthetic private chat while a separate checkout is verified."""
    def setUp(self):
        StartTests.setUp(self)
        for entry in self.entries.values():
            for name in ('interview_draft.py', 'interview_decisions.py'):
                shutil.copyfile(SCRIPTS / name, entry.with_name(name))
        self.items = [dict(id=key, value=value, status=status, ref='turn-' + str(i))
                      for i, (key, value, status) in enumerate((
                          ('brief', 'Explore store availability', 'confirmed'),
                          ('work_type', 'net-new', 'confirmed'),
                          ('goal', 'Check location and stock fields', 'confirmed'),
                          ('presentation', 'Map and daily summary', 'proposed'),
                          ('scope', 'Which region?', 'open'),
                          ('destination', 'How will teams use it?', 'open')))]
        self.options = dict(host='claude_code', focus='artifacts', workspace=self.folder,
                            need=['omni-read'], route='mcp')

    def windows_start(self, entry, need, observed, *, intent='net-new', **kwargs):
        verifier = entry._verifier()
        task = verifier.check_task

        def windows(*args, **options):
            with patch.object(verifier, '_windows'), patch.object(verifier, '_work_parent', return_value=str(self.folder)):
                return dict(task(*args, **options), platform='win32')

        options = dict(self.options, need=need, observed=observed)
        if intent == 'resume':
            options.pop('focus')
        with patch.object(entry, '_verifier', return_value=verifier), patch.object(verifier, 'check_task', windows):
            return entry.start(intent, **dict(options, **kwargs))

    def test_windows_save_intent_precedes_connection_and_survives_handoff(self):
        for path in self.entries.values():
            entry = load(path)
            for surface in ('dashboard', 'app'):
                need = [surface + '-write']
                observed = ['api:' + need[0]]
                ask = self.windows_start(entry, need, observed, route='api')
                self.assertEqual(ask['next_action'], 'choose_save')
                self.assertEqual(ask['selected_route'], 'api')
                self.assertNotIn('draft_step', ask)
                self.assertNotIn('runner_required', json.dumps(ask))
                for action in ('create', 'update'):
                    for intent in ('net-new', 'resume', 'repair'):
                        step = self.windows_start(entry, need, observed, intent=intent, route=ask['selected_route'],
                                                  draft=action + '-' + surface)
                        self.assertEqual(step['next_action'], 'check_draft_access')
                        self.assertEqual(step['draft_step']['delivery'], 'artifact_accelerator')
                        self.assertEqual(step['draft_step']['action'], action)
                        self.assertFalse(step['authorizes_read'] or step['authorizes_write'])
                with self.assertRaises(entry.SetupSelectionError):
                    self.windows_start(entry, need + ['publish'], observed, draft='update-' + surface)
                held = self.windows_start(entry, need, observed, route='cli', draft='update-' + surface)
                self.assertEqual(held['next_action'], 'recover_draft')
                self.assertEqual(held['draft_step']['route'], 'cli')
                self.assertFalse(held['draft_step']['available'])

    def test_windows_app_readiness_is_separate_from_draft_and_publish(self):
        for role, path in self.entries.items():
            entry = load(path)
            advice = self.windows_start(entry, [], ['api:app-write'], route='api', build_surfaces=['app'])
            self.assertEqual(advice['app_delivery'], advice['build_handoff']['app_delivery'])
            self.assertEqual(advice['app_delivery']['draft']['status'], 'requires_verification')
            self.assertEqual(advice['app_delivery']['publish']['status'], 'unavailable')
            self.assertIn('Windows Hello', advice['app_delivery']['message'])
            self.assertFalse(advice['setup']['task']['operations'])
            self.assertFalse(advice['authorizes_read'] or advice['authorizes_write'])
            for surface in ('dashboard', 'report'):
                other = self.windows_start(entry, [], [], build_surfaces=[surface])
                self.assertNotIn('app_delivery', other)
            for intent in ('net-new', 'repair', 'resume'):
                check = self.windows_start(entry, [], ['api:publish'], route='api', intent=intent, app_publish=True)
                self.assertEqual(check['app_delivery']['draft']['status'], 'unavailable')
                self.assertEqual(check['app_delivery']['publish']['status'], 'requires_verification')
                self.assertEqual(check['setup']['task']['operations'], {
                    'publish': dict(route='api', status='requires_verification', local_app_publish=True)})
                self.assertFalse(check['authorizes_read'] or check['authorizes_write'])
                self.assertNotIn('draft_step', check)
                if role == 'oaa':
                    self.assertEqual(check['next_action'], 'check_app_publish_access')
                    self.assertEqual(check['publish_step'], dict(surface='app', action='publish', route='api',
                                                                  available=True, delivery='artifact_accelerator'))
                else:
                    self.assertEqual(check['next_action'], 'artifact_accelerator')
                    self.assertNotIn('publish_step', check)

    def test_windows_no_implicit_publish_or_connection_fallback(self):
        for path in self.entries.values():
            entry = load(path)
            draft = self.windows_start(entry, [], ['api:publish'], route='api', draft='create-app')
            self.assertEqual(draft['next_action'], 'recover_draft')
            self.assertFalse(draft['draft_step']['available'])
            self.assertNotIn('runner_required', json.dumps(draft))
            generic = self.windows_start(entry, ['publish'], ['api:publish'], route='api')
            self.assertEqual(generic['setup']['task']['operations']['publish']['status'], 'runner_required')
            self.assertNotIn('publish_step', generic)
            for route in ('offline', 'auto', 'mcp', 'cli', 'api'):
                seen = ['api:app-write', 'cli:publish', 'mcp:publish']
                if route != 'api':
                    seen.append('api:publish')
                held = self.windows_start(entry, [], seen, route=route, app_publish=True)
                self.assertEqual(held['next_action'], 'recover_app_publish')
                self.assertNotIn('runner_required', json.dumps(held))
                self.assertEqual(held['setup']['task']['operations']['publish']['status'],
                                 held['app_delivery']['publish']['status'])
                self.assertNotIn('publish_step', held)
                self.assertIn('Publish manually in Omni', held['choices'])
                self.assertFalse(held['authorizes_read'] or held['authorizes_write'])
            for route in ('mcp', 'cli'):
                backed = self.windows_start(entry, [], ['runner:publish', route + ':publish', 'api:publish'],
                                            route='api', operation_route=['publish=' + route], app_publish=True)
                op = backed['setup']['task']['operations']['publish']
                self.assertTrue(op['runner_observed'])
                self.assertEqual(op['route'], route)
                self.assertNotIn('publish_step', backed)
            for options in (dict(draft='update-app'), dict(need=['app-write']), dict(check_branch=True),
                            dict(intent='migration'), dict(build_surfaces=['app']), dict(focus='models')):
                with self.assertRaises(entry.SetupSelectionError):
                    entry.start(**dict(dict(intent='net-new', app_publish=True), **options))

    def test_app_publish_respects_setup_holds_and_existing_mac_workflow(self):
        for path in self.entries.values():
            entry = load(path)
            held = self.windows_start(entry, [], ['api:publish'], route='api', host='unknown', app_publish=True)
            self.assertEqual(held['next_action'], 'recover')
            self.assertNotIn('publish_step', held)
            self.assertFalse(held['authorizes_read'] or held['authorizes_write'])
            verifier = entry._verifier()
            with patch.object(entry, '_verifier', return_value=verifier), patch.object(verifier, '_windows',
                    return_value=None), patch.object(sys, 'platform', 'darwin'):
                mac = entry.start('resume', app_publish=True, route='api', observed=['api:publish'],
                                  host='cursor', workspace=self.folder)
                self.assertEqual(mac['next_action'], 'resume_existing')
                self.assertNotIn('app_delivery', mac)
                self.assertNotIn('publish_step', mac)
                self.assertFalse(mac['authorizes_read'] or mac['authorizes_write'])
                self.assertNotIn('local_app_publish', mac['setup']['task']['operations']['publish'])

    def test_publish_dispatch_consumes_private_input_only_in_artifact_accelerator(self):
        import contextlib
        import io
        for role, path in self.entries.items():
            entry = load(path)
            args = ['--intent', 'resume', '--app-publish', '--route', 'api', '--observed', 'api:publish']
            ready = self.windows_start(entry, [], ['api:publish'], route='api', intent='resume', app_publish=True)
            owner = role == 'oaa'
            for mode in ('--publish-request-stdin', '--publish-session-stdin'):
                contents = io.BytesIO(b'{"step":"status"}\n')
                with contextlib.ExitStack() as stack:
                    stack.enter_context(patch.object(entry, 'start', return_value=ready))
                    stack.enter_context(patch.object(sys, 'platform', 'win32'))
                    stack.enter_context(patch.object(sys, 'stdin', buffer=contents))
                    spec = stack.enter_context(patch.object(entry.importlib.util, 'spec_from_file_location'))
                    factory = stack.enter_context(patch.object(entry.importlib.util, 'module_from_spec'))
                    output = stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                    host = factory.return_value
                    host.local_step.return_value = {'status': 'checked'}
                    host.local_session.return_value = iter([{'status': 'pending'}])
                    self.assertEqual(entry.main(args + [mode]), 0)
                    result = json.loads(output.getvalue())
                if not owner:
                    self.assertEqual(result['next_action'], 'artifact_accelerator')
                    self.assertEqual(contents.tell(), 0)
                    spec.assert_not_called()
                    continue
                self.assertEqual(spec.call_args.args[1].name, 'windows_app_publish.py')
                if mode == '--publish-request-stdin':
                    host.local_step.assert_called_once_with(ready, {'step': 'status'})
                    host.local_session.assert_not_called()
                else:
                    host.local_session.assert_called_once_with(ready, contents)
                    host.local_step.assert_not_called()
            if not owner:
                saved = self.windows_start(entry, [], ['api:app-write'], route='api', draft='update-app')
                with patch.object(entry, 'start', return_value=saved), patch.object(sys, 'platform', 'win32'), \
                        patch.object(sys, 'stdin') as stdin, contextlib.redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(entry.main(['--intent', 'net-new', '--route', 'api', '--draft', 'update-app',
                                                 '--draft-request-stdin']), 0)
                    self.assertEqual(json.loads(output.getvalue())['next_action'], 'artifact_accelerator')
                    stdin.buffer.read.assert_not_called()
            for extra in (['--diagnostic'], ['--publish-session-stdin'], ['--draft', 'create-app'],
                          ['--continue-build-stdin'], ['--draft-request-stdin'], ['--connections-stdin']):
                with patch.object(sys, 'stdin') as stdin, contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(entry.main(args + ['--publish-request-stdin'] + extra), 2)
                    stdin.buffer.read.assert_not_called()

    def test_published_query_requires_a_selected_capable_connector(self):
        for path in self.entries.values():
            entry = load(path)
            for key in ('omni-read', 'omni-query', 'query'):
                choose = self.windows_start(entry, [key], ['mcp:' + key, 'cli:' + key], route='auto')
                self.assertEqual(choose['setup']['task']['first_hold']['step'], key)
                self.assertEqual(choose['setup']['task']['operations'][key]['status'], 'choose_connection')
                self.assertIn('MCP', choose['choices'][0])
                self.assertIn('CLI', choose['choices'][1])
            for route, observed in [('offline', ['mcp:omni-query']), ('mcp', ['mcp:omni-read']),
                                    ('mcp', ['api:omni-query']), ('cli', ['cli:omni-query']),
                                    ('auto', ['api:omni-query']), ('api', ['api:query'])]:
                blocked = self.windows_start(entry, ['omni-query'], observed, route=route)
                self.assertEqual(blocked['next_action'], 'recover')
                self.assertFalse(blocked['authorizes_read'] or blocked['authorizes_write'])
                if route == 'auto':
                    self.assertIn('Use my Omni API connection', blocked['choices'])
            with self.assertRaises(ValueError):
                self.windows_start(entry, ['omni-query', 'query'], ['mcp:omni-query', 'runner:query'])
            legacy = self.windows_start(entry, ['query'], ['mcp:query'])
            self.assertIn('Read published data', legacy['choices'])
            packet = entry.build_checkpoint(legacy, dict(items=self.items))
            with self.assertRaises(entry.SetupSelectionError):
                self.windows_start(entry, ['omni-query'], ['api:omni-query'], route='api', continue_build=packet)
            resumed = self.windows_start(entry, ['omni-query'], ['mcp:omni-query'], continue_build=packet)
            self.assertEqual(resumed['build_context']['items'], self.items)
            self.assertEqual(resumed['next_action'], 'verify_connector_query')
            self.assertFalse(resumed['authorizes_read'])
            for route in ('mcp', 'api', 'cli'):
                observed = [route + ':omni-query'] + (['runner:omni-query'] if route == 'cli' else [])
                ready = self.windows_start(entry, ['omni-query'], observed, route=route)
                self.assertEqual(ready['next_action'], 'verify_connector_query')
                self.assertFalse(ready['authorizes_read'] or ready['authorizes_write'])
            held = self.windows_start(entry, ['query'], ['mcp:omni-query'], focus='models')
            self.assertEqual(held['setup']['task']['operations']['query']['status'], 'runner_required')
            self.assertEqual(held['next_action'], 'recover')
            self.assertNotIn('clarify_query', held['build_retry']['scope'])

    def test_one_connector_read_is_bound_to_the_published_query(self):
        from hashlib import sha256

        def read(request):
            self.assertTrue(request['read_only'] and request['published_only'])
            self.assertEqual(request['scope'], scope)
            self.assertEqual(request['route'], 'mcp')
            digest = sha256(json.dumps(request, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
            return dict(request_sha256=digest, published_only=True, complete=True, row_count=3, detail='private')

        scope = dict(organization='sample', account='analyst', model='inventory', topic='stock',
                     fields=['stock.count'], limit=5)
        for path in self.entries.values():
            entry = load(path)
            ready = self.windows_start(entry, ['omni-query'], ['mcp:omni-query'])
            connector = Mock()
            for invalid in (dict(scope, limit=0), dict(scope, limit=True), dict(scope, limit=1001),
                            dict(scope, branch='development'), dict(scope, sql=''), dict(scope, fields=[])):
                self.assertEqual(entry.connector_query_step(ready, connector, invalid)['status'], 'pending')
            connector.authorize_read.assert_not_called()
            connector.authorize_read.return_value = False
            self.assertEqual(entry.connector_query_step(ready, connector, scope)['status'], 'pending')
            connector.read_query.assert_not_called()
            connector.authorize_read.return_value = True
            connector.read_query.side_effect = read
            outcome = entry.connector_query_step(ready, connector, scope)
            self.assertEqual(outcome, dict(status='read_complete', authorizes_read=False,
                                           authorizes_write=False, row_count=3))
            connector.read_query.assert_called_once_with(connector.authorize_read.call_args.args[0])
            old = read(connector.read_query.call_args.args[0])
            connector.read_query.side_effect = [old, RuntimeError('private')]
            for _ in range(2):
                held = entry.connector_query_step(ready, connector, scope)
                self.assertEqual(held['status'], 'pending')
                self.assertNotIn('private', json.dumps(held))
            self.assertEqual(connector.read_query.call_count, 3)

    def test_clean_copy_keeps_the_interview_and_open_choices_in_both_entries(self):
        clean = shutil.copytree(self.folder, self.folder.parent / 'Clean')
        reference = shutil.copytree(self.folder, self.folder.parent / 'Release')
        entries = {role: load(path) for role, path in self.entries.items()}
        originals = {}
        for path in self.entries.values():
            guide = path.parents[1] / 'references/start-omni.md'
            originals[guide] = guide.read_bytes().replace(b'\n', b'\r\n')
            guide.write_bytes(originals[guide])
        for role, path in self.entries.items():
            # Simulate an already loaded host finding changed files during discovery.
            trusted = load(reference / path.relative_to(self.folder))
            current = load(clean / path.relative_to(self.folder))
            probe = entries[role]
            with patch.object(probe, '_drafts', side_effect=AssertionError), \
                    patch.object(probe, '_verifier', wraps=probe._verifier) as verifier:
                held = probe.start('net-new', **self.options, observed=['mcp:omni-read'])
                verifier.assert_called_once_with()
                with self.assertRaises(ValueError):
                    probe.build_checkpoint(held, dict(items=self.items))
            self.assertEqual(held['next_action'], 'recover')
            self.assertFalse(held['authorizes_read'] or held['authorizes_write'])
            self.assertNotIn('observed', json.dumps(held['build_retry']))
            packet = trusted.build_checkpoint(held, dict(items=self.items))
            opts = dict(self.options, workspace=clean, continue_build=packet)
            unverified = current.start('net-new', **opts, observed=['mcp:omni-read'])
            self.assertEqual(unverified['next_action'], 'recover')
            self.assertNotIn('build_context', unverified)
            self_check = current.start('net-new', **opts, observed=['mcp:omni-read'],
                                       reference_root=clean / START.CHECKOUTS['oaa'] / 'skills',
                                       companion_reference_root=clean / START.CHECKOUTS['dma'] / 'skills')
            self.assertEqual(self_check['next_action'], 'recover')
            opts.update(reference_root=reference / START.CHECKOUTS['oaa'] / 'skills',
                        companion_reference_root=reference / START.CHECKOUTS['dma'] / 'skills')
            pending = current.start('net-new', **opts)
            self.assertEqual(pending['next_action'], 'recover')
            self.assertEqual(pending['build_retry']['pins']['oaa']['digest'], pending['setup']['oaa']['identity_sha256'])
            opts['continue_build'] = trusted.build_checkpoint(pending, dict(items=self.items))
            self.assertNotIn(self.items[0]['value'], json.dumps(pending))
            ready = current.start('net-new', **opts, observed=['mcp:omni-read'])
            self.assertEqual(ready['next_action'], 'verify_build_access')
            self.assertEqual(ready['coordinator'], 'oaa')
            self.assertEqual(ready['build_context'], dict(items=self.items, pending=['omni-read']))
            self.assertFalse(ready['authorizes_read'] or ready['authorizes_write'] or ready['created_project'])
            self.assertFalse(ready['agents_dispatched'] or ready['paired_assessment'])
            self.assertNotIn('choices', ready)
            self.assertNotIn(self.items[0]['value'], json.dumps(current.diagnostic(ready)))
        for path, before in originals.items():
            self.assertEqual(before, path.read_bytes())
        self.assertEqual(set(p.name for p in clean.iterdir()), set(START.CHECKOUTS.values()))
        for pair in (clean, reference):
            guide = self.entries['oaa'].parents[1] / 'references/start-omni.md'
            FIXTURES.put(pair / guide.relative_to(self.folder), 'Changed')
        changed = current.start('net-new', **opts, observed=['mcp:omni-read'])
        self.assertEqual(changed['next_action'], 'recover')
        self.assertNotIn('build_context', changed)

    def test_managed_recovery_keeps_the_expected_release_even_when_local_bytes_differ(self):
        clean = shutil.copytree(self.folder, self.folder.parent / 'Clean')
        path = self.entries['dma']
        original = load(path)
        current = load(clean / path.relative_to(self.folder))
        setup = original.start('net-new', **self.options)['setup']
        pair = dict(schema='omni-pair.v1', packages={
            k: dict(revision='a' * 40, identity_sha256=setup[k]['identity_sha256']) for k in START.NAMES})
        manifest = FIXTURES.put(self.folder.parent / 'pair.json', json.dumps(pair))
        guide = self.entries['oaa'].parents[1] / 'references/start-omni.md'
        FIXTURES.put(guide, 'Locally edited text')
        for missing in (False, True):
            if missing:
                guide.rename(guide.with_suffix('.old'))
            held = original.start('net-new', **self.options, release_manifest=manifest)
            self.assertEqual(held['next_action'], 'recover')
            packet = current.build_checkpoint(held, dict(items=self.items))
            args = dict(self.options, workspace=clean, observed=['mcp:omni-read'], continue_build=packet)
            self.assertEqual(current.start('net-new', **args, release_manifest=manifest)['next_action'],
                             'verify_build_access')
            with self.assertRaises(ValueError):
                current.start('net-new', **args)
        copy = clean / guide.relative_to(self.folder)
        FIXTURES.put(copy, 'Another version')
        other = current.start('net-new', **dict(self.options, workspace=clean))['setup']
        pair['packages']['oaa']['identity_sha256'] = other['oaa']['identity_sha256']
        FIXTURES.put(manifest, json.dumps(pair))
        self.assertEqual(current.start('net-new', **args, release_manifest=manifest)['next_action'], 'recover')

    def test_package_handoff_detects_guide_changes_and_recovers_without_reasking(self):
        original = load(self.entries['oaa'])
        reference = shutil.copytree(self.folder, self.folder.parent / 'Reference')
        clean = shutil.copytree(self.folder, self.folder.parent / 'Clean')
        trusted = load(clean / self.entries['oaa'].relative_to(self.folder))
        args = dict(self.options, build_surfaces=['report'], observed=['mcp:omni-read'])
        check = original.start('net-new', **args)
        args['build_package_sha256'] = check['build_handoff']['package_sha256']
        for host in ('codex', 'cursor', 'claude_code'):
            for role, path in self.entries.items():
                with self.subTest(host=host, role=role):
                    result = load(path).start('net-new', **dict(args, host=host))
                    packet = result['build_handoff']
                    self.assertEqual((packet['next_action'], packet['surfaces']),
                                     ('verify_build_access', {'report': 'report_preparation'}))
                    self.assertTrue(packet['package_match'])
                    self.assertFalse(result['authorizes_read'] or result['authorizes_write'])
                    self.assertNotIn('draft_step', result)
        FIXTURES.put(self.entries['oaa'].parents[1] / 'references/start-omni.md', 'Updated guidance')
        held = original.start('net-new', **args)
        self.assertEqual(held['next_action'], 'recover')
        self.assertFalse(held['build_handoff']['package_match'])
        with self.assertRaises(ValueError):
            original.build_checkpoint(held, dict(items=self.items))
        packet = trusted.build_checkpoint(held, dict(items=self.items))
        args.update(workspace=clean, continue_build=packet,
                    reference_root=reference / START.CHECKOUTS['oaa'] / 'skills',
                    companion_reference_root=reference / START.CHECKOUTS['dma'] / 'skills')
        for changed in (dict(build_surfaces=['app']), dict(build_package_sha256=None)):
            with self.assertRaises(ValueError):
                trusted.start('net-new', **dict(args, **changed))
        ready = trusted.start('net-new', **args)
        self.assertEqual(ready['next_action'], 'verify_build_access')
        self.assertEqual(ready['build_context']['items'], self.items)
        self.assertNotIn(self.items[0]['value'], json.dumps(ready['build_handoff']))

    def test_new_build_offers_setup_and_resumes_only_the_selected_read(self):
        for role, path in self.entries.items():
            entry = load(path)
            args = dict(self.options, route='auto', focus='models' if role == 'dma' else 'artifacts')
            held = entry.start('net-new', **args)
            self.assertEqual(held['next_action'], 'recover')
            self.assertIn('Connect Omni MCP', held['choices'])
            self.assertTrue(any('Omni CLI' in c for c in held['choices']))
            packet = entry.build_checkpoint(held, dict(items=self.items))
            both = ['mcp:omni-read', 'cli:omni-read', 'runner:omni-read']
            choose = entry.start('net-new', **args, observed=both)
            self.assertEqual(choose['next_action'], 'recover')
            self.assertEqual(choose['choices'][:2], ['Use Omni MCP', 'Use Omni CLI'])
            ready = entry.start('net-new', **args, omni_route='cli', observed=both, continue_build=packet)
            self.assertEqual(ready['next_action'], 'verify_build_access')
            self.assertEqual(ready['setup']['task']['operations']['omni-read']['route'], 'cli')
            self.assertEqual(ready['build_context']['items'], self.items)
            self.assertFalse(ready['authorizes_read'] or ready['authorizes_write'])
            fixed = entry.start('net-new', **args, omni_route='mcp')
            saved = entry.build_checkpoint(fixed, dict(items=self.items))
            with self.assertRaises(ValueError):
                entry.start('net-new', **args, omni_route='cli', observed=both, continue_build=saved)

    def test_discovery_checks_actual_operation_and_preserves_chat_only_planning(self):
        for role, focus in [('dma', 'models'), ('oaa', 'artifacts')]:
            entry = load(self.entries[role])
            for host in ('codex', 'cursor', 'claude_code'):
                options = dict(self.options, focus=focus, host=host)
                planning = entry.start('net-new', **dict(options, need=[]))
                self.assertEqual(planning['next_action'], 'existing_workflow')
                hold = entry.start('net-new', **options, observed=['api:omni-read'])
                self.assertEqual(hold['next_action'], 'recover')
                self.assertEqual(hold['setup']['task']['first_hold']['step'], 'omni-read')
                self.assertFalse(hold['authorizes_read'])
                ok = entry.start('net-new', **options, observed=['mcp:omni-read'])
                self.assertEqual(ok['next_action'], 'verify_build_access')
                self.assertFalse(ok['authorizes_read'] or ok['setup']['task']['verified_access'])
                self.assertNotIn('interview', ok)
                mixed = entry.start('net-new', **dict(options, need=['omni-read', 'publish']),
                                    observed=['mcp:omni-read', 'mcp:publish', 'runner:publish'])
                self.assertEqual(mixed['next_action'], 'existing_workflow')
                self.assertFalse(mixed['authorizes_read'] or mixed['authorizes_write'])
                verifier = entry._verifier()
                check = verifier.check_task

                def windows_task(*args, **kwargs):
                    with patch.object(verifier, '_windows') as windows:
                        windows.return_value.no_links.side_effect = lambda path: path
                        return check(*args, **kwargs)

                with patch.object(entry, '_verifier', return_value=verifier), \
                        patch.object(verifier, 'check_task', side_effect=windows_task):
                    blocked = entry.start('net-new', **dict(options, need=['query']), observed=['mcp:query'])
                self.assertEqual(blocked['next_action'], 'recover')
                self.assertEqual(blocked['setup']['task']['operations']['query']['status'], 'runner_required')

    def test_retry_cannot_switch_scope_inherit_access_or_start_another_workflow(self):
        entry = load(self.entries['oaa'])
        held = entry.start('net-new', **self.options)
        packet = entry.build_checkpoint(held, dict(items=self.items))
        for change in [dict(host='cursor'), dict(route='api'), dict(focus='models'),
                       dict(need=['publish']), dict(need=['query']), dict(need=[]), dict(save_only=True)]:
            with self.assertRaises(ValueError):
                entry.start('net-new', **dict(self.options, **change), continue_build=packet)
        for intent in ('welcome', 'tour', 'resume', 'migration', 'refactor', 'repair'):
            with self.assertRaises(ValueError):
                entry.start(intent, continue_build=packet)
        for item in [dict(self.items[0], id='approval'), dict(self.items[1], value='refactor'),
                     dict(self.items[2], value='https://example.invalid')]:
            with self.assertRaises(ValueError):
                entry.build_checkpoint(held, dict(items=self.items[:1 if item['id'] == 'work_type' else 2] + [item]))
        with self.assertRaises(ValueError):
            entry.start('net-new', **self.options, continue_build=dict(packet, authorizes_read=True))

    def test_saved_interview_uses_current_answers_without_relocating_or_creating_work(self):
        draft = START._drafts()
        folder = self.folder.parent / 'Saved'
        view = draft.save(folder, dict(items=self.items))
        corrected = dict(self.items[2], value='Check inventory coverage', ref='turn-7')
        draft.resume(folder, dict(revision=view['revision'], items=[corrected]))
        before = (folder / 'decisions.md').read_bytes()
        entry = load(self.entries['dma'])
        held = entry.start('net-new', **self.options)
        packet = entry.build_checkpoint(held, draft.resume(folder))
        ready = entry.start('net-new', **self.options, continue_build=packet, observed=['mcp:omni-read'])
        self.assertIn(corrected, ready['build_context']['items'])
        self.assertNotIn(self.items[2]['value'], json.dumps(ready))
        self.assertEqual((folder / 'decisions.md').read_bytes(), before)
        planning = dict(self.options, need=[])
        wrong_parent = self.folder.parent / 'Elsewhere'
        wrong_parent.mkdir()
        interrupted = entry.start('net-new', **planning, work_parent=wrong_parent)
        context = entry.build_checkpoint(interrupted, draft.resume(folder))
        continued = entry.start('net-new', **planning, continue_build=context)
        self.assertEqual(continued['next_action'], 'continue_build')
        self.assertEqual(continued['build_context']['pending'], [])
        self.assertIn(corrected, continued['build_context']['items'])
        self.assertNotIn('choices', continued)
        self.assertFalse(continued['authorizes_read'] or continued['authorizes_write'])
        with patch.object(sys, 'platform', 'win32'), patch.object(START, '_verifier', return_value=FIXTURES.S), \
                patch.object(FIXTURES.S, '_api_helper') as guard:
            guard.return_value._safe_location.return_value = folder
            self.assertEqual(START.preflight_windows_checkout(folder)['next_action'], 'recover')

    def test_cli_continues_only_a_verified_private_build(self):
        entry = load(self.entries['oaa'])
        held = entry.start('net-new', **self.options)
        packet = entry.build_checkpoint(held, dict(items=self.items))
        args = [sys.executable, '-I', '-S', '-B', str(self.entries['oaa']), '--intent', 'net-new',
                '--focus', 'artifacts', '--host', 'claude_code', '--need', 'omni-read', '--route', 'mcp',
                '--observed', 'mcp:omni-read', '--continue-build-stdin']
        for extra in [[], ['--diagnostic'], ['--resume-stdin'], ['--connections-stdin']]:
            run = subprocess.run(args + extra, cwd=self.folder, capture_output=True, input=json.dumps(packet).encode())
            output = json.loads(run.stdout)
            self.assertEqual(run.returncode, 2 if extra else 0, run.stderr)
            if extra:
                self.assertNotIn(self.items[0]['value'], json.dumps(output))
            else:
                self.assertEqual(output['next_action'], 'verify_build_access')
                self.assertEqual(output['build_context']['items'], self.items)


if __name__ == '__main__':
    unittest.main()
