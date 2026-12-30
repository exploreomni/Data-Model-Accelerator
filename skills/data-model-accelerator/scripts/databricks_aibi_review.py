"""Scoped, private AI/BI proposal review. Only a trusted host can record a decision."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import time


_spec = importlib.util.spec_from_file_location('databricks_aibi_migration',
                                              Path(__file__).with_name('databricks_aibi_migration.py'))
pilot = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pilot)
chat = pilot._local('migration_chat_review')
digest, need = pilot.digest, pilot._need
REVISION = 'databricks-aibi-content.v1'
ROUTES = ('app', 'dashboard', 'multiple')
ACTIONS = ('review_status', 'resume_review', 'review_proposal')
STEPS = {
    **chat._STEPS,
    'resolve_model_gaps': 'Review the missing model or access evidence with the model owner.',
    'resolve_content_gaps': 'Check the flagged items in the private assessment with the report owner.',
    'preserve_analyst_changes': 'Keep the existing work and resolve the flagged differences with its owner.',
    'proposal_changes_requested': 'Update the affected items and submit the revised proposal for review.',
    'proposal_rejected': 'Keep this proposal on hold and agree on a new approach with its owner.',
    'proposal_accepted': 'Plan a separately authorized validation of the reviewed items.',
    'reconcile_host_receipt': 'Ask me to resume the saved review to check its original decision.',
    'reconcile_review_with_host': 'Ask me to resume the saved review before trying to submit again.',
    'converter_review_unavailable': 'Check the current proposal and assignment in the signed-in review app.',
}


def exclusion_scope(proposal, exclusions):
    """Identify the exact optional items for a separate, explicit owner confirmation."""
    optional = {r['id'] for r in proposal['files']['content']['items']
                if r['feature'] == 'placement' and r.get('kind') == 'text' and r['excludable'] is True}
    need(type(exclusions) is dict and exclusions and exclusions.keys() <= optional
         and all(type(row) is dict and set(row) == {'owner', 'reason'}
                 and all(map(pilot._text, row.values())) for row in exclusions.values()), 'invalid_exclusions')
    bindings = dict(proposal['bindings'])
    bindings.pop('approved_exclusions_sha256')
    return digest([bindings, exclusions])


def evidence(current):
    """Reconstruct the confirmed selection using pins from the original coordinator."""
    inputs = current['inputs']
    need(type(inputs) in (list, tuple) and len(inputs) == 5, 'invalid_inputs')
    options = dict(tracker=current.get('tracker'), config=current.get('config'))
    recap = pilot.resume(current['report'], current['report_sha256'], current['wave_sha256'], *inputs, **options)
    wave = pilot.wave(*inputs, **options)
    account, origin = current['account_id'], current['origin']
    need(pilot._text(account) and pilot._text(origin), 'missing_account')
    if inputs[3] is not None:
        need(inputs[3].get('account_id') == account and inputs[3].get('origin') == origin, 'model_account_changed')
    for snapshot in (current['live'], current['publication']):
        need(snapshot['account_id'] == account and snapshot['origin'] == origin, 'target_account_changed')
    bindings = dict(wave_sha256=current['wave_sha256'], report_sha256=current['report_sha256'],
                    selected_sha256=digest(wave['selected']), receipt_sha256=wave['receipt_sha256'],
                    source_sha256=wave['source_sha256'], inventory_sha256=wave['inventory_sha256'],
                    semantic_sha256=wave['semantic_sha256'], target_sha256=wave['target_sha256'],
                    live_sha256=digest(current['live']), publication_sha256=digest(current['publication']),
                    model_revision=wave['model_revision'], source_revision=wave['source_revision'],
                    coordinator=wave['coordinator'], account_id=account, origin=origin)
    routes = current.get('destinations')
    if wave['destination'] == 'multiple':
        need(type(routes) is dict and set(routes) == {a['asset_id'] for a in wave['selected']}
             and all(route in ('app', 'dashboard') for route in routes.values()), 'confirm_destinations')
    else:
        need(routes is None, 'different_destination')
    bindings['destinations_sha256'] = digest(routes)
    exclusions = current.get('exclusions', {})
    need(type(exclusions) is dict, 'invalid_exclusions')
    # The coordinator retains this pin only after an explicit owner decision on those items.
    approval = digest([bindings, exclusions]) if exclusions else None
    need(approval == current.get('approved_exclusions_sha256'), 'confirm_exclusions')
    bindings['approved_exclusions_sha256'] = approval
    return wave, recap, bindings


def disposition(current, wave, recap, bindings, files):
    if recap['status'] != 'review_candidates':
        return 'resolve_model_gaps'
    report = current['report']
    mappings = report['mappings']
    selected = {a['asset_id'] for a in wave['selected']}
    dependencies = {(r['asset_id'], r['dataset_id']) for r in report['dependencies']}
    accesses = [(r['asset_id'], r['dataset_id']) for r in mappings if r['kind'] == 'access']
    if (not dependencies or set(accesses) != dependencies or len(accesses) != len(dependencies)
            or any(a.get('provisional') for a in current['inputs'][1]['assets'] if a['asset_id'] in selected)
            or any(r['status'] != 'reuse_candidate' or not pilot._text(r.get('target_id'))
                   or not pilot._pin(r.get('evidence_sha256'))
                   or (r['kind'] == 'access' and not pilot._pin(r.get('checks_sha256'))) for r in mappings)):
        return 'resolve_model_gaps'
    drift, content = files['drift'], files['content']
    need(set(files) == {'drift', 'content'} and drift['schema'] == 'databricks-aibi-drift.v1'
         and content['schema'] == REVISION and content['native_validation'] == 'not_run'
         and content['production_ready'] is False and content['destination'] == wave['destination']
         and all(f.get(k) is False for f in (content, drift) for k in pilot.OFFLINE)
         and content['wave_sha256'] == drift['wave_sha256'] == bindings['wave_sha256']
         and content['model_report_sha256'] == bindings['report_sha256'], 'invalid_proposal_files')
    if drift['blockers'] or drift['summary']['blocked']:
        return 'preserve_analyst_changes'
    need(drift['account_id'] == bindings['account_id'] and drift['live_sha256'] == bindings['live_sha256']
         and drift['receipt_sha256'] == bindings['publication_sha256']
         and len(drift['documents']) == len(selected) and {r['asset_id'] for r in drift['documents']} == selected
         and all(r['status'] in ('initial', 'unchanged') and not r['issues']
                 and r['destination'] == (current.get('destinations') or {}).get(r['asset_id'], wave['destination'])
                 for r in drift['documents']), 'target_changed')
    items = content['items']
    need(type(items) is list and {r['asset_id'] for r in items} == selected
         and len({r['id'] for r in items}) == len(items)
         and all(r['status'] in ('direct', 'approximation', 'excluded', 'blocked') and pilot._text(r['id'])
                 and pilot._text(r['reason']) and pilot._text(r['owner']) and pilot._pin(r['evidence_sha256'])
                 for r in items)
         and {r['id'] for r in items if r['status'] == 'excluded'} == set(current.get('exclusions', {}))
         and all(r.get('excludable') is True and current['exclusions'][r['id']] == dict(owner=r['owner'], reason=r['reason'])
                 for r in items if r['status'] == 'excluded'),
         'incomplete_content')
    if content['blockers'] or any(r['status'] == 'blocked' for r in items):
        return 'resolve_content_gaps'
    return 'ready_to_review'


def _checkpoint(current, proposal, proposal_sha256, converter_sha256, reviewer_ref, expires_at):
    need(digest(proposal) == proposal_sha256 and pilot._pin(converter_sha256)
         and pilot._text(reviewer_ref) and type(expires_at) is int and time.time() < expires_at,
         'expired_or_changed_proposal')
    wave, recap, bindings = evidence(current)
    files = proposal['files']
    status = disposition(current, wave, recap, bindings, files)
    need(proposal == dict(schema_version='migration-proposal.v1', source_platform='databricks_aibi',
                          revision=REVISION, route=wave['destination'], converter_sha256=converter_sha256,
                          bindings=bindings, files=files, status=status, production_ready=False, **pilot.OFFLINE)
         and proposal['production_ready'] is False and all(proposal[k] is False for k in pilot.OFFLINE),
         'proposal_changed')
    summary = {code: sum(item['status'] == code for item in files['content']['items'])
               for code in ('direct', 'approximation', 'excluded', 'blocked')}
    return dict(schema='databricks-aibi-review.v1', context_sha256=digest(current['inputs'][0]),
                reviewer_sha256=digest(reviewer_ref), expires_at=expires_at, proposal_sha256=proposal_sha256,
                proposal=proposal, summary=dict(summary, dashboards=recap['selected']), **pilot.OFFLINE)


def save(path, current, proposal, proposal_sha256, converter_sha256, reviewer_ref, expires_at):
    """Pin the exact proposal privately before any form, including when sign-in is unavailable."""
    checkpoint = _checkpoint(current, proposal, proposal_sha256, converter_sha256, reviewer_ref, expires_at)
    return pilot.retain(path, checkpoint)


def reopen(path, checkpoint_sha256, context):
    """Reopen only from an independently retained pin. The host must verify it again on every action."""
    saved = pilot.reopen(path, checkpoint_sha256)
    need(saved['schema'] == 'databricks-aibi-review.v1' and saved['context_sha256'] == digest(context)
         and digest(saved['proposal']) == saved['proposal_sha256'], 'different_project')
    return dict(**context, review_checkpoint=dict(sha256=checkpoint_sha256, summary=saved['summary'],
                                                 status=saved['proposal']['status']))


def log_batch(directory, current, proposal, *, actor, at):
    """Record a private planning note per selected asset. Do not mark anything as migrated."""
    wave, recap, bindings = evidence(current)
    need(wave['selection'] == 'batch' and proposal['bindings'] == bindings
         and proposal['status'] == disposition(current, wave, recap, bindings, proposal['files']), 'batch_required')
    log = pilot._local('migration_work_log')
    _, inventory, _, _, receipt = current['inputs']
    pin = digest(proposal)
    pilot._private(Path(directory) / 'entry')
    return [log.record(directory, inventory, current['tracker'], current.get('config'), receipt,
                       dict(kind='note', asset_type='dashboard', asset_id=row['asset_id'], entry_id='aibi-' + pin,
                            revision=1, previous_sha256=None, team='Migration review', actor=actor, at=at,
                            summary='Offline proposal prepared for private review.', evidence_ref=pin))
            for row in wave['selected']]


class _Flow(chat.MigrationReview):
    steps = STEPS

    def __init__(self, reviewer, expires):
        super().__init__('databricks_aibi', ROUTES)
        self.reviewer, self.expires = reviewer, expires

    def _policy(self, read_scope):
        policy = super()._policy(read_scope)
        if policy:
            policy['expires_at'] = min(policy['expires_at'], self.expires)
        return policy

    def _matches_proposal(self, proposal, result, scope):
        return result['reviewer_ref'] == self.reviewer and super()._matches_proposal(proposal, result, scope)

    def _record(self, event, policy):
        if type(event) is dict and (event.pop('reviewer_ref', None) != self.reviewer
                                   or event.pop('recorded_scope_sha256', None) != digest(policy['scope'])):
            return {}
        return event

    def _lookup(self, host, policy, read_scope, inspection):
        # Even recovery of a prior event requires a current, unrevoked converter.
        if not self._current(host, policy):
            return self._pending('converter_review_unavailable')
        return super()._lookup(host, policy, read_scope, inspection)


class _Hold(Exception):
    pass


def _read(host, context, checkpoint):
    snapshot = host.read_databricks_aibi_review()
    if type(snapshot) is not dict:
        raise _Hold('review_verification_required')
    if snapshot.get('state') in ('sign_in_required', 'assignment_required', 'private_form_unavailable',
                                  'review_changed_or_expired', 'review_in_progress'):
        raise _Hold(snapshot['state'])
    need(snapshot.get('state') == 'current' and snapshot.get('revoked') is False
         and snapshot.get('checkpoint_sha256') == checkpoint['sha256'], 'stale_assignment')
    current = snapshot['evidence']
    reviewer, expires = snapshot['reviewer_ref'], snapshot['expires_at']
    need(current['inputs'][0] == context and snapshot['account_id'] == current['account_id']
         and snapshot['origin'] == current['origin'], 'session_changed')
    proposal = snapshot['proposal']
    saved = _checkpoint(current, proposal, snapshot['proposal_sha256'], snapshot['converter_sha256'],
                        reviewer, expires)
    need(digest(saved) == checkpoint['sha256'] and saved['summary'] == checkpoint['summary']
         and proposal['status'] == checkpoint['status'] == 'ready_to_review', 'stale_checkpoint')
    scope = dict(engagement_id=context['engagement_id'], mode='migration', method='accelerator', express=False,
                 source_platform='databricks_aibi', route=context['destination'], revision=REVISION,
                 # Expiry limits freshness. Renewing it must never create a second decision slot.
                 scope_sha256=digest([saved['context_sha256'], saved['reviewer_sha256'], saved['proposal_sha256']]),
                 source_sha256=proposal['bindings']['source_sha256'],
                 target_sha256=proposal['bindings']['target_sha256'], converter_sha256=proposal['converter_sha256'],
                 proposal_sha256=saved['proposal_sha256'])
    return scope, reviewer, expires


def _run(host, context, checkpoint, action):
    try:
        if checkpoint['status'] != 'ready_to_review':
            raise _Hold(checkpoint['status'])
        if not callable(getattr(host, 'read_databricks_aibi_review', None)):
            raise _Hold('authenticated_review_unavailable')
        scope, reviewer, expires = _read(host, context, checkpoint)

        def read_scope():
            fresh = _read(host, context, checkpoint)[0]
            return fresh if fresh == scope else {}

        flow = _Flow(reviewer, expires)
        result = getattr(flow, action)(host, read_scope)
        decision = result.get('review_status', result['status'])
        if decision in chat.DECISIONS.values():
            result['next_step'] = STEPS[decision]
    except _Hold as hold:
        reason = str(hold)
    except (ValueError, KeyError, TypeError, IndexError):
        reason = 'review_changed_or_expired'
    except Exception:
        reason = 'review_verification_required'
    else:
        return dict(result, summary=deepcopy(checkpoint['summary']), **_LIMITS)
    return dict(chat._NO_AUTHORITY, status=reason if action == 'review_status' else 'review_pending',
                summary=deepcopy(checkpoint['summary']), reason=reason, next_step=STEPS.get(reason, chat._VERIFY),
                **_LIMITS)


_LIMITS = dict(production_ready=False, execution_performed=False, native_validation='not_run',
               authorizes_read=False, authorizes_write=False)


def actions(active, host):
    """Only the originating interview and saved assessment can opt in. No user-supplied actions."""
    context = dict(active)
    checkpoint = context.pop('review_checkpoint', None)
    if (set(context) != {'mode', 'source_platform', 'method', 'treatment', 'source_version', 'selection',
                         'coordinator', 'destination', 'engagement_id', 'scope_sha256', 'instance', 'model_id'}
            or context['source_platform'] != 'databricks_aibi' or context['mode'] != 'migration'
            or context['method'] != 'accelerator' or context['treatment'] != 'preserve'
            or context['source_version'] != 'draft' or context['selection'] not in ('selected', 'batch')
            or context['coordinator'] not in ('oaa', 'dma') or context['destination'] not in ROUTES
            or not all(pilot._text(context[k]) for k in ('engagement_id', 'instance', 'model_id'))
            or not pilot._pin(context['scope_sha256']) or type(checkpoint) is not dict
            or set(checkpoint) != {'sha256', 'summary', 'status'} or not pilot._pin(checkpoint['sha256'])
            or checkpoint['status'] not in ('ready_to_review', 'resolve_model_gaps',
                                            'resolve_content_gaps', 'preserve_analyst_changes')
            or type(checkpoint['summary']) is not dict
            or set(checkpoint['summary']) != {'direct', 'approximation', 'excluded', 'blocked', 'dashboards'}
            or not all(type(v) is int and 0 <= v <= 500_000 for v in checkpoint['summary'].values())):
        return {}
    checkpoint = deepcopy(checkpoint)

    def bind(action):
        return lambda: _run(host, context, checkpoint, action)

    return {'databricks_aibi_' + name: bind(name) for name in ACTIONS}
