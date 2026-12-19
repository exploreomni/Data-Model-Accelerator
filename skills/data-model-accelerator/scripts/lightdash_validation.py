"""Read-only verification of an accepted Lightdash proposal on an existing private target.

Only a trusted host may authorize reads, authenticate subjects and retain observations.
This module never opens a form, executes imported content or grants write authority.
"""
from contextlib import nullcontext
from copy import deepcopy
import importlib.util
from pathlib import Path
import secrets
import sys
import time


def _load():
    spec = importlib.util.spec_from_file_location('pilot', Path(__file__).with_name('lightdash_migration.py'))
    pilot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pilot)
    return pilot


pilot = _load()
review = pilot._sibling('lightdash_review')
results = pilot._sibling('lightdash_results')
desktop = pilot._sibling('lightdash_desktop')
coverage = pilot._sibling('lightdash_coverage')
digest = pilot.digest
ROLES = ('allowed', 'restricted', 'denied', 'missing_attribute')
_READS = ('authorize_lightdash_validation', 'read_lightdash_validation_case', 'read_lightdash_validation_receipt')
_STEPS = {
    **desktop.STEPS,
    'validation_available': 'Would you like to compare this report with its private Omni version using the approved test accounts?',
    'review_required': 'Resume the saved private proposal review before comparing the two reports.',
    'review_changed': 'The review changed or expired. Resume it before comparing again.',
    'host_required': 'Use a signed-in workspace that can read both reports and verify the test accounts.',
    'authorization_required': 'Confirm the read-only comparison and the private Omni target in the signed-in workspace.',
    'private_target_required': 'Check the private Omni copy, its revision and the selected model with the owner.',
    'control_required': 'Choose a different valid test value for each active filter in the private workspace.',
    'access_difference': 'Stop and check the affected role and row restrictions with the model owner.',
    'invalid_result': 'Check that both saved queries completed with all rows and totals at the same snapshot.',
    'data_difference': 'Compare the affected saved query, row order, calculations and totals in the private workspace.',
    'filter_difference': 'Check the filter value, tile mapping, exclusions and reset behavior in the private workspace.',
    'render_difference': 'Check visible values, placement, labels, formatting and interactions on both reports.',
    'evidence_required': 'Check the current signed-in sessions and refresh the missing comparison evidence.',
    'disposition_required': 'Review each approximation and confirm that excluded behavior is still disabled.',
    'rehearsal_matched': 'The rehearsal matched. Use authorized signed-in observations for the live comparison.',
    'validation_matched': 'This comparison matched. Review the private evidence and any remaining desktop checks before sign-off.',
}


class _Hold(Exception):
    pass


def _check(ok, reason='evidence_required'):
    if not ok:
        raise _Hold(reason)


def _reply(status, **details):
    return dict(review.chat._NO_AUTHORITY, production_ready=False, status=status,
                next_step=_STEPS[status], **details)


class _Lookup:
    """Retain only the snapshot rechecked by the existing, read-only ledger lookup."""
    def __init__(self, host):
        self.host = host
        self.inspect_migration_review = getattr(host, 'inspect_migration_review', None)
        self.resume_migration_review = getattr(host, 'resume_migration_review', None)

    def read_lightdash_review(self):
        self.snapshot = deepcopy(self.host.read_lightdash_review())
        return self.snapshot


def _accepted(host, active):
    lookup = _Lookup(host)
    decision = review.resume_review(lookup, active)
    if decision.get('review_status') != 'proposal_accepted':
        reason = decision.get('review_status', decision.get('reason'))
        raise _Hold(reason if reason in review._STEPS else 'review_required')
    snapshot = lookup.snapshot
    _check(snapshot['proposal_sha256'] == decision['proposal_sha256'], 'review_changed')
    return snapshot, decision['receipt_sha256']


def _controls(asset):
    return [c for c in asset['filters'] if not c['default'].get('disabled')]


def _editable(asset):
    # Null tests and fixed current-period predicates have no value to replace or clear.
    fixed = ('isNull', 'notNull', 'inTheCurrent', 'notInTheCurrent', 'inPeriodToDate')
    return [c for c in _controls(asset) if c['default']['operator'] not in fixed]


def _states(asset):
    yield 'default', None
    for control in _editable(asset):
        yield 'change', control
        if not control['default'].get('required'):
            yield 'clear', control
        yield 'reset', control


def _key(asset):
    return asset['asset_type'] + ':' + asset['asset_id']


def _plan(snapshot, receipt):
    content = snapshot['proposal']['files']['content']
    assets = {}
    count = 0
    for asset in content['assets']:
        tiles = [t['tile_id'] for t in asset['tiles'] if t.get('chart_id')]
        _check(tiles and len(set(tiles)) == len(tiles) and _key(asset) not in assets)
        assets[_key(asset)] = dict(destination=asset['destination'], placements=tiles,
                                   controls=[c['id'] for c in _editable(asset)])
        count += len(tiles) * len(ROLES) * len(list(_states(asset)))
    dispositions = {i['id']:i['status'] for i in content['items'] if i['status'] in ('approximate', 'excluded')}
    return dict(schema='lightdash-validation.v1', proposal_sha256=snapshot['proposal_sha256'],
                receipt_sha256=receipt, assets=assets, roles=list(ROLES), cases=count,
                dispositions=dispositions, read_only=True)


def _permission(host, snapshot, plan, *, inspect=False, scope=None):
    request = dict(plan, nonce=secrets.token_hex(32))
    if inspect:
        request['operation'] = 'inspect_desktop'
        grant = deepcopy(host.inspect_lightdash_desktop(deepcopy(request)))
    else:
        if scope:
            request['scope_sha256'] = scope
        grant = deepcopy(host.authorize_lightdash_validation(deepcopy(request)))
    if (type(grant) is dict and grant.keys() == {'binding_sha256', 'blocked'}
            and grant['binding_sha256'] == digest(request) and type(grant['blocked']) is str
            and grant['blocked'] in desktop.BLOCKERS):
        raise _Hold(grant['blocked'])
    _check(type(grant) is dict and set(grant) == {'binding_sha256', 'expires_at', 'snapshot_sha256',
           'mode', 'platform', 'desktop_host', 'targets'} and grant['binding_sha256'] == digest(request)
           and grant['platform'] in ('darwin', 'win32') and grant['desktop_host'] in ('claude_code', 'codex', 'cursor')
           and (grant['mode'] == 'rehearsal' or (grant['mode'] == 'native' and grant['platform'] == sys.platform))
           and pilot._pin(grant['snapshot_sha256']) and type(grant['expires_at']) is int
           and time.time() < grant['expires_at'], 'authorization_required')
    _check(time.time() < snapshot['expires_at'], 'review_changed')
    current = snapshot['evidence']
    targets = grant['targets']
    _check(type(targets) is dict and targets.keys() == plan['assets'].keys(), 'private_target_required')
    seen = set()
    for asset in snapshot['proposal']['files']['content']['assets']:
        target = targets[_key(asset)]
        _check(type(target) is dict and set(target) == {'origin', 'model_id', 'document_id', 'revision',
               'destination', 'private', 'changes', 'model_revision_sha256'} and target['private'] is True
               and target['origin'] == current['origin'] and target['model_id'] == current['inputs'][0]['model_id']
               and target['model_revision_sha256'] == current['inputs'][3]['revision_sha256']
               and target['destination'] == asset['destination'] and pilot._text(target['document_id'])
               and target['document_id'] not in seen and pilot._text(target['revision']), 'private_target_required')
        seen.add(target['document_id'])
        changes = target['changes']
        _check(type(changes) is dict and changes.keys() == set(plan['assets'][_key(asset)]['controls']), 'control_required')
        for control in _editable(asset):
            values = changes[control['id']]
            rule = control['default']
            _check(type(values) is list and values and all(type(v) in (str, int, float, bool) for v in values)
                   and (rule['operator'] not in ('inBetween', 'notInBetween') or len(values) == 2)
                   and digest(values) != digest(rule['values']) and (not rule.get('singleValue') or len(values) == 1),
                   'control_required')
    return grant


def _filters(asset, tile, state, changed, changes):
    # Compare observed effective controls, including overrides. Never send expected results to a reader.
    expected = {}
    for control in _controls(asset):
        ref = control['targets'][tile['tile_id']]
        if ref is False:
            continue
        name = control['id']
        values = control['default']['values']
        if control is changed and state in ('change', 'clear'):
            values = changes[name] if state == 'change' else []
        expected[name] = dict(control['default'], target_id=ref['target_id'], values=values)
    return expected


def _subjects(model, tile):
    rows = [r for r in model['access'] if r['target_id'] == tile['access_id']]
    _check(len(rows) == 1, 'access_difference')
    subjects = {role:rows[0]['checks'][role]['source_subject'] for role in ROLES}
    if 'target_id' in tile['query']:  # Reviewed SQL chart, never raw SQL.
        matches = [r for r in model['definitions'] if r['kind'] == 'sql_chart'
                   and r['target_id'] == tile['query']['target_id']]
        _check(len(matches) == 1 and all(matches[0]['checks'][role]['source_subject'] == subjects[role]
                                        for role in ROLES), 'access_difference')
    return subjects


def _observe(host, grant, run, case, side, subject, seen):
    request = dict(case, side=side, run_sha256=run)
    # The host resolves the subject from the reviewed mapping. Do not echo it into the request.
    item = deepcopy(host.read_lightdash_validation_case(deepcopy(request)))
    _check(type(item) is dict and set(item) == {'binding_sha256', 'subject_ref', 'snapshot_sha256',
           'evidence_sha256', 'revision', 'document_id', 'result', 'filters', 'render'}
           and item['binding_sha256'] == digest(request) and item['snapshot_sha256'] == grant['snapshot_sha256']
           and pilot._pin(item['evidence_sha256']) and item['evidence_sha256'] not in seen)
    seen.add(item['evidence_sha256'])
    _check(item['subject_ref'] == subject, 'access_difference')
    return item


def _render(item, role, *, disabled=False):
    view = item['render']
    if disabled:
        _check(view == {'state': 'disabled'}, 'disposition_required')
        return view
    features = ('layout', 'labels', 'marks', 'formatting', 'interactions')
    _check(type(view) is dict and set(view) == {'state', 'clipped', 'unexpected_scroll', *features}
           and all(pilot._pin(view[k]) for k in features)
           and view['clipped'] is False and view['unexpected_scroll'] is False, 'render_difference')
    if role in ('denied', 'missing_attribute'):
        _check(view['state'] in ('empty', 'denied'), 'access_difference')
    else:
        _check(view['state'] == ('data' if item['result']['rows'] else 'empty'), 'render_difference')
    return view


def _compare(pair, tile, expected, case, baseline, progress):
    role = case['role']
    left, right = pair
    reason = results.compare(left['result'], right['result'], role)
    if reason:
        progress['difference'] = reason
        raise _Hold(reason if reason in ('access_difference', 'invalid_result') else 'data_difference')
    data = left['result']
    if role in ('allowed', 'restricted') and case['state'] == 'default':
        _check(data['rows'], 'access_difference')
    if data['rows']:
        for option, key in (('showResultsTotal', 'totals'), ('showSubtotals', 'subtotals')):
            _check(not (tile.get('visual') or {}).get(option) or data[key], 'invalid_result')
    # A fully reviewed exclusion may disable rendering, never the data/access checks.
    excluded = tile.get('visual') is None
    renders = [_render(left, role), _render(right, role, disabled=excluded)]
    _check(excluded or renders[0] == renders[1], 'render_difference')
    # A disabled target has no separate render state to describe a denied report.
    for item in pair:
        controls = {} if renders[0]['state'] == 'denied' else expected
        _check(digest(item['filters']) == digest(controls), 'filter_difference')
    # A reset or excluded placement must also reproduce its original saved result.
    key = (case['asset'], case['tile_id'], role)
    fingerprint = digest([data, renders[0]])
    if case['state'] == 'default':
        baseline[key] = fingerprint
    elif case['state'] == 'reset' or case['control_id'] not in expected:
        _check(baseline[key] == fingerprint, 'filter_difference')


def _run(host, snapshot, grant, plan, progress, scope):
    def check_current():
        _check(time.time() < snapshot['expires_at'], 'review_changed')
        _check(time.time() < grant['expires_at'], 'authorization_required')

    _, inventory, _, model, _ = snapshot['evidence']['inputs']
    seen, baseline, pins = set(), {}, []
    run = digest(grant)
    for i, asset in enumerate(snapshot['proposal']['files']['content']['assets'], 1):
        key = _key(asset)
        target = grant['targets'][key]
        charts = [(t, _subjects(model, t)) for t in asset['tiles'] if t.get('chart_id')]
        for role in ROLES:
            readers = (desktop.sessions(host, scope, run, key, role, plan['assets'][key]['placements'],
                                        digest, check_current)
                       if scope else nullcontext(host))
            with readers as reader:
                for state, control in _states(asset):
                    for j, (tile, subjects) in enumerate(charts, 1):
                        progress['at'] = dict(asset=i, placement=j, role=role, state=state)
                        case = dict(asset=key, tile_id=tile['tile_id'], role=role, state=state,
                                    control_id=control['id'] if control else None)
                        expected = _filters(asset, tile, state, control, target['changes'])
                        pair = []
                        for side, doc, revision in (('lightdash', asset['asset_id'], inventory['revision']),
                                                    ('omni', target['document_id'], target['revision'])):
                            check_current()
                            item = _observe(reader, grant, run, case, side, subjects[role], seen)
                            _check(item['document_id'] == doc and item['revision'] == revision, 'review_changed')
                            pair.append(item)
                        _compare(pair, tile, expected, case, baseline, progress)
                        pins.append([digest(case), digest(pair[0]), digest(pair[1])])
                        progress['compared'] += 1
    progress.pop('at', None)
    _check(len(pins) == plan['cases'] > 0)
    return digest(pins)


def _finish(host, grant, plan, evidence, scope):
    # Authenticate the host's final readback, including current authorization and private revisions.
    request = dict(run_sha256=digest(grant), evidence_sha256=evidence, cases=plan['cases'])
    if scope:
        request['scope_sha256'] = scope
    _check(time.time() < grant['expires_at'], 'authorization_required')
    try:
        receipt = host.read_lightdash_validation_receipt(deepcopy(request))
    except (TimeoutError, ConnectionError):
        raise _Hold('receipt_pending' if scope else 'evidence_required') from None
    _check(type(receipt) is dict and set(receipt) == {'binding_sha256', 'current', 'dispositions', 'receipt_sha256'}
           and receipt['binding_sha256'] == digest(request) and receipt['current'] is True
           and pilot._pin(receipt['receipt_sha256']))
    decisions = receipt['dispositions']
    _check(type(decisions) is dict and decisions.keys() == plan['dispositions'].keys(), 'disposition_required')
    for key, status in plan['dispositions'].items():
        decision = decisions[key]
        _check(type(decision) is dict and set(decision) == {'outcome', 'owner_ref', 'evidence_sha256'}
               and pilot._text(decision['owner_ref']) and pilot._pin(decision['evidence_sha256'])
               and decision['outcome'] == ('disabled' if status == 'excluded' else 'verified'),
               'disposition_required')
    return receipt['receipt_sha256']


def _desktop_progress(host, plan, scope, mode):
    request = dict(scope_sha256=scope, cases=plan['cases'], nonce=secrets.token_hex(32))
    try:
        response = deepcopy(host.read_lightdash_coverage(deepcopy(request)))
        _check(type(response) is dict and response.keys() == {'binding_sha256', 'current', 'records'}
               and response['binding_sha256'] == digest(request) and response['current'] is True)
        _check(mode == 'native' or all(r['mode'] == 'rehearsal' for r in response['records']))
        return response['records']
    except Exception:
        raise _Hold('coverage_required') from None


def _same_desktop(before, after, plan, scope):
    _check(all(before[k] == after[k] for k in ('mode', 'platform', 'desktop_host'))
           and desktop.scope(plan, after, digest) == scope, 'review_changed')


def _current(host, active, plan):
    fresh, saved = _accepted(host, active)
    _check(_plan(fresh, saved) == plan, 'review_changed')


def validate(host, active, *, inspect_only, show_coverage=False):
    progress = {}
    try:
        snapshot, receipt = _accepted(host, active)
        plan = _plan(snapshot, receipt)
        progress.update(cases=plan['cases'], compared=0, assets=len(plan['assets']),
                        exceptions=len(plan['dispositions']))
        scoped = any(callable(getattr(host, key, None)) for key in
                     ('inspect_lightdash_desktop', 'open_lightdash_session', 'read_lightdash_coverage'))
        required = desktop.READS if scoped else _READS
        _check(all(callable(getattr(host, key, None)) for key in required), 'host_required')
        scope = None
        if scoped:
            preview = _permission(host, snapshot, plan, inspect=True)
            scope = desktop.scope(plan, preview, digest)
            progress.update(platform=preview['platform'], desktop_host=preview['desktop_host'], mode=preview['mode'])
        if show_coverage:
            _check(scope and inspect_only, 'host_required')
            records = _desktop_progress(host, plan, scope, preview['mode'])
            _same_desktop(preview, _permission(host, snapshot, plan, inspect=True), plan, scope)
            _current(host, active, plan)
            _check(time.time() < preview['expires_at'], 'authorization_required')
            try:
                matrix = coverage.evaluate(records, scope, plan['cases'], int(time.time()))
            except ValueError:
                raise _Hold('coverage_required') from None
            return _reply('coverage_pending' if matrix['remaining'] else 'coverage_complete', **progress, **matrix)
        if inspect_only:
            if scoped and preview['mode'] == 'rehearsal':
                return _reply('rehearsal_available', **progress)
            return _reply('validation_available', **progress)
        grant = _permission(host, snapshot, plan, scope=scope)
        if scoped:
            _same_desktop(preview, grant, plan, scope)
            _current(host, active, plan)
        evidence = _run(host, snapshot, grant, plan, progress, scope)
        if scoped:
            _same_desktop(grant, _permission(host, snapshot, plan, inspect=True), plan, scope)
            _current(host, active, plan)
        pin = _finish(host, grant, plan, evidence, scope)
        _current(host, active, plan)
        _check(time.time() < grant['expires_at'], 'authorization_required')
        status = 'rehearsal_matched' if grant['mode'] == 'rehearsal' else 'validation_matched'
        progress.update(platform=grant['platform'], desktop_host=grant['desktop_host'])
        return _reply(status, validation_sha256=pin, **progress)
    except desktop.IncompleteRestore:
        reason = 'restore_required'
    except desktop.UnexpectedMarks:
        role = progress.get('at', {}).get('role')
        reason = 'access_difference' if role in ('denied', 'missing_attribute') else 'render_difference'
    except _Hold as hold:
        if str(hold) in review._STEPS:
            return dict(review.chat._NO_AUTHORITY, production_ready=False, status='review_required',
                        reason=str(hold), next_step=review._STEPS[str(hold)], **progress)
        reason = str(hold) if str(hold) in _STEPS else 'evidence_required'
    except Exception:
        # No provider messages, test identities, titles, filter values or rows in chat.
        reason = 'evidence_required'
    return _reply(reason, **progress)


def actions(host, context):
    active = deepcopy(context)
    result = {'lightdash_validation_status': lambda: validate(host, active, inspect_only=True),
              'lightdash_validate_pilot': lambda: validate(host, active, inspect_only=False)}
    if callable(getattr(host, 'inspect_lightdash_desktop', None)) and callable(getattr(host, 'read_lightdash_coverage', None)):
        result['lightdash_desktop_coverage'] = lambda: validate(host, active, inspect_only=True, show_coverage=True)
    return result
