"""Plan a Looker workbook model wave from OAA's private audit. No transport or write authority."""
from collections import Counter, defaultdict
from copy import deepcopy
import argparse
import json
from pathlib import Path
import sys

if __name__ == '__main__' and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import looker_promotion
import omni_migration_wave as wave
from omni_identity import native_identity
from omni_wave_receipt import digest, hashed, ident, need

PINS = ('source', 'source_revision', 'capture_sha256', 'target', 'document_sha256',
        'workbook_model_id', 'workbook_revision', 'workbook_sha256', 'baseline_sha256', 'access_sha256')
VERSION = 'looker-workbook-pilot.v1'
PILOT_BYTES = 8 * 1024 * 1024


def _check(audit, main):
    need(audit.get('schema_version') == VERSION and audit.get('mode') == 'migration'
         and audit.get('platform') == 'looker' and audit.get('surface') == 'dashboard'
         and audit.get('pilot_only') is True and audit.get('authorization_granted') is False
         and audit['audit_sha256'] == digest({k: v for k, v in audit.items() if k != 'audit_sha256'}),
         'looker_dashboard_audit_required')
    target = audit['target']
    wave.snapshot(main, target, None)
    need(audit['baseline_sha256'] == digest(main) and audit['shared_revision'] == main['revision'],
         'stale_governance_baseline')
    need(type(audit['documents']) is list and type(audit['gaps']) is list
         and type(audit.get('questions', [])) is list and type(audit['expected_documents']) is int
         and 0 <= len(audit['documents']) <= audit['expected_documents'], 'inventory_counts')
    seen, sources, ids = set(), set(), set()
    for doc in audit['documents']:
        conflict = doc.get('audience_conflict', False)
        need(type(conflict) is bool and (not conflict or doc['audience'] == 'viewer'),
             'audience_conflict_requires_viewer')
        source, dest = doc['source'], doc['target']
        need(source['platform'] == 'looker' and set(source) in (
             {'platform', 'origin', 'look_id'}, {'platform', 'origin', 'dashboard_id'})
             and dest['origin'] == target['instance_url'] and ident(dest['document_id'])
             and dest['document_id'] not in seen and digest(source) not in sources
             and doc['baseline_sha256'] == audit['baseline_sha256']
             and doc['scope_sha256'] == digest({k: doc[k] for k in PINS})
             and all(hashed(doc[k]) for k in PINS if k.endswith('_sha256')), 'asset_scope_changed')
        sources.add(digest(source))
        seen.add(dest['document_id'])
        for e in doc['edits']:
            need(e['id'] == digest([doc['scope_sha256'], e['path'], e.get('kind'), e.get('field'), e.get('key')])
                 and e['id'] not in ids, 'duplicate_or_changed_dependency')
            ids.add(e['id'])
    need((audit['status'] == 'complete' and not audit['gaps'] and len(seen) == audit['expected_documents'])
         or (audit['status'] == 'incomplete' and audit['gaps']), 'incomplete_audit')


def _helper(edit, check, main):
    """An authored helper can only become a new hidden file. Never replace an existing definition."""
    path = wave.model_path(edit['path'])
    definition = deepcopy(edit['definition'])
    query = definition.get('query')
    identity = native_identity(path)
    if (not identity or identity[0] != 'query_view'
            or path in main['resolved'] or not query or not check or check['status'] not in ('proposed', 'verified')
            or set(definition) - {'query', 'label', 'description', 'hidden', 'dimensions', 'measures', 'filters'}
            or set(query) - {'base_view', 'fields', 'topic', 'filters', 'sorts', 'limit'}
            or not ident(query.get('base_view')) or not query.get('fields')
            or edit['depends_on']
            or check['query_sha256'] != digest(query) or not hashed(check.get('evidence_sha256'))):
        return None
    target = check['query']
    total = check.get('population')
    if type(total) is not int or total < 0:
        return None
    minimum = max(100000, total + (total + 9) // 10)
    if (check['minimum_limit'] != minimum
            or type(target.get('limit')) is not int or target['limit'] < minimum
            or target['limit'] < (query.get('limit') or 0)
            or target != dict(query, limit=target['limit'])):
        return None
    definition.update(query=target, hidden=True)
    for kind in ('dimensions', 'measures', 'filters'):
        for field in definition.get(kind, {}).values():
            if not isinstance(field, dict) or 'required_access_grants' in field:
                return None
            field['hidden'] = True
    return json.dumps(definition, sort_keys=True, ensure_ascii=True, allow_nan=False, indent=2) + '\n'


def _document(doc, requests, helpers):
    key = doc['target']['document_id']
    tasks, holds = [], []
    if doc.get('audience_conflict'):
        holds.append('reconcile_audience')
    elif doc['audience'] not in ('viewer', 'querier'):
        holds.append('confirm_audience')
    if doc['drafts']:
        holds.append('resolve_drafts')
    if 'access_inspection' in doc:
        observed = doc['access_inspection']
        expected = {'TOPIC_CHANGES', 'FORBIDDEN_OPERATOR', 'UNPARSEABLE_CAST', 'OTHER'}
        need(isinstance(observed, dict) and observed.get('scope_sha256') == doc['scope_sha256']
             and observed.get('status') in ('clean', 'warnings', 'unavailable')
             and type(observed.get('counts')) is dict and observed['counts'].keys() == expected
             and all(type(n) is int and n >= 0 for n in observed['counts'].values()), 'access_inspection_scope')
        total = sum(observed['counts'].values())
        pin = observed.get('warnings_sha256')
        if observed['status'] == 'clean':
            need(total == 0 and pin == digest([]), 'unproven_clean_access')
        elif observed['status'] == 'warnings':
            need(total > 0 and hashed(pin) and pin != digest([]), 'missing_warning_evidence')
            holds.append('review_workbook_warnings')
        else:
            need(total == 0 and pin is None, 'conflicting_access_inspection')
            holds.append('verify_workbook_access')
    for kind in ('tiles', 'helpers'):
        for name, check in doc[kind].items():
            need(check['scope_sha256'] == doc['scope_sha256'], 'wrong_observation_scope')
            if (check['status'] != 'verified' or check.get('query_sha256') != digest(check['query'])
                    or not hashed(check.get('evidence_sha256'))):
                holds.append('recheck_' + kind + ':' + name)
    for e in doc['edits']:
        task = {k: e[k] for k in ('id', 'reason', 'destination', 'path', 'tiles', 'controls', 'depends_on')}
        task.update(original=e.get('field'), display=e.get('display', {}))
        tasks.append(task)
        if e['destination'] == 'workbook' and e['tier'] == 'local' and doc['audience'] == 'querier':
            continue
        if (e['destination'] == 'workbook_exception' and e['tier'] == 'should_promote'
                and doc['audience'] == 'querier' and e.get('decision')):
            # The binding verifier must authenticate the decision again at review time.
            task['decision'] = e['decision']
            continue
        if e['reason'] == 'tile_format':
            if not task['tiles'] and not task['controls']:
                holds.append('review_display_destination:' + e['id'])
        elif e['reason'] == 'helper_query':
            helpers[e['path']].append((doc['access_sha256'], e, doc['helpers'].get(e['path'])))
        elif (e['tier'] == 'unresolved' or e['reason'] in ('access_policy', 'join_or_query')
              or not e.get('field') or e['depends_on']):
            holds.append('review_model_dependency:' + e['id'])
        elif e['context'].get('access_sha256') != doc['access_sha256']:
            holds.append('verify_field_scope:' + e['id'])
        else:
            request = {k: e[k] for k in ('id', 'view', 'name', 'kind', 'definition', 'context')}
            requests.append(dict(request, asset=digest(doc['source'])))
        if not e['tiles'] and not e['controls'] and e.get('field'):
            holds.append('review_consumers:' + e['id'])
        if set(e['tiles']) & doc['ownership_review']['protected'].keys():
            holds.append('analyst_review:' + e['id'])
    return {'scope_sha256': doc['scope_sha256'], 'source': doc['source'], 'target': doc['target'],
            'binding_sha256': digest([doc['tiles'], doc['controls_sha256'], doc['access_sha256']]),
            'steps': tasks, 'holds': holds, 'topics': doc['topics']}


def plan_generator_fields(main, package, *, verify, yaml_parser=None):
    """Review an external generator's proposed fields *before* workbook authoring.

    The trusted operator authenticates producer, owner, revision and the complete
    evidence chain outside this process. This is a private proposal, never an
    authorization to create a branch, publish a workbook or mutate main.
    """
    package = deepcopy(package)
    target = {k:main[k] for k in ('instance_url','model_id')}
    need(type(package) is dict and package.keys() == {
         'schema_version','mode','platform','surface','target','baseline_sha256','producer','fields'}
         and package['schema_version'] == 'looker-generator-fields.v1'
         and (package['mode'],package['platform'],package['surface']) == ('migration','looker','dashboard')
         and package['target'] == target and package['baseline_sha256'] == digest(main)
         and type(package['fields']) is list and 0 < len(package['fields']) <= wave.MAX_CASES,
         'generator_scope')
    producer = package['producer']
    need(type(producer) is dict and producer.keys() == {'owner','version','generator_id','evidence_sha256'}
         and all(isinstance(v,str) and v.strip() for v in producer.values())
         and hashed(producer['evidence_sha256']), 'generator_provenance')
    requests, lineage = [], {}
    for item in package['fields']:
        need(type(item) is dict and item.keys() == {'source','source_revision','field_id','id',
             'view','name','kind','definition','context','consumers','visibility','evidence_sha256'},
             'generator_field_shape')
        source = item['source']
        need(type(source) is dict and source.keys() in (
             {'platform','origin','dashboard_id'}, {'platform','origin','look_id'})
             and source['platform']=='looker' and all(isinstance(v,str) and v.strip() for v in source.values())
             and ident(item['id']) and item['id'] not in lineage and hashed(item['evidence_sha256'])
             and all(isinstance(item[k],str) and item[k].strip() for k in ('field_id','source_revision'))
             and type(item['consumers']) is list and item['consumers'] and all(ident(v) for v in item['consumers'])
             and len(set(item['consumers'])) == len(item['consumers']) and item['visibility']=='hidden',
             'generator_lineage')
        lineage[item['id']] = {k:item[k] for k in ('source','source_revision','field_id','consumers','evidence_sha256')}
        requests.append(dict(asset=digest(source), **{k:item[k] for k in
                             ('id','view','name','kind','definition','context')}))
    pin = digest(package)
    need(callable(verify) and verify(deepcopy(producer),pin) is True, 'generator_authentication')
    model = looker_promotion.plan_fields(main, requests, yaml_parser=yaml_parser)
    return dict(schema_version='looker-generator-review.v1', package_sha256=pin, model=model,
                producer=producer, lineage=lineage, authorization_granted=False,
                next_step='resolve_dependencies' if model['blocked'] else
                    'approved_branch_wave' if model['changes'] else 'verify_existing_model',
                recapture_required=True, workbook_changes={})


def plan(audit, main, *, yaml_parser=None):
    """Produce a non-executable per-asset dependency plan. Gaps stay explicit even in a partial pilot."""
    _check(audit, main)
    requests, helpers = [], defaultdict(list)
    assets = {d['target']['document_id']: _document(d, requests, helpers) for d in audit['documents']}
    model = looker_promotion.plan_fields(main, requests, yaml_parser=yaml_parser)
    names = Counter(identity[1].casefold() for path in set(main['resolved']) | helpers.keys()
                    if (identity := native_identity(path)) and identity[0] in ('view', 'query_view'))
    for path, group in helpers.items():
        candidates = {_helper(e, check, main) for _, e, check in group}
        # Require a separate modeling decision for any existing, conflicting or unverified helper.
        if (len(candidates) != 1 or None in candidates or path in model['changes']
                or len({access for access, _, _ in group}) != 1
                or names[native_identity(path)[1].casefold()] != 1):
            for _, e, _ in group:
                model['blocked'][e['id']] = 'review_helper_definition'
            continue
        text = candidates.pop()
        model['changes'][path] = model['resolved_changes'][path] = text
        model['new_files'].append(path)
        for _, e, _ in group:
            model['mappings'][e['id']] = {'action': 'promote_helper', 'path': path}
    for asset in assets.values():
        for step in asset['steps']:
            key = step['id']
            if key in model['blocked']:
                asset['holds'].append(model['blocked'][key] + ':' + key)
            if key in model['mappings']:
                step['mapping'] = model['mappings'][key]
        asset['requires_wave'] = any(s.get('mapping', {}).get('action', 'reuse') != 'reuse'
                                     for s in asset['steps'])
        waiting = any(s['destination'] not in ('workbook', 'workbook_exception', 'tile_format')
                      and 'mapping' not in s for s in asset['steps'])
        asset['sequence'] = ['resolve_dependencies'] if waiting else []
        asset['sequence'] += (['branch_candidate', 'validate_and_compare', 'approved_merge', 'verify_main']
                              if asset['requires_wave'] else ['verify_existing_model'])
        asset['sequence'] += ['verify_bindings', 'dashboard_review']
        asset['dependencies_sha256'] = digest(asset)
    result = {'schema_version': 'looker-promotion-review.v1', 'audit_sha256': audit['audit_sha256'],
              'project_id': audit['project_id'], 'target': audit['target'], 'assets': assets,
              'model': model, 'gaps': audit['gaps'], 'pilot_only': True, 'authorization_granted': False,
              'production_ready': False}
    return deepcopy(dict(result, review_sha256=digest(result)))


def prepare_branch(audit, main, branch_id, wave_id, portfolio, *, yaml_parser=None):
    """Validate the exact new-branch input with the existing wave engine. No direct-main route."""
    review = plan(audit, main, yaml_parser=yaml_parser)
    model = review['model']
    need(not review['gaps'] and model['changes'] and not model['blocked'], 'incomplete_or_empty_model_wave')
    need(not audit.get('questions') and not any(
        hold in ('confirm_audience', 'reconcile_audience') or hold.startswith('verify_field_scope:')
        for asset in review['assets'].values() for hold in asset['holds']), 'audience_or_scope_unresolved')
    need(all('resolve_dependencies' not in a['sequence'] for a in review['assets'].values()
             if a['requires_wave']), 'missing_model_dependency')
    # New OAA registrations carry source dashboard IDs. Existing v1 requests
    # retain the old document IDs and byte-for-byte evidence bindings.
    portfolio = dict(portfolio)
    extension = {}
    if 'looker_regression' in portfolio:
        extension['looker_regression'] = portfolio.pop('looker_regression')
        wave.checked_looker_scope(extension['looker_regression'], portfolio)
        dependencies = {a['source'].get('dashboard_id') for a in review['assets'].values() if a['requires_wave']}
    else:
        dependencies = {k for k, a in review['assets'].items() if a['requires_wave']}
    need(dependencies <= set(portfolio['dashboard_ids']), 'missing_dashboard_dependencies')
    request = {'schema_version': 1, 'kind': 'omni_migration_wave', 'action': 'build', 'wave_id': wave_id,
               'target': dict(review['target'], branch_id=branch_id), 'portfolio': portfolio, 'baseline': main, **extension,
               **{k: model[k] for k in ('changes', 'resolved_changes', 'new_files')}}
    return {'review_sha256': review['review_sha256'], 'proposal': deepcopy(request),
            'assessment': wave.prepare(request, yaml_parser), 'authorization_granted': False}

def assess_dependencies(audit, baseline, current, *, verify, build=None, merge_receipt=None, yaml_parser=None):
    """Check model prerequisites only. The trusted caller independently attests current bindings and reads."""
    review = plan(audit, baseline, yaml_parser=yaml_parser)
    wave.snapshot(current, review['target'], None)
    now = digest(current)
    execution = None
    if build is not None or merge_receipt is not None:
        need(build and merge_receipt and build['action'] == 'build', 'branch_and_merge_required')
        registration = dict(build['portfolio'])
        if 'looker_regression' in build:
            registration['looker_regression'] = build['looker_regression']
        expected = prepare_branch(audit, baseline, build['target']['branch_id'], build['wave_id'],
                                  registration, yaml_parser=yaml_parser)
        need(digest(build) == digest(expected['proposal']), 'changed_branch_plan')
        merge = dict(build, action='merge')
        bound = wave.verify_receipt(merge_receipt, merge)
        need(bound['execution_mode'] == 'qualified_host' and bound['observed_status'] == 'merged_verified'
             and merge_receipt['readback']['snapshot_sha256'] == now
             and wave.diff_readback(merge, current, yaml_parser)['qualified'], 'unverified_or_stale_main')
        execution = bound['receipt_sha256']
    outcomes = {}
    for key, asset in review['assets'].items():
        holds = list(asset['holds'])
        if review['gaps']:
            holds.append('unreconciled_inventory')
        if asset['requires_wave'] and execution is None:
            holds.append('model_wave_first')
        if execution is None and now != digest(baseline):
            holds.append('main_changed')
        binding = {'review_sha256': review['review_sha256'], 'document_id': key,
                   'dependencies_sha256': asset['dependencies_sha256'], 'main_sha256': now,
                   'main_revision': current['revision'], 'merge_receipt_sha256': execution}
        if not holds and (not callable(verify) or verify(dict(binding)) is not True):
            holds.append('authenticated_binding_readback_required')
        outcomes[key] = dict(binding, holds=holds, model_prerequisites_met=not holds)
    return {'assets': outcomes, 'pilot_only': True, 'production_ready': False, 'authorization_granted': False}


class _PilotError(ValueError):
    """Only fixed, non-sensitive CLI guidance is shown verbatim."""


def _pilot_path(path, flag):
    from deployment_authority import canonical_path
    # The native helper makes ordinary relative paths absolute and checks every
    # component. Calling resolve() first could hide traversal or a reparse point.
    try:
        if '..' in path.parts:
            raise ValueError
        safe = canonical_path(path, exists=False)
    except (OSError, RuntimeError, ValueError):
        raise _PilotError(f'{flag} requires a local path without parent traversal, links or junctions. '
                          'Use the full absolute path to the private file.') from None
    if flag == '--output':
        if safe.exists():
            raise _PilotError('--output already exists. Choose a new private review filename.')
        if not safe.parent.is_dir():
            raise _PilotError('--output requires an existing private parent directory.')
    elif not safe.is_file():
        raise _PilotError(f'{flag} requires an existing private file. Check its absolute path.')
    return safe


def _too_large(flag):
    return _PilotError(f'{flag} exceeds the 8 MiB per-file limit. Prepare a smaller complete '
                       'dependency group with a fresh audit and matching baseline. Do not truncate evidence.')


def _read_input(path, flag):
    from omni_native import _read
    safe = _pilot_path(path, flag)
    if safe.stat().st_size > PILOT_BYTES:
        raise _too_large(flag)
    # Keep the native bounded, no-follow reader, including its drift checks.
    raw = _read(safe)
    if len(raw) > PILOT_BYTES:
        raise _too_large(flag)
    return wave.strict_json(raw.decode('utf-8-sig'))


def _write_review(path, review):
    from omni_native import _json_bytes, _private_file
    safe = _pilot_path(path, '--output')
    try:
        # Both native writers append a byte after compact ASCII serialization.
        if len(_json_bytes(review)) + 1 > PILOT_BYTES:
            raise _too_large('--output')
    except ValueError as exc:
        if str(exc) == 'input.byte_limit':
            raise _too_large('--output') from None
        raise
    _private_file(safe, review, replace=False)


def _summary(audit, review):
    gaps = review['gaps']
    return {'status': audit['status'], 'expected_documents': audit['expected_documents'],
            'inspected_documents': len(review['assets']),
            'holds': len(gaps) + sum(len(asset['holds']) for asset in review['assets'].values()),
            'gaps': len(gaps),
            'coverage_gaps': [{k: g[k] for k in ('reason', 'document_id', 'folder_id', 'documents', 'detail', 'error_type')
                               if k in g} for g in gaps],
            'questions': [{k: q[k] for k in ('group', 'documents', 'question') if k in q}
                          for q in audit.get('questions', [])],
            'pilot_only': True, 'authorization_granted': False, 'production_ready': False,
            'changed_files': len(review['model']['changes']),
            'assets': {k: {'sequence': a['sequence'], 'holds': a['holds']}
                       for k, a in review['assets'].items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--audit', type=Path, required=True)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--output', type=Path, help='Optional new private plan file')
    args = parser.parse_args()
    try:
        audit = _read_input(args.audit, '--audit')
        result = plan(audit, _read_input(args.baseline, '--baseline'))
        summary = _summary(audit, result)
        if args.output:
            _write_review(args.output, result)
        print(json.dumps(summary))
    except _PilotError as exc:
        parser.error(str(exc))
    except (OSError, RuntimeError, ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:
        parser.error('Invalid or unavailable Looker pilot input (' + type(exc).__name__ + ')')


if __name__ == '__main__':
    main()
