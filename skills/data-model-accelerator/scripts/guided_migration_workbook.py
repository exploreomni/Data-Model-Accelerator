"""Optional migration intake, persisted through the guided engagement's existing lock and revisions."""
import hashlib

import guided_workflow as guided
import workflow_files

ACTIONS = ('observe', 'create', 'use_existing', 'continue', 'preview', 'confirm', 'adopt', 'status')
BASES = ('read_only_listing', 'approved_retained_inventory')
KEY = 'migration_workbook'
OFFER = 'Create a migration workbook from the source inventory, use an existing tracker, or continue without one?'


def _retain(run, kind, value):
    raw = guided._bytes(value)
    sha = hashlib.sha256(raw).hexdigest()
    directory = run / 'migration-workbooks'
    workflow_files.run_directory(directory)
    path = directory / (kind + '-' + sha + '.json')
    try:
        guided._atomic_write(path, raw, replace=False)
    except FileExistsError:
        guided._require(guided._json_with_hash(path)[1] == sha, 'Retained workbook record differs from its digest.')
    return {'path': str(path), 'sha256': sha}


def _load(pin):
    data, sha = guided._nonsecret_json(pin['path'])
    guided._require(sha == pin['sha256'], 'Retained migration workbook input changed.')
    return data


def observe(state, run, inventory, source_evidence, source_ref):
    from migration_register import validate_inventory
    guided._require(state['answers'].get('engagement_type') == 'migration', 'Record migration intent before offering a workbook.')
    route = state.get('migration_route')
    if route and 'pilot_review' in route and not route.get('confirmed_wave_sha256'):
        from migration_routing import validate
        validate(route)
        return  # OAA owns the report. A pilot needs no second inventory or spreadsheet.
    guided._require(inventory and source_evidence in BASES and isinstance(source_ref, str)
                    and 0 < len(source_ref.strip()) <= 500, 'Provide the source listing or approved inventory and its evidence reference.')
    guided._secrets(source_ref)
    data, _ = guided._nonsecret_json(inventory, answer_file=True)
    validate_inventory(data)
    if route:
        guided._require(data['platform'].strip().casefold() == route['source_platform'],
                        'The tracker source differs from the migration route.')
        if route['coordinator'] == 'oaa' and not route['confirmed_wave_sha256']:
            return  # The coordinator owns the tracker choice, including continuing without one.
    # A destination-access result has no source asset inventory. A normalized
    # inventory plus its observed read / import reference supplies this offer.
    descriptor = {k: data[k] for k in ('platform', 'instance', 'scope', 'captured_at', 'coverage')}
    pin = _retain(run, 'inventory', data)
    current = state.get(KEY, {})
    if current.get('inventory') == pin and current.get('migration_scope') == state['answers'].get('migration_scope'):
        return
    state[KEY] = {'status': 'offered', 'source': descriptor, 'inventory': pin, 'asset_count': len(data['assets']),
                  'source_evidence': source_evidence, 'source_ref': source_ref.strip(), 'choice': None,
                  'migration_scope': state['answers'].get('migration_scope')}
    if all(descriptor[k] == current.get('source', {}).get(k) for k in ('platform', 'instance', 'scope')):
        entry = state[KEY]
        if current['choice'] == 'continue':
            entry.update(choice='continue', status='continued')
        elif current['choice'] == 'use_existing':
            entry.update(choice='use_existing', status='needs_preview', tracker=current['tracker'], config=current.get('config'))
        elif current['choice'] == 'create':
            prior = current.get('tracker') or current.get('previous_tracker')
            if prior and guided._path(prior).exists():
                entry.update(choice='create', status='refresh_available', previous_tracker=prior)


def _file_sha(path):
    from migration_preflight import read_bytes
    return hashlib.sha256(read_bytes(path)).hexdigest()


def sync(state):
    """Refresh resume guidance and invalidate an edited tracker before reusing its scope."""
    state['next_actions'] = [a for a in state['next_actions'] if a['id'] != KEY]
    entry = state.get(KEY)
    if not entry:
        return
    if state['answers'].get('engagement_type') != 'migration':
        state.pop(KEY)
        return
    if entry['migration_scope'] != state['answers'].get('migration_scope'):
        # A model-only engagement can still use asset priorities as evidence,
        # but a previous artifact scope cannot authorize the expanded route.
        entry['migration_scope'] = state['answers'].get('migration_scope')
        if entry.get('preview') or entry.get('confirmation'):
            entry['status'] = 'needs_preview'
            entry.pop('preview', None)
            entry.pop('confirmation', None)
    if entry.get('preview'):
        try:
            for key in ('inventory', 'preview', 'confirmation'):
                pin = entry.get(key)
                if pin and _file_sha(pin['path']) != pin['sha256']:
                    raise ValueError('Retained migration workbook input changed.')
            current = _file_sha(entry['tracker'])
        except (OSError, ValueError):
            current = None
        if current != entry['tracker_sha256']:
            entry['status'] = 'needs_preview'
            entry.pop('confirmation', None)
            entry.pop('preview')
    status = entry['status']
    if status == 'continued' or state.get('migration_route', {}).get('coordinator') == 'oaa':
        return
    prompts = {'offered': OFFER, 'refresh_available': 'Use create to refresh the saved workbook into a new local version with its decisions.',
               'creating': 'Resume creation of the selected migration workbook.',
               'ready_for_review': 'Review and prioritize the source assets in the selected workbook, then preview the first batch.',
               'needs_preview': 'Review the updated tracker or migration scope and generate a fresh first-batch preview.',
               'preview': 'Review the proposed first batch and held rows with the user before recording confirmation.',
               'confirmed': 'Use the confirmed first batch for migration planning within the selected modeling scope.'}
    state['next_actions'].append({'id': KEY, 'scope': 'discovery', 'action': prompts[status]})


def apply(run, action, *, inventory=None, source_evidence=None, source_ref=None, tracker=None,
          config=None, digest=None, confirmation_ref=None, receipt=None):
    from migration_register import create_workbook, preview, confirm
    run = guided._path(run)
    provided = {k for k, v in {'inventory': inventory, 'source_evidence': source_evidence, 'source_ref': source_ref,
                               'tracker': tracker, 'config': config, 'digest': digest, 'confirmation_ref': confirmation_ref, 'receipt': receipt}.items()
                if v is not None}
    permitted = {'observe': {'inventory', 'source_evidence', 'source_ref'}, 'create': set(), 'use_existing': {'tracker', 'config'},
                 'preview': {'config'}, 'confirm': {'digest', 'confirmation_ref'}, 'adopt': {'receipt'}, 'continue': set(), 'status': set()}
    guided._require(action in permitted and provided <= permitted[action], 'Unsupported parameters for the workbook action.')
    with guided._lock(run):
        state = guided.load_engagement(run)
        route = state.get('migration_route')
        if route and route['coordinator'] == 'oaa':
            guided._require(action in ('status', 'observe', 'use_existing', 'adopt'),
                            'Keep the OAA tracker decision. Adopt the confirmed wave without another confirmation.')
        saved = guided._digest(state.get(KEY))
        sync(state)
        if action == 'observe':
            observe(state, run, inventory, source_evidence, source_ref)
        elif action != 'status':
            entry = state.get(KEY)
            guided._require(entry is not None, 'Capture the previous platform inventory for this migration before selecting a workbook.')
            if action == 'continue':
                for key in ('tracker', 'tracker_sha256', 'config', 'preview', 'confirmation', 'previous_tracker'):
                    entry.pop(key, None)
                entry.update(status='continued', choice='continue')
            else:
                source = _load(entry['inventory'])
                if action == 'create':
                    if entry.get('choice') != 'create' or entry['status'] == 'refresh_available':
                        # Reserve a fresh, private path in the durable state first.
                        # A retry after interruption can find the same workbook.
                        from uuid import uuid4
                        path = run / 'migration-workbooks' / ('migration-intake-' + uuid4().hex[:10] + '.xlsx')
                        entry.update(choice='create', status='creating', tracker=str(path))
                        for key in ('config', 'tracker_sha256', 'preview', 'confirmation'):
                            entry.pop(key, None)
                        sync(state)
                        guided._save(run, state, 'migration_workbook_selected')
                    if entry['status'] == 'creating':
                        path = guided._path(entry['tracker'])
                        if not path.exists():
                            create_workbook(source, path, previous=entry.get('previous_tracker'))
                        else:
                            preview(source, path)  # Recovery after the exclusive creation succeeded.
                        entry.pop('previous_tracker', None)
                        entry['status'] = 'ready_for_review'
                elif action == 'use_existing':
                    guided._require(tracker is not None, 'Select an existing local tracker file.')
                    path = guided._path(tracker)
                    mapping = guided._nonsecret_json(config, answer_file=True)[0] if config else None
                    adopting = route and route.get('coordinator') == 'oaa' and route.get('confirmed_wave_sha256')
                    review = preview(source, path, mapping, guided=not adopting,
                                     reviewed_sha256=entry.get('tracker_sha256') if entry.get('tracker') == str(path) else None)
                    if review.get('next_action') in ('review_encoding', 'select_export'):
                        return review
                    if (entry.get('choice'), entry.get('tracker'), entry.get('config')) != ('use_existing', str(path), mapping):
                        for key in ('tracker_sha256', 'preview', 'confirmation', 'previous_tracker'):
                            entry.pop(key, None)
                        entry.update(choice='use_existing', tracker=str(path), config=mapping, status='ready_for_review')
                else:
                    guided._require(entry['choice'] in ('create', 'use_existing') and entry['status'] not in ('creating', 'refresh_available'),
                                    'Select a workbook before previewing or confirming the first batch.')
                    path = guided._path(entry['tracker'])
                    mapping = guided._nonsecret_json(config, answer_file=True)[0] if config else entry.get('config')
                    received = None
                    if action == 'adopt':
                        guided._require(receipt is not None, 'Supply the retained confirmed-wave receipt from the handoff.')
                        received, received_sha = guided._nonsecret_json(receipt, answer_file=True)
                        if route and route['confirmed_wave_sha256']:
                            guided._require(received_sha == route['confirmed_wave_sha256'], 'Confirmed wave pin changed.')
                        guided._require(type(received) is dict and received.get('schema') == 'migration-confirmed-wave.v1'
                                        and received.get('status') == 'confirmed', 'A confirmed-wave receipt is required.')
                        digest, confirmation_ref = received.get('preview_sha256'), received.get('confirmation_ref')
                    if action in ('preview', 'adopt'):
                        # Keep a previously confirmed handoff byte-exact. New edits get a fresh review.
                        result = preview(source, path, mapping, guided=action == 'preview',
                                         reviewed_sha256=entry.get('tracker_sha256'))
                        if result.get('next_action') in ('review_encoding', 'select_export'):
                            return result
                        if entry.get('preview', {}).get('preview_sha256') != result['preview_sha256']:
                            entry.pop('confirmation', None)
                            entry['status'] = 'preview'
                        entry.update(config=mapping, tracker_sha256=result['tracker_sha256'], preview={
                            **_retain(run, 'preview', result), 'preview_sha256': result['preview_sha256'],
                            'proposed_count': len(result['proposed']), 'held_count': len(result['held']), 'first_tier': result['first_tier']})
                    if action in ('confirm', 'adopt'):
                        guided._require(bool(digest) and digest == entry.get('preview', {}).get('preview_sha256'),
                                        'Generate a current preview and confirm its exact digest.')
                        guided._require(isinstance(confirmation_ref, str) and 0 < len(confirmation_ref.strip()) <= 1024,
                                        'Retain the user confirmation reference.')
                        guided._secrets(confirmation_ref)
                        result = confirm(source, path, mapping, digest, confirmation_ref)
                        if received is not None:
                            guided._require(guided._digest(result) == guided._digest(received),
                                            'Received wave differs from the verified first batch.')
                        entry.update(status='confirmed', confirmation={**_retain(run, 'first-batch', result),
                            'asset_count': len(result['assets']), 'preview_sha256': digest})
                        if route:
                            if received is not None:
                                entry['confirmation']['adopted_sha256'] = received_sha
                            from migration_routing import current
                            current(state)
                    guided._require(_file_sha(path) == result['tracker_sha256'], 'Tracker changed during review. Generate a fresh preview.')
        sync(state)
        if saved == guided._digest(state.get(KEY)):
            return state
        return guided._save(run, state, 'migration_workbook_' + action)


def worker_context(state, request):
    """Bind the reviewed first wave to planning or an explicitly scoped worker."""
    entry = state.get(KEY) or {}
    selected = request.get('migration_assets')
    planning_with_workbook = request['role'] == 'migration_project_manager' and entry.get('choice') in ('create', 'use_existing')
    if selected is None and not planning_with_workbook:
        return None
    guided._require(state['answers'].get('engagement_type') == 'migration' and entry.get('status') == 'confirmed',
                    'A confirmed current first batch is required for workbook-scoped work.')
    scope = state['answers'].get('migration_scope')
    guided._require(scope and scope == entry['migration_scope'], 'Record the scope of modeling work before dispatching a first batch.')
    receipt = entry['confirmation']
    batch = _load(receipt)
    guided._require(batch['tracker_sha256'] == _file_sha(entry['tracker']) and
                    batch['preview_sha256'] == receipt['preview_sha256'], 'First batch changed. Preview and confirm it again.')
    scope_use = 'model_dependencies_and_artifact_handoff' if scope == 'full_dashboard' else 'model_dependencies_only'
    context = {'confirmation_sha256': receipt['sha256'], 'migration_scope': scope, 'scope_use': scope_use,
               'asset_count': len(batch['assets']),
               'instruction': 'Use this batch to prioritize model dependencies. Return structured issues, notes and mappings '
                              'using scripts/migration_work_log.py and references/migration-workbook.md. '
                              'Build artifacts only through the separate, explicitly selected artifact handoff.'}
    if selected is None:
        # The local planning coordinator can read this immutable, confirmed-only
        # receipt. Other workers receive only their explicit typed asset slice.
        context['confirmed_receipt'] = receipt['path']
    else:
        guided._require(type(selected) is list and 0 < len(selected) <= 512 and all(
            type(a) is dict and set(a) == {'asset_type', 'asset_id'} and
            all(isinstance(v, str) for v in a.values()) for a in selected), 'Supply a bounded list of typed source asset IDs.')
        from migration_tracker import key
        keys = [key(a['asset_type'], a['asset_id']) for a in selected]
        allowed = {key(a['asset_type'], a['asset_id']) for a in batch['assets']}
        guided._require(len(set(keys)) == len(keys) and set(keys) <= allowed, 'Asset falls outside the confirmed first batch.')
        context.update(asset_count=len(keys), assets=[{'asset_type': t, 'asset_id': i} for t, i in sorted(keys)])
    return context
