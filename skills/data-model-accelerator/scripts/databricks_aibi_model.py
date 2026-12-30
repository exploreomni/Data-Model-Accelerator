"""Offline AI/BI semantic assessment. Inputs are private, pinned JSON records.

The coordinator verifies the receipt before calling plan. Keep original SQL and
expressions in those inputs. Review records refer back to exact definitions by
identity and digest. Neither a match nor supplied observations grant authority.
"""
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from urllib.parse import quote


# Support loading this script directly from the paired checkout under Python -I.
_SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(_SCRIPTS))
try:
    import databricks_aibi_migration as handoff
    from source_adapters import databricks, registry
finally:
    sys.path.pop(0)
if (Path(databricks.__file__).resolve() != _SCRIPTS / 'source_adapters/databricks.py'
        or Path(registry.__file__).resolve() != _SCRIPTS / 'source_adapters/registry.py'
        or Path(handoff.__file__).resolve() != _SCRIPTS / 'databricks_aibi_migration.py'):
    raise ImportError('databricks_aibi.adapter_checkout_mismatch')


def _require(condition, code):
    if not condition:
        raise ValueError('databricks_aibi.' + code)


def _text(value):
    return type(value) is str and 0 < len(value) <= 512 and value.isprintable() and value.strip() == value


def _pin(value):
    return type(value) is str and re.fullmatch('[a-f0-9]{64}', value) is not None


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def digest(value):
    return sha256(_json(value).encode()).hexdigest()


def _rows(value):
    _require(type(value) is list and all(type(item) is dict for item in value), 'invalid_records')
    return value


def _index(rows, key='id'):
    result = {}
    for row in _rows(rows):
        _require(_text(row.get(key)) and row[key] not in result, 'invalid_or_duplicate_id')
        result[row[key]] = row
    return result


def _strings(value):
    return type(value) is list and all(map(_text, value))


def _scope(inventory, wave, semantic, target):
    handoff.digest(wave)
    _require(type(inventory) is dict and inventory.get('schema') == 'databricks-aibi-inventory.v1'
             and inventory.get('platform') == 'databricks_aibi' and _text(inventory.get('instance'))
             and type(wave) is dict and wave.get('schema') == 'databricks-aibi-wave.v1'
             and wave.get('instance') == inventory['instance'] and wave.get('source_platform') == 'databricks_aibi'
             and wave.get('mode') == 'migration' and wave.get('method') == 'accelerator'
             and wave.get('treatment') == 'preserve' and wave.get('execution_performed') is False
             and wave.get('source_version') == inventory.get('version') == 'draft'
             and wave.get('scope_sha256') == wave.get('inventory_sha256')
             and wave.get('source_revision') == inventory.get('revision')
             and wave.get('coordinator') in ('oaa', 'dma') and wave.get('destination') in ('app', 'dashboard', 'multiple')
             and _text(wave.get('engagement_id')) and _pin(wave.get('receipt_sha256'))
             and wave.get('target_write_authority') is False and wave.get('migration_accepted') is False,
             'invalid_context')
    for name, record in [('inventory', inventory), ('semantic', semantic), ('target', target)]:
        _require(wave.get(name + '_sha256') == handoff.digest(record), 'stale_snapshot')
    if semantic is not None:
        _require(type(semantic) is dict and semantic.get('schema') == 'databricks-aibi-semantic.v1'
                 and semantic.get('instance') == wave['instance']
                 and semantic.get('inventory_sha256') == wave['inventory_sha256'], 'foreign_semantic_evidence')
    if target is not None:
        _require(type(target) is dict and target.get('schema') == 'omni-model-snapshot.v1'
                 and _text(target.get('model_id')) and target['model_id'] == wave.get('model_id')
                 and target.get('revision') == wave.get('model_revision'), 'different_model')
    assets = _index(inventory.get('assets'), 'asset_id')
    selected = _index(wave.get('selected'), 'asset_id')
    _require(0 < len(selected) <= 512 and selected.keys() <= assets.keys()
             and all(row.get('asset_type') == assets[aid].get('asset_type') == 'dashboard'
                     and type(row.get('priority')) is int and row['priority'] > 0
                     and row.get('confirmed', True) is True and row.get('decision', 'Migrate') == 'Migrate'
                     for aid, row in selected.items()), 'invalid_selection')
    return {aid: assets[aid] for aid in selected}


def _catalog(tables, gaps):
    """Parse only scoped TableInfo metadata. Never dispatch optional SQL parsing.

    A view's SQL remains pinned in its original TableInfo. Project it out before
    calling the adapter, which would otherwise load its optional SQL dependency.
    Reject nested ListTables envelopes so they cannot bypass this projection.
    """
    files, originals = {}, {}
    for i, table in enumerate(_rows(tables)):
        _require('tables' not in table, 'table_info_required')
        path = 'relation-%d.json' % i
        originals[path] = table
        files[path] = _json({k: v for k, v in table.items() if k != 'view_definition'})
        if 'view_definition' in table:
            gaps.add('view_lineage_unverified')
    report = databricks.parse(files)
    for gap in report['gaps']:
        if (gap['code'] == 'databricks.view_definition_missing'
                and originals[gap['evidence']['path']].get('view_definition')):
            continue
        gaps.add(gap['code'])
    relations, policies = [], []
    for obj in report['objects']:
        if obj['kind'] != 'relation':
            continue
        table = originals[obj['evidence']['path']]
        columns = table.get('columns')
        masks = []
        if type(columns) is list:
            masks = [dict(column=c.get('name'), mask_sha256=digest(c['mask']))
                     for c in columns if type(c) is dict and 'mask' in c]
        policies.append(dict(table_id=obj['native_id'], masks=masks,
                             row_filter_sha256=digest(table.get('row_filter'))))
        relations.append(dict(table_id=obj['native_id'], name=obj['name'], table_type=table['table_type'],
                              snapshot_sha256=digest(table), identity=obj['details']['identity_components']))
    if not relations:
        gaps.add('catalog_evidence_missing')
    dependencies = [dict(kind=d['details']['kind'], target=d['target'], resolution='unresolved')
                    for d in report['dependencies']]
    return relations, policies, dependencies


# These are prompts for review, never a SQL parser or evidence of lineage.
_SIGNALS = {
    'grouping': r'\bgroup\s+by\b', 'distinct': r'\bdistinct\b', 'windows': r'\bover\s*\(',
    'join': r'\bjoin\b', 'parameters': r'(?<!:):\w+|\{\{|\?', 'nulls': r'\b(?:null|coalesce|ifnull)\b',
    'decimal': r'\b(?:decimal|numeric)\b', 'date': r'\bdate\b', 'timestamp': r'\btimestamp\w*\b',
    'aggregate': r'\b(?:count|sum|avg|min|max|measure)\s*\(',
}


def _signals(expression):
    return [name for name, pattern in _SIGNALS.items() if re.search(pattern, expression, re.I)]


_PARAMETER_TYPES = {'filter-date-picker': 'DATE', 'filter-text-entry': 'STRING', 'filter-single-select': 'STRING'}


def _parameter_control(item, name, query):
    """Only a scalar, named control with one unambiguous captured reference."""
    refs = query.get('parameters')
    kind, control = item.get('kind'), item.get('control')
    if (kind not in _PARAMETER_TYPES or type(control) is not dict or control.get('scope') not in ('global', 'page')
            or type(refs) is not list or len(refs) != 1 or type(refs[0]) is not dict
            or not _text(refs[0].get('keyword')) or not re.fullmatch('[A-Za-z_][A-Za-z_0-9]{0,127}', refs[0]['keyword'])
            or not query.keys() <= {'datasetName', 'parameters', 'fields', 'disaggregated'}
            or query.get('fields', []) != [] or query.get('disaggregated', False) is not False):
        return None
    keyword = refs[0]['keyword']
    definition = item.get('definition')
    if type(definition) is not dict or type(definition.get('widget')) is not dict:
        return None
    widget = definition['widget']
    spec = widget.get('spec', {})
    if (type(spec) is not dict or refs != [dict(name=keyword, keyword=keyword)]
            or item.get('dataset_ids') != [query['datasetName']]
            or item['queries'] != [dict(name=name, query=query)] or widget.get('queries') != item['queries']
            or widget.get('name') != item['widget_id'] or spec.get('widgetType') != kind
            or type(spec.get('version')) is not int or spec['version'] != 2
            or spec.get('encodings') != dict(fields=[dict(queryName=name, parameterName=keyword)])
            or control.get('bindings') != [dict(query_id=name, dataset_id=query['datasetName'],
                                                type='parameters', values=refs)]):
        return None
    return dict(keyword=keyword, data_type=_PARAMETER_TYPES[kind], placement_id=item['id'],
                placement_sha256=digest(item), query_id=name, query_sha256=digest(query))


def _queries(item, ids, blockers, location):
    """Keep widget calculations separate from dataset and governed formulas."""
    results = []
    for name, record in _index(item.get('queries', []), 'name').items():
        query = record.get('query')
        _require(type(query) is dict, 'invalid_query')
        dataset = query.get('datasetName')
        if not _text(dataset) or dataset not in ids:
            blockers.add('unresolved_query:' + location)
            continue
        fields = []
        for field in _rows(query.get('fields', [])):
            expression = field.get('expression')
            if not _text(field.get('name')) or type(expression) is not str or not expression.strip():
                blockers.add('query_field_unknown:' + location)
                continue
            fields.append(dict(id=field['name'], expression_sha256=digest(expression), signals=_signals(expression)))
        results.append(dict(query_id=name, dataset_id=dataset, fields=fields, query_sha256=digest(query),
                            has_parameters=bool(query.get('parameters'))))
        if query.get('parameters'):
            results[-1]['parameter_control'] = _parameter_control(item, name, query)
    return results


def _placements(asset, blockers):
    aid = asset['asset_id']
    placements = _index(asset.get('placements'))
    pages = _index(asset.get('pages'))
    consumers, references, records = defaultdict(list), defaultdict(list), []
    expected = defaultdict(set)
    for pid, item in placements.items():
        page = item.get('page_id')
        _require(_text(page) and _text(item.get('widget_id')) and _text(item.get('kind'))
                 and _strings(item.get('dataset_ids')), 'invalid_placement')
        expected[page].add(pid)
        if page not in pages:
            blockers.add('missing_page:' + aid + '/' + pid)
        ids = sorted(set(item['dataset_ids']))
        for dataset_id in ids:
            consumers[dataset_id].append(pid)
        queries = _queries(item, ids, blockers, aid + '/' + pid)
        for query in queries:
            references[query['dataset_id']].append(query)
        if not ids and item['kind'] not in ('text', 'image') and not item['kind'].startswith('filter-'):
            blockers.add('placement_unbound:' + aid + '/' + pid)
        records.append(dict(asset_id=aid, placement_id=pid, page_id=page, widget_id=item['widget_id'],
                            dataset_ids=ids, kind=item['kind'], placement_sha256=digest(item), queries=queries,
                            status='retain_presentation' if item['kind'] == 'text' else 'review_behavior'))
    for page, info in pages.items():
        listed = info.get('placement_ids')
        if not _strings(listed) or len(listed) != len(expected[page]) or set(listed) != expected[page]:
            blockers.add('page_coverage_mismatch:' + aid + '/' + page)
    if not placements or not pages:
        blockers.add('missing_placements:' + aid)
    return consumers, references, records


def comparison_scope(wave, target, row, case, observation):
    """Detect stale, cross-model or replayed observations without a circular target hash."""
    return digest(dict(wave={k: v for k, v in wave.items() if k != 'target_sha256'},
                       target={k: target[k] for k in ('model_id', 'revision', 'revision_sha256', 'account_id', 'origin')
                               if k in target},
                       mapping={k: v for k, v in row.items() if k != 'checks'}, case=case,
                       observed={k: v for k, v in observation.items() if k != 'scope_sha256'}))


_CASES = {'access': ('allowed', 'restricted', 'denied', 'missing_attribute'),
          'measure': ('rows', 'totals'), 'join': ('fanout', 'unmatched')}


def _observed(wave, target, row):
    cases = _CASES[row['kind']]
    checks = row.get('checks')
    if type(checks) is not dict or set(checks) != set(cases):
        return False
    subjects = set()
    for case, check in checks.items():
        keys = {'source_rows', 'target_rows', 'source_sha256', 'target_sha256', 'scope_sha256', 'ran', 'passed'}
        if row['kind'] == 'access':
            keys.add('subject')
        if (type(check) is not dict or set(check) != keys or check['ran'] is not True or check['passed'] is not True
                or not _pin(check['source_sha256']) or check['source_sha256'] != check['target_sha256']
                or type(check['source_rows']) is not int or type(check['target_rows']) is not int
                or check['source_rows'] != check['target_rows'] or check['source_rows'] < 0
                or check['scope_sha256'] != comparison_scope(wave, target, row, case, check)):
            return False
        if case in ('denied', 'missing_attribute') and check['source_rows'] != 0:
            return False
        if case not in ('denied', 'missing_attribute', 'unmatched') and check['source_rows'] == 0:
            return False
        if 'subject' in check:
            if not _text(check['subject']) or check['subject'] in subjects:
                return False
            subjects.add(check['subject'])
    return True


def _target_index(target):
    indexed = defaultdict(list)
    by_id = defaultdict(set)
    for section in ('definitions', 'access'):
        for row in _rows(target.get(section, [])):
            if _text(row.get('source_id')):
                indexed[(section, row['source_id'])].append(row)
                if _text(row.get('target_id')):
                    by_id[row['target_id']].add(digest([row.get('kind'), row.get('definition')]))
    return indexed, {tid for tid, definitions in by_id.items() if len(definitions) > 1}


def _compare(item, wave, target, index, blockers, proposals):
    sid, kind = item['source_id'], item['kind']
    indexed, conflicting = index
    candidates = indexed.get(('access' if kind == 'access' else 'definitions', sid), [])
    if not candidates:
        if target and kind not in ('access', 'parameter'):
            proposals.append(dict(source_id=sid, kind=kind, action='review_shared_definition',
                                  definition_sha256=digest(item['definition'])))
        blockers.add('target_mapping_missing:' + sid)
        return False
    if len(candidates) != 1:
        blockers.add('ambiguous_target:' + sid)
        return False
    row = candidates[0]
    allowed = {'source_id', 'target_id', 'kind', 'definition', 'scope', 'evidence_sha256'}
    if kind in _CASES:
        allowed.add('checks')
    if row.get('scope') == 'topic':
        allowed.update(('topic_id', 'exception', 'explanation'))
        if (kind not in ('dimension', 'measure') or not _text(row.get('topic_id'))
                or row.get('exception') not in ('topic_join_path', 'business_context')
                or not _text(row.get('explanation'))):
            blockers.add('unjustified_topic_exception:' + sid)
            return False
        item.update(topic_id=row['topic_id'], exception=row['exception'], explanation=row['explanation'])
    elif row.get('scope') != 'shared':
        blockers.add('unverified_scope:' + sid)
        return False
    if (not row.keys() <= allowed or row.get('kind') != kind or not _text(row.get('target_id'))
            or row['target_id'] in conflicting or not _pin(row.get('evidence_sha256'))
            or digest(row.get('definition')) != digest(item['definition'])):
        blockers.add('definition_mismatch:' + sid)
        return False
    item.update(target_id=row['target_id'], evidence_sha256=row['evidence_sha256'])
    if kind in _CASES:
        if not _observed(wave, target, row):
            blockers.add(kind + '_comparison_required:' + sid)
            return False
        item['checks_sha256'] = digest(row['checks'])
    return True


def _access_known(access):
    return (type(access) is dict and access.get('mode') in ('viewer', 'publisher') and _text(access.get('identity'))
            and _strings(access.get('audience')) and bool(access['audience'])
            and all(type(access.get(k)) is list and all(_text(v) or (type(v) is dict and v)
                                                        for v in access[k]) for k in ('row_filters', 'masks')))


def _sql_dependencies(sql, report, gaps):
    """Bind a private, previously reviewed DMA parser result to the exact dataset text.

    This path never imports the optional SQL engine. Static references stay
    unresolved until their catalog and runtime context are independently verified.
    """
    if report is None:
        return []
    try:
        _require(type(sql) is str and type(report) is dict and report.get('source') == 'databricks'
                 and _pin(report.get('component_sha256')), 'invalid_sql_evidence')
        files = _rows(report['source_files'])
        _require(len(files) == 1 and _text(files[0].get('path'))
                 and files[0]['path'].lower().endswith('.sql'), 'invalid_sql_evidence')
        registry.validate(report, {files[0]['path']: sql})
        dependencies = []
        for row in _rows(report['dependencies']):
            if row['details'].get('kind') == 'reads_from':
                _require(_text(row['target']), 'invalid_sql_reference')
                dependencies.append(dict(kind='reads_from', target=row['target'], resolution='unresolved',
                                         evidence_sha256=digest(row['evidence'])))
        if report['gaps'] or files[0]['status'] != 'parsed':
            gaps.add('sql_context_review')
        return dependencies
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        raise ValueError('databricks_aibi.invalid_sql_evidence') from None


def _parameter_definitions(dataset, parameters, queries, wave, target, context_pin, path):
    """Expected target mappings. Independent evidence must match each exact reference."""
    controls = [q.get('parameter_control') for q in queries if q['has_parameters']]
    target_keys = ('model_id', 'revision', 'revision_sha256', 'account_id', 'origin')
    definition = dataset.get('definition')
    if (dataset['kind'] != 'table' or dataset.get('sql') is not None
            or type(definition) is not dict or definition.get('parameters') != dataset.get('parameters')
            or type(definition.get('source', {})) is not dict
            or any({'sql', 'query', 'queryLines'} & d.keys() for d in (definition, definition.get('source', {})))
            or not _strings(parameters) or not 0 < len(parameters) == len(controls) <= 16
            or len(set(parameters)) != len(parameters) or not all(controls)
            or set(parameters) != {c['keyword'] for c in controls}
            or not any(q['fields'] and not q['has_parameters'] for q in queries)
            or any('parameters' in f['signals'] for q in queries for f in q['fields'])
            or not all(_text(target.get(key)) for key in target_keys) or not _pin(target['revision_sha256'])):
        return []
    declarations = _index(dataset.get('parameters', []), 'keyword')
    if (set(declarations) != set(parameters) or any(
            declarations[c['keyword']] != dict(keyword=c['keyword'], dataType=c['data_type']) for c in controls)):
        return []
    target_pin = digest({key: target[key] for key in target_keys})
    scope_pin = digest({k: v for k, v in wave.items() if k != 'target_sha256'})
    return [dict(source_id=path + '/parameter/' + c['keyword'], kind='parameter',
                 definition=dict(c, context_sha256=context_pin, scope_sha256=scope_pin,
                                 target_revision_sha256=target_pin)) for c in controls]


def _definitions(dataset, evidence, path, queries, gaps, wave, target):
    """Bind the field's meaning to the source calculation context and declared access."""
    relations, policies, unresolved = _catalog(evidence.get('tables', []), gaps)
    kind, sql = dataset.get('kind'), dataset.get('sql')
    _require(_text(kind) and (sql is None or type(sql) is str), 'invalid_dataset')
    signals = _signals(sql) if type(sql) is str else []
    unresolved.extend(_sql_dependencies(sql, evidence.get('sql_report'), gaps))
    if sql is not None or kind == 'sql':
        gaps.add('sql_lineage_unverified')
    if kind in ('local_metric_view', 'catalog_metric_view'):
        gaps.add('metric_view_definition_review')
    elif kind not in ('sql', 'table', 'view'):
        gaps.add('unknown_dataset_kind')
    references = dataset.get('source_objects', [])
    _require(_strings(references), 'invalid_source_objects')
    names = {'.'.join(row['identity']) for row in relations
             if all(_text(part) and '.' not in part for part in row['identity'])}
    if (references or kind in ('table', 'view', 'catalog_metric_view')) and (
            not references or set(references) != names or len(names) != len(relations)):
        gaps.add('unresolved_source_objects')
    expected = {'table': ('MANAGED', 'EXTERNAL'), 'view': ('VIEW',),
                'catalog_metric_view': ('METRIC_VIEW',)}
    if kind in expected and any(r['table_type'] not in expected[kind] for r in relations):
        gaps.add('catalog_type_mismatch')
    for key in ('grain', 'timezone', 'nulls'):
        if not _text(evidence.get(key)):
            gaps.add(key + '_unknown')
    parameters = evidence.get('parameters')
    if not _strings(parameters) or len(parameters) != len(set(parameters)):
        gaps.add('parameters_unknown')
    access = evidence.get('access')
    if not _access_known(access):
        gaps.add('source_access_unknown')
    fields = _index(evidence.get('fields', []))
    joins = _index(evidence.get('joins', []))
    if not fields:
        gaps.add('field_definitions_missing')
    if 'joins' not in evidence or (not joins and ('join' in signals or len(relations) > 1)):
        gaps.add('join_path_unknown')
    if any(not _text(f.get('name')) or f['name'] not in fields for f in _rows(dataset.get('fields', []))):
        gaps.add('captured_field_unmapped')
    expressions = {name: digest(field.get('expression')) for name, field in fields.items()}
    for query in queries:
        for field in query['fields']:
            if field['id'] not in expressions:
                gaps.add('widget_field_unmapped')
            elif field['expression_sha256'] != expressions[field['id']]:
                gaps.add('widget_expression_review')
    access_definition = dict(policy_sha256=digest(access), catalog=policies, joins_sha256=digest(joins))
    context = dict(dataset_sha256=digest(dataset), catalog_sha256=digest(relations),
                   access_sha256=digest(access_definition), joins_sha256=digest(joins),
                   parameters_sha256=digest(parameters), grain=evidence.get('grain'),
                   timezone=evidence.get('timezone'), nulls=evidence.get('nulls'))
    records = [dict(source_id=path + '/access', kind='access', definition=access_definition)]
    ids = {r['table_id'] for r in relations}
    context_pin = digest(context)
    if parameters or dataset.get('parameters') or 'parameters' in signals or any(q['has_parameters'] for q in queries):
        bindings = _parameter_definitions(dataset, parameters, queries, wave, target, context_pin, path)
        if not bindings:
            gaps.add('parameter_bindings_unverified')
        records.extend(bindings)
    for name, join in joins.items():
        if (not all(_text(join.get(k)) and join[k] in ids for k in ('left', 'right'))
                or not _text(join.get('on')) or join.get('relationship') not in
                ('one_to_one', 'many_to_one', 'one_to_many', 'many_to_many')):
            gaps.add('join_unresolved')
        records.append(dict(source_id=path + '/join/' + quote(name, safe=''), kind='join',
                            definition=dict(context_sha256=context_pin, join_sha256=digest(join)),
                            relationship=join.get('relationship')))
    for name, field in fields.items():
        category = field.get('kind')
        expression = field.get('expression')
        if category not in ('dimension', 'measure'):
            category = 'unknown'
            gaps.add('unsupported_field_kind')
        cues = _signals(expression) if type(expression) is str else []
        if (type(expression) is not str or not expression.strip() or not _text(field.get('data_type'))
                or not _text(field.get('aggregation'))):
            gaps.add('field_definition_incomplete')
        if category == 'dimension' and (field.get('aggregation') != 'none'
                                        or {'aggregate', 'windows', 'distinct'} & set(cues)):
            gaps.add('calculated_dimension_review')
        records.append(dict(source_id=path + '/' + category + '/' + quote(name, safe=''), kind=category,
                            definition=dict(context_sha256=context_pin, field_sha256=digest(field),
                                            expression_sha256=expressions[name], data_type=field.get('data_type'),
                                            aggregation=field.get('aggregation')), signals=cues))
    return dict(kind=kind, context=context, signals=signals, source_objects=list(references),
                relations=relations, unresolved=unresolved), records


def plan(inventory, wave, semantic, target):
    """Review confirmed dashboards only. Missing evidence is an explicit partial result."""
    selected = _scope(inventory, wave, semantic, target)
    semantic, target = semantic or {}, target or {}
    evidence = {}
    for row in _rows(semantic.get('datasets', [])):
        key = row.get('asset_id'), row.get('dataset_id')
        _require(all(map(_text, key)) and key not in evidence, 'invalid_dataset_evidence')
        evidence[key] = row
    index = _target_index(target)
    revision_ok = _text(target.get('revision')) and _pin(target.get('revision_sha256'))
    blockers, proposals, mappings = set(), [], []
    placements, dependencies, tests = [], [], []
    if not revision_ok:
        blockers.add('target_revision_unverified')
    if inventory.get('coverage') != 'complete' or inventory.get('issues'):
        blockers.add('partial_inventory')
    for aid, asset in selected.items():
        asset_gaps = set()
        consumers, references, records = _placements(asset, asset_gaps)
        placements.extend(records)
        if asset.get('provisional') is not False or not _text(asset.get('revision')):
            asset_gaps.add('provisional_source:' + aid)
        if asset.get('issues'):
            asset_gaps.add('inventory_issues:' + aid)
        datasets = _index(asset.get('datasets'))
        declared = asset.get('dependencies')
        _require(type(declared) is list and all(type(key) is str for key in declared), 'invalid_dependencies')
        for key in declared:
            if not key.startswith('dataset:') or not _text(key[8:]):
                asset_gaps.add('unsupported_dependency:' + aid + '/' + key)
        names = {key[8:] for key in declared if key.startswith('dataset:') and _text(key[8:])}
        if names != datasets.keys():
            asset_gaps.add('dependency_coverage_mismatch:' + aid)
        blockers.update(asset_gaps)
        for name in sorted(names | datasets.keys() | consumers.keys()):
            path = 'dashboard/' + quote(aid, safe='') + '/dataset/' + quote(name, safe='')
            item = dict(source_id=path, asset_id=aid, dataset_id=name, placement_ids=consumers[name])
            dependencies.append(item)
            if name not in datasets:
                blockers.add('missing_dataset:' + path)
                item['status'] = 'missing'
                continue
            dataset = datasets[name]
            entry = evidence.get((aid, name))
            if entry is not None:
                _require(entry.get('dataset_sha256') == digest(dataset), 'stale_dataset')
            gaps = set()
            if not consumers[name]:
                gaps.add('unused_or_unresolved_dataset')
            if not entry:
                gaps.add('semantic_evidence_missing')
            info, definitions = _definitions(dataset, entry or {}, path, references[name], gaps, wave, target)
            # TableInfo always disclaims visibility. Preserve this limitation even
            # with independent observations. Effective policy gaps remain blocking.
            item.update(info, status='review_required', gaps=sorted(gaps))
            gaps.discard('databricks.visibility_unverified')
            blockers.update(gap + ':' + path for gap in gaps)
            tests.append(dict(source_id=path, cases=['grain', 'grouping', 'distinct', 'windows', 'nulls',
                         'decimal_scale', 'date_timestamp_timezone', 'fanout', 'unmatched', 'rows', 'totals',
                         'parameters', 'filters', 'allowed', 'restricted', 'denied', 'missing_attribute', 'masks']))
            eligible = (revision_ok and not asset_gaps and inventory.get('coverage') == 'complete'
                        and not inventory.get('issues') and not gaps)
            matched = []
            for record in definitions:
                record.update(asset_id=aid, dataset_id=name, status='blocked')
                match = entry is not None and revision_ok and _compare(
                    record, wave, target, index, blockers, proposals)
                if record['kind'] in ('access', 'join', 'parameter') and not match:
                    eligible = False
                    if record['kind'] == 'parameter':
                        item['gaps'] = sorted(set(item['gaps']) | {'parameter_bindings_unverified'})
                        blockers.add('parameter_bindings_unverified:' + path)
                if match:
                    matched.append(record)
                mappings.append(record)
            for record in matched:
                record['status'] = 'reuse_candidate' if eligible else 'definition_match_only'
    return dict(mappings=mappings, proposals=proposals, blockers=sorted(blockers),
                placements=placements, dependencies=dependencies, tests=tests)
