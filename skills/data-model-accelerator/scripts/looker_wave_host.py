"""Scoped Looker dashboard regression. No default tenant, credentials or authorizer.

The operator authenticates the roster and policy independently of agent inputs,
holds the private evidence store and controls exclusive mutation reservations.
This adapter supplies the Omni operations and the checks, never merge authority.
"""
from copy import deepcopy
from datetime import datetime, timezone, date
import hashlib
import json
import time

from looker_regression import _plan
from looker_predicates import compare as compare_predicates, restricted_pair
from looker_wave_index import FolderManifest, LookerWaveIndex
from omni_wave_receipt import checked_looker_scope, checked_target, digest, hashed, looker_selection, names, need


def _today():
    return datetime.now(timezone.utc).date()


def _private_inputs(plan, material, mode):
    scope = checked_looker_scope(plan['looker_regression'], plan['portfolio'])
    main = {**checked_target(plan['target']), 'branch_id': None}
    cases = plan['portfolio']['cases']
    need(material['kind'] == 'looker_private_inputs.v1' and material['mode'] == mode
         and material['target'] == main and material['portfolio'] == plan['portfolio']
         and material['bindings'] == scope['bindings']
         and set(material['requests']) == set(scope['bindings'])
         and set(material['prior']) <= set(scope['bindings'])
         and all(hashed(v) for v in material['prior'].values()), 'looker_private_inventory')
    for case in cases:
        cid = case['case_id']
        request = material['requests'][cid]
        query = request['binding']['query']
        # OAA pins the original UTF-8 target body, including default and dashboard filters.
        original = json.dumps(dict(query=query, resultType='csv', formatResults=False),
                              sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
        proof = request['query_proof']
        need(not {'promotion', 'workbook'}.intersection(request['binding']) and request['case_sha256'] == digest(case) and query['modelId'] == main['model_id']
             and proof['target_request_sha256'] == hashlib.sha256(original).hexdigest()
             and case['query_sha256'] == digest(proof)
             and hashed(request['scope_sha256']) and isinstance(request['principal_ref'], str)
             and request['principal_ref'].strip(), 'looker_private_request_changed')
        need(cid in material['prior'] or case['wave_id'] == plan['wave_id'], 'looker_prior_parity')
    return digest(material)


class LookerWaveHost:
    """One instance per prepared wave. Bind the client, operator and OAA input in trusted code."""

    def __init__(self, plan, client, operator, inputs, *, release_host=None, index=None, budget_deadline=None):
        self.plan = deepcopy(plan)
        self.client, self.operator = client, operator
        self.mode = client.mode
        self.release_host = release_host
        self._budget_deadline = budget_deadline
        self.index = index if index is not None else getattr(operator, 'wave_index', None)
        if self.index is None and (hasattr(operator, 'manifest_page') or hasattr(operator, 'manifest_scope')):
            self.index = LookerWaveIndex()
            # A host is rebuilt for each assessment. Keep bindings on the
            # trusted session, never at module or operator-class scope.
            if not isinstance(operator, type):
                try:
                    operator.wave_index = self.index
                except AttributeError:
                    # Read-only operators can share an explicit index instead.
                    pass
        need(self.index is None or isinstance(self.index, LookerWaveIndex), 'looker_wave_index')
        need(self.mode in ('qualified_host', 'simulation')
             and (plan['action'] in ('regress', 'build') and release_host is None
                  or plan['action'] == 'merge' and release_host is not None
                  and release_host.mode == self.mode),
             'looker_host_action')
        self.inputs = deepcopy(inputs)
        self.input_digest = _private_inputs(self.plan, self.inputs, self.mode)
        self.cases = {c['case_id']: c for c in self.plan['portfolio']['cases']}
        self._inventory = self._validation = self._context = None
        self._reads = self._plans = 0
        self._populations = {}
        self._promotions = {}
        self._workbooks = {}
        self._deadline = None
        self._branch_digest = None
        self._main_revision = None

    def set_wave_deadline(self, deadline):
        # A guided check starts its budget before collecting the snapshots.
        # Beginning regression must not restore time already spent on reads.
        if self._budget_deadline is not None:
            deadline = min(deadline, self._budget_deadline)
        need(self._deadline is None and time.monotonic() < deadline, 'looker_time_budget')
        self._deadline = deadline
        self.client.wave_deadline = deadline
        for adapter in (self.operator, self.release_host):
            propagate = getattr(adapter, 'set_wave_deadline', None)
            if callable(propagate):
                propagate(deadline)

    def _target(self, target, branch=None):
        need(target == self.plan['target'] and branch in (None, target['branch_id']), 'looker_host_target')

    def read_snapshot(self, target, branch):
        self._target(target, branch)
        result = self.client.read_snapshot(target, branch)
        if branch is not None:
            self._branch_digest = digest(result)
        else:
            self._main_revision = result['revision']
        return result

    def validate_model(self, target, branch):
        self._target(target, branch)
        value = self.client.validate_model(target, branch)
        need(value['target'] == {**target, 'branch_id': branch}
             and value['issues'] == [] and hashed(value['evidence_sha256'])
             and all(type(value[k]) is int and value[k] == 0 for k in ('errors', 'warnings'))
             and value['status'] == 'passed', 'looker_branch_validation')
        self._validation = deepcopy(value)
        return value

    def _inventory_check(self, target, metadata_only):
        self._target(target)
        main = {**target, 'branch_id': None}
        # This service authenticates an independently acquired complete manifest.
        # It must never accept a request digest as proof of its own completeness.
        if self.index is not None:
            source = self.operator
            if hasattr(source, 'manifest_scope'):
                source = FolderManifest(self.client, source, target, self.plan['wave_id'], self.input_digest)
            witness = self.index.refresh(source, self.plan, self.input_digest,
                                         metadata_only=metadata_only, mode=self.mode)
        else:
            witness = self.operator.inventory(main, self.input_digest, metadata_only=metadata_only)
        need(witness['target'] == main and witness['inputs_sha256'] == self.input_digest
             and self._main_revision is not None and witness['revision'] == self._main_revision
             and type(witness['document_reads']) is int and witness['document_reads'] >= 0
             and (not metadata_only or witness['document_reads'] == 0)
             and hashed(witness['evidence_sha256']), 'looker_inventory_unverified')
        if not metadata_only:
            workbooks = witness['workbooks']
            need(type(workbooks) is dict and set(workbooks) == set(self.plan['portfolio']['dashboard_ids'])
                 and all(names(v) for v in workbooks.values()), 'looker_workbook_population')
        stable = digest({k:v for k,v in witness.items()
                         if k not in ('document_reads', 'evidence_sha256', 'revision', 'index')})
        need(self._inventory is None or self._inventory[0] == stable, 'looker_inventory_changed')
        self._inventory = stable, deepcopy(witness)
        self._reads += witness['document_reads']
        return dict(target=main, complete=True, evidence_sha256=digest(witness),
                    portfolio=deepcopy(self.inputs['portfolio']), document_reads=witness['document_reads'],
                    **({'index':dict(witness['index'])} if self.index is not None else {}))

    def lookup_cases(self, impact):
        if self.index is None or impact['additions_only']:
            return None
        return self.index.lookup(self._inventory[1]['generation_sha256'], impact)

    def portfolio_inventory(self, target):
        return self._inventory_check(target, False)

    def presentation_inventory(self, target):
        return self._inventory_check(target, True)

    def _supplement(self, context_sha256):
        scope = self.plan['looker_regression']
        prior = scope.get('topic_regression', {}).get('prior', {})
        promotions = scope.get('promotions', {})
        topics = set(scope.get('topic_regression', {}).get('topics', []))
        if not promotions and not topics:
            return None
        approved = {}
        for key, limits in promotions.items():
            item = self.operator.promotion_approval(limits['approval_sha256'])
            need(type(item) is dict and digest(item) == limits['approval_sha256']
                 and item['case_sha256'] == digest(self.cases[key])
                 and all(isinstance(item[k], str) and item[k].strip()
                         for k in ('approver_ref', 'signoff_note', 'updated_at'))
                 and all(item[k] == v for k, v in limits.items() if k != 'approval_sha256'),
                 'looker_promotion_approval')
            binding = self.inputs['requests'][key]['binding']
            need((binding['query'].get('limit') == item['target_limit']
                  or 'limit' not in binding['query'] and item.get('effective_limit') == item['target_limit'])
                 and (item['source_limit'] == item['target_limit'] or hashed(item.get('cut_sha256')))
                 and item['ordered'] is binding['ordered'] and type(binding['ordered']) is bool,
                 'looker_promotion_binding')
            approved[key] = deepcopy(item)
        # A dashboard on an affected Topic can depend on its own workbook.
        # Bind both sides to that workbook except for targeted promotions.
        keys = sorted(k for k in self.inputs['prior'] if k not in promotions
                      and topics.intersection(scope['bindings'][k]['topics']))
        workbooks = self.operator.workbook_cases(list(keys)) if keys else {}
        need(type(workbooks) is dict and set(workbooks) == set(keys), 'looker_workbook_scope')
        for key, item in workbooks.items():
            need(item['case_sha256'] == digest(self.cases[key]), 'looker_workbook_scope')
        evidence = dict(context_sha256=context_sha256, inputs_sha256=self.input_digest,
                        promotions=approved, workbooks=deepcopy(workbooks), prior=deepcopy(prior))
        # Trusted operator independently resolves the original cut, sign-off,
        # revisions and prior complete passes. Agent-supplied counts never qualify.
        need(self.operator.verify_supplement(deepcopy(evidence)) == digest(evidence),
             'looker_supplement_unverified')
        self._promotions = deepcopy(approved)
        self._workbooks = deepcopy(workbooks)
        return evidence

    def _case_binding(self, key):
        binding = deepcopy(self.inputs['requests'][key]['binding'])
        if key in self._promotions:
            binding['promotion'] = deepcopy(self._promotions[key])
        elif key in self._workbooks:
            binding['workbook'] = deepcopy(self._workbooks[key])
        return binding

    def _binding(self, key):
        item = self.inputs['requests'][key]
        bound = dict(case_sha256=item['case_sha256'], scope_sha256=item['scope_sha256'],
                     principal_ref=item['principal_ref'], target=self.plan['target'])
        identity = self.operator.resolve_population(deepcopy(bound))
        need(identity['binding_sha256'] == digest(bound) and hashed(identity['evidence_sha256']),
             'looker_principal_changed')
        population = digest([identity['user_id'], identity.get('effective_limit')])
        need(self._populations.setdefault(key, population) == population, 'looker_population_changed')
        binding = self._case_binding(key)
        if 'promotion' in binding and 'limit' not in binding['query']:
            need(identity.get('effective_limit') == binding['promotion']['target_limit'],
                 'looker_effective_limit_required')
        if 'effective_limit' in identity:
            binding['effective_limit'] = identity['effective_limit']
        return binding, identity['user_id']

    def looker_query(self, request, *, timeout_seconds):
        context = self._context
        key = request['case']['case_id']
        target = context['target']
        side = 'branch' if request['target']['branch_id'] else 'main'
        expected = target if side == 'branch' else {**target, 'branch_id': None}
        need(request['context_sha256'] == context['sha256'] and request['case'] == self.cases[key]
             and request['target'] == expected and request['revision'] == context[side + '_revision']
             and request['phase'] in ('plan', 'execute', 'repeat')
             and request['planOnly'] is (request['phase'] == 'plan'), 'looker_dispatch_scope')
        binding, user_id = self._binding(key)
        return self.client.query(request, binding, timeout_seconds=timeout_seconds, user_id=user_id)

    def _probe_request(self, key, side, ctx):
        target = dict(ctx['target'])
        if side == 'main':
            target['branch_id'] = None
        return dict(context_sha256=ctx['sha256'], target=target, revision=ctx[side+'_revision'],
                    case=deepcopy(self.cases[key]), phase='plan', planOnly=True)

    def _probe(self, key, side, user_id, expected):
        request = self._probe_request(key, side, self._context)
        remaining = self._deadline - time.monotonic()
        need(remaining > 0 and hashed(expected), 'looker_access_plan_required')
        self._plans += 1
        binding = self._case_binding(key)
        value = self.client.query(request, binding, user_id=user_id, timeout_seconds=remaining)
        need(value['http_status'] == 200 and value['complete'] is True
             and value['request_sha256'] == digest(request) and hashed(value['evidence_sha256'])
             and _plan(value) == expected and time.monotonic() <= self._deadline,
             'looker_access_plan_mismatch')
        if self.mode == 'qualified_host' or 'delegation' in value:
            self._delegation(value, request, digest(user_id))
        return value

    def _protected_cases(self, topic):
        return {key for key, item in self.plan['looker_regression']['bindings'].items()
                if topic in item['topics']}

    def _delegation(self, value, request, user_sha256):
        trace = value.get('delegation', {})
        need(self.client.environment_connection_id is not None
             and trace.get('mode') == self.mode and trace.get('key_scope') == 'organization'
             and trace.get('plan_only') is True and trace.get('user_sha256') == user_sha256
             and trace.get('environment_sha256') == digest(self.client.environment_connection_id)
             and trace.get('principal_sha256') == digest(self.client.principal_id)
             and trace.get('connection_sha256') == digest(self.client.connection_id)
             and trace.get('request_sha256') == value['request_sha256'] == digest(request)
             and hashed(trace.get('body_sha256')) and hashed(user_sha256),
             'restricted_delegation_unverified')
        return trace['body_sha256']

    def _identity_pair(self, key, rule, pins, side, ctx, saved):
        """Authenticate both plans on one case, one revision and one population."""
        request = self._probe_request(key, side, ctx)
        pair = {}
        bodies = set()
        for name, identity in (('control','control_id'), ('restricted','user_id')):
            value = (self._probe(key, side, rule[identity], pins[name]) if saved is None
                     else saved[side][name])
            need(value['http_status'] == 200 and value['complete'] is True
                 and _plan(value) == pins[name], 'restricted_plan_changed')
            pair[name] = value
            bodies.add(self._delegation(value, request, digest(rule[identity])))
        need(len(bodies) == 1, 'restricted_population_changed')
        return pair

    def _access(self, topic, rule, paths, *, checked_context=None, retained=None):
        ctx = checked_context or self._context
        context = ctx['sha256']
        need(rule['topic'] == topic and rule['context_sha256'] == context
             and isinstance(rule['user_id'], str) and rule['user_id'].strip(), 'restricted_identity_required')
        # The context digest covers both revisions. Reject conflicting explicit
        # pins too, including on a resumed merge.
        for name in ('main_revision','branch_revision'):
            need(name not in rule or rule[name] == ctx[name], 'restricted_revision_changed')
        if 'environment_connection_id' in rule:
            need(rule['environment_connection_id']
                 and rule['environment_connection_id'] == self.client.environment_connection_id,
                 'restricted_environment_changed')
        keys = self._protected_cases(topic)
        need(keys and keys <= paths.keys() and all(type(paths[k]) is dict for k in keys),
             'looker_access_path_required')
        kind = rule['kind']
        if kind == 'manual':
            checked = date.fromisoformat(rule['checked_on'])
            need(checked <= _today() <= date.fromisoformat(rule['expires_on'])
                 and isinstance(rule['tester_ref'], str) and rule['tester_ref'].strip()
                 and rule['result'] == 'pass' and hashed(rule['evidence_sha256'])
                 and hashed(rule['expected_scope_sha256'])
                 and rule['observed_scope_sha256'] == rule['expected_scope_sha256']
                 and self.operator.verify_manual(deepcopy(rule)) == digest(rule),
                 'restricted_manual_unverified')
            detail = deepcopy(rule)
        else:
            need(kind == 'restricted_plan' and isinstance(rule['control_id'], str)
                 and rule['control_id'].strip() and rule['control_id'].casefold() != rule['user_id'].casefold(),
                 'restricted_control_required')
            if 'checked_on' in rule or 'expires_on' in rule:
                need(date.fromisoformat(rule['checked_on']) <= _today() <= date.fromisoformat(rule['expires_on']),
                     'restricted_evidence_expired')
            multi = 'cases' in rule
            need(not multi or not {'case_id','expected'}.intersection(rule), 'restricted_case_ambiguous')
            expected = rule['cases'] if multi else {rule['case_id']: rule['expected']}
            need(type(expected) is dict and set(expected) == keys, 'restricted_case_coverage')
            checked = _today()
            detail = dict(policy=deepcopy(rule), probes={}, checks={})
            for key in sorted(keys):
                probe = paths[key]
                need(self.inputs['requests'][key]['binding']['query'].get('join_paths_from_topic_name') == topic
                     and probe['case_id'] == key and probe['user_id'] == rule['user_id'],
                     'restricted_case_topic')
                detail['probes'][key] = deepcopy(probe)
                checks = detail['checks'][key] = {}
                saved = None
                if checked_context is not None:
                    saved = retained['cases'][key] if multi else retained['plans']
                    need(type(saved) is dict, 'restricted_evidence_changed')
                plans = {}
                for side in ('main', 'branch'):
                    pins = expected[key][side]
                    need(pins['restricted'] == probe[side]['plan_sha256']
                         and pins['restricted'] != pins['control'], 'restricted_control_matches')
                    plans[side] = self._identity_pair(key, rule, pins, side, ctx, saved)
                    checks[side] = restricted_pair(plans[side], probe[side]['predicates'])
                if multi:
                    detail.setdefault('cases', {})[key] = plans
                else:
                    detail['plans'] = plans
        return dict(topic=topic, context_sha256=context, kind=kind, checked_on=checked.isoformat(),
                    user_sha256=digest(rule['user_id']), evidence_sha256=digest(detail)), detail

    def _predicate_pair(self, key, probe, *, new_name=None):
        need(isinstance(probe, dict) and probe['case_id'] == key and key in self.cases
             and isinstance(probe['user_id'], str) and probe['user_id'].strip(), 'looker_predicate_required')
        baseline = probe.get('baseline_case_id', key)
        if baseline != key:
            # New fields may be absent on main. Only a separately pinned
            # equivalent control for that Topic and population is admissible.
            left, right = (self.inputs['requests'][c] for c in (baseline, key))
            need(new_name and baseline in self.inputs['prior']
                 and all(left[k] == right[k] for k in ('principal_ref','scope_sha256'))
                 and left['binding']['timezone'] == right['binding']['timezone'],
                 'looker_predicate_control')
            a,b = (item['binding']['query'] for item in (left,right))
            need(a.get('join_paths_from_topic_name')
                 and {k:v for k,v in a.items() if k != 'fields'} ==
                     {k:v for k,v in b.items() if k != 'fields'}, 'looker_predicate_control')
        pair = {side:self._probe(cid, side, probe['user_id'], probe[side]['plan_sha256'])
                for side,cid in (('main',baseline),('branch',key))}
        result = compare_predicates(probe, pair, self._context, getattr(self.operator, 'verify_predicate_delta', None))
        return dict(result, case_id=key, baseline_case_id=baseline, probe_sha256=digest(probe))

    def looker_checks(self, context, scope, impact):
        need(self._validation and self._inventory and self._branch_digest == context['branch_sha256']
             and self._validation['target'] == self.plan['target']
             and context['request_sha256'] == digest(self.plan) and context['impact_sha256'] == digest(impact)
             and scope == self.plan['looker_regression'], 'looker_unbound_check')
        need(self._context is None, 'looker_new_host_required')
        self._context = deepcopy(context)
        if self._deadline is None:
            self.set_wave_deadline(time.monotonic() + scope['budget_seconds'])
        need(time.monotonic() < self._deadline, 'looker_time_budget')
        for item in scope.get('topic_regression', {}).get('prior', {}).values():
            need(item['main_sha256'] == digest(self.plan['baseline'])
                 and item['branch_sha256'] == self._branch_digest, 'looker_stale_topic_prior')
        supplement = self._supplement(context['sha256'])
        witness = self._inventory[1]
        additions = set(impact['new_names'])
        need('workbooks' in witness or not additions, 'looker_workbook_population')
        proposed = {name.casefold() for name in additions}
        conflicts = {doc: sorted(field for field in fields if field.casefold() in proposed)
                     for doc, fields in witness.get('workbooks', {}).items()}
        need(not any(conflicts.values()), 'looker_workbook_shadow')
        policy = self.operator.policy(deepcopy(context), deepcopy(impact))
        need(policy['context_sha256'] == context['sha256']
             and set(policy['access']) == set(impact['access_topics'])
             and set(policy['new_names']) == additions, 'looker_policy_incomplete')
        initial = sorted(self.cases.keys() - self.inputs['prior'].keys())
        selected = looker_selection(self.plan, impact, initial)
        sensitive = {key for key,binding in scope['bindings'].items()
                     if set(binding['topics']).intersection(impact['access_topics'])}
        required = set(selected['candidates']) | sensitive
        paths = policy.get('cases', {})
        need(type(paths) is dict and set(paths) == required, 'looker_predicate_coverage')
        access, details = {}, {}
        for topic, rule in policy['access'].items():
            access[topic], details[topic] = self._access(topic, rule, paths)
        predicates = dict(cases={}, new_names={})
        if supplement is not None:
            predicates['supplement'] = supplement
        for key, probe in paths.items():
            if probe == 'ungoverned':
                need(key not in sensitive, 'looker_access_path_required')
                predicates['cases'][key] = probe
            else:
                predicates['cases'][key] = self._predicate_pair(key, probe)
        for name, probes in policy['new_names'].items():
            if probes == 'ungoverned':
                predicates['new_names'][name] = probes
                continue
            need(type(probes) is list and probes, 'looker_predicate_required')
            checked = {}
            for probe in probes:
                key = probe['case_id']
                query = self.inputs['requests'][key]['binding']['query']
                refs = {f.split('[', 1)[0] for f in query['fields'] if isinstance(f, str)}
                need(name in refs or name in {query.get('table'), query.get('join_paths_from_topic_name')}
                     or any(f.startswith(name+'.') for f in refs), 'looker_predicate_binding')
                need(key not in checked, 'looker_duplicate_path')
                checked[key] = self._predicate_pair(key, probe, new_name=name)
            referenced = {k for k,b in scope['bindings'].items()
                          if name in b['fields'] or name in b['views'] or name in b['topics']}
            need(referenced <= checked.keys(), 'looker_predicate_coverage')
            predicates['new_names'][name] = checked
        private = dict(inventory=witness, validation=self._validation, shadow=conflicts,
                       predicates=predicates, access=details)
        proof = dict(kind='looker_governance.v2', context_sha256=context['sha256'],
                     document_reads=self._reads, governance_plan_calls=self._plans, access=access,
                     **{k+'_sha256':digest(v) for k,v in private.items() if k != 'access'})
        stamp = digest(proof)
        need(self.operator.retain(stamp, deepcopy(private)) == stamp, 'looker_private_evidence_required')
        self.verify_private(proof)
        return dict(context_sha256=context['sha256'], evidence_sha256=stamp, governance=proof,
                    errors=0, warnings=0, shadows=0, all_workbooks=True, access_verified=True,
                    bindings_verified=True, prior_parity_verified=True, initial_case_ids=initial)

    def verify_restricted(self, context, proof):
        need(context['request_sha256'] == digest(self.plan)
             and context['sha256'] == proof['context_sha256']
             and digest({k:v for k,v in context.items() if k != 'sha256'}) == context['sha256'],
             'restricted_context_changed')
        self.verify_private(proof)
        stored = self.operator.recall(digest(proof))
        for topic, record in proof['access'].items():
            detail = stored['access'][topic]
            need(record['evidence_sha256'] == digest(detail), 'restricted_evidence_changed')
            cases = stored['predicates']['cases']
            if record['kind'] == 'manual':
                # The observation proves AC-2 only. AC-1 still needs a pinned
                # predicate for every protected read on both revisions.
                for key in self._protected_cases(topic):
                    pair = cases[key]
                    for side in ('main', 'branch'):
                        reads = pair['checked'][side]['reads']
                        value = pair['plans'][side]
                        need(reads and len(reads) == len(value['statements'])
                             and all(any(hashed(v) for v in job) for job in reads),
                             'looker_access_path_required')
                        if self.mode == 'qualified_host' or 'delegation' in value:
                            self._delegation(value, self._probe_request(key, side, context),
                                             value['delegation']['user_sha256'])
                need(self._access(topic, detail, cases, checked_context=context)[0] == record,
                     'restricted_manual_changed')
            else:
                # Re-verify the exact retained requests, population, predicate
                # evidence and approvals without issuing a query on resume.
                refreshed, _ = self._access(topic, detail['policy'], detail['probes'],
                                            checked_context=context, retained=detail)
                need(record == refreshed and all(
                    cases[k]['probe_sha256'] == digest(probe) and cases[k]['checked'] == detail['checks'][k]
                    for k, probe in detail['probes'].items())
                     and self.operator.verify_plan(deepcopy(context), deepcopy(detail)) == digest(detail),
                     'restricted_plan_unverified')
        return True

    def authorize(self, phase, binding):
        need(binding['target'] == self.plan['target'] and binding['request_sha256'] == digest(self.plan),
             'looker_authorization_scope')
        if phase == 'merge' and self.release_host is not None:
            return self.release_host.authorize(phase, binding)
        need(phase == self.plan['action'] == 'build', 'looker_host_action')
        return self.operator.authorize(phase, binding)

    def has_intent(self, key):
        if self.release_host is not None:
            return self.release_host.has_intent(key)
        return self.operator.has_intent(key)

    def compare_main(self, target, case, revision):
        return self.release_host.compare_main(target, case, revision)

    def save_looker_report(self, key, report):
        return self.release_host.save_looker_report(key, report)

    def load_looker_report(self, key):
        report = self.release_host.load_looker_report(key)
        self.verify_private(report['governance'])
        return report

    def verify_private(self, proof):
        stored = self.operator.recall(digest(proof))
        need(proof['kind'] == 'looker_governance.v2' and all(digest(stored[key]) == proof[key+'_sha256']
                 for key in ('validation', 'inventory', 'shadow', 'predicates'))
             and stored['inventory']['inputs_sha256'] == self.input_digest,
             'looker_private_evidence_changed')
        predicates = stored['predicates']
        need(predicates.get('supplement') == self._supplement(proof['context_sha256']),
             'looker_supplement_changed')
        pairs = list(predicates['cases'].values())
        for paths in predicates['new_names'].values():
            if paths != 'ungoverned':
                pairs.extend(paths.values())
        for pair in pairs:
            if pair != 'ungoverned' and pair['delta'] is not None:
                delta = pair['delta']
                need(delta['context_sha256'] == proof['context_sha256']
                     and self.operator.verify_predicate_delta(deepcopy(delta)) == digest(delta),
                     'predicate_delta_approval_required')
        return digest(proof)

    def perform_once(self, key, command):
        target = self.plan['target']
        if self.release_host is not None:
            need(command['operation'] == 'merge_branch' and all(command[k] == v for k,v in target.items())
                 and key == digest(dict(request_sha256=digest(self.plan), phase='merge',
                                        operation='merge_branch', file=None)), 'looker_host_action')
            return self.release_host.perform_once(key, command)
        path = command['file']
        need(self.plan['action'] == 'build' and command['operation'] == 'branch_write'
             and all(command[k] == v for k,v in target.items())
             and key == digest(dict(request_sha256=digest(self.plan), phase='build',
                                    operation='branch_write', file=path))
             and command['yaml'] == self.plan['changes'][path], 'looker_write_scope')
        # The trusted transaction must hold a provider-backed exclusive lease and
        # durably reserve the intent before entering. No fallback to unchecked POST.
        with self.operator.reserve_once(key, deepcopy(command)):
            # stage_yaml re-reads main and branch under the reservation and verifies both digests.
            self.client.stage_yaml(command)
