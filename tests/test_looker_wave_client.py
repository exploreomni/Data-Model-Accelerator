"""Offline wire fixtures only. No user profile, network, third party modules or tenant."""
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/data-model-accelerator/scripts'))
import looker_wave_client as C
from omni_wave_receipt import digest, encoded

ORIGIN = 'https://example.omniapp.co'
TARGET = dict(instance_url=ORIGIN, model_id='model', branch_id='dev')
MODEL = '/api/v1/models'
QUERY = '/api/v1/query/run'
VIEW = 'sales.view'
BRANCH = dict(id='dev', modelKind='BRANCH', name='wave-9', baseModelId='model',
              orgBranchId='org-dev', connectionId='connection', updatedAt='2020-12-21T00:00:00Z')
QUERY_BINDING = dict(query=dict(modelId='model', table='sales', join_paths_from_topic_name='sales',
                                fields=['sales.day', 'sales.id', 'sales.net'], filters={}),
                     columns=['Date', 'Store', 'Net sales'], numeric_fields=['Net sales'], ordered=False,
                     timezone='America/Chicago')
STREAM = [dict(jobs_submitted={'job': {}}),
          dict(job_id='job', status='COMPLETE', summary=dict(sql='SELECT ?', parameters=[7])),
          dict(remaining_job_ids=[], timed_out='false')]


def request(phase='plan', branch='dev'):
    return dict(target=dict(TARGET, branch_id=branch), phase=phase, planOnly=phase == 'plan',
                revision=3, context_sha256=digest('context'), case=dict(case_id='case'))


def stage(main, branch):
    return dict(TARGET, operation='branch_write', file=VIEW, yaml='{"hidden":true}',
                expected_snapshot_sha256=digest(branch), expected_main_sha256=digest(main))


def approval(operation, binding):
    return dict(operation=operation, binding_sha256=digest(binding), reference='permit', lead_ref='lead')


def proof(row):
    return dict(owner_wave_id='wave-9', creation_evidence_sha256=digest('created'),
                merge_evidence_sha256=digest('merged'), merged=True, drafts_clear=True,
                draft_count=0, draft_evidence_sha256=digest('no drafts'), created_name='wave-9',
                row_sha256=digest(row))


class Fixture:
    def __init__(self):
        self.calls = []
        self.shared = dict(id='model', baseModelId='schema', modelKind='SHARED',
                           connectionId='connection', branches=[deepcopy(BRANCH)])
        self.models = {'model': self.shared, 'dev': deepcopy(BRANCH),
                       'schema': dict(id='schema', modelKind='SCHEMA', connectionId='connection')}
        self.user = dict(keyScope='organization', user={'id': 'operator'},
                         rolesByModel={'model': dict(connectionId='connection', permissions=['QUERY'])})
        self.issues = []
        self.jobs = deepcopy(STREAM)
        self.csv = b'Date,Store,Net sales\r\n2026-08-14,0002,-320.0021\r\n'
        self.query_status = 200
        self.more = False
        self.revision_drift = False
        self.delete_confirmed = True

    def __call__(self, req, timeout):
        url = urlsplit(req.full_url)
        if (url.scheme + '://' + url.netloc != ORIGIN or timeout <= 0 or timeout > 30
                or req.has_header('Authorization')):
            raise AssertionError('untrusted test call')
        params = parse_qs(url.query)
        body = C.strict_json(req.data) if req.data else None
        method, path = req.get_method(), url.path
        self.calls.append((method, path, params, body))
        if path == '/api/v1/whoami':
            data = self.user
        elif path == MODEL and method == 'GET':
            data = dict(records=[self.models[params['modelId'][0]]],
                        pageInfo=dict(hasNextPage=self.more, nextCursor=None, totalRecords=1))
        elif path == MODEL and method == 'POST':
            data = dict(success=True, model=self.models['dev'])
        elif path == MODEL + '/model/validate':
            data = self.issues
        elif path.endswith('/yaml') and method == 'GET':
            resolved = params['fullyResolved'] == ['true']
            version = 4 if self.revision_drift and resolved else 3
            label = ('schema' if 'schema' in path else 'branch' if 'branchId' in params else 'main')
            data = dict(files={VIEW: label + (' effective' if resolved else '')},
                        checksums={VIEW: 'previous'}, version=version)
        elif path == MODEL + '/model/yaml' and method == 'POST':
            data = dict(success=True, fileName=body['fileName'])
        elif method == 'DELETE' and path == MODEL + '/model/branch/wave-9':
            if self.delete_confirmed:
                self.shared['branches'] = []
            data = dict(success=True)
        elif path == QUERY:
            if body.get('planOnly'):
                return self.query_status, 'text/ndjson', b'\n'.join(encoded(item) for item in self.jobs)
            return self.query_status, 'text/csv; charset=utf-8', self.csv
        else:
            raise AssertionError('unexpected request')
        return 200, 'application/json', encoded(data)


class ClientTests(unittest.TestCase):
    def setUp(self):
        # If a simulated request ever reaches live plumbing, fail before any I/O.
        for name in ('credentials', 'build_opener'):
            guard = patch.object(C, name, side_effect=AssertionError('unexpected live plumbing'))
            self.addCleanup(guard.stop)
            self.addCleanup(guard.start().assert_not_called)
        self.fixture = Fixture()
        self.grants = Mock(side_effect=approval)
        self.options = dict(api_profile='test', authorize=self.grants, principal_id='operator',
                            environment_connection_id='verified-environment',
                            connection_id='connection', transport=self.fixture)
        self.client = C.LookerWaveClient(ORIGIN, 'model', **self.options)

    def test_snapshot_scopes_authored_effective_and_schema(self):
        self.assertEqual(self.client.mode, 'simulation')
        value = self.client.read_snapshot(TARGET, 'dev')
        self.assertEqual(value, dict(TARGET, revision=3, authored={VIEW: 'branch'},
                                     resolved={VIEW: 'branch effective'}, schema={VIEW: 'schema effective'}))
        calls = self.fixture.calls
        self.assertEqual(calls[0][2], {'modelId': ['model']})
        self.assertEqual(calls[-3][2], dict(branchId=['dev'], mode=['combined'],
                                           fullyResolved=['false'], includeChecksums=['true']))
        self.assertNotIn('branchId', calls[-1][2])
        self.assertEqual(self.grants.call_count, len(calls))
        self.fixture.revision_drift = True
        with self.assertRaisesRegex(ValueError, 'revision_drift'):
            self.client.read_snapshot(TARGET, None)

    def test_validation_returns_private_raw_issues_but_never_passes_warnings(self):
        self.fixture.issues = [dict(is_warning=True, yaml_path=VIEW, message='private')]
        result = self.client.validate_model(TARGET, 'dev')
        self.assertEqual(result, dict(target=TARGET, errors=0, warnings=1, issues=self.fixture.issues,
                                      status='failed', evidence_sha256=digest(self.fixture.issues)))
        self.assertEqual(self.fixture.calls[-1][2], {'branchId': ['dev']})
        self.fixture.issues = []
        self.assertEqual(self.client.validate_model(TARGET, None)['status'], 'passed')
        self.assertEqual(self.fixture.calls[-1][2], {})
        self.fixture.issues = [dict(message='private')]
        with self.assertRaisesRegex(ValueError, 'invalid_validation'):
            self.client.validate_model(TARGET, None)

    def test_provision_and_stage_only_on_verified_branch(self):
        self.fixture.shared['branches'] = []
        self.assertEqual(self.client.create_branch('wave-9'), TARGET)
        self.assertEqual(self.fixture.calls[-2], ('POST', MODEL, {}, dict(baseModelId='model',
            modelKind='BRANCH', modelName='wave-9', connectionId='connection')))
        command = stage(self.client.read_snapshot(TARGET, None), self.client.read_snapshot(TARGET, 'dev'))
        self.client.stage_yaml(command)
        method, path, params, body = self.fixture.calls[-1]
        self.assertEqual((method, path, params), ('POST', MODEL + '/model/yaml', {}))
        self.assertEqual(body['branchId'], 'dev')
        self.assertEqual(body['previousChecksum'], 'previous')
        self.assertEqual(body['yaml'], command['yaml'])
        self.assertEqual([args.args[0] for args in self.grants.call_args_list if args.args[0] != 'read'],
                         ['create_branch', 'branch_write'])

    def test_foreign_or_ambiguous_branch_and_drift_refuse_before_mutation(self):
        for name in ('main', '../x', 'wave/4', 'wave-9', 'published'):
            with self.assertRaises(ValueError):
                self.client.create_branch(name)
        for branch in (None, 'main', 'model', 'dev', 'org-dev'):
            with self.assertRaises(ValueError):
                self.client.stage_yaml(dict(stage({}, {}), branch_id=branch))
        self.fixture.models['dev']['baseModelId'] = 'other'
        with self.assertRaisesRegex(ValueError, 'model_identity_mismatch'):
            self.client.validate_model(TARGET, 'dev')
        self.fixture.more = True
        with self.assertRaisesRegex(ValueError, 'inventory_incomplete'):
            self.client.branch_inventory(TARGET)
        self.assertTrue(all(call[0] == 'GET' for call in self.fixture.calls))

    def test_cleanup_needs_fresh_ownership_merge_draft_and_approval(self):
        for resolver in (None, lambda row: dict(proof(row), merged=False),
                         lambda row: dict(proof(row), drafts_clear=False), proof):
            client = C.LookerWaveClient(ORIGIN, 'model', branch_proof=resolver, **self.options)
            value = client.branch_inventory(TARGET)
            self.assertEqual(self.fixture.calls[-1][2]['include'], ['activeBranches'])
            command = dict(TARGET, operation='delete_merged_branch', expected_snapshot_sha256=digest(value),
                           expected_main_sha256=None)
            if resolver != proof:
                with self.assertRaisesRegex(ValueError, 'owned_merged'):
                    client.delete_branch(command)
                continue
            self.grants.side_effect = lambda op, b: False if op == 'delete_merged_branch' else approval(op, b)
            with self.assertRaisesRegex(ValueError, 'operation_grant'):
                client.delete_branch(command)
            self.grants.side_effect = lambda op, b: dict(approval(op, b), lead_ref=None)
            with self.assertRaisesRegex(ValueError, 'branch_lead_approval'):
                client.delete_branch(command)
            self.grants.side_effect = approval
            self.fixture.shared['branches'][0]['updatedAt'] = '2021-01-01T00:00:00Z'
            with self.assertRaisesRegex(ValueError, 'branch_inventory_changed'):
                client.delete_branch(command)
            command['expected_snapshot_sha256'] = digest(client.branch_inventory(TARGET))
            client.delete_branch(command)
        self.assertEqual([c for c in self.fixture.calls if c[0] != 'GET'],
                         [('DELETE', MODEL + '/model/branch/wave-9', {}, None)])

    def test_delegated_branch_and_main_plan_preserve_filters_and_user_query_string(self):
        for branch in ('dev', None):
            req = request(branch=branch)
            value = self.client.query(req, QUERY_BINDING, user_id='restricted', timeout_seconds=10)
            self.assertEqual(value['request_sha256'], digest(req))
            self.assertEqual(value['statements'], ['SELECT ?'])
            self.assertEqual(value['parameters'][0]['summary']['parameters'], [7])
            method, path, params, body = self.fixture.calls[-1]
            self.assertEqual((method, path, params), ('POST', QUERY, {'userId': ['restricted']}))
            expected = dict(query=QUERY_BINDING['query'], timezone='America/Chicago', planOnly=True,
                            environmentConnectionId='verified-environment')
            if branch:
                expected['branchId'] = branch
            self.assertEqual(body, expected)
            self.assertEqual(self.grants.call_args.args[0], 'plan')
            self.fixture.jobs[-1]['timed_out'] = False

    def test_sanitized_identity_trace_is_bound_to_principal_environment_revision_and_body(self):
        identifier = '10000000-0000-4000-8000-000000000001'
        trace, evidence = [], []
        for user, rev in [(identifier,3), ('control',3), (identifier,4)]:
            req = dict(request(), revision=rev)
            result = self.client.query(req, QUERY_BINDING, user_id=user, timeout_seconds=10)
            item = result['delegation']
            self.assertEqual(item, dict(mode='simulation', key_scope='organization', plan_only=True,
                             user_sha256=digest(user), environment_sha256=digest('verified-environment'),
                             principal_sha256=digest('operator'), connection_sha256=digest('connection'),
                             body_sha256=digest(self.fixture.calls[-1][3]), request_sha256=digest(req)))
            self.assertNotIn(user.encode(), encoded(item))
            self.assertNotIn(b'verified-environment', encoded(item))
            trace.append(item)
            evidence.append(result['evidence_sha256'])
        self.assertEqual(len({v['body_sha256'] for v in trace}), 1)
        self.assertEqual(len(set(evidence)), 3)

    def test_actual_delegated_dispatch_holds_on_dropped_parameters_or_body_rewrite(self):
        original = C.Request
        for tamper in ('drop', 'wrong_user', 'other_environment', 'other_branch', 'execute'):
            def rewrite(url, data, headers, method):
                if url.startswith(ORIGIN + QUERY):
                    if tamper == 'drop':
                        url = url.split('?')[0]
                    elif tamper == 'wrong_user':
                        url = ORIGIN + QUERY + '?userId=other'
                    else:
                        key = dict(other_environment='environmentConnectionId',
                                   other_branch='branchId', execute='planOnly')[tamper]
                        data = encoded({**C._json(data), key: False})
                return original(url, data=data, headers=headers, method=method)
            with self.subTest(tamper=tamper), patch.object(C, 'Request', side_effect=rewrite):
                with self.assertRaises(ValueError):
                    self.client.query(request(), QUERY_BINDING, user_id='restricted', timeout_seconds=10)
                self.assertFalse([method for method, *_ in self.fixture.calls if method == 'POST'])

    def test_dispatch_mutated_by_transport_cannot_certify_an_unchanged_response(self):
        def proxy(request, timeout):
            result = self.fixture(request, timeout)
            if request.get_method() == 'POST':
                request.full_url = ORIGIN + QUERY
            return result
        client = C.LookerWaveClient(ORIGIN, 'model', **dict(self.options, transport=proxy))
        with self.assertRaisesRegex(ValueError, 'delegation_dispatch_changed'):
            client.query(request(), QUERY_BINDING, user_id='restricted', timeout_seconds=10)

    def test_refuses_personal_delegation_and_overrides(self):
        unbound = C.LookerWaveClient(ORIGIN, 'model', **dict(self.options, environment_connection_id=None))
        with self.assertRaisesRegex(ValueError, 'delegated_environment_required'):
            unbound.query(request(), QUERY_BINDING, user_id='restricted', timeout_seconds=10)
        self.fixture.user['keyScope'] = 'user'
        with self.assertRaisesRegex(ValueError, 'organization_key'):
            self.client.query(request(), QUERY_BINDING, user_id='restricted', timeout_seconds=10)
        for forbidden in ('branchId', 'userId', 'cache', 'sql', 'environmentConnectionId'):
            binding = deepcopy(QUERY_BINDING)
            binding['query'][forbidden] = 'unapproved'
            with self.assertRaisesRegex(ValueError, 'unscoped_query'):
                self.client.query(request(), binding, timeout_seconds=10)
        with self.assertRaises(ValueError):
            self.client.query(request(), QUERY_BINDING, user_id='other&userId=third', timeout_seconds=10)
        binding = deepcopy(QUERY_BINDING)
        binding['query']['filters']['nested'] = [{'userId': 'other'}]
        with self.assertRaisesRegex(ValueError, 'unscoped_query'):
            self.client.query(request(), binding, timeout_seconds=10)
        self.assertTrue(all(c[0] == 'GET' for c in self.fixture.calls))

    def test_fresh_csv_without_planning_flags_or_rebuild(self):
        binding = dict(QUERY_BINDING, effective_limit=500)
        for phase in ('execute', 'repeat'):
            result = self.client.query(request(phase, None), binding, timeout_seconds=10)
            self.assertEqual(result['rows'], [{'Date': '2026-08-14', 'Store': '0002',
                                               'Net sales': Decimal('-320.0021')}])
            self.assertEqual(self.fixture.calls[-1][3], dict(query=binding['query'], timezone=binding['timezone'],
                             resultType='csv', formatResults=False, cache='SkipCache',
                             environmentConnectionId='verified-environment'))
            self.assertEqual(self.grants.call_args.args[0], 'execute')
        self.fixture.csv = b'\xef\xbb\xbfDate,Store,Net sales\n2026-08-14,"store, ""one""",100\n'
        self.assertEqual(self.client.query(request('execute'), binding, timeout_seconds=10)['rows'][0]['Store'],
                         'store, "one"')

    def test_ambiguous_csv_never_passes(self):
        with self.assertRaisesRegex(ValueError, 'typed_csv'):
            self.client.query(request('execute'), QUERY_BINDING, timeout_seconds=10)
        for bad in (b'x,0002,\n', b'x,0002,NaN\n', b'x,Total,4\n', b'x,0002,1,2\n', b'"\n',
                    b"x,'=x,1\n", b'x,null,1\n', b'x,1,2\nx,2,3\n', b'x,1,$3.20\n'):
            self.fixture.csv = b'Date,Store,Net sales\n' + bad
            with self.assertRaises(ValueError):
                self.client.query(request('execute'), dict(QUERY_BINDING, effective_limit=2), timeout_seconds=10)

    def test_incomplete_or_failed_job_never_passes_and_429_is_returned_once(self):
        for bad in (STREAM[:2], STREAM + [STREAM[-1]], [STREAM[0], STREAM[-1]],
                    [STREAM[0], dict(STREAM[1], status='FAILED'), STREAM[-1]],
                    [*STREAM[:2], dict(STREAM[-1], timed_out=0)],
                    [*STREAM[:2], dict(STREAM[-1], remaining_job_ids=['job'])]):
            self.fixture.jobs = bad
            with self.assertRaises(ValueError):
                self.client.query(request(), QUERY_BINDING, timeout_seconds=10)
        self.fixture.calls.clear()
        self.fixture.query_status = 429
        self.assertEqual(self.client.query(request(), QUERY_BINDING, timeout_seconds=10),
                         {'request_sha256': digest(request()), 'http_status': 429})
        self.assertEqual(sum(c[0] == 'POST' for c in self.fixture.calls), 1)

    def test_read_session_can_never_plan_or_write(self):
        client = C.LookerWaveClient(ORIGIN, 'model', profile_reader=Mock(identity_check=False), **self.options)
        with self.assertRaisesRegex(ValueError, 'read_grant_is_read_only'):
            client.query(request(), QUERY_BINDING, timeout_seconds=10)
        self.assertTrue(all(c[0] == 'GET' for c in self.fixture.calls))

    def test_grants_never_cross_operations_or_delegate_by_replay(self):
        saved = {}

        def replay(op, binding):
            if op == 'read':
                return approval(op, binding)
            return saved.setdefault('first', approval(op, binding))

        self.grants.side_effect = replay
        self.client.query(request(), QUERY_BINDING, user_id='one', timeout_seconds=10)
        with self.assertRaisesRegex(ValueError, 'operation_grant'):
            self.client.query(request(), QUERY_BINDING, user_id='two', timeout_seconds=10)
        with self.assertRaisesRegex(ValueError, 'operation_grant'):
            self.client.query(request('execute'), dict(QUERY_BINDING, effective_limit=500),
                              user_id='one', timeout_seconds=10)
        self.assertEqual(sum(c[0] == 'POST' for c in self.fixture.calls), 1)

    def test_private_profile_rotation_stops_dispatch_and_redirects_are_disabled(self):
        # Exercise the production request builder with both profile and TLS I/O replaced.
        fake_reply = Mock(status=200)
        fake_reply.headers = Mock()
        fake_reply.headers.get_content_type.return_value = 'application/json'
        fake_reply.headers.get.return_value = None
        fake_reply.read.return_value = encoded(self.fixture.user)
        with patch.object(C, 'credentials', side_effect=[{'OMNI_API_TOKEN': 'sample-one'},
                                                        {'OMNI_API_TOKEN': 'sample-two'}]) as reader, \
             patch.object(C, 'build_opener') as build:
            opener = build.return_value
            opener.open.return_value.__enter__.return_value = fake_reply
            client = C.LookerWaveClient(ORIGIN, 'model', **dict(self.options, transport=None))
            proxy, https, redirects = build.call_args.args
            self.assertEqual(proxy.proxies, {})
            self.assertIsNone(redirects.redirect_request(None, None, 302, '', {}, 'https://untrusted.invalid'))
            self.assertTrue(https._context.check_hostname)
            with self.assertRaisesRegex(ValueError, 'transport_unavailable'):
                client.query(request(), QUERY_BINDING, user_id='restricted', timeout_seconds=10)
            reader.assert_called_with('omni', 'test', ORIGIN)
            self.assertEqual(reader.call_count, 2)
            self.assertEqual(opener.open.call_count, 1)
            self.assertEqual(opener.open.call_args.args[0].full_url, ORIGIN + '/api/v1/whoami?modelId=model')

    def test_low_level_routes_cannot_write_main_or_merge(self):
        for op, method, path, body in [
            ('read', 'POST', QUERY, {}),
            ('plan', 'POST', QUERY, {'resultType': 'csv'}),
            ('branch_write', 'POST', MODEL + '/model/yaml', {}),
            ('merge_branch', 'POST', MODEL + '/model/merge', {'branchId': 'dev'}),
            ('create_branch', 'POST', MODEL, {'modelKind': 'SHARED'}),
            ('delete_merged_branch', 'DELETE', MODEL + '/model/branch/main', None),
        ]:
            with self.assertRaises(ValueError):
                self.client._send(op, method, path, body=body)
        self.assertEqual(self.fixture.calls, [])
        self.grants.assert_not_called()

    def test_rejects_ambient_authority_foreign_origins_and_raw_errors(self):
        for origin in ('http://test.omniapp.co', ORIGIN + '.invalid', ORIGIN + ':443', ORIGIN + '/other'):
            with self.assertRaises(ValueError):
                C.LookerWaveClient(origin, 'model', **self.options)
        self.grants.side_effect = lambda op, b: approval(op, {})
        with self.assertRaisesRegex(ValueError, 'operation_grant'):
            self.client.validate_model(TARGET, 'dev')
        self.assertEqual(self.fixture.calls, [])
        self.grants.side_effect = approval
        self.options['transport'] = Mock(side_effect=RuntimeError('sensitive provider payload'))
        client = C.LookerWaveClient(ORIGIN, 'model', **self.options)
        with self.assertRaisesRegex(ValueError, '^wave.transport_unavailable$'):
            client.validate_model(TARGET, 'dev')


if __name__ == '__main__':
    unittest.main()
