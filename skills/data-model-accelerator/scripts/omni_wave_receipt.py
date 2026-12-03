"""Transport-independent contract used by the DMA producer and OAA evidence consumer."""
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


def verify_receipt(value, plan):
    """Bind a supplied host report. This consumes evidence and gives no permission to write."""
    need(type(plan) is dict and plan.get('kind') == 'omni_migration_wave'
         and type(plan.get('schema_version')) is int and plan['schema_version'] == VERSION
         and ident(plan.get('wave_id')) and plan.get('action') in ACTIONS, 'plan')
    target = checked_target(plan['target'])
    portfolio = checked_portfolio(plan['portfolio'])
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
    if plan['action'] in ('regress','merge') and (assessment is not None or status != 'blocked'):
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
