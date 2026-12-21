"""Synthetic OAA workbook pilot to DMA branch handoff and private CLI file checks."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here), str(here.parent / 'skills/data-model-accelerator/scripts')]
import test_looker_promotion as fields
import test_omni_migration_wave as waves
import looker_workbook_plan as planner
from omni_migration_wave import digest, execute


def seal(report):
    return dict(report, audit_sha256=digest({k: v for k, v in report.items() if k != 'audit_sha256'}))


def case():
    baseline = fields.main()
    baseline['authored'] = dict(baseline['resolved'])
    target = {k: baseline[k] for k in ('instance_url', 'model_id')}
    audit = {'schema_version': planner.VERSION, 'mode': 'migration', 'platform': 'looker', 'surface': 'dashboard',
             'project_id': 'test', 'target': target, 'shared_revision': baseline['revision'],
             'baseline_sha256': digest(baseline), 'pilot_only': True, 'authorization_granted': False,
             'status': 'complete', 'gaps': [], 'expected_documents': 1}
    row = fields.request()
    doc = {'source': {'platform': 'looker', 'origin': 'https://looker.example', 'dashboard_id': '1'},
           'source_revision': 'r1', 'capture_sha256': digest('source'), 'document_sha256': digest('state'),
           'target': {'origin': target['instance_url'], 'document_id': 'second', 'owner_id': 'owner',
                      'folder_id': 'team', 'revision': 'r2'},
           'workbook_model_id': 'wb', 'workbook_revision': 'r2', 'workbook_sha256': digest('layer'),
           'baseline_sha256': digest(baseline), 'access_sha256': row['context']['access_sha256'],
           'drafts': [], 'ownership_review': {'protected': {}, 'deleted': []}, 'audience': 'viewer',
           'helpers': {}, 'controls_sha256': digest('controls'), 'topics': ['sales']}
    scope = doc['scope_sha256'] = digest({k: doc[k] for k in planner.PINS})
    query = {'fields': ['orders.total']}
    doc['tiles'] = {'tile': {'status': 'verified', 'query': query, 'scope_sha256': scope,
                             'query_sha256': digest(query), 'evidence_sha256': digest('e')}}
    doc['edits'] = [dict(row, tier='should_promote', reason='business_logic', destination='model_review',
                         path='orders.view', field='orders.total', controls=['filter'], tiles=['tile'],
                         id=digest([scope, 'orders.view', 'measures', 'orders.total', None]), depends_on=[])]
    audit['documents'] = [doc]
    return seal(audit), baseline


class Pilot(unittest.TestCase):
    def setUp(self):
        self.audit, self.base = case()
        self.doc = self.audit['documents'][0]

    def branch(self):
        return planner.prepare_branch(seal(self.audit), self.base, 'dev', 'current', waves.example()['portfolio'])

    def test_inspection_warning_and_unknown_cannot_be_clean(self):
        record = self.doc['access_inspection'] = dict(status='unavailable', warnings_sha256=None,
            scope_sha256=self.doc['scope_sha256'], counts=dict.fromkeys(
                ['TOPIC_CHANGES','FORBIDDEN_OPERATOR','UNPARSEABLE_CAST','OTHER'], 0))
        def holds():
            return planner.plan(seal(self.audit), self.base)['assets']['second']['holds']
        self.assertIn('verify_workbook_access', holds())
        record.update(status='clean', warnings_sha256=digest([]))
        self.assertEqual(holds(), [])
        record['counts']['OTHER'] = 1
        with self.assertRaisesRegex(ValueError, 'unproven_clean'):
            holds()
        record.update(status='warnings', warnings_sha256=digest(['other']))
        self.assertIn('review_workbook_warnings', holds())
        record.update(scope_sha256=digest('another'))
        with self.assertRaisesRegex(ValueError, 'inspection_scope'):
            holds()

    def test_external_generator_pinned_owner_and_source_contract(self):
        row = fields.request()
        del row['asset']
        row.update(source=self.doc['source'],source_revision='s1',field_id='sales.total',
                   consumers=['tile'],visibility='hidden',evidence_sha256=digest('field'))
        payload = dict(mode='migration',platform='looker',surface='dashboard',schema_version='looker-generator-fields.v1',
                       target=self.audit['target'],baseline_sha256=digest(self.base), fields=[row],
                       producer=dict(owner='generator-owner',generator_id='external',version='1',
                                     evidence_sha256=digest('origin')))
        pin = digest(payload)
        def inspect():
            return planner.plan_generator_fields(self.base,payload,verify=lambda producer,p:p==pin)
        result = inspect()
        self.assertEqual(result['next_step'],'approved_branch_wave')
        self.assertEqual(result['workbook_changes'],{})
        self.assertFalse(result['authorization_granted'])
        self.assertTrue(json.loads(result['model']['changes']['orders.view'])['measures']['total']['hidden'])
        self.assertEqual(result['lineage']['r1']['consumers'],['tile'])
        row['definition']['sql']='amount + 1'
        with self.assertRaisesRegex(ValueError,'authentication'):
            inspect()
        payload['platform']='sigma'
        with self.assertRaisesRegex(ValueError,'generator_scope'):
            inspect()

    def test_only_audited_looker_dashboard_migrations(self):
        for key, value in (('platform', 'sigma'), ('mode', 'refactor'), ('mode', 'net-new'), ('surface', 'app'),
                           ('surface', 'workbook'), ('authorization_granted', True)):
            with self.assertRaises(ValueError):
                planner.plan(seal({**self.audit, key: value}), self.base)
        for change in ({'revision': 9}, {'model_id': 'other'}, {'branch_id': 'dev'}):
            with self.assertRaises(ValueError):
                planner.plan(self.audit, {**self.base, **change})
        self.doc['access_sha256'] = digest('altered')
        with self.assertRaises(ValueError):
            planner.plan(seal(self.audit), self.base)

    def test_only_branch_and_no_approval(self):
        original = deepcopy(self.audit)
        result = planner.plan(self.audit, self.base)
        self.assertEqual(original, self.audit)
        task = result['assets']['second']['steps'][0]
        self.assertEqual(task['mapping']['action'], 'promote')
        self.assertEqual(task['controls'], ['filter'])
        self.assertFalse(result['production_ready'])
        self.assertFalse(self.branch()['assessment']['authorization_granted'])
        for target in ['main', 'published', None]:
            with self.assertRaises(ValueError):
                planner.prepare_branch(self.audit, self.base, target, 'current', waves.example()['portfolio'])
        self.audit.update(status='incomplete', gaps=[{'reason': 'missing_document'}])
        with self.assertRaises(ValueError):
            self.branch()

    def test_audience_holds_allow_review_but_prevent_branch_preparation(self):
        for audience, conflict, hold in (('viewer', True, 'reconcile_audience'),
                                         ('unknown', False, 'confirm_audience')):
            with self.subTest(audience=audience):
                self.doc.update(audience=audience, audience_conflict=conflict)
                review = planner.plan(seal(self.audit), self.base)
                self.assertIn(hold, review['assets']['second']['holds'])
                self.assertTrue(review['model']['changes'])
                with self.assertRaisesRegex(ValueError, 'audience_or_scope_unresolved'):
                    self.branch()
        for audience, conflict in (('querier', True), ('unknown', True), ('viewer', 1)):
            self.doc.update(audience=audience, audience_conflict=conflict)
            with self.assertRaisesRegex(ValueError, 'audience_conflict_requires_viewer'):
                planner.plan(seal(self.audit), self.base)
        self.doc.update(audience='viewer', audience_conflict=False)
        self.audit['questions'] = [{'group': 'team', 'documents': ['second'], 'question': 'Confirm access?'}]
        with self.assertRaisesRegex(ValueError, 'audience_or_scope_unresolved'):
            self.branch()

    def test_invalid_coverage_cannot_become_a_complete_inventory(self):
        for count in (True, 0, 2):
            with self.assertRaises(ValueError):
                planner.plan(seal(dict(self.audit, expected_documents=count)), self.base)

    def test_missing_scope_for_one_field_prevents_partial_branch(self):
        edit = deepcopy(self.doc['edits'][0])
        edit.update(name='tax', field='orders.tax')
        edit['id'] = digest([self.doc['scope_sha256'], 'orders.view', 'measures', 'orders.tax', None])
        edit['context']['access_sha256'] = digest('old scope')
        self.doc['edits'].append(edit)
        review = planner.plan(seal(self.audit), self.base)
        self.assertTrue(review['model']['changes'])
        self.assertIn('verify_field_scope:' + edit['id'], review['assets']['second']['holds'])
        with self.assertRaisesRegex(ValueError, 'audience_or_scope_unresolved'):
            self.branch()

    def test_model_first_requires_qualified_current_readback_and_authentication(self):
        build = self.branch()['proposal']
        def check(main, **kw):
            result = planner.assess_dependencies(self.audit, self.base, main, **kw)
            self.assertFalse(result['authorization_granted'] or result['production_ready'])
            return result['assets']['second']['model_prerequisites_met']
        self.assertFalse(check(self.base, verify=lambda x: True))
        for mode in ('simulation', 'qualified_host'):
            # Synthetic host for both receipt shapes. This never contacts a tenant.
            host = waves.Host(build)
            host.mode = mode
            self.assertEqual(execute(build, host)['status'], 'branch_verified')
            receipt = execute(dict(build, action='merge'), host, sleep=lambda _: None)
            self.assertEqual(receipt['status'], 'merged_verified')
            kw = dict(build=build, merge_receipt=receipt, verify=lambda b: b['document_id'] == 'second')
            if mode == 'simulation':
                with self.assertRaises(ValueError):
                    check(host.main, **kw)
                continue
            self.assertTrue(check(host.main, **kw))
            self.assertFalse(check(host.main, **dict(kw, verify=None)))
            with self.assertRaises(ValueError):
                check(dict(host.main, revision=99), **kw)
            with self.assertRaises(ValueError):
                check(host.main, **dict(kw, merge_receipt=dict(receipt, regression=None)))
            with self.assertRaises(ValueError):
                check(host.main, **dict(kw, build=dict(build, action='maintenance')))

    def test_no_empty_wave_for_reuse_or_display_only(self):
        self.doc['edits'] = []
        for audience in ('querier', 'viewer', 'unknown'):
            self.doc['audience'] = audience
            result = planner.assess_dependencies(seal(self.audit), self.base, self.base, verify=lambda x: True)
            self.assertEqual(result['assets']['second']['model_prerequisites_met'], audience != 'unknown')
        with self.assertRaises(ValueError):
            self.branch()

    def test_unresolved_and_analyst_changes_remain_held(self):
        self.doc['ownership_review']['protected']['tile'] = 'external'
        self.doc['edits'][0]['context']['access_sha256'] = digest('old-access')
        self.doc['drafts'] = [{'draft_id': 'open', 'branch_id': 'branch'}]
        review = planner.plan(seal(self.audit), self.base)
        self.assertFalse(review['model']['changes'])
        reasons = {s.split(':')[0] for s in review['assets']['second']['holds']}
        self.assertTrue({'verify_field_scope', 'resolve_drafts', 'analyst_review'} <= reasons)

    def test_lifted_helper_requires_new_result_evidence(self):
        path = 'lk_merge_helper.query.view'
        scope = self.doc['scope_sha256']
        query = {'base_view': 'orders', 'fields': {'orders.amount': 'amount'}, 'limit': 500}
        self.doc['edits'] = [dict(path=path, reason='helper_query', tier='must_promote',
                                  destination='model_review', tiles=['tile'], controls=[], depends_on=[],
                                  definition={'query': query, 'dimensions': {'amount': {}}},
                                  id=digest([scope, path, None, None, None]))]
        self.doc['helpers'][path] = dict(scope_sha256=scope, query_sha256=digest(query),
                                         query=dict(query, limit=110000), minimum_limit=110000, population=100000,
                                         evidence_sha256=digest('e'), status='proposed')
        result = planner.plan(seal(self.audit), self.base)
        self.assertTrue(result['assets']['second']['holds'])
        proposed = json.loads(self.branch()['proposal']['changes'][path])
        self.assertEqual(proposed['query']['limit'], 110000)
        self.assertTrue(proposed['hidden'] and proposed['dimensions']['amount']['hidden'])
        self.doc['helpers'][path]['query']['fields'] = {'orders.other': 'amount'}
        self.assertFalse(planner.plan(seal(self.audit), self.base)['model']['changes'])


class PilotFiles(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve() / 'private pilot'
        self.root.mkdir()
        self.audit, self.base = case()
        self.audit_path = self.root / 'audit.json'
        self.baseline_path = self.root / 'baseline.json'
        self.review = self.root / 'review.json'
        self.write_audit()
        self.baseline_path.write_bytes(json.dumps(self.base).encode())

    def write_audit(self):
        self.audit_path.write_bytes(json.dumps(seal(self.audit), ensure_ascii=False).encode())

    def cli(self, *, audit=None, baseline=None, output=None, error=None):
        command = [sys.executable, '-I', '-S', '-B', planner.__file__,
                   '--audit', str(audit or self.audit_path), '--baseline', str(baseline or self.baseline_path)]
        if output:
            command.extend(['--output', str(output)])
        result = subprocess.run(command, cwd=self.root, capture_output=True, text=True, timeout=30)
        if error:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)
            self.assertNotIn('orders.amount', result.stderr)
            self.assertFalse(result.stdout)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('orders.amount', result.stdout)
        summary = json.loads(result.stdout)
        self.assertFalse(summary['authorization_granted'] or summary['production_ready'])
        return summary

    def test_partial_review_reports_missing_documents_even_without_asset_holds(self):
        self.audit.update(status='incomplete', expected_documents=2,
                          gaps=[{'document_id': 'other', 'reason': 'missing_document'}])
        self.write_audit()
        summary = self.cli(output=self.review)
        self.assertEqual(summary['status'], 'incomplete')
        self.assertEqual((summary['expected_documents'], summary['inspected_documents']), (2, 1))
        self.assertEqual(summary['assets']['second']['holds'], [])
        self.assertEqual(summary['holds'], 1)
        self.assertEqual(summary['gaps'], 1)
        self.assertEqual(summary['coverage_gaps'], self.audit['gaps'])
        raw = self.review.read_bytes()
        self.assertEqual(json.loads(raw), planner.plan(seal(self.audit), self.base))
        self.cli(output=self.review, error='--output already exists')
        self.assertEqual(self.review.read_bytes(), raw)
        self.audit['documents'] = []
        self.audit['gaps'].append({'document_id': 'second', 'reason': 'missing_document'})
        self.write_audit()
        missing = self.cli()
        self.assertEqual(missing['status'], 'incomplete')
        self.assertEqual((missing['expected_documents'], missing['inspected_documents']), (2, 0))
        self.assertEqual((missing['gaps'], missing['holds']), (2, 2))
        self.assertFalse(missing['assets'])

    def test_questions_visible_in_summary_and_safe_relative_inputs(self):
        self.audit['documents'][0]['audience'] = 'unknown'
        self.audit['questions'] = [{'group': 'team', 'documents': ['second'], 'question': 'Confirm access?'}]
        self.write_audit()
        summary = self.cli(audit='audit.json', baseline='baseline.json', output='review.json')
        self.assertEqual(summary['questions'], self.audit['questions'])
        self.assertIn('confirm_audience', summary['assets']['second']['holds'])
        self.assertEqual(summary['holds'], 1)
        self.assertEqual(summary['status'], 'complete')
        self.assertTrue(self.review.is_file())

    def test_input_limit_counts_bom_and_all_file_bytes(self):
        raw = b'\xef\xbb\xbf' + self.audit_path.read_bytes()
        self.audit_path.write_bytes(raw.ljust(planner.PILOT_BYTES))
        self.assertEqual(self.cli()['status'], 'complete')
        self.audit_path.write_bytes(raw.ljust(planner.PILOT_BYTES + 1))
        self.cli(output=self.review, error='--audit exceeds the 8 MiB')
        self.write_audit()
        self.baseline_path.write_bytes(b' ' * (planner.PILOT_BYTES + 1))
        self.cli(output=self.review, error='--baseline exceeds the 8 MiB')
        self.assertFalse(self.review.exists())

    def test_output_limit_includes_ascii_escapes_and_final_newline(self):
        display = self.audit['documents'][0]['edits'][0]['display'] = {'label': ''}
        review = planner.plan(seal(self.audit), self.base)
        remaining = planner.PILOT_BYTES - 1 - len(planner.wave.encoded(review))
        display['label'] = 'é' * (remaining // 6) + 'a' * (remaining % 6)
        self.write_audit()
        self.cli(output=self.review)
        self.assertEqual(self.review.stat().st_size, planner.PILOT_BYTES)
        self.assertTrue(self.review.read_bytes().endswith(b'\n'))
        for suffix in ('a', 'é'):
            display['label'] += suffix
            self.write_audit()
            output = self.root / 'overflow.json'
            self.cli(output=output, error='--output exceeds the 8 MiB')
            self.assertFalse(output.exists())

    def test_paths_reject_traversal_links_and_output_reuse(self):
        self.cli(audit=Path('..') / self.root.name / 'audit.json', error='parent traversal')
        self.cli(output=Path('..') / 'review.json', error='parent traversal')
        raw = self.audit_path.read_bytes()
        self.cli(output=self.audit_path, error='--output already exists')
        self.assertEqual(self.audit_path.read_bytes(), raw)
        if os.name == 'nt':
            self.cli(output='C:review.json', error='without parent traversal')
        else:
            link = self.root / 'alias'
            link.symlink_to(self.root, target_is_directory=True)
            self.cli(audit=link / 'audit.json', error='without parent traversal')
            self.cli(output=link / 'review.json', error='without parent traversal')
        self.assertFalse(self.review.exists())
        self.assertFalse((self.root.parent / 'review.json').exists())


if __name__ == '__main__':
    unittest.main()
