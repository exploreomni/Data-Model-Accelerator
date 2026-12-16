"""Propose additive Looker workbook field promotions from a pinned main capture.

The caller verifies source, audience, approvals, asset lineage and semantic proof
digests. This pure planner accepts no host, write action or target branch. Its
private output includes model source. Nothing here proves live access or parity.
"""
from collections import defaultdict
from copy import deepcopy
import json
import re
from urllib.parse import urlsplit

from omni_identity import native_identity, normalized_view_names
import omni_migration_wave as wave


_NAME = re.compile(r'[A-Za-z][A-Za-z0-9_]{0,254}\Z')
_REF = re.compile(r'(?:([A-Za-z][A-Za-z0-9_]*)\.)?([A-Za-z][A-Za-z0-9_]*)(?:\[[A-Za-z_]+\])?\Z')
_DISPLAY = {'label', 'format', 'view_label', 'group_label', 'display_order'}
_FACTS = {'data_type', 'grain', 'join_scope', 'join_sha256', 'dependencies_sha256', 'access_sha256'}
_KINDS = {
    'dimensions': {'sql', 'convert_tz', 'timeframes', 'week_start_day', 'order_by_field'},
    'measures': {'sql', 'aggregate_type', 'filters', 'percentile', 'custom_primary_key_sql'},
    'filters': {'type', 'default_filter', 'filter_single_select_only', 'suggestion_list'},
}


class _Hold(ValueError):
    """Only stable diagnostics, never raw definitions or parser messages."""


def _require(ok, reason):
    if not ok:
        raise _Hold(reason)


def _text(value):
    return type(value) is str and bool(value.strip())


def _name(value):
    return _text(value) and bool(_NAME.fullmatch(value))


def _facts(context):
    _require(type(context) is dict and _FACTS <= context.keys()
             and context['join_scope'] in ('shared', 'topic')
             and all(_text(context[k]) and context[k].strip().lower() not in ('unknown', 'unresolved')
                     for k in ('grain', 'data_type'))
             and all(wave.hashed(context[k]) for k in _FACTS if k.endswith('_sha256')),
             'semantic_evidence_missing')
    return {key: context[key] for key in sorted(_FACTS)}


def _logic(definition):
    # No SQL normalization, coercion, or removal of access, time or filter keys.
    return {k: v for k, v in definition.items() if k not in _DISPLAY and k != 'hidden'}


def _check_definition(kind, definition):
    _require(type(definition) is dict and definition
             and definition.keys() <= _KINDS[kind] | _DISPLAY | {'hidden', 'description', 'required_access_grants'},
             'field_review_required')
    _require(type(definition.get('hidden', False)) is bool
             and all(_text(definition[k]) for k in ('label', 'group_label', 'view_label') if k in definition),
             'field_metadata')
    grants = definition.get('required_access_grants', [])
    _require(type(grants) is list and all(_text(v) for v in grants), 'access_review_required')
    if kind == 'filters':
        choices = definition.get('suggestion_list', [])
        _require(definition.get('type') in ('boolean', 'number', 'string', 'timestamp')
                 and 'format' not in definition
                 and ('default_filter' not in definition or type(definition['default_filter']) is dict
                      and len(definition['default_filter']) == 1)
                 and type(definition.get('filter_single_select_only', False)) is bool
                 and type(choices) is list and all(
                     type(row) is dict and set(row) <= {'value', 'label'}
                     and (type(row.get('value')) in (bool, int, float) or _text(row.get('value')))
                     and ('label' not in row or _text(row['label'])) for row in choices),
                 'filter_review_required')
        return
    _require(_text(definition.get('sql')) or (
        'sql' not in definition and definition.get('aggregate_type') == 'count'), 'explicit_logic_required')
    if kind == 'measures':
        _require(definition.get('aggregate_type') in (
            None, 'count', 'count_distinct', 'sum', 'average', 'min', 'max', 'median', 'list',
            'percentile', 'sum_distinct_on', 'average_distinct_on', 'median_distinct_on', 'percentile_distinct_on'),
            'aggregate_review_required')
        _require(type(definition.get('filters', {})) is dict
                 and all(type(v) is dict and len(v) == 1 for v in definition.get('filters', {}).values()),
                 'filter_review_required')
        agg = definition.get('aggregate_type') or ''
        if 'percentile' in agg:
            _require(type(definition.get('percentile')) in (int, float) and 0 <= definition['percentile'] <= 100,
                     'percentile_review_required')
        if agg.endswith('_distinct_on'):
            _require(_text(definition.get('custom_primary_key_sql')), 'deduplication_key_required')


def _fields(view):
    result = {}
    for kind in _KINDS:
        group = view.get(kind, {})
        _require(type(group) is dict, 'field_inventory')
        for name, definition in group.items():
            _require(_name(name) and name not in result and type(definition) is dict, 'field_inventory')
            result[name] = (kind, definition)
    return result


def _relations(rows):
    _require(type(rows) is list, 'relationship_inventory')
    for edge in rows:
        _require(type(edge) is dict and _name(edge.get('join_from_view'))
                 and _name(edge.get('join_to_view')), 'relationship_inventory')
        left, right = edge['join_from_view'], edge['join_to_view']
        yield left, right, edge
        if edge.get('reversible') is True or edge.get('relationship_type') in (
                'one_to_one', 'many_to_many', 'one_to_many'):
            yield right, left, edge


def _check_edge(edge):
    _require(edge.get('relationship_type') in ('one_to_one', 'many_to_one', 'one_to_many', 'many_to_many')
             and edge.get('join_type') in ('left', 'inner', 'full_outer', 'always_left', 'always_inner')
             and type(edge.get('reversible', False)) is bool
             and _text(edge.get('on_sql')), 'join_cardinality_unresolved')


def _shared_path(edges, view, destination, paths):
    # Require a unique simple path. Stop before searching an unbounded graph.
    stack, found, budget = [(view, {view}, [])], None, 8192
    while stack:
        node, seen, path = stack.pop()
        for child, edge in edges.get(node, ()):
            budget -= 1
            _require(budget >= 0 and len(path) < 64, 'join_review_required')
            if child == destination:
                _require(found is None, 'join_ambiguous')
                found = path + [edge]
            elif child not in seen:
                stack.append((child, seen | {child}, path + [edge]))
    _require(found, 'shared_join_unresolved')
    for edge in found:
        _require(edge['join_from_view'] in paths and edge['join_to_view'] in paths, 'join_view_unresolved')
        _check_edge(edge)


def _topic_paths(topic, edges):
    base = topic.get('base_view')
    _require(_name(base), 'topic_base_view')
    paths = {base: False}
    relations = defaultdict(list)
    for left, right, edge, local in edges:
        relations[left, right].append((edge, local))
    stack = [(base, topic.get('joins', {}))]
    while stack:
        parent, tree = stack.pop()
        _require(type(tree) is dict, 'topic_join_tree')
        for child, nested in tree.items():
            _require(_name(child) and child not in paths, 'join_ambiguous')
            matches = relations[parent, child]
            _require(len(matches) == 1, 'join_ambiguous' if matches else 'topic_join_unresolved')
            edge, local = matches[0]
            _check_edge(edge)
            paths[child] = local or paths[parent]
            stack.append((child, {} if nested is None else nested))
    return paths


def _references(definition):
    for key in ('sql', 'custom_primary_key_sql'):
        sql = definition.get(key, '')
        _require(type(sql) is str and '{{' not in sql and '{%' not in sql, 'template_review_required')
        refs = re.findall(r'\$\{([^{}]+)\}', sql)
        _require(len(refs) == sql.count('${'), 'field_reference')
        for ref in refs:
            yield ref, False
    for ref in definition.get('filters', {}):
        yield ref, True
    if 'order_by_field' in definition:
        yield definition['order_by_field'], True


class _Model:
    def __init__(self, snapshot, parser):
        self.base = snapshot
        self.parser = parser
        self.parsed = {}
        self._bindings = {}
        self._scoped = {}
        self.topics = {}
        self.shared = []
        for path in snapshot['resolved']:
            identity = native_identity(path)
            if identity and identity[0] == 'topic':
                _require(identity[1] not in self.topics, 'topic_ambiguous')
                self.topics[identity[1]] = path
            if wave.relationships(path):
                self.shared.extend(_relations(self.read(path, mapping=False)))
        self.edges = defaultdict(list)
        for left, right, edge in self.shared:
            self.edges[left].append((right, edge))

    def read(self, path, layer='resolved', *, mapping=True):
        _require(_text(path) and path in self.base[layer], 'missing_model_file')
        if (layer, path) not in self.parsed:
            try:
                self.parsed[layer, path] = wave.parse_document(self.base[layer][path], self.parser)
            except Exception:
                raise _Hold('model_parse_required') from None
        value = self.parsed[layer, path]
        _require(not mapping or type(value) is dict, 'model_mapping_required')
        return value

    def bindings(self, names):
        key = wave.digest(names)
        if key in self._bindings:
            return self._bindings[key]
        names = normalized_view_names(self.base['resolved'], names)
        paths = {}
        for path in self.base['resolved']:
            # Namespace-qualified exports require the API's mapping. Never
            # assume that matching basenames mean the same view.
            if '/' in path and path not in names:
                continue
            identity = native_identity(path, names)
            if identity and identity[0] in ('view', 'query_view'):
                _require(identity[1] not in paths, 'view_ambiguous')
                paths[identity[1]] = path
        self._bindings[key] = paths
        return paths

    def scoped_names(self, view):
        if view in self._scoped:
            return self._scoped[view]
        names = set()
        for path in self.topics.values():
            for layer in ('resolved', 'authored'):
                if path in self.base[layer]:
                    names.update(_fields(self.read(path, layer).get('views', {}).get(view, {})))
        self._scoped[view] = names
        return names

    def verify(self, row):
        view, name, kind, definition = (row[k] for k in ('view', 'name', 'kind', 'definition'))
        _require(_name(view) and _name(name) and kind in _KINDS and _text(row['asset']), 'field_identity')
        _check_definition(kind, definition)
        context = row['context']
        facts = _facts(context)
        _require(kind != 'filters' or definition['type'] == facts['data_type'], 'filter_type_conflict')
        _require(all(context.get(k) is True for k in ('joins_verified', 'cardinality_verified', 'access_verified')),
                 'scope_unverified')
        view_path = context['view_path']
        topic_path = context.get('topic_path')
        scoped = facts['join_scope'] == 'topic'
        paths = self.bindings(context.get('view_names', {}))
        _require(paths.get(view) == view_path and view_path, 'view_binding')
        shared = _fields(self.read(view_path))
        topic, joins = {}, {}
        if topic_path is not None or scoped:
            _require(topic_path in self.topics.values(), 'topic_binding')
            topic = self.read(topic_path)
            edges = [(*edge, False) for edge in self.shared]
            edges.extend((*edge, True) for edge in _relations(topic.get('relationships', [])))
            joins = _topic_paths(topic, edges)
            _require(view in joins and set(joins) <= paths.keys(), 'view_outside_topic')
        local_views = topic.get('views', {})
        local = _fields(local_views.get(view, {}))
        dependencies = set()
        topic_dependency = joins.get(view, False) or name in local
        for ref, dimension_only in _references(definition):
            match = _REF.fullmatch(ref) if _text(ref) else None
            _require(match, 'field_reference')
            other, field = match[1] or view, match[2]
            if topic:
                _require(other in joins, 'field_outside_topic')
            if other != view and not scoped:
                _shared_path(self.edges, view, other, paths)
                _require(not joins.get(other), 'topic_dependency')
            topic_dependency |= joins.get(other, False)
            fields = _fields(self.read(paths.get(other)))
            overrides = _fields(local_views.get(other, {}))
            if field in overrides:
                _require(scoped, 'topic_dependency')
                topic_dependency = True
                fields.update(overrides)
            _require(field in fields and fields[field][0] != 'filters'
                     and (not dimension_only or fields[field][0] == 'dimensions'), 'field_reference')
            _require((other, field) != (view, name) or name in shared, 'field_cycle')
            if (other, field) != (view, name):
                dependencies.add((row['asset'], other, field))
        _require(not scoped or topic_dependency, 'topic_scope_unsubstantiated')

        # A Topic-only placement never hoists a field into the shared layer.
        path = topic_path if scoped else view_path
        prefix = ('views', view) if scoped else ()
        inventory = local if scoped else shared
        existing = context.get('existing', {})
        _require(type(existing) is dict, 'candidate_evidence')
        signature = wave.digest([kind, _logic(definition), facts])
        visible = dict(shared)
        visible.update(local)
        if name in visible:
            original = visible[name][1]
            _require(original.get('required_access_grants', []) == definition.get('required_access_grants', []),
                     'grant_change_review')
        alias = name[:220] + '__wb_' + wave.digest([row['asset'], view, kind, name, path])[:16]
        matches = []
        for candidate, (category, current) in inventory.items():
            if category != kind or current.get('ignored') is True or (not scoped and candidate in local):
                continue
            if re.search(r'__wb_[a-f0-9]{16}$', candidate) and candidate != alias:
                continue
            if wave.encoded(_logic(current)) != wave.encoded(_logic(definition)):
                continue
            proof = _facts(existing.get(candidate))
            if proof == facts:
                matches.append(candidate)
        if name in matches:
            matches = [name]
        _require(len(matches) <= 1, 'reuse_ambiguous')
        occupied = set(shared) | set(local)
        if not scoped:
            occupied |= self.scoped_names(view)
        if path in self.base['authored']:
            authored = self.read(path, 'authored')
            for key in prefix:
                authored = authored.get(key, {})
            occupied.update(_fields(authored))
        return {'row': row, 'path': path, 'prefix': prefix, 'signature': signature,
                'dependencies': dependencies, 'reuse': next(iter(matches), None),
                'alias': alias, 'occupied': occupied}


def _merged(old, delta):
    """A promotion can insert an entire new subtree but never overwrite a leaf."""
    _require(type(old) is dict and type(delta) is dict, 'addition_collision')
    result = old.copy()
    for key, item in delta.items():
        result[key] = _merged(old[key], item) if key in old else item
    return result


def _insert_json(raw, old, delta):
    """Find insertion points in a parsed JSON mapping without reserializing it."""
    decoder = json.JSONDecoder()
    start = len(raw) - len(raw.lstrip())
    cursor = start + 1
    edits = []
    for _ in old:
        cursor = re.compile(r'\s*').match(raw, cursor).end()
        key, cursor = decoder.raw_decode(raw, cursor)
        begin = re.compile(r'\s*:\s*').match(raw, cursor).end()
        _, cursor = decoder.raw_decode(raw, begin)
        if key in delta:
            edits.append((begin, cursor, _insert_json(raw[begin:cursor], old[key], delta[key])))
        cursor = re.compile(r'\s*,?').match(raw, cursor).end()
    new = {key: value for key, value in delta.items() if key not in old}
    if new:
        edits.append((cursor, cursor, (',' if old else '') + wave.encoded(new).decode()[1:-1]))
    for start, end, addition in reversed(edits):
        raw = raw[:start] + addition + raw[end:]
    return raw


def _insert(raw, old, delta):
    # Block YAML is intentionally limited to ordinary mapping paths. Require
    # exact independent re-parsing below, including comments and scalar boundaries.
    if not raw.strip():
        return raw + wave.encoded(delta).decode() + '\n'
    if raw.lstrip().startswith('{'):
        return _insert_json(raw, old, delta)
    lines = raw.splitlines(keepends=True)
    linebreak = '\r\n' if '\r\n' in raw else '\n'
    keys = [(idx, len(line) - len(line.lstrip(' '))) for idx, line in enumerate(lines)
            if line.strip() and not line.lstrip().startswith('#') and line.strip() not in ('---', '...')]
    _require(keys, 'authored_shape_review')
    indent = min(level for _, level in keys)
    starts = [idx for idx, level in keys if level == indent]
    for idx, end in reversed(list(zip(starts, starts[1:] + [len(lines)]))):
        match = re.match(r""" *(['"]?)([A-Za-z][A-Za-z0-9_]*)\1: *(.*)""", lines[idx])
        if match and match[2] in old and match[2] in delta:
            key, value = match[2], match[3].strip()
            if value.startswith('{'):
                _, stop = json.JSONDecoder().raw_decode(value)
                lines[idx] = lines[idx].replace(value[:stop], _insert_json(value[:stop], old[key], delta[key]), 1)
            else:
                _require(not value or value.startswith('#'), 'authored_shape_review')
                lines[idx + 1:end] = [_insert(''.join(lines[idx + 1:end]), old[key], delta[key])]
    new = [' ' * indent + json.dumps(k) + ': ' + wave.encoded(v).decode() + linebreak
           for k, v in delta.items() if k not in old]
    lines[starts[0]:starts[0]] = new
    return ''.join(lines)


def _render(model, path, delta):
    raw = model.base['authored'].get(path, '')
    before = model.read(path, 'authored') if raw else {}
    expected = _merged(before, delta)
    resolved = model.read(path)
    effective = wave.encoded(_merged(resolved, delta)).decode()
    try:
        text = _insert(raw, before, delta)
        after = wave.parse_document(text, model.parser)
        parsed = wave.parse_document(effective, model.parser)
        _require(wave.encoded(after) == wave.encoded(expected)
                 and wave.additions(before, after, path) and wave.additions(resolved, parsed, path),
                 'addition_mismatch')
    except Exception:
        raise _Hold('authored_insert_unverified') from None
    return text, effective


def _mapping(item, name, action):
    row = item['row']
    display = {key: value for key, value in row['definition'].items() if key in _DISPLAY}
    return {'view': row['view'], 'kind': row['kind'], 'name': name, 'path': item['path'],
            'action': action, 'tile_display': display, 'signature_sha256': item['signature']}


def _independent(items, requests, blocked):
    """Do not bind a dependency to yesterday's metric while its definition changes."""
    changed = {(row['asset'], row['view'], row['name']) for row in requests
               if all(_text(row.get(k)) for k in ('asset', 'view', 'name'))}
    signatures, identities = defaultdict(set), defaultdict(set)
    for item in items:
        row = item['row']
        view_path = row['context']['view_path']
        identities[view_path].add(row['view'])
        identities[row['view']].add(view_path)
        signatures[item['alias']].add(item['signature'])
        if item['reuse'] == row['name']:
            changed.discard((row['asset'], row['view'], row['name']))
    for item in items:
        row = item['row']
        if any(len(identities[key]) > 1 for key in (row['view'], row['context']['view_path'])):
            blocked[row['id']] = 'conflicting_view_binding'
        elif len(signatures[item['alias']]) > 1:
            blocked[row['id']] = 'conflicting_override'
        elif item['dependencies'] & changed:
            blocked[row['id']] = 'dependency_rebind_required'
        else:
            yield item


def _propose(items, output):
    claims = defaultdict(set)
    scoped = set()
    groups = defaultdict(list)
    for item in items:
        row = item['row']
        key = (item['path'], row['view'], row['name'])
        claims[key].add(item['signature'])
        if item['prefix']:
            scoped.add(key[1:])
    for item in items:
        row = item['row']
        if item['reuse']:
            output['mappings'][row['id']] = _mapping(item, item['reuse'], 'reuse')
            continue
        key = (item['path'], row['view'], row['name'])
        isolate = (row['name'] in item['occupied'] or len(claims[key]) > 1
                   or not item['prefix'] and key[1:] in scoped)
        # Separate dashboards' logic overrides even if their original names coincide.
        alias = item['alias'] if isolate else ''
        exact = row['name'] if item['prefix'] else ''
        groups[item['path'], row['view'], item['signature'], alias, exact].append(item)

    additions = {}
    for (path, view, _, alias, _), members in sorted(groups.items()):
        first = min(members, key=lambda x: (x['row']['name'], x['row']['id']))
        row, label = first['row'], first['row']['definition'].get('label')
        name = alias or row['name']
        if alias and (any(name in x['occupied'] for x in members) or (path, view, name) in claims):
            output['blocked'].update({x['row']['id']: 'override_collision' for x in members})
            continue
        field = {**_logic(row['definition']), 'hidden': True}
        if any(x['row']['definition'].get('label') != label for x in members):
            label = row['name'].replace('_', ' ').capitalize()
        if label:
            field['label'] = label
        target = additions.setdefault(path, {})
        for key in (*first['prefix'], row['kind']):
            target = target.setdefault(key, {})
        _require(name not in target, 'conflicting_override')
        target[name] = field
        for item in members:
            output['mappings'][item['row']['id']] = _mapping(
                item, name, 'isolate_override' if alias else 'promote')
    return additions


def plan_fields(snapshot, requests, *, yaml_parser=None):
    """Return a private, non-executing proposal for an already scoped Looker migration.

    Each request is identified by id, stable asset, view, kind, name and the
    complete effective definition. Its context names view_path and topic_path,
    optional authoritative view_names, and reviewed join_scope (shared or
    topic), data_type, grain, join_sha256, access_sha256, dependencies_sha256.
    Existing structural matches need the same six facts in existing[field].
    joins_verified, cardinality_verified and access_verified must all be true.

    The captured main bytes and context evidence must be verified by the
    caller. A supplied YAML parser must reject duplicate keys. Reparse and
    compare insertions here, then pass the exact authored and resolved changes
    to the existing wave validator. Resolve blocked dependencies first. A
    mapping is a proposal to rebind only the indicated request's consumers.
    """
    _require(type(snapshot) is dict and _text(snapshot.get('instance_url'))
             and wave.ident(snapshot.get('model_id')), 'main_snapshot')
    origin = urlsplit(snapshot['instance_url'])
    _require(origin.scheme == 'https' and origin.netloc == origin.hostname and origin.hostname
             and not (origin.path or origin.query or origin.fragment), 'main_snapshot')
    wave.snapshot(snapshot, snapshot, None)
    _require(type(requests) is list and len(requests) <= wave.MAX_CASES
             and all(type(row) is dict and _text(row.get('id')) for row in requests)
             and len({r['id'] for r in requests}) == len(requests), 'unique_request_ids')
    output = {'baseline_sha256': wave.digest(snapshot), 'authorization_granted': False,
              'changes': {}, 'resolved_changes': {}, 'new_files': [], 'mappings': {}, 'blocked': {}}
    items = []
    try:
        model = _Model(snapshot, yaml_parser)
    except _Hold as exc:
        output['blocked'] = {row['id']: str(exc) for row in requests}
        return output
    for row in requests:
        try:
            items.append(model.verify(row))
        except _Hold as exc:
            output['blocked'][row['id']] = str(exc)
        except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
            output['blocked'][row['id']] = 'invalid_field_evidence'
    additions = _propose(list(_independent(items, requests, output['blocked'])), output)
    for path, delta in additions.items():
        try:
            text, effective = _render(model, path, delta)
            output['changes'][path] = text
            output['resolved_changes'][path] = effective
        except _Hold as exc:
            for rid, mapping in list(output['mappings'].items()):
                if mapping['path'] == path and mapping['action'] != 'reuse':
                    output['blocked'][rid] = str(exc)
                    del output['mappings'][rid]
    return deepcopy(output)
