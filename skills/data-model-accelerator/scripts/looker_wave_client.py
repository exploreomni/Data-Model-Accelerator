"""Narrow, operator-authorized Omni transport for Looker migration waves.

Only the trusted host supplies authority and evidence. No CLI, environment token,
merge, retry or implicit cleanup. SQL, rows and raw validation are private inputs
to the host, never public receipts. An injected transport never sees a profile.
"""
import csv
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from hmac import compare_digest
import io
import math
import re
import ssl
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import HTTPSHandler, HTTPRedirectHandler, ProxyHandler, Request, build_opener

from api_setup import credentials
import looker_branch_audit as branches
from omni_migration_wave import model_path, snapshot, strict_json
from omni_wave_receipt import checked_target, digest, encoded, hashed, ident, need


_MAX_BYTES = 32 * 1024 * 1024
_RUN = '/api/v1/query/run'
_MODELS = '/api/v1/models'


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _json(raw):
    try:
        return strict_json(raw.decode('utf-8'))
    except (ValueError, RecursionError):
        raise ValueError('wave.invalid_response') from None


def _plan(raw):
    lines = raw.splitlines()
    need(3 <= len(lines) <= 102, 'invalid_plan_stream')
    header, *jobs, footer = [_json(line) for line in lines]
    need(all(type(record) is dict for record in [header, *jobs, footer])
         and type(header.get('jobs_submitted')) is dict
         and footer.get('remaining_job_ids') == []
         and (footer.get('timed_out') is False or footer.get('timed_out') == 'false'),
         'incomplete_plan')
    outstanding = set(header['jobs_submitted'])
    statements, parameters = [], []
    for job in jobs:
        key, summary = job.get('job_id'), job.get('summary')
        need(ident(key) and key in outstanding and job.get('status') == 'COMPLETE'
             and type(summary) is dict and type(summary.get('sql')) is str
             and bool(summary['sql'].strip()) and 'error' not in job, 'incomplete_plan_job')
        outstanding.remove(key)
        statements.append(summary['sql'])
        parameters.append({part: {k: v for k, v in obj.items()
                                   if k in ('parameters', 'params', 'bindings', 'sqlParameters')}
                           for part, obj in [('job', job), ('summary', summary)]})
    need(not outstanding, 'missing_plan_job')
    return {'statements': statements, 'parameters': parameters}


def _check_query_tree(value, depth=0):
    """No request-level routing, delegation or execution flags in the saved query."""
    need(depth < 64, 'query_nesting')
    if type(value) is dict:
        for key, item in value.items():
            need(type(key) is str, 'query_key')
            field = key.lower().replace('_', '')
            need(field not in ('userid', 'branchid', 'cache', 'planonly', 'resulttype', 'formatresults',
                               'environmentconnectionid', 'userattributes', 'completiononly', 'createworkbook')
                 and (field != 'modelid' or (depth == 0 and key == 'modelId')), 'unscoped_query')
            _check_query_tree(item, depth + 1)
    elif type(value) is list:
        for item in value:
            _check_query_tree(item, depth + 1)


def _rows(raw, binding, limit):
    """CSV is lossy. Hold ambiguous nulls, totals, formula escapes and caps."""
    columns, measures = binding['columns'], binding['numeric_fields']
    numeric = set(measures)
    result = []
    try:
        reader = csv.reader(io.StringIO(raw.decode('utf-8-sig'), newline=''), strict=True)
        need(next(reader, None) == columns, 'csv_header')
        for values in reader:
            need(len(values) == len(columns) and len(result) + 1 < limit, 'csv_truncated_or_capped')
            row = {}
            for field, value in zip(columns, values):
                need(value and '\0' not in value and value.casefold() not in ('null', 'total')
                     and not re.match(r"'[=+@\t\r-]", value), 'ambiguous_csv_cell')
                if field in numeric:
                    need(len(value) <= 128 and re.fullmatch(r'-?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?', value),
                         'invalid_csv_measure')
                    value = Decimal(value)
                    need(value.is_finite() and -1000 <= value.adjusted() <= 1000, 'invalid_csv_measure')
                row[field] = value
            result.append(row)
    except (csv.Error, UnicodeError, InvalidOperation):
        raise ValueError('wave.invalid_csv') from None
    return {'rows': result, 'numeric_fields': measures, 'ordered': binding['ordered']}


def _delegated_request(request, origin, user, payload):
    # Check the actual HTTP object on both sides of dispatch. A query-string
    # rewrite must never be able to reuse the approved pre-serialization pin.
    selector = _RUN + '?userId=' + quote(user, safe='')
    need(request.get_method() == 'POST' and request.full_url == origin + selector
         and request.selector == selector and request.data == payload, 'delegation_dispatch_changed')


def _safe_name(value):
    need(type(value) is str and re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]{0,127}', value)
         and value.casefold() not in ('main', 'default', 'published'), 'unsafe_branch_name')


class LookerWaveClient:
    """A trusted authorization callback binds every call, including identity reads.

    authorize(operation, binding) must return an operation, the exact binding_sha256
    and a grant reference. It must authenticate current operator consent independently.
    A guided read session, when provided, is strictly GET-only.
    """

    def __init__(self, instance_url, model_id, *, api_profile, authorize, principal_id,
                 connection_id, profile_reader=None, transport=None, branch_proof=None,
                 environment_connection_id=None):
        need(type(instance_url) is str and re.fullmatch(
            r'https://[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.omniapp\.co', instance_url)
            and type(api_profile) is str and re.fullmatch('[a-z][a-z0-9_-]{0,47}', api_profile)
            and all(ident(i) for i in (model_id, principal_id, connection_id))
            and (environment_connection_id is None or ident(environment_connection_id))
            and callable(authorize) and (transport is None or callable(transport))
            and (branch_proof is None or callable(branch_proof)), 'invalid_client_binding')
        self.instance_url, self.model_id = instance_url, model_id
        self.principal_id, self.connection_id = principal_id, connection_id
        self.environment_connection_id = environment_connection_id
        self._profile, self._reader, self._authorize = api_profile, profile_reader, authorize
        self._transport, self._proof = transport, branch_proof
        self._profile_pin = None
        self.wave_deadline = None
        self._model_path = _MODELS + '/' + model_id
        self._opener = None if transport is not None else build_opener(
            ProxyHandler({}), HTTPSHandler(context=ssl.create_default_context()), _NoRedirect())

    @property
    def mode(self):
        return 'simulation' if self._transport is not None else 'qualified_host'

    def _target(self, target):
        need(checked_target(target)['instance_url'] == self.instance_url
             and target['model_id'] == self.model_id, 'wrong_model')
        return target

    def _send(self, operation, method, path, *, params=None, body=None, deadline=None, context=None, delegated_user=None):
        if self.wave_deadline is not None:
            deadline = min(self.wave_deadline, deadline) if deadline is not None else self.wave_deadline
        need(deadline is None or monotonic() < deadline, 'looker_time_budget')
        need(self._reader is None or (method == 'GET' and self._reader.identity_check is False),
             'read_grant_is_read_only')
        if operation == 'read':
            need(method == 'GET' and body is None and (path in ('/api/v1/whoami', _MODELS)
                 or re.fullmatch(r'/api/v1/models/[a-zA-Z0-9_][a-zA-Z0-9_.:-]*/(yaml|validate)', path)),
                 'invalid_read_route')
        elif operation == 'read_promotion':
            need(method == 'GET' and body is None and params is None and self._reader is None
                 and re.fullmatch(r'/api/v1/documents/[a-zA-Z0-9_][a-zA-Z0-9_.:-]*/queries', path),
                 'invalid_promotion_route')
        elif operation == 'list_wave_documents':
            need(method == 'GET' and body is None and path == '/api/v1/documents'
                 and type(params) is dict and set(params) <= {'folderId','pageSize','cursor'}
                 and ident(params.get('folderId')) and params.get('pageSize') == 100, 'invalid_document_route')
        elif operation in ('plan', 'execute'):
            need(method == 'POST' and path == _RUN and type(body) is dict
                 and (body.get('planOnly') is True if operation == 'plan'
                      else 'planOnly' not in body and body.get('cache') == 'SkipCache'), 'invalid_query_route')
            need(params == ({'userId': delegated_user} if delegated_user is not None else None),
                 'delegation_dispatch_changed')
            if delegated_user is not None:
                need(ident(delegated_user) and self.environment_connection_id is not None
                     and body.get('environmentConnectionId') == self.environment_connection_id
                     and body.get('branchId') == context['request']['target']['branch_id']
                     and context['request']['planOnly'] is (operation == 'plan'), 'delegation_scope_changed')
        elif operation == 'branch_write':
            need(method == 'POST' and path == self._model_path + '/yaml' and type(body) is dict
                 and checked_target({'instance_url': self.instance_url, 'model_id': self.model_id,
                                     'branch_id': body.get('branchId')}), 'invalid_stage_route')
        elif operation == 'create_branch':
            need(method == 'POST' and path == _MODELS and type(body) is dict and body.get('modelKind') == 'BRANCH'
                 and body.get('baseModelId') == self.model_id, 'invalid_create_route')
        elif operation == 'delete_merged_branch':
            need(method == 'DELETE' and path.startswith(self._model_path + '/branch/'), 'invalid_cleanup_route')
            _safe_name(path[len(self._model_path + '/branch/'):])
        else:
            raise ValueError('wave.invalid_operation')
        url = self.instance_url + path + ('?' + urlencode(params) if params else '')
        data = None if body is None else encoded(body)
        need(data is None or len(data) <= _MAX_BYTES, 'request_size')
        binding = {'mode': self.mode, 'operation': operation, 'method': method, 'path': path,
                   'instance_url': self.instance_url, 'model_id': self.model_id,
                   'principal_id': self.principal_id, 'connection_id': self.connection_id,
                   'environment_connection_id': self.environment_connection_id,
                   'api_profile': self._profile, 'params_sha256': digest(params), 'body_sha256': digest(body),
                   'context_sha256': digest(context)}
        pin = digest(binding)
        try:
            grant = self._authorize(operation, binding)
        except Exception:
            raise ValueError('wave.grant_unavailable') from None
        need(type(grant) is dict and grant.get('operation') == operation and grant.get('binding_sha256') == pin
             and ident(grant.get('reference')), 'operation_grant_required')
        if operation == 'delete_merged_branch':
            need(ident(grant.get('lead_ref')), 'branch_lead_approval_required')
        headers = {'Accept': 'application/json, text/ndjson, application/x-ndjson, text/csv'}
        if data is not None:
            headers['Content-Type'] = 'application/json'
        try:
            if self._transport is None:
                read = self._reader.credentials if self._reader is not None else credentials
                token = read('omni', self._profile, self.instance_url)['OMNI_API_TOKEN']
                if not re.fullmatch(r'[!-~]{1,8192}', token):
                    raise ValueError
                # Never dispatch under credentials different from those we verified.
                pin = sha256(token.encode()).digest()
                if self._profile_pin is None:
                    self._profile_pin = pin
                if not compare_digest(self._profile_pin, pin):
                    raise ValueError
                headers['Authorization'] = 'Bearer ' + token
            request = Request(url, data=data, headers=headers, method=method)
            if delegated_user is not None:
                _delegated_request(request, self.instance_url, delegated_user, data)
            timeout = min(30, deadline - monotonic()) if deadline is not None else 30
            if timeout <= 0:
                raise TimeoutError
            if self._transport is not None:
                status, content_type, raw = self._transport(request, timeout)
            else:
                with self._opener.open(request, timeout=timeout) as reply:
                    status, content_type = reply.status, reply.headers.get_content_type()
                    raw = reply.read(_MAX_BYTES + 1)
                    if reply.headers.get('Content-Length') is not None and len(raw) != int(reply.headers['Content-Length']):
                        raise ValueError
        except HTTPError as exc:
            status, content_type, raw = exc.code, '', b''
            exc.close()
        except Exception:
            raise ValueError('wave.transport_unavailable') from None
        need(deadline is None or monotonic() < deadline, 'looker_time_budget')
        if delegated_user is not None:
            _delegated_request(request, self.instance_url, delegated_user, data)
        need(type(raw) is bytes and len(raw) <= _MAX_BYTES and type(content_type) is str
             and type(status) is int, 'invalid_response')
        if status == 429 and operation in ('plan', 'execute'):
            return status, raw
        expected = {'plan': ('text/ndjson', 'application/x-ndjson'),
                    'execute': ('text/csv', 'application/csv')}.get(operation, ('application/json',))
        need(status == 200 and content_type.split(';')[0].lower() in expected, 'request_unconfirmed')
        return status, raw

    def _get(self, path, params=None, deadline=None):
        return _json(self._send('read', 'GET', path, params=params, deadline=deadline)[1])

    def _model(self, model_id, kind, *, inventory=False, deadline=None):
        params = {'modelId': model_id}
        if inventory:
            params['include'] = 'activeBranches'
        data = self._get(_MODELS, params, deadline)
        need(type(data) is dict and type(data.get('records')) is list and len(data['records']) == 1
             and type(data.get('pageInfo')) is dict and data['pageInfo'].get('hasNextPage') is False
             and data['pageInfo'].get('nextCursor') is None and data['pageInfo'].get('totalRecords', 1) == 1,
             'model_inventory_incomplete')
        model = data['records'][0]
        need(type(model) is dict and model.get('id') == model_id and model.get('modelKind') == kind
             and model.get('deletedAt') is None and model.get('connectionId') == self.connection_id
             and (kind != 'BRANCH' or model.get('baseModelId') == self.model_id), 'model_identity_mismatch')
        return model

    def _verify(self, branch=None, *, delegated=False, deadline=None, inventory=False):
        identity = self._get('/api/v1/whoami', {'modelId': self.model_id}, deadline)
        need(type(identity) is dict and type(identity.get('user')) is dict
             and identity['user'].get('id') == self.principal_id and identity.get('rolesByModelTruncated', False) is False
             and type(identity.get('rolesByModel')) is dict and identity.get('keyScope') in ('organization', 'user'),
             'identity_unverified')
        role = identity['rolesByModel'].get(self.model_id)
        need(type(role) is dict and role.get('connectionId') == self.connection_id
             and type(role.get('permissions')) is list and all(type(p) is str for p in role['permissions']),
             'wrong_connection')
        need(not delegated or identity['keyScope'] == 'organization', 'organization_key_required')
        shared = self._model(self.model_id, 'SHARED', inventory=inventory, deadline=deadline)
        if branch is not None:
            self._model(branch, 'BRANCH', deadline=deadline)
        return shared

    def _yaml(self, model, branch=None, resolved=False):
        params = {'mode': 'combined', 'fullyResolved': 'true' if resolved else 'false', 'includeChecksums': 'true'}
        if branch is not None:
            params['branchId'] = branch
        values = self._get(_MODELS + '/' + model + '/yaml', params)
        need(type(values) is dict and type(values.get('files')) is dict and type(values.get('checksums')) is dict
             and values['files'].keys() == values['checksums'].keys() and type(values.get('version')) is int
             and values['version'] >= 0 and all(type(v) is str and v for v in values['checksums'].values()),
             'yaml_response_incomplete')
        return values

    def _capture(self, target, branch):
        need(branch in (None, self._target(target)['branch_id']), 'wrong_branch')
        schema_id = self._verify(branch).get('baseModelId')
        need(ident(schema_id) and schema_id not in (self.model_id, branch), 'invalid_schema')
        self._model(schema_id, 'SCHEMA')
        authored = self._yaml(self.model_id, branch)
        effective = self._yaml(self.model_id, branch, True)
        schema = self._yaml(schema_id, resolved=True)
        need(authored['version'] == effective['version'], 'revision_drift')
        value = dict(target, branch_id=branch, revision=authored['version'], authored=authored['files'],
                     resolved=effective['files'], schema=schema['files'])
        return snapshot(value, target, branch), authored['checksums']

    def read_snapshot(self, target, branch):
        return self._capture(target, branch)[0]

    def validate_model(self, target, branch):
        need(branch in (None, self._target(target)['branch_id']), 'wrong_branch')
        self._verify(branch)
        issues = self._get(self._model_path + '/validate', {'branchId': branch} if branch else None)
        need(type(issues) is list and len(issues) <= 1000 and all(
            type(row) is dict and type(row.get('is_warning')) is bool and type(row.get('message')) is str
            and type(row.get('yaml_path')) is str for row in issues), 'invalid_validation')
        warnings = sum(row['is_warning'] for row in issues)
        return {'target': dict(target, branch_id=branch), 'issues': issues, 'warnings': warnings,
                'errors': len(issues) - warnings, 'status': 'failed' if issues else 'passed',
                'evidence_sha256': digest(issues)}

    def document_page(self, target, folder_id, cursor=None):
        """One explicitly authorized migration folder. Never request an organization-wide list."""
        self._target(target)
        need(ident(folder_id) and (cursor is None or type(cursor) is str and 0 < len(cursor) <= 4096),
             'manifest_folder_required')
        self._verify(target['branch_id'])
        params = dict(folderId=folder_id, pageSize=100)
        if cursor is not None:
            params['cursor'] = cursor
        page = _json(self._send('list_wave_documents', 'GET', '/api/v1/documents',
                                params=params, context=target)[1])
        info = page['pageInfo']
        records = page['records']
        more = info['hasNextPage']
        following = info.get('nextCursor')
        need(type(more) is bool and type(records) is list and 0 < len(records) <= 100
             and type(info['totalRecords']) is int and info['totalRecords'] >= len(records)
             and (type(following) is str and 0 < len(following) <= 4096 and following != cursor
                  if more else following is None), 'manifest_incomplete')
        docs = []
        for item in records:
            need(item['connectionId'] == self.connection_id and item['folder']['id'] == folder_id
                 and ident(item['identifier']) and item['deleted'] is False and item['hasDashboard'] is True
                 and type(item['updatedAt']) is str and item['updatedAt'], 'manifest_document_scope')
            docs.append(dict(document_id=item['identifier'], updatedAt=item['updatedAt'],
                             metadata_sha256=digest(item)))
        return dict(documents=docs, next_cursor=following, total=info['totalRecords'])

    def active_branch_inventory(self):
        # modelId selects a single record. Its branches array is embedded.
        # _model rejects every contradictory page or remaining cursor.
        current = self._verify(inventory=True)
        return branches.inventory(dict(instance_url=self.instance_url, model_id=self.model_id, branch_id=None),
                                  self.connection_id, current.get('branches'), self._proof)

    def branch_inventory(self, target):
        self._target(target)
        return self.active_branch_inventory()

    def audit_branches(self):
        """A private read-only report, independent of provisioning and cleanup."""
        return branches.audit(self.active_branch_inventory(), self.mode)

    def create_branch(self, name):
        _safe_name(name)
        shared = self._verify(inventory=True)
        need(type(shared.get('branches')) is list and all(type(row) is dict and type(row.get('name')) is str
             and row['name'].casefold() != name.casefold() for row in shared['branches']), 'branch_not_new')
        body = {'baseModelId': self.model_id, 'connectionId': self.connection_id, 'modelKind': 'BRANCH', 'modelName': name}
        reply = _json(self._send('create_branch', 'POST', _MODELS, body=body)[1])
        need(type(reply) is dict and reply.get('success') is True and type(reply.get('model')) is dict
             and reply['model'].get('name') == name and reply['model'].get('modelKind') == 'BRANCH',
             'unconfirmed_branch')
        target = checked_target({'instance_url': self.instance_url, 'model_id': self.model_id,
                                 'branch_id': reply['model'].get('id')})
        current = self._model(target['branch_id'], 'BRANCH')
        need(current.get('name') == name, 'branch_name_mismatch')
        return target

    def _command(self, command, action):
        keys = {'operation', 'instance_url', 'model_id', 'branch_id', 'expected_snapshot_sha256', 'expected_main_sha256'}
        if action == 'branch_write':
            keys |= {'file', 'yaml'}
        need(type(command) is dict and set(command) == keys and command['operation'] == action, 'invalid_command')
        return self._target({k: command[k] for k in ('instance_url', 'model_id', 'branch_id')})

    def stage_yaml(self, command):
        target = self._command(command, 'branch_write')
        name, raw = model_path(command['file']), command['yaml']
        need(type(raw) is str and raw.strip() and len(raw.encode()) <= 8 * 1024 * 1024, 'yaml_required')
        need(digest(self.read_snapshot(target, None)) == command['expected_main_sha256'], 'main_changed')
        branch, checksums = self._capture(target, target['branch_id'])
        need(digest(branch) == command['expected_snapshot_sha256'], 'branch_changed')
        body = {'fileName': name, 'yaml': raw, 'branchId': target['branch_id'], 'mode': 'combined',
                'fullyResolved': False, 'commitMessage': 'Stage reviewed Looker migration changes'}
        if name in checksums:
            body['previousChecksum'] = checksums[name]
        reply = _json(self._send('branch_write', 'POST', self._model_path + '/yaml', body=body, context=command)[1])
        need(type(reply) is dict and reply.get('success') is True and reply.get('fileName') == name, 'unconfirmed_write')
        # omni_migration_wave.execute independently reconciles all files, including unknown outcomes.
        return digest(reply)

    def delete_branch(self, command):
        target = self._command(command, 'delete_merged_branch')
        inventory = self.branch_inventory(target)
        need(command['expected_main_sha256'] is None and digest(inventory) == command['expected_snapshot_sha256'],
             'branch_inventory_changed')
        branch = next((row for row in inventory['branches'] if row['id'] == target['branch_id']), None)
        report = branches.audit(inventory, self.mode)
        need(branch and any(row['branch_id'] == branch['id'] and not row['holds'] for row in report['branches']),
             'owned_merged_branch_required')
        _safe_name(branch['name'])
        reply = _json(self._send('delete_merged_branch', 'DELETE', self._model_path + '/branch/' + branch['name'],
                                 context=command)[1])
        need(type(reply) is dict and reply.get('success') is True, 'unconfirmed_cleanup')
        after = self.branch_inventory(target)
        need(after['branches'] == [row for row in inventory['branches'] if row['id'] != target['branch_id']],
             'cleanup_readback')
        return digest(reply)

    def _workbook_query(self, q, branch, approval, deadline, *, promotion):
        # The only permitted differences are the verified workbook identity
        # and an approved equal cap. Never replay arbitrary supplied SQL.
        doc, workbook = approval['document_id'], approval['workbook_model_id']
        need(ident(doc) and ident(workbook) and workbook not in (self.model_id, branch)
             and ident(approval['query_id']), 'workbook_scope')
        if promotion:
            need(q.get('limit', approval.get('effective_limit')) == approval['target_limit']
                 and all(type(approval[k]) is int for k in ('source_limit', 'target_limit', 'comparison_limit'))
                 and 0 < approval['source_limit'] <= approval['target_limit'] <= approval['comparison_limit'] <= 1000000,
                 'promotion_scope')
        model = self._model(workbook, 'WORKBOOK', deadline=deadline)
        need(model.get('baseModelId') == self.model_id and model.get('updatedAt') == approval['updated_at']
             and type(model.get('updatedAt')) is str and model['updatedAt'], 'workbook_drift')
        raw = self._send('read_promotion', 'GET', '/api/v1/documents/' + doc + '/queries',
                         deadline=deadline, context=approval)[1]
        saved = _json(raw)['queries']
        need(type(saved) is list and all(type(row) is dict for row in saved), 'promotion_inventory')
        matched = [row.get('query') for row in saved if row.get('id') == approval['query_id']]
        original = dict(q, modelId=workbook)
        if promotion:
            original['limit'] = approval['source_limit']
        need(encoded(matched) == encoded([original]), 'promotion_query_drift')
        if not promotion:
            return original
        return dict(q, modelId=self.model_id if branch else workbook, limit=approval['comparison_limit'])

    def query(self, request, binding, *, timeout_seconds, user_id=None):
        need(type(timeout_seconds) in (float, int) and math.isfinite(timeout_seconds) and timeout_seconds > 0,
             'timeout_required')
        deadline = monotonic() + timeout_seconds
        need(type(request) is dict and type(request.get('target')) is dict and hashed(request.get('context_sha256'))
             and request.get('phase') in ('plan', 'execute', 'repeat')
             and request.get('planOnly') is (request['phase'] == 'plan'), 'query_request')
        target = request['target']
        need(set(target) == {'instance_url', 'model_id', 'branch_id'} and target['instance_url'] == self.instance_url
             and target['model_id'] == self.model_id, 'wrong_model')
        branch = target['branch_id']
        if branch is not None:
            self._target(target)
        need(user_id is None or (ident(user_id) and user_id.casefold() != self.principal_id.casefold()), 'invalid_delegation')
        need(type(binding) is dict and type(binding.get('query')) is dict and type(binding.get('timezone')) is str
             and re.fullmatch(r'[A-Za-z0-9_+/-]{1,80}', binding['timezone']), 'query_binding')
        q = binding['query']
        need(q.get('modelId') == self.model_id and type(q.get('fields')) is list and q['fields']
             and type(q.get('table')) is str and q['table'] and 'sql' not in q and 'query' not in q, 'unscoped_query')
        _check_query_tree(q)
        if 'promotion' in binding or 'workbook' in binding:
            need(not ('promotion' in binding and 'workbook' in binding), 'workbook_scope')
            self._verify(branch, delegated=user_id is not None, deadline=deadline)
            item = binding['promotion'] if 'promotion' in binding else binding['workbook']
            q = self._workbook_query(q, branch, item, deadline, promotion='promotion' in binding)
        body = {'query': q, 'timezone': binding['timezone']}
        if self.environment_connection_id is not None:
            body['environmentConnectionId'] = self.environment_connection_id
        elif user_id is not None:
            # Delegation may select a different connection. Require a reviewed
            # environment for the control and restricted plans alike.
            raise ValueError('wave.delegated_environment_required')
        if branch is not None:
            body['branchId'] = branch
        if request['planOnly']:
            body['planOnly'] = True
        else:
            limits = [obj[key] for obj, key in ((q, 'limit'), (binding, 'effective_limit')) if key in obj]
            need(limits and all(type(n) is int and 0 < n <= 1000000 for n in limits) and type(binding.get('ordered')) is bool
                 and type(binding.get('columns')) is list and binding['columns']
                 and all(type(col) is str and col.strip() for col in binding['columns'])
                 and len(binding['columns']) == len(set(binding['columns']))
                 and type(binding.get('numeric_fields')) is list
                 and all(type(col) is str and col in binding['columns'] for col in binding['numeric_fields'])
                 and len(binding['numeric_fields']) == len(set(binding['numeric_fields'])),
                 'typed_csv_binding_required')
            body.update(cache='SkipCache', resultType='csv', formatResults=False)
        self._verify(branch, delegated=user_id is not None, deadline=deadline)
        operation = 'plan' if request['planOnly'] else 'execute'
        status, raw = self._send(operation, 'POST', _RUN, params={'userId': user_id} if user_id else None,
                                 body=body, deadline=deadline, context={'request': request, 'binding': binding},
                                 delegated_user=user_id)
        result = {'request_sha256': digest(request), 'http_status': status}
        if status == 429:
            return result
        values = _plan(raw) if request['planOnly'] else _rows(raw, binding, min(limits))
        evidence = sha256(raw).hexdigest()
        if 'promotion' in binding and not request['planOnly']:
            need(len(values['rows']) < binding['promotion']['target_limit'], 'promotion_target_cap')
        if 'promotion' in binding or 'workbook' in binding:
            evidence = digest([request, binding, body, evidence])
        if user_id is not None and request['planOnly']:
            # Identity was verified via whoami for this dispatch. Retain hashes
            # only. The host also requires an independent, differing plan pair.
            result['delegation'] = dict(mode=self.mode, key_scope='organization', plan_only=True,
                user_sha256=digest(user_id), environment_sha256=digest(self.environment_connection_id),
                principal_sha256=digest(self.principal_id), connection_sha256=digest(self.connection_id),
                body_sha256=digest(body), request_sha256=digest(request))
            evidence = digest([result['delegation'], evidence])
        return dict(result, **values, complete=True, evidence_sha256=evidence)
