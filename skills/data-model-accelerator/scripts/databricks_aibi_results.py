"""Compare bounded, typed AI/BI observations without storing rows or exposing values.

The host independently verifies each subject, observation, data cut and policy.
The approved policy supplies ordered keys (including repeats), masked cells by
section in mask order, and the exact permitted exposure references. Each reference
must identify the resource and its visible field and row scope. Columns carry
units and optional fixed scale or preapproved absolute floating-point tolerance.
"""

from datetime import date, datetime
from decimal import Decimal
from fractions import Fraction
import math
import re


_SECTIONS = {'rows': 'row_difference', 'subtotals': 'subtotal_difference', 'totals': 'total_difference'}
_NEGATIVE = ('denied', 'missing_attribute')
_SURFACES = ('hidden', 'drill', 'download')
_META = {'columns', 'limit', 'refreshed_at', 'subject', 'masks', *_SURFACES}
_TYPES = ('integer', 'text', 'boolean', 'decimal', 'currency', 'float', 'date', 'timestamp')
_MAX_ROWS = 100_000
_MAX_CELLS = 500_000
_MAX_TEXT = 8_000_000
_NUMBER = re.compile(r'-?(?:0|[1-9][0-9]*)(?:\.([0-9]+))?')
_STAMP = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}'
                    r'(?:\.[0-9]{1,6})?(?:Z|[+-](?:(?:0[0-9]|1[0-3]):[0-5][0-9]|14:00))')


def _need(ok):
    if not ok:
        raise ValueError('databricks_aibi.invalid_result_evidence')


def _ref(value):
    return type(value) is str and 0 < len(value) <= 512 and value.isprintable() and value.strip() == value


def _refs(values):
    _need(type(values) is list and len(values) <= 256 and all(map(_ref, values))
          and len(values) == len(set(values)))


def _timestamp(value):
    _need(type(value) is str and _STAMP.fullmatch(value) and not value.endswith('-00:00'))
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        raise ValueError('databricks_aibi.invalid_result_evidence') from None


def _number(value, scale=None):
    _need(type(value) is str and len(value) <= 41)
    match = _NUMBER.fullmatch(value)
    _need(match and len(value.lstrip('-').replace('.', '').lstrip('0')) <= 38)
    if scale is not None:
        _need(len(match[1] or '') == scale)
    return Decimal(value)


def _metadata(record):
    columns = record['columns']
    _need(type(columns) is list and 0 < len(columns) <= 256)
    names = []
    for col in columns:
        _need(type(col) is dict and _ref(col.get('name')) and _ref(col.get('unit'))
              and type(col.get('type')) is str and col['type'] in _TYPES)
        names.append(col['name'])
        fields = {'name', 'type', 'unit'}
        if col['type'] in ('decimal', 'currency'):
            fields.add('scale')
            _need(type(col.get('scale')) is int and 0 <= col['scale'] <= 38)
        if col['type'] == 'float':
            fields.add('tolerance')
            _need(_number(col.get('tolerance')) >= 0)
        _need(col.keys() == fields)
    _need(len(names) == len(set(names)) and _ref(record['subject']))
    _need(record['limit'] is None or type(record['limit']) is int and 0 < record['limit'] <= 2**63 - 1)
    _timestamp(record['refreshed_at'])
    for key in ('masks', *_SURFACES):
        _refs(record[key])
    _need(set(record['masks']) <= set(names))
    return names


def _cell(value, col):
    if value is None:
        return
    kind = col['type']
    if kind == 'text':
        _need(type(value) is str and len(value) <= 65_536
              and not re.search(r'[\ud800-\udfff]', value))
    elif kind == 'integer':
        _need(type(value) is int and value.bit_length() <= 128)
    elif kind == 'boolean':
        _need(type(value) is bool)
    elif kind == 'float':
        _need(type(value) is float and math.isfinite(value))
    elif kind == 'date':
        _need(type(value) is str and re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value))
        try:
            date.fromisoformat(value)
        except ValueError:
            raise ValueError('databricks_aibi.invalid_result_evidence') from None
    elif kind == 'timestamp':
        _timestamp(value)
    else:
        _number(value, col['scale'])


def _matrix(rows, columns):
    _need(type(rows) is list and len(rows) <= _MAX_ROWS and len(rows) * len(columns) <= _MAX_CELLS)
    remaining = _MAX_TEXT
    for row in rows:
        _need(type(row) is list and len(row) == len(columns))
        for value, col in zip(row, columns):
            if type(value) is str:
                remaining -= len(value)
                _need(remaining >= 0)
            _cell(value, col)


def _sections(record, columns):
    for section in _SECTIONS:
        _matrix(record[section], columns)
    _need(len(record['totals']) <= 1)


def _policy(policy, role):
    _need(type(role) is str and role in ('allowed', 'restricted', *_NEGATIVE)
          and type(policy) is dict and policy.get('role') == role)
    fields = _META | {'role', 'keys', 'expected_keys'}
    allow_empty = policy.get('allow_empty', False)
    _need(type(allow_empty) is bool)
    if 'allow_empty' in policy:
        fields.add('allow_empty')
    if policy.get('masks'):
        fields.add('mask_values')
    _need(policy.keys() == fields)
    names = _metadata(policy)
    _refs(policy['keys'])
    _need(policy['keys'] and set(policy['keys']) <= set(names))
    keys = [names.index(name) for name in policy['keys']]
    _matrix(policy['expected_keys'], [policy['columns'][i] for i in keys])
    if role in _NEGATIVE:
        _need(not allow_empty and not any(policy[k] for k in ('expected_keys', 'masks', *_SURFACES)))
    else:
        _need(bool(policy['expected_keys']) != allow_empty
              and (policy['limit'] is None or len(policy['expected_keys']) <= policy['limit']))
    masks = [names.index(name) for name in policy['masks']]
    if masks:
        expected = policy['mask_values']
        _need(type(expected) is dict and expected.keys() == _SECTIONS.keys())
        _sections(expected, [policy['columns'][i] for i in masks])
        _need(len(expected['rows']) == len(policy['expected_keys']))
    return keys, masks


def check_policy(policy, role):
    """Validate the approved case before acquiring observations.

    The host may set allow_empty only on an independently confirmed non-default
    control state. Default allowed and restricted cases need visible controls.
    """
    _policy(policy, role)


def _projection_matches(rows, indices, expected):
    return len(rows) == len(expected) and all(
        all(row[index] == value for index, value in zip(indices, values))
        for row, values in zip(rows, expected))


def _equal(left, right, tolerances):
    if len(left) != len(right):
        return False
    for a, b in zip(left, right):
        for x, y, tolerance in zip(a, b, tolerances):
            if x != y and (not tolerance or x is None or y is None
                           or abs(Fraction(str(x)) - Fraction(str(y))) > tolerance):
                return False
    return True


def compare(source, target, role, policy):
    """Return fixed issue codes. Incomplete or malformed evidence raises ValueError."""
    keys, masks = _policy(policy, role)
    issues = set()
    for observed in (source, target):
        _need(type(observed) is dict and observed.keys() == _META | {'complete', *_SECTIONS}
              and observed['complete'] is True)
        _metadata(observed)
        _sections(observed, observed['columns'])
        if observed['subject'] != policy['subject']:
            issues.add('subject_difference')
        if observed['limit'] != policy['limit'] or (
                observed['limit'] is not None and len(observed['rows']) > observed['limit']):
            issues.add('limit_difference')
        if _timestamp(observed['refreshed_at']) != _timestamp(policy['refreshed_at']):
            issues.add('refresh_difference')
        for field in _SURFACES:
            if set(observed[field]) != set(policy[field]):
                issues.add(field + '_difference')
        if role in _NEGATIVE:
            if any(observed[k] for k in (*_SECTIONS, *_SURFACES, 'masks')):
                issues.add('access_difference')
        elif not observed['rows'] and not policy.get('allow_empty'):
            issues.add('access_difference')
        if observed['columns'] != policy['columns']:
            issues.add('column_difference')
            continue
        if not _projection_matches(observed['rows'], keys, policy['expected_keys']):
            issues.add('population_difference')
        if observed['masks'] != policy['masks'] or (masks and any(
                not _projection_matches(observed[k], masks, policy['mask_values'][k]) for k in _SECTIONS)):
            issues.add('mask_difference')
    if 'column_difference' not in issues:
        tolerances = [Fraction(col['tolerance']) if col['type'] == 'float' else None for col in policy['columns']]
        for key, reason in _SECTIONS.items():
            if not _equal(source[key], target[key], tolerances):
                issues.add(reason)
    return sorted(issues)
