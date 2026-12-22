"""Dependency preflight shared by the two Start Omni hosts.

Only the operator can supply the authenticated evidence provider. Neither a
project file nor a tool request can grant authority. This module does no I/O.
"""
from datetime import datetime, timezone
import hashlib
import json
import re
from urllib.parse import urlsplit


RULE = "For all migrations, refactors and new builds, vet direct, transitive and bundled dependencies before adding, changing or loading them. Check reuse, provenance, license, advisories and exact version and SHA-256 pins. Require scoped human approval. Hold the affected step if evidence is missing."
EVIDENCE = ('reuse', 'provenance', 'license', 'advisories', 'transitive', 'bundled', 'permissions')
ACTIONS = ('add', 'update', 'acquire', 'install', 'import', 'build', 'execute', 'activate')


class Hold(ValueError):
    """Fixed public reason. Never report supplied metadata, paths or credentials."""


def _need(ok, reason='invalid_dependency_scope'):
    if not ok:
        raise Hold(reason)


def _pin(value):
    return type(value) is str and re.fullmatch('[0-9a-f]{64}', value) is not None


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False).encode('utf-8')).hexdigest()


def _date(value):
    _need(type(value) is str, 'invalid_review_date')
    try:
        date = datetime.fromisoformat(value.replace('Z', '+00:00'))
        _need(date.tzinfo is not None, 'invalid_review_date')
        return date.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise Hold('invalid_review_date') from None


def check_review(scope_sha256, record):
    """Check the authenticated host's evidence for this exact closure and use."""
    _need(type(record) is dict and set(record) == {
        'scope_sha256', 'reviewed_at', 'expires_at', 'verdict', 'open_advisories', 'evidence'
    } and record.get('scope_sha256') == scope_sha256
          and _pin(scope_sha256), 'dependency_review_required')
    _need(_date(record.get('reviewed_at')) <= datetime.now(timezone.utc) < _date(record.get('expires_at')),
          'dependency_review_stale')
    _need(type(record.get('open_advisories')) is int and record['open_advisories'] == 0
          and record.get('verdict') == 'cleared', 'dependency_review_blocked')
    proof = record.get('evidence')
    _need(type(proof) is dict and set(proof) == set(EVIDENCE)
          and all(_pin(value) for value in proof.values()), 'dependency_evidence_incomplete')
    return digest(record)


def _validate(scope):
    _need(type(scope) is dict and set(scope) == {'action', 'context_sha256', 'packages'})
    _need(scope['action'] in ACTIONS and _pin(scope['context_sha256']))
    packages = scope['packages']
    _need(type(packages) is list and 0 < len(packages) <= 10000)
    pins, seen = [], set()
    for item in packages:
        _need(type(item) is dict and set(item) == {'name', 'version', 'source', 'sha256'})
        _need(type(item['name']) is str and re.fullmatch(r'@?[a-zA-Z0-9_][a-zA-Z0-9_.+-]*(?:/[a-zA-Z0-9_.+-]+)?', item['name']))
        _need(type(item['version']) is str and re.fullmatch(
            r'v?[0-9]+(?:\.[0-9]+)+(?:[-.]?(?:a|b|rc|alpha|beta|post|dev)\.?[0-9]+)?', item['version']),
            'exact_dependency_version_required')
        source = item['source']
        _need(type(source) is str and source.isascii() and source.isprintable()
              and re.fullmatch(r'https://[a-zA-Z0-9.-]+/[^\s?#\\]+', source)
              and urlsplit(source).hostname, 'dependency_origin_required')
        _need(_pin(item['sha256']) and item['sha256'] not in seen, 'unique_dependency_pin_required')
        seen.add(item['sha256'])
        pins.append(item['sha256'])
    return pins


def _query(callback, binding):
    try:
        return callback(binding)
    except Exception:
        raise Hold('dependency_review_unavailable') from None


def check_approval(scope_sha256, review_sha256, grant):
    """Validate a protected provider's authorization for one exact reviewed scope."""
    _need(_pin(scope_sha256) and _pin(review_sha256), 'dependency_approval_required')
    binding = dict(scope_sha256=scope_sha256, review_sha256=review_sha256)
    _need(type(grant) is dict and grant.get('decision') == 'approved'
          and all(grant.get(k) == v for k, v in binding.items())
          and type(grant.get('reference')) is str and grant['reference'].strip()
          and _date(grant.get('expires_at')) > datetime.now(timezone.utc), 'dependency_approval_required')


def _authorize(scope, host, pins):
    frozen = json.dumps(scope, allow_nan=False)
    key = digest(scope)
    review = _query(host.dependency_review, json.loads(frozen))
    review_id = check_review(key, review)
    binding = dict(scope_sha256=key, review_sha256=review_id)
    if pins is not None:
        observed = _query(host.measured_dependencies, json.loads(frozen))
        _need(type(observed) is list and observed == pins, 'dependency_bytes_changed')
    grant = _query(host.authorize_dependency, dict(binding))
    check_approval(key, review_id, grant)
    _need(digest(scope) == key and check_review(key, review) == review_id, 'dependency_review_changed')
    return dict(binding, approval_sha256=digest(grant))


def reviewed_runtime(profile, operator, *, purpose):
    """Specialist broker already pins each runtime closure. Verify its review before reservation."""
    _need(type(profile) is dict and bool(profile) and type(purpose) is str and purpose.strip())
    pins = []
    for name in sorted(profile):
        row = profile[name]
        _need(type(row) is dict and _pin(row.get('closure_sha256')))
        pins.append(row['closure_sha256'])
    scope = dict(action='execute', runtime=profile, purpose=purpose,
                 network='disabled', credentials='none')
    return _authorize(scope, operator, pins)


# These are optional capabilities, never setup prerequisites. NumPy also
# supports approved analytical workloads independently of document scanning.
_READER_USES = {
    'disclosure-pdf': {'pypdf'},
    'disclosure-png': {'pypng'},
    'disclosure-jpeg': {'simplejpeg', 'numpy'},
    'training-guide': {'pypdf'},
}
_READERS = set().union(*_READER_USES.values())


def _check_need(scope, host, required_purpose):
    names = [item['name'].casefold() for item in scope['packages']]
    affected = _READERS.intersection(names)
    if not affected:
        _need(required_purpose is None, 'optional_dependency_not_requested')
        return
    # Only the protected provider can attest to the selected work. The
    # engagement, available packages and a valid review alone cannot do it.
    callback = getattr(host, 'dependency_need', None)
    reason = 'optional_dependency_not_requested'
    _need(callable(callback), reason)
    key = digest(scope)
    need = _query(callback, json.loads(json.dumps(scope)))
    _need(type(need) is dict and need.get('scope_sha256') == key and digest(scope) == key, reason)
    purpose = need.get('purpose')
    _need(required_purpose is None or purpose == required_purpose, reason)
    if purpose == 'numeric-analysis':
        _need(affected == {'numpy'} and names.count('numpy') == 1, reason)
    else:
        _need(type(purpose) is str and _READER_USES.get(purpose) == set(names)
              and len(names) == len(set(names)), reason)


def preflight(scope, host=None, *, required_purpose=None):
    """Call only from trusted host code. The returned receipt never runs a tool."""
    result = dict(status='held', execution_authorized=False, installs_dependencies=False)
    try:
        pins = _validate(scope)
        result['scope_sha256'] = digest(scope)
        if host is None:
            raise Hold('dependency_review_required')
        _check_need(scope, host, required_purpose)
        # Declarations and requests to acquire precede local bytes.
        if scope['action'] in ('add', 'update', 'acquire'):
            pins = None
        return dict(result, status='verified', **_authorize(scope, host, pins))
    except Hold as exc:
        return dict(result, reason=str(exc))
    except Exception:
        # The host may include private details in its exception.
        return dict(result, reason='dependency_review_unavailable')
