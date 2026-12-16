"""In-memory case for the OAA workbook pilot to DMA branch handoff."""
from copy import deepcopy
import json
from pathlib import Path
import sys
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


if __name__ == '__main__':
    unittest.main()
