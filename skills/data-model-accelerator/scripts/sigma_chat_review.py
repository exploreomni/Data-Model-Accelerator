"""In-process Sigma proposal review. Only the trusted host can present or redeem a decision.

No CLI, converter import, credential lookup or target operation. Package preparation is separate.
The host owns reviewer authentication, converter qualification and the durable
single-use ledger across restarts. A returned digest is correlation evidence only.
"""
from copy import deepcopy
import hashlib
import json
import re
import secrets
import time


PROTOCOL = 'sigma-chat-review.v1'
ROUTES = ('omni_semantic_reconstruction', 'warehouse_first_refactor')
DECISIONS = {'accept': 'proposal_accepted', 'reject': 'proposal_rejected',
             'request_changes': 'proposal_changes_requested'}


def digest(value):
    # Match Sigma's canonical UTF-8 hashes, including non-ASCII source labels.
    raw = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def _pin(value):
    return type(value) is str and re.fullmatch('[a-f0-9]{64}', value) is not None


def _ref(value):
    return type(value) is str and 0 < len(value) <= 512 and value.isprintable() and value == value.strip()


def _current(host, policy):
    """Require an explicit converter capability and its current, unrevoked snapshot."""
    result = deepcopy(host.qualify_sigma_review(deepcopy(policy)))
    fields = {'qualified', 'revoked', 'binding_sha256', 'operation', 'converter_sha256', 'reviewer_ref',
              'revision', 'source_sha256', 'target_sha256', 'route', 'proposal', 'proposal_sha256'}
    if (type(result) is not dict or set(result) != fields
            or result.get('qualified') is not True or result.get('revoked') is not False
            or result.get('binding_sha256') != digest(policy) or result.get('operation') != PROTOCOL
            or not _pin(result.get('converter_sha256')) or not _ref(result.get('reviewer_ref'))
            or not _ref(result.get('revision'))
            or any(result[k] != policy['scope'][k] for k in ('source_sha256', 'target_sha256', 'route'))):
        return None
    proposal = result.get('proposal')
    if (type(proposal) is not dict or proposal.get('schema_version') != 'sigma-prepush-build.v1'
            or proposal.get('route') != result['route'] or proposal.get('production_ready') is not False
            or proposal.get('target_write_authority') is not False or type(proposal.get('files')) is not dict
            or digest(proposal) != result.get('proposal_sha256')):
        return None
    return {k: result[k] for k in ('converter_sha256', 'revision', 'reviewer_ref', 'proposal_sha256')}, proposal


def _policy(read_scope):
    scope = deepcopy(read_scope())
    if (type(scope) is not dict or set(scope) != {'engagement_id', 'scope_sha256', 'source_sha256',
                                                   'target_sha256', 'route'}
            or not _ref(scope['engagement_id']) or scope['route'] not in ROUTES
            or not all(_pin(scope[k]) for k in ('scope_sha256', 'source_sha256', 'target_sha256'))):
        return None
    return {'protocol': PROTOCOL, 'scope': scope, 'nonce': secrets.token_hex(32),
              'expires_at': int(time.time()) + 600, 'choices': list(DECISIONS),
              'require': ['authenticated_reviewer', 'display_exact_proposal', 'current_converter_revision',
                          'durable_single_use_receipt', 'review_only']}


def _bound(recorded, policy, read_scope):
    expected = {'binding_sha256', 'decision', 'proposal_sha256', 'receipt_sha256'}
    return (type(recorded) is dict and set(recorded) == expected
            and recorded['binding_sha256'] == digest(policy)
            and recorded['decision'] in DECISIONS
            and _pin(recorded['proposal_sha256']) and _pin(recorded['receipt_sha256'])
            and digest(read_scope()) == digest(policy['scope']) and time.time() < policy['expires_at'])


_STATES = frozenset({
    'ready_to_review', 'review_recorded', 'sign_in_required', 'assignment_required',
    'private_form_unavailable', 'proposal_too_large', 'review_in_progress', 'review_verification_required',
})


def _inspect(host, policy, read_scope):
    response = deepcopy(host.inspect_sigma_review(deepcopy(policy)))
    if (type(response) is dict and set(response) == {'binding_sha256', 'state'}
            and response['binding_sha256'] == digest(policy)
            and response['state'] in _STATES and time.time() < policy['expires_at']
            and digest(read_scope()) == digest(policy['scope'])):
        return response['state']
    return 'review_verification_required'


def review_status(host, read_scope):
    """Readiness only. No prompt, consume, package or raw host output."""
    base = {'target_write_authority': False, 'migration_accepted': False, 'package_verified': False}
    try:
        if not callable(getattr(host, 'inspect_sigma_review', None)):
            return dict(base, status='authenticated_review_unavailable')
        policy = _policy(read_scope)
        if not policy:
            return dict(base, status='current_converter_scope_required')
        return dict(base, status=_inspect(host, policy, read_scope))
    except Exception:
        return dict(base, status='review_verification_required')


def review_proposal(host, read_scope):
    """Request one authenticated review of the host-selected proposal. Never accept a decision argument."""
    base = {'target_write_authority': False, 'migration_accepted': False, 'package_verified': False}

    def pending(reason):
        return dict(base, status='review_pending', reason=reason)

    try:
        if not all(callable(getattr(host, method, None)) for method in
                   ('qualify_sigma_review', 'present_sigma_review', 'verify_and_consume_sigma_review')):
            return pending('authenticated_review_unavailable')
        policy = _policy(read_scope)
        if not policy:
            return pending('current_converter_scope_required')
        scope = policy['scope']
        inspection = None
        if callable(getattr(host, 'inspect_sigma_review', None)):
            inspection = _inspect(host, policy, read_scope)
            if inspection not in ('ready_to_review', 'review_recorded'):
                return pending(inspection)
        # A converter with a durable ledger checks for a prior human event
        # first. Never infer acceptance from local state or replay a consume.
        resume = getattr(host, 'resume_sigma_review', None)
        if resume is not None:
            recorded = deepcopy(resume(deepcopy(policy)))
            if recorded is not None:
                if not _bound(recorded, policy, read_scope):
                    return pending('reconcile_host_receipt')
                return dict(base, status='review_already_recorded',
                            review_status=DECISIONS[recorded['decision']],
                            proposal_sha256=recorded['proposal_sha256'], receipt_sha256=recorded['receipt_sha256'])
        if inspection == 'review_recorded':
            return pending('reconcile_host_receipt')
        current = _current(host, policy)
        if not current or time.time() >= policy['expires_at']:
            return pending('converter_review_unavailable')
        pins, proposal = current
        challenge = {**policy, **pins}
        answer = deepcopy(host.present_sigma_review(deepcopy(challenge), proposal))
        if answer is None:
            return pending('review_deferred')
        if (type(answer) is not dict or not _ref(answer.get('receipt_ref')) or answer.get('decision') not in DECISIONS
                or answer != {'binding_sha256': digest(challenge), 'displayed_sha256': pins['proposal_sha256'],
                              'reviewer_ref': pins['reviewer_ref'], 'nonce': challenge['nonce'],
                              'receipt_ref': answer['receipt_ref'], 'decision': answer['decision']}):
            return pending('unverified_review')
        fresh = _current(host, policy)
        if (not fresh or fresh[0] != pins or digest(read_scope()) != digest(scope)
                or time.time() >= challenge['expires_at']):
            return pending('review_changed_or_expired')
        # The host verifies the actual UI event and atomically checks freshness,
        # revocation and prior use against the converter before recording review.
        claim = {'challenge': challenge, 'receipt': answer}
        proof = host.verify_and_consume_sigma_review(deepcopy(claim))
        if (type(proof) is not dict or set(proof) != {'binding_sha256', 'verified', 'consumed', 'revoked'}
                or proof.get('binding_sha256') != digest(claim)
                or proof.get('verified') is not True or proof.get('consumed') is not True
                or proof.get('revoked') is not False or time.time() >= challenge['expires_at']):
            return pending('reconcile_host_receipt')
        return dict(base, status=DECISIONS[answer['decision']], proposal_sha256=pins['proposal_sha256'],
                    receipt_sha256=digest(answer))
    except Exception:
        # Host failures can contain private material. Never retry an uncertain redemption.
        return pending('reconcile_review_with_host')


def prepare_package(host, read_scope, *, manifest_sha256=None):
    """Request private preparation or read-only revalidation. Never display or decide a review."""
    base = {'target_write_authority': False, 'migration_accepted': False, 'package_verified': False}

    def pending(reason):
        return dict(base, status='package_pending', reason=reason)

    try:
        verify = manifest_sha256 is not None
        operation = 'verify' if verify else 'prepare'
        action = getattr(host, operation + '_sigma_package', None)
        resume = getattr(host, 'resume_sigma_review', None)
        if not callable(action) or not callable(resume) or (verify and not _pin(manifest_sha256)):
            return pending('qualified_package_host_required')
        policy = _policy(read_scope)
        if not policy:
            return pending('current_converter_scope_required')
        event = deepcopy(resume(deepcopy(policy)))
        if not _bound(event, policy, read_scope) or event['decision'] != 'accept':
            return pending('accepted_current_review_required')
        request = {'operation': operation, 'policy': policy, 'manifest_sha256': manifest_sha256,
                   'receipt_sha256': event['receipt_sha256'], 'proposal_sha256': event['proposal_sha256']}
        result = deepcopy(action(deepcopy(request)))
        if (type(result) is not dict or set(result) != {'binding_sha256', 'package_id', 'manifest_sha256',
                'synthetic', 'validation', 'migration_accepted', 'target_write_authority'}
                or result['binding_sha256'] != digest(request)
                or not _pin(result['manifest_sha256']) or (verify and result['manifest_sha256'] != manifest_sha256)
                or type(result['package_id']) is not str
                or not re.fullmatch(r'package-[0-9]{6,}-[0-9a-f]{12}', result['package_id'])
                or type(result['synthetic']) is not bool or result['target_write_authority'] is not False
                or result['migration_accepted'] is not False or not _bound(event, policy, read_scope)):
            return pending('reconcile_package_with_host')
        if result['validation'] != 'offline_preflight_passed':
            return pending('resolve_package_validation')
        return dict(base, status='package_verified' if verify else 'package_prepared', package_verified=True,
                    package_id=result['package_id'], manifest_sha256=result['manifest_sha256'],
                    synthetic=result['synthetic'], live_validation='not_performed')
    except Exception:
        return pending('reconcile_package_with_host')
