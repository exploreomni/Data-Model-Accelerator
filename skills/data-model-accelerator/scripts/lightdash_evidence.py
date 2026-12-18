"""Lightdash-only evidence checks used by DMA and both resume paths.

The trusted host supplies independent observations. These checks detect inconsistent
claims and stale scope. Neither the records nor their hashes authenticate a user.
"""
from hashlib import sha256
import json
import re


_REQUIRED = {'allowed', 'denied', 'missing_attribute'}
_CASES = _REQUIRED | {'restricted'}
_PAIR = {'source_sha256', 'target_sha256'}
_FULL = _PAIR | {'case', 'source_subject', 'target_subject', 'scope_sha256', 'ran', 'passed', 'status',
                 'expected_rows', 'source_rows', 'target_rows'}


def _text(value):
    return type(value) is str and 0 < len(value) <= 512 and value.isprintable() and value.strip() == value


def _pin(value):
    return type(value) is str and re.fullmatch('[a-f0-9]{64}', value) is not None


def source_known(access):
    """An explicitly empty list differs from unavailable or malformed metadata."""
    if type(access) is not dict or set(access) != {'content_permissions', 'user_attributes'}:
        return False
    permissions, attributes = access['content_permissions'], access['user_attributes']
    return (type(permissions) is list and type(attributes) is list
            and all(_text(item) or (type(item) is dict and set(item) == {'space', 'role'}
                                   and all(map(_text, item.values()))) for item in permissions)
            and all(map(_text, attributes)))


def comparison_scope(wave, target, row, observation):
    """Pin the complete observation, excluding only circular hashes and sibling checks."""
    scope = dict(wave={k: v for k, v in wave.items() if k != 'target_sha256'},
                 model_id=target['model_id'], revision=target['revision'], revision_sha256=target['revision_sha256'],
                 mapping={k: v for k, v in row.items() if k not in ('checks', 'row_comparison')},
                 observation={k: v for k, v in observation.items() if k != 'scope_sha256'})
    return sha256(json.dumps(scope, sort_keys=True, ensure_ascii=False, allow_nan=False,
                             separators=(',', ':')).encode()).hexdigest()


def _observed(check, case, wave, target, row):
    subject = check['source_subject']
    counts = [check[k] for k in ('expected_rows', 'source_rows', 'target_rows')]
    return (check['case'] == case and check['status'] == 'passed'
            and check['ran'] is True and check['passed'] is True
            and _text(subject) and subject == check['target_subject']
            and all(type(n) is int and n >= 0 for n in counts) and len(set(counts)) == 1
            and (case not in ('denied', 'missing_attribute') or counts[0] == 0)
            and (case not in ('allowed', 'restricted') or counts[0] > 0)
            and check['scope_sha256'] == comparison_scope(wave, target, row, check))


def comparison_level(row, wave, target):
    """Return None on any conflict. Legacy pairs can only support offline planning."""
    # A failed or partial parent must not be hidden behind successful nested pairs.
    expected = {'source_id', 'target_id', 'kind', 'scope', 'definition', 'evidence_sha256', 'checks'}
    if row['kind'] == 'sql_chart':
        expected.add('row_comparison')
    if row.keys() != expected:
        return None
    checks = row.get('checks')
    if type(checks) is not dict or not _REQUIRED <= checks.keys() <= _CASES:
        return None
    cases = dict(checks)
    if row['kind'] == 'sql_chart':
        cases['rows'] = row.get('row_comparison')
    pins, shapes = set(), set()
    for case, check in cases.items():
        if (type(check) is not dict or not _pin(check.get('source_sha256'))
                or check['source_sha256'] != check.get('target_sha256') or check['source_sha256'] in pins):
            return None
        pins.add(check['source_sha256'])
        if check.keys() == _PAIR:
            shapes.add('summary')
        elif check.keys() == _FULL and _observed(check, case, wave, target, row):
            shapes.add('bound')
        else:
            return None
    if len(shapes) != 1:
        return None
    if 'bound' in shapes:
        # A single account in one role cannot demonstrate the other role scenarios.
        if checks.keys() != _CASES or len({v['source_subject'] for v in checks.values()}) != len(_CASES):
            return None
    return shapes.pop()


def recheck(report, wave, semantic, target):
    """Re-evaluate scoped evidence even for a pinned report from an older DMA."""
    if not source_known(semantic.get('access')):
        return None
    candidates = {}
    for section, kind in (('access', 'access'), ('definitions', 'sql_chart')):
        rows = target.get(section, [])
        if type(rows) is not list:
            return None
        for row in rows:
            if type(row) is not dict:
                return None
            if row.get('kind') == kind and _text(row.get('source_id')):
                candidates.setdefault(row['source_id'], []).append(row)
    covered, seen, levels = set(), set(), set()
    for mapping in report['mappings']:
        if mapping.get('kind') not in ('access', 'sql_chart'):
            continue
        sid = mapping.get('source_id')
        if not _text(sid) or sid in seen or len(candidates.get(sid, ())) != 1:
            return None
        seen.add(sid)
        row = candidates[sid][0]
        if (not _text(row.get('target_id')) or not _pin(row.get('evidence_sha256'))
                or row.get('scope') != 'shared' or type(row.get('definition')) is not dict
                or any(mapping.get(k) != row[k] for k in ('kind', 'definition', 'target_id', 'evidence_sha256'))):
            return None
        if row['kind'] == 'access':
            covered.update(mapping['assets'])
        levels.add(comparison_level(row, wave, target))
    selected = {r['asset_type'] + ':' + r['asset_id'] for r in wave['selected']}
    if covered != selected or len(levels) != 1:
        return None
    return levels.pop()
