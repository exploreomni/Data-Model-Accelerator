"""Derive the AI/BI validation denominator from one reviewed dashboard and independent QA expectations."""
from collections import Counter
from datetime import date
import importlib.util
from pathlib import Path


_spec = importlib.util.spec_from_file_location('databricks_aibi_access',
                                              Path(__file__).with_name('databricks_aibi_access.py'))
access = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(access)
digest, need, pin, text = access.digest, access.require, access.pin, access.text
results = access.pilot._local('databricks_aibi_results')
visual = access.pilot._local('databricks_aibi_visual')
ROLES = ('allowed', 'restricted', 'denied', 'missing_attribute')
CHANNELS = ('png', 'pdf', 'scheduled_png', 'scheduled_pdf')


def _values(values):
    return (type(values) is list and len(values) <= 100 and all(
        type(v) in (int, float, bool) or text(v) for v in values) and len(set(map(digest, values))) == len(values))


def _parameter_state(asset, placed, row):
    """Check scalar values against the reviewed dataset and its actual control."""
    types = {'filter-date-picker': 'DATE', 'filter-text-entry': 'STRING', 'filter-single-select': 'STRING'}
    bindings = placed['control']['bindings']
    need(len(bindings) == 1 and placed['kind'] in types and len(row['default']) <= 1
         and len(row['change']) == 1, 'control_required')
    binding = bindings[0]
    dataset = binding['dataset_id']
    refs = binding['values']
    need(type(refs) is list and len(refs) == 1 and type(refs[0]) is dict
         and text(refs[0].get('keyword')), 'control_required')
    keyword = refs[0]['keyword']
    declared = [item for item in asset['datasets'] if item['id'] == dataset]
    kind = types[placed['kind']]
    need(refs == [dict(keyword=keyword, name=keyword)] and len(declared) == 1
         and declared[0]['kind'] == 'table' and declared[0]['sql'] is None
         and dict(keyword=keyword, dataType=kind) in declared[0]['parameters']
         and all(dataset in tile['dataset_ids'] for tile in asset['placements'] if tile['id'] in row['affected']),
         'control_required')
    for value in row['default'] + row['change']:
        need(text(value), 'control_required')
        if kind == 'DATE':
            try:
                need(date.fromisoformat(value).isoformat() == value, 'control_required')
            except ValueError:
                raise access.Hold('control_required') from None


def states(asset, controls, interactions):
    """One state observes the whole dashboard, including every unaffected placement."""
    actual = {p['id']: p for p in asset['placements'] if p['control']}
    data = {p['id'] for p in asset['placements'] if not p['control'] and p['kind'] != 'text'}
    need(data and type(controls) is dict and controls.keys() == actual.keys() and type(interactions) is list
         and len(controls) + len(interactions) <= 64, 'control_required')
    specs, seen = [], set()
    for key, row in controls.items():
        placed = actual[key]
        kinds = {b['type'] for b in placed['control']['bindings']}
        need(len(kinds) == 1 and kinds <= {'fields', 'parameters'}, 'control_required')
        specs.append((key, next(iter(kinds))[:-1], row))
    for action in interactions:
        kind, key = action['kind'], action['control_id']
        need(kind in ('cross_filter', 'drill') and key in data and (kind, key) not in seen, 'control_required')
        seen.add((kind, key))
        specs.append((key, kind, action['selection']))
    for key, kind, row in specs:
        need(type(row) is dict and set(row) == {'default', 'change', 'required', 'affected'}
             and type(row['required']) is bool and _values(row['default']) and _values(row['change'])
             and row['change'] and digest(row['default']) != digest(row['change'])
             and (not row['required'] or row['default']) and type(row['affected']) is list and row['affected']
             and len(set(row['affected'])) == len(row['affected']) and set(row['affected']) <= data,
             'control_required')
        if key in actual:
            widget = actual[key]['kind']
            if kind == 'parameter':
                _parameter_state(asset, actual[key], row)
            need(widget != 'filter-multi-select' or len(row['change']) >= 2, 'control_required')
            need(widget != 'filter-single-select' or len(row['change']) == 1, 'control_required')
            for tile in asset['placements']:
                if tile['id'] in row['affected']:
                    ignored = tile['definition']['widget']['spec'].get('ignoredFilters', [])
                    need((actual[key]['control']['scope'] == 'global' or tile['page_id'] == actual[key]['page_id'])
                         and not {key, actual[key]['widget_id']}.intersection(ignored), 'control_required')
    cases = []
    for role in ROLES:
        cases.append(dict(role=role, state='default', kind='none', control_id=None))
        if role in ROLES[2:]:
            continue
        for key, kind, row in specs:
            options = ['change', 'reset'] if row['required'] else ['change', 'clear', 'reset']
            for state in options:
                cases.append(dict(role=role, state=state, kind=kind, control_id=key))
    return cases


def _filters(policy, case):
    if case['role'] in ROLES[2:]:
        return {}
    active = case['control_id']
    controls = dict(policy['controls'])
    for row in policy['interactions']:
        if row['kind'] == case['kind'] and row['control_id'] == active:
            controls[active] = row['selection']
    result = {}
    for key, row in controls.items():
        values = row['default']
        if active == key and case['state'] in ('change', 'clear'):
            values = [] if case['state'] == 'clear' else row['change']
        result[key] = dict(values_sha256=digest(values), affected=row['affected'])
    return result


def _access(current, asset, policy):
    _, _, semantic, target, _ = current['inputs']
    rows = [r for r in semantic['datasets'] if r['asset_id'] == asset['asset_id']]
    need(rows and all(r['access']['mode'] == policy['permission_mode'] for r in rows)
         and policy['permission_mode'] in ('viewer', 'publisher')
         and (policy['permission_mode'] != 'publisher' or pin(policy.get('publisher_design_sha256'))),
         'access_required')
    source = {r['dataset_id']: r['access'] for r in rows}
    mappings = {r['source_id'] for r in current['report']['mappings']
                if r['asset_id'] == asset['asset_id'] and r['kind'] == 'access'}
    rules = [r for r in target['access'] if r['source_id'] in mappings]
    need(len(source) == len(rules) == len(mappings) and policy['source_access_sha256'] == digest(source)
         and policy['target_access_sha256'] == digest(rules) and pin(policy['grants_sha256'])
         and pin(policy['interaction_review_sha256']) and pin(policy['snapshot_sha256']), 'access_required')
    subjects = {role: rules[0]['checks'][role]['subject'] for role in ROLES}
    need(len(set(subjects.values())) == len(ROLES) and all(map(text, subjects.values()))
         and all(r['checks'][role]['subject'] == subjects[role] for role in ROLES for r in rules),
         'access_required')
    return subjects


def prepare(current, asset, policy):
    """Preflight the complete comparison and query cost before starting an observation."""
    digest(policy)
    subjects = _access(current, asset, policy)
    for side in ('source', 'omni'):
        identities = policy['identities'][side]
        need(type(identities) is dict and set(identities) == set(ROLES)
             and all(map(pin, identities.values())), 'access_required')
    cases = states(asset, policy['controls'], policy['interactions'])
    ids = {p['id'] for p in asset['placements'] if p['control'] is None and p['kind'] != 'text'}
    channels = policy['exports']
    need(type(channels) is list and len(set(channels)) == len(channels) and set(channels) <= set(CHANNELS)
         and pin(policy['delivery_decision_sha256']), 'delivery_required')
    need(set(policy['expectations']) == set(map(digest, cases)))
    defaults = {}
    for case in cases:
        role = case['role']
        expected = policy['expectations'][digest(case)]
        need(type(expected) is dict and expected.keys() == ids)
        for pid, row in expected.items():
            results.check_policy(row, role)
            need(row['subject'] == subjects[role], 'access_required')
            if case['state'] == 'default':
                keys = Counter(map(digest, row['expected_keys']))
                if role == 'allowed':
                    defaults[pid] = keys
                if role == 'restricted':
                    need(keys and keys <= defaults[pid] and (keys < defaults[pid] or row['masks']),
                         'access_required')
                need(not row.get('allow_empty'), 'access_required')
    # Reserve every saved query on both sides, including data-backed controls.
    cost = sum(len(p['queries']) for p in asset['placements'])
    need(type(policy['query_budget']) is int and 0 < cost * len(cases) * 2 <= policy['query_budget'] <= 2048
         and type(policy['seconds']) is int and 0 < policy['seconds'] <= 1800, 'budget_reached')
    return cases, cost, subjects


def compare(asset, policy, case, pair, excluded, baseline, export_binding):
    role, state = case['role'], case['state']
    expected = policy['expectations'][digest(case)]
    controls = _filters(policy, case)
    issues, plots = set(), [{}, {}]
    for side in pair:
        need(type(side['results']) is dict and side['results'].keys() == expected.keys())
    for key, rule in expected.items():
        left, right = (side['results'][key] for side in pair)
        issues.update(results.compare(left, right, role, rule))
        # Approved numeric tolerances apply across systems. Each system must
        # still plot its own rows and return to its own exact default state.
        for side, observed in enumerate((left, right)):
            rows = observed['rows']
            plots[side][key] = dict(has_rows=bool(rows), plotted_sha256=digest(rows) if rows else None)
            signature = digest([observed[k] for k in ('rows', 'subtotals', 'totals')])
            if state == 'default':
                baseline[side, role, key] = signature
            elif state == 'reset' or key not in controls[case['control_id']]['affected']:
                if signature != baseline[side, role, key]:
                    issues.add('control_difference')
    if issues:
        return sorted(issues)
    required = dict(rows=plots[0], controls=controls, excluded=excluded, exports=[])
    if export_binding:
        required.update(exports=policy['exports'], export_binding_sha256=export_binding)
    return visual.compare(pair[0]['visual'], pair[1]['visual'], asset, case, required, target_rows=plots[1])
