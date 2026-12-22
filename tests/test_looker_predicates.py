"""Synthetic SQL plans and branch policy. Never contact a tenant."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_looker_wave_host as H
from looker_predicates import compare, inspect_plan, restricted_pair
from omni_wave_receipt import digest


RULE = 'property_id IN (10,20)'


def sql(*statements):
    return dict(statements=list(statements), parameters=[{} for s in statements])


class Predicates(unittest.TestCase):
    def test_multiple_jobs_nested_select_union_and_derived_output(self):
        raw = sql('SELECT val FROM (SELECT val FROM t WHERE (property_id IN (10, 20)) AND amount=5) AS p '
                  'WHERE val IS NOT NULL ORDER BY val LIMIT 1',
                  'SELECT a FROM a WHERE (x=1 OR y=2) AND '+RULE+' UNION ALL SELECT b FROM b WHERE '+RULE)
        result = inspect_plan(raw, [[None,RULE],[RULE,RULE]])
        self.assertIsNone(result['reads'][0][0])
        self.assertEqual(result['reads'][0][1],result['reads'][1][0])
        for wrong in ([[None,RULE]], [[None],[RULE,RULE]], [[None,RULE],[RULE,None]]):
            with self.assertRaises(ValueError):
                inspect_plan(raw, wrong)
        with self.assertRaises(ValueError):
            inspect_plan(sql('SELECT a FROM (SELECT a FROM t WHERE '+RULE+') p JOIN unfiltered u ON 1=1'),
                         [[None,RULE]])

    def test_predicate_is_required_at_every_read_and_never_in_a_string(self):
        for example in ('SELECT * FROM t', 'SELECT * FROM t WHERE x=1 OR '+RULE,
                        "SELECT * FROM t WHERE note='property_id IN (10,20)'",
                        'SELECT * FROM t WHERE x=1 /* '+RULE+' */',
                        'SELECT * FROM t WHERE NOT ('+RULE+')',
                        'SELECT * FROM t WHERE '+RULE+' OR true',
                        'SELECT * FROM t WHERE '+RULE+'; SELECT * FROM x',
                        'SELECT * FROM t WHERE property_id IN (10,21)',
                        'SELECT * FROM t WHERE '+RULE+' UNION ALL SELECT * FROM t',
                        'SELECT * FROM t WHERE ('+RULE+')::boolean = false',
                        'SELECT * FROM t WHERE CASE WHEN '+RULE+' THEN false ELSE true END',
                        'SELECT * FROM t WHERE '+RULE+' AND (EXISTS (SELECT 1 FROM t))'):
            with self.subTest(statement=example), self.assertRaises(ValueError):
                inspect_plan(sql(example), [[RULE]])
        with self.assertRaises(ValueError):
            inspect_plan(sql('SELECT * FROM x WHERE '+RULE+' AND EXISTS (SELECT 1 FROM other WHERE a=1)'),
                         [[RULE,RULE]])
        with self.assertRaises(ValueError):
            inspect_plan(sql('SELECT * FROM t WHERE '+RULE), [[None]])

    def test_identity_control_must_match_the_same_reads_without_the_restriction(self):
        protected = ('SELECT id FROM (SELECT id FROM base WHERE ' + RULE + ' AND x=1) AS sub '
                     'UNION ALL SELECT id FROM base WHERE y=2 AND (' + RULE + ')')
        baseline = ('SELECT id FROM (SELECT id FROM base WHERE x=1) AS sub '
                    'UNION ALL SELECT id FROM base WHERE y=2')
        rules = [[None, RULE, RULE]]
        proof = restricted_pair(dict(restricted=sql(protected), control=sql(baseline)), rules)
        self.assertIsNone(proof['reads'][0][0])
        self.assertEqual(proof['reads'][0][1], proof['reads'][0][2])
        for unsafe in (protected, baseline.replace('x=1','x=5'), baseline.replace('base','other'),
                       baseline + ' AND ' + RULE, baseline + ' AND TRUE'):
            with self.assertRaises(ValueError):
                restricted_pair(dict(restricted=sql(protected), control=sql(unsafe)), rules)
        with self.assertRaises(ValueError):
            restricted_pair(dict(restricted=sql(protected.replace(RULE + ' AND ', '')),
                                 control=sql(baseline)), rules)

    def test_approved_delta_binds_identity_context_and_parameters(self):
        ctx = dict(sha256=digest('wave'))
        controls = {'main':sql(H.RESTRICTED),'branch':sql(H.RESTRICTED)}
        probe = H.predicate('one')
        self.assertIsNone(compare(probe,controls,ctx,None)['delta'])
        controls['branch']['parameters'] = [{'one':5}]
        with self.assertRaisesRegex(ValueError,'delta_approval'):
            compare(probe,controls,ctx,None)
        controls['branch'] = sql('SELECT id FROM base WHERE property_id = 50')
        probe['branch']['predicates'] = [['property_id = 50']]
        captured = []
        result = compare(probe,controls,ctx,lambda item: captured.append(digest(item)) or captured[-1])
        self.assertEqual(result['delta']['context_sha256'],ctx['sha256'])
        with self.assertRaisesRegex(ValueError,'delta_approval'):
            compare(probe,controls,dict(sha256=digest('other wave')),lambda item:captured[-1])

    def test_new_access_policy_cannot_skip_sensitive_path_or_keep_legacy_boolean(self):
        plan,data = H.setup({'access_filters':[{'field':'base.id'}]}, topic=True)
        for variant in ('absent','boolean','unrestricted','missing_predicate','wrong_user'):
            op = H.Operator(plan)
            original = op.policy
            def policy(ctx,impact):
                value = original(ctx,impact)
                cases = value['cases']
                if variant == 'absent':
                    cases.clear()
                if variant == 'boolean':
                    cases['one'] = True
                if variant == 'unrestricted':
                    cases['one'] = 'ungoverned'
                if variant == 'missing_predicate':
                    cases['one']['branch']['predicates'] = [['tenant = 50']]
                if variant == 'wrong_user':
                    cases['one']['user_id'] = H.CONTROL
                return value
            op.policy = policy
            self.assertEqual(H.run(plan,data,op)['status'],'blocked',variant)
            self.assertTrue(all(body.get('planOnly') for _,body in op.queries))

    def _six_cases(self):
        plan, data = H.setup({'sql':'id+0'})
        cases = plan['portfolio']['cases']
        for n in range(2,6):
            key = 'path'+str(n)
            case = dict(cases[0],case_id=key)
            cases.append(case)
            data['requests'][key] = dict(deepcopy(data['requests']['one']),case_sha256=digest(case))
            data['prior'][key] = digest(key)
        plan['looker_regression'] = H.F.scope(plan['portfolio'])
        for n,case in enumerate(cases):
            topic = ('contracts','maintenance_requests','lead_contracts')[n//2]
            key = case['case_id']
            req = data['requests'][key]
            query = req['binding']['query']
            query.update(fields=['base.id'], table='base', join_paths_from_topic_name=topic)
            req['query_proof']['target_request_sha256'] = digest(dict(query=query,resultType='csv',formatResults=False))
            case['query_sha256'] = digest(req['query_proof'])
            req['case_sha256'] = digest(case)
            plan['looker_regression']['bindings'][key].update(fields=['base.id'],views=['base'],topics=[topic],
                                                              case_sha256=digest(case))
        data.update(portfolio=deepcopy(plan['portfolio']),bindings=deepcopy(plan['looker_regression']['bindings']))
        return plan, data

    def test_all_six_cases_replay_delegation_for_both_identities_and_revisions(self):
        plan, data = self._six_cases()
        changes = {}
        topics = ('contracts','maintenance_requests','lead_contracts')
        for topic in topics:
            key = topic + '.topic'
            definition = dict(base_view='base', joins={})
            for layer in ('authored','resolved'):
                plan['baseline'][layer][key] = json.dumps(definition)
            changes[key] = json.dumps(dict(definition, access_filters=[dict(field='base.id')]))
        plan.update(changes=changes, resolved_changes=deepcopy(changes))
        for incomplete in (False, True):
            op = H.Operator(plan)
            op.access = 'restricted_plan'
            original = op.policy
            def policy(ctx, impact):
                value = original(ctx, impact)
                for topic, rule in value['access'].items():
                    pins = rule.pop('expected')
                    rule.pop('case_id')
                    rule['cases'] = {k:deepcopy(pins) for k, item in data['bindings'].items()
                                     if topic in item['topics']}
                    if incomplete and topic == topics[0]:
                        rule['cases'].popitem()
                return value
            op.policy = policy
            receipt = H.run(plan, data, op)
            if incomplete:
                self.assertEqual(receipt['status'], 'blocked')
                self.assertEqual(receipt['finding'], 'wave.restricted_case_coverage')
                continue
            self.assertEqual(receipt['status'], 'regression_verified', receipt.get('finding'))
            proof = receipt['regression']['governance']
            self.assertEqual(set(proof['access']), set(topics))
            self.assertEqual(proof['governance_plan_calls'], 36)
            self.assertEqual(receipt['regression']['data_calls'], 0)
            private = op.store[digest(proof)]['access']
            for topic in topics:
                self.assertEqual(len(private[topic]['cases']), 2)
                for key, sides in private[topic]['cases'].items():
                    for side in ('main','branch'):
                        pair = sides[side]
                        self.assertEqual(pair['control']['delegation']['user_sha256'], digest(H.CONTROL))
                        self.assertEqual(pair['restricted']['delegation']['user_sha256'], digest(H.USER))
                        self.assertEqual(len(private[topic]['checks'][key][side]['reads'][0][0]), 64)
            for text in (H.USER, H.CONTROL, H.RESTRICTED, 'test-environment'):
                self.assertNotIn(text, json.dumps(receipt))

    def test_six_governed_cases_keep_raw_evidence_private_and_reject_tampering(self):
        plan, data = self._six_cases()
        cases = plan['portfolio']['cases']
        op = H.Operator(plan)
        op.policy = lambda ctx,impact:dict(context_sha256=ctx['sha256'], access={},new_names={},
                                          cases={c['case_id']:H.predicate(c['case_id']) for c in cases})
        r = H.run(plan,data,op)
        self.assertEqual(r['status'],'regression_verified',r.get('finding'))
        proof = r['regression']['governance']
        self.assertEqual(proof['governance_plan_calls'],12)
        self.assertEqual(r['regression']['data_calls'],0)
        raw = op.store[digest(proof)]['predicates']['cases']
        self.assertEqual(len(raw),6)
        self.assertEqual(raw['one']['plans']['branch']['statements'],[H.RESTRICTED])
        self.assertNotIn('property_id',json.dumps(r))
        self.assertNotIn(H.USER,json.dumps(r))
        raw['one']['plans']['main']['statements'].clear()
        host = H.LookerWaveHost(plan,H.F.Host(plan),op,data)
        with self.assertRaisesRegex(ValueError,'private_evidence_changed'):
            host.verify_private(proof)
