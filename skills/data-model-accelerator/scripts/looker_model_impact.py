"""Plan Looker regression against two complete, resolved Omni snapshots.

References run from a dependency to its consumers in either revision. A field
change selects its users, a population change selects the entire view. This
analysis provides neither authorization nor validation or workbook evidence.
"""
from collections import defaultdict, deque
import re

from omni_identity import native_identity
from omni_wave_receipt import encoded, need, looker_reasons as reasons


_NAME = r'[A-Za-z][A-Za-z0-9_]*'
_REF = re.compile(rf'(?:(?P<view>{_NAME})\.)?(?P<field>{_NAME})(?:\[{_NAME}\])?')
_EXPR = re.compile(r'\$\{([^{}]*)\}')
_QUALIFIED = re.compile(rf'(?=\b({_NAME})\.({_NAME})\b)')
_PRESENTATION = {'label', 'description', 'group_label', 'view_label', 'schema_label', 'base_view_label'}
_GROUPS = ('dimensions', 'measures', 'filters')
_POPULATION = {'primary_key', 'bind_to', 'default_filter', 'aliases'}
_FIELD = _PRESENTATION | _POPULATION | {
    'sql', 'convert_tz', 'timeframes', 'week_start_day', 'order_by_field', 'aggregate_type',
    'filters', 'percentile', 'custom_primary_key_sql', 'type', 'filter_single_select_only',
    'suggestion_list', 'suggest_from_field', 'suggest_from_topic', 'ignored_props',
    'tags', 'synonyms', 'required_access_grants', 'ignored', 'hidden', 'format', 'display_order',
    'folder', 'ai_context'}
_RELATION = {'join_from_view', 'join_to_view', 'from', 'to', 'on_sql', 'join_type',
             'relationship_type', 'reversible'}


def _id(name):
    return isinstance(name, str) and re.fullmatch(_NAME, name)


def _list(value):
    return value if isinstance(value, list) else [value]


def _changed(old, new):
    # Python equality otherwise treats true and 1 as the same model value.
    return {k for k in old.keys() | new.keys()
            if k not in old or k not in new or encoded(old[k]) != encoded(new[k])}


def _join_tree(tree, base):
    """Explicit Topic joins are a rooted tree. Reject ambiguous aliases/paths."""
    if not isinstance(tree, dict) or not _id(base):
        return None
    parents = {}
    pending = [(base, tree)]
    while pending:
        parent, children = pending.pop()
        for child, nested in children.items():
            if not _id(child) or child == base or child in parents:
                return None
            parents[child] = parent
            if nested is not None:
                if not isinstance(nested, dict):
                    return None
                pending.append((child, nested))
    return parents


def _more_selectors(previous, current):
    """Default selection is implicit. Only extend an explicitly positive list."""
    return (isinstance(previous, list) and isinstance(current, list)
            and all(isinstance(v, str) and (_REF.fullmatch(v) or v.endswith('.*') and _id(v[:-2]))
                    for v in previous + current) and set(previous) < set(current))


def _edge(row):
    if isinstance(row, dict):
        pair = row.get('join_from_view', row.get('from')), row.get('join_to_view', row.get('to'))
        if all(map(_id, pair)) and pair[0] != pair[1]:
            return pair
    return None


def _reachable(graph, start):
    seen, queue = {start}, [start]
    while queue:
        for name in graph.get(queue.pop(), ()):
            if name not in seen:
                seen.add(name)
                queue.append(name)
    return seen


def _recognized(kind, body):
    if body is None:
        return True
    if kind == 'relationships':
        return isinstance(body, list) or body == {}
    if not isinstance(body, dict):
        return False
    if kind == 'topic':
        views = body.get('views', {})
        return (isinstance(views, dict) and isinstance(body.get('relationships', []), list)
                and all(_id(k) and _recognized('view', v) and v is not None for k, v in views.items()))
    if kind == 'view':
        fields = set()
        for group in _GROUPS:
            entries = body.get(group, {})
            if not isinstance(entries, dict) or not all(_id(k) for k in entries) or fields.intersection(entries):
                return False
            fields.update(entries)
    return True


class _Analysis:
    """Union of reverse graphs includes deleted and rerouted dependencies."""

    def __init__(self):
        self.changes, self.new, self.edited = [], set(), set()
        self.access_topics = set()
        self.consumers, self.children = defaultdict(set), defaultdict(set)
        self.seeds, self.implicit = set(), set()
        self.uncertain = False
        self.links = defaultdict(set)
        self.added_edges = []
        self.first_join = []
        self.existing = defaultdict(set)
        # Sampling follows reachable Topics in the proposed model. Keep this
        # graph separate from semantic impact, which spans both revisions.
        self.topic_views = {}
        self.topic_children = defaultdict(set)
        self.sample_views = set()

    def index_topic(self, name, body):
        base = body.get('base_view', name)
        if not _id(base):
            return
        for parent in _list(body.get('extends', [])):
            if _id(parent):
                self.topic_children[parent].add(name)
        explicit = _join_tree(body.get('joins'), base)
        self.topic_views[name] = (base, explicit)

    def sampling(self):
        if self.seeds or not any(c['classification'] == 'addition' for c in self.changes):
            return []
        topics = set(self.edited)
        touched = set()
        for view in self.sample_views:
            touched.update(_reachable(self.children, view))
        implicit = set()
        for view in sorted(touched):
            if view not in implicit:
                implicit.update(_reachable(self.links, view))
        for topic, (base, joins) in self.topic_views.items():
            if base in touched or (joins is None and base in implicit) or (joins and touched.intersection(joins)):
                topics.add(topic)
        # A derived Topic may inherit a join that was not repeated in its file.
        return sorted({child for t in topics for child in _reachable(self.topic_children, t)})

    def record(self, path, classification, kind, name, reason, *, target=None):
        self.changes.append(dict(path=path, classification=classification, kind=kind,
                                 name=name, reason=reason))
        if classification == 'addition':
            if kind in ('field', 'view', 'topic'):
                self.new.add(name)
        elif classification != 'presentation':
            self.seeds.add(target or (kind, name))

    def references(self, consumer, value, base, *, mode='', topic=None):
        """Follow expressions, query field maps, filters, order keys and templated filters."""
        def field(text):
            match = _REF.fullmatch(text)
            if not match or not (match['view'] or base):
                self.uncertain = True
                return
            view, name = match['view'] or base, match['field']
            self.consumers['view', view].add(consumer)
            if name != 'SQL_TABLE_NAME':
                self.consumers['field', view + '.' + name].add(consumer)
            if topic:
                self.consumers['route', (topic, view)].add(consumer)

        if isinstance(value, dict):
            for key, item in value.items():
                if mode in ('fields', 'filters', 'default_filters', 'always_where_filters'):
                    field(key)
                self.references(consumer, item, base, mode=key, topic=topic)
        elif isinstance(value, list):
            for item in value:
                self.references(consumer, item, base, mode=mode, topic=topic)
        elif isinstance(value, str):
            if mode in ('field', 'fields', 'order_by_field', 'bind_to', 'suggest_from_field', 'sorts'):
                field(value.split(' ')[0])
            elif mode in ('topic', 'suggest_from_topic'):
                self.consumers['topic', value].add(consumer)
            elif mode in ('base_view', 'extends', 'view'):
                self.consumers['view', value].add(consumer)
            else:
                for text in _EXPR.findall(value):
                    field(text)
                for view, name in _QUALIFIED.findall(value):
                    field(view + '.' + name)
                if re.search(r'\$\{', _EXPR.sub('', value)):
                    self.uncertain = True

    def view(self, name, body, scope=None):
        owner = ('topic', scope) if scope else ('view', name)
        if 'name' in body and body['name'] != name:
            if _id(body['name']):
                self.alias(name, body['name'])
            else:
                self.uncertain = True
        for parent in _list(body.get('extends', [])):
            if not _id(parent):
                self.uncertain = True
                continue
            self.consumers['view', parent].add(owner)
            self.children[parent].add(name)
        for group in _GROUPS:
            for field, value in body.get(group, {}).items():
                if not isinstance(value, dict):
                    self.uncertain = True
                    continue
                key = ('field', name + '.' + field)
                self.consumers['view', name].add(key)
                self.references(key, {k: v for k, v in value.items() if k not in _PRESENTATION}, name)
                if value.get('primary_key'):
                    self.consumers[key].add(owner)
                for alias in _list(value.get('aliases', [])):
                    if _id(alias):
                        self.consumers[key].add(('field', name + '.' + alias))
                    else:
                        self.uncertain = True
        query = body.get('query', {})
        if isinstance(query, dict):
            self.references(owner, query, query.get('base_view'), topic=query.get('topic'))
            if query and not query.get('topic'):
                # A helper may use a join with no Topic tying it to that path.
                if _id(query.get('base_view')):
                    self.implicit.add((owner, query['base_view']))
                else:
                    self.uncertain = True
        else:
            self.uncertain = True
        self.references(owner, body.get('sql'), name)

    def alias(self, name, alias):
        for a, b in ((name, alias), (alias, name)):
            self.children[a].add(b)
            self.consumers['view', a].add(('view', b))

    def topic(self, name, body):
        topic, base = ('topic', name), body.get('base_view', name)
        if not _id(base):
            self.uncertain = True
            return
        self.consumers['view', base].add(topic)
        for parent in _list(body.get('extends', [])):
            if _id(parent):
                self.consumers['topic', parent].add(topic)
            else:
                self.uncertain = True
        for key in ('access_filters', 'always_where_filters', 'default_filters', 'always_where_sql'):
            self.references(topic, body.get(key), base, mode=key, topic=name)
        for alias, definition in body.get('views', {}).items():
            self.view(alias, definition, name)
        if 'joins' not in body:
            self.implicit.add((topic, base))
        else:
            parents = _join_tree(body['joins'], base)
            if parents is None:
                self.uncertain = True
            for child, parent in (parents or {}).items():
                route = ('route', (name, child))
                self.consumers['view', child].add(route)
                self.consumers['route', (name, parent)].add(route)
                for pair in ((parent, child), (child, parent)):
                    self.consumers['relationship', pair].add(route)

    def relationships(self, rows, topic=None):
        result = {}
        for row in rows:
            pair = _edge(row)
            if not pair or pair in result:
                self.uncertain = True
                continue
            result[pair] = row
            target = ('topic', topic) if topic else ('relationship', pair)
            self.references(target, row, pair[0])
        return result

    def field_changes(self, path, view, old, new, scope=None):
        owner = ('topic', scope) if scope else ('view', view)
        occupied = {f for group in _GROUPS for f in old.get(group, {})}
        for group in _GROUPS:
            left, right = old.get(group, {}), new.get(group, {})
            for f in _changed(left, right):
                name = view + '.' + f
                before, after = left.get(f, {}), right.get(f, {})
                target = owner if scope else ('field', name)
                if not isinstance(before, dict) or not isinstance(after, dict):
                    self.record(path, 'unknown', 'field', name, 'field_shape', target=owner)
                    continue
                props = _changed(before, after)
                if f not in left:
                    self.new.add(name)
                if f not in right:
                    tag, reason = 'removal', 'removed_field'
                    if props & _POPULATION or props - _FIELD:
                        target = owner
                elif f not in left and f in occupied:
                    tag, reason, target = 'semantic', 'field_kind_changed', owner
                elif f in left and props <= _PRESENTATION:
                    tag, reason = 'presentation', 'field_display'
                elif props - _FIELD or props & _POPULATION:
                    tag, reason, target = 'semantic', 'field_scope', owner
                elif f not in left:
                    tag, reason = 'addition', 'new_field'
                    if scope is None:
                        self.sample_views.add(view)
                else:
                    tag, reason = 'semantic', 'field_logic'
                self.record(path, tag, 'field', name, reason, target=target)

    def relation_changes(self, path, before, after, scope=None):
        left, right = self.relationships(before, scope), self.relationships(after, scope)
        for a, b in left:
            self.links[a].add(b)
            self.links[b].add(a)
        if len(before) != len(left) or len(after) != len(right):
            if encoded(before) != encoded(after):
                self.record(path, 'unknown', 'topic' if scope else 'model', scope or 'relationships',
                            'ambiguous_relationship')
            return
        for pair in _changed(left, right):
            target = ('topic', scope) if scope else ('relationship', pair)
            if pair not in right:
                tag, reason = 'removal', 'removed_relationship'
            elif pair in left:
                tag, reason = 'semantic', 'changed_relationship'
            elif right[pair].keys() - _RELATION:
                tag, reason = 'unknown', 'relationship_scope'
                if not scope:
                    target = ('model', 'relationships')
            else:
                self.added_edges.append((path, scope, pair))
                continue
            self.record(path, tag, 'relationship', list(pair), reason, target=target)

    def check_additions(self):
        for path, name, base in self.first_join:
            if self.links.get(base):
                self.record(path, 'semantic', 'topic', name, 'implicit_routes_restricted')
            else:
                self.record(path, 'addition', 'joins', name, 'new_join')
        # An alternate path may use both shared and Topic-specific relationships.
        # Check after indexing the entire baseline, independent of file order.
        for path, scope, pair in sorted(self.added_edges):
            a, b = pair
            connected = _reachable(self.links, a)
            if b in connected:
                tag, reason = 'semantic', 'alternate_join_path'
                if not scope:
                    self.seeds.update(('view', view) for view in connected)
            else:
                tag, reason = 'addition', 'new_relationship'
                if scope is None:
                    self.sample_views.update(pair)
            target = ('topic', scope) if scope else ('relationship', pair)
            self.record(path, tag, 'relationship', list(pair), reason, target=target)
            self.links[a].add(b)
            self.links[b].add(a)
        # A Topic overlay or inherited field can be an override even on an added key.
        parents = defaultdict(set)
        for parent, children in self.children.items():
            for child in children:
                parents[child].add(parent)
        for row in self.changes:
            if row['kind'] == 'field' and row['classification'] == 'addition':
                view, field = row['name'].split('.', 1)
                if any(field in self.existing[v] for v in _reachable(parents, view)):
                    row.update(classification='semantic', reason='existing_field_override')
                    self.seeds.add(('field', row['name']))

    def compare(self, path, kind, name, old, new):
        if kind == 'topic' and new is not None:
            self.index_topic(name, new)
        if kind == 'relationships':
            self.relation_changes(path, old or [], new or [])
            return
        if kind in ('topic', 'view'):
            index = self.topic if kind == 'topic' else self.view
            for obj in (old, new):
                if obj is not None:
                    index(name, obj)
        if old is None and kind != 'model':
            self.record(path, 'addition', kind, name, 'new_file')
            if kind == 'topic':
                self.edited.add(name)
            else:
                self.sample_views.add(name)
            views = new.get('views', {}) if kind == 'topic' else {name: new}
            for view, definition in views.items():
                self.new.update(view + '.' + f for group in _GROUPS for f in definition.get(group, {}) if _id(f))
            return
        if new is None:
            self.record(path, 'removal', kind, name, 'removed_file')
            return
        old = old or {}
        keys = _changed(old, new)
        if keys and kind == 'topic':
            self.edited.add(name)
        if keys & _PRESENTATION:
            self.record(path, 'presentation', kind, name, 'display')
            keys -= _PRESENTATION
        if kind == 'view':
            self.field_changes(path, name, old, new)
            keys -= set(_GROUPS)
        if kind == 'topic':
            self.relation_changes(path, old.get('relationships', []), new.get('relationships', []), name)
            keys.discard('relationships')
            if 'joins' in keys:
                base = old.get('base_view', name)
                before = _join_tree(old.get('joins'), base)
                after = _join_tree(new.get('joins'), base)
                if 'joins' not in old and after and 'extends' not in old:
                    self.first_join.append((path, name, base))
                    keys.remove('joins')
                elif (before is not None and after is not None and before.items() < after.items()
                        and 'extends' not in old):
                    self.record(path, 'addition', 'joins', name, 'new_join')
                    keys.remove('joins')
            for key in ('fields', 'ai_fields'):
                if key in keys and _more_selectors(old.get(key), new.get(key)):
                    self.record(path, 'addition', key, name, 'added_selectors')
                    keys.remove(key)
            if 'views' in keys:
                left, right = old.get('views', {}), new.get('views', {})
                for view in _changed(left, right):
                    a, b = left.get(view, {}), right.get(view, {})
                    self.field_changes(path, view, a, b, name)
                    other = _changed(a, b) - set(_GROUPS)
                    if view not in right or other - _PRESENTATION:
                        self.record(path, 'semantic', kind, name, 'topic_view_scope')
                    elif other:
                        self.record(path, 'presentation', kind, name, 'topic_view_display')
                keys.remove('views')
        if keys:
            tag = 'removal' if keys - new.keys() else 'semantic'
            self.record(path, tag, kind, name, kind + '_scope')

    def result(self):
        self.check_additions()
        reached, pending, connected = set(), deque(self.seeds), set()
        while pending:
            node = pending.popleft()
            if node in reached:
                continue
            reached.add(node)
            pending.extend(self.consumers[node] - reached)
            kind, value = node
            if kind == 'field':
                parent, field = value.split('.', 1)
                pending.extend(('field', alias + '.' + field) for alias in self.children[parent])
            elif kind == 'relationship' and value[0] not in connected:
                # With no explicit join tree, the connected component bounds the possible routes.
                component = _reachable(self.links, value[0])
                connected.update(component)
                pending.extend(owner for owner, base in self.implicit if base in component)
        for name in sorted(self.new):
            view, dot, field = name.partition('.')
            for alias in _reachable(self.children, view):
                self.new.add(alias + dot + field)
        result = dict(changes=sorted(self.changes, key=encoded), new_names=sorted(self.new),
                      sample_topics=self.sampling(),
                      access_topics=sorted(self.access_topics),
                      edited_topics=sorted(self.edited), additions_only=not reached,
                      global_impact=any(k == 'model' for k, _ in reached) or (bool(reached) and self.uncertain))
        for kind in ('field', 'view', 'topic', 'relationship', 'route'):
            result[kind + 's'] = sorted(list(v) if isinstance(v, tuple) else v for k, v in reached if k == kind)
        return result


def classify(before, after, new_files, *, yaml_parser=None):
    """Return a deterministic, value-free analysis. Invalid inventory cannot prove exclusion."""
    # Local import so the wave executor can use this analysis without a cycle.
    from omni_migration_wave import model_path, parse_document

    need(type(before) is dict and type(after) is dict and type(new_files) is list
         and all(isinstance(p, str) for p in new_files) and len(new_files) == len(set(new_files))
         and set(new_files) == after.keys() - before.keys(), 'impact_snapshot')
    analysis = _Analysis()
    identities = set()
    for path in sorted(before.keys() | after.keys()):
        identity = native_identity(model_path(path))
        if identity is None:
            if before.get(path) != after.get(path):
                analysis.record(path, 'unknown', 'model', 'unknown', 'unknown_document')
            else:
                analysis.uncertain = True
            continue
        kind, name = identity
        if kind == 'query_view':
            kind = 'view'
        old = parse_document(before[path], yaml_parser) if path in before else None
        new = old if before.get(path) == after.get(path) else (
            parse_document(after[path], yaml_parser) if path in after else None)
        if kind == 'topic':
            # Include new and removed Topics, and distinguish an omitted rule from null.
            left, right = (body if isinstance(body, dict) else {} for body in (old, new))
            if 'access_filters' in _changed(left, right):
                analysis.access_topics.add(name)
        if not (_recognized(kind, old) and _recognized(kind, new)):
            analysis.record(path, 'unknown', 'model', name, 'unknown_shape')
            continue
        if (kind, name.casefold()) in identities:
            analysis.record(path, 'unknown', 'model', name, 'ambiguous_identity')
        identities.add((kind, name.casefold()))
        if kind == 'view' and '/' in path:
            folder, _ = path.rsplit('/', 1)
            alias = folder.lower().replace('.', '_') + '__' + name.lower()
            if not _id(alias):
                analysis.uncertain = True
            else:
                # Without a viewNames map a default schema may also use the bare stem.
                analysis.alias(name, alias)
        if old is not None and kind in ('view', 'topic'):
            views = old.get('views', {}) if kind == 'topic' else {name: old}
            for view, definition in views.items():
                for group in _GROUPS:
                    analysis.existing[view].update(definition.get(group, {}))
        analysis.compare(path, kind, name, old, new)
    return analysis.result()
