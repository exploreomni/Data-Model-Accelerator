"""Review one full-dashboard observation pair against a pinned AI/BI case.

The host authenticates independent observations, normalized plotted values from
the row comparison and any OAA delivery verification. Only private evidence
digests cross this boundary. No renderer, document mutation or file retrieval.
"""
import importlib.util
from pathlib import Path


_spec = importlib.util.spec_from_file_location('databricks_aibi_migration',
                                              Path(__file__).with_name('databricks_aibi_migration.py'))
flow = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(flow)
_pin, _text, _need = flow._pin, flow._text, flow._need
_FEATURES = ('layout', 'labels', 'legend', 'formatting', 'interactions')
_CHANNELS = ('png', 'pdf', 'scheduled_png', 'scheduled_pdf')
_NEGATIVE = ('denied', 'missing_attribute')


def _keys(row, expected):
    _need(type(row) is dict and row.keys() == set(expected), 'visual_evidence_required')


def _ids(values, limit=1024):
    _need(type(values) is list and len(values) <= limit and all(map(_text, values))
          and len(set(values)) == len(values), 'invalid_visual_scope')
    return set(values)


def _index(rows, maximum):
    _need(type(rows) is list and 0 < len(rows) <= maximum
          and all(type(r) is dict and _text(r.get('id')) for r in rows), 'visual_inventory_required')
    index = {r['id']: r for r in rows}
    _need(len(index) == len(rows), 'duplicate_visual_id')
    return index


def _plots(rows, data):
    _keys(rows, data)
    for row in rows.values():
        _keys(row, {'has_rows', 'plotted_sha256'})
        _need(type(row['has_rows']) is bool and (_pin(row['plotted_sha256']) if row['has_rows']
              else row['plotted_sha256'] is None), 'known_plot_required')


def _scope(asset, case, required):
    pages = _index(asset.get('pages'), 128)
    placements = _index(asset.get('placements'), 1024)
    grouped = {page: set() for page in pages}
    controls, notes, data = set(), set(), set()
    for pid, item in placements.items():
        page = item['page_id']
        _need(page in pages, 'unknown_visual_page')
        grouped[page].add(pid)
        if item['control'] is not None:
            controls.add(pid)
        elif item['kind'] == 'text' and not item['dataset_ids'] and not item['queries']:
            notes.add(pid)
        else:
            _need(item['kind'] in ('table', 'bar', 'line', 'counter'), 'visual_behavior_required')
            data.add(pid)
    _need(data and len(controls) <= 64 and all(grouped[k] == _ids(p['placement_ids']) for k, p in pages.items()),
          'incomplete_visual_inventory')
    excluded = _ids(required['excluded'])
    _need(excluded <= notes, 'invalid_visual_exclusion')
    _plots(required['rows'], data)
    active = case['control_id']
    if case['kind'] in ('cross_filter', 'drill'):
        _need(active in data, 'interaction_source_required')
        controls.add(active)
    elif case['kind'] in ('field', 'parameter'):
        _need(active in controls and {b['type'] for b in placements[active]['control']['bindings']}
              == {case['kind'] + 's'}, 'control_kind_required')
    else:
        _need(case['kind'] == 'none' and active is None, 'control_kind_required')
    expected = required['controls']
    _keys(expected, set() if case['role'] in _NEGATIVE else controls)
    applied = {pid: {} for pid in placements}
    for cid, selected in expected.items():
        _keys(selected, {'values_sha256', 'affected'})
        affected = _ids(selected['affected'])
        _need(affected and affected <= data and _pin(selected['values_sha256']), 'control_scope_required')
        origin = placements[cid]
        for pid in affected:
            tile = placements[pid]
            if origin['control'] is not None:
                scope = origin['control']['scope']
                _need(scope == 'global' or (scope == 'page' and origin['page_id'] == tile['page_id']),
                      'control_outside_page')
                ignored = tile['definition']['widget']['spec'].get('ignoredFilters', [])
                _need(type(ignored) is list and all(map(_text, ignored))
                      and not {cid, origin['widget_id']}.intersection(ignored), 'ignored_control')
            applied[pid][cid] = selected['values_sha256']
    return pages, placements, excluded, applied


def _observe(view, pages, placements, required, excluded, applied, issues):
    _keys(view, {'pages', 'controls', 'placements', 'exports'})
    _keys(view['pages'], pages)
    for page in view['pages'].values():
        _keys(page, {'navigation', 'layout'})
        _need(all(map(_pin, page.values())), 'page_evidence_required')
    _keys(view['controls'], required['controls'])
    for cid, observed in view['controls'].items():
        _keys(observed, {'values_sha256', 'affected'})
        _need(_pin(observed['values_sha256']), 'control_value_required')
        expected = required['controls'][cid]
        if (_ids(observed['affected']) != set(expected['affected'])
                or observed['values_sha256'] != expected['values_sha256']):
            issues.add('control_difference')
    _keys(view['placements'], placements.keys() - excluded)
    for pid, observed in view['placements'].items():
        _keys(observed, {*_FEATURES, 'page_id', 'state', 'clipped', 'blank', 'readable', 'plotted_sha256', 'applied'})
        _need(all(_pin(observed[k]) for k in _FEATURES) and _text(observed['page_id'])
              and _text(observed['state']) and (_pin(observed['plotted_sha256']) or
                   (observed['state'] != 'data' and observed['plotted_sha256'] is None))
              and type(observed['applied']) is dict and all(map(_pin, observed['applied'].values()))
              and all(type(observed[k]) is bool for k in ('clipped', 'blank', 'readable')),
              'placement_evidence_required')
        if observed['applied'] != applied[pid]:
            issues.add('control_difference')
        original = placements[pid]
        if original['page_id'] != observed['page_id']:
            issues.add('layout_difference')
        row = required['rows'].get(pid)
        if row:
            state = 'data' if row['has_rows'] else 'empty'
        else:
            state = 'control' if original['control'] else 'text'
        if observed['state'] != state:
            issues.add('render_difference')
        if observed['blank'] or observed['clipped'] or not observed['readable']:
            issues.add('visibility_difference')
        if observed['plotted_sha256'] != (row['plotted_sha256'] if row else None):
            issues.add('plot_difference')


def _delivery(target, pages, required, issues):
    channels = required['exports']
    if not channels:
        if target != {}:
            issues.add('unexpected_export')
        return
    _keys(target, {'binding_sha256', 'report'})
    report = target['report']
    _keys(report, {'channels', 'checked', 'findings', 'acceptance_authority'})
    _need(_pin(required['export_binding_sha256']) and _pin(target['binding_sha256'])
          and report['acceptance_authority'] is False and type(report['checked']) is int
          and type(report['findings']) is list, 'delivery_evidence_required')
    if target['binding_sha256'] != required['export_binding_sha256'] or report['channels'] != channels:
        issues.add('export_scope_difference')
    if report['findings']:
        _need(any(type(item) is dict and item.get('kind') == 'dashboard_export_held'
                  for item in report['findings']), 'delivery_evidence_required')
        issues.add('export_difference')
    else:
        _need(report['checked'] == len(channels) * len(pages), 'delivery_evidence_required')


def compare(source, target, asset, case, requirements, *, target_rows=None):
    """Return stable issue codes for differences. Missing proof always holds the case."""
    for record in (source, target, asset, case, requirements):
        _need(type(record) is dict, 'visual_evidence_required')
        flow._bytes(record)
    _need(case.get('role') in ('allowed', 'restricted', *_NEGATIVE)
          and case.get('state') in ('default', 'change', 'clear', 'reset')
          and (case.get('kind') == 'none') == (case['state'] == 'default'), 'visual_case_required')
    channels = _ids(requirements.get('exports'), len(_CHANNELS))
    _need(channels <= set(_CHANNELS), 'invalid_export_channels')
    _keys(requirements, {'controls', 'rows', 'excluded', 'exports'} | ({'export_binding_sha256'} if channels else set()))
    try:
        pages, placements, excluded, applied = _scope(asset, case, requirements)
    except (TypeError, KeyError, AttributeError):
        raise ValueError('databricks_aibi.visual_scope_required') from None
    target_requirements = requirements
    if target_rows is not None:
        flow._bytes(target_rows)
        _plots(target_rows, requirements['rows'])
        _need(all(row['has_rows'] == requirements['rows'][pid]['has_rows']
                  for pid, row in target_rows.items()), 'known_plot_required')
        target_requirements = dict(requirements, rows=target_rows)
    if case['role'] in _NEGATIVE:
        _need(source and target, 'denial_evidence_required')
        if (channels or any(row['has_rows'] for row in requirements['rows'].values())
                or source != dict(state='denied', exports={}) or target != source):
            return ['access_difference']
        return []
    issues = set()
    _observe(source, pages, placements, requirements, set(), applied, issues)
    _observe(target, pages, placements, target_requirements, excluded, applied, issues)
    for page in pages:
        for key in ('layout', 'navigation'):
            if source['pages'][page][key] != target['pages'][page][key]:
                issues.add(key + '_difference')
    for pid, right in target['placements'].items():
        for key in _FEATURES:
            if source['placements'][pid][key] != right[key]:
                issues.add(key + '_difference')
    if source['exports'] != {}:
        issues.add('unexpected_export')
    _delivery(target['exports'], pages, requirements, issues)
    return sorted(issues)
