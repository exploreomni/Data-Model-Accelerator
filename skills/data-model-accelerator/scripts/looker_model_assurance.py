"""Source-scoped Looker migration checks on the effective Omni Topic. Findings never echo source values."""
from collections import Counter
import re

from migration_preflight import digest

SHA = re.compile(r'[a-f0-9]{64}\Z')
PROTECTED = {'required_access_grants','access_grants','mask','masks','masking','synonyms','sample_queries','skills'}


def unchanged_members(before, after):
    """Existing leaves, including complete ordered lists, retain their exact native values."""
    if isinstance(before,dict):
        return isinstance(after,dict) and all(k in after and unchanged_members(v,after[k]) for k,v in before.items())
    return digest(before) == digest(after)


def guard_shared(baseline, delta, view_paths, load):
    for path in set(baseline).intersection(delta, view_paths):
        if not unchanged_members(load(baseline[path]), load(delta[path])):
            raise ValueError('migration.shared_view_edit_must_be_additive')


def guard_topic_governance(before, after):
    """A changed source-scoped Topic cannot shed a previously attached target policy."""
    def preserve(old, new):
        if not isinstance(old, dict):return True
        new = new if isinstance(new, dict) else {}
        for key,value in old.items():
            if key in {'extends','mask','masks','masking','required_access_grants','access_grants'} and value:
                if not _same(value,new.get(key)):return False
            elif key == 'always_where_filters' and not unchanged_members(value,new.get(key,{})):
                return False
            elif key == 'access_filters':
                if not isinstance(new.get(key,[]),list) or Counter(map(digest,value)) - Counter(map(digest,new.get(key,[]))):
                    return False
            elif isinstance(value,dict) and not preserve(value,new.get(key,{})):
                return False
        return True
    if not preserve(before,after):raise ValueError('migration.preserve_target_governance_review_required')


def _same(a,b):
    return digest(a) == digest(b)


def _pointer(declaration, path):
    value = declaration
    if not isinstance(path,str) or not re.fullmatch(r'(?:/[A-Za-z_][A-Za-z0-9_]*)+',path):
        raise ValueError('invalid_path')
    for part in path[1:].split('/'):
        if not isinstance(value,dict) or part not in value:
            raise ValueError('absent_path')
        value = value[part]
    return value


def _protected(value, prefix=''):
    if isinstance(value,dict):
        for key,child in value.items():
            path = prefix + '/' + key
            if key in PROTECTED and child:
                yield path,child
            elif isinstance(child,dict):
                yield from _protected(child,path)


def _scoped_views(shared, overrides):
    from omni_contract import _merge
    result = dict(shared)
    def resolve(name, trail):
        if name not in overrides:
            return shared[name]
        if name in trail or len(trail) > 40:
            raise ValueError('scoped_view_cycle')
        local = overrides[name]
        parents = local.get('extends', [])
        if not isinstance(parents,list) or len(parents) > 1:raise ValueError('scoped_view_inheritance')
        parent = resolve(parents[0],trail|{name}) if parents else shared.get(name,{})
        return _merge(_merge(parent,shared.get(name,{})),local)
    for name in overrides:
        result[name] = resolve(name,set())
    return result


def unfiltered_scope(source_sha256, mapping):
    """Bind the exact, privately reviewed source semantics to one access mapping."""
    return digest([source_sha256, mapping['source_field'], mapping['source_attribute'],
                   mapping['nulls'], mapping['target']])


def _unfiltered(row, mapping, issue):
    values = mapping['target'].get('values_for_unfiltered', [])
    proof = mapping.get('unfiltered_approval')
    if values == [] and proof is None:
        return
    if (type(values) is not list or not all(type(v) is str and v.strip() for v in values)
            or len(set(values)) != len(values) or type(proof) is not dict
            or proof.get('scope_sha256') != unfiltered_scope(row['source_sha256'],mapping)
            or not _same(proof.get('approved_values'), values)
            or not isinstance(proof.get('owner_decision_sha256'),str)
            or not SHA.fullmatch(proof['owner_decision_sha256'])):
        issue('unfiltered_source_semantics_required')


def topic_only_fields(topics, shared):
    """Use resolved model names. A same-name local override is not a new field."""
    kinds = ('dimensions','measures','filters')
    result = set()
    for topic in topics.values():
        overrides = topic.get('views')
        if type(overrides) is not dict:
            continue
        for view, definition in overrides.items():
            if type(definition) is not dict:
                continue
            original = shared.get(view,{})
            for kind in kinds:
                if type(definition.get(kind)) is dict:
                    for field in definition[kind]:
                        if not any(type(original.get(k)) is dict and field in original[k] for k in kinds):
                            result.add(f'{view}.{field}')
    return result


def _check(row, topic, views, links, issue, reachable):
    source_row = row['source']
    src = source_row['details']
    if (source_row['kind'] != 'lookml_explore_review' or row['source_sha256'] != digest(source_row)
            or src.get('status') != 'declared' or not src['source_chain'] or
            any(not SHA.fullmatch(str(ev.get('sha256',''))) for ev in src['source_chain'])):
        issue('source_evidence_required'); return
    for key in ('label','description'):
        if key in src and src[key] != topic.get(key):
            issue('source_label_or_description_changed')
    mappings = row['access']
    declared = Counter((x['definition']['field'], x['definition']['user_attribute']) for x in src['access_filters'])
    if declared != Counter((m['source_field'],m['source_attribute']) for m in mappings):
        issue('access_source_mapping_incomplete')
    expected = []
    always = topic.get('always_where_filters',{})
    for m in mappings:
        if (not SHA.fullmatch(str(m['evidence_sha256'])) or m['nulls'] not in ('exclude','allow')
                or not isinstance(m['target'],dict) or not {'field','user_attribute'} <= set(m['target'])):
            issue('access_mapping_unverified');continue
        native = m['target']
        _unfiltered(row, m, issue)
        expected.append(native)
        if m['nulls'] == 'exclude' and not _same(always.get(native['field']), {'not':None}):
            issue('access_null_guard_required')
        if m['nulls'] == 'allow' and _same(always.get(native['field']), {'not':None}):
            issue('source_allows_nulls')
    if Counter(map(digest,expected)) != Counter(map(digest,topic.get('access_filters',[]))):
        issue('access_filter_contract_changed')
    if src.get('sql_always_where'):
        converted = row.get('always_where')
        if not isinstance(converted,dict) or not converted or not unchanged_members(converted, always):
            issue('inherited_row_predicate_unmapped')
    effective_views = _scoped_views(views,topic.get('views',{}))
    scoped = {'topic':topic}
    if reachable is not None and set(row['view_scope']) != set(reachable):
        issue('migration_view_scope_incomplete')
    for view in row['view_scope']:
        if view not in effective_views:
            issue('migration_view_scope_unresolved');continue
        scoped[view] = effective_views[view]
    declared_text = src.get('source_text',{})
    mapped_text = row.get('text_mappings',{})
    if set(declared_text) != set(mapped_text):issue('source_text_scope_incomplete')
    for source,fields in declared_text.items():
        if source not in mapped_text:continue
        target = mapped_text[source]
        if target.get('disposition') == 'outside_selected_scope':
            if not target.get('reason') or not SHA.fullmatch(str(target.get('decision_sha256',''))):
                issue('source_text_scope_incomplete')
            continue
        if target['owner'] not in scoped:issue('source_property_missing');continue
        definition = _pointer(scoped[target['owner']],target['path']) if target.get('path') else scoped[target['owner']]
        if not isinstance(definition,dict) or not unchanged_members(fields,definition):issue('source_label_or_description_changed')
    # Each reviewed native property maps back to an explicit source reference.
    approved = {}
    for item in row['properties']:
        owner, path = item['owner'],item['path']
        if owner not in scoped or not SHA.fullmatch(str(item['evidence_sha256'])) or (owner,path) in approved:
            issue('source_property_mapping_invalid');continue
        approved[(owner,path)] = item['value']
        try:
            if not _same(_pointer(scoped[owner],path),item['value']): issue('source_property_changed')
        except ValueError:
            issue('source_property_missing')
    for owner,definition in scoped.items():
        if owner == 'topic':
            definition = {k:v for k,v in definition.items() if k != 'views'}
        for path,value in _protected(definition):
            if (owner,path) not in approved or not _same(approved[(owner,path)],value):
                issue('protected_feature_requires_source')
    required = {(g['scope'],g['grant']) for g in src['grant_decisions']}
    if required != {(m['scope'],m['grant']) for m in row['grant_decisions']} or len(required) != len(row['grant_decisions']):
        issue('source_grant_decision_missing')
    for m in row['grant_decisions']:
        if not SHA.fullmatch(str(m.get('decision_sha256',''))):issue('source_grant_decision_missing')
        outcome = m.get('decision')
        if outcome == 'grant':
            owner,path = m['owner'],m['path']
            native_grants = approved.get((owner,path))
            if (not path.endswith('/required_access_grants') or not isinstance(native_grants,list)
                    or m['native_grant'] not in native_grants):
                issue('source_grant_unenforced')
        elif outcome == 'open':
            if not SHA.fullmatch(str(m.get('access_owner_approval_sha256',''))):
                issue('broadened_access_needs_owner_approval')
        elif outcome == 'retire':
            # A Topic under review already exists. Retiring it requires omitting its generation.
            owner = m.get('owner')
            if m['scope'].startswith('field.'):
                target_path = m.get('path','')
                if owner not in scoped or not re.fullmatch(r'/(dimensions|measures|filters)/[A-Za-z_][A-Za-z0-9_]*',target_path):
                    issue('field_retirement_mapping_required');continue
                # The field may move between native kinds; any retained identity stays protected.
                field_name = target_path.rsplit('/',1)[1]
                if any(field_name in scoped[owner].get(k,{}) for k in ('dimensions','measures','filters')):
                    issue('retired_object_still_present')
            elif m['scope'] == 'explore' or not owner or owner in scoped:
                issue('retired_object_still_present')
        else:issue('source_grant_decision_missing')
    for field in row['spine_fields']:
        view,name = field.split('.')
        original = views[view]
        matches = [key for key in ('dimensions','measures','filters') if name in original.get(key,{})]
        if len(matches) != 1:issue('spine_field_unresolved');continue
        key = matches[0]
        if original.get('query') is None and original.get('sql') is None:issue('spine_query_view_required')
        if original[key][name].get('ignored') is True and topic.get('views',{}).get(view,{}).get(key,{}).get(name,{}).get('ignored') is not False:
            issue('spine_field_needs_topic_override')
    local = {(r['join_from_view'],r['join_to_view']) for r in topic.get('relationships',[])}
    for left,right in local:
        if (right,left) in links:issue('reverse_join_needs_extends_alias')
    for m in row['reverse_joins']:
        via,original,alias = m['from'], m['shared'],m['alias']
        if (original,via) not in links or alias == original or original not in effective_views.get(alias,{}).get('extends',[]):
            issue('reverse_join_needs_extends_alias');continue
        if (via,alias) not in local:
            issue('reverse_topic_join_required')
        for prop in ('catalog','schema','table_name','query','sql'):
            if not _same(effective_views.get(alias,{}).get(prop), views.get(original,{}).get(prop)):issue('alias_backing_changed')


def target_capabilities(context, *, destination=None, verify_destination=False):
    """Validate the scope of reviewed observations about a particular model version."""
    profile = context.get('looker_migration')
    if not isinstance(profile, dict) or 'capabilities' not in profile:
        return {}
    caps = profile['capabilities']
    scope = ('environment', 'warehouse', 'catalogue_sha256')
    keys = {*scope, 'destination_sha256', 'version', 'features'}
    if (not isinstance(caps, dict) or set(caps) != keys
            or any(caps[k] != context.get(k) for k in scope)
            or not isinstance(caps['destination_sha256'], str) or not SHA.fullmatch(caps['destination_sha256'])
            or not isinstance(caps['version'], str) or not caps['version'].strip()
            or not isinstance(caps['features'], dict) or not caps['features']
            or caps['features'].keys() - {'sql.corr', 'format.usd_2'}):
        raise ValueError('migration.target_capabilities_invalid')
    if verify_destination and (not destination or caps['destination_sha256'] != destination['sha256']):
        raise ValueError('migration.target_capabilities_destination_mismatch')
    for observation in caps['features'].values():
        if (not isinstance(observation, dict) or set(observation) != {'supported', 'evidence_sha256'}
                or type(observation['supported']) is not bool or not isinstance(observation['evidence_sha256'], str)
                or not SHA.fullmatch(observation['evidence_sha256'])):
            raise ValueError('migration.target_capabilities_invalid')
    return {key: value['supported'] for key, value in caps['features'].items()}


def check(profile, topics, views, relationships, issue, scopes=None):
    try:
        if not {'schema_version','topics'} <= set(profile) <= {'schema_version','topics','capabilities'} or profile['schema_version'] != 1 or not profile['topics']:
            raise ValueError()
        links = {(r['join_from_view'],r['join_to_view']) for r in relationships}
        for name, row in profile['topics'].items():
            if name not in topics:
                issue('migration.source_topic_unresolved');continue
            reachable = None if scopes is None else scopes.get(name,{}).get('views',[])
            _check(row, topics[name], views, links, lambda code:issue('migration.'+code), reachable)
    except (TypeError,KeyError,ValueError,AttributeError):
        issue('migration.source_contract_invalid')


def task_scope(state, entity_ids):
    """Infer a guided obligation only for the task's selected sources, including dependencies."""
    import engagement_stages as stages
    doc = stages.design(state)
    entities = {e['id']:e for e in doc['entities']}
    selected = stages.closure({k:e['depends_on'] for k,e in entities.items()},entity_ids)
    bound = state['workflow'].get('looker_design_sources',{})
    verified = bound.get('entities',{}) if bound.get('design_sha256') == doc['sha256'] else {}
    result = {}
    for key in selected:
        if key in verified or any(p.lower().endswith(('.lkml','.lookml')) for p in entities[key]['source_paths']):
            result[key] = verified.get(key,{})
    return result or None


def validate_selected_sources(state, scope, spec, context):
    import engagement_stages as stages
    from source_adapters.looker_explores import design_decisions
    if not all(scope.values()):
        raise ValueError('generation.looker_import_explore_scope_required')
    profiles = context.get('looker_migration',{}).get('topics',{})
    expected = {k:v for entries in scope.values() for k,v in entries.items()}
    actual = {p['source']['id']:digest(p['source']) for p in profiles.values()}
    if spec.get('source_platform') != 'looker' or actual != expected:
        raise ValueError('generation.looker_selected_source_scope_changed')
    decisions = {d['id']:d for d in stages.design(state)['decisions']}
    responses = {r['decision_id']:r for r in state['workflow']['responses']}
    for row in profiles.values():
        dispositions = {(m['scope'],m['grant']):m['decision'] for m in row['grant_decisions']}
        obligations = row['source']['details']['grant_decisions']
        for source, question in zip(obligations,design_decisions(row['source'],[],[])):
            key = question['id']
            response = responses.get(key,{})
            if (key not in decisions or response.get('decision_sha256') != stages.hash_json(decisions[key])
                    or dispositions.get((source['scope'],source['grant'])) != response.get('option_id')):
                raise ValueError('generation.looker_grant_decision_changed')


def verify_guided_generation(state, scope, evidence, root, code_paths, output_hashes):
    """Regenerate just this reviewed task and compare its actual output bytes before registration."""
    from ae_common import safe_relative
    from guided_workflow import _nonsecret_json, _path
    from generate_omni_model import generate_model
    from omni_destination import from_state
    from pathlib import Path
    if not all(scope.values()):
        raise ValueError('generation.looker_import_explore_scope_required')
    if not isinstance(evidence,dict) or set(evidence) != {'inputs','output_paths'}:
        raise ValueError('generation.looker_reviewed_inputs_required')
    paths = evidence['inputs']
    if not isinstance(paths,dict) or set(paths) != {'spec','context','model_version','placement_version'}:
        raise ValueError('generation.looker_reviewed_inputs_required')
    inputs = {k:_nonsecret_json(_path(Path(root)/safe_relative(path)))[0] for k,path in paths.items()}
    spec, context = inputs['spec'], inputs['context']
    validate_selected_sources(state, scope, spec, context)
    destination = None
    if 'destination_sha256' in spec['pins'] or state['answers'].get('modeling_scope') == 'omni_native_only':
        destination = from_state(state,spec['pins'].get('destination_sha256'))
    result = generate_model(**inputs,destination=destination)
    names = evidence['output_paths']
    files = result['files']
    if not files and result.get('manifest',{}).get('disposition') == 'no_op':
        from omni_identity import model_identity
        # Existing objects need no edit. Preserve readback bytes only for this verified Topic set.
        by_topic = {model_identity(path)[1]:path for path in result['validation_files']
                    if model_identity(path)[0] == 'topic'}
        if not set(spec['topics']) <= set(by_topic):
            raise ValueError('generation.looker_reviewed_output_scope_changed')
        files = {by_topic[name]:result['effective_files'][by_topic[name]] for name in spec['topics']}
    if (result['check']['status'] != 'passed' or not isinstance(names,dict)
            or set(names) != set(files) or set(names.values()) != set(code_paths)
            or len(names) != len(code_paths)):
        raise ValueError('generation.looker_reviewed_output_scope_changed')
    from pathlib import PurePosixPath
    def model_path(value):
        value = PurePosixPath(value)
        return value.with_suffix('') if value.suffix in ('.yaml','.yml') else value
    for native, local in names.items():
        suffix = model_path(native).parts
        if model_path(local).parts[-len(suffix):] != suffix:
            raise ValueError('generation.looker_reviewed_output_name_changed')
    import hashlib
    if any(hashlib.sha256(files[native].encode()).hexdigest() != output_hashes[path]
           for native,path in names.items()):
        raise ValueError('generation.looker_reviewed_output_bytes_changed')
    return {'source_scopes_sha256':digest(scope),'profile_sha256':digest(context['looker_migration']),
            'spec_sha256':digest(spec),'outputs_sha256':digest(output_hashes),'native_verified':False}
