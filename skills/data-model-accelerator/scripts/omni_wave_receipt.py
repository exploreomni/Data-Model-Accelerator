"""Transport-independent contract used by the DMA producer and OAA evidence consumer."""
from collections import Counter, defaultdict
from datetime import datetime
import hashlib
import json
import re
from urllib.parse import urlsplit


VERSION = 1
ACTIONS = ('build', 'merge', 'maintenance', 'cleanup', 'regress')
RECEIPT = 'omni_migration_wave_receipt'
ID = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_.:-]{0,199}\Z')
HASH = re.compile(r'[a-f0-9]{64}\Z')
MAX_CASES = 8192


def need(value, code):
    if not value:
        raise ValueError('wave.' + code)


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def hashed(value):
    return isinstance(value, str) and bool(HASH.fullmatch(value))


def ident(value):
    return isinstance(value, str) and bool(ID.fullmatch(value))


def names(values):
    return type(values) is list and len(values) <= MAX_CASES and all(ident(v) for v in values) and len(set(values)) == len(values)


def checked_target(target):
    need(type(target) is dict and set(target) == {'instance_url','model_id','branch_id'}, 'target')
    parsed = urlsplit(target['instance_url'])
    need(parsed.scheme == 'https' and parsed.netloc == parsed.hostname and parsed.hostname
         and not (parsed.path or parsed.query or parsed.fragment) and ident(target['model_id'])
         and ident(target['branch_id']) and target['branch_id'] != target['model_id']
         and target['branch_id'].casefold() not in ('main','published','default'), 'target')
    return target


def checked_portfolio(portfolio):
    need(type(portfolio) is dict and set(portfolio) == {'wave_ids','dashboard_ids','cases'}
         and names(portfolio['wave_ids']) and names(portfolio['dashboard_ids']), 'portfolio')
    cases = portfolio['cases']
    need(type(cases) is list and 0 < len(cases) <= MAX_CASES, 'portfolio_cases')
    ids = set()
    for case in cases:
        need(type(case) is dict and set(case) == {'case_id','wave_id','dashboard_id','expected_sha256','query_sha256','state_sha256'}
             and all(ident(case[k]) for k in ('case_id','wave_id','dashboard_id'))
             and all(hashed(case[k]) for k in ('expected_sha256','query_sha256','state_sha256'))
             and case['case_id'] not in ids, 'portfolio_case')
        ids.add(case['case_id'])
    need(set(portfolio['dashboard_ids']) == {c['dashboard_id'] for c in cases}
         and set(portfolio['wave_ids']) == {c['wave_id'] for c in cases}, 'portfolio_coverage')
    return portfolio


def checked_looker_scope(scope, portfolio):
    """A typed Looker dashboard migration carries an exact, independently verified roster."""
    cases = checked_portfolio(portfolio)['cases']
    need(type(scope) is dict and set(scope) == {
        'kind', 'platform', 'mode', 'surface', 'bindings', 'sample_size', 'budget_seconds', 'full_sweep'
    } and scope['kind'] == 'looker_model_regression.v1' and scope['mode'] == 'migration'
        and scope['platform'] == 'looker' and scope['surface'] == 'dashboard'
        and type(scope['full_sweep']) is bool
        and type(scope['sample_size']) is int and 0 <= scope['sample_size'] <= MAX_CASES
        and type(scope['budget_seconds']) is int and 1 <= scope['budget_seconds'] <= 3600,
        'looker_regression_scope')
    bindings = scope['bindings']
    need(type(bindings) is dict and set(bindings) == {c['case_id'] for c in cases}, 'looker_case_inventory')
    for case in cases:
        binding = bindings[case['case_id']]
        need(type(binding) is dict and set(binding) == {
            'case_sha256', 'tile_id', 'topics', 'fields', 'views', 'complete'
        } and binding['case_sha256'] == digest(case) and ident(binding['tile_id'])
            and type(binding['complete']) is bool
            and all(names(binding[k]) for k in ('topics', 'fields', 'views')), 'looker_case_binding')
    return scope


def looker_reasons(impact, binding):
    """Explain why the verified tile binding needs comparison. Empty means excluded."""
    if impact['additions_only']:
        return []
    if impact['global_impact']:
        return ['model_scope']
    if (not isinstance(binding, dict) or binding.get('complete') is not True
            or not all(isinstance(binding.get(k), list) and all(isinstance(s, str) for s in binding[k])
                       for k in ('topics', 'views', 'fields'))):
        return ['incomplete_binding']
    topics, views, fields = set(binding['topics']), set(binding['views']), set()
    for ref in binding['fields']:
        match = re.fullmatch(r'(?P<view>\w+)\.(?P<field>\w+)(?:\[\w+\])?', ref, re.ASCII)
        if not match or not match['view']:
            return ['incomplete_binding']
        fields.add(match['view'] + '.' + match['field'])
        views.add(match['view'])
    if not topics or not views:
        return ['incomplete_binding']
    result = []
    if fields.intersection(impact['fields']):
        result.append('field_dependency')
    if views.intersection(impact['views']):
        result.append('view_dependency')
    if topics.intersection(impact['topics']):
        result.append('topic_dependency')
    if any(a in views and b in views for a, b in impact['relationships']):
        result.append('relationship_dependency')
    if any(t in topics and v in views for t, v in impact['routes']):
        result.append('join_path')
    return sorted(result)


def looker_selection(plan, impact, initial=()):
    """Select whole tiles. Replay the identical selection in both receipt verifiers."""
    scope = plan['looker_regression']
    bindings = scope['bindings']
    cases = plan['portfolio']['cases']
    groups = defaultdict(list)
    for case in cases:
        key = case['case_id']
        if key not in initial:
            groups[case['dashboard_id'], case['wave_id'], bindings[key]['tile_id']].append(key)
    candidates = {}
    for group in groups.values():
        hits = sorted({why for key in group for why in looker_reasons(impact, bindings[key])})
        if scope['full_sweep'] or hits:
            for key in group:
                candidates[key] = ['explicit_full_sweep'] if scope['full_sweep'] else hits
    samples = set()
    if impact['additions_only'] and not candidates and scope['sample_size']:
        per_topic = Counter()
        edited = set(impact['edited_topics'])
        for identity in sorted(groups):
            group = groups[identity]
            topics = {t for key in group for t in bindings[key]['topics']}
            for topic in edited.intersection(topics):
                if per_topic[topic] < scope['sample_size']:
                    per_topic[topic] += 1
                    samples.update(group)
    return {'impact': impact, 'candidates': candidates, 'samples': sorted(samples)}


def checked_looker_report(report, plan):
    """Account for every case, including exclusions. Never count exclusions as parity executions."""
    scope = checked_looker_scope(plan['looker_regression'], plan['portfolio'])
    cases = plan['portfolio']['cases']
    need(type(report) is dict and report.get('kind') == scope['kind']
         and report.get('portfolio_sha256') == digest(plan['portfolio'])
         and hashed(report.get('checks_sha256')), 'looker_report')
    context = report['context']
    selected = {k: report[k] for k in ('impact', 'candidates', 'samples')}
    need(context['target'] == plan['target'] and context['request_sha256'] == digest(plan)
         and context['main_revision'] == plan['baseline']['revision'] and hashed(context['branch_sha256'])
         and context['impact_sha256'] == digest(selected['impact'])
         and context['sha256'] == digest({k: v for k, v in context.items() if k != 'sha256'}),
         'looker_report_context')
    need(names(report['initial_case_ids']), 'looker_initial_cases')
    first = set(report['initial_case_ids'])
    need(selected == looker_selection(plan, selected['impact'], first), 'looker_selection_changed')
    ids = set(scope['bindings'])
    candidates, samples = report['candidates'], report['samples']
    need(type(candidates) is dict and set(candidates) <= ids
         and all(type(why) is list and why and all(isinstance(r, str) and r for r in why)
                 for why in candidates.values())
         and names(samples) and set(samples) <= ids - set(candidates)
         and (not scope['full_sweep'] or set(candidates) == ids - first)
         and type(report['candidate_count']) is int and report['candidate_count'] == len(candidates)
         and first <= {
             c['case_id'] for c in cases if c['wave_id'] == plan['wave_id']}
         and all(type(report[k]) is int and report[k] >= 0 for k in ('data_calls', 'plan_calls', 'elapsed_ms'))
         and type(report['cases']) is list and len(report['cases']) == len(cases), 'looker_report_scope')
    counts = {'unaffected': 0, 'initial_parity_required': 0, 'same_sql': 0, 'sql_changed_same_rows': 0, 'DIFFERS': 0,
              'FAIL_BRANCH': 0, 'plan_failed': 0, 'noise_unstable_today': 0}
    selected_ids = set(candidates).union(samples)
    grouped = {}
    for case, row in zip(cases, report['cases']):
        key, verdict, proof = row['case_id'], row['verdict'], row['evidence']
        need(key == case['case_id'] and verdict in counts
             and (verdict == 'initial_parity_required') == (key in first)
             and (verdict == 'unaffected') == (key not in selected_ids and key not in first)
             and (key in candidates or verdict in ('unaffected', 'initial_parity_required', 'same_sql', 'plan_failed'))
             and type(proof) is list and all(hashed(v) for v in proof) and len(proof) <= 5
             and (verdict != 'same_sql' or len(proof) == 2)
             and (verdict != 'sql_changed_same_rows' or len(proof) == 5), 'looker_report_case')
        group = case['dashboard_id'], case['wave_id'], scope['bindings'][key]['tile_id']
        need(grouped.setdefault(group, key in first) == (key in first), 'looker_partial_initial_tile')
        counts[verdict] += 1
    passed = len(first) + sum(counts[k] for k in ('unaffected', 'same_sql', 'sql_changed_same_rows')) == len(cases)
    need(report['status'] == ('matched' if passed else 'pending_or_mismatched'), 'looker_report_status')
    if passed:
        need(2 * len(selected_ids) <= report['plan_calls'] <= 6 * len(selected_ids)
             and 3 * counts['sql_changed_same_rows'] <= report['data_calls'] <= 9 * counts['sql_changed_same_rows'],
             'looker_report_counts')
    return counts


def _initial_parity(value, plan, report):
    ids = set(report['initial_case_ids'])
    if not ids:
        need(value.get('initial_parity') is None, 'looker_unexpected_initial_parity')
        return True
    portfolio = initial_portfolio(plan['portfolio'], ids)
    evidence = value.get('initial_parity')
    need(type(evidence) is dict and evidence.get('portfolio_sha256') == digest(portfolio)
         and len(evidence['cases']) == len(ids), 'looker_initial_parity')
    for case, row in zip(portfolio['cases'], evidence['cases']):
        need(all(row.get(k) == case[k] for k in ('case_id', 'dashboard_id', 'wave_id'))
             and row.get('status') in ('matched', 'mismatch', 'unverified', 'rate_limited')
             and type(row.get('attempts')) is int and 1 <= row['attempts'] <= 3
             and (row['status'] not in ('matched', 'mismatch') or hashed(row.get('evidence_sha256'))),
             'looker_initial_parity')
    matched = all(row['status'] == 'matched' for row in evidence['cases'])
    need(evidence.get('status') == ('matched' if matched else 'pending_or_mismatched'), 'looker_initial_status')
    return matched


def initial_portfolio(portfolio, ids):
    cases = [case for case in portfolio['cases'] if case['case_id'] in ids]
    return {'cases': cases, 'dashboard_ids': sorted({c['dashboard_id'] for c in cases}),
            'wave_ids': sorted({c['wave_id'] for c in cases})}


def verify_receipt(value, plan):
    """Bind a supplied host report. This consumes evidence and gives no permission to write."""
    need(type(plan) is dict and plan.get('kind') == 'omni_migration_wave'
         and type(plan.get('schema_version')) is int and plan['schema_version'] == VERSION
         and ident(plan.get('wave_id')) and plan.get('action') in ACTIONS, 'plan')
    target = checked_target(plan['target'])
    portfolio = checked_portfolio(plan['portfolio'])
    scoped = 'looker_regression' in plan
    if scoped:
        need(plan['action'] in ('build', 'merge', 'regress'), 'looker_regression_action')
        checked_looker_scope(plan['looker_regression'], portfolio)
    request_hash = digest(plan)
    need(type(value) is dict and type(value.get('schema_version')) is int and value['schema_version'] == VERSION
         and value.get('kind') == RECEIPT and value.get('target') == target
         and value.get('wave_id') == plan['wave_id'] and value.get('action') == plan['action']
         and value.get('request_sha256') == request_hash and type(value.get('steps')) is list
         and value.get('execution_mode') in ('simulation','qualified_host') and type(value.get('approvals')) is list
         and value.get('native_verified') is False and value.get('external_authorization_conferred') is False
         and value.get('receipt_sha256') == digest({k:v for k,v in value.items() if k != 'receipt_sha256'}),
         'receipt_binding')
    statuses = {'build':['branch_verified'], 'merge':['merged_verified','regression_pending'],
                'regress':['regression_verified','regression_pending'], 'maintenance':['rolled_back','maintenance_verified'],
                'cleanup':['cleanup_verified']}
    status = value.get('status')
    need(status in ['blocked', *statuses[plan['action']]], 'receipt_status')
    def when(stamp):
        t = datetime.fromisoformat(stamp.replace('Z','+00:00'))
        need(t.tzinfo is not None,'receipt_time')
        return t
    at = when(value['started_at'])
    for row in value['steps']:
        need(type(row) is dict and ident(row.get('event')) and when(row['at']) >= at,'receipt_step')
        at = when(row['at'])
    need(when(value['finished_at']) >= at, 'receipt_time')
    phases = set()
    for approval in value['approvals']:
        phase = approval['phase']
        need(phase in {'build','merge','maintenance','rollback','cleanup'} and type(approval['reference']) is str
             and approval['reference'].strip() and approval['binding_sha256'] ==
             digest({'request_sha256':request_hash,'target':target,'phase':phase}), 'receipt_approval')
        phases.add(phase)
    if status != 'blocked':
        if plan['action'] != 'regress':
            need(plan['action'] in phases, 'receipt_approval')
        if plan['action'] == 'maintenance':
            need('rollback' in phases,'receipt_approval')
        if plan['action'] in ('build','merge','maintenance'):
            scope = {**target,'branch_id':target['branch_id'] if plan['action'] == 'build' else None}
            val = value.get('validation') or {}
            need(val.get('target') == scope and val.get('status') == 'passed' and hashed(val.get('evidence_sha256')),
                 'receipt_validation')
            if status != 'rolled_back':
                rb = value.get('readback') or {}
                need(rb.get('qualified') is True and hashed(rb.get('snapshot_sha256')),'receipt_readback')
    counts = {k:0 for k in ('matched','mismatch','unverified','rate_limited','not_run')}
    assessment = value.get('regression')
    if scoped and plan['action'] in ('regress', 'merge') and (assessment is not None or status != 'blocked'):
        counts = checked_looker_report(assessment, plan)
        if status != 'blocked':
            need(assessment['status'] == 'matched', 'looker_premerge_required')
            if plan['action'] == 'merge':
                matched = _initial_parity(value, plan, assessment)
                need(matched == (status == 'merged_verified'), 'looker_initial_status')
            else:
                need(status == 'regression_verified', 'looker_report_status')
    elif plan['action'] in ('regress','merge') and (assessment is not None or status != 'blocked'):
        need(type(assessment) is dict,'receipt_regression')
        rows = assessment.get('cases')
        need(assessment.get('portfolio_sha256') == digest(portfolio) and type(rows) is list
             and len(rows) == len(portfolio['cases']), 'receipt_regression')
        for case, row in zip(portfolio['cases'],rows):
            need(type(row) is dict and all(row.get(k) == case[k] for k in ('case_id','dashboard_id','wave_id'))
                 and type(row.get('attempts')) is int and 1 <= row['attempts'] <= 3 and
                 row.get('status') in ('matched','mismatch','rate_limited','unverified'),'receipt_parity_case')
            if row['status'] in ('matched','mismatch'):
                need(hashed(row.get('evidence_sha256')), 'receipt_parity_evidence')
            counts[row['status']] += 1
        matched = counts['matched'] == len(rows)
        need((status == 'blocked' or matched == (status != 'regression_pending')) and assessment.get('status') ==
             ('matched' if matched else 'pending_or_mismatched'), 'receipt_regression')
    else:
        need(assessment is None,'unexpected_receipt_regression')
        counts['not_run'] = len(portfolio['cases'])
    return {'status':'supplied_receipt_bound','observed_status':status,'request_sha256':request_hash,
            'receipt_sha256':value['receipt_sha256'],'execution_mode':value['execution_mode'],
            'case_denominator':len(portfolio['cases']),'case_status_counts':counts,
            'native_verified':False,'external_authorization_conferred':False}
