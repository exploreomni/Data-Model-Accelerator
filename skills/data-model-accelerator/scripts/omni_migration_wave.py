"""Versioned model release contract, shared by both Omni accelerators.

Pure assessment is usable offline. Execution requires an operator-supplied trusted
host: authenticated approvals, scoped reads, durable exactly-once intents and
conditional writes. No network adapter or credentials are loaded by this module.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import PurePosixPath
import re
import time


from omni_wave_receipt import (
    ACTIONS, MAX_CASES, RECEIPT, VERSION, checked_portfolio, checked_target,
    digest, encoded, hashed, ident, need, verify_receipt,
    checked_looker_scope, checked_looker_report, display_only, initial_portfolio,
)


def strict_json(raw):
    def unique(pairs):
        obj = {}
        for key, value in pairs:
            need(key not in obj, 'duplicate_key')
            obj[key] = value
        return obj
    return json.loads(raw, object_pairs_hook=unique, parse_constant=lambda _: need(False, 'nonfinite'))


def parse_document(raw, yaml_parser=None):
    """Exact source bytes are always retained; JSON is the dependency-free YAML subset."""
    need(isinstance(raw, str) and len(raw.encode()) <= 8 * 1024 * 1024, 'source_size')
    if not raw.strip():
        return {}
    try:
        value = strict_json(raw)
    except json.JSONDecodeError:
        need(yaml_parser is not None, 'approved_yaml_parser_required')
        value = yaml_parser(raw)
    need(type(value) in (dict, list), 'model_document_required')
    return value


def model_path(path):
    need(isinstance(path, str) and path and len(path) <= 512 and '\\' not in path
         and all(re.fullmatch(r'[a-zA-Z0-9_.-]+', part) and part not in ('.', '..') for part in path.split('/')),
         'invalid_model_path')
    return path


def snapshot(value, target, branch_id):
    need(type(value) is dict and set(value) == {'instance_url','model_id','branch_id','revision','authored','resolved','schema'}
         and value['instance_url'] == target['instance_url'] and value['model_id'] == target['model_id']
         and value['branch_id'] == branch_id and (type(value['revision']) is int and value['revision'] >= 0
         or ident(value['revision'])), 'snapshot_scope')
    for key in ('authored','resolved','schema'):
        files = value[key]
        need(type(files) is dict and len(files) <= 8192 and all(model_path(path) and type(body) is str
             for path, body in files.items()), 'snapshot_files')
    need(set(value['authored']) <= set(value['resolved']), 'snapshot_incomplete')
    return value


def relationships(path):
    return PurePosixPath(path).name in ('relationships', 'relationships.yaml', 'relationships.yml')


def additions(old, new, path, *, root=True):
    """Maps may gain keys. For a relationships document only, compare intact entries as a multiset."""
    if type(old) is dict and type(new) is dict:
        return all(k in new and additions(v, new[k], path, root=False) for k,v in old.items())
    if root and relationships(path) and type(old) is list and type(new) is list:
        return not (Counter(map(digest, old)) - Counter(map(digest, new)))
    return encoded(old) == encoded(new)


def _maintenance(plan, parser):
    # The supplied non-overlapping keys define the ONLY permitted model changes.
    grouped, ids = {}, {}
    for row in plan['removals']:
        need(type(row) is dict and set(row) == {'id','file','key_path'} and ident(row['id']) and row['id'] not in ids
             and row['file'] in plan['changes'] and type(row['key_path']) is list and 0 < len(row['key_path']) <= 40
             and all(isinstance(k, str) and k for k in row['key_path']), 'maintenance_key')
        ids[row['id']] = row['file']
        grouped.setdefault(row['file'], []).append(row['key_path'])
    need(set(grouped) == set(plan['changes']), 'maintenance_exact_files')
    for file, paths in grouped.items():
        original = parse_document(plan['baseline']['authored'][file], parser)
        for path in sorted(paths, key=len):
            parent = original
            for part in path[:-1]:
                need(type(parent) is dict and part in parent, 'maintenance_missing_key')
                parent = parent[part]
            need(type(parent) is dict and path[-1] in parent, 'maintenance_missing_key')
            del parent[path[-1]]
        need(encoded(original) == encoded(parse_document(plan['changes'][file], parser)), 'maintenance_unselected_change')
    edges = plan['use_before_definition']
    need(type(edges) is list and len(edges) <= MAX_CASES, 'dependency_edges')
    requires = {file:set() for file in grouped}
    for edge in edges:
        need(type(edge) is list and len(edge) == 2 and all(ident(key) and key in ids for key in edge)
             and edge[0] != edge[1], 'dependency_edge')
        use, definition = map(ids.__getitem__, edge)
        if use != definition:
            requires[definition].add(use)
    ordered = []
    while requires:
        ready = sorted(file for file, deps in requires.items() if deps <= set(ordered))
        need(ready, 'cyclic_file_dependencies')
        ordered.extend(ready)
        for file in ready:
            del requires[file]
    return ordered


def prepare(plan, yaml_parser=None):
    need(type(plan) is dict and type(plan.get('schema_version')) is int and plan['schema_version'] == VERSION
         and plan.get('kind') == 'omni_migration_wave' and plan.get('action') in ACTIONS
         and ident(plan.get('wave_id')), 'plan')
    keys = {'schema_version','kind','action','wave_id','target','baseline','changes','resolved_changes','new_files','portfolio'}
    scoped = 'looker_regression' in plan
    if scoped:
        need(plan['action'] in ('build', 'merge', 'regress'), 'looker_regression_action')
        checked_looker_scope(plan['looker_regression'], plan['portfolio'])
        keys.add('looker_regression')
    if plan['action'] == 'maintenance':
        keys.update(('removals','use_before_definition'))
    need(set(plan) == keys and len(encoded(plan)) <= 32 * 1024 * 1024, 'plan_shape')
    target = checked_target(plan['target'])
    base = snapshot(plan['baseline'], target, None)
    changes, resolved = plan['changes'], plan['resolved_changes']
    need(type(changes) is dict and len(changes) <= 512 and type(resolved) is dict and set(changes) == set(resolved)
         and all(model_path(p) and isinstance(raw, str) and raw.strip() and isinstance(resolved[p], str)
                 and resolved[p].strip() for p,raw in changes.items()), 'change_set')
    new = plan['new_files']
    need(type(new) is list and len(new) == len(set(new)) and set(new) == set(changes) - set(base['resolved']),
         'new_file_collision_or_misclassification')
    if plan['action'] in ('build','merge','maintenance'):
        need(changes and any(raw != base['authored'].get(path) for path, raw in changes.items()), 'empty_changes')
    checked_portfolio(plan['portfolio'])
    need(plan['wave_id'] in plan['portfolio']['wave_ids'], 'missing_current_wave')
    if plan['action'] == 'maintenance':
        need(not new and set(changes) <= set(base['authored']) and type(plan['removals']) is list
             and 0 < len(plan['removals']) <= 4096, 'maintenance_inventory')
        order = _maintenance(plan, yaml_parser)
    else:
        order = sorted(changes)
        for path, raw in changes.items():
            candidate = parse_document(raw, yaml_parser)
            effective = parse_document(resolved[path], yaml_parser)
            for layer, proposed in (('authored',candidate), ('resolved',effective)):
                # A read-only comparison may inspect an existing edit. It can never
                # grant permission to build, merge or replace that definition.
                if path in base[layer] and not (scoped and plan['action'] == 'regress'):
                    need(additions(parse_document(base[layer][path], yaml_parser), proposed, path),
                         'existing_content_removed_or_changed')
    preview = {}
    if scoped:
        from looker_regression import selection
        preview['looker_selection'] = selection(plan, {**base['resolved'], **resolved}, yaml_parser)
    return {**preview, 'kind':'omni_migration_wave_plan','schema_version':VERSION,'action':plan['action'],
            'wave_id':plan['wave_id'],'target':target.copy(),'request_sha256':digest(plan),
            'baseline_sha256':digest(base),'ordered_files':order,'portfolio_sha256':digest(plan['portfolio']),
            'authorization_granted':False}


_MISSING = object()


def _normalizations(expected, actual, schema, resolved, kind, path=()):
    """Return differences only for narrow, independently resolved published forms."""
    if encoded(expected) == encoded(actual):
        return []
    if type(expected) is list and type(actual) is list and kind == 'relationships' and not path:
        return ['relationship_order'] if Counter(map(digest,expected)) == Counter(map(digest,actual)) else ['unresolved']
    if type(expected) is not dict or type(actual) is not dict:
        return ['unresolved']
    findings = []
    for key in sorted(expected.keys() | actual.keys()):
        old, new = expected.get(key,_MISSING), actual.get(key,_MISSING)
        inherited = schema.get(key,_MISSING) if type(schema) is dict else _MISSING
        final = resolved.get(key,_MISSING) if type(resolved) is dict else _MISSING
        if new is _MISSING:
            if final is not _MISSING and encoded(final) == encoded(old):
                if inherited is not _MISSING and encoded(inherited) == encoded(old):
                    findings.append('inherited_value')
                    continue
                if key == 'ignored' and old is False:
                    findings.append('ignored_false_omitted')
                    continue
            findings.append('unresolved')
        elif old is _MISSING:
            if (kind == 'query_view' and path == ('dimensions',) and inherited is not _MISSING
                    and new == {'ignored':True}
                    and type(new.get('ignored')) is bool and final == new):
                findings.append('unused_query_column_ignored')
            else:
                findings.append('unresolved')
        else:
            findings.extend(_normalizations(old,new,inherited,final,kind,path+(key,)))
    return findings


def _filter_equivalent(before, after, path=()):
    """Only recognize a boolean filter NOT true → IS false at a filter predicate."""
    if type(before) is dict and type(after) is dict:
        if (any(k in ('filters','default_filters','always_where_filters') for k in path)
                and before.get('not') is True and after.get('is') is False
                and 'is' not in before and 'not' not in after):
            return _filter_equivalent({k:v for k,v in before.items() if k != 'not'},
                                      {k:v for k,v in after.items() if k != 'is'}, path)
        return before.keys() == after.keys() and all(_filter_equivalent(v,after[k],path+(k,)) for k,v in before.items())
    if type(before) is list and type(after) is list:
        return len(before) == len(after) and all(_filter_equivalent(a,b,path) for a,b in zip(before,after))
    return encoded(before) == encoded(after)


def diff_readback(plan, observed, yaml_parser=None):
    base = plan['baseline']
    target = plan['target']
    snapshot(observed,target,observed['branch_id'])
    need(observed['branch_id'] in (None,target['branch_id']), 'wrong_readback')
    findings = []
    for layer, edits in (('authored',plan['changes']),('resolved',plan['resolved_changes'])):
        wanted = {**base[layer], **edits}
        actual = observed[layer]
        for file in sorted(wanted.keys() | actual.keys()):
            if file not in wanted or file not in actual:
                findings.append({'file':file,'layer':layer,'codes':['unresolved_file_inventory']})
                continue
            if wanted[file] == actual[file]:
                continue
            old = parse_document(wanted[file],yaml_parser)
            new = parse_document(actual[file],yaml_parser)
            resolved = parse_document(observed['resolved'][file],yaml_parser)
            schema = parse_document(observed['schema'].get(file,''),yaml_parser)
            kind = 'relationships' if relationships(file) else ('query_view' if file.endswith(('.query.view','.query.view.yaml','.query.view.yml'))
                    or type(old) is dict and 'query' in old else 'other')
            codes = _normalizations(old,new,schema,resolved,kind)
            desired_resolved = parse_document(plan['resolved_changes'].get(file,base['resolved'].get(file,'')),yaml_parser)
            if ('unresolved' in codes and _filter_equivalent(old,new) and _filter_equivalent(desired_resolved,resolved)):
                codes = ['equivalent_boolean_filter']
            if not codes:
                codes = ['serialization_only']
            findings.append({'file':file,'layer':layer,'codes':sorted(set(codes))})
    if observed['schema'] != base['schema']:
        findings.append({'layer':'schema','codes':['unresolved_schema_drift']})
    return {'qualified':not any(code.startswith('unresolved') for row in findings for code in row['codes']),
            'differences':findings,'snapshot_sha256':digest(observed)}


def utc():
    return datetime.now(timezone.utc).isoformat()


def _checked_approval(host, phase, binding):
    # An agent-supplied field never replaces the operator's external verifier.
    value = host.authorize(phase, binding)
    need(type(value) is dict and value.get('binding_sha256') == digest(binding)
         and value.get('phase') == phase and isinstance(value.get('reference'),str) and value['reference'].strip(),
         'separate_exact_approval_required')
    return {'phase':phase, 'binding_sha256':digest(binding), 'reference':value['reference']}


def regress(portfolio, target, model_revision, host, *, sleep=time.sleep, deadline=None):
    """Read only the main model. A retried 429 consumes the same worker slot."""
    cases = checked_portfolio(portfolio)['cases']
    main = {**target, 'branch_id':None}
    def run(case):
        entry = {'case_id':case['case_id'],'dashboard_id':case['dashboard_id'],'wave_id':case['wave_id'],
                 'status':'unverified','attempts':0}
        try:
            for attempt in range(1,4):
                need(deadline is None or time.monotonic() < deadline, 'looker_time_budget')
                entry['attempts'] = attempt
                capture = host.compare_main(main.copy(),deepcopy(case),model_revision)
                need(type(capture) is dict and capture.get('target') == main and capture.get('case_sha256') == digest(case)
                     and encoded(capture.get('model_revision')) == encoded(model_revision),
                     'parity_scope')
                if capture.get('http_status') == 429:
                    entry['status'] = 'rate_limited'
                    delay = capture.get('retry_after_seconds',2**(attempt-1))
                    if type(delay) not in (int,float) or not (0 <= delay <= 30) or attempt == 3:
                        break
                    need(deadline is None or time.monotonic() + delay < deadline, 'looker_time_budget')
                    sleep(delay)
                    continue
                need(capture.get('http_status') == 200 and hashed(capture.get('actual_sha256'))
                     and hashed(capture.get('evidence_sha256')), 'parity_incomplete')
                entry.update(status='matched' if capture['actual_sha256'] == case['expected_sha256'] else 'mismatch',
                             evidence_sha256=capture['evidence_sha256'])
                break
        except (ValueError, TypeError, KeyError, OSError, RuntimeError):
            entry['status'] = 'unverified'
        return entry
    with ThreadPoolExecutor(max_workers=min(4,len(cases))) as pool:
        rows = list(pool.map(run,cases))
    return {'portfolio_sha256':digest(portfolio),'cases':rows,
            'status':'matched' if all(row['status'] == 'matched' for row in rows) else 'pending_or_mismatched'}


def execute(plan, host, *, yaml_parser=None, sleep=time.sleep):
    """Drive an operator-provisioned adapter. No default credentials, host, or sender.

    host.perform_once must durably journal the intent, exclude concurrent owners
    and apply checksum/version preconditions. An unresolved intent is read-only on retry.
    A trusted host independently enumerates portfolio, branch ownership and dependencies.
    """
    start = time.monotonic() if 'looker_regression' in plan else None
    plan = deepcopy(plan)
    prepared = prepare(plan,yaml_parser)
    target, action, baseline = plan['target'], plan['action'], plan['baseline']
    receipt = {'schema_version':VERSION,'kind':RECEIPT,'action':action,'wave_id':plan['wave_id'],
               'request_sha256':prepared['request_sha256'],'target':dict(target),'started_at':utc(),
               'steps':[],'status':'blocked','approvals':[],'validation':None,'regression':None,
               'native_verified':False,'external_authorization_conferred':False}
    deadline = start + plan['looker_regression']['budget_seconds'] if start is not None else None
    def in_time():
        need(deadline is None or time.monotonic() < deadline, 'looker_time_budget')
    def step(event, **fields):
        receipt['steps'].append({'event':event,'at':utc(),**fields})
    def read(branch):
        in_time()
        return snapshot(host.read_snapshot(dict(target),branch),target,branch)
    def permit(phase):
        in_time()
        binding = {'request_sha256':prepared['request_sha256'],'target':dict(target),'phase':phase}
        value = _checked_approval(host,phase,binding)
        if value not in receipt['approvals']:
            receipt['approvals'].append(value)
        return binding
    def operation_id(phase, operation, file=None):
        return digest({'request_sha256':prepared['request_sha256'],'phase':phase,'operation':operation,'file':file})
    def perform(phase, operation, snapshot_before, *, file=None, raw=None):
        permit(phase)
        scope = target['branch_id'] if operation in ('branch_write','merge_branch','delete_merged_branch') else None
        # No generic method/URL may enter this protocol. The only main writes are
        # reviewed file replacement for maintenance and its exact authorized reversal.
        allowed = {'build':{'branch_write'}, 'merge':{'merge_branch'}, 'cleanup':{'delete_merged_branch'},
                   'maintenance':{'main_replace','main_restore'}}
        need(operation in allowed.get(action,set()), 'forbidden_operation')
        cmd = {'operation':operation,'instance_url':target['instance_url'],'model_id':target['model_id'],
               'branch_id':scope,'expected_snapshot_sha256':digest(snapshot_before),
               'expected_main_sha256':digest(baseline) if phase in ('build','merge') else None}
        if file is not None:
            cmd.update(file=file, yaml=raw)
        in_time()
        operation_key = operation_id(phase,operation,file)
        try:
            # Reused intents must never be resubmitted after ambiguous responses.
            host.perform_once(operation_key,deepcopy(cmd))
            step(operation,operation_id=operation_key,attempt='submitted',file=file)
        except (OSError,ValueError,RuntimeError):
            step(operation,operation_id=operation_key,attempt='outcome_unknown',file=file)
        # All paths continue with independent readback, even on an HTTP or Git sync error.
    def validate(branch):
        in_time()
        result = host.validate_model(dict(target),branch)
        need(type(result) is dict and result.get('target') == {**target,'branch_id':branch}
             and result.get('status') in ('passed','failed') and hashed(result.get('evidence_sha256')), 'validation_unavailable')
        receipt['validation'] = {k:result[k] for k in ('target','status','evidence_sha256')}
        step('validated',target=dict(result['target']),status=result['status'],evidence_sha256=result['evidence_sha256'])
        return result['status'] == 'passed'
    scoped = 'looker_regression' in plan
    display = (scoped and not plan['looker_regression']['full_sweep']
               and display_only(prepared['looker_selection']['impact']))
    def portfolio():
        in_time()
        if display:
            inspect = getattr(host, 'presentation_inventory', None)
            need(callable(inspect), 'presentation_inventory_required')
            actual = inspect(dict(target))
            need(isinstance(actual, dict) and actual.get('document_reads') == 0,
                 'presentation_inventory_required')
        else:
            actual = host.portfolio_inventory(dict(target))
        need(type(actual) is dict and actual.get('target') == {**target,'branch_id':None}
             and actual.get('complete') is True and hashed(actual.get('evidence_sha256'))
             and digest(checked_portfolio(actual['portfolio'])) == prepared['portfolio_sha256'], 'portfolio_inventory_drift')
        stats = {}
        if scoped and 'index' in actual:
            counters = actual['index']
            need(type(counters) is dict and set(counters) == {'list_pages','document_reads','index_hits',
                 'refreshed_entries','elapsed_ms'} and all(type(v) is int and v >= 0 for v in counters.values())
                 and counters['list_pages'] and counters['document_reads'] == counters['refreshed_entries']
                 == actual['document_reads'], 'looker_index_metrics')
            stats['index'] = dict(counters)
        step('portfolio_bound',evidence_sha256=actual['evidence_sha256'], **stats)
    def current_proof(report):
        in_time()
        from looker_regression import confirm_access
        expected = prepared['looker_selection']['impact']['access_topics']
        if mode == 'qualified_host':
            need('governance' in report, 'looker_governance_required')
        need(report['impact'].get('access_topics', []) == expected, 'restricted_topic_drift')
        need(report['impact'].get('sample_topics') == prepared['looker_selection']['impact']['sample_topics'],
             'looker_sampling_drift')
        if expected or 'governance' in report:
            confirm_access(host, report['context'], report['impact'], report.get('governance'),
                           report['checks_sha256'])

    def inspect_branch(branch):
        in_time()
        from looker_regression import assess
        report = assess(plan, branch, host, yaml_parser, sleep, start=start)
        receipt['regression'] = report
        checked_looker_report(report, plan)
        need(report['status'] == 'matched', 'looker_regression_pending')
        need(digest(read(target['branch_id'])) == digest(branch), 'branch_changed_during_regression')
        portfolio()
        step('looker_regression_checked', report_sha256=digest(report))

    def ownership():
        rows = host.branch_inventory(dict(target))
        need(type(rows) is dict and rows.get('target') == {**target,'branch_id':None} and rows.get('complete') is True
             and hashed(rows.get('evidence_sha256')) and type(rows.get('branches')) is list, 'branch_inventory')
        by_id = {}
        for item in rows['branches']:
            need(type(item) is dict and ident(item.get('id')) and item['id'] not in by_id
                 and type(item.get('merged')) is bool, 'branch_inventory')
            by_id[item['id']] = item
        return rows, by_id
    try:
        mode = host.mode
        need(mode in ('simulation','qualified_host'), 'host_mode')
        receipt['execution_mode'] = mode
        if scoped and callable(getattr(host, 'set_wave_deadline', None)):
            host.set_wave_deadline(deadline)
        main = read(None)
        if action in ('build','maintenance'):
            need(digest(main) == digest(baseline), 'main_changed_since_baseline')
        if action == 'build':
            permit('build')
            branch = read(target['branch_id'])
            for path in prepared['ordered_files']:
                # Check every other file (including unrelated objects) before touching this branch.
                handled = {p:plan['changes'][p] for p in plan['changes'] if branch['authored'].get(p) == plan['changes'][p]}
                need(branch['authored'] == {**baseline['authored'], **handled}, 'branch_authored_drift')
                partial = {**plan,'changes':handled,'resolved_changes':{p:plan['resolved_changes'][p] for p in handled}}
                need(diff_readback(partial,branch,yaml_parser)['qualified'], 'branch_effective_drift')
                for already in handled:
                    if already in plan['new_files']:
                        need(host.has_intent(operation_id('build','branch_write',already)) is True,
                             'new_file_already_on_branch')
                if path not in handled:
                    need(digest(read(None)) == digest(baseline), 'main_changed_since_baseline')
                    perform('build','branch_write',branch,file=path,raw=plan['changes'][path])
                    branch = read(target['branch_id'])
                    need(branch['authored'].get(path) == plan['changes'][path], 'write_outcome_unconfirmed')
            receipt['readback'] = diff_readback(plan,branch,yaml_parser)
            need(receipt['readback']['qualified'] and validate(target['branch_id']), 'branch_validation')
            receipt['status'] = 'branch_verified'
        elif action == 'merge':
            portfolio()
            if digest(main) != digest(baseline):
                # An independent durable intent is essential; matching main alone never proves this wave merged.
                need(host.has_intent(operation_id('merge','merge_branch')) is True, 'main_changed_since_baseline')
                permit('merge')
                step('prior_merge_intent_readback',operation_id=operation_id('merge','merge_branch'))
                if scoped:
                    # Restore the exact pre-merge proof from the operator's durable
                    # intent. The old baseline can no longer be queried on main.
                    report = host.load_looker_report(operation_id('merge','merge_branch'))
                    checked_looker_report(report, plan)
                    current_proof(report)
                    need(report['status'] == 'matched', 'looker_regression_pending')
                    receipt['regression'] = report
                    step('looker_regression_recovered', report_sha256=digest(report))
            else:
                branch = read(target['branch_id'])
                need(diff_readback(plan,branch,yaml_parser)['qualified'] and validate(target['branch_id']), 'unqualified_branch')
                if scoped:
                    inspect_branch(branch)
                    proof = receipt['regression']
                    need(host.save_looker_report(operation_id('merge','merge_branch'), deepcopy(proof))
                         == digest(proof), 'looker_report_not_persisted')
                need(digest(read(None)) == digest(baseline), 'main_changed_since_baseline')
                if scoped:
                    current_proof(proof)
                perform('merge','merge_branch',branch)
                main = read(None)
            receipt['readback'] = diff_readback(plan,main,yaml_parser)
            valid = validate(None)
            need(receipt['readback']['qualified'] and valid, 'merge_main_readback')
            portfolio()
            if scoped:
                # Never substitute model equivalence for a new dashboard's first
                # comparison with its independently captured Looker result.
                initial = set(receipt['regression']['initial_case_ids'])
                matched = True
                if initial:
                    receipt['initial_parity'] = regress(initial_portfolio(plan['portfolio'], initial),
                                                        target, main['revision'], host, sleep=sleep, deadline=deadline)
                    matched = receipt['initial_parity']['status'] == 'matched'
            else:
                receipt['regression'] = regress(plan['portfolio'],target,main['revision'],host,sleep=sleep)
                matched = receipt['regression']['status'] == 'matched'
            need(digest(read(None)) == digest(main), 'main_changed_during_regression')
            receipt['status'] = 'merged_verified' if matched else 'regression_pending'
        elif action == 'regress':
            need(digest(main) == digest(baseline), 'main_changed_since_baseline')
            portfolio()
            if scoped:
                branch = read(target['branch_id'])
                need(diff_readback(plan, branch, yaml_parser)['qualified']
                     and validate(target['branch_id']), 'unqualified_branch')
                inspect_branch(branch)
            else:
                receipt['regression'] = regress(plan['portfolio'],target,main['revision'],host,sleep=sleep)
            need(digest(read(None)) == digest(main), 'main_changed_during_regression')
            receipt['status'] = 'regression_verified' if receipt['regression']['status'] == 'matched' else 'regression_pending'
        elif action == 'cleanup':
            rows, by_id = ownership()
            receipt['unowned_branches'] = sorted(k for k,v in by_id.items() if v.get('owner_wave_id') != plan['wave_id'])
            branch = by_id.get(target['branch_id'])
            need(branch and branch.get('owner_wave_id') == plan['wave_id'] and branch['merged']
                 and hashed(branch.get('creation_evidence_sha256')) and hashed(branch.get('merge_evidence_sha256')),
                 'owned_merged_branch_required')
            receipt['cleanup_offer'] = target['branch_id']
            perform('cleanup','delete_merged_branch',rows)
            _, after = ownership()
            need(target['branch_id'] not in after and all(after.get(k) == v for k,v in by_id.items() if k != target['branch_id']),
                 'cleanup_readback')
            receipt['status'] = 'cleanup_verified'
        else:
            dependency = host.maintenance_dependencies(dict(target),plan['removals'])
            need(type(dependency) is dict and dependency.get('complete') is True and hashed(dependency.get('evidence_sha256'))
                 and dependency.get('main_sha256') == digest(main) and dependency.get('removals_sha256') == digest(plan['removals'])
                 and dependency.get('edges_sha256') == digest(plan['use_before_definition']), 'dependency_inventory_required')
            permit('maintenance')
            permit('rollback')  # Bound to every exact original byte and to this removal set.
            need(validate(None), 'unhealthy_main_before_maintenance')
            applied = []
            current = main
            try:
                for file in prepared['ordered_files']:
                    need(digest(read(None)) == digest(current),'main_changed_during_maintenance')
                    perform('maintenance','main_replace',current,file=file,raw=plan['changes'][file])
                    next_snapshot = read(None)
                    expected = {**current['authored'],file:plan['changes'][file]}
                    need(next_snapshot['authored'] == expected and next_snapshot['schema'] == main['schema'],
                         'main_write_unconfirmed_or_conflicted')
                    applied.append(file)
                    current = next_snapshot
                receipt['readback'] = diff_readback(plan,current,yaml_parser)
                need(receipt['readback']['qualified'] and validate(None),'maintenance_validation')
                receipt['status'] = 'maintenance_verified'
            except (ValueError,OSError,RuntimeError):
                for file in reversed(applied):
                    need(digest(read(None)) == digest(current),'rollback_conflicting_main')
                    perform('rollback','main_restore',current,file=file,raw=baseline['authored'][file])
                    after = read(None)
                    need(after['authored'] == {**current['authored'],file:baseline['authored'][file]}
                         and after['schema'] == main['schema'], 'rollback_unconfirmed')
                    current = after
                if applied:
                    need(current['authored'] == baseline['authored'] and current['resolved'] == baseline['resolved']
                         and validate(None), 'rollback_validation')
                    receipt['status'] = 'rolled_back'
                raise
    except (ValueError,KeyError,TypeError,OSError,RuntimeError,AttributeError) as exc:
        if isinstance(exc, AttributeError) and not scoped:
            raise
        code = str(exc)
        receipt['finding'] = code if re.fullmatch(r'wave\.[a-z0-9_]+',code) else 'wave.host_operation_unverified'
    if scoped:
        end = time.monotonic()
        receipt['wave_elapsed_ms'] = int((end - start) * 1000)
        if end >= deadline:
            receipt.update(status='blocked', finding='wave.looker_time_budget')
    receipt['finished_at'] = utc()
    receipt['receipt_sha256'] = digest(receipt)
    return receipt
