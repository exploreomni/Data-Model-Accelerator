"""Optional model-work boundary for a migration. No transport, importer or target writes."""
import copy
import re
from urllib.parse import urlsplit

from ae_common import require


FIELDS = {
    'schema_version', 'coordinator', 'coordinator_id', 'decision_sha256', 'method',
    'source_platform', 'source_revision', 'assets', 'destination', 'treatment',
    'model_id', 'target_origin', 'gap_ids', 'confirmed_wave_sha256',
    'allow_model_changes', 'allow_warehouse_changes', 'authorizes_target_write',
}
EVIDENCE = {
    'connection': 'Verify the model connection and environment.',
    'topic': 'Identify the Topic and its visible entry points.',
    'base_view': 'Match the base view and source population.',
    'fields': 'Compare field IDs, types and visibility on the selected Topic.',
    'formulas': 'Compare the source calculation, aggregation and totals with the governed metric.',
    'joins': 'Check join keys, cardinality, fanout and source row retention.',
    'grain': 'Check keys and grouping at the selected grain.',
    'nulls': 'Check missing rows, null defaults and empty groups.',
    'dates': 'Check calendar versus timestamp behavior, time zone and boundary dates.',
    'filters': 'Check defaults, changed states, reset and scope of each filter.',
    'access': 'Verify grants and row visibility for the intended principal.',
}
COMPARISONS = tuple(EVIDENCE)


def _identifier(value):
    return isinstance(value, str) and re.fullmatch('[A-Za-z0-9_.:-]{1,200}', value)


def _hash(value):
    return isinstance(value, str) and re.fullmatch('[a-f0-9]{64}', value)


def _text(value, limit):
    return isinstance(value, str) and 0 < len(value) <= limit and value == value.strip() and value.isprintable()


def asset_keys(rows):
    require(type(rows) is list and 1 <= len(rows) <= 512, 'Select a bounded slice of source assets.')
    keys = set()
    for row in rows:
        require(type(row) is dict and set(row) == {'asset_type', 'asset_id'} and
                _text(row['asset_type'], 256) and _text(row['asset_id'], 256), 'Use typed source asset IDs.')
        keys.add((row['asset_type'].casefold(), row['asset_id']))
    require(len(keys) == len(rows), 'Duplicate typed source asset.')
    return keys


def validate(route):
    from guided_workflow import _secrets
    _secrets(route)
    require(type(route) is dict and set(route) - {'pilot_review', 'interview'} == FIELDS and type(route['schema_version']) is int
            and route['schema_version'] == 1, 'Expected a version 1 migration route.')
    require(route['coordinator'] in ('oaa', 'dma') and _identifier(route['coordinator_id'])
            and _hash(route['decision_sha256']) and route['method'] in ('accelerator', 'importer'),
            'Retain the selected coordinator, method and decision pin.')
    require(isinstance(route['source_platform'], str) and re.fullmatch('[a-z0-9_-]{1,64}', route['source_platform'])
            and _text(route['source_revision'], 256), 'Confirm the source and revision.')
    asset_keys(route['assets'])
    require(route['destination'] in ('app', 'dashboard', 'workbook', 'report', 'multiple')
            and route['treatment'] in ('preserve', 'redesign'), 'Retain the selected treatment and destination.')
    origin = route['target_origin']
    require(_text(origin, 512) and re.fullmatch(r'https://[a-zA-Z0-9.-]+(?::\d+)?', origin), 'Invalid target origin.')
    parsed = urlsplit(origin)
    require(parsed.hostname and parsed.port != 0 and _identifier(route['model_id']), 'Use an HTTPS origin and model ID.')
    gaps = route['gap_ids']
    require(type(gaps) is list and len(gaps) <= 64 and all(_identifier(i) for i in gaps)
            and len(set(gaps)) == len(gaps), 'Select distinct model gap IDs.')
    require(route['confirmed_wave_sha256'] is None or _hash(route['confirmed_wave_sha256']),
            'Invalid confirmed wave pin.')
    require(type(route['allow_model_changes']) is bool and type(route['allow_warehouse_changes']) is bool
            and route['authorizes_target_write'] is False, 'Routing cannot authorize writes.')
    if 'interview' in route:
        from interview_decisions import check_handoff
        check_handoff(route['interview'], route['coordinator_id'])
    if 'pilot_review' in route:
        require(route['pilot_review'] == 'sigma-tabs-v1' and route['coordinator'] == 'oaa'
                and route['source_platform'] == 'sigma' and route['method'] == 'accelerator'
                and route['treatment'] == 'preserve' and len(route['assets']) == 1
                and not route['allow_warehouse_changes'], 'Keep the Sigma pilot scoped to one selected report.')


def assess(route, comparison=None):
    """A paired, scoped observation can explain reuse. It cannot authorize a model change."""
    validate(route)
    missing, mismatch = [], []
    if comparison is not None:
        require(type(comparison) is dict and set(comparison) == {'decision_sha256', 'source', 'target'}
                and comparison['decision_sha256'] == route['decision_sha256'],
                'Check the comparison against the current migration decision.')
        sides = [comparison['source'], comparison['target']]
        require(all(type(side) is dict and set(side) <= set(COMPARISONS) and all(_hash(v) for v in side.values())
                    for side in sides), 'Supply hashes of the reviewed source and target binding evidence.')
        missing = [key for key in COMPARISONS if any(key not in side for side in sides)]
        mismatch = [key for key in COMPARISONS if key not in missing and sides[0][key] != sides[1][key]]
    if comparison is not None and not missing and not mismatch:
        status = 'reconcile_gap' if route['gap_ids'] else 'reuse_existing'
    elif missing:
        status = 'incomplete_evidence'
    elif mismatch and route['gap_ids'] and set(mismatch) != set(route['gap_ids']):
        status = 'reconcile_gap'
    elif not route['allow_model_changes']:
        status = 'model_changes_restricted'
    elif route['gap_ids']:
        status = 'scoped_model_gap'
    elif route['coordinator'] == 'dma' and comparison is None and route['method'] == 'accelerator':
        status = 'retain_dma_scope'
    else:
        status = 'confirm_mismatch' if comparison else 'return_to_coordinator'
    review = {k: EVIDENCE.get(k, 'Compare the named definition and return the smallest unresolved difference.')
              for k in (missing + mismatch or route['gap_ids'])}
    result = {'status': status, 'missing': missing, 'mismatch': mismatch, 'evidence_to_check': review,
            'coordinator': route['coordinator'], 'coordinator_id': route['coordinator_id'],
            'decision_sha256': route['decision_sha256'], 'method': route['method'],
            'destination': route['destination'], 'gap_ids': route['gap_ids'],
            'model_intake': status in ('scoped_model_gap', 'retain_dma_scope'),
            'authorizes_target_write': False, 'live_verification': False}
    if (route['source_platform'] == 'sigma' and route['coordinator'] == 'oaa'
            and route['treatment'] == 'preserve' and route['method'] == 'accelerator'):
        if 'pilot_review' in route:
            result['pilot_review'] = route['pilot_review']
        result['next_step'] = {
            'reuse_existing': 'Reuse the matched Omni definitions. Return to the selected report without a model build.',
            'incomplete_evidence': 'Check the missing evidence before deciding whether the model needs changes.',
            'reconcile_gap': 'The comparison and requested changes disagree. Review them together before proceeding.',
            'model_changes_restricted': 'Return the differences for review. No shared model change has been approved.',
            'scoped_model_gap': 'Review only the agreed differences. Keep the chosen destination and get separate approval before writing.',
            'confirm_mismatch': 'Show which results could change and confirm the smallest necessary model adjustment.',
            'return_to_coordinator': 'Compare the existing definitions with the selected Sigma report before starting model work.',
        }[status]
    return result


def scoped_answers(route, answers):
    require(assess(route)['model_intake'], 'Return to the coordinator. No scoped DMA modeling request.')
    supplied = dict(answers)
    fixed = {'engagement_type': 'migration', 'semantic_target': 'omni'}
    if route['coordinator'] == 'oaa':
        # The originating artifact engagement owns delivery, even when its destination is a dashboard.
        fixed['migration_scope'] = 'model_semantic'
    if not route['allow_warehouse_changes']:
        fixed['modeling_scope'] = 'omni_native_only'
    for name, value in fixed.items():
        require(supplied.setdefault(name, value) == value, 'This change conflicts with the migration route: ' + name)
    return supplied


def current(state):
    """Recheck restrictions and typed membership before a worker or continuation receives the route."""
    route = state['migration_route']
    require(scoped_answers(route, state['answers']) == state['answers'], 'Migration scope is no longer current.')
    require(state['migration_route_source_sha256'] == state['inputs']['source']['fingerprint']['value'],
            'Source changed. Reassess the affected bindings with the coordinator.')
    wave = route['confirmed_wave_sha256']
    book = state.get('migration_workbook', {})
    if wave or book.get('choice') in ('create', 'use_existing'):
        from guided_migration_workbook import worker_context
        pin = book.get('confirmation', {})
        retained = pin.get('adopted_sha256', pin.get('sha256'))
        if route['coordinator'] == 'dma' and not wave and retained:
            route = {**route, 'confirmed_wave_sha256': retained}
            wave = retained
        require(wave and wave == retained
                and book.get('source', {}).get('platform', '').casefold() == route['source_platform'],
                'Adopt the matching confirmed wave before dispatch or handoff.')
        worker_context(state, {'role': 'source_specialist', 'migration_assets': route['assets']})
    return route


def guidance(state):
    route = state['migration_route']
    try:
        current(state)
    except (ValueError, OSError):
        if state['migration_route_source_sha256'] != state['inputs']['source']['fingerprint']['value']:
            message = 'Source changed. Reassess the affected bindings with the migration coordinator.'
        elif route['confirmed_wave_sha256']:
            message = 'Check the pinned tracker and adopt the matching confirmed wave before dispatch or handoff.'
        else:
            message = 'Review the current tracker and confirm the selected assets before dispatch or handoff.'
    else:
        message = ('Resume the existing ' + route['coordinator'].upper() + ' migration. Keep ' +
                   route['destination'] + ' and the selected method. ' +
                   ('Return only the scoped model findings to that project.' if route['coordinator'] == 'oaa'
                    else 'Keep the selected modeling scope.'))
    omit = {'migration_route'}
    if route['coordinator'] == 'oaa':
        omit.add('migration_workbook')
    state['next_actions'] = [{'id': 'migration_route', 'scope': 'migration', 'action': message}] + [
        action for action in state['next_actions'] if action['id'] not in omit]


def worker(state, request, task):
    route = current(state)
    require(route['allow_warehouse_changes'] or (request['role'] != 'warehouse_architect'
            and (task or {}).get('stage') != 'implementation'), 'Warehouse work is outside the selected scope.')
    selected = request.get('migration_assets', route['assets'])
    require(asset_keys(selected) <= asset_keys(route['assets']), 'Worker assets exceed the scoped migration.')
    return copy.deepcopy({**route, 'assets': selected})


def frontend(state, request):
    route = current(state)
    require(request.get('schema_version') == 2 and request.get('task_mode') == 'migration',
            'A routed migration needs a version 2 migration continuation.')
    if request['choice'] == 'not_now':
        return
    destination = request.get('destination') or {}
    require(destination.get('base_url', '').rstrip('/') == route['target_origin']
            and destination.get('model_id') == route['model_id'], 'Continuation target differs from the migration.')
    expected = ['dashboard', 'app'] if route['destination'] == 'multiple' else [route['destination']]
    require(request['target_surfaces'] == expected, 'Return the model evidence to the selected destination without retargeting.')
    source_ids = request.get('dashboard_ids', []) + request.get('app_ids', [])
    # The v2 surface arrays are untyped. Require a one-to-one match before
    # exporting a scope that could otherwise collapse a Look and dashboard ID.
    require(len(source_ids) == len(set(source_ids)) == len(route['assets'])
            and set(source_ids) == {a['asset_id'] for a in route['assets']},
            'Continuation source IDs differ from the typed migration scope.')
    if route['coordinator'] == 'oaa':
        require(request['choice'] == 'prepare_handoff', 'Return evidence to the existing OAA project without starting another.')
