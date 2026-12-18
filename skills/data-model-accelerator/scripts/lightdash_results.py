"""Compare complete, normalized Lightdash and Omni observations without retaining data."""
import math


_SECTIONS = {'rows': 'row_difference', 'subtotals': 'subtotal_difference', 'totals': 'total_difference'}
_DENIED = ('denied', 'missing_attribute')


def _scalar(value):
    return (value is None or type(value) in (str, int, bool)
            or (type(value) is float and math.isfinite(value)))


def _valid(result):
    if (type(result) is not dict or result.keys() != {'columns', 'complete', *_SECTIONS}
            or result['complete'] is not True):
        return False
    columns = result['columns']
    if (type(columns) is not list or not columns
            or not all(type(c) is str and c and c.isprintable() and c == c.strip() for c in columns)
            or len(set(columns)) != len(columns)):
        return False
    for section in _SECTIONS:
        rows = result[section]
        if type(rows) is not list or (section == 'totals' and len(rows) > 1):
            return False
        for row in rows:
            if type(row) is not list or len(row) != len(columns) or not all(map(_scalar, row)):
                return False
    return True


def compare(source, target, role):
    """Return a stable failure code or None. The caller verifies positive controls."""
    if type(role) is not str or role not in ('allowed', 'restricted', *_DENIED):
        return 'invalid_result'
    if not _valid(source) or not _valid(target):
        return 'invalid_result'
    if role in _DENIED and any(result[section] for result in (source, target) for section in _SECTIONS):
        return 'access_difference'
    if source['columns'] != target['columns']:
        return 'column_difference'
    for section, reason in _SECTIONS.items():
        left, right = source[section], target[section]
        if len(left) != len(right):
            return reason
        for expected, actual in zip(left, right):
            # JSON booleans, integers and floats can compare equal in Python.
            if any(type(a) is not type(b) or a != b for a, b in zip(expected, actual)):
                return reason
    return None
