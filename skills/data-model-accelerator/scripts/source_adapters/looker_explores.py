"""Resolve a bounded Explore inheritance graph from captured LookML declarations only."""
from collections import defaultdict
import hashlib
from .base import MAX_DEPTH, MAX_NODES, bounded


def add_reviews(report, documents):
    """Record effective declarations per including model; retain unresolved cases explicitly."""
    includes = defaultdict(set)
    for edge in report.dependencies:
        if edge['details'].get('kind') == 'includes' and edge['details'].get('resolution') == 'supplied_file':
            includes[edge['evidence']['path']].add(edge['target'])
    incomplete = {g['evidence']['path'] for g in report.gaps if g['code'] in
                  ('looker.invalid_includes', 'looker.missing_include', 'looker.external_or_dynamic_include')}
    included_scopes = set()
    for model in sorted(path for path in documents if path.endswith(('.model.lkml','.model'))):
        paths, todo = set(), [model]
        while todo:
            path = todo.pop()
            if path not in paths:
                paths.add(path)
                todo.extend(includes[path] - paths)
        declarations, view_index = defaultdict(list), defaultdict(list)
        included_scopes.update(paths)
        for path in sorted(paths):
            for i, view in enumerate(documents.get(path, {}).get('views', [])):
                if isinstance(view,dict) and isinstance(view.get('name'),str):
                    view_index[view['name'].lstrip('+')].append((path,i,view))
            for i, explore in enumerate(documents.get(path, {}).get('explores', [])):
                if isinstance(explore, dict) and isinstance(explore.get('name'), str):
                    declarations[explore['name'].lstrip('+')].append((path, i, explore))
        for name, rows in declarations.items():
            path, ordinal, _ = rows[0]
            loc = '$.explores[%d]' % ordinal
            try:
                if incomplete.intersection(paths) or paths - documents.keys():
                    raise ValueError('includes_incomplete')
                order, seen = [], set()
                def walk(current, trail):
                    if current in trail or len(trail) >= MAX_DEPTH:
                        raise ValueError('cycle_or_depth')
                    if current in seen:
                        return
                    entries = declarations.get(current, [])
                    if len(entries) != 1 or entries[0][2]['name'] != current:
                        raise ValueError('missing_ambiguous_or_refined')
                    parent_path, index, definition = entries[0]
                    for group in definition.get('extends__all', []):
                        for parent in group if isinstance(group, list) else [group]:
                            if not isinstance(parent, str):
                                raise ValueError('invalid_parent')
                            walk(parent, trail + (current,))
                    seen.add(current)
                    order.append((definition, report.evidence(parent_path, '$.explores[%d]' % index)))
                walk(name, ())
                result = _combine(order)
                # Physical view and field grants also gate a selected Explore. Only
                # bring in declarations captured in this model's include closure.
                sources = {result.get('from', result.get('view_name',name)),
                           *(j.get('from', j['name']) for j in result['joins'].values())}
                extra = set()
                text = {}
                def remember(scope, declaration):
                    fields = {key:declaration[key] for key in ('label','description') if key in declaration}
                    if fields:
                        if scope in text or any(not isinstance(v,str) for v in fields.values()):
                            raise ValueError('ambiguous_source_text')
                        text[scope] = fields
                for join in result['joins'].values():
                    remember('join.'+join['name'],join)
                for view_name in sorted(sources):
                    if len(view_index[view_name]) != 1:
                        raise ValueError('view_policy_missing_or_ambiguous')
                    for view_path,view_ordinal,view in view_index[view_name]:
                        if view['name'].startswith('+') or view.get('extends__all'):
                            raise ValueError('view_policy_inheritance_unresolved')
                        result.setdefault('view_evidence', []).append(report.evidence(view_path,'$.views[%d]'%view_ordinal))
                        remember('view.'+view['name'],view)
                        for g in _grants(view.get('required_access_grants',[]),[]):
                            extra.add((g, 'view.'+view['name']))
                        for key in ('dimensions','dimension_groups','measures','parameters','filters'):
                            for field in view.get(key,[]):
                                remember('field.'+view['name']+'.'+field['name'],field)
                                for g in _grants(field.get('required_access_grants',[]),[]):
                                    extra.add((g, 'field.'+view['name']+'.'+field['name']))
                result['grant_decisions'].extend(_decisions(extra))
                result['source_text'] = text
                report.object(path, loc + '.effective[' + model + ']', 'lookml_explore_review', name, name,
                              model_path=model, status='declared', **bounded(result))
            except (ValueError, TypeError, KeyError):
                report.gap(path, 'looker.explore_inheritance_unresolved',
                           'Review missing, ambiguous, refined or unsupported inherited declarations in the including model.', loc)
    for path,document in documents.items():
        if document.get('explores') and path not in included_scopes:
            report.gap(path,'looker.explore_model_scope_unverified',
                       'Supply the including model before using these Explore declarations as an effective design input.')


def _combine(order):
    effective = {'source_chain': [], 'access_filters': [], 'joins': {}, 'required_access_grants': []}
    for definition, evidence in order:
        effective['source_chain'].append(evidence)
        for prop in ('label','description','sql_always_where','from','view_name'):
            if prop in definition:
                value = definition[prop]
                if not isinstance(value, str) or '${EXTENDED}' in value:
                    raise ValueError('unresolved_substitution')
                effective[prop] = value
        for condition in definition.get('access_filters', []):
            if not isinstance(condition,dict) or not all(isinstance(condition.get(k),str) and condition[k] for k in ('field','user_attribute')):
                raise ValueError('unresolved_access')
            effective['access_filters'].append({'definition': condition, 'evidence': evidence})
        if 'required_access_grants' in definition:
            effective['required_access_grants'] = _grants(definition['required_access_grants'], effective['required_access_grants'])
        names = set()
        for join in definition.get('joins', []):
            if (not isinstance(join,dict) or not isinstance(join.get('name'),str) or join.get('extends__all')
                    or join['name'] in names):
                raise ValueError('unsupported_join')
            names.add(join['name'])
            prev = effective['joins'].get(join['name'], {})
            normalized = {**prev, **join}
            if 'required_access_grants' in join:
                normalized['required_access_grants'] = _grants(join['required_access_grants'], prev.get('required_access_grants', []))
            effective['joins'][join['name']] = normalized
        if len(effective['access_filters']) + len(effective['joins']) > MAX_NODES:
            raise ValueError('too_many_declarations')
    obligations = {(g, 'explore') for g in effective['required_access_grants']}
    obligations.update((g, 'join.' + name) for name, join in effective['joins'].items()
                       for g in join.get('required_access_grants', []))
    effective['grant_decisions'] = _decisions(obligations)
    return effective


def _decisions(obligations):
    return [
        {'grant':g, 'scope':scope, 'options':{
            'grant':'Retain the source restriction and verify allowed and denied identities.',
            'open':'Broadens access. Require explicit access-owner approval and a qualified access check.',
            'retire':'Exclude the object and review the impact on its consumers.'}, 'status':'awaiting_decision'}
        for g,scope in sorted(obligations)]


def design_decisions(source, models, assets):
    """Expand a scoped source review into the guided design's blocking decision schema."""
    if source.get('kind') != 'lookml_explore_review' or source['details']['status'] != 'declared':
        raise ValueError('Select an effective LookML Explore review')
    decisions = []
    for item in source['details']['grant_decisions']:
        scope, grant = item['scope'], item['grant']
        identity = hashlib.sha256(('\0'.join([source['id'],scope,grant])).encode()).hexdigest()[:32]
        decisions.append({'id':'access-'+identity, 'question':'How should the source grant '+grant+' on '+scope+' be migrated?',
            'options':[{'id':key,'label':key.title(),'consequences':explanation} for key,explanation in item['options'].items()],
            'recommendation':'grant', 'reviewer_role':'access owner', 'model_ids':list(models),'asset_ids':list(assets),
            'blocking_stages':['design','semantic'], 'rationale':'Opening broadens access; retiring removes this object for consumers.',
            'evidence_summary':source['evidence']['path']+' '+source['evidence']['locator']+' '+source['evidence']['sha256']})
    return decisions


def _grants(declared, inherited):
    if not isinstance(declared,list) or any(not isinstance(g,str) or not g for g in declared):
        raise ValueError('invalid_grants')
    result = []
    for grant in declared:
        result.extend(inherited if grant == 'EXTENDED*' else [grant])
    return list(dict.fromkeys(result))
