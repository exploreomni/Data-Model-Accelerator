"""Scope regression checks against every Topic in the effective before/after models."""
from omni_contract import canonical_hash
from omni_inventory import inspect_model
from omni_lifecycle import _impact


def _definition_map(inventory, kind):
    return {o['id']: o for o in inventory['objects'] if o['kind'] == kind}


def _primary_keys(definition):
    if not isinstance(definition, dict):
        return {}
    dimensions = definition.get('dimensions') or {}
    if not isinstance(dimensions, dict):
        return {}
    return {name: field for name, field in dimensions.items()
            if isinstance(field, dict) and field.get('primary_key')}


def _join_paths(topic):
    paths = {}
    if not isinstance(topic, dict):
        return paths
    stack = [(topic.get('joins', {}), ())]
    while stack:
        joins, prefix = stack.pop()
        if isinstance(joins, dict):
            for name, children in joins.items():
                path = (*prefix, name)
                paths.setdefault(name, set()).add(path)
                stack.append((children, path))
    return paths


def assess_impact(before_files, after_files, view_names, default_schema=None):
    def inventory(files):
        if not files:
            return {'objects': [], 'fields': [], 'dependencies': [], 'findings': []}
        context = {'view_names': {p: v for p, v in view_names.items() if p in files}}
        if default_schema is not None:
            context['default_schema'] = default_schema
        return inspect_model(files, context)

    before, after = inventory(before_files), inventory(after_files)
    changed, affected, old, new = _impact(before, after)
    raw_changed = before_files != after_files
    old_topics, new_topics = _definition_map(before, 'topic'), _definition_map(after, 'topic')
    pk_changed = any(_primary_keys(old.get(key, {}).get('definition')) !=
                     _primary_keys(new.get(key, {}).get('definition')) for key in changed)
    global_change = any((new.get(key) or old[key]).get('kind') in ('model', 'relationships') for key in changed)
    incomplete = any(inv['findings'] for inv in (before, after))
    findings = []
    for key, disposition in changed.items():
        if _primary_keys(old.get(key, {}).get('definition')) != _primary_keys(new.get(key, {}).get('definition')):
            findings.append({'code': 'primary_key_validation_pending', 'object': key, 'change': disposition})
    rows = []
    for key in sorted(set(old_topics) | set(new_topics)):
        row = new_topics.get(key) or old_topics[key]
        if key in changed:
            status = 'direct'
        elif key in affected or (raw_changed and (global_change or incomplete)):
            status = 'possible'
        else:
            status = 'no_detected_change'
        former = _join_paths(old_topics.get(key, {}).get('definition'))
        current = _join_paths(new_topics.get(key, {}).get('definition'))
        for name, paths in current.items():
            if len(paths) > 1 and paths != former.get(name, set()):
                findings.append({'code': 'multiple_join_paths_review_required', 'topic': row['name'], 'view': name})
        checks = []
        if status != 'no_detected_change':
            checks = ['branch_compilation', 'saved_content_references', 'join_paths_and_cardinality',
                      'fanout_and_population', 'aggregate_parity', 'restricted_viewer_access']
            if pk_changed:
                checks.append('primary_key_uniqueness_and_nulls')
        rows.append({'topic': row['name'], 'impact': status, 'required_checks': checks})
    return {'topics': rows, 'baseline_sha256': canonical_hash(before_files),
            'candidate_sha256': canonical_hash(after_files), 'incomplete_graph': incomplete, 'findings': findings,
            'native_verified': False, 'status': 'checks_pending' if any(r['required_checks'] for r in rows)
            else 'impact_unresolved' if incomplete and raw_changed else 'no_detected_topic_impact'}
