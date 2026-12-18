"""Authenticated Lightdash proposal review. The trusted host owns the session and ledger."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import time


def _module(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + '.py'))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


pilot = _module('lightdash_migration')
chat = _module('migration_chat_review')
digest = pilot.digest
need = pilot.require
REVISION = 'lightdash-content.v1'
ROUTES = ('app', 'dashboard', 'multiple')
ACTIONS = ('review_status', 'resume_review', 'review_proposal')
_STEPS = {
    **chat._STEPS,
    'resolve_model_gaps': 'Check the model and access evidence with the project owner before content review.',
    'comparison_evidence_required': 'Ask the model owner for verified role and row comparisons for this revision before review.',
    'resolve_content_gaps': 'Resolve the flagged chart or interaction in the private proposal before review.',
    'preserve_analyst_changes': 'Keep the current Omni content. Compare the flagged changes with the owner before continuing.',
    'proposal_changes_requested': 'Revise the proposal and submit the new version for review.',
    'proposal_rejected': 'This proposal was rejected. Keep it on hold and agree on a new approach with the owner.',
    'proposal_accepted': 'The proposal was accepted. The next step is a separately authorized validation pilot.',
    'reconcile_host_receipt': 'Ask me to resume the saved review so I can verify the original decision.',
    'reconcile_review_with_host': 'Ask me to resume the saved review before trying to submit again.',
    'converter_review_unavailable': 'Recheck the current proposal and assigned reviewer in the approved review app.',
}


def evidence(current):
    """Rebuild the Phase 2 selection from fresh trusted inputs, including the original tracker."""
    args = current['inputs']
    need(type(args) in (list, tuple) and len(args) == 5, 'lightdash.invalid_inputs')
    opts = dict(tracker=current.get('tracker'), config=current.get('config'))
    report = current['report']
    recap = pilot.resume(report, current['report_sha256'], current['wave_sha256'], *args, **opts)
    wave = pilot.wave(*args, **opts)
    need(digest(wave) == current['wave_sha256'], 'lightdash.changed_wave')
    origin = current['origin']
    need(pilot._text(origin) and current['treatment'] in ('preserve', 'redesign')
         and args[3].get('origin', origin) == origin, 'lightdash.destination_changed')
    bindings = dict(wave_sha256=current['wave_sha256'], report_sha256=current['report_sha256'],
                    selected_sha256=digest(wave['selected']), receipt_sha256=wave['receipt_sha256'],
                    source_sha256=wave['source_sha256'], inventory_sha256=wave['inventory_sha256'],
                    semantic_sha256=wave['semantic_sha256'], target_sha256=wave['target_sha256'],
                    live_sha256=digest(current['live']), publication_sha256=digest(current['publication']),
                    exclusions_sha256=digest(current.get('exclusions') or {}), treatment=current['treatment'],
                    coordinator=wave['coordinator'], origin=origin)
    return wave, recap, bindings


def disposition(wave, recap, binding, files):
    if recap['status'] != 'review_reuse_evidence':
        return 'resolve_model_gaps'
    drift = files['drift']
    if (drift['blockers'] or drift['summary']['blocked'] or drift['wave_sha256'] != binding['wave_sha256']
            or drift['live_sha256'] != binding['live_sha256'] or drift['receipt_sha256'] != binding['publication_sha256']
            or len(drift['documents']) != len(wave['selected'])):
        return 'preserve_analyst_changes'
    content = files['content']
    selected = [(row['asset_type'], row['asset_id']) for row in wave['selected']]
    need(content.get('schema') == REVISION and drift.get('schema') == 'lightdash-drift.v1'
         and content.get('wave_sha256') == binding['wave_sha256']
         and content.get('model_report_sha256') == binding['report_sha256']
         and content.get('execution_performed') is False and content.get('native_validation') == 'not_run'
         and all(result.get(flag) is False for result in (content, drift)
                 for flag in ('target_write_authority', 'migration_accepted')) and
         sorted(selected) == sorted((a['asset_type'], a['asset_id']) for a in content['assets']),
         'lightdash.content_coverage')
    items = content['items']
    need(type(items) is list and len({i['id'] for i in items}) == len(items)
         and {(i['asset_type'], i['asset_id']) for i in items} == set(selected)
         and all(i['status'] in ('equivalent', 'approximate', 'blocked', 'excluded')
                 and pilot._text(i['owner']) and pilot._text(i['reason']) for i in items),
         'lightdash.content_accounting')
    if content['blockers'] or any(i['status'] == 'blocked' for i in items):
        return 'resolve_content_gaps'
    return 'ready_to_review'


class _Flow(chat.MigrationReview):
    steps = _STEPS

    def __init__(self, reviewer, expires_at):
        super().__init__('lightdash', ROUTES)
        self.reviewer = reviewer
        self.expires_at = expires_at

    def _policy(self, read_scope):
        policy = super()._policy(read_scope)
        if policy:
            policy['expires_at'] = min(self.expires_at, policy['expires_at'])
        return policy

    def _matches_proposal(self, proposal, result, scope):
        return result['reviewer_ref'] == self.reviewer and super()._matches_proposal(proposal, result, scope)

    def _record(self, event, policy):
        # Recovery needs the original event's subject and scope, not just a new lookup nonce.
        if type(event) is not dict:
            return event
        if (event.pop('reviewer_ref', None) != self.reviewer
                or event.pop('recorded_scope_sha256', None) != digest(policy['scope'])):
            return {}
        return event


class _Hold(Exception):
    pass


def _read(host, active):
    # This method is an in-process capability, never a path, CLI flag or customer-supplied callback.
    snapshot = host.read_lightdash_review()
    if type(snapshot) is not dict:
        raise _Hold('review_verification_required')
    if snapshot.get('state') in ('sign_in_required', 'assignment_required', 'private_form_unavailable',
                                  'review_changed_or_expired', 'review_in_progress'):
        raise _Hold(snapshot['state'])
    reviewer = snapshot['reviewer_ref']
    expires = snapshot['expires_at']
    if not pilot._text(reviewer):
        raise _Hold('assignment_required')
    if type(expires) is not int or time.time() >= expires:
        raise _Hold('review_changed_or_expired')
    current = snapshot['evidence']
    need(current['inputs'][0] == active, 'lightdash.session_changed')
    wave, recap, bindings = evidence(current)
    proposal = snapshot['proposal']
    files = proposal['files']
    need(proposal['schema_version'] == 'migration-proposal.v1' and proposal['source_platform'] == 'lightdash'
         and proposal['production_ready'] is False and proposal['target_write_authority'] is False
         and proposal['migration_accepted'] is False and proposal['route'] == wave['destination']
         and proposal['revision'] == REVISION and pilot._pin(snapshot['converter_sha256'])
         and proposal['converter_sha256'] == snapshot['converter_sha256']
         and digest(bindings) == digest(proposal['bindings']) and digest(proposal) == snapshot['proposal_sha256'],
         'lightdash.stale_proposal')
    status = disposition(wave, recap, bindings, files)
    if status != 'ready_to_review':
        raise _Hold(status)
    if recap['comparison_evidence'] != 'bound':
        raise _Hold('comparison_evidence_required')
    need(proposal['status'] == status and current['live']['origin'] == current['publication']['origin']
         == bindings['origin'], 'lightdash.invalid_target')
    targets = {(d['asset_type'], d['asset_id']): d['destination'] for d in current['live']['documents']}
    need(all(a['destination'] == targets[a['asset_type'], a['asset_id']]
             for a in files['content']['assets']), 'lightdash.destination_changed')
    scope = dict(engagement_id=wave['engagement_id'], mode='migration', method='accelerator', express=False,
                 source_platform='lightdash', route=proposal['route'], revision=REVISION,
                 scope_sha256=digest([bindings, reviewer, expires]),
                 source_sha256=wave['source_sha256'], target_sha256=wave['target_sha256'],
                 converter_sha256=proposal['converter_sha256'], proposal_sha256=snapshot['proposal_sha256'])
    return scope, reviewer, expires


def _run(host, active, action):
    need(action in ACTIONS, 'lightdash.unknown_action')
    if not callable(getattr(host, 'read_lightdash_review', None)):
        reason = 'authenticated_review_unavailable'
    else:
        try:
            scope, reviewer, expires = _read(host, active)
            flow = _Flow(reviewer, expires)

            def read_scope():
                try:
                    fresh = _read(host, active)[0]
                    return fresh if fresh == scope else {}
                except Exception:
                    return {}

            result = getattr(flow, action)(host, read_scope)
            decision = result.get('review_status', result['status'])
            if decision in chat.DECISIONS.values():
                result['next_step'] = _STEPS[decision]
            return result
        except _Hold as hold:
            reason = str(hold)
        except (ValueError, KeyError, TypeError, IndexError):
            reason = 'review_changed_or_expired'
        except Exception:
            reason = 'review_verification_required'
    return dict(chat._NO_AUTHORITY, status=reason if action == 'review_status' else 'review_pending',
                reason=reason, next_step=_STEPS.get(reason, chat._VERIFY))


def review_status(host, active):
    return _run(host, active, 'review_status')


def resume_review(host, active):
    return _run(host, active, 'resume_review')


def review_proposal(host, active):
    return _run(host, active, 'review_proposal')
