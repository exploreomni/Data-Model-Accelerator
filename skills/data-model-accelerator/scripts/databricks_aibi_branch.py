"""Private AI/BI model preparation for explicit, verified table dimension gaps.

The trusted host verifies signed evidence using independently provisioned
issuers. It owns the private ledger, conditional creation, rollback material,
resource authorization and observations. No network client or general model
writer is loaded here. A branch remains isolated pending independent review.
"""
from copy import deepcopy
import importlib.util
from pathlib import Path
import re
import time


_spec = importlib.util.spec_from_file_location('databricks_aibi_access',
                                              Path(__file__).with_name('databricks_aibi_access.py'))
access = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(access)
pilot = access.pilot
gate = pilot._local('omni_wave_receipt')
build = pilot._local('databricks_aibi_build')
digest, pin, text, need = pilot.digest, pilot._pin, pilot._text, pilot._need
STEPS = dict(access.STEPS,
             reuse_model='Keep the existing model and continue the private review.',
             model_review_required='Ask the model owner to resolve the outstanding mappings and access evidence.',
             branch_available='Review the exact additions, affected queries and recovery plan with the model owner.',
             qualification_required='Verify the read-only pilot and the separate approval for this exact operation.',
             branch_pending='Resume the saved branch check to reconcile the original request before considering any change.',
             branch_absent='No original request was found. Review the private branch plan before continuing.',
             branch_changed='Keep the current work. Refresh the affected source and model evidence with the owner.',
             branch_held='Keep the private branch isolated. Review the affected queries and access evidence.',
             branch_checked='Review the isolated branch with the model owner. Promotion requires a separate decision.',
             branch_rehearsed='Review the synthetic results. A connected check still needs independent qualification.')
_ACTIONS = ('branch_status', 'prepare_branch', 'resume_branch')
_ROLES = ('allowed', 'restricted', 'denied', 'missing_attribute')


def _name(value):
    return text(value) and re.fullmatch('[a-zA-Z_][a-zA-Z0-9_]{0,126}', value) is not None


def _addition(mapping, dependency, semantic, inventory, placements, target):
    """Accept only direct table columns consumed by the confirmed dashboard."""
    aid, dataset = mapping['asset_id'], mapping['dataset_id']
    need(mapping['kind'] == 'dimension' and mapping['status'] == 'blocked'
         and dependency['kind'] == 'table' and len(dependency['relations']) == 1
         and not dependency['unresolved'] and not semantic['joins']
         and not semantic['access']['masks'], 'unsupported_gap')
    table, = semantic['tables']
    table_id = dependency['relations'][0]['table_id']
    need(table['table_id'] == table_id, 'different_table')
    source_id = mapping['source_id']
    field, = [f for f in semantic['fields'] if digest(f) == mapping['definition']['field_sha256']]
    column = field['expression']
    need(_name(column) and _name(field['id']) and field['aggregation'] == 'none', 'direct_dimension_required')
    actual, = [c for c in table['columns'] if c['name'].casefold() == column.casefold()]
    need(actual['name'] == column and 'mask' not in actual and actual['type_text'] == field['data_type'],
         'different_column')
    view = inventory['tables'][table_id]
    need(view.keys() == {'view_id', 'fields', 'mapped_columns', 'consumers'}
         and _name(view['view_id']) and all(gate.names(view[k]) for k in ('fields', 'mapped_columns', 'consumers')),
         'existing_view_required')
    # The same underlying column or definition already in the model needs a reuse review.
    need(column.casefold() not in {v.casefold() for v in view['mapped_columns']}
         and not any(r['definition'] == mapping['definition'] for r in target['definitions']),
         'review_existing_definition')
    name = 'aibi_' + digest([table_id, column])[:20]
    tid = view['view_id'] + '.' + name
    need(name not in {v.casefold() for v in view['fields']}
         and not any(tid.casefold() == r['target_id'].casefold() for r in target['definitions']), 'name_conflict')
    selected = [digest([aid, p['placement_id'], q['query_id'], q['query_sha256']])
                for p in placements if p['asset_id'] == aid for q in p['queries']
                if q['dataset_id'] == dataset and any(f['id'] == field['id'] for f in q['fields'])]
    need(selected, 'unreferenced_gap')
    consumers = sorted(set(selected) | {digest([view['view_id'], c]) for c in view['consumers']})
    return dict(source_id=source_id, target_id=tid, table_id=table_id, column=column,
                definition_sha256=digest(mapping['definition']), hidden=True, consumers=consumers)


def plan(current):
    """Recompute both original pins locally. No model change is authorized by a plan."""
    inputs = current['inputs']
    options = dict(tracker=current.get('tracker'), config=current.get('config'))
    wave = pilot.wave(*inputs, **options)
    report = pilot.review(current['wave_sha256'], *inputs, **options)
    need(digest(report) == current['report_sha256'] == digest(current['report']), 'changed_review')
    recap = pilot.resume(report, current['report_sha256'], current['wave_sha256'], *inputs, **options)
    base = dict(schema='databricks-aibi-model-branch.v1', wave_sha256=current['wave_sha256'],
                report_sha256=current['report_sha256'], **pilot.OFFLINE)
    if recap['status'] == 'review_candidates':
        return dict(base, status='reuse_model')
    gaps = {r['source_id']: r for r in report['proposals']}
    need(0 < len(gaps) == len(report['proposals']) <= 64
         and set(report['blockers']) == {'target_mapping_missing:' + k for k in gaps}
         and all(r['kind'] == 'dimension' and r['action'] == 'review_shared_definition' for r in gaps.values())
         and all(r['status'] == 'reuse_candidate' or r['source_id'] in gaps for r in report['mappings']),
         'unresolved_model_or_access')
    _, _, semantic, target, _ = inputs
    inventory = target['branch_inventory']
    need(inventory.keys() == {'coverage', 'tables', 'owner_id', 'rollback_sha256'}
         and inventory['coverage'] == 'complete' and type(inventory['tables']) is dict
         and text(inventory['owner_id']) and pin(inventory['rollback_sha256'])
         and text(target['account_id']) and text(target['origin']) and text(target['revision'])
         and pin(target['revision_sha256']), 'model_inventory_required')
    branch = 'aibi-private-' + digest(base)[:24]
    gate.checked_target(dict(instance_url=target['origin'], model_id=wave['model_id'], branch_id=branch))
    main = dict(account_id=target['account_id'], origin=target['origin'], model_id=wave['model_id'],
                revision=target['revision'], revision_sha256=target['revision_sha256'],
                inventory_sha256=digest(inventory), owner_id=inventory['owner_id'], source_sha256=wave['source_sha256'])
    deps = {(r['asset_id'], r['dataset_id']): r for r in report['dependencies']}
    facts = {(r['asset_id'], r['dataset_id']): r for r in semantic['datasets']}
    additions, controls = [], {}
    for item in report['mappings']:
        if item['source_id'] not in gaps:
            continue
        key = item['asset_id'], item['dataset_id']
        addition = _addition(item, deps[key], facts[key], inventory, report['placements'], target)
        additions.append(addition)
        rule, = [r for r in target['access'] if r['source_id'] == deps[key]['source_id'] + '/access']
        controls[addition['source_id']] = {role: rule['checks'][role]['subject'] for role in _ROLES}
    need(len(gaps) == len(additions) == len({a['target_id'] for a in additions}), 'ambiguous_gap')
    need(sum(len(a['consumers']) for a in additions) <= 2048, 'split_oversized_scope')
    return dict(base, status='branch_available', main=main, branch=branch, private=True, additions=additions,
                controls=controls, rollback_sha256=inventory['rollback_sha256'])


def _check_validation(record, candidate, request):
    """Verify each impacted tile and downstream consumer against its approved source."""
    expected = {(a['source_id'], cid) for a in candidate['additions'] for cid in a['consumers']}
    need(type(record) is dict and record.keys() == {'request_sha256', 'errors', 'warnings', 'checks'}
         and record['request_sha256'] == digest(request) and record['errors'] == [] and record['warnings'] == []
         and type(record['checks']) is list and len(record['checks']) == len(expected), 'validation_required')
    for row in record['checks']:
        key = row['source_id'], row['consumer_sha256']
        need(key in expected and set(row['roles']) == set(_ROLES), 'coverage_required')
        expected.remove(key)
        for role, check in row['roles'].items():
            count = check['source_rows']
            need(check['subject'] == candidate['controls'][key[0]][role]
                 and type(count) is int and type(check['branch_rows']) is int and count == check['branch_rows']
                 and (count == 0 if role in ('denied', 'missing_attribute') else count > 0)
                 and pin(check['source_sha256']) and check['source_sha256'] == check['branch_sha256']
                 and pin(check['source_policy_sha256'])
                 and check['source_policy_sha256'] == check['branch_policy_sha256'], 'affected_query_changed')
        allowed = row['roles']['allowed']
        restricted = row['roles']['restricted']
        if restricted['source_rows'] == allowed['source_rows'] == 1:
            # A single aggregate row gives no evidence of the population it covers.
            # Require independent, bounded sets of opaque cohort pins on both sides.
            for result in (allowed, restricted):
                cohort = result.get('source_population')
                need(type(cohort) is list and 0 < len(cohort) <= 2048 and all(map(pin, cohort))
                     and cohort == sorted(set(cohort)) and cohort == result.get('branch_population'),
                     'population_required')
            need(set(restricted['source_population']) < set(allowed['source_population']), 'access_changed')
        else:
            need(restricted['source_rows'] < allowed['source_rows'], 'access_changed')
    need(not expected, 'coverage_required')


class _Run:
    """Only an explicit prepare action can reserve and conditionally create one private branch."""
    def __init__(self, context, host, action):
        self.host, self.action = host, action
        self.context = context
        self.mode, self.plan = self._current()
        self.key = dict(mode=self.mode, request_sha256=digest([self.mode, self.plan]))
        self.authority = None

    def _current(self):
        result = access.invoke(self.host.read_databricks_aibi_branch, dict(context=self.context, offline=True))
        current = result['current']
        need(result.keys() == {'mode', 'current'} and result['mode'] in ('rehearsal', 'connected')
             and self.context == dict(current['inputs'][0], wave_sha256=current['wave_sha256'],
                                      report_sha256=current['report_sha256']), 'different_context')
        return result['mode'], plan(current)

    def _qualification(self):
        basis = dict(**self.key, main=self.plan['main'], wave_sha256=self.plan['wave_sha256'],
                     report_sha256=self.plan['report_sha256'])
        try:
            return build._qualification(self.host, basis)
        except (Exception, KeyboardInterrupt):
            raise access.Hold('qualification_required') from None

    def _verify(self):
        """An independent verifier checks the two signed records outside the agent process."""
        auth = self.authority
        access.require(auth['phase4_sha256'] == self._qualification(), 'qualification_required')
        check = dict(**self.key, action=self.action, grant=auth)
        if self.mode == 'connected':
            verifier = getattr(self.host, 'verify_databricks_aibi_branch_signatures', None)
            access.require(callable(verifier), 'qualification_required')
            proof = access.invoke(verifier, check)
            access.require(proof == dict(current=True, revoked=False, verified_sha256=digest(check))
                           and proof['current'] is True and proof['revoked'] is False, 'qualification_required')
        access.require(time.time() < auth['expires_at'], 'qualification_required')

    def _authorize(self):
        scope = dict(**self.key, action=self.action, plan=self.plan, phase4_sha256=self._qualification())
        auth = access.invoke(self.host.authorize_databricks_aibi_branch, scope)
        access.require(auth.keys() == {'approved', 'revoked', 'expires_at', 'scope_sha256', 'approval_sha256',
                                       'phase4_sha256', 'decision_sha256', 'actor'}
                       and auth['approved'] is True and auth['revoked'] is False
                       and text(auth['actor']) and type(auth['expires_at']) is int and auth['scope_sha256'] == digest(scope)
                       and auth['phase4_sha256'] == scope['phase4_sha256']
                       and all(pin(auth[k]) for k in ('approval_sha256', 'decision_sha256'))
                       and len({auth['approval_sha256'], auth['phase4_sha256'], auth['decision_sha256']}) == 3,
                       'qualification_required')
        self.authority = auth
        self.request = dict(**self.key, action=self.action, grant_sha256=digest(auth), branch=self.plan['branch'])
        self._verify()

    def _state(self, reserved=False):
        self._verify()
        record = access.invoke(self.host.read_databricks_aibi_branch_state, self.request)
        access.require(record.keys() == {'state', 'main', 'branch', 'intent_sha256'}
                       and digest(record['main']) == digest(self.plan['main']), 'branch_changed')
        state = record['state']
        if reserved:
            access.require(state == 'reserved' and record['intent_sha256'] == self.key['request_sha256']
                           and record['branch'] is None, 'branch_changed')
            return None
        if state == 'absent':
            access.require(record['intent_sha256'] is None and record['branch'] is None, 'branch_changed')
            return None
        access.require(record['intent_sha256'] == self.key['request_sha256'], 'branch_changed')
        access.require(state == 'created', 'branch_pending')
        branch = record['branch']
        access.require(type(branch) is dict and text(branch.get('revision'))
                       and digest(branch) == digest(dict(name=self.plan['branch'], private=True,
                            main=self.plan['main'], revision=branch['revision'], additions=self.plan['additions'],
                            rollback_sha256=self.plan['rollback_sha256'])), 'branch_changed')
        return branch

    def execute(self):
        status = self.plan['status']
        if status == 'reuse_model':
            return access.reply(status, STEPS)
        summary = dict(mode=self.mode, additions=len(self.plan['additions']),
                       consumers=sum(len(row['consumers']) for row in self.plan['additions']),
                       request_sha256=self.key['request_sha256'])
        if self.action == 'branch_status':
            return access.reply(status, STEPS, **summary)
        access.require(callable(getattr(self.host, 'check_databricks_aibi_branch', None)), 'reader_required')
        self._authorize()
        branch = self._state()
        if branch is None:
            if self.action == 'resume_branch':
                return access.reply('branch_absent', STEPS)
            access.require(self.action == 'prepare_branch', 'qualification_required')
            submit = (self.host.rehearse_databricks_aibi_branch_once if self.mode == 'rehearsal'
                      else self.host.prepare_databricks_aibi_branch_once)
            access.require(callable(submit), 'reader_required')
            command = dict(**self.request, operation='create_private_branch', expected_absent=True,
                           main=self.plan['main'], additions=self.plan['additions'],
                           rollback_sha256=self.plan['rollback_sha256'])
            try:
                reservation = access.invoke(self.host.reserve_databricks_aibi_branch, command)
                access.require(reservation == dict(state='reserved', intent_sha256=self.key['request_sha256']),
                               'branch_pending')
                access.require(self._current() == (self.mode, self.plan), 'branch_changed')
                self._state(reserved=True)
                self._verify()
                # The authenticated host atomically verifies the live main, private
                # absence, single-use reservation and current grant before writing.
                access.invoke(submit, command)
            except (Exception, KeyboardInterrupt):
                # A lost response can never authorize a second submission.
                pass
            branch = self._state()
            access.require(branch is not None, 'branch_pending')
        self._verify()
        check = dict(**self.request, branch_sha256=digest(branch), controls=self.plan['controls'],
                     consumers=[dict(source_id=a['source_id'], ids=a['consumers']) for a in self.plan['additions']],
                     saved_only=self.action == 'resume_branch')
        try:
            validation = access.invoke(self.host.check_databricks_aibi_branch, check)
            _check_validation(validation, self.plan, check)
        except (Exception, KeyboardInterrupt):
            raise access.Hold('branch_held') from None
        access.require(self._current() == (self.mode, self.plan) and self._state() == branch, 'branch_changed')
        self._verify()
        status = 'branch_checked' if self.mode == 'connected' else 'branch_rehearsed'
        return access.reply(status, STEPS, **summary, readback_sha256=digest(branch),
                            validation_sha256=digest(validation))


def _run(context, host, action):
    try:
        return _Run(context, host, action).execute()
    except access.Hold as error:
        return access.reply(str(error), STEPS)
    except (Exception, KeyboardInterrupt):
        return access.reply('model_review_required', STEPS)


def actions(context, host):
    """Opt in only with a confirmed coordinator context and both independent pins."""
    if (not callable(getattr(host, 'read_databricks_aibi_branch', None)) or type(context) is not dict
            or set(context) != {'mode', 'source_platform', 'method', 'treatment', 'source_version', 'selection',
                                'coordinator', 'destination', 'engagement_id', 'scope_sha256', 'instance', 'model_id',
                                'wave_sha256', 'report_sha256'}
            or context['source_platform'] != 'databricks_aibi' or context['mode'] != 'migration'
            or context['method'] != 'accelerator' or context['treatment'] != 'preserve'
            or context['source_version'] != 'draft' or context['selection'] not in ('selected', 'batch')
            or context['coordinator'] not in ('oaa', 'dma') or context['destination'] not in ('app', 'dashboard', 'multiple')
            or not all(text(context[k]) for k in ('engagement_id', 'instance', 'model_id'))
            or not all(pin(context[k]) for k in ('scope_sha256', 'wave_sha256', 'report_sha256'))):
        return {}
    active = deepcopy(context)

    def bind(name):
        return lambda: _run(active, host, name)

    return {'databricks_aibi_' + name: bind(name) for name in _ACTIONS}
