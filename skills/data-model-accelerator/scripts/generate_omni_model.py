"""Generate a deterministic private Omni candidate from explicitly reviewed maps.

This compiler chooses no business definitions, relationships, access policies or
AI context. The review and input pins are declarations, not authenticated signoff.
Sharing/deployment require the separate disclosure and native evidence gates.
"""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sys

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from omni_contract import (CONTRACT_VERSION, NAME, DIALECTS, FIELD_CATEGORIES, _merge, canonical_hash,
                           check_model, _bounded, _sha, _text, yaml)


def _require(condition, code):
    if not condition:
        raise ValueError(code)


def _quote(identifier, warehouse):
    quote = '`' if warehouse in ('bigquery','databricks','clickhouse') else '"'
    return quote + identifier.replace(quote, quote * 2) + quote


def _source_reference(reference, versions):
    prefix, separator, pointer = reference.partition('#')
    _require(separator and prefix in versions and pointer.startswith('/') and len(pointer)>1,
             'generation.source_reference_invalid')
    current=versions[prefix]
    for encoded in pointer[1:].split('/'):
        # JSON Pointer escapes are the only decoding; never fetch URI targets.
        _require('~' not in encoded.replace('~0','').replace('~1',''),'generation.source_reference_invalid')
        key=encoded.replace('~1','/').replace('~0','~')
        if type(current) is dict:
            _require(key in current,'generation.source_reference_unresolved'); current=current[key]
        elif type(current) is list:
            _require(key.isdigit() and str(int(key))==key and int(key)<len(current),'generation.source_reference_unresolved')
            current=current[int(key)]
        else:
            raise ValueError('generation.source_reference_unresolved')


def _mapping_sources(mapping, versions):
    refs=mapping.get('source_refs')
    _require(isinstance(refs,list) and refs and all(_text(v) for v in refs)
             and len(refs)==len(set(refs)),'generation.source_references')
    for reference in refs:
        _source_reference(reference,versions)
    return list(refs)


def _filter_kind(kind):
    return 'filter_only_field' if kind=='filter_only' else kind


def _topic_filter_sources(spec):
    """Use an existing reviewed view mapping for an override, or explicit Topic-local lineage."""
    supplied=spec.get('topic_filter_mappings',{})
    _require(isinstance(supplied,dict),'generation.topic_filter_mapping_scope')
    result={}
    for topic,definition in spec['topics'].items():
        _require(isinstance(definition,dict),'generation.topic')
        overrides=definition.get('views',{})
        _require(isinstance(overrides,dict),'generation.topic_view_shape')
        topic_maps=supplied.get(topic,{})
        _require(isinstance(topic_maps,dict),'generation.topic_filter_mapping_scope')
        for view,scoped in overrides.items():
            _require(isinstance(scoped,dict),'generation.topic_view_shape')
            role_map=topic_maps.get(view,{})
            _require(isinstance(role_map,dict),'generation.topic_filter_mapping_scope')
            controls=scoped.get('filters',{})
            _require(isinstance(controls,dict),'generation.field_collection')
            for field in controls:
                original=spec['views'].get(view,{}).get('field_mappings',{}).get(field)
                parents=scoped.get('extends')
                if original is None and isinstance(parents,list) and len(parents)==1 and isinstance(parents[0],str):
                    original=spec['views'].get(parents[0],{}).get('field_mappings',{}).get(field)
                mapping=role_map[field] if field in role_map else original
                _require(isinstance(mapping,dict) and set(mapping)=={'kind','source_refs'} and
                         _filter_kind(mapping['kind'])=='filter_only_field','generation.topic_filter_mapping_required')
                result.setdefault(topic,{}).setdefault(view,{})[field]={**mapping,'kind':'filter_only_field'}
    for topic,views in supplied.items():
        _require(isinstance(views,dict) and views and topic in result,'generation.topic_filter_mapping_scope')
        for view,fields in views.items():
            _require(isinstance(fields,dict) and fields and set(fields)<=result[topic].get(view,{}).keys(),
                     'generation.topic_filter_mapping_scope')
    return result


def generate_model(spec, context, model_version, placement_version, destination=None):
    """Return files/check/manifest; no file writes or remote access in this API.

    Every emitted field must have an explicit mapping and source references.
    Physical mappings use exact catalogue names; derived SQL stays as reviewed;
    inherited overrides require a hash-bound resolved base definition.
    """
    for value in (spec, context, model_version, placement_version):
        _bounded(value)
        _require(type(value) is dict and bool(value), 'generation.object_required')
    required={'schema_version','kind','contract_version','review','pins','model','views','topics','relationships'}
    _require(required<=set(spec)<=required|{'target','view_decisions','topic_filter_mappings','source_platform'},'generation.spec_fields')
    if 'source_platform' in spec or 'looker_migration' in context:
        profile = context.get('looker_migration')
        _require(spec.get('source_platform','looker') == 'looker' and isinstance(profile,dict) and
                 isinstance(profile.get('topics'),dict) and isinstance(spec['topics'],dict) and
                 set(profile['topics']) == set(spec['topics']), 'generation.looker_source_scope_required')
    _require(type(spec['schema_version']) is int and spec['schema_version']==1
             and spec['kind']=='omni_generation_spec' and spec['contract_version']==CONTRACT_VERSION,'generation.version')
    original_spec_hash=canonical_hash(spec)
    review=spec['review']
    _require(type(review) is dict and set(review)=={'status','reference','evidence_sha256','spec_sha256'}
             and review['status']=='approved' and _text(review['reference']) and _sha(review['evidence_sha256'])
             and review.get('spec_sha256')==canonical_hash({k:v for k,v in spec.items() if k!='review'}), 'generation.review_required')
    pins=spec['pins']; expected={'model_sha256':canonical_hash(model_version),
        'placement_sha256':canonical_hash(placement_version), 'context_sha256':canonical_hash(context),
        'catalogue_sha256':context.get('catalogue_sha256')}
    target=spec.get('target')
    _require(target is None or target=='new_model' or isinstance(target,dict),'generation.target')
    if destination is None:
        _require(not (isinstance(target,dict) or 'view_decisions' in spec or
                      isinstance(pins,dict) and 'destination_sha256' in pins or 'view_names' in context),
                 'generation.existing_destination_inventory_required')
    else:
        from omni_destination import review_destination
        destination=review_destination(destination)
        _require(target!='new_model' and (target is None or target==destination['target']) and
                 context.get('environment')==destination['target']['environment'],'generation.destination_scope_mismatch')
        expected['destination_sha256']=destination['sha256']
    if 'looker_migration' in context:
        from looker_model_assurance import target_capabilities
        target_capabilities(context, destination=destination, verify_destination=True)
    _require(type(pins) is dict and set(pins)==set(expected)
             and all(_sha(v) for v in pins.values()) and pins==expected,'generation.stale_pins')
    _require(type(context.get('warehouse')) is str and context['warehouse'] in DIALECTS,'generation.warehouse')
    _require(type(context.get('bindings')) is dict and type(context.get('inherited_views')) is dict,'generation.context')
    _require(type(spec['model']) is dict and type(spec['views']) is dict and (spec['views'] or destination is not None)
             and type(spec['topics']) is dict and type(spec['relationships']) is list,'generation.shapes')
    _require(yaml is not None,'generation.yaml_runtime_unavailable')
    versions={'model':model_version,'placement':placement_version}
    topic_sources=_topic_filter_sources(spec)
    if topic_sources:
        spec={**spec,'topic_filter_mappings':topic_sources}
    if destination is not None:
        from omni_view_reuse import view_plan,remap_spec,reconcile
        index,plans,aliases=view_plan(spec,context,destination)
        spec,context=remap_spec(spec,context,aliases,destination,plans)
    def previous_view(view):
        if destination is not None:
            return index.get(('view',view),{}).get('definition',{})
        return context['inherited_views'].get(view,{}).get('definition',{})

    def declared_view(view):
        return _merge(previous_view(view),spec['views'].get(view,{}).get('definition',{}))

    files={}; mappings=[]; query_mappings=[]
    if spec['model']:
        files['model']=yaml.safe_dump(spec['model'],sort_keys=True,allow_unicode=False)
    for view,item in sorted(spec['views'].items()):
        _require(NAME.fullmatch(view) is not None and type(item) is dict
                 and set(item)=={'kind','definition','field_mappings'}
                 and item['kind'] in ('physical','inherited_override','query_view','sql_view')
                 and type(item['definition']) is dict and type(item['field_mappings']) is dict,'generation.view_mapping')
        definition=copy.deepcopy(item['definition']); binding=context['bindings'].get(view)
        is_query=item['kind'] in ('query_view','sql_view')
        if is_query:
            _require(binding is None and 'table_name' not in definition,'generation.query_physical_binding_forbidden')
            source_key='query' if item['kind']=='query_view' else 'sql'
            _require(source_key in definition and ('query' in definition)^('sql' in definition),'generation.query_source')
        else:
            _require(type(binding) is dict and type(binding.get('namespace')) is dict
                     and type(binding.get('columns')) is dict,'generation.binding_required')
        if item['kind']=='physical':
            ns=binding['namespace']; native={'catalog':ns.get('database',ns.get('catalog',ns.get('project'))),
                                          'schema':ns.get('schema',ns.get('dataset')),'table_name':ns.get('table')}
            for key,value in native.items():
                if value is not None:
                    _require(_text(value),'generation.namespace')
                    _require(key not in definition or definition[key]==value,'generation.namespace_conflict')
                    definition[key]=value
        elif not is_query:
            _require(view in context['inherited_views'] or destination is not None and plans[view]['matched'],
                     'generation.inherited_definition_required')
        all_fields={}
        for category in FIELD_CATEGORIES:
            entries=definition.get(category,{})
            _require(type(entries) is dict,'generation.field_collection')
            for name,field in entries.items():
                _require(NAME.fullmatch(name) is not None and name not in all_fields
                         and type(field) is dict,'generation.field_definition')
                all_fields[name]=(category,field)
        _require(set(item['field_mappings'])==set(all_fields),'generation.mapping_coverage')
        for name,(category,field) in all_fields.items():
            mapping=item['field_mappings'][name]
            _require(type(mapping) is dict and set(mapping)<= {'kind','source_refs','column','output'}
                     and {'kind','source_refs'}<=set(mapping),'generation.field_mapping')
            refs=_mapping_sources(mapping,versions)
            kind=_filter_kind(mapping['kind'])
            _require(type(kind) is str and kind in ('physical','derived','aggregate','inherited','query_output','filter_only_field'),
                     'generation.mapping_kind')
            _require((kind=='filter_only_field')==(category=='filters'),'generation.filter_mapping_category')
            _require(kind=='query_output' or 'output' not in mapping,'generation.output_placement')
            if kind=='physical':
                column=mapping.get('column')
                _require(not is_query and category=='dimensions' and type(column) is str and column in binding['columns'], 'generation.column_unresolved')
                quoted=_quote(column,context['warehouse'])
                if 'sql' in field:
                    from omni_contract import sqlglot, exp
                    _require(sqlglot is not None and _text(field['sql']),'generation.sql_runtime_unavailable')
                    try:
                        trees=sqlglot.parse(field['sql'],read=DIALECTS[context['warehouse']],error_message_context=0)
                    except Exception:
                        raise ValueError('generation.physical_sql_invalid') from None
                    _require(len(trees)==1 and type(trees[0]) is exp.Column and not trees[0].table,'generation.physical_sql_invalid')
                    physical=trees[0].name.upper() if context['warehouse']=='snowflake' and not trees[0].this.args.get('quoted') else trees[0].name
                    _require(physical==column,'generation.physical_sql_conflict')
                else:
                    field['sql']=quoted
            else:
                _require('column' not in mapping,'generation.nonphysical_column')
                if kind=='query_output':
                    _require(is_query and category=='dimensions' and _text(mapping.get('output')),'generation.query_output_required')
                    query_mappings.append((view,name,mapping['output'],field))
                elif kind=='filter_only_field':
                    from omni_view_reuse import preserve_control_grants, resolved_control_base
                    existing=resolved_control_base(view,previous_view)
                    preserve_control_grants(existing.get('filters',{}).get(name,{}),field)
                    # A newly introduced parent may itself carry an existing access restriction.
                    parents=definition.get('extends',[])
                    _require(isinstance(parents,list) and len(parents)<=1 and all(isinstance(p,str) for p in parents),
                             'generation.filter_inheritance_unresolved')
                    if parents:
                        base=resolved_control_base(parents[0],declared_view)
                        preserve_control_grants(base.get('filters',{}).get(name,{}),field)
                    _require(not {'sql','aggregate_type','primary_key'} & set(field),'generation.filter_only_field_definition')
                elif kind=='derived':
                    _require(_text(field.get('sql')),'generation.derived_sql_required')
                elif kind=='aggregate':
                    _require(category=='measures' and (_text(field.get('sql')) or field.get('aggregate_type')=='count'), 'generation.aggregate_required')
                else:
                    inherited=context['inherited_views'].get(view,{})
                    if destination is not None and plans[view]['matched']:
                        inherited={'definition':index['view',view]['definition']}
                    _require(type(inherited) is dict and type(inherited.get('definition')) is dict
                             and name in inherited['definition'].get(category,{}),'generation.inherited_field_required')
            mappings.append({'target':view+'.'+name,'kind':kind,'source_refs':list(refs)})
        files[view+('.query.view' if is_query else '.view')]=yaml.safe_dump(definition,sort_keys=True,allow_unicode=False)
    for name,definition in sorted(spec['topics'].items()):
        _require(NAME.fullmatch(name) is not None and type(definition) is dict,'generation.topic')
        for view,fields in spec.get('topic_filter_mappings',{}).get(name,{}).items():
            for field,mapping in sorted(fields.items()):
                _require(not {'sql','aggregate_type','primary_key'} & set(definition['views'][view]['filters'][field]),
                         'generation.filter_only_field_definition')
                mappings.append({'topic':name,'target':view+'.'+field,'kind':'filter_only_field',
                                 'source_refs':_mapping_sources(mapping,versions)})
        if destination is None and name in topic_sources:
            from omni_view_reuse import sparse_topic_filters
            definition=copy.deepcopy(definition)
            sparse_topic_filters(definition,{},declared_view)
        files[name+'.topic']=yaml.safe_dump(definition,sort_keys=True,allow_unicode=False)
    if spec['relationships']:
        files['relationships']=yaml.safe_dump(spec['relationships'],sort_keys=True,allow_unicode=False)
    if query_mappings:
        from omni_query_views import analyze_query_views
        query_input=files
        if destination is not None:
            # Inspect the desired effective definitions before output aliases have generated SQL.
            # Final deltas are computed only after all output mappings resolve.
            from omni_contract import _load
            query_input=dict(destination['effective'])
            from omni_identity import native_identity
            for name,raw in files.items():
                kind,canonical=native_identity(name)
                family='view' if kind=='query_view' else kind
                existing=index.get((family,canonical))
                if existing and isinstance(existing['definition'],dict):
                    raw=yaml.safe_dump(_merge(existing['definition'],_load(raw)),sort_keys=True)
                query_input[existing['path'] if existing else name]=raw
        query_result=analyze_query_views(query_input,context)
        # Descriptors can be built before output dimensions receive generated SQL;
        # unresolved dimension aliases here are assessed after the final mapping.
        for view,name,output,field in query_mappings:
            descriptor=query_result['descriptors'].get(view,{})
            resolved=descriptor.get('outputs',{}).get(output)
            _require(type(resolved) is dict,'generation.query_output_unresolved')
            identifier=resolved['sql_identifier']
            if 'sql' in field:
                from omni_contract import sqlglot, exp
                _require(sqlglot is not None and _text(field['sql']),'generation.sql_runtime_unavailable')
                try:trees=sqlglot.parse(field['sql'],read=DIALECTS[context['warehouse']],error_message_context=0)
                except Exception:raise ValueError('generation.query_output_sql_invalid') from None
                _require(len(trees)==1 and type(trees[0]) is exp.Column and not trees[0].table,'generation.query_output_sql_invalid')
                actual=trees[0].name.upper() if context['warehouse']=='snowflake' and not trees[0].this.args.get('quoted') else trees[0].name
                _require(actual==identifier,'generation.query_output_sql_conflict')
            else:field['sql']=_quote(identifier,context['warehouse'])
            path=view+'.query.view';definition=yaml.safe_load(files[path]);definition['dimensions'][name]=copy.deepcopy(field)
            files[path]=yaml.safe_dump(definition,sort_keys=True,allow_unicode=False)
            for mapping in mappings:
                if mapping['target']==view+'.'+name:mapping['output']=output
    effective_files=files
    if destination is not None:
        files,effective_files,decisions=reconcile(files,spec,context,destination,index,plans)
        if 'looker_migration' in context:
            from looker_model_assurance import guard_shared, guard_topic_governance
            guard_shared(destination['effective'], {p:effective_files[p] for p in files}, {value['path'] for (kind,_),value in index.items()
                                                          if kind == 'view'}, yaml.safe_load)
            for (kind,_),value in index.items():
                if kind == 'topic' and value['path'] in files:
                    guard_topic_governance(value['definition'], yaml.safe_load(effective_files[value['path']]))
    validation_files=effective_files
    if destination is not None:
        from omni_view_reuse import validation_scope
        selected=set(files) | {plan['path'] for plan in plans.values()}
        for name in spec['topics']:
            selected.add(index.get(('topic',name),{}).get('path',name+'.topic'))
        validation_files=validation_scope(destination['effective'],effective_files,selected,
                                          destination['view_names'],destination.get('default_schema'))
    checked=check_model(validation_files,copy.deepcopy(context))
    manifest={'schema_version':1,'kind':'omni_generation_candidate','contract_version':CONTRACT_VERSION,
              'spec_sha256':original_spec_hash,'pins':copy.deepcopy(pins),
              'candidate_sha256':checked['candidate_sha256'],
              'files':{name:hashlib.sha256(value.encode()).hexdigest() for name,value in sorted(files.items())},
              'field_mappings':mappings,'review_authority_authenticated':False,
              'native_verified':False,'deployment_authorized':False,
              'status':'private_candidate','static_status':checked['status']}
    if destination is not None:
        from omni_reuse_impact import assess_impact
        delta_hash=canonical_hash(files)
        scope={'files':sorted(validation_files), 'excluded_files':sorted(set(effective_files)-set(validation_files)),
               'projected_files':sorted(p for p in validation_files if validation_files[p]!=effective_files[p]),
               'sha256':checked['candidate_sha256']}
        checked['validation_scope']=scope
        checked['candidate_sha256']=canonical_hash(effective_files)
        checked['authored_delta_sha256']=delta_hash
        manifest.update(validation_scope=scope,candidate_sha256=delta_hash,effective_candidate_sha256=checked['candidate_sha256'],
                        target=destination['target'],destination_sha256=destination['sha256'],
                        file_checksums={p:destination['checksums'].get(p) for p in sorted(files)},
                        view_decisions=decisions,disposition='changed' if files else 'no_op',
                        impact=assess_impact(destination['effective'],effective_files,destination['view_names'],
                                             destination.get('default_schema')))
        return {'files':files,'effective_files':effective_files,'validation_files':validation_files,'validation_context':context,
                'check':checked,'manifest':manifest}
    manifest['target_binding']='explicit_new_model' if target=='new_model' else 'local_unbound'
    return {'files':files,'check':checked,'manifest':manifest}


def write_candidate(result, output):
    """Write only a statically passed candidate into a new mode0700 directory."""
    from ae_common import _path, _json_bytes
    _require(type(result) is dict and result.get('check',{}).get('status')=='passed','generation.static_check_not_passed')
    check=result['check'];delivered=result['files'];manifest=result['manifest']
    if 'destination_sha256' in manifest:
        _require(canonical_hash(delivered)==check.get('authored_delta_sha256')==manifest['candidate_sha256']
                 and canonical_hash(result['effective_files'])==check['candidate_sha256']==manifest['effective_candidate_sha256']
                 and canonical_hash(result['validation_files'])==check['validation_scope']['sha256']
                 and manifest['validation_scope']==check['validation_scope']
                 and canonical_hash(result['validation_context'])==check['context_sha256'],'generation.candidate_changed')
    else:
        _require(canonical_hash(delivered)==check['candidate_sha256'],'generation.candidate_changed')
    _require(manifest['files']=={path:hashlib.sha256(raw.encode()).hexdigest() for path,raw in delivered.items()},
             'generation.candidate_changed')
    _require(all(PurePosixPath(p).as_posix()==p and not PurePosixPath(p).is_absolute() and
                 '..' not in PurePosixPath(p).parts and '\\' not in p and
                 p.split('/')[0] not in ('GENERATION_MANIFEST.json','STATIC_CHECK.json') for p in delivered),
             'generation.output_path')
    output=_path(output,must_exist=False)
    _require(not output.exists() and output.parent.is_dir(),'generation.new_output_required')
    from ae_common import workflow_files
    win=workflow_files.windows
    if win is None:
        output.mkdir(mode=0o700)
    else:
        win.mkdir_private(output)
    try:
        contents={**{name:value.encode() for name,value in result['files'].items()},
                  'GENERATION_MANIFEST.json':_json_bytes(result['manifest'])+b'\n',
                  'STATIC_CHECK.json':_json_bytes(result['check'])+b'\n'}
        for name,content in contents.items():
            folder=output
            for part in PurePosixPath(name).parts[:-1]:
                folder=folder/part
                if win is None: folder.mkdir(mode=0o700,exist_ok=True)
                else:
                    try: win.mkdir_private(folder)
                    except FileExistsError: win.check_private_project(folder)
            if win is not None:
                win.private_write(output/name,content)
            else:
                fd=os.open(output/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
                with os.fdopen(fd,'wb') as stream: stream.write(content)
    except BaseException:
        shutil.rmtree(output)
        raise


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('spec','context','model-version','placement-version','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    evidence=parser.add_mutually_exclusive_group()
    evidence.add_argument('--destination',type=Path,help='Reviewed authored and effective model inventory')
    evidence.add_argument('--run',type=Path,help='Reuse the pinned destination inventory registered in this engagement')
    parser.add_argument('--task',help='Selected guided semantic task, when the design has multiple scopes')
    args=parser.parse_args(argv)
    try:
        _require(not args.task or args.run,'generation.task_requires_engagement')
        from ae_common import load_json
        spec=load_json(args.spec)
        context=load_json(args.context)
        destination=load_json(args.destination) if args.destination else None
        if args.run:
            from guided_workflow import status_engagement
            from omni_destination import from_state
            from looker_model_assurance import task_scope, validate_selected_sources
            state=status_engagement(args.run,refresh=True)
            wf=state.get('workflow',{})
            if args.task:
                task=next((t for t in wf.get('tasks',[]) if t['id']==args.task and t['stage']=='semantic'),None)
                _require(task is not None,'generation.semantic_task_required')
                selected=task['entity_ids']
            else:
                selected=[e['id'] for e in (wf.get('design') or {}).get('entities',[])]
            scope=task_scope(state,selected) if selected else None
            if scope is not None:
                validate_selected_sources(state,scope,spec,context)
            destination=from_state(state,spec.get('pins',{}).get('destination_sha256'))
        result=generate_model(spec,context,load_json(args.model_version),load_json(args.placement_version),destination)
        if result['check']['status']!='passed':
            print(json.dumps(result['check'],sort_keys=True)); return 1
        write_candidate(result,args.output)
        summary={'status':'private_candidate','files':len(result['files']),'static_status':'passed',
                 'candidate_sha256':result['manifest']['candidate_sha256'],'native_verified':False,'deployment_authorized':False}
        if destination is not None: summary['disposition']=result['manifest']['disposition']
    except (ValueError,OSError,TypeError,KeyError,RecursionError,UnicodeError) as exc:
        import re
        reason=str(exc)
        summary={'status':'blocked','reason':reason if re.fullmatch(r'(generation|patch|destination|identity)\.[a-z0-9_]{1,90}',reason)
                 else 'generation.invalid_or_unavailable_input','native_verified':False}
    print(json.dumps(summary,sort_keys=True))
    return 0 if summary['status']=='private_candidate' else 1


if __name__=='__main__':
    raise SystemExit(main())
