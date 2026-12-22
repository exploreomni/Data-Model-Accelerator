"""No network. Exercise both the wave executor and the HTTP client via recorded shapes."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_looker_regression as F
from looker_wave_client import LookerWaveClient
from looker_wave_host import LookerWaveHost
from looker_regression import _plan

W = F.W
digest = W.digest
USER = '10000000-0000-4000-8000-000000000001'
CONTROL = '10000000-0000-4000-8000-000000000002'
SQL = 'SELECT id FROM base'
RESTRICTED = SQL + ' WHERE property_id IN (10,20)'


def setup(change, *, topic=False):
    plan = F.example()
    plan['action'] = 'regress'
    plan['target']['instance_url'] = plan['baseline']['instance_url'] = 'https://sample.omniapp.co'
    key = 'sales.topic' if topic else 'base.view'
    updated = json.loads(plan['baseline']['authored'][key])
    if topic:
        updated.update(change)
    else:
        updated['dimensions']['id'].update(change)
    plan.update(new_files=[], changes={key:json.dumps(updated)}, resolved_changes={key:json.dumps(updated)})
    requests, prior = {}, {}
    for case in plan['portfolio']['cases']:
        cid = case['case_id']
        topic, view = ('sales','base') if cid == 'one' else ('other','other')
        query = dict(modelId='model', fields=[view+'.id'], table=view, filters={},
                     join_paths_from_topic_name=topic, limit=100)
        proof = dict(source_query_sha256=digest(cid), compiled_sql_sha256=digest('source'),
                     target_request_sha256=digest(dict(query=query, resultType='csv', formatResults=False)))
        case['query_sha256'] = digest(proof)
        requests[cid] = dict(case_sha256=digest(case), principal_ref='principal', scope_sha256=digest(cid),
                             binding=dict(query=query, columns=['Count'], numeric_fields=['Count'],
                                          ordered=False, timezone='America/Chicago'), query_proof=proof)
        prior[cid] = digest([cid, 'prior'])
    plan['looker_regression'] = F.scope(plan['portfolio'])
    material = dict(kind='looker_private_inputs.v1', mode='simulation', target={**plan['target'],'branch_id':None},
                    portfolio=deepcopy(plan['portfolio']), requests=requests, prior=prior,
                    bindings=deepcopy(plan['looker_regression']['bindings']))
    return plan, material


def stamp(sql):
    return _plan(dict(statements=[sql], parameters=[{'job':{}, 'summary':{}}]))


def predicate(key):
    expected = dict(plan_sha256=stamp(RESTRICTED), predicates=[['property_id IN (10,20)']])
    return dict(case_id=key, user_id=USER, main=expected, branch=deepcopy(expected))


class Operator:
    def __init__(self, plan):
        self.plan = plan
        self.queries, self.inventories, self.store = [], [], {}
        self.branch_sql, self.branch_value = SQL, 11
        self.access, self.user_filter = 'manual', True
        self.warnings, self.shadow, self.stale, self.denied = [], [], False, False
        self.scope = 'organization'

    def inventory(self, main, pin, *, metadata_only):
        self.inventories.append(metadata_only)
        w = {} if metadata_only else {key:self.shadow for key in self.plan['portfolio']['dashboard_ids']}
        return dict(target=main, inputs_sha256=pin, document_reads=0 if metadata_only else len(w),
                    workbooks=w, revision='stale' if self.stale else self.plan['baseline']['revision'],
                    evidence_sha256=digest(w))

    def resolve_population(self, binding):
        return dict(binding_sha256=digest(binding), evidence_sha256=digest('roles'), user_id=None)

    def policy(self, context, impact):
        access = {}
        for topic in impact['access_topics']:
            base = dict(kind=self.access, context_sha256=context['sha256'], topic=topic, user_id=USER)
            if self.access == 'manual':
                today = datetime.now(timezone.utc).date().isoformat()
                access[topic] = dict(base, tester_ref='tester', result='pass', checked_on=today, expires_on=today,
                                     evidence_sha256=digest('observation'), expected_scope_sha256=digest('scope'),
                                     observed_scope_sha256=digest('scope'))
            if self.access == 'restricted_plan':
                access[topic] = dict(base, control_id=CONTROL, case_id='one', expected={
                    side:dict(restricted=stamp(RESTRICTED), control=stamp(SQL)) for side in ('main','branch')})
        from omni_wave_receipt import looker_selection
        cases = {k:'ungoverned' for k in looker_selection(self.plan, impact)['candidates']}
        for key, binding in self.plan['looker_regression']['bindings'].items():
            if set(binding['topics']).intersection(impact['access_topics']):
                cases[key] = predicate(key)
        return dict(context_sha256=context['sha256'], access=access, cases=cases,
                    new_names={key:'ungoverned' for key in impact['new_names']})

    def verify_manual(self, item):
        return None if self.denied else digest(item)

    def verify_plan(self, ctx, item):
        return digest(item)

    def retain(self, key, data):
        self.store[key] = data
        return key

    def recall(self, key):
        return self.store[key]

    @staticmethod
    def grant(op, binding):
        return dict(operation=op, binding_sha256=digest(binding), reference='runtime-grant')

    def transport(self, request, timeout):
        url = urlsplit(request.full_url)
        params = {k:v[0] for k,v in parse_qs(url.query).items()}
        assert not request.has_header('Authorization')
        assert 0 < timeout <= 30
        if url.path.endswith('/run'):
            assert request.get_method() == 'POST'
            body = json.loads(request.data)
            self.queries.append((params,body))
            branch = body.get('branchId') == 'dev'
            if body.get('planOnly'):
                sql = self.branch_sql if branch else SQL
                if self.user_filter and params.get('userId') == USER:
                    sql = RESTRICTED
                lines = [dict(jobs_submitted={'job':{}}), dict(job_id='job', status='COMPLETE', summary={'sql':sql}),
                         dict(remaining_job_ids=[], timed_out='false')]
                return 200, 'application/x-ndjson', b'\n'.join(map(W.encoded,lines))
            return 200,'text/csv', ('Count\r\n%d\r\n' % (self.branch_value if branch else 11)).encode()
        assert request.get_method() == 'GET'
        if url.path.endswith('/whoami'):
            data = dict(user={'id':'operator'}, rolesByModel={'model':{'connectionId':'conn','permissions':['QUERY']}},
                        keyScope=self.scope)
        elif url.path.endswith('/models'):
            identity = params['modelId']
            model = {'id':identity, 'modelKind':{'model':'SHARED','schema':'SCHEMA','dev':'BRANCH'}[identity],
                     'connectionId':'conn', 'baseModelId':'model' if identity=='dev' else 'schema'}
            data = dict(records=[model], pageInfo={'hasNextPage':False})
        elif url.path.endswith('/yaml'):
            files = dict(self.plan['baseline']['authored'])
            if '/schema/' in url.path:
                files = {}
            if params.get('branchId') == 'dev':
                files.update(self.plan['changes'])
            data = dict(files=files, checksums={k:digest(v) for k,v in files.items()},
                        version=5 if 'branchId' in params else 4)
        elif url.path.endswith('/validate'):
            data = self.warnings
        else:
            raise AssertionError('unexpected route')
        return 200,'application/json',W.encoded(data)


def run(plan, inputs, op):
    client = LookerWaveClient(plan['target']['instance_url'],'model', api_profile='scoped',
                              authorize=op.grant, principal_id='operator', connection_id='conn',
                              environment_connection_id='test-environment',
                              transport=op.transport)
    host = LookerWaveHost(plan, client, op, inputs)
    receipt = W.execute(plan, host)
    W.verify_receipt(receipt, plan)
    return receipt


class HostCases(unittest.TestCase):
    def test_additive_build_reconciles_after_lost_reply_without_replaying_write(self):
        p, data = setup({})
        p['action'] = 'build'
        p['changes'] = p['resolved_changes'] = {'base.view':'{"dimensions":{"id":{},"new":{"hidden":true}}}'}
        op, client = Operator(p), F.Host(p)
        validate = client.validate_model
        client.validate_model = lambda t,b: dict(validate(t,b), issues=[], errors=0, warnings=0)
        op.authorize, op.has_intent = client.authorize, client.has_intent
        reservations = []

        @contextmanager
        def reserve(key, command):
            self.assertEqual(command['operation'], 'branch_write')
            reservations.append(key)
            yield

        op.reserve_once = reserve
        client.stage_yaml = lambda command: client.perform_once(reservations[-1], command)
        client.git_error = True  # Simulate a lost response after committing the branch change.
        for _ in range(2):
            receipt = W.execute(p, LookerWaveHost(p, client, op, data), sleep=lambda _: None)
            self.assertEqual(receipt['status'], 'branch_verified', receipt.get('finding'))
            W.verify_receipt(receipt, p)
        self.assertEqual(len(reservations), 1)
        self.assertEqual(len(client.calls), 1)
        self.assertEqual(client.main, p['baseline'])
        self.assertEqual(client.branch['authored']['base.view'], p['changes']['base.view'])

    def test_label_variants_use_metadata_only_and_stale_proof_stops(self):
        for key in ('label','view_label','description','group_label'):
            p, data = setup({key:'only text'})
            op = Operator(p)
            r = run(p, data, op)
            self.assertEqual(r['status'], 'regression_verified', r.get('finding'))
            self.assertEqual(op.inventories, [True,True])
            self.assertEqual(op.queries, [])
            self.assertEqual(r['regression']['governance']['document_reads'],0)
            op.stale = True
            self.assertEqual(run(p,data,op)['status'],'blocked')
            self.assertFalse(op.queries)

    def test_hidden_addition_shadow_and_branch_validation(self):
        p, data = setup({})
        p['changes'] = p['resolved_changes'] = {'base.view':'{"dimensions":{"id":{},"extra":{"hidden":true}}}'}
        op = Operator(p)
        r = run(p,data,op)
        self.assertEqual(r['status'],'regression_verified',r.get('finding'))
        self.assertEqual((r['regression']['candidate_count'],r['regression']['data_calls']),(0,0))
        op.shadow = ['base.extra']
        self.assertEqual(run(p,data,op)['finding'], 'wave.looker_workbook_shadow')
        op.warnings = [dict(is_warning=True, yaml_path='x', message='warning')]
        self.assertEqual(run(p,data,op)['finding'], 'wave.looker_branch_validation')

    def test_mixed_edit_and_changed_data_through_client(self):
        p, data = setup({'label':'same', 'sql':'id + 0'})
        op = Operator(p)
        op.branch_sql = 'SELECT id+0 FROM base'
        for value, expected in [(11,'sql_changed_same_rows'), (12,'DIFFERS')]:
            op.branch_value = value
            r = run(p,data,op)
            self.assertEqual(r['regression']['cases'][0]['verdict'], expected, r.get('finding'))
            self.assertEqual((r['regression']['plan_calls'],r['regression']['data_calls']),(2,3))
            self.assertEqual(r['status']=='blocked',value==12)
            self.assertNotIn('SELECT',json.dumps(r))
            self.assertNotIn('principal_ref',json.dumps(r))

    def test_private_request_and_population_drift(self):
        for key in ('mode','binding','prior'):
            p, data = setup({'sql':'x'})
            if key == 'mode':
                data['mode'] = 'qualified_host'
            if key == 'binding':
                data['requests']['one']['binding']['query']['filters']['base.id'] = 'wrong'
            if key == 'prior':
                del data['prior']['one']
            with self.assertRaises(ValueError):
                run(p,data,Operator(p))

    def test_access_manual_requires_authenticated_current_topic_scope(self):
        p,data = setup({'access_filters':[{'field':'base.id','user_attribute':'allowed'}]}, topic=True)
        for change in ('missing','wrong','expired','drift','unverified','ok'):
            op=Operator(p)
            original=op.policy
            def policy(ctx,impact):
                policy=original(ctx,impact)
                row=policy['access']['sales']
                if change == 'missing':
                    policy['access'].clear()
                if change == 'wrong':
                    row['topic']='another'
                if change == 'expired':
                    row['expires_on']='2020-01-01'
                if change == 'drift':
                    row['observed_scope_sha256']=digest('foreign')
                return policy
            op.policy=policy
            op.denied=change=='unverified'
            r=run(p,data,op)
            self.assertEqual(r['status']=='regression_verified', change=='ok', (change,r.get('finding')))
            if change!='ok':
                self.assertEqual(op.queries,[])
                continue
            self.assertNotIn(USER,json.dumps(r))
            self.assertEqual(r['regression']['governance']['access']['sales']['kind'],'manual')
            r['regression']['governance']['access'].clear()
            r.pop('receipt_sha256')
            r['receipt_sha256']=digest(r)
            with self.assertRaises(ValueError):
                W.verify_receipt(r,p)

    def test_changed_population_cannot_consume_a_previous_plan(self):
        p,data=setup({'sql':'id + 0'})
        op=Operator(p)
        resolve=op.resolve_population
        op.resolve_population=lambda b:dict(resolve(b), user_id=USER if op.queries else CONTROL)
        result=run(p,data,op)
        self.assertEqual(result['status'],'blocked')
        self.assertEqual(len(op.queries),1)
        self.assertEqual(result['regression']['data_calls'],0)

    def test_delegation_both_sides_and_negative_control(self):
        p,data=setup({'access_filters':[{'field':'base.id','user_attribute':'allowed'}]},topic=True)
        for key, identity, ok in [('organization',True,True),('organization',False,False),('user',True,False)]:
            op=Operator(p)
            op.scope=key
            op.access='restricted_plan'
            op.user_filter=identity
            r=run(p,data,op)
            self.assertEqual(r['status']=='regression_verified',ok,r.get('finding'))
            if ok:
                self.assertEqual(r['regression']['governance']['governance_plan_calls'],6)
                self.assertEqual([params['userId'] for params,_ in op.queries[:4]],[CONTROL,USER]*2)
                self.assertTrue(all('userId' not in body for _,body in op.queries))
                self.assertNotIn(USER,json.dumps(r))
            elif key=='user':
                self.assertFalse(op.queries)

    def test_identity_approval_is_bound_to_revision_environment_and_approved_ac1_probe(self):
        plan, data = setup({'access_filters':[{'field':'base.id'}]}, topic=True)
        for variant in ('valid', 'wrong_environment', 'wrong_revision', 'wrong_control', 'expired',
                        'not_approved', 'wrong_probe', 'unprotected', 'identical', 'wrong_parameters'):
            op = Operator(plan)
            op.access = 'restricted_plan'
            original = op.policy
            def policy(ctx, impact):
                value = original(ctx, impact)
                rule = value['access']['sales']
                rule.update(environment_connection_id='test-environment', main_revision=ctx['main_revision'],
                            branch_revision=ctx['branch_revision'])
                if variant == 'wrong_environment':
                    rule['environment_connection_id'] = 'different-environment'
                if variant == 'wrong_revision':
                    rule['branch_revision'] += 1
                if variant == 'expired':
                    rule.update(checked_on='2020-01-01', expires_on='2020-01-02')
                if variant == 'wrong_control':
                    rule['control_id'] = USER
                if variant == 'identical':
                    rule['expected']['branch']['control'] = stamp(RESTRICTED)
                if variant == 'wrong_probe':
                    value['cases']['one']['user_id'] = CONTROL
                if variant == 'unprotected':
                    value['cases']['one']['branch']['predicates'] = [['other=1']]
                if variant == 'wrong_parameters':
                    pin = _plan(dict(statements=[RESTRICTED], parameters=[dict(job={}, summary={'params':[9]})]))
                    rule['expected']['branch']['restricted'] = pin
                    value['cases']['one']['branch']['plan_sha256'] = pin
                return value
            op.policy = policy
            if variant == 'not_approved':
                op.verify_plan = lambda ctx, detail: None
            with self.subTest(variant=variant):
                receipt = run(plan, data, op)
                self.assertEqual(receipt['status']=='regression_verified', variant=='valid', receipt.get('finding'))
                self.assertTrue(all(body['planOnly'] for _,body in op.queries))
                if variant in ('wrong_environment','wrong_revision','wrong_control','expired','wrong_probe'):
                    self.assertEqual(op.queries, [])

    def test_replay_requires_current_approvals_unchanged_environment_and_bound_fingerprints(self):
        plan, data = setup({'access_filters':[{'field':'base.id'}]}, topic=True)
        for kind in ('manual', 'restricted_plan'):
            op = Operator(plan)
            op.access = kind
            receipt = run(plan, data, op)
            report = receipt['regression']
            context, proof = report['context'], report['governance']
            self.assertEqual(proof['access']['sales']['kind'], kind)
            def resume(ctx, env='test-environment'):
                client = LookerWaveClient(plan['target']['instance_url'],'model', api_profile='scoped',
                                          authorize=op.grant, principal_id='operator', connection_id='conn',
                                          environment_connection_id=env, transport=op.transport)
                return LookerWaveHost(plan, client, op, data).verify_restricted(ctx, proof)
            count = len(op.queries)
            self.assertTrue(resume(context))
            with self.assertRaisesRegex(ValueError, 'context_changed'):
                resume(dict(context, branch_revision=context['branch_revision']+1))
            with patch('looker_wave_host._today', return_value=datetime(2099,1,1).date()):
                with self.assertRaises(ValueError):
                    resume(context)
            with self.assertRaisesRegex(ValueError, 'restricted_delegation_unverified'):
                resume(context, env='wrong-environment')
            if kind == 'restricted_plan':
                op.verify_plan = lambda ctx, detail: None
            else:
                op.denied = True
            with self.assertRaises(ValueError):
                resume(context)
            self.assertEqual(len(op.queries), count)

    def test_missing_or_relabelled_dispatch_trace_never_proves_restricted_access(self):
        plan, data = setup({'access_filters':[{'field':'base.id'}]}, topic=True)
        original = LookerWaveClient.query
        for variant in ('missing','mode','principal','body'):
            op = Operator(plan)
            op.access = 'restricted_plan'
            def query(client, *args, **kwargs):
                value = original(client, *args, **kwargs)
                if kwargs.get('user_id') == USER:
                    if variant == 'missing':
                        del value['delegation']
                    elif variant == 'mode':
                        value['delegation']['mode'] = 'qualified_host'
                    else:
                        value['delegation'][variant+'_sha256'] = digest('unverified')
                return value
            with self.subTest(variant=variant), patch.object(LookerWaveClient,'query',query):
                self.assertEqual(run(plan, data, op)['status'], 'blocked')

    def test_missing_access_proof_blocks_original_merge_host(self):
        p,_=setup({'access_filters':[{'field':'base.id','user_attribute':'allowed'}]},topic=True)
        p['action']='build'
        host=F.branch(p)
        r=F.run(p,host)
        self.assertEqual(r['status'],'blocked')
        self.assertEqual(host.main,p['baseline'])
        self.assertFalse(host.queries)

    def test_separately_authorized_merge_rechecks_access_on_recovery(self):
        p,data=setup({'access_filters':[{'field':'base.id','user_attribute':'allowed'}]},topic=True)
        p['action']='build'
        release=F.branch(p)
        request=dict(p,action='merge')
        op=Operator(request)
        snapshot=release.validate_model
        release.validate_model=lambda t,b:dict(snapshot(t,b),errors=0,warnings=0,issues=[])
        def query(req, binding, timeout_seconds, user_id):
            value = release.looker_query(req,timeout_seconds=timeout_seconds)
            if user_id == USER:
                value.update(statements=[RESTRICTED],parameters=[{'job':{},'summary':{}}])
            return value
        release.query=query
        inventory=op.inventory
        def current(*a,**kw):
            return dict(inventory(*a,**kw),revision=release.main['revision'])
        op.inventory=current
        def attempt():
            host=LookerWaveHost(request, release, op, data, release_host=release)
            result=W.execute(request,host)
            W.verify_receipt(result,request)
            return result
        with self.assertRaisesRegex(ValueError, 'looker_host_action'):
            LookerWaveHost(request, release, op, data)
        first=attempt()
        self.assertEqual(first['status'],'merged_verified',first.get('finding'))
        self.assertEqual(attempt()['status'],'merged_verified')
        op.denied=True
        self.assertEqual(attempt()['status'],'blocked')
        op.denied=False
        op.store[first['regression']['checks_sha256']]['validation']['issues'].append('late warning')
        self.assertEqual(attempt()['status'],'blocked')
        self.assertEqual(sum(c['operation']=='merge_branch' for c in release.calls),1)

    def test_access_edits_and_removals_require_proof_before_planning(self):
        for after in ({'access_filters':[]}, {}, {'access_filters':[{'field':'base.other'}]}):
            plan,data=setup(after,topic=True)
            for k in ('authored','resolved'):
                plan['baseline'][k]['sales.topic']=json.dumps(
                    dict(joins={},base_view='base',access_filters=[{'field':'base.id'}]))
            op=Operator(plan)
            op.access='missing'
            self.assertEqual(run(plan,data,op)['status'],'blocked')
            self.assertFalse(op.queries)

    def test_governed_addition_requires_exact_plan_and_records_private_evidence(self):
        p,data=setup({})
        p['changes']=p['resolved_changes']={'base.view':'{"dimensions":{"id":{},"extra":{"hidden":true}}}'}
        request=data['requests']['one']
        query=request['binding']['query']
        query['fields']=['base.extra']
        request['query_proof']['target_request_sha256']=digest(dict(query=query,resultType='csv',formatResults=False))
        case=p['portfolio']['cases'][0]
        case['query_sha256']=digest(request['query_proof'])
        request['case_sha256']=digest(case)
        p['looker_regression']['bindings']['one'].update(fields=['base.extra'],case_sha256=digest(case))
        data['bindings']=deepcopy(p['looker_regression']['bindings'])
        data['portfolio']=deepcopy(p['portfolio'])
        op=Operator(p)
        for expected in (stamp('wrong'),stamp(RESTRICTED)):
            check = predicate('one')
            check['branch']['plan_sha256'] = expected
            op.policy=lambda ctx,impact:dict(context_sha256=ctx['sha256'],access={},new_names={
                'base.extra':[check]})
            r=run(p,data,op)
            self.assertEqual(r['status']=='regression_verified',expected==stamp(RESTRICTED))
            self.assertTrue(all(body['planOnly'] for _,body in op.queries))
        self.assertNotIn(RESTRICTED,json.dumps(r))
        self.assertEqual(r['regression']['data_calls'],0)
        self.assertEqual(r['regression']['governance']['governance_plan_calls'],2)


class PromotionOperator(Operator):
    def __init__(self, p, inputs, *, source=2, ordered=False):
        super().__init__(p)
        request = inputs['requests']['one']
        request['binding']['ordered'] = ordered
        self.saved = dict(request['binding']['query'], modelId='wb', limit=source)
        limits = dict(source_limit=source, target_limit=100, comparison_limit=101)
        self.approval = dict(limits, case_sha256=request['case_sha256'], document_id='first',
                             query_id='saved', workbook_model_id='wb', updated_at='version-1',
                             approver_ref='reviewer', signoff_note='old source cap', ordered=ordered,
                             cut_sha256=digest(['original', source]))
        p['looker_regression']['promotions'] = {'one': dict(limits, approval_sha256=digest(self.approval))}
        self.version = 'version-1'
        self.results = [[1,1,2.1234561], [1,2.1234562,1], [1,1,2.1234561]]

    def promotion_approval(self, pin):
        return self.approval

    def verify_supplement(self, evidence):
        return None if self.denied else digest(evidence)

    def transport(self, request, timeout):
        url = urlsplit(request.full_url)
        if url.path.endswith('/models') and url.query == 'modelId=wb':
            model = dict(id='wb', modelKind='WORKBOOK', connectionId='conn', baseModelId='model',
                         updatedAt=self.version)
            return 200, 'application/json', W.encoded(dict(records=[model], pageInfo={'hasNextPage':False}))
        if url.path.endswith('/documents/first/queries'):
            assert request.get_method() == 'GET' and not url.query
            return 200, 'application/json', W.encoded(dict(queries=[dict(id='saved', query=self.saved)]))
        status, mime, raw = super().transport(request, timeout)
        if mime == 'text/csv':
            raw = ('Count\r\n' + ''.join(str(v)+'\r\n' for v in self.results.pop(0))).encode()
        return status, mime, raw


class ScopedComparisonTests(unittest.TestCase):
    def test_promotion_always_compares_current_workbook_to_shared_only_even_with_equal_sql(self):
        for source, expected in ((2,'row_limit_lifted'), (100,'promotion_same_rows')):
            p, data = setup({'sql':'id + 0'})
            op = PromotionOperator(p, data, source=source)
            r = run(p, data, op)
            self.assertEqual(r['status'], 'regression_verified', r.get('finding'))
            report = r['regression']
            self.assertEqual(report['cases'][0]['verdict'], expected)
            self.assertEqual(report['data_calls'], 3)
            self.assertEqual([b['query']['modelId'] for _, b in op.queries], ['wb','model','wb','model','wb'])
            self.assertEqual([b.get('branchId') for _, b in op.queries], [None,'dev',None,'dev',None])
            self.assertTrue(all(b['query']['limit'] == 101 for _,b in op.queries))
            self.assertNotIn('old source cap', json.dumps(r))
            report['cases'][0]['verdict'] = 'same_sql'
            report['cases'][0]['evidence'] = report['cases'][0]['evidence'][:2]
            report['data_calls'] = 0
            with self.assertRaisesRegex(ValueError, 'promotion_evidence'):
                W.checked_looker_report(report, p)

    def test_promotion_losses_instability_rank_and_truncation_hold(self):
        for condition, verdict in (('rank','DIFFERS'), ('duplicate','DIFFERS'), ('total','DIFFERS'),
                                   ('repeat','noise_unstable_today'), ('capped','FAIL_BRANCH'),
                                   ('short_target','FAIL_BRANCH')):
            p, data = setup({'sql':'id + 0'})
            op = PromotionOperator(p, data, ordered=condition == 'rank')
            if condition == 'duplicate':
                op.results[1].pop()
            if condition == 'total':
                op.results[1][1] += 1
            if condition == 'repeat':
                op.results[2] = [4]
            if condition == 'capped':
                op.results = [[1]*101]*3
            if condition == 'short_target':
                op.results = [[1]*100]*3
            r = run(p, data, op)
            self.assertEqual(r['status'], 'blocked', condition)
            self.assertEqual(r['regression']['cases'][0]['verdict'], verdict, condition)

    def test_promotion_implicit_target_limit_requires_matching_population_and_cut(self):
        for limit, cut in ((100,True), (None,True), (100,False)):
            p, data = setup({'sql':'id + 0'})
            item = data['requests']['one']
            query = item['binding']['query']
            del query['limit']
            proof = item['query_proof']
            proof['target_request_sha256'] = digest(dict(query=query, resultType='csv', formatResults=False))
            case = p['portfolio']['cases'][0]
            case['query_sha256'] = digest(proof)
            item['case_sha256'] = p['looker_regression']['bindings']['one']['case_sha256'] = digest(case)
            data.update(portfolio=deepcopy(p['portfolio']), bindings=deepcopy(p['looker_regression']['bindings']))
            op = PromotionOperator(p, data)
            op.approval.update(effective_limit=100)
            if not cut:
                del op.approval['cut_sha256']
            p['looker_regression']['promotions']['one']['approval_sha256'] = digest(op.approval)
            if limit:
                resolve = op.resolve_population
                op.resolve_population = lambda b:dict(resolve(b), effective_limit=limit)
            result = run(p, data, op)
            self.assertEqual(result['status']=='regression_verified', bool(limit and cut), result.get('finding'))
            if not limit or not cut:
                self.assertFalse(op.queries)

    def test_promotion_stale_workbook_query_or_approval_never_executes(self):
        for condition in ('query','approval','workbook','revoked'):
            p, data = setup({'sql':'id + 0'})
            op = PromotionOperator(p, data)
            if condition == 'query':
                op.saved['filters'] = {'base.name':'drift'}
            if condition == 'approval':
                op.approval['comparison_limit'] = 500
            if condition == 'workbook':
                op.version = 'changed'
            op.denied = condition == 'revoked'
            self.assertEqual(run(p, data, op)['status'], 'blocked', condition)
            self.assertEqual(op.queries, [])

    def _broader(self, previous):
        p, data = setup({'sql':'id + 0'})
        scope = p['looker_regression']
        ids = ['one']
        for num in range(19):
            key = 'tile'+str(num)
            ids.append(key)
            case = dict(p['portfolio']['cases'][0], case_id=key)
            p['portfolio']['cases'].append(case)
            scope['bindings'][key] = dict(scope['bindings']['one'], fields=['base.name'],
                                           case_sha256=digest(case), tile_id=key)
            item = deepcopy(data['requests']['one'])
            item['binding']['query']['fields'] = ['base.name']
            item['query_proof']['target_request_sha256'] = digest(
                dict(query=item['binding']['query'],resultType='csv',formatResults=False))
            case['query_sha256'] = digest(item['query_proof'])
            item['case_sha256'] = scope['bindings'][key]['case_sha256'] = digest(case)
            data['requests'][key] = item
            data['prior'][key] = digest([key, 'prior'])
        data.update(portfolio=deepcopy(p['portfolio']), bindings=deepcopy(scope['bindings']))
        branch = deepcopy(p['baseline'])
        branch.update(revision=5, branch_id='dev')
        for layer in ('authored', 'resolved'):
            branch[layer].update(p['changes'])
        prior = dict(main_sha256=digest(p['baseline']), branch_sha256=digest(branch),
                     portfolio_sha256=digest(p['portfolio']), evidence_sha256=digest('passes'),
                     case_ids=ids[:previous])
        scope['topic_regression'] = dict(topics=['sales','other'], prior={'sales':prior})
        op = Operator(p)
        op.verify_supplement = digest
        saved = {}
        for key, item in data['requests'].items():
            saved[key] = dict(item['binding']['query'], modelId='workbook-'+key)
        def roster(keys):
            return {key:dict(case_sha256=data['requests'][key]['case_sha256'], document_id='doc-'+key,
                             workbook_model_id='workbook-'+key, query_id=key, updated_at='v1')
                    for key in keys}
        op.workbook_cases = roster
        transport = op.transport
        def workbook_transport(request, timeout):
            url = urlsplit(request.full_url)
            if url.path.endswith('/models') and url.query.startswith('modelId=workbook-'):
                model = dict(id=url.query.split('=')[1], modelKind='WORKBOOK', connectionId='conn',
                             baseModelId='model', updatedAt='v1')
                return 200, 'application/json', W.encoded(dict(records=[model], pageInfo={'hasNextPage':False}))
            if url.path.endswith('/queries'):
                key = url.path.split('/')[-2][4:]
                return 200, 'application/json', W.encoded(dict(queries=[dict(id=key, query=saved[key])]))
            return transport(request, timeout)
        op.transport = workbook_transport
        return p, data, op

    def test_prior_exception_strictly_above_85_per_topic_keeps_impacted_tiles(self):
        for previous, now in ((17,20),(18,1)):
            p, data, op = self._broader(previous)
            r = run(p, data, op)
            self.assertEqual(r['status'], 'regression_verified', r.get('finding'))
            report = r['regression']
            self.assertEqual(report['candidate_count'], now + 1)
            self.assertEqual([b['query']['modelId'] for _,b in op.queries[:2]], ['workbook-one']*2)
            self.assertEqual([b.get('branchId') for _,b in op.queries[:2]], [None, 'dev'])
            self.assertIn('one', report['candidates'])
            coverage = report['topic_coverage']
            self.assertEqual(coverage['sales'], dict(eligible=20, prior_verified=previous, verified_now=now,
                                                   exception_used=now == 1, verified=max(now,previous)))
            self.assertEqual(coverage['other']['verified_now'], 1)
            coverage['other']['verified_now'] = 999
            with self.assertRaisesRegex(ValueError, 'topic_coverage_changed'):
                W.checked_looker_report(report, p)

    def test_stale_unverified_or_cross_topic_prior_never_earns_credit(self):
        for field in ('main_sha256','branch_sha256','revoked','mixed'):
            p, data, op = self._broader(18)
            prior = p['looker_regression']['topic_regression']['prior']['sales']
            if field == 'mixed':
                prior['case_ids'].append('two')
                with self.assertRaisesRegex(ValueError, 'mixed_topic_prior'):
                    W.prepare(p)
                continue
            if field == 'revoked':
                op.verify_supplement = lambda _: None
            else:
                prior[field] = digest('stale')
            self.assertEqual(run(p,data,op)['status'], 'blocked')
            self.assertEqual(op.queries, [])

    def test_expensive_inventory_exhausts_the_same_deadline(self):
        from unittest.mock import patch
        p, data = setup({'sql':'id + 0'})
        op = Operator(p)
        clock = [0.0]
        p['looker_regression']['budget_seconds'] = 5
        inventory = op.inventory
        def slow(*args, **kwargs):
            clock[0] += 6
            return inventory(*args, **kwargs)
        op.inventory = slow
        with patch('time.monotonic', side_effect=lambda: clock[0]), patch(
                'looker_wave_client.monotonic', side_effect=lambda: clock[0]):
            receipt = run(p,data,op)
        self.assertEqual(receipt['status'], 'blocked')
        self.assertEqual(receipt['finding'], 'wave.looker_time_budget')
        self.assertEqual(receipt['wave_elapsed_ms'], 6000)
        self.assertEqual(op.queries, [])
