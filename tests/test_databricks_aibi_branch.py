"""Private, synthetic branch rehearsal. No account, network or live write adapter."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import time
import unittest


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


TESTS = Path(__file__).resolve().parent
branch = load(TESTS.parent / 'skills/data-model-accelerator/scripts/databricks_aibi_branch.py')
setup = load(TESTS.parent / 'skills/data-model-accelerator/scripts/accelerator_setup.py')
fixture = load(TESTS / 'test_databricks_aibi_model.py')
pilot, digest = branch.pilot, branch.digest


def assessment(*, reuse=False, unused=False, mapped=False, missing_access=False):
    case = fixture.DatabricksAIBIModel()
    case.setUp()
    if not unused:
        for p in case.asset['placements'][:2]:
            p['queries'][0]['query']['fields'].append(dict(name='region', expression='region'))
    case.asset.update(source_sha256=digest('source'), normalized_sha256=digest('normalized'),
                      title='Activity', version='draft')
    case.inventory.update(source_sha256=digest('source'), normalized_sha256=digest('normalized'),
                          access='approved_export', scope='approved', captured_at='2026-04-01T00:00:00Z')
    case.repin()
    context = dict(mode='migration', method='accelerator', treatment='preserve', selection='selected',
                   source_platform='databricks_aibi', coordinator='dma', source_version='draft',
                   engagement_id='activity', instance='synthetic', model_id='m', destination='app',
                   scope_sha256=digest(case.inventory))
    inventory = dict(coverage='complete', owner_id='owner', rollback_sha256=digest('recovery'),
                     tables={'t1': dict(view_id='orders', fields=['amount'], consumers=['downstream'],
                                        mapped_columns=['region'] if mapped else [])})
    case.target.update(account_id='demo', origin='https://analytics.example', branch_inventory=inventory)
    receipt = pilot.confirm_one(context, case.inventory, 'board', 'reviewed')
    inputs = context, case.inventory, case.semantic, case.target, receipt
    case.wave = lambda: pilot.wave(*inputs)
    case.equivalent()
    if not reuse:
        case.target['definitions'] = [r for r in case.target['definitions'] if r['kind'] != 'dimension']
    if missing_access:
        del case.target['access'][0]['checks']['denied']
    wave = digest(case.wave())
    report = pilot.review(wave, *inputs)
    return dict(inputs=inputs, report=report, wave_sha256=wave, report_sha256=digest(report))


def answer(request, **data):
    return dict(binding_sha256=digest(request), **data)


class Host:
    def __init__(self, **options):
        self.current = assessment(**options)
        self.mode = 'rehearsal'
        self.fault = None
        self.calls = []
        self.intent = self.branch = None

    def actions(self):
        context = dict(self.current['inputs'][0], wave_sha256=self.current['wave_sha256'],
                       report_sha256=self.current['report_sha256'])
        return setup.migration_review_actions(context, self)

    def run(self, action='prepare_branch'):
        return self.actions()['databricks_aibi_' + action]()

    def read_databricks_aibi_branch(self, request):
        return answer(request, current=deepcopy(self.current), mode=self.mode)

    def verify_databricks_aibi_pilot(self, request):
        scope = {k: v for k, v in request.items() if k != 'nonce'}

        def result(difference):
            return dict(mode=self.mode, read_only=True, restored=True, checked=4, queries=8,
                        issues=int(difference), outcome='failed' if difference else 'matched',
                        scope_sha256=digest(scope), run_sha256=digest(['run', difference]),
                        evidence_sha256=digest(['evidence', difference]))

        difference = result(self.fault != 'pilot')
        proof = dict(revisions_sha256=digest('revisions'), captures=[digest(i) for i in range(8)],
                     differences=['row_difference'])
        difference['evidence_sha256'] = digest([proof['revisions_sha256'], proof['captures'], proof['differences']])
        control = digest([digest(scope), digest(difference), proof])
        return answer(request, scope_sha256=digest(scope), cases=4, current=True, revoked=False,
                      verification_sha256=digest('verification'), negative_control_sha256=control, negative_control=proof,
                      expires_at=int(time.time()) + 300, match=result(False), difference=difference)

    def authorize_databricks_aibi_branch(self, request):
        self.calls.append('authorize')
        self.plan = request['plan']
        scope = {k: v for k, v in request.items() if k != 'nonce'}
        return answer(request, approved=self.fault != 'denied', revoked=self.fault == 'revoked',
                      expires_at=int(time.time()) + (-1 if self.fault == 'expired' else 300),
                      scope_sha256=digest(scope), approval_sha256=digest('approval'),
                      phase4_sha256=request['phase4_sha256'], actor='lead',
                      decision_sha256=digest('approval' if self.fault == 'reuse' else 'decision'))

    def read_databricks_aibi_branch_state(self, request):
        self.calls.append('read')
        main = self.plan['main']
        if (self.fault == 'main' or (self.branch and self.fault == 'drift')
                or (self.intent and self.fault == 'after_reservation')):
            main = dict(main, revision='r2')
        if self.fault == 'occupied':
            self.branch = dict(name='existing')
        state = 'created' if self.branch else 'reserved' if self.intent else 'absent'
        return answer(request, main=main, state=state, intent_sha256=self.intent, branch=self.branch)

    def reserve_databricks_aibi_branch(self, request):
        self.calls.append('reserve')
        self.intent = request['request_sha256']
        if self.fault == 'reservation':
            raise TimeoutError()
        return answer(request, state='reserved', intent_sha256=self.intent)

    def rehearse_databricks_aibi_branch_once(self, request):
        self.calls.append('simulate')
        if self.fault == 'uncertain':
            raise TimeoutError()
        self.branch = dict(name=request['branch'], private=True, main=request['main'], revision='private-1',
                           additions=request['additions'], rollback_sha256=request['rollback_sha256'])
        if self.fault == 'lost':
            raise TimeoutError()
        if self.fault == 'edited':
            self.branch['additions'][0]['hidden'] = False
        return answer(request, state='created')

    def check_databricks_aibi_branch(self, request):
        self.calls.append('check')
        checks = []
        for group in request['consumers']:
            for cid in group['ids']:
                roles = {}
                for key, subject in request['controls'][group['source_id']].items():
                    count = {'allowed': 3, 'restricted': 1}.get(key, 0)
                    if self.fault == 'denial' and key == 'missing_attribute':
                        count = 1
                    if self.fault == 'restriction' and key == 'restricted':
                        count = 3
                    roles[key] = dict(subject=subject, source_rows=count, branch_rows=count,
                                      source_sha256=digest([key, cid]), branch_sha256=digest([key, cid]),
                                      source_policy_sha256=digest(key), branch_policy_sha256=digest(key))
                if self.fault in ('aggregate', 'no_population', 'different_population', 'same_population'):
                    for role in ('allowed', 'restricted'):
                        population = sorted([digest('west'), digest('east')])
                        if role == 'restricted' and self.fault != 'same_population':
                            population = population[:1]
                        roles[role].update(source_rows=1, branch_rows=1)
                        if self.fault != 'no_population':
                            roles[role].update(source_population=population, branch_population=population)
                    if self.fault == 'different_population':
                        roles['restricted']['branch_population'] = [digest('north')]
                checks.append(dict(source_id=group['source_id'], consumer_sha256=cid, roles=roles))
        if self.fault == 'coverage':
            checks.pop()
        if self.fault == 'policy':
            checks[0]['roles']['restricted']['branch_policy_sha256'] = digest('changed')
        scope = {k: v for k, v in request.items() if k != 'nonce'}
        return answer(request, request_sha256=digest(scope), errors=[], warnings=['warning'] if
                      self.fault == 'warning' else [], checks=checks)


class BranchTests(unittest.TestCase):
    def test_existing_model_and_readiness_only(self):
        host = Host(reuse=True)
        self.assertEqual(host.run()['status'], 'reuse_model')
        self.assertEqual(host.calls, [])
        host = Host()
        status = host.run('branch_status')
        self.assertEqual((status['status'], status['additions'], status['consumers']), ('branch_available', 1, 3))
        self.assertEqual(host.calls, [])
        self.assertEqual(host.run('resume_branch')['status'], 'branch_absent')
        self.assertNotIn('reserve', host.calls)

    def test_other_routes_and_main_operations_are_unavailable(self):
        host = Host()
        context = host.current['inputs'][0]
        self.assertEqual(set(host.actions()), {'databricks_aibi_branch_status', 'databricks_aibi_prepare_branch',
                                               'databricks_aibi_resume_branch'})
        for key, value in (('mode', 'refactor'), ('source_platform', 'other'), ('method', 'importer')):
            saved = context[key]
            context[key] = value
            self.assertFalse(host.actions())
            context[key] = saved
        with self.assertRaises(TypeError):
            host.actions()['databricks_aibi_branch_status']('prepare_branch')

    def test_missing_evidence_and_changed_return_hold(self):
        for key in ('unused', 'mapped', 'missing_access'):
            host = Host(**{key: True})
            self.assertEqual(host.run()['status'], 'model_review_required')
            self.assertEqual(host.calls, [])
        host = Host()
        host.current['report']['blockers'].clear()
        host.current['report_sha256'] = digest(host.current['report'])
        self.assertEqual(host.run()['status'], 'model_review_required')
        self.assertEqual(host.calls, [])

    def test_approval_and_qualification_are_distinct(self):
        for fault in ('denied', 'expired', 'revoked', 'reuse', 'occupied', 'main', 'pilot'):
            host = Host()
            host.fault = fault
            self.assertIn(host.run()['status'], ('qualification_required', 'branch_changed'))
            self.assertNotIn('reserve', host.calls)
        host = Host()
        host.mode = 'connected'
        self.assertEqual(host.run()['status'], 'qualification_required')
        self.assertEqual(host.calls, ['authorize'])

    def test_lost_acknowledgement_and_repeat_never_submit_twice(self):
        for fault in (None, 'lost'):
            host = Host()
            host.fault = fault
            for action in ('prepare_branch', 'resume_branch', 'prepare_branch'):
                result = host.run(action)
                self.assertEqual(result['status'], 'branch_rehearsed')
                self.assertFalse(result['target_write_authority'] or result['migration_accepted'])
            self.assertEqual(host.calls.count('reserve'), 1)
            self.assertEqual(host.calls.count('simulate'), 1)

    def test_outstanding_reservation_cannot_repeat(self):
        for fault in ('reservation', 'uncertain'):
            host = Host()
            host.fault = fault
            for action in ('prepare_branch', 'resume_branch', 'prepare_branch'):
                self.assertEqual(host.run(action)['status'], 'branch_pending')
            self.assertEqual(host.calls.count('reserve'), 1)
            self.assertLessEqual(host.calls.count('simulate'), 1)

    def test_aggregate_requires_independent_matching_population_proof(self):
        for fault in ('aggregate', 'no_population', 'different_population', 'same_population'):
            host = Host()
            host.fault = fault
            self.assertEqual(host.run()['status'], 'branch_rehearsed' if fault == 'aggregate' else 'branch_held')

    def test_main_drift_external_edits_and_failed_checks_remain_isolated(self):
        for fault in ('drift', 'edited', 'denial', 'restriction', 'coverage', 'warning', 'policy'):
            host = Host()
            host.fault = fault
            status = 'branch_changed' if fault in ('drift', 'edited') else 'branch_held'
            self.assertEqual(host.run()['status'], status)
            self.assertEqual(host.calls.count('simulate'), 1)

    def test_drift_during_reservation_blocks_submission(self):
        host = Host()
        host.fault = 'after_reservation'
        self.assertEqual(host.run()['status'], 'branch_changed')
        self.assertEqual(host.calls.count('reserve'), 1)
        self.assertNotIn('simulate', host.calls)

    def test_simulated_connected_contract_requires_renewed_signature_before_creation(self):
        class SyntheticVerifier(Host):
            def verify_databricks_aibi_branch_signatures(self, request):
                scope = {k: v for k, v in request.items() if k != 'nonce'}
                return answer(request, current=True, revoked=bool(self.intent and self.fault == 'revoked_late'),
                              verified_sha256=digest(scope))

            def prepare_databricks_aibi_branch_once(self, request):
                self.calls.append(request['operation'])
                return self.rehearse_databricks_aibi_branch_once(request)

        for fault in (None, 'revoked_late'):
            host = SyntheticVerifier()
            host.mode = 'connected'
            host.fault = fault
            result = host.run()
            self.assertEqual(result['status'], 'qualification_required' if fault else 'branch_checked')
            self.assertEqual(host.calls.count('create_private_branch'), 0 if fault else 1)
