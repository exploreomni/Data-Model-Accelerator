"""Offline production-path tests. No native host or network access."""
from copy import deepcopy
import json
from pathlib import Path
from runpy import run_path
from unittest.mock import patch
import sys
import subprocess
import tempfile
import unittest

_text = run_path(str(Path(__file__).with_name('text_fixtures.py')))
read_utf8, write_utf8 = _text['read_utf8'], _text['write_utf8']

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'skills/data-model-accelerator/scripts')]
import test_omni_migration_wave as fixture
import test_looker_workbook_plan as pilot
import omni_migration_wave as W
from looker_regression import normalized_sql


def scope(portfolio):
    bindings = {}
    for case in portfolio['cases']:
        key = case['case_id']
        topic, view = ('sales', 'base') if key != 'two' else ('other', 'other')
        bindings[key] = dict(tile_id=key, topics=[topic], fields=[view + '.id'], views=[view],
                             case_sha256=W.digest(case), complete=True)
    return dict(kind='looker_model_regression.v1', mode='migration', platform='looker',
                surface='dashboard', full_sweep=False, sample_size=3, budget_seconds=3600, bindings=bindings)


def example(extra=0):
    p = fixture.example()
    for layer in ('authored', 'resolved'):
        p['baseline'][layer].update({'sales.topic': '{"base_view":"base","joins":{}}', 'relationships': '[]'})
    changes = {'h1.view': '{"dimensions":{"key":{}}}', 'h2.view': '{"dimensions":{"key":{}}}',
               'sales.topic': '{"base_view":"base","joins":{"h1":{},"h2":{}}}',
               'relationships': json.dumps([{'join_from_view':'base','join_to_view':name,
                                             'relationship_type':'many_to_one',
                                             'on_sql':'${base.id} = ${'+name+'.key}'} for name in ('h1','h2')])}
    p.update(changes=changes, resolved_changes=changes.copy(), new_files=['h1.view','h2.view'])
    cases = p['portfolio']['cases']
    for n in range(extra):
        cases.append(dict(cases[0], case_id='prior'+str(n), query_sha256=W.digest(n)))
    return dict(p, looker_regression=scope(p['portfolio']))


def access_change():
    p = example()
    changes = {'sales.topic': '{"base_view":"base","joins":{},"always_where_filters":{"base.id":{"not":null}}}'}
    return dict(p, changes=changes, resolved_changes=dict(changes), new_files=[])


class Host(fixture.Host):
    def __init__(self, p):
        super().__init__(p)
        self.queries, self.checks, self.saved = [], [], {}
        self.meta, self.rows, self.params = {}, {}, {}
        self.sql = {'main': 'SELECT  x FROM sales', 'branch': ' SELECT x\nFROM sales '}
        self.fail = None

    def looker_checks(self, context, registration, impact):
        self.checks.append(context)
        assert registration == self.plan['looker_regression']
        return {**dict(context_sha256=context['sha256'], evidence_sha256=W.digest(context), errors=0,
                       warnings=0, shadows=0, all_workbooks=True, access_verified=True, bindings_verified=True,
                       prior_parity_verified=True, initial_case_ids=[]), **self.meta}

    def looker_query(self, request, *, timeout_seconds):
        assert 0 < timeout_seconds <= 3600
        side = 'branch' if request['target']['branch_id'] else 'main'
        phase = request['phase']
        self.queries.append((request['case']['case_id'], side, phase))
        assert request['planOnly'] == (phase == 'plan')
        assert request['revision'] == getattr(self,side)['revision']
        if self.fail == (side, phase):
            raise OSError('simulated')
        response = dict(http_status=200, complete=True, request_sha256=W.digest(request),
                        evidence_sha256=W.digest(self.queries[-1]))
        if phase == 'plan':
            return dict(response, statements=[self.sql[side]], parameters=self.params.get(side, []))
        return dict(response, numeric_fields=['n'], ordered=False,
                    rows=self.rows.get((side, phase), [{'id':10000001, 'n':12.345671}]))

    def save_looker_report(self, key, report):
        self.saved[key] = report
        return W.digest(report)

    def load_looker_report(self, key):
        return deepcopy(self.saved[key])


def branch(plan):
    h = Host(plan)
    built = W.execute(plan, h)
    assert built['status'] == 'branch_verified', built
    return h


def run(plan, h, action='merge'):
    request = dict(plan, action=action)
    receipt = W.execute(request, h, sleep=lambda _: None)
    W.verify_receipt(receipt, request)
    return receipt


class Scoped(unittest.TestCase):
    def test_archive_matches_original_and_flags_would_be_skipped_failures(self):
        from looker_regression import replay_archive

        scoped = dict(access_change(), action='merge')
        original = {k:v for k,v in scoped.items() if k != 'looker_regression'}
        h = branch(dict(original, action='build'))
        archived = run(original,h)
        report = replay_archive(scoped, archived)
        self.assertEqual(report['status'], 'archive_matched')
        self.assertEqual(report['excluded'], {'two': 'no_dependency_path'})
        self.assertEqual(report['plan_calls'] + report['data_calls'], 0)
        self.assertFalse(report['authorization_granted'])
        self.assertEqual(set(report['candidates']), {'one'})
        stale = deepcopy(scoped)
        stale['baseline']['revision'] += 1
        with self.assertRaisesRegex(ValueError, 'receipt_binding'):
            replay_archive(stale, archived)
        with self.assertRaisesRegex(ValueError, 'looker_archive_plan'):
            replay_archive(original, archived)

        # Reproduce a complete cumulative receipt with a mismatched prior result.
        compare = h.compare_main
        def mismatch(target, case, revision):
            reply = compare(target, case, revision)
            if case['case_id'] == 'two':
                reply['actual_sha256'] = W.digest('changed')
            return reply
        h.compare_main = mismatch
        archived = run(original,h)
        self.assertEqual(archived['status'], 'regression_pending')
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            candidate = root / 'candidate'
            candidate.mkdir()
            request, output = candidate / 'request.json', root / 'review.json'
            write_utf8(request, json.dumps({'plan': scoped, 'looker_archive_receipt': archived}))
            cmd = [sys.executable, '-I', '-S', '-B', str(Path(W.__file__).with_name('omni_native.py')),
                   'wave-assess', '--candidate-root', str(candidate), '--request', str(request), '--output', str(output)]
            result = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1, (result.stdout, result.stderr))
            self.assertTrue(output.exists(), (result.stdout, result.stderr))
            finding = json.loads(read_utf8(output))
            self.assertEqual(finding['excluded_for_review'], ['two'])
            self.assertEqual(finding['prior_findings'], [{'case_id':'two', 'historical_status':'mismatch'}])
            self.assertEqual(finding['status'], 'review_required')

    def test_six_additions_802_cases_no_data_including_replay(self):
        p = example(800)
        h = branch(p)
        self.assertFalse(h.queries)
        result = run(p,h)
        self.assertEqual(result['status'], 'merged_verified', result.get('finding'))
        report = result['regression']
        self.assertEqual((report['candidate_count'],report['data_calls'],report['plan_calls']), (0,0,6))
        self.assertEqual(len(report['cases']),802)
        self.assertFalse(h.compare_counts)
        self.assertEqual(len(h.checks),1)
        self.assertEqual(run(p,h)['regression'],report)
        self.assertEqual(len(h.queries),6)
        self.assertTrue(all(call[-1]=='plan' for call in h.queries))
        self.assertEqual(sum(c['operation']=='merge_branch' for c in h.calls),1)
        self.assertFalse(h.compare_counts)

    def test_changed_sample_blocks_without_data(self):
        p = example()
        h = branch(p)
        h.sql['branch'] = 'SELECT 1'
        r = run(p,h)
        self.assertEqual(r['status'],'blocked')
        self.assertEqual(r['regression']['data_calls'],0)
        self.assertEqual(h.main,p['baseline'])

    def test_new_access_filter_is_topic_wide_even_if_structurally_additive(self):
        p = access_change()
        h = branch(p)
        result = run(p,h)
        self.assertEqual(result['status'],'merged_verified',result)
        self.assertEqual(h.queries,[('one','main','plan'),('one','branch','plan')])
        self.assertEqual([r['verdict'] for r in result['regression']['cases']],['same_sql','unaffected'])

    def test_only_four_helper_consumers_can_execute_on_read_only_edits(self):
        p = example(4)
        changes = {}
        for i in range(4):
            view = 'helper'+str(i)
            name = view+'.query.view'
            for layer in ('authored', 'resolved'):
                p['baseline'][layer][name]='{"sql":"SELECT 1"}'
            changes[name]='{"sql":"SELECT 2"}'
            p['looker_regression']['bindings']['prior'+str(i)].update(fields=[view+'.id'],views=[view])
        p.update(changes=changes, resolved_changes=changes.copy(), new_files=[])
        h = Host(p)
        for layer in ('authored','resolved'):
            h.branch[layer].update(changes)
        result=run(p,h,'regress')
        self.assertEqual(result['status'],'regression_verified',result)
        self.assertEqual({c[0] for c in h.queries},{'prior'+str(i) for i in range(4)})
        self.assertEqual(result['regression']['candidate_count'],4)
        self.assertFalse(h.calls)
        for action in ('build','merge'):
            with self.assertRaisesRegex(ValueError,'existing_content_removed'):
                W.prepare(dict(p,action=action))

    def test_different_sql_runs_both_sides_and_repeats_main(self):
        for verdict, row in [('sql_changed_same_rows',{'id':10000001,'n':12.345672}),
                             ('DIFFERS',{'id':10000002,'n':12.345671}),
                             ('noise_unstable_today',{'id':10000001,'n':42})]:
            p = access_change()
            h = branch(p)
            h.params['branch'] = ['new']
            h.rows['branch','execute'] = [row]
            if verdict == 'noise_unstable_today':
                h.rows['main','repeat'] = [row]
            receipt = run(p,h)
            self.assertEqual(receipt['regression']['cases'][0]['verdict'],verdict)
            self.assertEqual(receipt['regression']['data_calls'],3)
            self.assertEqual(h.queries[-1],('one','main','repeat'))
            self.assertEqual(receipt['status']=='merged_verified',verdict=='sql_changed_same_rows')
            if verdict != 'sql_changed_same_rows':
                self.assertEqual(h.main,p['baseline'])

    def test_queries_do_not_erase_literals_or_duplicates(self):
        self.assertNotEqual(normalized_sql("select 'a  b'"),normalized_sql("select 'a b'"))
        self.assertNotEqual(normalized_sql('select "x  y"'),normalized_sql('select "x y"'))
        p=access_change()
        h=branch(p)
        h.sql['branch']='SELECT DISTINCT x FROM sales'
        h.rows['branch','execute']=[{'id':10000001,'n':12.345671}]*2
        self.assertEqual(run(p,h)['regression']['cases'][0]['verdict'],'DIFFERS')

    def test_failure_and_proof_controls(self):
        for phase, expected in [('plan','plan_failed'),('execute','FAIL_BRANCH')]:
            p = access_change()
            h = branch(p)
            h.sql['branch'] = 'SELECT 3'
            h.fail = ('branch', phase)
            r = run(p,h)
            self.assertEqual(r['regression']['cases'][0]['verdict'],expected)
            self.assertEqual(h.main,p['baseline'])
        for key, bad in (('context_sha256',W.digest('stale')),('warnings',1),('shadows',1),
                          ('access_verified',False),('bindings_verified',False),('prior_parity_verified',False)):
            p=example()
            h=branch(p)
            h.meta[key]=bad
            self.assertEqual(run(p,h)['status'],'blocked')
            self.assertFalse(h.queries)
            self.assertEqual(h.main,p['baseline'])

    def test_legacy_and_opt_in(self):
        p = fixture.example()
        h = branch(p)
        self.assertEqual(run(p,h)['status'],'merged_verified')
        self.assertEqual(h.compare_counts,{'one':2,'two':2})
        self.assertFalse(h.checks or h.queries)
        p=example()
        p['looker_regression']['full_sweep']=True
        h=branch(p)
        self.assertEqual(run(p,h)['regression']['candidate_count'],2)
        for key,value in [('mode','net-new'),('mode','refactor'),('surface','app'),
                          ('platform','tableau'),('platform','sigma'),('platform','powerbi')]:
            bad=deepcopy(p)
            bad['looker_regression'][key]=value
            with self.assertRaisesRegex(ValueError,'looker_regression_scope'):
                W.prepare(bad)

    def test_rate_limit_and_expired_budget_hold_without_warehouse_fallback(self):
        plan = access_change()
        h = branch(plan)
        with patch.object(h, 'looker_query', side_effect=lambda req, **_: {
                'request_sha256': W.digest(req), 'http_status': 429, 'retry_after_seconds': 0}):
            result = run(plan, h)
        self.assertEqual(result['status'], 'blocked')
        self.assertEqual(result['regression']['plan_calls'], 3)
        self.assertEqual(result['regression']['data_calls'], 0)
        h = branch(plan)
        with patch('looker_regression.time.monotonic', side_effect=[0, 4000, 4000]):
            result = run(plan, h)
        self.assertEqual(result['status'], 'blocked')
        self.assertEqual(result['finding'], 'wave.looker_time_budget')
        self.assertIsNone(result['regression'])
        self.assertEqual(h.main, plan['baseline'])

    def test_select_whole_merged_tile_and_reject_incomplete_report(self):
        p = access_change()
        cases = p['portfolio']['cases']
        cases.append(dict(cases[0], case_id='component', query_sha256=W.digest('component')))
        p['looker_regression'] = scope(p['portfolio'])
        p['looker_regression']['bindings']['component'].update(tile_id='one',topics=['other'])
        h = branch(p)
        report = run(p,h)['regression']
        self.assertEqual(set(report['candidates']), {'one','component'})
        report['candidates'].pop('component')
        with self.assertRaisesRegex(ValueError,'looker_selection_changed'):
            W.checked_looker_report(report, dict(p, action='merge'))

    def test_first_migration_is_excluded_from_plan_samples(self):
        p = example()
        p['looker_regression']['bindings']['two'].update(topics=['sales'])
        h = branch(p)
        h.meta['initial_case_ids']=['two']
        result = run(p,h)
        self.assertEqual(result['regression']['samples'], ['one'])
        self.assertEqual(result['regression']['cases'][1]['verdict'], 'initial_parity_required')
        self.assertEqual(h.compare_counts, {'two':2})

    def test_omissions_and_relabeling_rejected(self):
        p = access_change()
        h = branch(p)
        result = run(p,h)
        for which in ('missing','relabel','stale'):
            copy = deepcopy(result)
            report = copy['regression']
            if which == 'missing':
                report['cases'].pop()
            elif which == 'relabel':
                report['cases'][0]['verdict']='unaffected'
            else:
                report['context']['main_revision']=500
            copy.pop('receipt_sha256')
            copy['receipt_sha256']=W.digest(copy)
            with self.assertRaises(ValueError):
                W.verify_receipt(copy,dict(p,action='merge'))
        p['looker_regression']['bindings'].pop('two')
        with self.assertRaises(ValueError):
            W.prepare(p)

    def test_initial_lookers_still_require_source_parity(self):
        p=example()
        h=branch(p)
        h.meta['initial_case_ids']=['two']
        result=run(p,h)
        self.assertEqual(h.compare_counts,{'two':2})
        self.assertEqual(result['status'],'merged_verified')
        self.assertEqual(result['regression']['data_calls'],0)
        self.assertEqual(result['initial_parity']['status'],'matched')

    def test_lookers_roundtrip_through_workbook_handoff(self):
        audit,base=pilot.case()
        portfolio=fixture.example()['portfolio']
        portfolio['cases'][1]['dashboard_id']='1'
        portfolio['dashboard_ids']=['first','1']
        portfolio['looker_regression']=scope(portfolio)
        request=pilot.planner.prepare_branch(audit,base,'dev','current',portfolio)['proposal']
        self.assertIn('looker_regression',request)
        h=branch(request)
        h.mode='qualified_host'  # Only test the receipt shape using fake responses.
        self.assertEqual(run(request,h)['finding'], 'wave.looker_governance_required')
        def recorded_checks(context, scope, impact):
            checks = Host.looker_checks(h, context, scope, impact)
            proof = dict(kind='looker_governance.v2', context_sha256=context['sha256'],
                         document_reads=2, governance_plan_calls=0, access={},
                         inventory_sha256=W.digest(scope), validation_sha256=W.digest([]),
                         shadow_sha256=W.digest({}), predicates_sha256=W.digest({}))
            return dict(checks, governance=proof, evidence_sha256=W.digest(proof))
        h.looker_checks = recorded_checks
        self.assertEqual(run(request,h)['finding'], 'wave.looker_private_proof_required')
        h.verify_private = W.digest  # Simulated store for receipt shape only.
        result=run(request,h)
        self.assertEqual(result['status'],'merged_verified',result)
        incomplete = deepcopy(result)
        incomplete['regression'].pop('governance')
        incomplete.pop('receipt_sha256')
        incomplete['receipt_sha256'] = W.digest(incomplete)
        with self.assertRaisesRegex(ValueError, 'looker_governance_required'):
            W.verify_receipt(incomplete, dict(request, action='merge'))
        bound=pilot.planner.assess_dependencies(audit,base,h.main,build=request,merge_receipt=result,
                                                verify=lambda b: b['document_id']=='second')
        self.assertTrue(bound['assets']['second']['model_prerequisites_met'])
