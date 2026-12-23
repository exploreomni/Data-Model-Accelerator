"""Read-only guided comparison for an existing Looker dashboard migration.

Construct inside the signed-in host. Only the reviewed host owns the active
project, trusted observations, review UI and private journal. No file/CLI
authority, ambient credentials, peer discovery, mutations or release adapter.
"""
from collections import Counter
from copy import deepcopy
from functools import partial
import time

import api_setup
import omni_migration_wave as wave
from looker_wave_client import LookerWaveClient
from looker_wave_host import LookerWaveHost
from looker_wave_index import LookerWaveIndex
from omni_wave_receipt import checked_target, digest, hashed, ident, need, looker_selection, names


_LEVEL = {'read': 'metadata', 'list_wave_documents': 'metadata',
          'plan': 'plans', 'execute': 'rows'}
_ASK = {
    'metadata': 'Can the migration lead confirm the selected account, branch, dashboard list and policy for metadata checks?',
    'plans': 'May I compare the generated SQL for this scope? This step does not run data queries.',
    'rows': 'The SQL changed. May I compare results on main and the branch, then repeat main within the displayed limits?',
}
_BLOCK = 'I could not verify the saved scope or evidence. Refresh the project’s approved comparison records and try again.'


def _answer(step, message, **fields):
    return dict(next_action=step, message=message, authorizes_write=False,
                authorizes_read=False, release_approved=False, **fields)


def _current(record):
    now = time.time()
    return (type(record) is dict and type(record.get('expires_at')) is int
            and type(record.get('issued_at')) is int
            and record['issued_at'] <= now < record['expires_at'])


class _SessionExpired(ValueError):
    """A saved project needs a fresh host session, independently of its grants."""


def _require_session(project):
    if type(project.get('expires_at')) is int and project['expires_at'] <= time.time():
        raise _SessionExpired()
    need(_current(project), 'invalid_session')


def capture_roster(vault, registration, baseline, folder_id, documents, populations):
    """Index independent, authenticated workbook observations for lead review.

    Only the trusted capture service supplies these observations. A matching
    digest cannot establish their origin, completeness, permissions or freshness.
    """
    inputs = registration['inputs']
    target = dict(inputs['target'])
    need(ident(folder_id) and wave.snapshot(baseline, target, None) == baseline
         and set(populations) == set(inputs['requests']), 'capture_scope')
    mapping, bindings = {}, {}
    branch = None
    for case in inputs['portfolio']['cases']:
        key = case['case_id']
        bindings.setdefault(case['dashboard_id'], {})[key] = inputs['bindings'][key]
    for record in documents:
        item = deepcopy(record)
        doc, dashboard = item['document_id'], item['dashboard_id']
        branch = branch or checked_target(item['target'])
        need(item['target'] == branch and ident(doc) and doc not in mapping and dashboard in bindings
             and dict(branch, branch_id=None) == target
             and item['bindings'] == bindings.pop(dashboard)
             and type(item['workbook_revision']) is int and item['workbook_revision'] >= 0
             and names(item['workbook_names']) and item['updatedAt'], 'capture_binding')
        pin = digest(item)
        vault.record('document', pin, item)
        mapping[doc] = dict(dashboard_id=dashboard, version_sha256=pin, updatedAt=item['updatedAt'],
                            workbook_revision=item['workbook_revision'])
    need(not bindings, 'capture_incomplete')
    roster = dict(target=branch, folder_id=folder_id, inputs_sha256=digest(inputs), baseline_sha256=digest(baseline),
                  mapping=mapping, populations=deepcopy(populations))
    key = digest(roster)
    vault.record('roster', key, roster)
    need(vault.read('roster', key) == roster, 'capture_unconfirmed')
    return key


def _registration(project, source, mode):
    import migration_routing
    target = checked_target(project['target'])
    route = project['migration_route']
    migration_routing.validate(route)
    need(route['model_id'] == target['model_id'] and route['target_origin'] == target['instance_url']
         and route['coordinator_id'] == project['engagement_id'], 'saved_route_changed')
    need(project['mode'] == mode and ident(project['engagement_id']) and ident(project['wave_id'])
         and all(ident(project[k]) for k in ('principal_id', 'connection_id', 'environment_connection_id',
                                           'lead_ref', 'credential_revision'))
         and all(hashed(project[k]) for k in ('baseline_sha256', 'roster_sha256', 'policy_sha256')),
         'saved_scope')
    api_setup.public_profile_reference('omni', project['api_profile'], target['instance_url'])
    registered = source(target=dict(target), wave_id=project['wave_id'], mode=mode)
    inputs = registered['inputs']
    scope = wave.checked_looker_scope(registered['looker_regression'], registered['portfolio'])
    need(scope['full_sweep'] is False and scope['sample_size'] == 3
         and not {'promotions', 'topic_regression'}.intersection(scope)
         and inputs['mode'] == mode and inputs['target'] == dict(target, branch_id=None)
         and inputs['portfolio'] == registered['portfolio'] and inputs['bindings'] == scope['bindings']
         and set(inputs['prior']) == set(inputs['requests']) == set(scope['bindings']),
         'saved_roster')
    return registered


def _plan(project, client, registered, budget):
    """Compute the diff from fresh readbacks. Never accept an action from a project file."""
    target = project['target']
    main = client.read_snapshot(target, None)
    need(digest(main) == project['baseline_sha256'], 'main_changed_since_baseline')
    branch = client.read_snapshot(target, target['branch_id'])
    need(branch['schema'] == main['schema']
         and all(main[k].keys() <= branch[k].keys() for k in ('authored', 'resolved')), 'unsupported_file_removal')
    paths = {p for k in ('authored', 'resolved') for p,v in branch[k].items() if main[k].get(p) != v}
    need(paths and paths <= branch['authored'].keys(), 'unsupported_or_empty_change')
    return dict(kind='omni_migration_wave', schema_version=1, action='regress',
                target=target, wave_id=project['wave_id'], baseline=main,
                changes={p:branch['authored'][p] for p in sorted(paths)},
                resolved_changes={p:branch['resolved'][p] for p in sorted(paths)},
                new_files=sorted(paths - main['resolved'].keys()),
                portfolio=registered['portfolio'],
                looker_regression=dict(registered['looker_regression'], budget_seconds=budget)), digest(branch)


class _Operator:
    """Adapt authenticated host records to the existing wave contract, for one action."""

    def __init__(self, vault, project, registration, index):
        self.vault, self.project, self.wave_index = vault, project, index
        self.inputs = registration['inputs']
        self.pin = digest(self.inputs)
        self.roster = deepcopy(vault.read('roster', project['roster_sha256']))
        self.rules = deepcopy(vault.read('policy', project['policy_sha256']))
        need(digest(self.roster) == project['roster_sha256'] and digest(self.rules) == project['policy_sha256']
             and self.roster['inputs_sha256'] == self.pin and self.roster['target'] == project['target']
             and ident(self.roster['folder_id'])
             and self.roster['baseline_sha256'] == project['baseline_sha256']
             and set(self.roster['populations']) == set(self.inputs['requests']), 'independent_roster')
        self.mapping = self.roster['mapping']
        need(len(self.mapping) == len(self.inputs['portfolio']['dashboard_ids'])
             and {r['dashboard_id'] for r in self.mapping.values()} == set(self.inputs['portfolio']['dashboard_ids'])
             and all(ident(k) and hashed(v['version_sha256']) and v['updatedAt']
                     for k,v in self.mapping.items()), 'incomplete_roster')
        self.limits = self.rules['limits']
        need(set(self.limits) == {'seconds', 'plans', 'rows', 'metadata'}
             and all(type(n) is int and n >= 0 for n in self.limits.values())
             and 0 < self.limits['seconds'] <= 3600 and self.limits['metadata'] > 0, 'invalid_limits')
        self.deadline = time.monotonic() + self.limits['seconds']
        self.calls = Counter()
        self.probe_keys = {}
        self.evidence = {}
        self.pending = None
        self.branch = None
        self.bindings = {}
        for key,item in self.inputs['requests'].items():
            self.bindings[digest(dict(case_sha256=item['case_sha256'], scope_sha256=item['scope_sha256'],
                                      principal_ref=item['principal_ref'], target=project['target']))] = key

    def set_wave_deadline(self, deadline):
        self.deadline = min(self.deadline, deadline)

    def scope(self, permission):
        p = self.project
        fields = ('mode', 'engagement_id', 'target', 'principal_id', 'connection_id',
                  'environment_connection_id', 'api_profile', 'credential_revision', 'lead_ref',
                  'roster_sha256', 'policy_sha256', 'baseline_sha256', 'wave_id')
        scope = dict(kind='looker_branch_review.v1', permission=permission, limits=self.limits,
                     route_sha256=digest(p['migration_route']),
                     **{k:p[k] for k in fields})
        if permission == 'rows':
            need(hashed(self.branch), 'branch_required')
            scope['branch_sha256'] = self.branch
        return deepcopy(scope)

    def current(self):
        need(time.monotonic() < self.deadline and _current(self.project)
             and self.vault.read('project', 'active') == self.project, 'session_changed')

    def approval(self, permission):
        self.current()
        scope = self.scope(permission)
        key = digest(scope)
        grant = self.vault.read('approval', key)
        if not (_current(grant) and grant.get('scope_sha256') == key
                and grant.get('reviewer_ref') == self.project['lead_ref']
                and ident(grant.get('reference')) and grant.get('decision') == 'approved'):
            self.pending = scope
            return None
        if permission not in self.evidence:
            # Keep the decision pointer in the protected project journal. The
            # pointer cannot authorize anything, including after a resume.
            decision = dict(engagement_id=self.project['engagement_id'], permission=permission,
                            scope_sha256=key, reference=grant['reference'], expires_at=grant['expires_at'])
            stamp = digest(decision)
            if self.vault.read('decision', stamp) is None:
                self.vault.record('decision', stamp, deepcopy(decision))
            need(self.vault.read('decision', stamp) == decision, 'decision_unverified')
            self.evidence[permission] = grant['reference']
        need(self.evidence[permission] == grant['reference'], 'grant_changed')
        return grant['reference']

    def authorize_request(self, operation, binding):
        need(self.pending is None, 'review_pending')
        permission = _LEVEL.get(operation)
        p = self.project
        need(permission and binding['operation'] == operation and binding['method'] == (
             'GET' if permission == 'metadata' else 'POST')
             and all(binding[k] == p[k] for k in ('mode','principal_id','connection_id',
                                                   'environment_connection_id','api_profile'))
             and all(binding[k] == p['target'][k] for k in ('instance_url','model_id')),
             'read_only_scope')
        need(self.calls[permission] < self.limits[permission], 'operation_limit')
        if permission == 'rows' and self.calls['rows'] % 3 == 0:
            need(self.limits['rows'] - self.calls['rows'] >= 3, 'insufficient_comparison_budget')
        for level in ('metadata', 'plans', 'rows'):
            ref = self.approval(level)
            need(ref is not None, 'lead_review_required')
            if level == permission:
                break
        # Journal the exact request before the trusted client's dispatch.
        # Only scope-bound GETs and the two reviewed query operations qualify.
        pin = digest(binding)
        dispatch = dict(binding=deepcopy(binding), reference=ref, scope_sha256=digest(self.scope(permission)))
        key = digest(dispatch)
        self.vault.record('dispatch', key, deepcopy(dispatch))
        need(self.vault.read('dispatch', key) == dispatch, 'dispatch_unconfirmed')
        self.current()
        self.calls[permission] += 1
        self.calls[operation + '_requests'] += 1
        return dict(operation=operation, reference=ref, binding_sha256=pin)

    def manifest_scope(self, target, wave_id, pin):
        self.current()
        need(target == self.project['target'] and pin == self.pin and wave_id == self.project['wave_id'],
             'roster_scope')
        # Document version pins belong in each index entry. A refreshed
        # manifest must not evict unrelated entries from the same population.
        identity = self.scope('metadata')
        identity.pop('roster_sha256')
        return dict(target=target, wave_id=wave_id, inputs_sha256=pin, revision=self.plan['baseline']['revision'],
                    identity_sha256=digest(identity), population_sha256=digest(self.roster['populations']),
                    mapping=self.mapping, folder_id=self.roster['folder_id'])

    def document_bindings(self, target, doc):
        self.current()
        item = self.mapping[doc['document_id']]
        captured = self.vault.read('document', item['version_sha256'])
        need(digest(captured) == item['version_sha256'] and captured['target'] == target
             and all(captured[k] == doc[k] for k in ('document_id','dashboard_id','workbook_revision','updatedAt')),
             'stale_document')
        self.calls['documents'] += 1
        return dict(target=target, document=doc, bindings=deepcopy(captured['bindings']),
                    workbook_names=deepcopy(captured['workbook_names']), evidence_sha256=digest(captured))

    def resolve_population(self, binding):
        self.current()
        key = self.bindings[digest(binding)]
        observation = self.roster['populations'][key]
        need(observation['binding_sha256'] == digest(binding) and hashed(observation['evidence_sha256']),
             'population_unverified')
        return deepcopy(observation)

    def policy(self, context, impact):
        self.current()
        need(context['branch_sha256'] == self.branch and context['request_sha256'] == digest(self.plan),
             'branch_changed')
        # Let the independently approved access service bind observations to
        # the actual revisions without exporting any plan or attribute to chat.
        self.vault.record('context', context['sha256'], dict(context=deepcopy(context),
                          policy_sha256=self.project['policy_sha256'], roster_sha256=self.project['roster_sha256']))
        # Never infer that a path is ungoverned from an absent ACL.
        selection = looker_selection(self.plan, impact)
        selected = set(selection['candidates'])
        selected.update(k for k,b in self.inputs['bindings'].items()
                        if set(b['topics']).intersection(impact['access_topics']))
        required = dict(cases=selected, new_names=impact['new_names'], access=impact['access_topics'])
        paths = {name:{} for name in required}
        for category, keys in required.items():
            for key in keys:
                approved = self.rules[category].get(key)
                need(approved is not None, 'access_observation_required')
                if category != 'access' and approved == 'ungoverned':
                    paths[category][key] = approved
                else:
                    need(ident(approved), 'access_observation_required')
                    pin = digest([context['sha256'], category, key, approved])
                    evidence = self.vault.read('probe', pin)
                    need(evidence is not None and evidence != 'ungoverned', 'access_observation_required')
                    self.probe_keys[category,key] = pin
                    paths[category][key] = deepcopy(evidence)
        if selected or selection['samples'] or self.probe_keys:
            need(self.limits['plans'] > 0 and self.approval('plans'), 'plan_grant_required')
        return dict(context_sha256=context['sha256'], **paths)

    def verify_manual(self, rule):
        self.current()
        need(self.vault.read('probe', self.probe_keys['access',rule['topic']]) == rule,
             'restricted_manual_changed')
        return self.vault.read('manual', digest(rule))

    def verify_plan(self, context, detail):
        self.current()
        rule = detail['policy']
        need(rule['context_sha256'] == context['sha256']
             and self.vault.read('probe', self.probe_keys['access',rule['topic']]) == rule
             and all(self.vault.read('probe', self.probe_keys['cases',key]) == probe
                     for key,probe in detail['probes'].items()), 'restricted_plan_changed')
        return digest(detail)

    def verify_predicate_delta(self, delta):
        self.current()
        return self.vault.read('predicate_delta', digest(delta))

    def retain(self, stamp, private):
        self.current()
        self.vault.record('governance', stamp, private)
        need(self.recall(stamp) == private, 'evidence_readback')
        return stamp

    def recall(self, stamp):
        return deepcopy(self.vault.read('governance', stamp))


def _summary(operator, receipt):
    report = receipt.get('regression') or {}
    verdicts = Counter(item['verdict'] for item in report.get('cases', ()))
    proof = report.get('governance', {})
    calls = operator.calls
    impact = report.get('impact', {})
    counts = dict(manifest_pages=calls['list_wave_documents_requests'], documents=calls['documents'],
                  metadata_requests=calls['metadata'], plans=calls['plans'], data_queries=calls['rows'],
                  governance_plans=proof.get('governance_plan_calls', 0),
                  candidates=report.get('candidate_count'), samples=len(report.get('samples', ())),
                  index_hits=sum(row.get('index', {}).get('index_hits', 0) for row in receipt['steps']))
    access = Counter(item['kind'] for item in proof.get('access', {}).values())
    summary = dict(counts=counts, verdicts=dict(verdicts), access_checks=dict(access), mode=receipt['execution_mode'],
                   evidence_sha256=receipt['receipt_sha256'],
                   sample_reasons=dict(Counter(t['reason'] for t in report.get('topic_samples', {}).values())))
    if receipt['status'] != 'regression_verified':
        if verdicts['DIFFERS']:
            message = 'Results changed. Review the affected tiles with the migration lead before release.'
        elif impact.get('additions_only') and verdicts['plan_failed']:
            message = 'A sample plan differed or could not be verified. I stopped without running data queries.'
        elif 'access' in receipt.get('finding','') or 'restricted' in receipt.get('finding',''):
            message = 'Restricted access is unverified. Obtain current access evidence before continuing.'
        else:
            message = 'The comparison is incomplete. Review the private checks before continuing.'
        return _answer('review_pending', message, **summary)
    if wave.display_only(impact):
        need(not any(counts[k] for k in ('documents','plans','data_queries')), 'display_dispatch')
        message = 'Only display text changed. No dashboard bodies or queries were needed.'
    else:
        message = (f"Affected cases {counts['candidates']} · Samples {counts['samples']} · "
                   f"SQL plans {counts['plans']} · Data queries {counts['data_queries']}.")
    if access['manual']:
        message += f" Manual restricted-user sign-offs for {access['manual']} Topics."
    return _answer('comparison_complete', message, **summary)


class GuidedBranchCheck:
    """One signed-in project session. Reuse only the index across fresh assessments.

    vault.read is the independently authenticated record reader. review invokes
    the migration lead's protected review UI. record writes private evidence.
    registration is the trusted OAA branch_registration bound to saved groups.
    """
    def __init__(self, vault, registration, *, yaml_parser=None, transport=None):
        self.vault = vault
        self.registration = registration
        self.yaml_parser = yaml_parser
        self.transport = transport
        self.index = LookerWaveIndex()
        self._pending = None
        self._profile_offer = None
        self._editor_scope = None

    @classmethod
    def from_host(cls, vault, parity, groups, *, authenticate, yaml_parser=None, transport=None):
        """Bind a reviewed OAA module in memory. Never discover modules via a supplied path."""
        register = partial(parity.branch_registration, tuple(groups), authenticate=authenticate)
        return cls(vault, register, yaml_parser=yaml_parser, transport=transport)

    def step(self, action='check'):
        pending, self._pending = self._pending, None
        profile_offer, self._profile_offer = self._profile_offer, None
        editor_scope, self._editor_scope = self._editor_scope, None
        if action == 'stop':
            self.index = LookerWaveIndex()
            return _answer('paused', 'Comparison paused. Your saved decisions are unchanged.')
        try:
            editor_feedback = action in ('not_visible', 'different_file')
            need(action in ('check','open_profile','saved','review') or editor_feedback, 'branch_step')
            project = deepcopy(self.vault.read('project', 'active'))
            if not project:
                return _answer('select_project', 'Which saved project should I use?')
            route = project.get('migration_route') or {}
            if ((project.get('intent'), route.get('source_platform'), route.get('destination'), route.get('method'))
                    != ('migration','looker','dashboard','accelerator') or project.get('confirmed') is not True):
                return _answer('resume_existing', 'Keep the saved workflow. This check needs a confirmed Looker dashboard migration.')
            if project.get('prepare_only') is not False or project.get('omni_route') != 'api':
                return _answer('review_pending', 'The saved access choice does not permit this API comparison. '
                               'Keep the existing choice or review it in chat.')
            if not project.get('target', {}).get('branch_id'):
                return _answer('select_branch', 'Which existing branch should I check?')
            _require_session(project)
            mode = 'simulation' if self.transport is not None else 'qualified_host'
            if editor_feedback:
                # Consume one launch for the same saved project. Do not read the
                # profile, repeat a launch, register a query or open a review.
                need(mode == 'qualified_host' and editor_scope == digest(project), 'profile_changed')
                help_step = api_setup.editor_recovery(different_file=action == 'different_file',
                                                      environment=project.get('environment', 'auto'))
                if 'Reopen private file' in help_step['choices']:
                    self._profile_offer = editor_scope
                return _answer('private_profile', help_step['message'], choices=help_step['choices'])
            registered = _registration(project, self.registration, mode)
            op = _Operator(self.vault, project, registered, self.index)
            if mode == 'qualified_host':
                if action == 'open_profile':
                    need(profile_offer == digest(project), 'profile_changed')
                setup = api_setup.setup_action('prepare' if action == 'open_profile' else 'check',
                                               'omni', project['api_profile'], project['target']['instance_url'],
                                               environment=project.get('environment', 'auto'),
                                               open_local=action == 'open_profile')
                if not setup['credentials_checked']:
                    if action == 'open_profile' and setup.get('next_action') == 'confirm_editor_visible_save_then_check':
                        self._editor_scope = digest(project)
                    if setup['status'] in ('profile_missing_or_unsafe', 'credentials_incomplete',
                                           'invalid_credential', 'profile_encoding', 'editor_unavailable'):
                        self._profile_offer = digest(project)
                    if setup['status'] == 'profile_missing_or_unsafe':
                        return _answer('private_profile', 'I could not verify a saved Omni profile. Would you like '
                                       'me to open a private plain-text file on this computer? Keep keys out of chat.',
                                       choices=['Open private file', 'Pause'])
                    return _answer('private_profile', setup['message'], choices=setup['choices'])
            if action == 'review':
                need(pending is not None, 'review_expired')
                if pending['permission'] == 'rows':
                    op.branch = pending['branch_sha256']
                need(pending == op.scope(pending['permission']), 'review_changed')
                # This action asks the host to present the decision. A chat
                # string, even "approve", never manufactures a lead grant.
                self.vault.review(deepcopy(pending))
                if not op.approval(pending['permission']):
                    return _answer('review_pending', 'The lead has not approved this scope. The comparison is on hold.')
            if op.approval('metadata'):
                result = self._run(op, registered)
                if op.pending is None:
                    return result
            self._pending = deepcopy(op.pending)
            level = op.pending['permission']
            return _answer('review_' + level, _ASK[level], choices=['Review scope', 'Pause'],
                           limits=deepcopy(op.limits), dashboards=len(op.mapping), cases=len(op.bindings))
        except _SessionExpired:
            self.index = LookerWaveIndex()
            return _answer('review_pending', 'The signed-in comparison session expired.', reason='session_expired')
        except Exception:
            # No host exceptions, paths, bindings, identifiers or secret values in chat.
            return _answer('review_pending', _BLOCK)

    def _run(self, op, registered):
        p = op.project
        client = LookerWaveClient(p['target']['instance_url'], p['target']['model_id'],
                                  api_profile=p['api_profile'], principal_id=p['principal_id'],
                                  connection_id=p['connection_id'], environment_connection_id=p['environment_connection_id'],
                                  authorize=op.authorize_request, transport=self.transport)
        client.wave_deadline = op.deadline
        op.plan, op.branch = _plan(p, client, registered, op.limits['seconds'])
        host = LookerWaveHost(op.plan, client, op, registered['inputs'], budget_deadline=op.deadline)
        receipt = wave.execute(op.plan, host, yaml_parser=self.yaml_parser)
        wave.verify_receipt(receipt, op.plan)
        # A non-match stops the wave before its usual closing readbacks.
        # Check the same revisions before attributing any difference.
        if op.pending is None and receipt.get('regression') and receipt['status'] != 'regression_verified':
            need(digest(client.read_snapshot(p['target'], p['target']['branch_id'])) == op.branch
                 and digest(client.read_snapshot(p['target'], None)) == p['baseline_sha256'],
                 'comparison_revision_changed')
        op.current()
        if op.pending is None:
            for permission in tuple(op.evidence):
                need(op.approval(permission), 'approval_expired')
        record = dict(receipt=receipt, request=op.plan, branch_sha256=op.branch, grants=op.evidence,
                      calls=dict(op.calls), awaiting=(op.pending or {}).get('permission'))
        key = digest(record)
        self.vault.record('comparison', key, deepcopy(record))
        need(self.vault.read('comparison', key) == record, 'comparison_unverified')
        return _summary(op, receipt)
