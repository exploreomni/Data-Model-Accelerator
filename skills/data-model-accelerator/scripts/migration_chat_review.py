"""In-process proposal review and recovery for trusted migration coordinators.

The coordinator supplies the saved scope. Only an authenticated host can display the
exact proposal and atomically verify and consume a single-use decision. Nothing here
discovers providers, opens a connection, prepares packages or grants write access.
"""
from copy import deepcopy
import hashlib
import json
import re
import secrets
import time


DECISIONS = {'accept': 'proposal_accepted', 'reject': 'proposal_rejected',
             'request_changes': 'proposal_changes_requested'}


def digest(value):
    # Preserve canonical UTF-8 hashes, including non-ASCII source labels.
    raw = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def _pin(value):
    return type(value) is str and re.fullmatch('[a-f0-9]{64}', value) is not None


def _ref(value):
    return type(value) is str and 0 < len(value) <= 512 and value.isprintable() and value == value.strip()


def _bound(recorded, policy, read_scope):
    expected = {'binding_sha256', 'decision', 'proposal_sha256', 'receipt_sha256'}
    return (type(recorded) is dict and set(recorded) == expected
            and recorded['binding_sha256'] == digest(policy)
            and recorded['decision'] in DECISIONS
            and ('proposal_sha256' not in policy['scope']
                 or recorded['proposal_sha256'] == policy['scope']['proposal_sha256'])
            and _pin(recorded['proposal_sha256']) and _pin(recorded['receipt_sha256'])
            and digest(read_scope()) == digest(policy['scope']) and time.time() < policy['expires_at'])


_STATES = frozenset({
    'ready_to_review', 'review_recorded', 'sign_in_required', 'assignment_required',
    'private_form_unavailable', 'proposal_too_large', 'review_in_progress', 'review_verification_required',
})

# Only fixed text may reach chat. Never interpolate a provider response, proposal or identity.
_VERIFY = 'Keep this project open. Ask the review administrator to check the saved decision before trying again.'
_STEPS = {
    'ready_to_review': 'Your proposal is ready. Would you like to open the secure review form?',
    'review_recorded': 'A decision is on file. I can check it without opening a new form.',
    'sign_in_required': 'Sign back into the review app with the same account, then ask me to resume.',
    'assignment_required': 'Ask the project owner to confirm your review access for this proposal.',
    'private_form_unavailable': 'Open this project in an approved app that supports secure review forms.',
    'proposal_too_large': 'This proposal exceeds the display limit. Ask the review administrator for a larger secure form.',
    'review_in_progress': 'Return to the open review. If it closed unexpectedly, ask me to check its status.',
    'authenticated_review_unavailable': 'Resume this project in a workspace with signed-in migration review enabled.',
    'current_converter_scope_required': 'Return to the saved project and confirm the report and destination.',
    'review_deferred': 'Review is paused. Ask me to open the form when you are ready.',
    'review_not_recorded': 'No decision is confirmed. Ask me to check readiness when you want to review.',
    'review_changed_or_expired': 'The review changed or expired. Check the current proposal before continuing.',
}


_NO_AUTHORITY = dict(target_write_authority=False, migration_accepted=False, package_verified=False)


class ReviewFlow:
    """Fixed host interface. Legacy adapters can retain their wire names and scope schema."""

    inspect_name = 'inspect_migration_review'
    resume_name = 'resume_migration_review'
    qualify_name = 'qualify_migration_review'
    present_name = 'present_migration_review'
    consume_name = 'verify_and_consume_migration_review'
    require_recovery = True
    steps = _STEPS

    def _matches_scope(self, scope):
        raise NotImplementedError

    def _matches_proposal(self, proposal, result, scope):
        raise NotImplementedError

    def _policy(self, read_scope):
        scope = deepcopy(read_scope())
        if (type(scope) is not dict or not self._matches_scope(scope)
                or not _ref(scope['engagement_id']) or not _ref(scope['route'])
                or not all(_pin(scope[k]) for k in ('scope_sha256', 'source_sha256', 'target_sha256'))):
            return None
        return {'protocol': self.protocol, 'scope': scope, 'nonce': secrets.token_hex(32),
                'expires_at': int(time.time()) + 600, 'choices': list(DECISIONS),
                'require': ['authenticated_reviewer', 'display_exact_proposal', 'current_converter_revision',
                            'durable_single_use_receipt', 'review_only']}

    def _current(self, host, policy):
        """Require an explicit converter capability and its current, unrevoked snapshot."""
        result = deepcopy(getattr(host, self.qualify_name)(deepcopy(policy)))
        fields = {'qualified', 'revoked', 'binding_sha256', 'operation', 'converter_sha256', 'reviewer_ref',
                  'revision', 'source_sha256', 'target_sha256', 'route', 'proposal', 'proposal_sha256'}
        if (type(result) is not dict or set(result) != fields
                or result.get('qualified') is not True or result.get('revoked') is not False
                or result.get('binding_sha256') != digest(policy) or result.get('operation') != self.protocol
                or not _pin(result.get('converter_sha256')) or not _ref(result.get('reviewer_ref'))
                or not _ref(result.get('revision'))
                or any(result[k] != policy['scope'][k] for k in ('source_sha256', 'target_sha256', 'route'))):
            return None
        proposal = result.get('proposal')
        if (type(proposal) is not dict or not self._matches_proposal(proposal, result, policy['scope'])
                or proposal.get('route') != result['route'] or proposal.get('production_ready') is not False
                or proposal.get('target_write_authority') is not False or type(proposal.get('files')) is not dict
                or digest(proposal) != result.get('proposal_sha256')):
            return None
        return {k: result[k] for k in ('converter_sha256', 'revision', 'reviewer_ref', 'proposal_sha256')}, proposal

    def _pending(self, reason):
        return dict(_NO_AUTHORITY, status='review_pending', reason=reason, next_step=self.steps.get(reason, _VERIFY))

    def _inspect(self, host, policy, read_scope):
        response = deepcopy(getattr(host, self.inspect_name)(deepcopy(policy)))
        if (type(response) is dict and set(response) == {'binding_sha256', 'state'}
                and response['binding_sha256'] == digest(policy)
                and type(response['state']) is str and response['state'] in _STATES and time.time() < policy['expires_at']
                and digest(read_scope()) == digest(policy['scope'])):
            return response['state']
        return 'review_verification_required'

    def review_status(self, host, read_scope):
        """Readiness only. No prompt, consume, package or raw host output."""
        try:
            if not callable(getattr(host, self.inspect_name, None)):
                state = 'authenticated_review_unavailable'
            else:
                policy = self._policy(read_scope)
                state = self._inspect(host, policy, read_scope) if policy else 'current_converter_scope_required'
                if self.require_recovery and state in ('ready_to_review', 'review_recorded'):
                    if not callable(getattr(host, self.resume_name, None)):
                        state = 'review_verification_required'
                    elif state == 'ready_to_review' and not self._can_present(host):
                        state = 'authenticated_review_unavailable'
        except Exception:
            state = 'review_verification_required'
        return dict(_NO_AUTHORITY, status=state, next_step=self.steps.get(state, _VERIFY))

    def _record(self, event, policy):
        """Allow coordinators to verify additional fields on the original event."""
        return event

    def _lookup(self, host, policy, read_scope, inspection):
        """None permits a new form only in the explicit review action."""
        resume = getattr(host, self.resume_name, None)
        if resume is not None:
            recorded = self._record(deepcopy(resume(deepcopy(policy))), policy)
            if recorded is not None:
                if not _bound(recorded, policy, read_scope):
                    return self._pending('reconcile_host_receipt')
                return dict(_NO_AUTHORITY, status='review_already_recorded',
                            review_status=DECISIONS[recorded['decision']], proposal_sha256=recorded['proposal_sha256'],
                            receipt_sha256=recorded['receipt_sha256'])
        if inspection == 'review_recorded':
            return self._pending('reconcile_host_receipt')
        return None

    def resume_review(self, host, read_scope):
        """Reconcile a saved decision only. Even a first visit cannot display or submit a form here."""
        try:
            if (not callable(getattr(host, self.resume_name, None))
                    or (self.require_recovery and not callable(getattr(host, self.inspect_name, None)))):
                return self._pending('authenticated_review_unavailable')
            policy = self._policy(read_scope)
            if not policy:
                return self._pending('current_converter_scope_required')
            inspection = None
            if callable(getattr(host, self.inspect_name, None)):
                inspection = self._inspect(host, policy, read_scope)
                if inspection != 'review_recorded':
                    return self._pending('review_not_recorded' if inspection == 'ready_to_review' else inspection)
            return self._lookup(host, policy, read_scope, inspection) or self._pending('review_not_recorded')
        except Exception:
            return self._pending('reconcile_review_with_host')

    def _can_present(self, host):
        required = (self.qualify_name, self.present_name, self.consume_name)
        if self.require_recovery:
            required += (self.inspect_name, self.resume_name)
        return all(callable(getattr(host, method, None)) for method in required)

    def review_proposal(self, host, read_scope):
        """Request one authenticated review of the host-selected proposal. Never accept a decision argument."""
        try:
            if not self._can_present(host):
                return self._pending('authenticated_review_unavailable')
            policy = self._policy(read_scope)
            if not policy:
                return self._pending('current_converter_scope_required')
            scope = policy['scope']
            inspection = None
            if callable(getattr(host, self.inspect_name, None)):
                inspection = self._inspect(host, policy, read_scope)
                if inspection not in ('ready_to_review', 'review_recorded'):
                    return self._pending(inspection)
            # A converter with a durable ledger checks for a prior human event
            # first. Never infer acceptance from local state or replay a consume.
            saved = self._lookup(host, policy, read_scope, inspection)
            if saved is not None:
                return saved
            if digest(read_scope()) != digest(scope):
                return self._pending('review_changed_or_expired')
            current = self._current(host, policy)
            if not current or time.time() >= policy['expires_at']:
                return self._pending('converter_review_unavailable')
            if digest(read_scope()) != digest(scope):
                return self._pending('review_changed_or_expired')
            pins, proposal = current
            challenge = {**policy, **pins}
            answer = deepcopy(getattr(host, self.present_name)(deepcopy(challenge), proposal))
            if answer is None:
                return self._pending('review_deferred')
            if (type(answer) is not dict or not _ref(answer.get('receipt_ref')) or answer.get('decision') not in DECISIONS
                    or answer != {'binding_sha256': digest(challenge), 'displayed_sha256': pins['proposal_sha256'],
                                  'reviewer_ref': pins['reviewer_ref'], 'nonce': challenge['nonce'],
                                  'receipt_ref': answer['receipt_ref'], 'decision': answer['decision']}):
                return self._pending('unverified_review')
            fresh = self._current(host, policy)
            if (not fresh or fresh[0] != pins or digest(read_scope()) != digest(scope)
                    or time.time() >= challenge['expires_at']):
                return self._pending('review_changed_or_expired')
            # The host verifies the actual UI event and atomically checks freshness,
            # revocation and prior use against the converter before recording review.
            claim = {'challenge': challenge, 'receipt': answer}
            proof = getattr(host, self.consume_name)(deepcopy(claim))
            if (type(proof) is not dict or set(proof) != {'binding_sha256', 'verified', 'consumed', 'revoked'}
                    or proof.get('binding_sha256') != digest(claim)
                    or proof.get('verified') is not True or proof.get('consumed') is not True
                    or proof.get('revoked') is not False or digest(read_scope()) != digest(scope)
                    or time.time() >= challenge['expires_at']):
                return self._pending('reconcile_host_receipt')
            return dict(_NO_AUTHORITY, status=DECISIONS[answer['decision']], proposal_sha256=pins['proposal_sha256'],
                        receipt_sha256=digest(answer))
        except Exception:
            # Host failures can contain private material. Never retry an uncertain redemption.
            return self._pending('reconcile_review_with_host')


class MigrationReview(ReviewFlow):
    """Opt in from a first-party coordinator with a fixed source and explicit migration routes."""

    protocol = 'migration-chat-review.v1'
    _scope_keys = {'engagement_id', 'mode', 'method', 'express', 'source_platform', 'route',
                   'scope_sha256', 'source_sha256', 'target_sha256', 'proposal_sha256',
                   'converter_sha256', 'revision'}

    def __init__(self, source_platform, routes):
        if (not _ref(source_platform) or not re.fullmatch('[a-z][a-z0-9_-]*', source_platform)
                or source_platform in ('other', 'sigma') or type(routes) is not tuple
                or not routes or not all(_ref(route) for route in routes)):
            raise ValueError('A dedicated source and fixed migration routes are required.')
        self.source_platform = source_platform
        self.routes = routes

    def _matches_scope(self, scope):
        return (set(scope) == self._scope_keys and scope['mode'] == 'migration'
                and scope['method'] == 'accelerator' and scope['express'] is False
                and scope['source_platform'] == self.source_platform and scope['route'] in self.routes
                and _pin(scope['proposal_sha256']) and _pin(scope['converter_sha256']) and _ref(scope['revision']))

    def _matches_proposal(self, proposal, result, scope):
        return (proposal.get('schema_version') == 'migration-proposal.v1'
                and proposal.get('source_platform') == self.source_platform
                and all(result[key] == scope[key] for key in ('proposal_sha256', 'converter_sha256', 'revision')))
