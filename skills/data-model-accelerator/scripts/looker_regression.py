"""Looker dashboard migrations only. No native writer or default credentials.

The trusted host authenticates each query/state, workbook and access population.
Only hashes, dispositions and model identifiers leave this in-memory comparison.
"""
from collections import Counter
from copy import deepcopy
from decimal import Decimal, localcontext
import re
import time

from looker_model_impact import classify
from omni_wave_receipt import checked_governance, digest, encoded, hashed, names, need, looker_selection, promotion_verdict, topic_coverage


def exclusion(impact):
    return 'no_semantic_change' if impact['additions_only'] else 'no_dependency_path'


def replay_archive(plan, receipt, yaml_parser=None):
    """Compare the proposed selection with a prior full merge receipt, without a host.

    A historical source mismatch is a review signal. This cannot establish causality
    or replace fresh checks on the target branch.
    """
    from omni_migration_wave import prepare, verify_receipt

    need(type(plan) is dict and plan.get('action') == 'merge' and 'looker_regression' in plan,
         'looker_archive_plan')
    preview = prepare(plan, yaml_parser)
    selection = preview['looker_selection']
    # A historical plan must be identical apart from the new Looker registration.
    original = {k: v for k, v in plan.items() if k != 'looker_regression'}
    bound = verify_receipt(receipt, original)
    need(bound['observed_status'] in ('merged_verified', 'regression_pending'), 'looker_archive_incomplete')
    excluded, review, findings = {}, [], []
    for row in receipt['regression']['cases']:
        key = row['case_id']
        if key not in selection['candidates']:
            excluded[key] = exclusion(selection['impact'])
            if row['status'] != 'matched':
                review.append(key)
        if row['status'] != 'matched':
            findings.append({'case_id': key, 'historical_status': row['status']})
    return {**selection, 'kind': 'looker_regression_archive_review.v1',
            'status': 'review_required' if findings else 'archive_matched',
            'request_sha256': preview['request_sha256'], 'prior_receipt_sha256': bound['receipt_sha256'],
            'execution_mode': bound['execution_mode'], 'case_count': bound['case_denominator'],
            'excluded': excluded, 'excluded_for_review': review, 'prior_findings': findings,
            'plan_calls': 0, 'data_calls': 0, 'authorization_granted': False, 'native_verified': False}


def selection(plan, resolved, yaml_parser):
    impact = classify(plan['baseline']['resolved'], resolved, plan['new_files'], yaml_parser=yaml_parser)
    return looker_selection(plan, impact)


# Preserve literals, quoted identifiers and line boundaries in vendor-specific syntax.
# When in doubt compare the exact SQL, even if this costs a redundant comparison.
_SQL_PART = re.compile(r"""'(?:''|[^'])*'|"(?:""|[^"])*"|[^\s'"]+|\s+""")


def normalized_sql(sql):
    need(isinstance(sql, str) and sql.strip(), 'looker_empty_sql')
    if any(x in sql for x in ('--', '/*', '$', '\\', '[', chr(96), "'''", '"""')):
        return sql
    tokens = _SQL_PART.findall(sql)
    if ''.join(tokens) != sql:
        return sql
    return ''.join(' ' if t.isspace() else t for t in tokens).strip()


def _plan(value):
    statements = value['statements']
    need(type(statements) is list and statements and 'parameters' in value, 'looker_incomplete_sql')
    return digest([[normalized_sql(s) for s in statements], value['parameters']])


def _rows(result):
    rows, measures, ordered = result['rows'], result['numeric_fields'], result['ordered']
    need(type(rows) is list and type(measures) is list and len(measures) <= 8192
         and all(isinstance(s, str) and s.strip() for s in measures)
         and len(set(measures)) == len(measures) and type(ordered) is bool, 'looker_row_shape')
    columns = set(measures)
    values = []
    with localcontext() as ctx:
        ctx.prec = 6
        for row in rows:
            need(type(row) is dict and columns <= row.keys(), 'looker_measure_columns')
            fixed = []
            for key in measures:
                value = row[key]
                need(value is None or type(value) in (int, float, Decimal), 'looker_non_numeric')
                if value is not None:
                    value = Decimal(str(value))
                    need(value.is_finite(), 'looker_non_finite')
                    value = +value
                fixed.append(value)
            exact = {k: v for k, v in row.items() if k not in columns}
            values.append((encoded(exact), tuple(fixed)))
    return measures, ordered, values if ordered else Counter(values)


def _query(host, context, case, side, phase, deadline, sleep, counters):
    target = dict(context['target'])
    if side == 'main':
        target['branch_id'] = None
    request = {'context_sha256': context['sha256'], 'target': target,
               'revision': context[side + '_revision'], 'case': case, 'phase': phase,
               'planOnly': phase == 'plan'}
    for attempt in range(3):
        left = deadline - time.monotonic()
        need(left > 0, 'looker_time_budget')
        counters['plan_calls' if request['planOnly'] else 'data_calls'] += 1
        value = host.looker_query(deepcopy(request), timeout_seconds=left)
        need(time.monotonic() <= deadline and type(value) is dict
             and value.get('request_sha256') == digest(request), 'looker_request_binding')
        if value.get('http_status') != 429:
            need(value.get('http_status') == 200 and value.get('complete') is True
                 and hashed(value.get('evidence_sha256')), 'looker_query_unverified')
            return value
        delay = value.get('retry_after_seconds', 2 ** attempt)
        need(attempt < 2 and type(delay) in (float, int) and 0 <= delay <= 30
             and delay < deadline - time.monotonic(), 'looker_rate_limited')
        sleep(delay)


def _compare(host, context, case, sample, deadline, sleep, counters, promotion=None):
    proof = []
    def read(side, phase):
        result = _query(host, context, case, side, phase, deadline, sleep, counters)
        proof.append(result['evidence_sha256'])
        return _plan(result) if phase == 'plan' else _rows(result)

    failure = 'plan_failed'
    try:
        before, after = read('main', 'plan'), read('branch', 'plan')
        if before == after and not promotion:
            return 'same_sql', proof
        if sample:
            # A counterexample invalidates the classification. Never turn a sample into a data run.
            return 'plan_failed', proof
        failure = 'FAIL_BRANCH'
        current = read('main', 'execute')
        proposed = read('branch', 'execute')
        repeat = read('main', 'repeat')
        if current != repeat:
            return 'noise_unstable_today', proof
        if current != proposed:
            return 'DIFFERS', proof
        return (promotion_verdict(promotion) if promotion else 'sql_changed_same_rows'), proof
    except (ValueError, TypeError, KeyError, ArithmeticError, OSError, RuntimeError):
        return failure, proof


def confirm_access(host, context, impact, proof, stamp):
    """A supplied receipt never substitutes for an independent, current AC-2 check."""
    if proof is not None or impact['access_topics']:
        checked_governance(proof, context, impact, stamp)
    if getattr(host, 'mode', None) == 'qualified_host' or proof is not None:
        verify = getattr(host, 'verify_private', None)
        need(proof is not None and proof['kind'] == 'looker_governance.v2'
             and callable(verify) and verify(deepcopy(proof)) == stamp, 'looker_private_proof_required')
    if impact['access_topics']:
        verify = getattr(host, 'verify_restricted', None)
        need(callable(verify) and verify(deepcopy(context), deepcopy(proof)) is True,
             'restricted_access_unverified')


def assess(plan, branch, host, yaml_parser, sleep, *, start=None):
    """Run pre-merge/read-only checks on the exact branch that passed readback."""
    start = time.monotonic() if start is None else start
    scope = plan['looker_regression']
    deadline = start + scope['budget_seconds']
    impact = classify(plan['baseline']['resolved'], branch['resolved'], plan['new_files'], yaml_parser=yaml_parser)
    context = {'request_sha256': digest(plan), 'target': plan['target'],
               'main_revision': plan['baseline']['revision'], 'branch_revision': branch['revision'],
               'branch_sha256': digest(branch), 'impact_sha256': digest(impact)}
    context['sha256'] = digest(context)
    # The host re-derives dependencies from live bindings, checks all workbook
    # layers, attests prior parity and validates governed fields, even with no candidates.
    need(time.monotonic() < deadline, 'looker_time_budget')
    checks = host.looker_checks(deepcopy(context), deepcopy(scope), deepcopy(impact))
    need(type(checks) is dict and checks.get('context_sha256') == context['sha256']
         and hashed(checks.get('evidence_sha256'))
         and all(type(checks.get(k)) is int and checks[k] == 0 for k in ('errors', 'warnings', 'shadows'))
         and all(checks.get(k) is True for k in ('all_workbooks', 'access_verified',
                                                'bindings_verified', 'prior_parity_verified')),
         'looker_metadata_checks')
    proof_bundle = checks.get('governance')
    need(time.monotonic() < deadline, 'looker_time_budget')
    if getattr(host, 'mode', None) == 'qualified_host' or 'promotions' in scope or 'topic_regression' in scope:
        need(proof_bundle is not None, 'looker_governance_required')
    confirm_access(host, context, impact, proof_bundle, checks['evidence_sha256'])
    initial = checks.get('initial_case_ids')
    cases = plan['portfolio']['cases']
    need(names(initial) and set(initial) <= {c['case_id'] for c in cases if c['wave_id'] == plan['wave_id']},
         'looker_initial_cases')
    # A first-time tile can depend on fields that do not yet exist on main.
    # Its independent source parity runs after merge, outside regression.
    first = set(initial)
    lookup = getattr(host, 'lookup_cases', None)
    possible = lookup(deepcopy(impact)) if callable(lookup) else None
    selected = looker_selection(plan, impact, first, lookup=possible)
    # Both receipt readers replay without an index. No cache can grant an exclusion.
    if possible is not None:
        need(selected == looker_selection(plan, impact, first), 'looker_index_disagreement')
    samples = set(selected['samples'])
    counters = {'plan_calls': 0, 'data_calls': 0}
    rows = []
    passed = True
    for case in cases:
        key = case['case_id']
        verdict, proof = ('initial_parity_required' if key in first else 'unaffected'), []
        promotion = scope.get('promotions', {}).get(key)
        if key in selected['candidates'] or key in samples:
            verdict, proof = _compare(host, context, case, key in samples, deadline, sleep, counters, promotion)
            if verdict not in ('same_sql', 'sql_changed_same_rows', 'promotion_same_rows', 'row_limit_lifted'):
                passed = False
        row = {'case_id': key, 'verdict': verdict, 'evidence': proof}
        if promotion:
            row['promotion'] = deepcopy(promotion)
        if verdict == 'unaffected':
            row['reason'] = exclusion(impact)
        rows.append(row)
    return {'kind': scope['kind'], 'context': context, **selected,
            **topic_coverage(plan, selected, first, rows),
            **({'governance': proof_bundle} if proof_bundle is not None else {}),
            'portfolio_sha256': digest(plan['portfolio']), 'checks_sha256': checks['evidence_sha256'],
            'initial_case_ids': initial, 'candidate_count': len(selected['candidates']),
            'cases': rows, **counters, 'elapsed_ms': int((time.monotonic() - start) * 1000),
            'status': 'matched' if passed else 'pending_or_mismatched'}
