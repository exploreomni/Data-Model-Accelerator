"""Plan reviewed changes against a retained effective Omni model. No network or writes."""
import copy
import hashlib
import json
import re

from omni_contract import FIELD, FIELD_CATEGORIES, NAME, NAMESPACE, _load, _merge, canonical_hash, yaml
from omni_identity import implicit_table_name, native_identity
from omni_inventory import decode_files, propose_patch


def require(condition, code):
    if not condition:
        raise ValueError('generation.' + code)


def pointer(parts):
    return '/' + '/'.join(s.replace('~', '~0').replace('/', '~1') for s in parts)


def namespace(binding, warehouse):
    value = binding.get('namespace', {})
    require(warehouse in NAMESPACE and set(value) == set(NAMESPACE[warehouse]) and
            all(isinstance(v, str) and v for v in value.values()), 'binding_namespace_required')
    return (value.get('catalog', value.get('database', value.get('project'))),
            value.get('schema', value.get('dataset')), value['table'])


def table_hint(path, definition):
    if not isinstance(definition,dict) or any(key in definition for key in ('extends','query','sql')):
        return None
    if 'table_name' in definition:
        return definition['table_name']
    return implicit_table_name(path)


def physical_relation(definition, context, path):
    if not isinstance(definition, dict) or any(k in definition for k in ('query','sql','extends')):
        return None
    default = context.get('default_catalog')
    catalog = definition.get('catalog')
    if catalog is None and isinstance(default, dict) and default.get('verified') is True and default.get('evidence_sha256'):
        catalog = default.get('value')
    schema=definition.get('schema')
    if schema is None and context['warehouse']!='clickhouse':
        default_schema=context.get('default_schema')
        if isinstance(default_schema,str):
            if '.' not in default_schema:
                schema=default_schema
            elif isinstance(catalog,str) and default_schema.startswith(catalog+'.'):
                schema=default_schema[len(catalog)+1:]
    table = table_hint(path,definition)
    if (not isinstance(catalog, str) or not isinstance(table, str) or not table or
            (context['warehouse'] != 'clickhouse' and not isinstance(schema, str))):
        return None
    return catalog, schema, table


def inventory(destination, context):
    index, physical = {}, {}
    for path, raw in destination['effective'].items():
        key = native_identity(path, destination['view_names'], destination.get('default_schema'))
        if key is None:
            continue
        kind, name = key
        family = 'view' if kind == 'query_view' else kind
        require((family, name) not in index, 'destination_identity_ambiguous')
        definition = _load(raw) if raw.strip() else {}
        row = index[family, name] = {'kind':kind, 'path':path, 'name':name, 'definition':definition}
        relation = physical_relation(definition, context, path) if kind == 'view' else None
        row['relation'] = relation
        if relation:
            physical.setdefault(relation, []).append(row)
    return index, physical


def view_plan(spec, context, destination):
    if destination.get('default_schema') is not None:
        require(context.get('default_schema', destination['default_schema'])==destination['default_schema'], 'default_schema_conflict')
        context={**context,'default_schema':destination['default_schema']}
    index, physical = inventory(destination, context)
    decisions = spec.get('view_decisions', {})
    # A Topic can reuse a physical binding without supplying a view definition to write.
    inputs=dict(spec['views'])
    selected=set()
    def select_topic(topic):
        if isinstance(topic.get('base_view'),str):
            selected.add(topic['base_view'])
        stack=[topic.get('joins',{})]
        while stack:
            node=stack.pop()
            if isinstance(node,dict):
                selected.update(node)
                stack.extend(node.values())
        for scoped in topic.get('views',{}).values():
            parents=scoped.get('extends',[]) if isinstance(scoped,dict) else []
            selected.update(parents if isinstance(parents,list) else [parents])
        for row in topic.get('relationships',[]):
            selected.update(v for k,v in row.items() if k in ('join_from_view','join_to_view') and isinstance(v,str))
    def select_filter_dependencies(definition):
        for control in definition.get('filters',{}).values():
            require(isinstance(control,dict),'field_definition')
            targets=list(control['bind_to']) if isinstance(control.get('bind_to'),list) else []
            targets.append(control.get('suggest_from_field'))
            for target in targets:
                match=FIELD.fullmatch(target) if isinstance(target,str) else None
                if match and match['view']:
                    selected.add(match['view'])
    for topic in spec['topics'].values():
        select_topic(topic)
        for body in topic.get('views',{}).values():
            select_filter_dependencies(body)
    for item in spec['views'].values():
        select_filter_dependencies(item['definition'])
    select_topic({'relationships':spec['relationships']})
    for item in spec['views'].values():
        q=item.get('definition',{}).get('query')
        if isinstance(q,dict) and isinstance(q.get('base_view'),str):
            selected.add(q['base_view'])
    for name in selected & context['bindings'].keys() - inputs.keys():
        inputs[name]={'kind':'physical','definition':{},'field_mappings':{}}
    require(isinstance(decisions, dict) and set(decisions) <= set(inputs), 'view_decision_scope')
    plans, aliases, new_relations = {}, {}, set()
    for source, item in sorted(inputs.items()):
        require(isinstance(source, str) and NAME.fullmatch(source) and isinstance(item, dict), 'view_mapping')
        decision = decisions.get(source, {})
        require(isinstance(decision, dict) and set(decision) <= {'action','path','reference','overrides','field_names','topic_aliases'} and
                (not decision or (decision.get('action') in ('reuse','extend','create') and
                 isinstance(decision.get('reference'),str) and decision['reference'].strip())), 'view_decision_invalid')
        action = decision.get('action', 'auto')
        require(source in spec['views'] or action in ('auto','reuse'), 'topic_only_requires_existing_view')
        overrides = decision.get('overrides', [])
        require(isinstance(overrides,list) and all(isinstance(p,str) and p.startswith('/') for p in overrides) and
                len(set(overrides)) == len(overrides) and (not overrides or action == 'extend'), 'view_override_scope')
        is_physical = item.get('kind') in ('physical', 'inherited_override')
        source_binding = context['bindings'].get(source)
        relation = namespace(source_binding, context['warehouse']) if is_physical and isinstance(source_binding,dict) else None
        require(not is_physical or relation is not None, 'binding_required')
        candidates = physical.get(relation, []) if is_physical else []
        same_name = index.get(('view', source))
        requested_path = decision.get('path')
        if requested_path is not None:
            require(isinstance(requested_path, str) and action in ('reuse','extend'), 'view_choice_invalid')
            matches = [row for row in candidates if row['path'] == requested_path] if is_physical else [
                row for (family,_),row in index.items() if family=='view' and row['path']==requested_path and
                ('query' in row['definition'] or 'sql' in row['definition'])]
            require(len(matches)==1, 'view_choice_not_compatible')
            match = matches[0]
        else:
            require(len(candidates)<=1, 'ambiguous_view_match_choose_path')
            match = candidates[0] if candidates else None
            if not is_physical and same_name and ('query' in same_name['definition'] or 'sql' in same_name['definition']):
                match = same_name
        if match:
            require(not (same_name and same_name['path']!=match['path'] and not requested_path),
                    'native_name_conflicts_with_physical_match')
            require(action != 'create', 'duplicate_physical_view_refused')
            target, path = match['name'], match['path']
        else:
            require(action == 'create' and same_name is None, 'explicit_new_view_or_reviewed_match_required')
            # A partially identified view of the same table needs a precise inventory before creating a duplicate.
            if is_physical:
                for (family,_),row in index.items():
                    if family!='view':
                        continue
                    hint=table_hint(row['path'],row['definition'])
                    if not isinstance(hint,str):
                        continue
                    # A file with no explicit table_name can be subject to warehouse casing.
                    # Case-only similarity blocks a duplicate; it never proves a match.
                    unresolved_case=('table_name' not in row['definition'] and hint!=relation[2] and
                                     hint.casefold()==relation[2].casefold())
                    unknown_namespace=row['relation'] is None
                    require(not (unknown_namespace and (hint==relation[2] or unresolved_case)) and
                            not (unresolved_case and row['relation'] and row['relation'][:2]==relation[:2]),
                            'incomplete_relation_identity')
            if is_physical:
                require(relation not in new_relations,'duplicate_new_physical_view')
                new_relations.add(relation)
            target = source
            path = source + ('.view' if is_physical else '.query.view')
            require(path not in destination['authored'] and path not in destination['effective'], 'new_view_path_collision')
        aliases[source] = target
        fields = resolve_fields(item, match, decision.get('field_names', {}), context['warehouse'])
        roles = decision.get('topic_aliases', {})
        require(isinstance(roles,dict) and set(roles)<=set(spec['topics']) and
                all(isinstance(v,str) and NAME.fullmatch(v) and v!=target and ('view',v) not in index
                    for v in roles.values()), 'topic_role_alias_invalid')
        role = {'action':action, 'reference':decision.get('reference'), 'overrides':overrides,
                'field_names':fields, 'topic_aliases':dict(roles)}
        if target in plans:
            plan=plans[target]
            require(match and plan['matched'] and is_physical and plan['path']==path and
                    not overrides and not plan['overrides'], 'incompatible_shared_view_mapping')
            plan['sources'][source]=role
            if action!='reuse' or plan['action']!='reuse':
                plan['action']='extend' if any(r['action']=='extend' for r in plan['sources'].values()) else 'auto'
        else:
            plans[target]={'source':source, 'target':target, 'path':path, 'matched':bool(match),
                           **role, 'sources':{source:role}}
    return index, plans, aliases


def resolve_fields(item, match, requested, warehouse):
    mappings=item.get('field_mappings')
    require(isinstance(mappings,dict) and isinstance(requested,dict) and set(requested)<=set(mappings)
            and all(isinstance(v,str) and NAME.fullmatch(v) for v in requested.values()), 'field_alias_invalid')
    resolved={}
    for name,mapping in mappings.items():
        require(isinstance(mapping,dict),'field_mapping')
        category=next((k for k in FIELD_CATEGORIES if name in item['definition'].get(k,{})),None)
        native=match['definition'].get(category,{}) if match else {}
        alias=requested.get(name)
        if alias is not None:
            require(alias in native,'reviewed_field_alias_missing')
        elif name in native or mapping.get('kind')!='physical':
            alias=name
        else:
            column=mapping.get('column')
            require(isinstance(column,str),'column_unresolved')
            candidates=[n for n,f in native.items() if isinstance(f,dict) and (
                field_sql_matches(f.get('sql'),column,warehouse) or
                'sql' not in f and (n==column or warehouse=='snowflake' and n.upper()==column))]
            require(len(candidates)<=1,'ambiguous_physical_field_choose_alias')
            alias=candidates[0] if candidates else name
        require(alias not in resolved.values(),'duplicate_target_field_mapping')
        resolved[name]=alias
    return resolved


def coalesce(target, addition):
    """Combine reviewed fields only if their definitions and shared physical behavior agree."""
    require(target['kind']==addition['kind'], 'incompatible_shared_view_kind')
    left,right=target['definition'],addition['definition']
    # A role-specific filter, security contract or grain must never become global by accident.
    for key in (set(left)|set(right))-set(FIELD_CATEGORIES):
        require(key in left and key in right and same(left[key],right[key]), 'incompatible_shared_view_definition')
    pks=[{name for name,f in obj.get('dimensions',{}).items() if f.get('primary_key')} for obj in (left,right)]
    require(not all(pks) or pks[0]==pks[1], 'incompatible_shared_view_grain')
    for category in FIELD_CATEGORIES:
        for name,definition in right.get(category,{}).items():
            incoming=addition['field_mappings'][name]
            if name in target['field_mappings']:
                require(name in left.get(category,{}) and same(left[category][name],definition),
                        'incompatible_shared_field_definition')
                current=target['field_mappings'][name]
                require({k:v for k,v in current.items() if k!='source_refs'}==
                        {k:v for k,v in incoming.items() if k!='source_refs'}, 'incompatible_shared_field_mapping')
                require(all(isinstance(r.get('source_refs'),list) and r['source_refs'] and
                            all(isinstance(value,str) and value for value in r['source_refs']) and
                            len(r['source_refs'])==len(set(r['source_refs'])) for r in (current,incoming)),
                        'source_references')
                current['source_refs']=sorted(set(current['source_refs'])|set(incoming['source_refs']))
            else:
                target['field_mappings'][name]=incoming
                left.setdefault(category,{})[name]=definition


def remap_spec(spec, context, aliases, destination, plans):
    """Retarget structural references, preserving filter values, labels and query output aliases."""
    spec, context = copy.deepcopy(spec), copy.deepcopy(context)
    topic_roles={name:{source:role['topic_aliases'][name] for plan in plans.values()
                      for source,role in plan['sources'].items() if name in role['topic_aliases']}
                 for name in spec['topics']}
    local_roles={}
    def view(value):
        if isinstance(value,str):
            return local_roles.get(value, aliases.get(value,value))
        return value

    def field(value, current=None, scope=None):
        match = FIELD.fullmatch(value) if isinstance(value,str) else None
        if not match:
            return value
        prefix, name, timeframe = match['view'], match['field'], match['time']
        source = prefix or current
        target = view(source) if scope is None else scope.get(source,aliases.get(source,source))
        plan = plans.get(aliases.get(source, source), {})
        name = plan.get('sources',{}).get(source,{}).get('field_names',{}).get(name,name)
        return (target + '.' if prefix else '') + name + ('['+timeframe+']' if timeframe else '')

    def selector(value, current):
        if not isinstance(value,str):
            return value
        sign = '-' if value.startswith('-') else ''
        token = value[len(sign):]
        name, split, tag = token.partition(':tag:')
        if split:
            return sign + view(name) + split + tag
        if token.endswith('.*'):
            return sign + view(token[:-2]) + '.*'
        return sign + field(token, current)

    def keys(mapping, fn):
        result = {fn(k):v for k,v in mapping.items()}
        require(len(result)==len(mapping), 'reference_rewrite_collision')
        return result

    def joins(node):
        if not isinstance(node,dict):
            return node
        return {k:joins(v) for k,v in keys(node,view).items()}

    # Consume SQL quoted strings, identifiers and comments before considering Omni tokens.
    tokens = re.compile(r"""'(?:''|\\.|[^'\\])*'|"(?:""|[^"])*"|`(?:``|[^`])*`|--[^\r\n]*|/\*[\s\S]*?\*/|(?P<dollar>\$(?:[A-Za-z_][A-Za-z_0-9]*)?\$)[\s\S]*?(?P=dollar)|\$\{(?P<ref>[^{}]+)\}""")
    # Omni template reads and sections name semantic filter IDs. Match documented forms
    # while leaving string literals, comments, user attributes and other templates intact.
    filter_id=r'[A-Za-z][A-Za-z0-9_]*\.[A-Za-z][A-Za-z0-9_]*'
    tokens=re.compile(tokens.pattern + r'|{{\s*filters\.(?P<control>'+filter_id+r')\.(?:value|range_start|range_end)\s*}}'
                      + r'|{{[#^/]\s*(?P<section>'+filter_id+r')\.filter\s*}}')
    def sql(value, current, tables=False):
        if not isinstance(value,str):
            return value
        def replace(match):
            for key in ('control','section'):
                if match[key]:
                    start,end=match.span(key)
                    return value[match.start():start]+field(match[key],current)+value[end:match.end()]
            ref = match['ref']
            if ref is None:
                return match[0]
            remapped = view(ref) if tables and '.' not in ref else field(ref,current)
            return '$' + '{' + remapped + '}'
        return tokens.sub(replace,value)

    def relationship(row):
        source = row.get('join_from_view')
        for key in ('join_from_view','join_to_view'):
            if key in row:
                row[key] = view(row[key])
        for k in ('on_sql','where_sql'):
            if k in row:
                row[k]=sql(row[k],source)

    def filters(obj, key, source):
        if isinstance(obj.get(key), dict):
            obj[key] = keys(obj[key],lambda name:field(name,source))

    def query(q):
        base = q.get('base_view')
        if 'base_view' in q:
            q['base_view'] = view(base)
        filters(q,'filters',base)
        def output(k, alias):
            mapped = field(k,base)
            if mapped != k and alias is None:
                alias = k.replace('.','__').replace('[','__').replace(']','')
            return mapped, alias
        if isinstance(q.get('fields'),dict):
            pairs = [output(k,v) for k,v in q['fields'].items()]
            require(len(dict(pairs))==len(pairs), 'reference_rewrite_collision')
            q['fields'] = dict(pairs)
        elif isinstance(q.get('fields'),list):
            values = []
            for item in q['fields']:
                if isinstance(item,str):
                    k,v = output(item,None)
                    item = k if v is None else {k:v}
                elif isinstance(item,dict):
                    item = dict(output(k,v) for k,v in item.items())
                values.append(item)
            q['fields'] = values
        for item in q.get('sorts',[]):
            if isinstance(item,dict) and 'field' in item:
                item['field'] = field(item['field'],base)

    def definition(obj, source):
        if 'name' in obj:
            obj['name'] = view(obj['name'])
        for k in FIELD_CATEGORIES:
            if k not in obj:
                continue
            obj[k] = keys(obj[k],lambda name:field(name,source))
            for properties in obj[k].values():
                require(isinstance(properties,dict),'field_definition')
                if k=='filters':
                    if 'suggest_from_field' in properties:
                        scope=topic_roles.get(properties['suggest_from_topic'],{}) if isinstance(properties.get('suggest_from_topic'),str) else None
                        properties['suggest_from_field']=field(properties['suggest_from_field'],source,scope)
                    if isinstance(properties.get('bind_to'),list):
                        properties['bind_to']=[field(target,source) for target in properties['bind_to']]
                    continue
                for attr in ('sql','custom_primary_key_sql'):
                    if attr in properties:
                        properties[attr] = sql(properties[attr],source)
                if 'order_by_field' in properties:
                    properties['order_by_field'] = field(properties['order_by_field'],source)
                filters(properties,'filters',source)
        if isinstance(obj.get('extends'),str):
            obj['extends'] = view(obj['extends'])
        elif isinstance(obj.get('extends'),list):
            obj['extends'] = [view(name) for name in obj['extends']]
        if 'sql' in obj:
            obj['sql'] = sql(obj['sql'],source,tables=True)
        if isinstance(obj.get('query'),dict):
            query(obj['query'])

    for source,item in spec['views'].items():
        definition(item['definition'],source)
        item['field_mappings'] = keys(item['field_mappings'],lambda name:field(name,source))
        for mapping in item['field_mappings'].values():
            if mapping.get('kind')=='filter_only':
                mapping['kind']='filter_only_field'
    grouped={}
    for source,item in spec['views'].items():
        canonical=view(source)
        if canonical in grouped:
            coalesce(grouped[canonical],item)
        else:
            grouped[canonical]=item
    spec['views']=grouped
    for topic_name,topic in spec['topics'].items():
        local_roles=topic_roles[topic_name]
        require(len(set(local_roles.values()))==len(local_roles) and
                not set(local_roles.values()) & set(aliases.values()), 'topic_role_alias_collision')
        base=topic.get('base_view')
        if 'base_view' in topic:
            topic['base_view'] = view(base)
        if 'joins' in topic:
            topic['joins'] = joins(topic['joins'])
        for k in ('fields','ai_fields'):
            if isinstance(topic.get(k),list):
                topic[k] = [selector(f,base) for f in topic[k]]
        sources=spec.get('topic_filter_mappings',{}).get(topic_name)
        if sources:
            spec['topic_filter_mappings'][topic_name]=keys({
                source:keys(fields,lambda name:field(name,source))
                for source,fields in sources.items()},view)
        if 'views' in topic:
            for name, scoped in topic['views'].items():
                definition(scoped,name)
            topic['views'] = keys(topic['views'],view)
        for source,alias in local_roles.items():
            scoped=topic.setdefault('views',{}).setdefault(alias,{})
            require('extends' not in scoped or scoped['extends']==[aliases[source]],'topic_role_alias_conflict')
            scoped['extends']=[aliases[source]]
        for item in topic.get('relationships',[]):
            relationship(item)
        for item in topic.get('access_filters',[]):
            if isinstance(item,dict) and 'field' in item:
                item['field'] = field(item['field'],base)
        for k in ('default_filters','always_where_filters'):
            filters(topic,k,base)
    local_roles={}
    for row in spec['relationships']:
        relationship(row)
    for section in ('bindings','inherited_views'):
        values = context[section]
        originals = dict(values)
        for source,target in aliases.items():
            if source!=target and source in originals:
                if target in values and values[target]!=originals[source]:
                    require(section=='bindings' and values[target].get('namespace')==originals[source].get('namespace')
                            and values[target].get('columns')==originals[source].get('columns'), 'canonical_binding_conflict')
                else:
                    values[target] = originals[source]
                if section=='inherited_views':
                    values.pop(source,None)
    # The complete, resolved destination defines the effective base. Stale context
    # must not supply a field or grant absent from the retained destination.
    for name,item in context['inherited_views'].items():
        live=[p for p in destination['effective'] if
              native_identity(p,destination['view_names'],destination.get('default_schema')) in
              (('view',name),('query_view',name))]
        require(len(live)==1 and isinstance(item,dict) and isinstance(item.get('definition'),dict) and
                item.get('sha256')==canonical_hash(item['definition']), 'unverified_inherited_destination_view')
        observed=_load(destination['effective'][live[0]])
        require(isinstance(observed,dict) and same(_merge(observed,item['definition']),observed),
                'inherited_definition_conflicts_with_destination')
    context['inherited_views']={}
    if 'view_names' in context:
        require(all(destination['view_names'].get(p)==v for p,v in context['view_names'].items()),'destination_view_names_conflict')
    context['view_names'] = dict(destination['view_names'])
    if destination.get('default_schema') is not None:
        require(context.get('default_schema',destination['default_schema'])==destination['default_schema'],'default_schema_conflict')
        context['default_schema'] = destination['default_schema']
    return spec, context


def same(left, right):
    return canonical_hash(left)==canonical_hash(right)


def field_sql_matches(sql, column, warehouse):
    if sql is None:
        return False
    if not isinstance(sql,str):
        return False
    text=sql.strip()
    quote='`' if warehouse in ('bigquery','databricks','clickhouse') else '"'
    if text.startswith(quote) and text.endswith(quote):
        return text==quote+column.replace(quote,quote*2)+quote
    return re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',text) is not None and (
        text.upper() if warehouse=='snowflake' else text)==column


def preserve_control_grants(previous, desired):
    """A presentation/field mapping cannot authorize changing an existing access policy."""
    require(isinstance(desired,dict) and isinstance(previous,dict),'field_shape_conflict')
    protected=previous.get('required_access_grants')
    if protected and 'required_access_grants' in desired:
        new=desired['required_access_grants']
        require(isinstance(protected,list) and isinstance(new,list) and
                all(isinstance(v,str) for v in protected+new) and sorted(new)==sorted(protected),
                'existing_access_contract_requires_review')
    mask=desired.get('ignored_props')
    if isinstance(mask,dict) and 'required_access_grants' in mask:
        previous_mask=previous.get('ignored_props',{})
        require(not protected and isinstance(previous_mask,dict) and 'required_access_grants' in previous_mask and
                previous_mask['required_access_grants']==mask['required_access_grants'],
                'existing_access_contract_requires_review')


def view_edits(desired, row, plan, mapping, warehouse):
    """Diff only requested leaves and keep every unrelated effective or authored field."""
    existing=row['definition']; changes=[]; handled=set()
    prior_keys={n for n,d in existing.get('dimensions',{}).items() if d.get('primary_key') is True}
    for key,value in desired.items():
        if key in ('catalog','schema','table_name') and row['relation']:
            continue  # The exact physical match already proved these (including a verified default).
        if key not in FIELD_CATEGORIES:
            if key in existing and same(value,existing[key]):
                continue
            changes.append(((key,),value,key in existing or key=='required_access_grants'))
            continue
        other_categories=set(FIELD_CATEGORIES)-{key}
        for field,definition in value.items():
            require(all(field not in existing.get(other,{}) for other in other_categories), 'field_category_conflict')
            old=existing.get(key,{}).get(field)
            require(old is None or isinstance(old,dict),'field_shape_conflict')
            if key=='filters':
                preserve_control_grants(old or {},definition)
            m=mapping[field]
            if old is not None and m['kind']!='inherited' and key!='filters':
                # Extra filtering, aggregation, deduplication or security behavior changes a metric.
                for attr in ('filters','aggregate_type','custom_primary_key_sql','percentile','sql','required_access_grants'):
                    require(attr not in old or attr in definition or (attr=='sql' and m['kind']=='physical'),
                            'existing_field_behavior_requires_review')
            for attr,val in definition.items():
                if old is not None:
                    if attr in old and same(val,old[attr]): continue
                    if attr=='sql' and m['kind']=='physical':
                        column=m['column']
                        # Omitted dimension SQL uses its actual matching column.
                        implicit=field.upper() if warehouse=='snowflake' else field
                        if ('sql' not in old and implicit==column) or field_sql_matches(old.get('sql'),column,warehouse):
                            continue
                conflict=old is not None and (attr in old or attr in ('sql','required_access_grants'))
                if attr=='primary_key' and val is True and prior_keys and field not in prior_keys:
                    conflict=True
                changes.append(((key,field,attr),val,conflict))
            require(old is not None or bool(definition), 'empty_new_field_requires_explicit_definition')
    for parts,_,conflict in changes:
        if len(parts)>=2:
            require(not any(r['action']=='reuse' and parts[1] in r['field_names'].values()
                            for r in plan['sources'].values()), 'reuse_has_uncovered_definition')
        path=pointer(parts)
        if conflict:
            require(path in plan['overrides'], 'conflicting_view_leaf_requires_reviewed_override')
            handled.add(path)
    require(handled==set(plan['overrides']), 'unused_or_stale_view_override')
    require(plan['action']!='reuse' or not changes,'reuse_has_uncovered_definition')
    return [(parts,val) for parts,val,_ in changes]


def relationship_changes(before, desired):
    def edge(row):
        require(isinstance(row,dict) and all(isinstance(row.get(k),str) for k in ('join_from_view','join_to_view')),
                'relationship_identity_required')
        return row['join_from_view'],row['join_to_view']
    require(isinstance(before,list) and isinstance(desired,list),'relationship_shape')
    rows=copy.deepcopy(before); locations={edge(row):i for i,row in enumerate(before)}
    require(len(locations)==len(before) and len({edge(row) for row in desired})==len(desired),'ambiguous_relationship')
    changed=[]
    for row in desired:
        key=edge(row)
        if key in locations:
            merged=_merge(rows[locations[key]],row)
            if not same(merged,rows[locations[key]]):
                changed.append((locations[key],row));rows[locations[key]]=merged
        else:
            changed.append((None,row));rows.append(copy.deepcopy(row))
    return rows,changed


def edit_relationship_text(text, authored, changes):
    """Patch specific scalar nodes and append block-sequence rows; other authored bytes survive."""
    node=yaml.compose(text,Loader=yaml.SafeLoader) if text.strip() else None
    if not authored:
        require(not text.strip() or text.strip()=='[]','relationship_source_shape_requires_review')
        return yaml.safe_dump([row for _,row in changes],sort_keys=True,allow_unicode=False)
    require(isinstance(node,yaml.SequenceNode) and not node.flow_style,'relationship_source_shape_requires_review')
    replacements=[]; append=[]
    for index,row in changes:
        if index is None:
            append.append(row)
            continue
        target=node.value[index]
        require(isinstance(target,yaml.MappingNode),'relationship_source_shape_requires_review')
        keys={k.value:v for k,v in target.value}
        for key,value in row.items():
            if key in authored[index] and same(authored[index][key],value): continue
            require(key in keys and isinstance(keys[key],yaml.ScalarNode) and type(value) in (str,bool,int,float),
                    'relationship_leaf_requires_review')
            old=keys[key]
            replacements.append((old.start_mark.index,old.end_mark.index,json.dumps(value,ensure_ascii=False)))
    for start,end,value in sorted(replacements,reverse=True):
        text=text[:start]+value+text[end:]
    if append:
        require(not re.search(r'(?m)^\.\.\.\s*$',text),'relationship_end_marker_requires_review')
        newline='\r\n' if '\r\n' in text else '\n'
        text+=('' if text.endswith('\n') else newline)+yaml.safe_dump(append,sort_keys=True,allow_unicode=False).replace('\n',newline)
    return text


def object_edits(existing, desired):
    """A Topic override is sparse. Never replace its entire local view namespace."""
    leaves=[]
    for key,value in desired.items():
        if key in existing and same(value,existing[key]):
            continue
        if key in ('access_filters','required_access_grants') and key in existing:
            require(isinstance(value,list) and all(previous in value for previous in existing[key]),
                    'existing_access_contract_requires_review')
        if key!='views':
            leaves.append(((key,),value))
            continue
        require(isinstance(value,dict) and isinstance(existing.get(key,{}),dict),'topic_view_shape')
        for role,body in value.items():
            current=existing.get(key,{}).get(role,{})
            require(isinstance(body,dict) and isinstance(current,dict),'topic_view_shape')
            for attr,setting in body.items():
                if attr in current and same(setting,current[attr]):
                    continue
                if attr in FIELD_CATEGORIES:
                    for field,definition in setting.items():
                        prior=current.get(attr,{}).get(field,{})
                        for prop,leaf in definition.items():
                            if prop not in prior or not same(prior[prop],leaf):
                                leaves.append(((key,role,attr,field,prop),leaf))
                else:
                    if attr=='required_access_grants' and attr in current:
                        require(all(g in setting for g in current[attr]),'existing_access_contract_requires_review')
                    leaves.append(((key,role,attr),setting))
    return leaves


def resolved_control_base(name, view_definition, trail=()):
    """Recover effective access and field categories for a Topic's single inherited role."""
    require(name not in trail and len(trail)<40,'filter_inheritance_unresolved')
    body=view_definition(name)
    require(isinstance(body,dict),'filter_inheritance_unresolved')
    parents=body.get('extends',[])
    require(isinstance(parents,list) and len(parents)<=1 and all(isinstance(p,str) for p in parents),
            'filter_inheritance_unresolved')
    if not parents:
        return body
    return _merge(resolved_control_base(parents[0],view_definition,trail+(name,)),body)


def sparse_topic_filters(topic, previous_topic, view_definition):
    """Keep only the reviewed Topic-local differences against its inherited controls."""
    overrides=topic.get('views',{})
    for role,body in list(overrides.items()):
        if not isinstance(body,dict) or not isinstance(body.get('filters'),dict):
            continue
        previous=previous_topic.get('views',{}).get(role,{})
        parents=body.get('extends',previous.get('extends',[]))
        require(isinstance(parents,list) and len(parents)<=1 and all(isinstance(p,str) for p in parents),
                'filter_inheritance_unresolved')
        inherited=resolved_control_base(role,view_definition)
        if parents:
            inherited=_merge(resolved_control_base(parents[0],view_definition),inherited)
        inherited=_merge(inherited,previous)
        for name,definition in list(body['filters'].items()):
            require(all(name not in inherited.get(k,{}) and name not in body.get(k,{})
                        for k in ('dimensions','measures')), 'field_category_conflict')
            old=inherited.get('filters',{}).get(name)
            preserve_control_grants(old or {},definition)
            if old is None:
                continue
            remaining={k:v for k,v in definition.items() if k not in old or not same(v,old[k])}
            if remaining:
                body['filters'][name]=remaining
            else:
                del body['filters'][name]
        if not body['filters']:
            del body['filters']
        if not body:
            del overrides[role]
    if 'views' in topic and not overrides:
        del topic['views']


def reconcile(files, spec, context, destination, index, plans):
    effective=dict(destination['effective']); delta={}
    decisions=[{**plan,'disposition':'reused'} for canonical,plan in plans.items() if canonical not in spec['views']]
    edits=[]; updated={}
    def view_definition(name):
        row=index.get(('view',name))
        if row:
            return updated.get(row['path'],row['definition'])
        plan=plans.get(name)
        if plan and plan['path'] in effective:
            return _load(effective[plan['path']])
        return {}

    for generated,text in files.items():
        kind,name=native_identity(generated)
        family='view' if kind=='query_view' else kind
        known=index.get((family,name)); plan=plans.get(name) if family=='view' else None
        path=plan['path'] if plan else known['path'] if known else generated
        desired=_load(text)
        if kind=='topic' and any(isinstance(body,dict) and 'filters' in body for body in desired.get('views',{}).values()):
            sparse_topic_filters(desired,known['definition'] if known else {},view_definition)
            text=yaml.safe_dump(desired,sort_keys=True,allow_unicode=False)
        if plan:
            decisions.append({**plan,'disposition':'reused' if known else 'created'})
        if not known:
            require(path not in effective,'new_path_occupied')
            delta[path]=effective[path]=text
            continue
        original=known['definition']
        if kind=='relationships':
            merged,changed=relationship_changes(original,desired)
            if changed:
                authored=destination['authored'].get(path)
                require(authored is not None and same(_load(authored),original),'inherited_relationship_change_requires_review')
                changed_text=edit_relationship_text(authored,original,changed)
                require(same(_load(changed_text),merged),'relationship_patch_mismatch')
                delta[path]=effective[path]=changed_text
            continue
        if plan:
            leaves=view_edits(desired,known,plan,spec['views'][name]['field_mappings'],context['warehouse'])
        else:
            leaves=object_edits(original,desired)
        if leaves:
            if plan: decisions[-1]['disposition']='extended'
            # Byte-preserving patcher refuses parent replacements that could erase unrelated metadata.
            prior=destination['authored'].get(path)
            expected=hashlib.sha256(prior.encode()).hexdigest() if prior is not None else None
            merged=copy.deepcopy(original)
            for parts,value in leaves:
                edits.append({'path':path,'pointer':pointer(parts),'value':value,'expected_sha256':expected})
                current=merged
                for part in parts[:-1]: current=current.setdefault(part,{})
                current[parts[-1]]=value
            updated[path]=merged
    if edits:
        proposal=propose_patch(destination['authored'],destination['effective'],edits,
                               view_names=destination['view_names'],default_schema=destination.get('default_schema'))
        patched=decode_files(proposal['candidate_files'])
        for path in proposal['changed_files']:
            delta[path]=patched[path].decode()
            effective[path]=yaml.safe_dump(updated[path],sort_keys=True,allow_unicode=False)
    return delta,effective,decisions


def validation_scope(before, after, selected_paths, view_names, default_schema):
    """Keep referenced and dependent objects for static checks; pin the full graph separately.

    Reading both snapshots retains removed dependencies. Tokenizing keys and values
    deliberately over-includes literal references. Global model and relationship edits
    require a full check. Unrelated branch objects remain present for the impact review.
    """
    paths=set(before)|set(after)
    names={}
    global_paths=set()
    relations=set()
    for path in paths:
        identity=native_identity(path,view_names,default_schema)
        if identity is None:
            return dict(after)
        kind,name=identity
        if kind=='relationships':
            relations.add(path)
        elif kind=='model':
            global_paths.add(path)
        else:
            names.setdefault(name,set()).add(path)
    seeds=set(selected_paths)
    if not seeds or seeds & (global_paths|relations):
        return dict(after)
    edges={p:set() for p in paths}
    tokens=re.compile(r'[A-Za-z_][A-Za-z0-9_]*')
    def referenced(obj):
        found=set()
        stack=[obj]
        while stack:
            node=stack.pop()
            if isinstance(node,dict):
                stack.extend(node.keys())
                stack.extend(node.values())
            elif isinstance(node,list):
                stack.extend(node)
            elif isinstance(node,str):
                for token in tokens.findall(node):
                    if token in names:
                        found.update(names[token])
        return found
    def connect(origin,targets):
        edges[origin].update(targets)
        for target in targets:
            edges[target].add(origin)
    current_rows={}
    for path in paths:
        for raw in {before.get(path), after.get(path)}-{None}:
            value=_load(raw)
            if path in relations:
                require(isinstance(value,list),'relationship_shape')
                rows=[]
                for row in value:
                    targets=referenced(row)
                    # Unknown relation endpoints must be reported by the checker.
                    if (not isinstance(row,dict) or
                            any(row.get(k) not in names for k in ('join_from_view','join_to_view'))):
                        return dict(after)
                    first=next(iter(targets))
                    connect(first,targets)
                    rows.append((row,targets))
                if raw==after.get(path):
                    current_rows[path]=rows
            else:
                connect(path,referenced(value))
    keep=seeds|global_paths
    pending=list(keep)
    while pending:
        connected=edges[pending.pop()]-keep
        keep.update(connected)
        pending.extend(connected)
    scope={p:v for p,v in after.items() if p in keep}
    for path,rows in current_rows.items():
        selected=[r for r,support in rows if keep & support]
        if selected:
            scope[path]=after[path] if len(selected)==len(rows) else yaml.safe_dump(selected,sort_keys=True)
    return scope
