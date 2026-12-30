"""Paired, synthetic Start Omni interviews. No connectors, source reads or work dispatch."""
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location('start_fixture', Path(__file__).with_name('test_accelerator_start.py'))
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
setup = fixture.FIXTURES.S
confirmed = dict(method='accelerator', treatment='preserve')
scoped = dict(confirmed, selection='selected', scope_sha256='a' * 64, source_version='draft')
SHARED = (setup.AIBI_GUIDE, 'references/source-catalog.md', 'scripts/databricks_aibi_migration.py',
          'scripts/databricks_aibi_review.py', 'scripts/migration_chat_review.py',
          'scripts/databricks_aibi_reader.py', 'scripts/databricks_aibi_access.py',
          'scripts/databricks_aibi_cases.py', 'scripts/databricks_aibi_results.py',
          'scripts/databricks_aibi_visual.py', 'scripts/databricks_aibi_validation.py',
          'scripts/databricks_aibi_readback.py', 'scripts/databricks_aibi_build.py')


def ask(source='databricks_aibi', answers=None, **options):
    return setup.migration_interview(source, answers, (), (), 'auto', {}, guided=True, **options)[0]


class OfflineInterview(unittest.TestCase):
    setUp = fixture.StartTests.setUp

    def paired(self):
        for path in self.entries.values():
            for name in SHARED:
                fixture.FIXTURES.put(path.parents[1] / name, 'Synthetic first-party fixture')
        for role, names in [('dma', ['databricks_aibi_model.py', 'databricks_aibi_branch.py', 'source_adapters/databricks.py']),
                            ('oaa', ['databricks_aibi_source.py', 'databricks_aibi_proposal.py',
                                     'databricks_aibi_drift.py', 'databricks_aibi_exports.py',
                                     'databricks_aibi_candidate.py', 'databricks_aibi_authoring.py'])]:
            for name in names:
                fixture.FIXTURES.put(self.entries[role].parent / name, 'Synthetic definition')
        for file in ('databricks_aibi_capture.py', 'databricks_aibi_content.py'):
            fixture.FIXTURES.put(self.entries['oaa'].parents[2] / 'omni-artifact-translator/scripts' / file,
                                 'Synthetic definition')
        return [fixture.load(path) for path in self.entries.values()]

    def test_missing_reader_stops_the_assessment(self):
        entries = self.paired()
        for role, name in [('dma', 'databricks_aibi_model.py'), ('oaa', 'databricks_aibi_exports.py'),
                           ('dma', 'databricks_aibi_branch.py'), ('oaa', 'databricks_aibi_candidate.py'),
                           ('oaa', 'databricks_aibi_authoring.py')]:
            path = self.entries[role].parent / name
            original = path.read_bytes()
            path.unlink()
            for module in entries:
                entry = module.start('migration', workspace=self.folder, host='codex', source='Databricks AI/BI',
                                     route='offline', connections=scoped)
                self.assertEqual(entry['next_action'], 'recover')
                self.assertNotIn('interview', entry)
                self.assertFalse(entry.get('authorizes_read') or entry['authorizes_write'] or entry['agents_dispatched'])
            path.write_bytes(original)

    def test_explicit_inspection_is_lazy_and_separate_from_review(self):
        scope = dict(confirmed, schema='databricks-aibi-inspection.v1', source_platform='databricks_aibi',
                     mode='migration', coordinator='oaa', engagement_id='sample', instance='workspace-a',
                     dashboard_id='a' * 32, selection='selected', version='draft', confirmation_sha256='c' * 64)

        class Host:
            def inspect_databricks_aibi_access(self, request):
                raise AssertionError('premature inspection')

        actions = setup.migration_review_actions(scope, Host())
        self.assertEqual(set(actions), {'databricks_aibi_source_status', 'databricks_aibi_read_source'})
        self.assertEqual(setup.migration_review_actions(dict(scope, review_checkpoint={}), Host()), {})
        with patch.object(importlib.util, 'spec_from_file_location', side_effect=AssertionError('unrelated import')):
            for change in (dict(mode='refactor'), dict(mode='net-new'), dict(method='importer'),
                           dict(treatment='redesign'), dict(source_platform='databricks'),
                           dict(source_platform='tableau'), dict(schema='other')):
                self.assertEqual(setup.migration_review_actions(dict(scope, **change), Host()), {})

    def test_exact_bi_aliases_preserve_model_and_ambiguous_sources(self):
        sources = ask(None)
        self.assertTrue(sources['choices_on_request'])
        self.assertEqual(sources['choices']['databricks_aibi'], 'Databricks AI/BI')
        self.assertIn('databricks', sources['model_sources'])
        self.assertNotIn('databricks_aibi', sources['model_sources'])
        self.assertEqual(ask('Databricks')['source'], 'databricks')
        for alias in ('Databricks AI/BI', ' Databricks Lakeview ', 'databricks_ai_bi', 'Databricks-AI.BI'):
            self.assertEqual(setup.platform_id(alias), 'databricks_aibi')
            self.assertEqual(ask(alias)['step'], 'choose_method')
        for clue in ('Lakeview', 'AI/BI', 'Databricks dashboard', 'We use Databricks.', 'Databricks or Tableau'):
            self.assertEqual(ask(clue)['step'], 'clarify_source')
        self.assertEqual(ask('North Lakeview Studio')['source'], 'other')
        self.assertEqual(ask('Tableau')['source'], 'tableau')

    def test_offline_interview_requires_confirmation_and_pins_scope_and_version(self):
        with patch.object(setup, '_side', side_effect=AssertionError('account inspection')), \
                patch.object(setup, '_api_helper', side_effect=AssertionError('connection setup')):
            for answers, step in (({}, 'choose_method'), ({'treatment':'preserve'}, 'choose_method'),
                                  ({'method':'accelerator'}, 'choose_treatment'),
                                  ({'selection':'single'}, 'choose_report')):
                prompt = ask(answers=answers)
                self.assertEqual(prompt['step'], step)
                self.assertNotIn('pilot', prompt)
                self.assertNotIn('operations', prompt)
            prompt = ask(answers=confirmed)
            self.assertEqual(prompt['step'], 'scope')
            self.assertIn('Databricks AI/BI', prompt['message'])
            self.assertNotIn('Lightdash', prompt['message'])
            for selection in ('selected', 'batch'):
                capture = ask(answers=dict(confirmed, selection=selection, source_version='draft'))
                self.assertEqual(capture['step'], 'capture_inventory')
                self.assertNotIn('scope_sha256', capture['pilot'])
                self.assertEqual('register' in capture['message'], selection == 'batch')
            unversioned = dict(scoped)
            del unversioned['source_version']
            self.assertEqual(ask(answers=unversioned)['step'], 'choose_source_version')
            self.assertEqual(ask(answers=dict(scoped, source_version='published'))['step'],
                             'published_evidence_required')
            ready = ask(answers=scoped)
            self.assertEqual(ready['step'], 'offline_inventory')
            self.assertEqual(ready['pilot']['scope_sha256'], scoped['scope_sha256'])
            self.assertEqual(ready['pilot']['guide'], setup.AIBI_GUIDE)
            self.assertEqual(ready['pilot']['stages'], ['inventory', 'confirmed_scope', 'model_review', 'private_review'])
            self.assertTrue(ready['pilot']['offline_only'])
            self.assertFalse(ready['pilot']['target_write_authority'])
            self.assertNotIn('destination', ready['pilot'])
            self.assertFalse(ready['authorizes_read'] or ready['authorizes_write'] or ready['verified_access'])
            self.assertEqual(setup.migration_review_actions(dict(mode='migration', method='accelerator',
                                                                source_platform='databricks_aibi'), object()), {})

    def test_existing_workflows_stay_separate_and_live_requests_cannot_enter(self):
        for workflow in ('redesign', 'importer'):
            ordinary = ask(answers=dict(workflow=workflow))
            self.assertEqual(ordinary['step'], 'inspect_tools')
            self.assertNotIn('pilot', ordinary)
        self.assertNotIn('pilot', ask(intent='pre-migration-refactor'))
        for change in (dict(method='importer'), dict(treatment='redesign'), dict(workflow='importer'),
                       dict(selection='single'), dict(scope_sha256='invalid'), dict(source_version='latest'),
                       dict(omni={}), dict(source={}), dict(definition={})):
            with self.assertRaises(ValueError):
                ask(answers=dict(scoped, **change))
        for needs, route, overrides in ((('source-read',), 'auto', {}), ((), 'mcp', {}),
                                        ((), 'auto', {'omni-read':'cli'}), (('publish',), 'offline', {})):
            with self.assertRaises(ValueError):
                setup.migration_interview('databricks_aibi', scoped, needs, (), route, overrides, guided=True)
        lightdash = setup.migration_interview('Lightdash', {'selection':'batch'}, (), (), 'offline', {},
                                             guided=True)[0]
        self.assertEqual(lightdash['message'],
                         'Which Lightdash project, space or reports should I include in the read-only inventory?')

    def test_paired_hosts_have_one_next_step_without_changing_other_work(self):
        entries = self.paired()
        for host in ('claude_code', 'codex', 'cursor'):
            for role, module in zip(self.entries, entries):
                entry = module.start('migration', workspace=self.folder, host=host, source='Databricks Lakeview',
                                     route='offline', connections=scoped)
                self.assertEqual(entry['coordinator'], role)
                self.assertEqual(entry['joint_assessment']['coordinator'], role)
                self.assertFalse(entry['joint_assessment']['authorizes_read'])
                self.assertTrue(all(Path(guide).name == 'databricks-aibi-migration.md'
                                    for guide in entry['joint_assessment']['instructions'].values()))
                peer = 'dma' if role == 'oaa' else 'oaa'
                continued = module.start('migration', workspace=self.folder, host=host, source='databricks_aibi',
                                         route='offline', connections=dict(scoped, coordinator=peer))
                self.assertEqual(continued['coordinator'], peer)
                self.assertEqual(continued['message'], entry['message'])
                self.assertEqual(entry['interview'], ask(answers=scoped))
                self.assertEqual(entry['message'], entry['interview']['message'])
                self.assertEqual(entry['setup']['task']['operations'], {})
                self.assertFalse(entry['authorizes_read'] or entry['authorizes_write'])
                self.assertFalse(entry['created_project'] or entry['agents_dispatched'])
        for module in entries:
            for intent in ('tour', 'unsure', 'resume', 'repair', 'refactor', 'net-new'):
                entry = module.start(intent, workspace=self.folder, host='codex', source='Databricks AI/BI')
                self.assertNotIn('interview', entry)
                self.assertNotIn('Databricks', entry.get('message', ''))
            saved = module.start('migration', workspace=self.folder, host='codex', source='Databricks AI/BI',
                                 save_only=True)
            self.assertEqual(saved['next_action'], 'save_interview')
            self.assertNotIn('interview', saved)

    def test_incomplete_or_mixed_offline_guides_hold_only_this_assessment(self):
        entries = self.paired()
        for name in SHARED:
            path = self.entries['dma'].parents[1] / name
            original = path.read_bytes()
            for replacement in (None, b'Different revision'):
                if replacement is None:
                    path.unlink()
                else:
                    path.write_bytes(replacement)
                for module in entries:
                    result = module.start('migration', workspace=self.folder, host='codex', connections=scoped,
                                          source='databricks_aibi')
                    self.assertEqual(result['next_action'], 'recover')
                    self.assertNotIn('interview', result)
                    self.assertFalse(result['created_project'] or result['agents_dispatched'])
                    ordinary = module.start('migration', workspace=self.folder, host='codex', source='Tableau')
                    self.assertEqual(ordinary['interview']['source'], 'tableau')
            path.write_bytes(original)
        (self.entries['dma'].parents[1] / 'SKILL.md').unlink()
        result = entries[0].start('migration', workspace=self.folder, host='codex', connections=scoped,
                                  source='databricks_aibi')
        self.assertEqual(result['next_action'], 'recover')
        self.assertNotIn('interview', result)

    def test_legacy_other_and_model_drafts_need_explicit_remapping(self):
        draft = fixture.load(fixture.SCRIPTS / 'interview_draft.py')
        def answer(key, value, ref='turn-1'):
            return dict(id=key, value=value, ref=ref, status='confirmed')
        for saved in ('Databricks Lakeview', 'Databricks', 'Lakeview'):
            folder = self.folder / saved
            view = draft.save(folder, dict(items=[
                answer('brief', 'Review monthly counts'), answer('work_type', 'migration'),
                answer('source_platform', saved), answer('tracker', 'Keep prior tracker'),
                answer('scope', 'Monthly counts'), answer('treatment', 'preserve')]))
            before = (folder / 'decisions.md').read_bytes()
            self.assertEqual(view, draft.resume(folder))
            with self.assertRaises(ValueError):
                with draft.transfer(folder, view['revision'], self.folder / 'New project', 'oaa',
                                    dict(work_type='migration', treatment='preserve', source_platform='databricks_aibi')):
                    self.fail('unconfirmed remap')
            self.assertEqual(before, (folder / 'decisions.md').read_bytes())
            corrected = draft.resume(folder, dict(revision=view['revision'], items=[
                answer('source_platform', 'databricks_aibi', 'turn-2'),
                answer('source_description', 'Reviewed draft version', 'turn-2')]))
            self.assertEqual(corrected, draft.resume(folder))
            self.assertIn('Monthly counts', json.dumps(corrected))
            self.assertNotIn('Keep prior tracker', json.dumps(corrected))
            self.assertIn('Reviewed draft version', (folder / 'decisions.md').read_text(encoding='utf-8'))
            self.assertFalse(corrected['agents_dispatched'] or corrected['authorizes_write'])


if __name__ == '__main__':
    unittest.main()
